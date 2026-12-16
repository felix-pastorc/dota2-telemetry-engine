import copy
import unittest
from unittest.mock import patch

import config
from core import patch_sync, steam_live
from tests import PATCH_CACHE_MOCK


class TestSteamLive(unittest.TestCase):
    def setUp(self):
        self._orig_cache = copy.deepcopy(patch_sync._PATCH_CACHE_DATA)
        self._orig_steam_key = config.STEAM_API_KEY
        config.STEAM_API_KEY = "TEST_STEAM_KEY"
        cache_mock = copy.deepcopy(PATCH_CACHE_MOCK)
        cache_mock["items_by_id"].update({
            "1": {"id": 1, "name": "Blink Dagger", "slug": "item_blink", "is_pregame": False, "is_recipe": False, "neutral_tier": -1},
            "116": {"id": 116, "name": "Black King Bar", "slug": "item_black_king_bar", "is_pregame": False, "is_recipe": False, "neutral_tier": -1},
            "63": {"id": 63, "name": "Power Treads", "slug": "item_power_treads", "is_pregame": False, "is_recipe": False, "neutral_tier": -1},
            "44": {"id": 44, "name": "Tango", "slug": "item_tango", "is_pregame": True, "is_recipe": False, "neutral_tier": -1},
        })
        patch_sync._PATCH_CACHE_DATA = cache_mock

    def tearDown(self):
        patch_sync._PATCH_CACHE_DATA = self._orig_cache
        config.STEAM_API_KEY = self._orig_steam_key

    def _build_steam_game(self, duration):
        rad_ids = [155, 13, 73, 79, 105]
        dir_ids = [114, 38, 55, 63, 30]
        return {
            "radiant_team": {"team_name": "1WIN Team"},
            "dire_team": {"team_name": "Team Liquid"},
            "scoreboard": {
                "duration": duration,
                "roshan_respawn_timer": 0,
                "radiant": {
                    "score": 20,
                    "picks": [{"hero_id": h} for h in rad_ids],
                    "players": [
                        {
                            "hero_id": h, "level": 18, "net_worth": 12000,
                            "kills": 4, "death": 2, "assists": 6,
                            "last_hits": 150, "denies": 10, "gold_per_min": 550, "xp_per_min": 600,
                            "gold": 900, "item0": 1, "item1": 116, "item2": 63, "item3": 44,
                        }
                        for h in rad_ids
                    ],
                },
                "dire": {
                    "score": 18,
                    "picks": [{"hero_id": h} for h in dir_ids],
                    "players": [
                        {
                            "hero_id": h, "level": 17, "net_worth": 11000,
                            "kills": 3, "death": 4, "assists": 5,
                            "last_hits": 140, "denies": 8, "gold_per_min": 520, "xp_per_min": 580,
                            "gold": 750, "item0": 1, "item1": 63,
                        }
                        for h in dir_ids
                    ],
                },
            },
        }

    def _run_with_duration(self, reloj_cs, steam_duration):
        rad_info = [{"hero_id": h, "heroe": f"R{h}", "pos": i + 1} for i, h in enumerate([155, 13, 73, 79, 105])]
        dir_info = [{"hero_id": h, "heroe": f"D{h}", "pos": i + 1} for i, h in enumerate([114, 38, 55, 63, 30])]

        class FakeResp:
            status_code = 200
            def json(self_inner):
                return {"result": {"games": [self._build_steam_game(steam_duration)]}}

        with patch("requests.get", return_value=FakeResp()):
            return steam_live.enriquecer_con_steam_live(
                {"status": "online"},
                reloj_cs,
                rad_info,
                dir_info,
                "1WIN Team",
                "Team Liquid",
            )

    def test_steam_synced_y_pick_order(self):
        res = self._run_with_duration(reloj_cs=1250, steam_duration=1200)
        self.assertEqual(res["steam_live_status"], "synced")
        self.assertEqual(res["pick_order_source"], "steam_scoreboard")
        self.assertEqual(len(res["heroes_live"]), 10)
        self.assertIsNone(res["steam_delayed_snapshot"])
        self.assertIn("Blink Dagger", res["heroes_live"][0]["key_items"])
        self.assertNotIn("Tango", res["heroes_live"][0]["key_items"])

    def test_steam_delayed_snapshot_política_1080s(self):
        res_early = self._run_with_duration(reloj_cs=1000, steam_duration=400)
        self.assertEqual(res_early["steam_live_status"], "delayed_snapshot")
        self.assertEqual(res_early["steam_delayed_snapshot"]["snapshot_type"], "early_laning_reference")

        res_mid = self._run_with_duration(reloj_cs=1600, steam_duration=900)
        self.assertEqual(res_mid["steam_live_status"], "delayed_snapshot")
        self.assertEqual(res_mid["steam_delayed_snapshot"]["snapshot_type"], "mid_late_confirmed_builds")
        first_build = res_mid["steam_delayed_snapshot"]["confirmed_builds"][0]
        self.assertIn("Blink Dagger", first_build["completed_items"])
        self.assertNotIn("Power Treads", first_build["completed_items"])

        res_too_early = self._run_with_duration(reloj_cs=500, steam_duration=180)
        self.assertEqual(res_too_early["steam_live_status"], "too_early_snapshot")
        self.assertIsNone(res_too_early["steam_delayed_snapshot"])

        res_omitted = self._run_with_duration(reloj_cs=2400, steam_duration=1000)
        self.assertEqual(res_omitted["steam_live_status"], "omitted_dotatv_delay")
        self.assertIsNone(res_omitted["heroes_live"])


if __name__ == "__main__":
    unittest.main()
