import copy
import json
import os
import pathlib
import re
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from browser import brave_manager
import config
from core import match_builder, patch_sync
from tests import (
    ESTADO_PATCH_MOCK,
    PATCH_CACHE_MOCK,
    build_10_heroes_193749,
    build_base_match_dict,
    find_prohibited_keys_recursive,
)
from web import service
from web.server import STATIC_DIR, create_app
from web.state import AppState
from web.watcher import MatchWatcher


def _build_mock_match_with_odds():
    schema3, _ = build_10_heroes_193749()
    m = build_base_match_dict(schema3)
    m["status"] = "online"
    m["game_time"] = 1400
    m["odds"] = [
        {
            "values": [1.75, 2.15],
            "team_radiant_id": m["team_radiant"]["id"],
            "partner": "TestBookie",
            "market": "winner",
        },
    ]
    return m


class TestWebApi(unittest.TestCase):
    def setUp(self):
        self._orig_cache = copy.deepcopy(patch_sync._PATCH_CACHE_DATA)
        patch_sync._PATCH_CACHE_DATA = copy.deepcopy(PATCH_CACHE_MOCK)
        self._tmpdir = tempfile.TemporaryDirectory()
        self._patch_dest = patch.object(config, "CARPETA_DESTINO", self._tmpdir.name)
        self._patch_dest.start()
        self.app = create_app(preload=False)
        self.client = TestClient(self.app)

    def tearDown(self):
        self.app.state.watcher.stop(reason="test_teardown")
        self.client.close()
        self._patch_dest.stop()
        self._tmpdir.cleanup()
        patch_sync._PATCH_CACHE_DATA = self._orig_cache

    def _mock_meta_y_parche(self):
        return (
            patch.object(service, "sincronizar_parche_valve", return_value=copy.deepcopy(ESTADO_PATCH_MOCK)),
            patch.object(service, "obtener_meta_ranked_immortal", return_value={"antimage": {"winrate": 51.2, "winrate_combinado": 51.5, "partidas_semana": 500, "partidas_24h": 200}}),
            patch.object(service, "obtener_meta_competitivo_pro", return_value={"antimage": {"hero_id": 1, "picks_pro": 10, "wins_pro": 6, "bans_pro": 4, "ranking_picks_pro": 12, "ranking_contest_pro": 8, "eb_wr": 54.0, "wilson_95": [35.0, 72.0], "reliability": "MEDIA"}}),
        )

    def _wait_extract_done(self, timeout=5.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            st = self.client.get("/api/status").json()
            if not st["extraccion"]["en_curso"]:
                return st
            time.sleep(0.02)
        self.fail("La extracción en background no terminó antes del timeout")

    def test_01_index_favicon_and_status(self):
        res_root = self.client.get("/")
        self.assertEqual(res_root.status_code, 200)
        self.assertIn("IA DOTA v2", res_root.text)

        res_fav = self.client.get("/favicon.ico")
        self.assertEqual(res_fav.status_code, 200)
        self.assertIn("<svg", res_fav.text)

        res_status = self.client.get("/api/status")
        self.assertEqual(res_status.status_code, 200)
        data = res_status.json()
        for key in ("revision", "brave", "parche", "steam", "meta", "watcher", "extraccion", "ultimo_error_extraccion", "logs"):
            self.assertIn(key, data)
        self.assertEqual(data["revision"], 0)
        self.assertFalse(data["watcher"]["activo"])
        self.assertFalse(data["extraccion"]["en_curso"])

        self.app.state.app_state.set_meta({}, {}, {"patch": "7.42a", "fuente_deteccion": "Valve Datafeed"})
        st_patch = self.client.get("/api/status").json()["parche"]
        self.assertEqual(st_patch["source"], "Valve Datafeed")

    def test_02_async_extract_current_blind_and_market_isolation(self):
        mock_match = _build_mock_match_with_odds()
        p1, p2, p3 = self._mock_meta_y_parche()
        with p1, p2, p3, \
             patch.object(service.brave_manager, "asegurar_conexion_driver", return_value=object()), \
             patch.object(service, "obtener_datos_partida_cyberscore", return_value=mock_match), \
             patch.object(match_builder, "construir_draft_matchups_stratz", return_value=None), \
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
            res = self.client.post("/api/extract", json={
                "input_text": "https://cyberscore.live/matches/193749/",
                "auto_watch": False,
                "watch_interval_sec": 60,
            })
            self.assertEqual(res.status_code, 200, res.text)
            body = res.json()
            self.assertTrue(body["ok"])
            self.assertTrue(body["accepted"])
            self.assertTrue(body["job_id"])
            st_done = self._wait_extract_done()

        self.assertIsNone(st_done["ultimo_error_extraccion"])
        self.assertGreaterEqual(st_done["revision"], 1)
        resumen_ult = st_done["extraccion"]["resumen_ultimo"]
        filename = resumen_ult["filename"]
        self.assertNotEqual(resumen_ult["title"], "Radiant vs Dire")
        self.assertIn(" vs ", resumen_ult["title"])

        res_cur = self.client.get("/api/current")
        self.assertEqual(res_cur.status_code, 200)
        cur = res_cur.json()

        payload_ciego = cur["payload_ciego"]
        self.assertIsInstance(payload_ciego, dict)
        prohibited = find_prohibited_keys_recursive(payload_ciego)
        self.assertEqual(prohibited, [], f"Claves prohibidas en /api/current: {prohibited}")

        priv = cur["contexto_privado"]
        self.assertIsInstance(priv, dict)
        self.assertIn("resumen_cuotas_mercado", priv)
        self.assertEqual(priv["resumen_cuotas_mercado"].get("promedio_cuota_radiant"), 1.75)

        saved_path = os.path.join(self._tmpdir.name, filename)
        self.assertTrue(os.path.isfile(saved_path))
        with open(saved_path, "r", encoding="utf-8") as fh:
            saved_json = json.load(fh)
        self.assertEqual(find_prohibited_keys_recursive(saved_json), [])

        res_dbg = self.client.get("/api/debug/raw")
        self.assertEqual(res_dbg.status_code, 200)
        self.assertTrue(res_dbg.json()["available"])

        res_recent = self.client.get("/api/matches/recent")
        self.assertEqual(res_recent.status_code, 200)
        recent_names = [f["filename"] for f in res_recent.json()["files"]]
        self.assertIn(filename, recent_names)

        res_load = self.client.get(f"/api/matches/load/{filename}")
        self.assertEqual(res_load.status_code, 200)
        loaded = res_load.json()
        self.assertTrue(loaded["read_only"])
        self.assertIsNone(loaded["contexto_privado"])
        self.assertEqual(find_prohibited_keys_recursive(loaded["payload_ciego"]), [])

    def test_02b_extract_error_propagates_to_status(self):
        p1, p2, p3 = self._mock_meta_y_parche()
        with p1, p2, p3, \
             patch.object(service.brave_manager, "asegurar_conexion_driver", return_value=object()), \
             patch.object(service, "obtener_datos_partida_cyberscore", return_value=None):
            res = self.client.post("/api/extract", json={
                "input_text": "https://cyberscore.live/matches/193749/",
            })
            self.assertEqual(res.status_code, 200)
            st_done = self._wait_extract_done()

        self.assertFalse(st_done["extraccion"]["en_curso"])
        self.assertTrue(st_done["ultimo_error_extraccion"])
        self.assertIn("CyberScore", st_done["ultimo_error_extraccion"])

    def test_03_load_match_blocks_path_traversal(self):
        for bad in ("..%2Fconfig.py", "..%5Cconfig.py", "sub/file.json", "notes.txt"):
            res = self.client.get(f"/api/matches/load/{bad}")
            self.assertEqual(res.status_code, 400, f"Debió rechazar {bad}: {res.status_code}")

        res_norm = self.client.get("/api/matches/load/../config.py")
        self.assertIn(res_norm.status_code, (400, 404))
        self.assertNotIn("PUERTO_BRAVE", res_norm.text)

        res_missing = self.client.get("/api/matches/load/inexistente_999.json")
        self.assertEqual(res_missing.status_code, 404)

    def test_04_watch_start_and_stop_endpoints(self):
        res_bad = self.client.post("/api/watch/start", json={"url": "no-es-una-url", "interval_sec": 60})
        self.assertEqual(res_bad.status_code, 400)

        with patch.object(MatchWatcher, "_run_loop", return_value=None):
            res_start = self.client.post("/api/watch/start", json={
                "url": "https://cyberscore.live/matches/193749/",
                "serie_manual": "1-0",
                "interval_sec": 15,
            })
            self.assertEqual(res_start.status_code, 200)
            w = res_start.json()["watcher"]
            self.assertTrue(w["activo"])
            self.assertEqual(w["interval_sec"], 30)

            res_stop = self.client.post("/api/watch/stop")
            self.assertEqual(res_stop.status_code, 200)
            self.assertFalse(res_stop.json()["watcher"]["activo"])

    def test_05_watcher_calcular_diffs_and_autostop_ended(self):
        prev_payload = {
            "meta_context": {"mode": "live"},
            "live_state": {
                "game_time": "20:00",
                "kills": {"radiant": 10, "dire": 8},
                "gold_lead": {"radiant_diff": 900, "leader": "Radiant"},
                "structures": {
                    "towers_remaining": {"radiant": 9, "dire": 8},
                    "barracks_remaining": {"radiant": 6, "dire": 6},
                },
                "objectives": {"roshan": {"roshan_status": "alive"}},
                "heroes_live": [
                    {"side": "Radiant", "hero": "Anti-Mage", "key_items": ["Battle Fury"], "buyback_ready": True},
                    {"side": "Dire", "hero": "Juggernaut", "key_items": ["Maelstrom"], "buyback_ready": True},
                ],
            },
        }
        curr_payload = {
            "meta_context": {"mode": "ended"},
            "live_state": {
                "game_time": "25:10",
                "kills": {"radiant": 14, "dire": 9},
                "gold_lead": {"radiant_diff": -1200, "leader": "Dire"},
                "structures": {
                    "towers_remaining": {"radiant": 9, "dire": 7},
                    "barracks_remaining": {"radiant": 6, "dire": 5},
                },
                "objectives": {"roshan": {"roshan_status": "respawning", "respawn_timer_sec": 420}},
                "heroes_live": [
                    {"side": "Radiant", "hero": "Anti-Mage", "key_items": ["Battle Fury", "Manta Style"], "buyback_ready": False},
                    {"side": "Dire", "hero": "Juggernaut", "key_items": ["Maelstrom"], "buyback_ready": True},
                ],
            },
        }

        diffs = MatchWatcher._calcular_diffs(prev_payload, curr_payload)
        kinds = {d["kind"] for d in diffs}
        self.assertTrue({"mode", "kills", "gold", "structures", "roshan", "item", "buyback"}.issubset(kinds), kinds)

        rosh_cs_curr = copy.deepcopy(curr_payload)
        rosh_cs_curr["live_state"]["objectives"]["roshan"] = {
            "roshan_status": "respawning",
            "roshan_state_end_seconds": 259,
            "timer_remaining_sec": 259,
        }
        diffs_cs = MatchWatcher._calcular_diffs(prev_payload, rosh_cs_curr)
        rosh_diff_cs = next(d for d in diffs_cs if d["kind"] == "roshan")
        self.assertIn("259s", rosh_diff_cs["summary"])

        state = AppState()
        watcher = MatchWatcher(state)
        state.watcher = watcher
        with patch.object(MatchWatcher, "_run_loop", return_value=None):
            watcher.start(
                url="https://cyberscore.live/matches/193749/",
                interval_sec=60,
                baseline_payload=prev_payload,
                delay_first_tick=True,
            )
            with patch.object(service, "extraer_una_partida", return_value={"payload_ciego": curr_payload}):
                tick_res = watcher.run_tick_once()

        self.assertTrue(tick_res["ok"])
        self.assertTrue(tick_res["ended"])
        st_w = watcher.get_status()
        self.assertFalse(st_w["activo"])
        self.assertIn("ended", st_w["stop_reason"])

    def test_06_html_js_ids_and_script_order(self):
        static_path = pathlib.Path(STATIC_DIR)
        html = (static_path / "index.html").read_text(encoding="utf-8")
        html_ids = set(re.findall(r'id="([^"]+)"', html))

        pos_render = html.find('<script src="/static/render.js"></script>')
        pos_app = html.find('<script src="/static/app.js"></script>')
        self.assertGreater(pos_render, 0, "Falta <script src='/static/render.js'>")
        self.assertGreater(pos_app, pos_render, "render.js debe cargarse antes que app.js")

        for js_name in ("render.js", "app.js"):
            src = (static_path / js_name).read_text(encoding="utf-8")
            refs = set(re.findall(r'\$\("([^"]+)"\)', src))
            refs |= set(re.findall(r'getElementById\("([^"]+)"\)', src))
            refs |= set(re.findall(r'setBadge\(\s*"([^"]+)"', src))
            for arr_body in re.findall(r'for\s*\(\s*const\s+id\s+of\s*\[([^\]]+)\]', src):
                refs |= set(re.findall(r'"([^"]+)"', arr_body))
            missing = sorted(refs - html_ids)
            self.assertEqual(missing, [], f"IDs faltantes en index.html referenciados por {js_name}: {missing}")

    def test_07_brave_lock_reentrant_no_deadlock(self):
        state = AppState()
        sentinel_driver = object()
        sentinel_driver_2 = object()
        resultados = {}

        def _run_all():
            with patch.object(brave_manager, "_asegurar_conexion_driver_unlocked", return_value=sentinel_driver):
                resultados["asegurar"] = service.asegurar_driver_brave(state)
                with brave_manager.BRAVE_LOCK:
                    resultados["nested"] = brave_manager.asegurar_conexion_driver(None)

            with patch.object(brave_manager, "_cerrar_procesos_brave_debug", return_value=None), \
                 patch.object(brave_manager, "_asegurar_conexion_driver_unlocked", return_value=sentinel_driver_2), \
                 patch.object(brave_manager, "brave_conectado", return_value=True):
                resultados["reiniciar"] = service.reiniciar_brave(state)

        t = threading.Thread(target=_run_all, daemon=True)
        t.start()
        t.join(timeout=2.0)
        self.assertFalse(t.is_alive(), "Deadlock detectado en BRAVE_LOCK anidado")
        self.assertIs(resultados["asegurar"], sentinel_driver)
        self.assertIs(resultados["nested"], sentinel_driver)
        self.assertTrue(resultados["reiniciar"]["ok"])
        self.assertFalse(brave_manager.brave_lock_ocupado())

        ocupado_desde_otro_hilo = []
        with brave_manager.BRAVE_LOCK:
            t_chk = threading.Thread(target=lambda: ocupado_desde_otro_hilo.append(brave_manager.brave_lock_ocupado()))
            t_chk.start()
            t_chk.join(timeout=1.0)
        self.assertEqual(ocupado_desde_otro_hilo, [True])
        self.assertFalse(brave_manager.brave_lock_ocupado())

    def test_08_shutdown_endpoint_stops_watcher_cleanly(self):
        called = []
        self.app.state.shutdown_fn = lambda: called.append(True)
        with patch.object(MatchWatcher, "_run_loop", return_value=None):
            res_start = self.client.post("/api/watch/start", json={
                "url": "https://cyberscore.live/matches/193749/",
                "interval_sec": 60,
            })
            self.assertEqual(res_start.status_code, 200)
            self.assertTrue(self.app.state.watcher.get_status()["activo"])

            res_stop = self.client.post("/api/shutdown")
            self.assertEqual(res_stop.status_code, 200)
            body = res_stop.json()
            self.assertTrue(body["ok"])
            self.assertFalse(self.app.state.watcher.get_status()["activo"])

        time.sleep(0.35)
        self.assertEqual(called, [True])

    def test_09_open_folder_endpoint(self):
        fake_res = {"ok": True, "path": self._tmpdir.name}
        with patch.object(service, "abrir_carpeta_analisis", return_value=fake_res) as mock_open:
            res = self.client.post("/api/folder/open")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json(), fake_res)
            mock_open.assert_called_once()

    def test_10_static_no_cache_headers(self):
        for path in ("/", "/static/styles.css", "/static/tw.css", "/static/render.js", "/static/app.js"):
            res = self.client.get(path)
            self.assertEqual(res.status_code, 200, f"Falló {path}: {res.status_code}")
            self.assertEqual(
                res.headers.get("cache-control"),
                "no-cache",
                f"Falta Cache-Control: no-cache en {path}: {res.headers.get('cache-control')}",
            )


if __name__ == "__main__":
    unittest.main()
