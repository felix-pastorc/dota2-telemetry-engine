import copy
import importlib.util
import json
import os
import sys
import unittest
from unittest.mock import patch

from core import cyberscore_parser, draft_matchups, match_builder, patch_sync, stats
from tests import (
    ESTADO_PATCH_MOCK,
    PATCH_CACHE_MOCK,
    V2_ROOT,
    build_10_heroes_193749,
    build_base_match_dict,
    find_prohibited_keys_recursive,
)


class TestMatchBuilder(unittest.TestCase):
    def setUp(self):
        self._orig_cache = copy.deepcopy(patch_sync._PATCH_CACHE_DATA)
        patch_sync._PATCH_CACHE_DATA = copy.deepcopy(PATCH_CACHE_MOCK)

    def tearDown(self):
        patch_sync._PATCH_CACHE_DATA = self._orig_cache

    def _run_estructurar_offline(self, match_dict):
        with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
             patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[]), \
             patch.object(match_builder, "enriquecer_con_steam_live", return_value={
                 "matched_game": False,
                 "steam_live_status": "delayed_snapshot",
                 "steam_delay_sec": 894,
                 "pick_order_source": "unavailable",
                 "pick_order_by_team": None,
                 "team_pick_order_by_hid": {},
                 "heroes_live": None,
                 "nw_distribution": None,
                 "steam_delayed_snapshot": {
                     "snapshot_type": "mid_late_confirmed_builds",
                     "snapshot_game_time": "15:31",
                     "delay_sec": 894,
                     "confirmed_builds": [],
                 },
             }):
            return match_builder.estructurar_datos_para_apuestas(
                match_dict,
                meta_immortal={},
                meta_pro={},
                serie_manual=None,
                estado_patch=ESTADO_PATCH_MOCK,
            )

    def test_12_pre_horn_inactivo_omite_live_state(self):
        schema3, _ = build_10_heroes_193749()
        for pk in schema3:
            pk["networth"] = 0
            pk["level"] = 1
            pk["kills"] = 0
            pk["deaths"] = 0
            pk["assists"] = 0
            pk["gpm"] = 0
            pk["gold"] = 600
        m = build_base_match_dict(schema3)
        m["game_time"] = -30
        m["score_team_radiant"] = 0
        m["score_team_dire"] = 0
        m["networth"] = [{"timeSeconds": -30, "networth": 0}]
        payload, _, _, _ = self._run_estructurar_offline(m)
        self.assertEqual(payload["meta_context"]["mode"], "pre_match_post_draft")
        self.assertIsNone(payload["live_state"])

    def test_13_roshan_respawning_vs_alive(self):
        schema3, _ = build_10_heroes_193749()
        m = build_base_match_dict(schema3)
        m["roshan_state"] = False
        m["roshan_state_end_seconds"] = 262
        payload, _, _, _ = self._run_estructurar_offline(m)
        rosh = payload["live_state"]["objectives"]["roshan"]
        self.assertEqual(rosh["roshan_status"], "respawning")
        self.assertEqual(rosh["roshan_state_end_seconds"], 262)
        self.assertEqual(rosh["timer_remaining_sec"], 262)
        self.assertEqual(rosh["timer_meaning"], "phase_2_min_respawn_countdown")

        m_alive = build_base_match_dict(schema3)
        m_alive["roshan_state"] = True
        m_alive["roshan_state_end_seconds"] = 259
        m_alive["game_time"] = 1868
        payload_alive, _, _, _ = self._run_estructurar_offline(m_alive)
        self.assertEqual(payload_alive["live_state"]["objectives"]["roshan"]["roshan_status"], "alive")
        self.assertNotIn("timer_remaining_sec", payload_alive["live_state"]["objectives"]["roshan"])

    def test_14_live_plus_suprime_steam_delayed_snapshot(self):
        schema3, schema4 = build_10_heroes_193749()
        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([build_base_match_dict(schema3), schema4], "193749")
        payload, _, _, _ = self._run_estructurar_offline(dm)
        self.assertEqual(payload["meta_context"]["live_players_source"], "cyberscore_live_plus")
        self.assertEqual(payload["meta_context"]["steam_live_status"], "superseded_by_cyberscore_live_plus")
        self.assertIsNone(payload["meta_context"]["feed_delay_sec"])
        self.assertNotIn("steam_delayed_snapshot", payload["live_state"])

    def test_16_schema4_y_schema3_react_fiber_uuid_193749(self):
        schema3, schema4 = build_10_heroes_193749()
        match_base = build_base_match_dict(schema3, match_id=193749)
        curva_original = list(match_base["networth"])

        bloques_sueltos = [{"players_chunk": schema4[:4]}, schema4[4], schema4[5:]]
        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([match_base] + bloques_sueltos, "193749")

        self.assertIsInstance(dm["networth"], list)
        self.assertEqual(len(dm["networth"]), len(curva_original))
        self.assertEqual(len(dm["picks"]), 10)

        largo_pk = next(pk for pk in dm["picks"] if pk["id"] == "8cbe8af6-fc6a-4174-aa44-756c9fc599c7")
        self.assertEqual(largo_pk["hero"]["name"], "Largo")
        self.assertEqual(largo_pk["player"]["game_name"], "33")
        # B1: cuando Schema 4 llega después de Schema 3 con igual lvl/KDA, prevalece su nw real (14722)
        self.assertEqual(largo_pk["networth"], 14722)
        self.assertEqual(largo_pk["gold"], 1302)
        self.assertEqual(len(largo_pk["items"]), 6)

        payload, _, _, _ = self._run_estructurar_offline(dm)
        self.assertEqual(payload["meta_context"]["live_players_source"], "cyberscore_live_plus")
        heroes_live = payload["live_state"]["heroes_live"]
        self.assertEqual(len(heroes_live), 10)

        largo_live = next(h for h in heroes_live if h["hero"] == "Largo")
        self.assertEqual(largo_live["nw"], 14722)
        self.assertIn("Aghanim's Scepter", largo_live["key_items"])
        self.assertIn("Linken's Sphere", largo_live["key_items"])
        self.assertIn("Phase Boots", largo_live["key_items"])

        gl = payload["live_state"]["gold_lead"]
        self.assertEqual(gl["radiant_diff"], 4044)
        self.assertEqual(gl["leader"], "1WIN Team")
        self.assertEqual(gl["checkpoints"], {"5m": 380, "10m": -664, "20m": 342, "30m": 3177})
        self.assertEqual(gl["peak_radiant"], {"diff": 4044, "time": "39:41"})
        self.assertEqual(gl["peak_dire"], {"diff": -664, "time": "10:00"})
        self.assertEqual(gl["source"], "cyberscore_networth_curve")
        self.assertIn("gold_nw_discrepancy_abs", gl)

        for h in heroes_live:
            self.assertTrue(h.get("key_items"), f"{h['hero']} no recibió key_items reales")

        dm_inv, _, _ = cyberscore_parser._consolidar_objetos_cyberscore(bloques_sueltos + [match_base], "193749")
        self.assertIsInstance(dm_inv["networth"], list)
        largo_inv = next(pk for pk in dm_inv["picks"] if pk["id"] == "8cbe8af6-fc6a-4174-aa44-756c9fc599c7")
        self.assertEqual(largo_inv["networth"], 15110)
        self.assertEqual(len(largo_inv["items"]), 6)

    def test_17_proteccion_i18n_tournament_stage(self):
        schema3, _ = build_10_heroes_193749()
        m_base = build_base_match_dict(schema3, match_id=193749)

        dict_i18n_1 = {
            "MatchPlayerStatistics": {"blockTitle": "Estadísticas detalladas"},
            "ArchiveSbFilter": {"stages": {"title": "Etapa del torneo:"}},
            "tournament_stage": "Etapa del torneo",
        }
        dict_i18n_2 = {"id": 193749, "tournament_stage": "Etapa del torneo"}
        dict_otro_sin_id = {
            "picks": [],
            "tournament_stage": "Tournament stage",
            "tournament_playoffs_round": "Etapa del torneo",
        }

        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore(
            [m_base, dict_i18n_1, dict_i18n_2, dict_otro_sin_id],
            "193749",
        )
        self.assertEqual(dm["tournament_stage"], "playoffs")
        self.assertEqual(dm["tournament_playoffs_round"], "lower__final")

        payload, _, _, _ = self._run_estructurar_offline(dm)
        self.assertEqual(payload["meta_context"]["etapa_torneo"], "playoffs")

        dm_corrupto = dict(dm)
        dm_corrupto["tournament_stage"] = "Etapa del torneo"
        payload_corrupto, _, _, _ = self._run_estructurar_offline(dm_corrupto)
        self.assertIsNone(payload_corrupto["meta_context"]["etapa_torneo"])

    def test_18_auditoria_recursiva_ciega_cero_claves_prohibidas(self):
        schema3, schema4 = build_10_heroes_193749()
        m = build_base_match_dict(schema3, match_id=193749)
        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([m, schema4], "193749")
        payload, _, _, _ = self._run_estructurar_offline(dm)
        prohibidas = find_prohibited_keys_recursive(payload)
        self.assertEqual(prohibidas, [], f"Claves prohibidas detectadas en JSON ciego: {prohibidas}")

    def test_19_hero_pro_30d_rolling_includes_wilson_and_reliability(self):
        schema3, _ = build_10_heroes_193749()
        m = build_base_match_dict(schema3, match_id=193749)
        first_hero_name = schema3[0]["hero"]["name"]
        first_key = stats.normalizar_texto(first_hero_name)
        meta_pro = {
            first_key: {
                "hero_id": schema3[0]["hero"]["id_steam"],
                "picks_pro": 60,
                "wins_pro": 36,
                "bans_pro": 25,
                "ranking_picks_pro": 5,
                "ranking_contest_pro": 7,
                "eb_wr": stats.empirical_bayes_wr(36, 60, prior=0.50, k=12),
                "wilson_95": stats.wilson_ci_95(36, 60),
                "reliability": stats.clasificar_fiabilidad(60),
            },
        }
        meta_imm = {
            first_key: {
                "hero_id": schema3[0]["hero"]["id_steam"],
                "wr_24h": 55.0,
                "wins_24h": 110,
                "partidas_24h": 200,
                "wr_semana": 54.0,
                "wins_semana": 540,
                "partidas_semana": 1000,
                "winrate": 54.0,
                "winrate_combinado": 54.0,
            }
        }
        with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
             patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[]), \
             patch.object(match_builder, "enriquecer_con_steam_live", return_value={
                 "matched_game": False,
                 "steam_live_status": "unavailable",
                 "pick_order_source": "unavailable",
                 "pick_order_by_team": None,
                 "team_pick_order_by_hid": {},
                 "heroes_live": None,
                 "nw_distribution": None,
                 "steam_delayed_snapshot": None,
             }):
            payload, _, _, _ = match_builder.estructurar_datos_para_apuestas(
                m, meta_immortal=meta_imm, meta_pro=meta_pro, serie_manual=None, estado_patch=ESTADO_PATCH_MOCK,
            )

        all_lineup = payload["teams"][0]["lineup"] + payload["teams"][1]["lineup"]
        target = next(p for p in all_lineup if p["hero"] == first_hero_name)
        hpr = target["hero_pro_30d_rolling"]
        self.assertEqual(hpr["wilson_95"], stats.wilson_ci_95(36, 60))
        self.assertEqual(hpr["reliability"], "SOLIDA")
        self.assertEqual(hpr["wins"], 36)
        him = target["hero_immortal_meta"]
        self.assertIsNotNone(him)
        self.assertEqual(him["source"], "stratz_immortal")
        self.assertEqual(him["games_24h"], 200)
        self.assertEqual(him["games_7d"], 1000)
        self.assertEqual(him["blended_wr"], 54.0)
        self.assertEqual(him["wilson_ref"], "7d")
        self.assertEqual(him["reliability"], "SOLIDA")
        other = next(p for p in all_lineup if p["hero"] != first_hero_name)
        self.assertIsNone(other["hero_pro_30d_rolling"]["wilson_95"])
        self.assertIsNone(other["hero_pro_30d_rolling"]["ranking_picks"])
        self.assertIsNone(other["hero_pro_30d_rolling"]["ranking_disputa"])
        self.assertEqual(other["hero_pro_30d_rolling"]["wins"], 0)
        self.assertEqual(other["hero_pro_30d_rolling"]["reliability"], "NO_FIABLE")
        self.assertIsNone(other["hero_immortal_meta"])
        self.assertEqual(find_prohibited_keys_recursive(payload), [])

    def test_20_draft_matchups_all_counters_vs_preserves_full_5v5(self):
        rad = [{"hero_id": i, "heroe": f"Rad{i}"} for i in range(1, 6)]
        dire = [{"hero_id": i, "heroe": f"Dire{i}"} for i in range(11, 16)]

        # Create 8 notable counter pairs where Dire11 is countered by 3 Radiant heroes (Rad1, Rad2, Rad3)
        pairs = [
            (1, 11, 5.1), (2, 11, 4.5), (3, 11, 3.8),
            (1, 12, 4.2), (2, 12, 3.6), (3, 12, 3.1),
            (4, 13, 2.9), (5, 14, 2.4),
        ]
        orig_cache = copy.deepcopy(draft_matchups._CACHE_MATCHUPS_STRATZ)
        try:
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            import time as _t
            now = _t.time()
            for r_id in range(1, 6):
                draft_matchups._CACHE_MATCHUPS_STRATZ[r_id] = {"ts": now, "vs": {}, "with": {}}
            for d_id in range(11, 16):
                draft_matchups._CACHE_MATCHUPS_STRATZ[d_id] = {"ts": now, "vs": {}, "with": {}}
            for r_id, d_id, syn in pairs:
                draft_matchups._CACHE_MATCHUPS_STRATZ[r_id]["vs"][d_id] = {
                    "matchCount": 400, "winCount": 220, "wr_matchup": 55.0, "synergy": syn, "origen": "stratz",
                }
                draft_matchups._CACHE_MATCHUPS_STRATZ[d_id]["vs"][r_id] = {
                    "matchCount": 400, "winCount": 180, "wr_matchup": 45.0, "synergy": -syn, "origen": "stratz",
                }

            # Add neutral entry for Dire15 so all 10 heroes satisfy cache hit check
            draft_matchups._CACHE_MATCHUPS_STRATZ[5]["vs"][15] = {
                "matchCount": 400, "winCount": 200, "wr_matchup": 50.0, "synergy": 0.2, "origen": "stratz",
            }
            draft_matchups._CACHE_MATCHUPS_STRATZ[15]["vs"][5] = {
                "matchCount": 400, "winCount": 200, "wr_matchup": 50.0, "synergy": -0.2, "origen": "stratz",
            }

            with patch.object(draft_matchups.config, "STRATZ_API_KEY", "test-key"):
                res = draft_matchups.construir_draft_matchups_stratz(rad, dire)

            self.assertIsNotNone(res)
            self.assertNotIn("notable_counters_vs", res)
            self.assertNotIn("all_counters_vs", res)
            self.assertEqual(len(res["counters_vs"]), 8)
            notables = [c for c in res["counters_vs"] if c.get("top_notable") is True]
            self.assertEqual(len(notables), 6)
            dire11_all = [c for c in res["counters_vs"] if c["target_hero"] == "Dire11"]
            dire11_notable = [c for c in notables if c["target_hero"] == "Dire11"]
            self.assertEqual(len(dire11_all), 3)
            self.assertEqual(len(dire11_notable), 2)
            for c in res["counters_vs"]:
                self.assertNotIn("advantage", c)
            self.assertEqual(find_prohibited_keys_recursive(res), [])
        finally:
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            draft_matchups._CACHE_MATCHUPS_STRATZ.update(orig_cache)

    def test_paridad_offline_exacta_v1_vs_v2(self):
        v1_path = os.path.join(os.path.dirname(V2_ROOT), "extractor_dota.py")
        if not os.path.isfile(v1_path):
            self.skipTest("extractor_dota.py no encontrado en directorio padre")

        prev_dont_write = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec = importlib.util.spec_from_file_location("v1_extractor_dota_readonly", v1_path)
            v1_mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(v1_mod)
        finally:
            sys.dont_write_bytecode = prev_dont_write

        orig_v1_cache = copy.deepcopy(v1_mod._PATCH_CACHE_DATA)
        try:
            cache_compartido = copy.deepcopy(PATCH_CACHE_MOCK)
            v1_mod._PATCH_CACHE_DATA = copy.deepcopy(cache_compartido)
            patch_sync._PATCH_CACHE_DATA = copy.deepcopy(cache_compartido)

            mock_largo_mech = [
                {"ability": "Encore", "behavior": "Unit Target / AoE", "damage_type": "Magical", "pierces_bkb": "No", "summary": "Test"}
            ]
            mock_steam = {
                "matched_game": False,
                "steam_live_status": "delayed_snapshot",
                "steam_delay_sec": 894,
                "pick_order_source": "unavailable",
                "pick_order_by_team": None,
                "team_pick_order_by_hid": {},
                "heroes_live": None,
                "nw_distribution": None,
                "steam_delayed_snapshot": {
                    "snapshot_type": "mid_late_confirmed_builds",
                    "snapshot_game_time": "15:31",
                    "delay_sec": 894,
                    "confirmed_builds": [{"side": "Radiant", "pos": 1, "hero": "Alchemist", "lvl": 14, "nw": 9500, "kda": "3/1/4", "completed_items": ["Radiance"]}],
                },
            }
            mock_matchups = {
                "source": "stratz_divine_immortal",
                "caveat": "test",
                "notable_counters_vs": [],
                "notable_synergies_with": [],
            }

            schema3, schema4 = build_10_heroes_193749()
            m_plus_v1, _, _ = v1_mod._consolidar_objetos_cyberscore([build_base_match_dict(schema3), schema4], "193749")
            m_plus_v2, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([build_base_match_dict(schema3), schema4], "193749")

            m_delayed_v1 = build_base_match_dict(schema3)
            m_delayed_v1["roshan_state"] = False
            m_delayed_v1["roshan_state_end_seconds"] = 262
            m_delayed_v2 = copy.deepcopy(m_delayed_v1)

            for m_v1, m_v2 in ((m_plus_v1, m_plus_v2), (m_delayed_v1, m_delayed_v2)):
                with patch.object(v1_mod, "construir_draft_matchups_stratz", return_value=mock_matchups), \
                     patch.object(v1_mod, "obtener_hero_ability_reference", return_value=mock_largo_mech), \
                     patch.object(v1_mod, "enriquecer_con_steam_live", return_value=copy.deepcopy(mock_steam)):
                    res_v1 = v1_mod.estructurar_datos_para_apuestas(m_v1, {}, {}, None, copy.deepcopy(ESTADO_PATCH_MOCK))

                with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=mock_matchups), \
                     patch.object(patch_sync, "obtener_hero_ability_reference", return_value=mock_largo_mech), \
                     patch.object(match_builder, "enriquecer_con_steam_live", return_value=copy.deepcopy(mock_steam)):
                    res_v2 = match_builder.estructurar_datos_para_apuestas(m_v2, {}, {}, None, copy.deepcopy(ESTADO_PATCH_MOCK))

                self.assertEqual(res_v1[2], res_v2[2])
                self.assertEqual(res_v1[3], res_v2[3])

                # Validar explícitamente campos nuevos/corregidos de v2 (2.2.0) antes de normalizar para diff contra v1 legado
                meta_v2 = res_v2[0]["meta_context"]
                self.assertEqual(meta_v2["schema_version"], "2.2.0")
                self.assertRegex(meta_v2["extracted_at_utc"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
                self.assertIsInstance(meta_v2["missing_signals"], list)
                self.assertIsNone(meta_v2["feed_delay_sec"])
                self.assertIn(meta_v2["steam_live_status"], ("delayed_snapshot", "superseded_by_cyberscore_live_plus"))
                self.assertIn(meta_v2["match_stage"], ("live", "paused", "ended", "pre_draft", "post_draft", "pre_horn"))

                ls_v2 = res_v2[0]["live_state"]
                self.assertEqual(ls_v2["gold_lead"]["radiant_diff"], 4044)
                self.assertEqual(ls_v2["gold_lead"]["peak_dire"], {"diff": -664, "time": "10:00"})
                self.assertNotIn("summary", ls_v2["gold_lead"])
                self.assertNotIn("trend_3m", ls_v2["gold_lead"])
                self.assertIn("trend_3m_radiant_diff", ls_v2["gold_lead"])
                self.assertIn("aegis_holder", ls_v2["objectives"])
                self.assertIn("gem_holders", ls_v2["objectives"])
                self.assertIn("aegis_active", ls_v2["objectives"]["roshan"])
                self.assertIn("buyback_summary", ls_v2)
                if "roshan_state_end_seconds" in ls_v2["objectives"]["roshan"]:
                    self.assertEqual(ls_v2["objectives"]["roshan"]["timer_remaining_sec"], 262)

                h2h_v2 = res_v2[0]["head_to_head"]
                self.assertIn("wilson_95", h2h_v2)
                self.assertEqual(h2h_v2["reliability"], "NO_FIABLE")
                self.assertTrue(h2h_v2.get("all_current_cycle"))

                teams_v2 = res_v2[0]["teams"]
                self.assertEqual(len(teams_v2), 2)
                total_heroes = 0
                for team in teams_v2:
                    self.assertIn("wilson_95", team["recent_form"])
                    self.assertEqual(team["recent_form"]["reliability"], "NO_FIABLE")
                    self.assertTrue(team["recent_form"].get("all_current_cycle"))
                    lineup = team["lineup"]
                    self.assertEqual(len(lineup), 5)
                    for player in lineup:
                        self.assertNotIn("team_pick_order", player)
                        hpr = player["hero_pro_30d_rolling"]
                        self.assertIsNone(hpr["wilson_95"])
                        self.assertIsNone(hpr["ranking_picks"])
                        self.assertIsNone(hpr["ranking_disputa"])
                        self.assertEqual(hpr["wins"], 0)
                        self.assertEqual(hpr["reliability"], "NO_FIABLE")
                        self.assertIsNone(player["hero_immortal_meta"])
                        total_heroes += 1
                self.assertEqual(total_heroes, 10)

                # Normalizar únicamente mejoras/fixes intencionales de Fase 1+2 para comparar paridad residual vs v1
                ctx_v1_norm = dict(res_v1[1])
                ctx_v2_norm = dict(res_v2[1])
                ctx_v2_norm["gold_summary"] = ctx_v1_norm["gold_summary"]
                ctx_v2_norm["steam_live_status"] = ctx_v1_norm["steam_live_status"]
                self.assertEqual(ctx_v1_norm, ctx_v2_norm)

                v2_norm = copy.deepcopy(res_v2[0])
                v2_norm["meta_context"].pop("schema_version", None)
                v2_norm["meta_context"].pop("extracted_at_utc", None)
                v2_norm["meta_context"].pop("missing_signals", None)
                v2_norm["meta_context"].pop("match_stage", None)
                v2_norm["meta_context"]["feed_delay_sec"] = res_v1[0]["meta_context"]["feed_delay_sec"]
                v2_norm["meta_context"]["steam_live_status"] = res_v1[0]["meta_context"]["steam_live_status"]
                v2_norm["draft_meta"].pop("lane_matchups", None)
                v2_norm["head_to_head"].pop("wilson_95", None)
                v2_norm["head_to_head"].pop("reliability", None)
                v2_norm["head_to_head"].pop("all_current_cycle", None)
                v2_norm["head_to_head"]["current_cycle_record"] = "0W - 0L"
                v2_norm["head_to_head"]["current_cycle_n"] = 0
                v2_norm["head_to_head"]["current_cycle_eb_wr"] = 50.0
                for team in v2_norm["teams"]:
                    team["recent_form"].pop("wilson_95", None)
                    team["recent_form"].pop("reliability", None)
                    team["recent_form"].pop("all_current_cycle", None)
                    team["recent_form"]["current_cycle_record"] = "0W - 0L"
                    team["recent_form"]["current_cycle_n"] = 0
                    team["recent_form"]["current_cycle_eb_wr"] = 50.0
                    for player in team["lineup"]:
                        player["team_pick_order"] = None
                        hpr = player["hero_pro_30d_rolling"]
                        hpr.pop("wilson_95", None)
                        hpr.pop("reliability", None)
                        hpr.pop("wins", None)
                        hpr["ranking_picks"] = 999
                        hpr["ranking_disputa"] = 999
                        player.pop("hero_immortal_meta", None)
                if v2_norm.get("patch_grounding") and res_v1[0].get("patch_grounding"):
                    v2_pg = v2_norm["patch_grounding"]["new_hero_mechanics"]
                    v1_pg = res_v1[0]["patch_grounding"]["new_hero_mechanics"]
                    if "Largo" in v2_pg and "Largo" in v1_pg:
                        self.assertEqual(v2_pg["Largo"], ["Encore [Unit Target / AoE | Magical | BKB: No]: Test"])
                        v2_pg["Largo"] = copy.deepcopy(v1_pg["Largo"])
                if v2_norm.get("live_state") and res_v1[0].get("live_state"):
                    v2_norm["live_state"]["gold_lead"] = copy.deepcopy(res_v1[0]["live_state"]["gold_lead"])
                    v2_norm["live_state"]["structures"] = copy.deepcopy(res_v1[0]["live_state"]["structures"])
                    v2_norm["live_state"]["objectives"].pop("aegis_holder", None)
                    v2_norm["live_state"]["objectives"].pop("gem_holders", None)
                    v2_norm["live_state"]["objectives"]["roshan"].pop("aegis_active", None)
                    v2_norm["live_state"].pop("buyback_summary", None)
                    if "xp_lead" in v2_norm["live_state"] and "xp_lead" in res_v1[0]["live_state"]:
                        v2_norm["live_state"]["xp_lead"] = copy.deepcopy(res_v1[0]["live_state"]["xp_lead"])
                    v2_norm["live_state"]["objectives"]["roshan"].pop("timer_remaining_sec", None)
                    v2_norm["live_state"]["objectives"]["roshan"].pop("timer_meaning", None)
                    if "steam_delayed_snapshot" not in v2_norm["live_state"]:
                        v2_norm["live_state"]["steam_delayed_snapshot"] = None
                    if res_v1[0]["live_state"].get("heroes_live") and v2_norm["live_state"].get("heroes_live"):
                        v2_norm["live_state"]["heroes_live"] = copy.deepcopy(res_v1[0]["live_state"]["heroes_live"])
                        v2_norm["live_state"]["nw_distribution"] = copy.deepcopy(res_v1[0]["live_state"]["nw_distribution"])
                        v2_norm["live_state"]["team_totals_live"] = copy.deepcopy(res_v1[0]["live_state"]["team_totals_live"])

                self.assertEqual(res_v1[0], v2_norm)
                self.assertEqual(
                    json.dumps(res_v1[0], ensure_ascii=False, sort_keys=True),
                    json.dumps(v2_norm, ensure_ascii=False, sort_keys=True),
                )
        finally:
            v1_mod._PATCH_CACHE_DATA = orig_v1_cache

    def test_21_match_builder_omite_total_lvl_sintetico_en_case_195857(self):
        """Regresión caso 195857: team_totals_live no debe emitir radiant_total_lvl=5 cuando lvl es sintético."""
        schema3, _ = build_10_heroes_193749()
        for pk in schema3:
            pk["level"] = 1
            pk["gpm"] = 0
            pk["gold"] = 0
            pk["networth"] = 2800
            pk["kills"] = 1
            pk["deaths"] = 1
            pk["assists"] = 1
        m = build_base_match_dict(schema3, match_id=195857)
        m["game_time"] = 400
        with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
             patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[]), \
             patch.object(match_builder, "enriquecer_con_steam_live", return_value={
                 "matched_game": False,
                 "steam_live_status": "initializing",
                 "pick_order_source": "unavailable",
                 "pick_order_by_team": None,
                 "team_pick_order_by_hid": {},
                 "heroes_live": None,
                 "nw_distribution": None,
                 "steam_delayed_snapshot": None,
             }):
            payload, _, _, _ = match_builder.estructurar_datos_para_apuestas(
                m, {}, {}, None, ESTADO_PATCH_MOCK
            )

        ls = payload["live_state"]
        self.assertIsNotNone(ls)
        for h in ls["heroes_live"]:
            self.assertNotIn("lvl", h)
            self.assertNotIn("gpm", h)
            self.assertNotIn("gold", h)
        ttl = ls["team_totals_live"]
        self.assertEqual(ttl["radiant_nw"], 14000)
        self.assertNotIn("radiant_total_lvl", ttl)
        self.assertNotIn("dire_total_lvl", ttl)
        self.assertNotIn("lvl_diff_radiant", ttl)

    def test_22_pre_horn_reloj_cero_con_torres_llenas_es_inactivo(self):
        schema3, _ = build_10_heroes_193749()
        for pk in schema3:
            pk["networth"] = 0
            pk["level"] = 1
            pk["kills"] = 0
            pk["deaths"] = 0
            pk["assists"] = 0
            pk["gpm"] = 0
            pk["gold"] = 600
        m = build_base_match_dict(schema3, match_id=196999)
        m["game_time"] = 0
        m["score_team_radiant"] = 0
        m["score_team_dire"] = 0
        m["networth"] = []
        m["towers_state"] = [{"value_radiant": "11111111111", "value_dire": "11111111111"}]
        m["team_radiant"] = {"id": 44348, "name": "A", "slug": "a"}
        m["team_dire"] = {"id": 674, "name": "B", "slug": "b"}
        payload, _, _, _ = self._run_estructurar_offline(m)
        self.assertEqual(payload["meta_context"]["mode"], "pre_match_post_draft")
        self.assertIsNone(payload["live_state"])
        self.assertIsNone(payload["teams"][0]["season_record"])
        self.assertIsNone(payload["meta_context"]["feed_delay_sec"])
        self.assertIn("pick_order", payload["meta_context"]["missing_signals"])
        self.assertIn("hero_immortal_meta", payload["meta_context"]["missing_signals"])

    def test_23_achievements_whitelist_bloquea_first_blood_y_desconocidos(self):
        schema3, _ = build_10_heroes_193749()
        m = build_base_match_dict(schema3, match_id=196998)
        m["achievements"] = {
            "first_blood": "radiant",
            "first_10kills": "dire",
            "bookmaker_promo": "spam",
            "first_roshan": "radiant",
        }
        payload, _, _, _ = self._run_estructurar_offline(m)
        obj = payload["live_state"]["objectives"]
        self.assertIn("first_10kills", obj)
        self.assertNotIn("first_blood", obj)
        self.assertNotIn("bookmaker_promo", obj)
        self.assertEqual(find_prohibited_keys_recursive(payload), [])

    def test_24_obtener_meta_ranked_immortal_usa_query_immortal_y_retry(self):
        from core import meta_apis

        calls = []

        class FakeResp:
            def __init__(self, code, data=None, text=""):
                self.status_code = code
                self._data = data
                self.text = text

            def json(self):
                return self._data

        def fake_post(_url, json=None, **_kwargs):
            calls.append(json["query"])
            if len(calls) == 1:
                return FakeResp(429, text="rate limit")
            return FakeResp(200, data={
                "data": {
                    "constants": {
                        "gameVersions": [{"id": 180, "name": "7.42a", "asOfDateTime": 1765000000}],
                        "heroes": [{"id": 13, "displayName": "Puck"}],
                        "abilities": [],
                    },
                    "heroStats": {
                        "winDay": [{"heroId": 13, "day": 1765900000, "matchCount": 300, "winCount": 165}],
                        "winWeek": [{"heroId": 13, "week": 1765800000, "matchCount": 2000, "winCount": 1080}],
                    },
                }
            })

        from core.logger import LogCollector
        collector = LogCollector()
        with patch.object(meta_apis.config, "STRATZ_API_KEY", "test-key"), \
             patch.object(meta_apis.config, "CONSULTAR_META_IMMORTAL_STRATZ", True), \
             patch("core.meta_apis.requests.post", side_effect=fake_post), \
             patch("core.meta_apis.time.sleep", return_value=None):
            res = meta_apis.obtener_meta_ranked_immortal(estado_patch=ESTADO_PATCH_MOCK, log_cb=collector)

        self.assertEqual(len(calls), 2)
        self.assertIn("winDay", calls[0])
        self.assertIn("winWeek", calls[1])
        self.assertEqual(res["puck"]["partidas_24h"], 300)
        self.assertEqual(res["puck"]["wins_24h"], 165)
        self.assertEqual(res["puck"]["partidas_semana"], 2000)
        self.assertEqual(res["puck"]["wins_semana"], 1080)
        self.assertTrue(any("1/1 héroes con volumen 24h/7d" in m for m in collector.messages))

    def test_25_draft_matchups_retry_opendota_fallback_y_min_muestra(self):
        rad = [{"hero_id": 1, "heroe": "Anti-Mage", "wr_base_immortal": 50.0}]
        dire = [{"hero_id": 2, "heroe": "Axe", "wr_base_immortal": 50.0}]
        orig_cache = copy.deepcopy(draft_matchups._CACHE_MATCHUPS_STRATZ)
        try:
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            od_mock = {
                1: {"vs": {2: {"matchCount": 150, "winCount": 87, "wr_matchup": 58.0, "origen": "opendota"}}, "with": {}},
                2: {"vs": {1: {"matchCount": 150, "winCount": 63, "wr_matchup": 42.0, "origen": "opendota"}}, "with": {}},
            }
            with patch.object(draft_matchups.config, "STRATZ_API_KEY", "test-key"), \
                 patch.object(draft_matchups.config, "MIN_MUESTRA_MATCHUP", 120), \
                 patch.object(draft_matchups, "consultar_lote_stratz_matchups", return_value=(False, {}, 0.0, True)) as mock_stz, \
                 patch.object(draft_matchups, "_obtener_matchups_fallback_opendota", return_value=od_mock) as mock_od:
                res = draft_matchups.construir_draft_matchups_stratz(rad, dire)

            mock_stz.assert_called()
            mock_od.assert_called_once()
            self.assertIsNotNone(res)
            self.assertEqual(res["source"], "opendota_fallback")
            self.assertEqual(len(res["counters_vs"]), 1)
            self.assertTrue(res["counters_vs"][0]["top_notable"])
            self.assertEqual(res["counters_vs"][0]["matches"], 150)
        finally:
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            draft_matchups._CACHE_MATCHUPS_STRATZ.update(orig_cache)

    def test_26_series_odds_none_kills_y_duracion_timeseconds_y_disco(self):
        import tempfile
        from core import series_odds

        with tempfile.TemporaryDirectory() as tmpdir:
            prev_path = os.path.join(tmpdir, "analisis_ia_A_vs_B_555.json")
            with open(prev_path, "w", encoding="utf-8") as fh:
                json.dump({"meta_context": {"mode": "live"}, "live_state": {"game_time": "31:08"}}, fh)

            match = {
                "game_map_number": 2,
                "status": "upcoming",
                "related_matches": [
                    {
                        "id": 555, "game_map_number": 1, "status": "ended", "winner": "radiant",
                        "team_radiant_id": 1, "team_dire_id": 2,
                        "score_team_radiant": 25, "score_team_dire": 10,
                    },
                    {
                        "id": 556, "game_map_number": 2, "status": "ended", "winner": "dire",
                        "team_radiant_id": 2, "team_dire_id": 1,
                        "score_team_radiant": 10, "score_team_dire": 20,
                        "networth": [{"timeSeconds": 1820, "networth": -3000}],
                    },
                    {
                        "id": 557, "game_map_number": 3, "status": "upcoming", "winner": None,
                        "team_radiant_id": 1, "team_dire_id": 2,
                        "score_team_radiant": None, "score_team_dire": None,
                    },
                ],
            }
            with patch.object(series_odds.config, "CARPETA_DESTINO", tmpdir):
                _, _, _, maps = series_odds.resolver_serie_y_mapas(match, 1, 2, "Team A", "Team B")

            self.assertEqual(maps[0]["duracion"], "31:08")
            self.assertEqual(maps[0]["duracion_fuente"], "ultimo_snapshot_live")
            self.assertEqual(maps[1]["duracion"], "30:20")
            self.assertIsNone(maps[2]["marcador_kills"])

    def test_27_omite_steam_delayed_snapshot_en_initializing_y_too_early(self):
        schema3, _ = build_10_heroes_193749()
        m = build_base_match_dict(schema3, match_id=195805)
        for status_val in ("initializing", "too_early_snapshot"):
            with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
                 patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[]), \
                 patch.object(match_builder, "enriquecer_con_steam_live", return_value={
                     "matched_game": False,
                     "steam_live_status": status_val,
                     "steam_delay_sec": 0,
                     "pick_order_source": "unavailable",
                     "pick_order_by_team": None,
                     "team_pick_order_by_hid": {},
                     "heroes_live": None,
                     "nw_distribution": None,
                     "steam_delayed_snapshot": None,
                 }):
                payload, _, _, _ = match_builder.estructurar_datos_para_apuestas(
                    m, {}, {}, None, ESTADO_PATCH_MOCK
                )
            self.assertEqual(payload["meta_context"]["steam_live_status"], status_val)
            self.assertIsNone(payload["meta_context"]["feed_delay_sec"])
            self.assertNotIn("steam_delayed_snapshot", payload["live_state"])

    def test_28_lane_matchups_incluye_mid_con_synergy_baja(self):
        rad = [
            {"hero_id": 1, "heroe": "Anti-Mage", "pos": 1, "wr_base_immortal": 51.9, "wr_base_immortal_real": 51.9},
            {"hero_id": 13, "heroe": "Puck", "pos": 2, "wr_base_immortal": 50.0},
            {"hero_id": 2, "heroe": "Axe", "pos": 3, "wr_base_immortal": 50.0},
            {"hero_id": 3, "heroe": "Bane", "pos": 4, "wr_base_immortal": 50.0},
            {"hero_id": 4, "heroe": "Oracle", "pos": 5, "wr_base_immortal": 50.0},
        ]
        dire = [
            {"hero_id": 11, "heroe": "Phantom Assassin", "pos": 1, "wr_base_immortal": 50.0},
            {"hero_id": 14, "heroe": "Void Spirit", "pos": 2, "wr_base_immortal": 50.0},
            {"hero_id": 12, "heroe": "Centaur", "pos": 3, "wr_base_immortal": 50.0},
            {"hero_id": 15, "heroe": "Tusk", "pos": 4, "wr_base_immortal": 50.0},
            {"hero_id": 16, "heroe": "Crystal Maiden", "pos": 5, "wr_base_immortal": 50.0},
        ]
        orig_cache = copy.deepcopy(draft_matchups._CACHE_MATCHUPS_STRATZ)
        try:
            import time as _t
            now = _t.time()
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            for h in rad + dire:
                draft_matchups._CACHE_MATCHUPS_STRATZ[h["hero_id"]] = {"ts": now, "vs": {}, "with": {}}
            # Mid 1v1 has abs(synergy) < 2.0 (0.85) — must still appear in lane_matchups!
            draft_matchups._CACHE_MATCHUPS_STRATZ[13]["vs"][14] = {
                "matchCount": 600, "winCount": 306, "wr_matchup": 51.0, "synergy": 0.85, "origen": "stratz",
            }
            draft_matchups._CACHE_MATCHUPS_STRATZ[14]["vs"][13] = {
                "matchCount": 600, "winCount": 294, "wr_matchup": 49.0, "synergy": -0.85, "origen": "stratz",
            }
            draft_matchups._CACHE_MATCHUPS_STRATZ[1]["vs"][12] = {
                "matchCount": 400, "winCount": 220, "wr_matchup": 55.0, "synergy": 3.1, "origen": "stratz",
            }
            with patch.object(draft_matchups.config, "STRATZ_API_KEY", "test-key"), \
                 patch.object(draft_matchups, "consultar_lote_stratz_matchups", return_value=(False, {}, 0.0, True)), \
                 patch.object(draft_matchups, "_obtener_matchups_fallback_opendota", return_value={}):
                dm_res = draft_matchups.construir_draft_matchups_stratz(rad, dire)
            self.assertEqual(dm_res["counters_vs"][0]["counter_base_wr"], 51.9)
            lm = draft_matchups.construir_lane_matchups(rad, dire, min_muestra=120)
            self.assertIsNotNone(lm)
            self.assertEqual(lm["mid_1v1"]["radiant"], "Puck")
            self.assertEqual(lm["mid_1v1"]["dire"], "Void Spirit")
            self.assertEqual(lm["mid_1v1"]["stratz_1v1"]["radiant_synergy"], 0.85)
            self.assertEqual(lm["mid_1v1"]["stratz_1v1"]["matches"], 600)
            self.assertEqual(lm["radiant_safe_vs_dire_off"]["radiant"], ["Anti-Mage", "Oracle"])
            self.assertEqual(lm["radiant_safe_vs_dire_off"]["dire"], ["Centaur", "Tusk"])
            self.assertEqual(lm["radiant_safe_vs_dire_off"]["carry_vs_offlaner"]["radiant_synergy"], 3.1)
            self.assertIsNone(lm["dire_safe_vs_radiant_off"]["carry_vs_offlaner"])
        finally:
            draft_matchups._CACHE_MATCHUPS_STRATZ.clear()
            draft_matchups._CACHE_MATCHUPS_STRATZ.update(orig_cache)

    def test_29_aegis_gem_core_nw_buyback_structures_match_stage_y_wilson_ref(self):
        schema3, schema4 = build_10_heroes_193749()
        # Give Radiant pos 1 Aegis + Gem, Dire pos 5 dead without BB, Radiant cores BB ready
        schema4[0]["items"].append({"slot": 6, "game_item": {"id": 117, "name": "Aegis of the Immortal", "is_neutral": False}})
        schema4[1]["items"].append({"slot": 6, "game_item": {"id": 30, "name": "Gem of True Sight", "is_neutral": False}})
        schema4[0]["buyback_cost"], schema4[0]["buyback_cooldown"], schema4[0]["gold"] = 1000, 0, 2000
        schema4[1]["buyback_cost"], schema4[1]["buyback_cooldown"], schema4[1]["gold"] = 1000, 0, 1500
        schema4[5]["buyback_cost"], schema4[5]["buyback_cooldown"], schema4[5]["gold"] = 1000, 120, 500
        schema4[5]["respawn_seconds"] = 48

        m = build_base_match_dict(schema3, match_id=193749)
        m["status"] = "online"
        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([m, schema4], "193749")

        # Day 5 patch -> wilson_ref should be "24h" when games_24h >= MIN_MUESTRA_24H_IMMORTAL
        estado_early = dict(ESTADO_PATCH_MOCK, patch_age_days=5, major_patch_age_days=5)
        first_hero = schema3[0]["hero"]["name"]
        meta_imm = {
            stats.normalizar_texto(first_hero): {
                "hero_id": schema3[0]["hero"]["id_steam"],
                "wr_24h": 54.0, "wins_24h": 108, "partidas_24h": 200,
                "wr_semana": 52.0, "wins_semana": 520, "partidas_semana": 1000,
                "winrate": 52.0, "winrate_combinado": 53.7,
            }
        }
        with patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
             patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[]), \
             patch.object(match_builder, "enriquecer_con_steam_live", return_value={
                 "matched_game": False, "steam_live_status": "unavailable",
                 "pick_order_source": "unavailable", "pick_order_by_team": None,
                 "team_pick_order_by_hid": {}, "heroes_live": None, "nw_distribution": None,
                 "steam_delayed_snapshot": None,
             }):
            payload, _, _, _ = match_builder.estructurar_datos_para_apuestas(dm, meta_imm, {}, None, estado_early)

        self.assertEqual(payload["meta_context"]["schema_version"], "2.2.0")
        self.assertEqual(payload["meta_context"]["match_stage"], "live")
        ls = payload["live_state"]
        self.assertIsInstance(ls["structures"]["radiant"]["top"], dict)
        self.assertIn("towers", ls["structures"]["radiant"]["top"])
        self.assertIn("rax", ls["structures"]["radiant"]["top"])
        self.assertIsInstance(ls["structures"]["radiant"]["ancient"], list)
        self.assertTrue(ls["objectives"]["roshan"]["aegis_active"])
        self.assertIn("(Radiant)", ls["objectives"]["aegis_holder"])
        self.assertEqual(len(ls["objectives"]["gem_holders"]), 1)
        ttl = ls["team_totals_live"]
        self.assertIn("radiant_core_nw", ttl)
        self.assertIn("dire_core_nw", ttl)
        self.assertEqual(ttl["core_nw_diff_radiant"], ttl["radiant_core_nw"] - ttl["dire_core_nw"])
        bb = ls["buyback_summary"]
        expected_rad_core = sum(1 for h in ls["heroes_live"] if h["side"] == "Radiant" and h.get("pos") in (1, 2, 3) and h.get("buyback_ready") is True)
        expected_dir_core = sum(1 for h in ls["heroes_live"] if h["side"] == "Dire" and h.get("pos") in (1, 2, 3) and h.get("buyback_ready") is True)
        expected_rad_tot = sum(1 for h in ls["heroes_live"] if h["side"] == "Radiant" and h.get("buyback_ready") is True)
        expected_dir_tot = sum(1 for h in ls["heroes_live"] if h["side"] == "Dire" and h.get("buyback_ready") is True)
        self.assertEqual(bb["radiant_core_bb_ready"], expected_rad_core)
        self.assertEqual(bb["dire_core_bb_ready"], expected_dir_core)
        self.assertEqual(bb["radiant_total_bb_ready"], expected_rad_tot)
        self.assertEqual(bb["dire_total_bb_ready"], expected_dir_tot)
        self.assertTrue(any(d["respawn_sec"] == 48 for d in bb["dead_heroes_no_bb"]))

        target_h = next(p for p in (payload["teams"][0]["lineup"] + payload["teams"][1]["lineup"]) if p["hero"] == first_hero)
        self.assertEqual(target_h["hero_immortal_meta"]["wilson_ref"], "24h")
        self.assertEqual(target_h["hero_immortal_meta"]["wilson_95"], stats.wilson_ci_95(108, 200))
        self.assertEqual(target_h["hero_immortal_meta"]["reliability"], stats.clasificar_fiabilidad(200))
        self.assertEqual(find_prohibited_keys_recursive(payload), [])

        # Without buyback_ready data -> counts must be None (no false zeros)
        m_no_bb = build_base_match_dict(schema3, match_id=193750)
        for pk in m_no_bb["picks"]:
            pk.pop("buyback_cost", None)
            pk.pop("buyback_cooldown", None)
            pk.pop("gold", None)
        m_no_bb["status"] = "pause"
        payload_nobb, _, _, _ = self._run_estructurar_offline(m_no_bb)
        self.assertEqual(payload_nobb["meta_context"]["match_stage"], "paused")
        bb_nobb = payload_nobb["live_state"]["buyback_summary"]
        self.assertIsNone(bb_nobb["radiant_core_bb_ready"])
        self.assertIsNone(bb_nobb["dire_core_bb_ready"])
        self.assertIsNone(bb_nobb["radiant_total_bb_ready"])
        self.assertIsNone(bb_nobb["dire_total_bb_ready"])
        self.assertEqual(bb_nobb["dead_heroes_no_bb"], [])

        # pre_draft (<10 picks) and pre_horn (10 picks, clock 0)
        m_pre_draft = build_base_match_dict(schema3[:6], match_id=193751)
        m_pre_draft["status"] = "upcoming"
        m_pre_draft["game_time"] = None
        m_pre_draft["networth"] = []
        p_pd, _, _, _ = self._run_estructurar_offline(m_pre_draft)
        self.assertEqual(p_pd["meta_context"]["match_stage"], "pre_draft")

        m_pre_horn = build_base_match_dict(schema3, match_id=193752)
        for pk in m_pre_horn["picks"]:
            pk["networth"] = 0
            pk["kills"] = pk["deaths"] = pk["assists"] = 0
        m_pre_horn["status"] = "online"
        m_pre_horn["game_time"] = 0
        m_pre_horn["score_team_radiant"] = m_pre_horn["score_team_dire"] = 0
        m_pre_horn["networth"] = []
        p_ph, _, _, _ = self._run_estructurar_offline(m_pre_horn)
        self.assertEqual(p_ph["meta_context"]["match_stage"], "pre_horn")


if __name__ == "__main__":
    unittest.main()
