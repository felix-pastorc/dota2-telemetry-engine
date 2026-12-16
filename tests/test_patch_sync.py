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
        self.assertIn("Puck", pg["drafted_hero_changes_current_cycle"])
        self.assertIn("Black King Bar", pg["key_item_changes_current_cycle"])
        self.assertNotIn("Magic Wand", pg["key_item_changes_current_cycle"])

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
