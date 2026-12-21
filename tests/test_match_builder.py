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
        self.assertEqual(payload["live_state"]["objectives"]["roshan"]["roshan_status"], "respawning")
        self.assertEqual(payload["live_state"]["objectives"]["roshan"]["roshan_state_end_seconds"], 262)

    def test_14_live_plus_suprime_steam_delayed_snapshot(self):
        schema3, schema4 = build_10_heroes_193749()
        dm, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([build_base_match_dict(schema3), schema4], "193749")
        payload, _, _, _ = self._run_estructurar_offline(dm)
        self.assertEqual(payload["meta_context"]["live_players_source"], "cyberscore_live_plus")
        self.assertIsNone(payload["live_state"]["steam_delayed_snapshot"])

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
        self.assertEqual(largo_pk["networth"], 15110)
        self.assertEqual(largo_pk["gold"], 1690)
        self.assertEqual(len(largo_pk["items"]), 6)

        payload, _, _, _ = self._run_estructurar_offline(dm)
        self.assertEqual(payload["meta_context"]["live_players_source"], "cyberscore_live_plus")
        heroes_live = payload["live_state"]["heroes_live"]
        self.assertEqual(len(heroes_live), 10)

        largo_live = next(h for h in heroes_live if h["hero"] == "Largo")
        self.assertEqual(largo_live["nw"], 15110)
        self.assertIn("Aghanim's Scepter", largo_live["key_items"])
        self.assertIn("Linken's Sphere", largo_live["key_items"])
        self.assertIn("Phase Boots", largo_live["key_items"])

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
                m, meta_immortal={}, meta_pro=meta_pro, serie_manual=None, estado_patch=ESTADO_PATCH_MOCK,
            )

        all_lineup = payload["teams"][0]["lineup"] + payload["teams"][1]["lineup"]
        target = next(p for p in all_lineup if p["hero"] == first_hero_name)
        hpr = target["hero_pro_30d_rolling"]
        self.assertEqual(hpr["wilson_95"], stats.wilson_ci_95(36, 60))
        self.assertEqual(hpr["reliability"], "SOLIDA")
        other = next(p for p in all_lineup if p["hero"] != first_hero_name)
        self.assertEqual(other["hero_pro_30d_rolling"]["wilson_95"], [0.0, 0.0])
        self.assertEqual(other["hero_pro_30d_rolling"]["reliability"], "NO_FIABLE")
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
            self.assertEqual(len(res["notable_counters_vs"]), 6)
            self.assertEqual(len(res["all_counters_vs"]), 8)
            dire11_all = [c for c in res["all_counters_vs"] if c["target_hero"] == "Dire11"]
            dire11_notable = [c for c in res["notable_counters_vs"] if c["target_hero"] == "Dire11"]
            self.assertEqual(len(dire11_all), 3)
            self.assertEqual(len(dire11_notable), 2)
            for c in res["all_counters_vs"]:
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
                self.assertEqual(res_v1[1], res_v2[1])

                teams_v2 = res_v2[0]["teams"]
                self.assertEqual(len(teams_v2), 2)
                total_heroes = 0
                for team in teams_v2:
                    lineup = team["lineup"]
                    self.assertEqual(len(lineup), 5)
                    for player in lineup:
                        hpr = player["hero_pro_30d_rolling"]
                        self.assertIsInstance(hpr.get("wilson_95"), list)
                        self.assertEqual(len(hpr["wilson_95"]), 2)
                        self.assertEqual(hpr["wilson_95"], [0.0, 0.0])
                        self.assertEqual(hpr.get("reliability"), "NO_FIABLE")
                        total_heroes += 1
                self.assertEqual(total_heroes, 10)

                v2_norm = copy.deepcopy(res_v2[0])
                for team in v2_norm["teams"]:
                    for player in team["lineup"]:
                        hpr = player["hero_pro_30d_rolling"]
                        hpr.pop("wilson_95", None)
                        hpr.pop("reliability", None)

                self.assertEqual(res_v1[0], v2_norm)
                self.assertEqual(
                    json.dumps(res_v1[0], ensure_ascii=False),
                    json.dumps(v2_norm, ensure_ascii=False),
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


if __name__ == "__main__":
    unittest.main()
