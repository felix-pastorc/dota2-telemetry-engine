import copy
import json
import unittest
from unittest.mock import patch

from browser import cyberscore_scraper
from core import cyberscore_parser, patch_sync
from tests import (
    PATCH_CACHE_MOCK,
    build_10_heroes_193749,
    build_base_match_dict,
    make_hero_pick_schema3,
    make_schema4_item,
)


class TestCyberScoreParser(unittest.TestCase):
    def setUp(self):
        self._orig_cache = copy.deepcopy(patch_sync._PATCH_CACHE_DATA)
        patch_sync._PATCH_CACHE_DATA = copy.deepcopy(PATCH_CACHE_MOCK)

    def tearDown(self):
        patch_sync._PATCH_CACHE_DATA = self._orig_cache

    def test_03_sanitizar_ciego_elimina_cuotas_y_win_chance(self):
        sucio = {
            "id": 193749,
            "odds": [{"odd_first": 1.8}],
            "win_chance": 62,
            "nested": {"winChance": 55, "bookmaker_id": 2, "cuota_raw": 1.9, "ok": 42},
        }
        limpio = cyberscore_parser._sanitizar_sin_cuotas_ni_win_chance(sucio)
        self.assertEqual(limpio, {"id": 193749, "nested": {"ok": 42}})

    def test_04_deteccion_diccionario_traduccion_ui(self):
        self.assertTrue(cyberscore_parser.es_diccionario_traduccion_ui({"MatchPlayerStatistics": {"kills": "V"}, "MatchStatistics": {}}))
        self.assertTrue(cyberscore_parser.es_diccionario_traduccion_ui({"ArchiveSbFilter": {"stages": {"title": "Etapa del torneo:"}}}))
        self.assertTrue(cyberscore_parser.es_diccionario_traduccion_ui({"tournament": "Torneo", "position": "Posición", "players": "Alineación"}))
        self.assertTrue(cyberscore_parser.es_diccionario_traduccion_ui({"tournament_stage": "Etapa del torneo"}))
        self.assertFalse(cyberscore_parser.es_diccionario_traduccion_ui({"id": 193749, "tournament_stage": "playoffs", "kills": 18}))

    def test_05_curva_xp_recursiva_desde_grafico(self):
        payload = {
            "chart": [
                {"time": "05:00", "timeSeconds": 300, "networth": 200, "xpm": 400, "win_chance": 51},
                {"time": "10:00", "timeSeconds": 600, "networth": 800, "xpm": 1100, "win_chance": 54},
                {"time": "15:00", "timeSeconds": 900, "networth": 1500, "xpm": 1950, "win_chance": 57},
            ]
        }
        serie = cyberscore_parser._extraer_serie_grafico_xp_recursivo(payload)
        self.assertEqual(len(serie), 3)
        self.assertTrue(all("win_chance" not in p for p in serie))
        xp_lead = cyberscore_parser.extraer_curva_xp_cyberscore({"__cyberscore_graph_series__": serie}, "1WIN Team", "Team Liquid")
        self.assertIsNotNone(xp_lead)
        self.assertEqual(xp_lead["radiant_diff"], 1950)
        self.assertEqual(xp_lead["leader"], "1WIN Team")

    def test_06_decodificar_estructuras_en_vivo(self):
        est = cyberscore_parser.decodificar_estructuras_en_vivo({
            "towers_state": [{"value_radiant": "11111111111", "value_dire": "01111111111"}],
            "barracks_state": [{"value_radiant": "111111", "value_dire": "111111"}],
        })
        self.assertIsNotNone(est)
        self.assertEqual(est["towers_remaining"]["radiant"], 11)
        self.assertEqual(est["towers_remaining"]["dire"], 10)
        self.assertEqual(est["barracks_remaining"]["radiant"], 6)

    def test_07_limpiar_falsos_ceros_heroes_live(self):
        heroes = [
            {"side": "Radiant", "pos": 1, "hero": "Alchemist", "nw": 12000, "lh": 0, "dn": 0, "xpm": 0, "xp": 0, "key_items": [], "ult_ready": True, "respawn_sec": 0}
            for _ in range(6)
        ]
        limpios = cyberscore_parser.limpiar_falsos_ceros_heroes_live(heroes, reloj_cs=1200, fuente_live="cyberscore_live")
        for h in limpios:
            for k in ("lh", "dn", "xpm", "key_items", "ult_ready", "respawn_sec", "xp"):
                self.assertNotIn(k, h)

    def test_07b_limpiar_falsos_ceros_early_game(self):
        heroes = [
            {"side": "Radiant", "pos": 1, "hero": "Kez", "lvl": 2, "nw": 1055, "lh": 0, "dn": 0, "xpm": 0, "key_items": []}
            for _ in range(6)
        ]
        limpios = cyberscore_parser.limpiar_falsos_ceros_heroes_live(heroes, reloj_cs=98, fuente_live="cyberscore_live")
        for h in limpios:
            self.assertNotIn("xpm", h)
            self.assertNotIn("lh", h)
            self.assertNotIn("dn", h)

    def test_07c_limpiar_falsos_ceros_gpm_gold_y_lvl_default_en_overview(self):
        """Regresión caso 195857: overview sin lvl/gpm/gold a min 6:40 no debe emitir lvl=1/gpm=0/gold=0."""
        heroes = [
            {
                "side": "Radiant" if i < 5 else "Dire",
                "pos": (i % 5) + 1,
                "hero": f"Hero{i}",
                "lvl": 1,
                "nw": 2500 + (i * 100),
                "kda": "1/1/1",
                "gpm": 0,
                "gold": 0,
                "respawn_sec": 4 if i == 0 else 0,
            }
            for i in range(10)
        ]
        limpios = cyberscore_parser.limpiar_falsos_ceros_heroes_live(
            heroes, reloj_cs=400, fuente_live="cyberscore_live"
        )
        for idx, h in enumerate(limpios):
            self.assertNotIn("lvl", h)
            self.assertNotIn("gpm", h)
            self.assertNotIn("gold", h)
            self.assertGreater(h["nw"], 0)
            if idx == 0:
                self.assertEqual(h["respawn_sec"], 4)
            else:
                self.assertNotIn("respawn_sec", h)

    def test_08_extraer_key_items_filtra_neutral_mochila_y_menores(self):
        p_live = {
            "has_aghs_scepter": True,
            "has_aghs_shard": True,
            "items": [
                {"slot": 6, "game_item": {"id": 184, "name": "Aghanim's Scepter", "is_neutral": False}},
                {"slot": 10, "game_item": {"id": 485, "name": "Safety Bubble", "is_neutral": True}},
                {"slot": 7, "game_item": {"id": 204, "name": "Linken's Sphere", "is_neutral": False}},
                {"slot": 2, "game_item": {"id": 80, "name": "Phase Boots", "is_neutral": False}},
                {"slot": 1, "game_item": {"id": 52, "name": "Magic Wand", "is_neutral": False}},
                {"slot": 4, "game_item": {"id": 20, "name": "Wind Lace", "is_neutral": False}},
                {"slot": 5, "game_item": {"id": 204, "name": "Linken's Sphere", "is_neutral": False}},
            ],
        }
        items = cyberscore_parser._extraer_key_items_cyberscore(p_live, patch_sync._PATCH_CACHE_DATA["items_by_id"])
        self.assertEqual(items, ["Phase Boots", "Linken's Sphere", "Aghanim's Scepter", "Aghanim's Shard"])
        self.assertNotIn("Safety Bubble", items)
        self.assertNotIn("Magic Wand", items)
        self.assertNotIn("Wind Lace", items)
        self.assertNotIn("Aghanim's Blessing", items)

    def test_09_fusionar_picks_conmutativo_preserva_identidad(self):
        base = [make_hero_pick_schema3("uid-1", "radiant", 1, 4694, "33", 3, 255, 155, "Largo", networth=15110, level=20)]
        nuevo = [{"id": "uid-1", "team": "radiant", "order": 1, "player": {"id": 4694}, "networth": 14722, "level": 20, "last_hits": 95, "xpm": 480, "items": [make_schema4_item(2, 80, "Phase Boots")]}]
        fus = cyberscore_parser._fusionar_picks_cyberscore(base, nuevo, preferir_nuevo_live=True)
        self.assertEqual(len(fus), 1)
        self.assertEqual(fus[0]["hero"]["name"], "Largo")
        self.assertEqual(fus[0]["networth"], 15110)
        self.assertEqual(fus[0]["last_hits"], 95)
        self.assertEqual(len(fus[0]["items"]), 1)

    def test_10_buscar_listas_jugadores_statistics(self):
        _, schema4 = build_10_heroes_193749()
        stats_nested = {"data": {"radiant_players": schema4[:5], "dire_players": schema4[5:]}}
        lista = cyberscore_parser._buscar_listas_jugadores_statistics(stats_nested)
        self.assertIsNotNone(lista)
        self.assertEqual(len(lista), 10)

    def test_11_enriquecer_match_con_statistics_lista_o_dict(self):
        schema3, schema4 = build_10_heroes_193749()
        m = build_base_match_dict(schema3)
        cyberscore_parser._enriquecer_match_con_cyberscore_statistics(m, {"players": schema4})
        self.assertEqual(sum(1 for pk in m["picks"] if pk.get("items")), 10)

    def test_15_aislamiento_related_matches_no_contamina_picks(self):
        schema3, _ = build_10_heroes_193749()
        m_actual = build_base_match_dict(schema3, match_id=193749)
        picks_ajenos = [
            make_hero_pick_schema3("other-uuid-1", "radiant", 1, 9999, "Other", 1, 50, 1, "Anti-Mage", networth=50000, level=30, items=[make_schema4_item(1, 137, "Radiance")])
        ]
        m_actual["related_matches"] = [
            {
                "id": 193748,
                "score_team_radiant": 35,
                "best_of_score": [1, 0],
                "team_radiant": {"id": 1, "name": "OtherA"},
                "team_dire": {"id": 2, "name": "OtherB"},
                "picks": picks_ajenos,
            }
        ]
        dm, _, vistas = cyberscore_parser._consolidar_objetos_cyberscore([m_actual], "193749")
        self.assertIn("193748", vistas)
        nombres_heroes = {pk["hero"]["name"] for pk in dm["picks"]}
        self.assertNotIn("Anti-Mage", nombres_heroes)
        self.assertEqual(len(dm["picks"]), 10)

    def test_19_diagnostico_statistics_y_fallback_click_dom(self):
        schema3, schema4 = build_10_heroes_193749()
        m_inicial = build_base_match_dict(schema3, match_id=193749)

        class FakeDriver:
            def __init__(self):
                self.timeout = 30
                self.clicked = False
                self.window_handles = ["w1"]
                self.current_window_handle = "w1"

            def set_script_timeout(self, t):
                self.timeout = t

            def execute_async_script(self, script, *args):
                return {
                    "ok": True,
                    "status": 200,
                    "contentType": "text/html; charset=utf-8",
                    "text": "<!DOCTYPE html><html><body>Just a moment...</body></html>",
                    "error": None,
                }

            def execute_script(self, script, *args):
                if script is cyberscore_scraper.SCRIPT_CLICK_PANEL_ESTADISTICAS_CS:
                    self.clicked = True
                    return {
                        "clicked": True,
                        "tipo": "prio1_texto",
                        "desc": "BUTTON | Estadísticas detalladas | cls=stats-btn | y=340",
                        "has_iframe_before": True,
                    }
                if script is cyberscore_scraper.SCRIPT_SONDEO_ITEMS_REACT_CS:
                    return {"con_items": 10 if self.clicked else 0, "iframes_visibles": 0}
                if script == "return window.__CS_CAPTURED__ || [];":
                    return [json.dumps(m_inicial)] if self.clicked else []
                if script is cyberscore_scraper.SCRIPT_ESCANEAR_REACT_PROFUNDO:
                    return [json.dumps(schema4)] if self.clicked else []
                return None

        drv = FakeDriver()
        stats_res = cyberscore_scraper._consultar_cyberscore_statistics_in_browser(drv, m_inicial["slug"], match_id="193749")
        self.assertIsNone(stats_res)

        dm_antes, _, _ = cyberscore_parser._consolidar_objetos_cyberscore([m_inicial], "193749")
        self.assertEqual(cyberscore_parser._contar_picks_con_items_cyberscore(dm_antes), 0)

        with patch("time.sleep", return_value=None):
            dm_despues, _, _ = cyberscore_scraper._activar_panel_estadisticas_cyberscore(
                drv, "193749", dm_antes, [], stats_cs=None
            )
        self.assertTrue(drv.clicked)
        self.assertEqual(cyberscore_parser._contar_picks_con_items_cyberscore(dm_despues), 10)

    def test_20_cyberscore_statistics_octet_stream_y_excluye_transmision(self):
        from browser import cyberscore_stats_client, js_panel_scripts
        from core.logger import LogCollector

        calls = []

        class FakeDriver:
            def set_script_timeout(self, _t):
                pass

            def execute_async_script(self, _script, url_stats, _timeout):
                calls.append(url_stats)
                return {
                    "ok": True,
                    "status": 200,
                    "contentType": "application/octet-stream",
                    "text": "\x83U$Fm\x99\x90l",
                    "error": None,
                }

        collector = LogCollector()
        res = cyberscore_stats_client._consultar_cyberscore_statistics_in_browser(
            FakeDriver(), "team-synapse-vs-zero-tenacity-195861", match_id="195861", log_cb=collector
        )
        self.assertIsNone(res)
        self.assertEqual(len(calls), 1, "Debe cortar al detectar application/octet-stream sin reintentar")
        self.assertTrue(any("respuesta binaria" in m for m in collector.messages))
        self.assertIn("TRANSMISIÓN", js_panel_scripts.SCRIPT_CLICK_PANEL_ESTADISTICAS_CS)


if __name__ == "__main__":
    unittest.main()
