"""Plain-Python checks for the facial shape name tables (no Blender needed).

Run from the repository root:

    python3 -m unittest discover -s tests -p "test_*.py"
"""

import hashlib
import importlib.util
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_shape_sets():
    # Load the file directly: importing the package would import bpy.
    spec = importlib.util.spec_from_file_location(
        "riry_facial_shape_sets", ROOT / "riry_facial_shape_sets.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shape_sets = _load_shape_sets()


def _digest(names):
    return hashlib.sha256("\n".join(names).encode("utf-8")).hexdigest()


# Every Unified Expressions Blended Shape. None of these may appear in the
# full set, which is Base Shapes only.
UE_BLENDED_SHAPES = {
    "EyeClosed", "EyeWide", "EyeSquint", "EyeDilation", "EyeConstrict",
    "BrowDownRight", "BrowDownLeft", "BrowDown", "BrowInnerUp", "BrowUpRight",
    "BrowUpLeft", "BrowUp", "NoseSneer", "NasalDilation", "NasalConstrict",
    "CheekPuff", "CheekSuck", "CheekSquint", "LipSuckUpper", "LipSuckLower",
    "LipSuck", "LipFunnelUpper", "LipFunnelLower", "LipFunnel",
    "LipPuckerUpper", "LipPuckerLower", "LipPucker", "MouthUpperUp",
    "MouthLowerDown", "MouthOpen", "MouthRight", "MouthLeft",
    "MouthSmileRight", "MouthSmileLeft", "MouthSmile", "MouthSadRight",
    "MouthSadLeft", "MouthSad", "MouthStretch", "MouthDimple",
    "MouthTightener", "MouthPress",
}


class ShapeSetTests(unittest.TestCase):
    def test_tables_validate(self):
        self.assertEqual(shape_sets.validate_action_sets(), [])

    def test_existing_sets_are_unchanged(self):
        # Pinned from the pre-BETA release (v0.4.1). Condensed UE must never drift.
        self.assertEqual(
            _digest(shape_sets.ACTION_SETS["VISEME"]),
            "36bf0c064509929723beea14b378a715d25927c951811e6cf4f7aa581380f761",
        )
        self.assertEqual(
            _digest(shape_sets.ACTION_SETS["ARKIT"]),
            "024b94ccbdee9fbcc4e1cceb314ff152f98a52ae27ad45d8cf81ca7bf8ee6379",
        )
        self.assertEqual(
            _digest(shape_sets.ACTION_SETS["UNIFIED"]),
            "8f4c543c8fbdaf09d9fbe17672747afc4f4c1fb2f710ac1cbd164ff77b601354",
        )

    def test_full_set_is_base_shapes_only(self):
        full = shape_sets.UNIFIED_EXPRESSION_FULL_NAMES
        self.assertEqual(len(full), 98)
        self.assertEqual(
            set(full) & {"SoftPalateClose", "ThroatSwallow", "NeckFlexRight", "NeckFlexLeft"}, set()
        )
        self.assertEqual(set(full) & UE_BLENDED_SHAPES, set())
        self.assertEqual(
            _digest(shape_sets.ACTION_SETS["UNIFIED_FULL"]),
            "f0bf4639344efbf58207fb9f33c9889e037755aeff834b70596195260666b8ab",
        )

    def test_full_set_covers_condensed_base_shapes(self):
        condensed = set(shape_sets.UNIFIED_EXPRESSION_CONDENSED_NAMES)
        full = set(shape_sets.UNIFIED_EXPRESSION_FULL_NAMES)
        # Anything condensed has that full lacks must be a Blended Shape.
        self.assertTrue(condensed - full <= UE_BLENDED_SHAPES)

    def test_validator_reports_problems(self):
        problems = shape_sets.validate_action_sets(
            {"BAD": ("UE_a", "UE_a", "UE bad", "UE_" + "x" * 70)},
            {"BAD": 3},
        )
        text = "\n".join(problems)
        self.assertIn("expected 3 names, found 4", text)
        self.assertIn("duplicate name 'UE_a'", text)
        self.assertIn("invalid characters", text)
        self.assertIn("exceeds 63 bytes", text)
        self.assertIn(
            "no expected count",
            "\n".join(shape_sets.validate_action_sets({"NEW": ("A",)}, {})),
        )
        self.assertIn(
            "'UE_JawLeft' has no mirrored partner",
            "\n".join(shape_sets.validate_action_sets({"UNIFIED": ("UE_JawLeft",)}, {"UNIFIED": 1})),
        )

    def test_side_subsets_and_mirror_pairs(self):
        for set_id, left_count, right_count, centre_count in (
            ("UNIFIED", 21, 21, 19),
            ("UNIFIED_FULL", 41, 41, 16),
        ):
            names = shape_sets.ACTION_SETS[set_id]
            sides = [shape_sets.shape_side(name) for name in names]
            self.assertEqual(
                (sides.count("LEFT"), sides.count("RIGHT"), sides.count(None)),
                (left_count, right_count, centre_count),
                set_id,
            )
            left = shape_sets.side_names(names, "LEFT")
            right = shape_sets.side_names(names, "RIGHT")
            self.assertEqual(len(left), left_count + centre_count)
            self.assertEqual(set(left) | set(right), set(names))
            for source_side in shape_sets.SIDES:
                pairs = shape_sets.mirror_pairs(names, source_side)
                self.assertEqual(len(pairs), left_count)
                for source, target in pairs:
                    self.assertEqual(shape_sets.shape_side(source), source_side)
                    self.assertEqual(shape_sets.mirror_shape_name(target), source)
        self.assertEqual(shape_sets.mirror_shape_name("UE_vrc_ue_TongueLeft"), "UE_vrc_ue_TongueRight")
        self.assertEqual(shape_sets.mirror_shape_name("UE_vrc_ue_JawOpen"), "UE_vrc_ue_JawOpen")
        with self.assertRaises(ValueError):
            shape_sets.mirror_pairs(("UE_EyeWideLeft",), "LEFT")


class NameListParserTests(unittest.TestCase):
    def test_commas_newlines_and_whitespace(self):
        names, problems = shape_sets.parse_name_list(
            "Smile, Frown\r\n  Blink \n\n# comment, ignored\nWink,,\nSmile\n"
        )
        self.assertEqual(names, ["Smile", "Frown", "Blink", "Wink"])
        self.assertEqual(len(problems), 1)
        self.assertIn("line 6: duplicate name 'Smile'", problems[0])

    def test_rejects_overlong_names(self):
        names, problems = shape_sets.parse_name_list("ok\n" + "x" * 64)
        self.assertEqual(names, ["ok"])
        self.assertIn("exceeds 63 bytes", problems[0])


if __name__ == "__main__":
    unittest.main()
