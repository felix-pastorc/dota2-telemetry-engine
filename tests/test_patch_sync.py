import copy
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from core import patch_sync
from core.logger import LogCollector
from tests import ESTADO_PATCH_MOCK


class TestPatchSync(unittest.TestCase):
    def setUp(self):
        self._orig_cache = copy.deepcopy(patch_sync._PATCH_CACHE_DATA)
        self._orig_aviso = patch_sync._ULTIMO_AVISO_CYCLE_RULES

    def tearDown(self):
        patch_sync._PATCH_CACHE_DATA = self._orig_cache
        patch_sync._ULTIMO_AVISO_CYCLE_RULES = self._orig_aviso

    def test_clasificar_heroe_en_parche_actual_niveles(self):
        patch_cache_sim = {
            "patchnotes_cycle": {
                "7.42": {
                    "patch_number": "7.42",
                    "heroes": [
                        {"hero_id": 1, "hero_notes": [{"note": "Armor +1"}]},
                        {"hero_id": 2, "hero_notes": [{"note": f"N{i}"} for i in range(4)]},
                        {"hero_id": 3, "hero_notes": [{"note": "Replaced ultimate ability"}]},
                    ],
                },
                "7.42a": {
                    "patch_number": "7.42a",
                    "heroes": [
                        {"hero_id": 1, "hero_notes": [{"note": "Base damage +2"}]},
                    ],
                },
            }
        }
        self.assertEqual(patch_sync.clasificar_heroe_en_parche_actual(99, ESTADO_PATCH_MOCK, patch_cache_sim), "untouched")
        self.assertEqual(patch_sync.clasificar_heroe_en_parche_actual(1, ESTADO_PATCH_MOCK, patch_cache_sim), "minor_touch")
        self.assertEqual(patch_sync.clasificar_heroe_en_parche_actual(2, ESTADO_PATCH_MOCK, patch_cache_sim), "moderate_touch")
        self.assertEqual(patch_sync.clasificar_heroe_en_parche_actual(3, ESTADO_PATCH_MOCK, patch_cache_sim), "major_rework_or_shift")

    def test_decodificar_herodata_y_patch_grounding_con_new_hero_mechanics(self):
        ab = {
            "name_loc": "Encore",
            "desc_loc": "Deals %damage% damage over %duration%s with %bonus%%% slow.",
            "special_values": [
                {"name": "damage", "values_int": [100, 150, 200]},
                {"name": "duration", "values_float": [2.5, 2.5, 2.5]},
                {"name": "bonus", "values_int": [30]},
            ],
            "damage": 2,
            "immunity": 4,
            "behavior": 8 | 32,
        }
        dec = patch_sync._decodificar_habilidad_herodata(ab)
        self.assertEqual(dec["ability"], "Encore")
        self.assertEqual(dec["damage_type"], "Magical")
        self.assertEqual(dec["pierces_bkb"], "No")
        self.assertIn("100/150/200", dec["summary"])
        self.assertIn("2.5s", dec["summary"])

        patch_cache_sim = {
            "items_by_id": {
                "116": {"id": 116, "name": "Black King Bar"},
                "52": {"id": 52, "name": "Magic Wand"},
            },
            "patchnotes_cycle": {
                "7.42": {
                    "patch_number": "7.42",
                    "heroes": [{"hero_id": 13, "hero_notes": [{"note": "Base speed +5"}]}],
                    "items": [
                        {"ability_id": 116, "ability_notes": [{"note": "Cooldown increased"}]},
                        {"ability_id": 52, "ability_notes": [{"note": "Max charges 20"}]},
                    ],
                }
            },
        }
        heroes_draft = [
            {"hero_id": 155, "heroe": "Largo"},
            {"hero_id": 13, "heroe": "Puck"},
        ]
        with patch.object(patch_sync, "obtener_hero_ability_reference", return_value=[dec]):
            pg = patch_sync.construir_patch_grounding(
                heroes_draft,
                ESTADO_PATCH_MOCK,
                patch_cache=patch_cache_sim,
                live_key_items=["Black King Bar", "Magic Wand"],
            )
        self.assertIn("Largo", pg["new_hero_mechanics"])
        self.assertIsInstance(pg["new_hero_mechanics"]["Largo"][0], str)
        self.assertIn("Encore [Unit Target / AoE | Magical | BKB: No]:", pg["new_hero_mechanics"]["Largo"][0])
        self.assertIn("Puck", pg["drafted_hero_changes_current_cycle"])
        self.assertIn("Black King Bar", pg["key_item_changes_current_cycle"])
        self.assertNotIn("Magic Wand", pg["key_item_changes_current_cycle"])

    def test_patch_grounding_compaction_live_vs_prematch_y_flavor_text(self):
        # 1. Flavor text cleanup
        from core import patch_notes_utils
        nota_chiste = "Total cost decreased from 4200g to 4000g (due to... Kaya and Sange cost decrease. Individually)"
        self.assertEqual(
            patch_notes_utils._limpiar_nota_parche(nota_chiste),
            "Total cost decreased from 4200g to 4000g",
        )
        self.assertTrue(patch_notes_utils._es_nota_flavor_o_cosmetica("Now displays a number in the overhead effect for clarity"))
        self.assertFalse(patch_notes_utils._es_nota_flavor_o_cosmetica("Cooldown decreased from 12s to 10s"))
        self.assertFalse(patch_notes_utils._es_nota_flavor_o_cosmetica("Now partially disabled by Break"))

        # 2. Compact new_hero_mechanics reduces size by >= 50%
        mech_largo = [
            {
                "ability": "Echo Slash",
                "behavior": "No Target",
                "damage_type": "Physical",
                "pierces_bkb": "N/A",
                "summary": "Kez slashes forward in a 800 distance line with his Katana, attacking enemies in an area and applying a brief 100% impact slow. After a short delay, the area is attacked again.",
            },
            {
                "ability": "Raptor Dance",
                "behavior": "No Target / AoE / Ultimate",
                "damage_type": "Physical",
                "pierces_bkb": "Yes",
                "summary": "Kez enters into an uncontrollable state for 1 second, becoming invulnerable for 0.2s and receiving a basic dispel. If the cast completes successfully, Kez performs a series of deadly radial slashes around him.",
            },
        ]
        compacto = patch_notes_utils.compactar_mecanicas_heroe(mech_largo)
        self.assertEqual(len(compacto), 2)
        self.assertIn("Echo Slash [No Target | Physical | BKB: N/A]:", compacto[0])
        self.assertIn("800", compacto[0])
        self.assertLessEqual(
            len(json.dumps(compacto, ensure_ascii=False)),
            len(json.dumps(mech_largo, ensure_ascii=False)) * 0.5,
        )

        # 3. Dynamic item pruning: live keeps live items + max 6 tactical extras; pre-match keeps max 8 tactical
        items_names = [
            "Black King Bar", "Pipe of Insight", "Crimson Guard", "Nullifier",
            "Force Staff", "Hurricane Pike", "Manta Style", "Eye of Skadi",
            "Shiva's Guard", "Disperser", "Refresher Orb", "Desolator",
        ]
        items_by_id = {str(100 + i): {"id": 100 + i, "name": nom} for i, nom in enumerate(items_names)}
        items_pn = [
            {
                "ability_id": 100 + i,
                "ability_notes": [{"note": f"Total cost decreased from 4200g to 4000g (due to... {nom} cost decrease. Individually)"}],
            }
            for i, nom in enumerate(items_names)
        ]
        items_pn.append({"ability_id": 100, "ability_notes": [{"note": "Updated tooltip for clarity"}]})
        patch_cache_sim = {
            "items_by_id": items_by_id,
            "patchnotes_cycle": {"7.42": {"patch_number": "7.42", "heroes": [], "items": items_pn}},
        }
        pg_live = patch_sync.construir_patch_grounding(
            [], ESTADO_PATCH_MOCK, patch_cache=patch_cache_sim, live_key_items=["Desolator"], mode="live"
        )
        self.assertIn("Desolator", pg_live["key_item_changes_current_cycle"])
        self.assertEqual(len(pg_live["key_item_changes_current_cycle"]), 7)
        for v_txt in pg_live["key_item_changes_current_cycle"].values():
            self.assertNotIn("due to...", v_txt.lower())
            self.assertNotIn("tooltip", v_txt.lower())

        pg_pre = patch_sync.construir_patch_grounding(
            [], ESTADO_PATCH_MOCK, patch_cache=patch_cache_sim, live_key_items=[], mode="pre_match_post_draft"
        )
        self.assertEqual(len(pg_pre["key_item_changes_current_cycle"]), 8)
        self.assertNotIn("Desolator", pg_pre["key_item_changes_current_cycle"])

    def test_verificar_vigencia_cycle_rules_emite_warning_en_collector(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ruta = os.path.join(tmpdir, "cycle_rules.json")
            with open(ruta, "w", encoding="utf-8") as f:
                json.dump({"cycle": "7.40", "active_cycle_rules": []}, f)
            collector = LogCollector()
            patch_sync._ULTIMO_AVISO_CYCLE_RULES = None
            vigente = patch_sync.verificar_vigencia_cycle_rules(ESTADO_PATCH_MOCK, ruta_rules=ruta, log_cb=collector)
            self.assertFalse(vigente)
            self.assertEqual(len(collector.warnings), 1)
            self.assertIn("7.42", collector.warnings[0])


if __name__ == "__main__":
    unittest.main()
