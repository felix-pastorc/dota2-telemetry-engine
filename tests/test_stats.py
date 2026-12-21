import unittest
from datetime import datetime, timedelta, timezone

from core import stats


class TestStats(unittest.TestCase):
    def test_01_estadistica_bayesiana_y_wilson(self):
        self.assertEqual(stats.empirical_bayes_wr(10, 10, prior=0.5, k=12), round((22 - 6) / 22 * 100, 2))
        self.assertEqual(stats.empirical_bayes_wr(0, 0), 50.0)
        ci = stats.wilson_ci_95(35, 49)
        self.assertEqual(len(ci), 2)
        self.assertTrue(55.0 < ci[0] < ci[1] < 85.0)
        self.assertIsNone(stats.wilson_ci_95(0, 0))
        self.assertEqual(stats.clasificar_fiabilidad(4), "NO_FIABLE")
        self.assertEqual(stats.clasificar_fiabilidad(15), "BAJA")
        self.assertEqual(stats.clasificar_fiabilidad(30), "MODERADA")
        self.assertEqual(stats.clasificar_fiabilidad(50), "SOLIDA")

    def test_02_power_devig_y_estimacion_mapa(self):
        p_a, p_b = stats.calcular_prob_power_devig(1.50, 2.75)
        self.assertEqual(round(p_a + p_b, 1), 100.0)
        self.assertGreater(p_a, p_b)
        c_r_m, c_d_m = stats.estimar_cuota_mapa(1.50, 2.75, formato="BO3", wins_rad=0, wins_dire=0)
        self.assertGreater(c_r_m, 1.0)
        self.assertGreater(c_d_m, 1.0)
        self.assertGreater(c_r_m, 1.50)

    def test_extraer_par_cuotas_alineado_por_id_y_slug(self):
        odd_inv = {
            "values": [2.4, 1.6],
            "team_radiant_id": 674,
        }
        self.assertEqual(stats.extraer_par_cuotas_alineado(odd_inv, 44348, 674, "1win-team", "team-liquid"), (1.6, 2.4))

        odd_slug = {
            "values": [2.1, 1.7],
            "link": "https://book.example/team-liquid-vs-1win-team",
        }
        self.assertEqual(stats.extraer_par_cuotas_alineado(odd_slug, 44348, 674, "1win-team", "team-liquid"), (1.7, 2.1))

    def test_limpiar_y_resumir_historial_filtra_pre_parche_antiguas(self):
        now = datetime.now(timezone.utc)
        reciente = (now - timedelta(days=5)).isoformat()
        antigua = (now - timedelta(days=90)).isoformat()
        estado_p = {
            "major_patch": "7.42",
            "major_patch_timestamp": (now - timedelta(days=20)).timestamp(),
        }
        partidas = [
            {
                "id": 1001,
                "team_radiant_id": 44348,
                "team_radiant": {"id": 44348, "name": "1WIN Team"},
                "team_dire": {"id": 674, "name": "Team Liquid"},
                "winner": "radiant",
                "score_team_radiant": 25,
                "score_team_dire": 10,
                "start_time": reciente,
                "patch": "7.42a",
            },
            {
                "id": 900,
                "team_radiant_id": 44348,
                "team_radiant": {"id": 44348, "name": "1WIN Team"},
                "team_dire": {"id": 999, "name": "Old Team"},
                "winner": "dire",
                "score_team_radiant": 0,
                "score_team_dire": 0,
                "start_time": antigua,
                "patch": "7.40",
            },
        ]
        res = stats.limpiar_y_resumir_historial(partidas, 44348, "1WIN Team", estado_patch=estado_p)
        self.assertEqual(res["n"], 1)
        self.assertEqual(res["record"], "1W - 0L")
        self.assertTrue(res["all_current_cycle"])
        self.assertNotIn("current_cycle_n", res)
        self.assertNotIn("current_cycle_record", res)
        self.assertNotIn("current_cycle_eb_wr", res)
        self.assertEqual(res["reliability"], "NO_FIABLE")
        self.assertIsInstance(res["wilson_95"], list)
        self.assertEqual(len(res["wilson_95"]), 2)
        item_p = res["ultimas_partidas"][0]
        self.assertNotIn("id_match", item_p)
        self.assertNotIn("equipo_ganador", item_p)
        self.assertNotIn("etiqueta_parche", item_p)

        # Mixed cycle keeps current_cycle_* fields and labels PRE-PARCHE_MAYOR
        pre_reciente = (now - timedelta(days=30)).isoformat()
        partidas_mix = [
            partidas[0],
            {
                "id": 950,
                "team_radiant_id": 44348,
                "team_radiant": {"id": 44348, "name": "1WIN Team"},
                "team_dire": {"id": 999, "name": "Old Team"},
                "winner": "dire",
                "score_team_radiant": 10,
                "score_team_dire": 22,
                "start_time": pre_reciente,
                "patch": "7.41f",
            },
        ]
        res_mix = stats.limpiar_y_resumir_historial(partidas_mix, 44348, "1WIN Team", estado_patch=estado_p)
        self.assertEqual(res_mix["n"], 2)
        self.assertNotIn("all_current_cycle", res_mix)
        self.assertEqual(res_mix["current_cycle_n"], 1)
        self.assertEqual(res_mix["current_cycle_record"], "1W - 0L")
        self.assertEqual(res_mix["ultimas_partidas"][1]["etiqueta_parche"], "PRE-PARCHE_MAYOR")

    def test_limpiar_y_resumir_historial_omite_winner_none_y_vacio(self):
        vacio = stats.limpiar_y_resumir_historial([], 1, "Team A")
        self.assertIsNone(vacio["wilson_95"])
        self.assertEqual(vacio["reliability"], "NO_FIABLE")
        self.assertTrue(vacio["all_current_cycle"])
        self.assertNotIn("current_cycle_n", vacio)

        now = datetime.now(timezone.utc).isoformat()
        partidas = [
            {
                "id": 2001,
                "team_radiant_id": 1,
                "team_radiant": {"id": 1, "name": "Team A"},
                "team_dire": {"id": 2, "name": "Team B"},
                "winner": None,
                "score_team_radiant": 0,
                "score_team_dire": 0,
                "start_time": now,
            },
            {
                "id": 2002,
                "team_radiant_id": 1,
                "team_radiant": {"id": 1, "name": "Team A"},
                "team_dire": {"id": 2, "name": "Team B"},
                "winner": "radiant",
                "score_team_radiant": 20,
                "score_team_dire": 10,
                "start_time": now,
            },
        ]
        res = stats.limpiar_y_resumir_historial(partidas, 1, "Team A")
        self.assertEqual(res["n"], 1)
        self.assertEqual(res["record"], "1W - 0L")


if __name__ == "__main__":
    unittest.main()
