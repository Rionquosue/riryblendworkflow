"""Facial shape name sets used by the blank Action creator.

This module is pure data plus validation and deliberately does not import
``bpy``, so the name tables can be checked with plain Python as well as inside
Blender.

Unified Expressions sources
---------------------------
* ``UNIFIED_EXPRESSION_CONDENSED_NAMES`` is the original 61-shape essential
  selection and must remain unchanged.
* ``UNIFIED_EXPRESSION_FULL_NAMES`` is every Base Shape listed in the
  Unified Expressions reference, in the reference's order, except the
  throat/neck shapes the reference marks "unused by all interfaces"
  (SoftPalateClose, ThroatSwallow, NeckFlexRight, NeckFlexLeft):
  https://docs.vrcft.io/docs/tutorial-avatars/tutorial-avatars-extras/unified-blendshapes
  (transcribed from the VRCFaceTracking/docs source at commit 3036f46).
  Blended Shapes are intentionally excluded: they only combine Base Shapes to
  reduce synced parameters.
"""

import re


VISEME_NAMES = (
    "sil",
    "pp",
    "ff",
    "th",
    "dd",
    "kk",
    "ch",
    "ss",
    "nn",
    "rr",
    "aa",
    "e",
    "ih",
    "oh",
    "ou",
)

ARKIT_NAMES = (
    "browDownLeft",
    "browDownRight",
    "browInnerUp",
    "browOuterUpLeft",
    "browOuterUpRight",
    "cheekPuff",
    "cheekSquintLeft",
    "cheekSquintRight",
    "eyeBlinkLeft",
    "eyeBlinkRight",
    "eyeLookDownLeft",
    "eyeLookDownRight",
    "eyeLookInLeft",
    "eyeLookInRight",
    "eyeLookOutLeft",
    "eyeLookOutRight",
    "eyeLookUpLeft",
    "eyeLookUpRight",
    "eyeSquintLeft",
    "eyeSquintRight",
    "eyeWideLeft",
    "eyeWideRight",
    "jawForward",
    "jawLeft",
    "jawOpen",
    "jawRight",
    "mouthClose",
    "mouthDimpleLeft",
    "mouthDimpleRight",
    "mouthFrownLeft",
    "mouthFrownRight",
    "mouthFunnel",
    "mouthLeft",
    "mouthLowerDownLeft",
    "mouthLowerDownRight",
    "mouthPressLeft",
    "mouthPressRight",
    "mouthPucker",
    "mouthRight",
    "mouthRollLower",
    "mouthRollUpper",
    "mouthShrugLower",
    "mouthShrugUpper",
    "mouthSmileLeft",
    "mouthSmileRight",
    "mouthStretchLeft",
    "mouthStretchRight",
    "mouthUpperUpLeft",
    "mouthUpperUpRight",
    "noseSneerLeft",
    "noseSneerRight",
    "tongueOut",
)

# Yellow-highlighted entries from the user's "Only essential with checkbox"
# sheet. Names are normalized to the official Unified Expressions casing.
UNIFIED_EXPRESSION_CONDENSED_NAMES = (
    "EyeLookOutLeft",
    "EyeLookOutRight",
    "EyeLookInLeft",
    "EyeLookInRight",
    "EyeLookUpLeft",
    "EyeLookUpRight",
    "EyeLookDownLeft",
    "EyeLookDownRight",
    "EyeClosedLeft",
    "EyeClosedRight",
    "EyeSquintLeft",
    "EyeSquintRight",
    "EyeWideLeft",
    "EyeWideRight",
    "EyeDilation",
    "EyeConstrict",
    "BrowDownLeft",
    "BrowDownRight",
    "BrowInnerUp",
    "BrowOuterUpLeft",
    "BrowOuterUpRight",
    "NoseSneer",
    "NoseSneerLeft",
    "NoseSneerRight",
    "CheekSquintLeft",
    "CheekSquintRight",
    "CheekPuffLeft",
    "CheekPuffRight",
    "CheekSuckLeft",
    "CheekSuckRight",
    "JawOpen",
    "MouthClosed",
    "JawLeft",
    "JawRight",
    "JawForward",
    "LipSuckUpper",
    "LipSuckLower",
    "LipFunnel",
    "LipPucker",
    "MouthUpperUpLeft",
    "MouthUpperUpRight",
    "MouthLowerDown",
    "MouthLeft",
    "MouthRight",
    "MouthSmileLeft",
    "MouthSmileRight",
    "MouthFrownLeft",
    "MouthFrownRight",
    "MouthStretchLeft",
    "MouthStretchRight",
    "MouthDimple",
    "MouthRaiserUpper",
    "MouthRaiserLower",
    "MouthPress",
    "MouthTightenerLeft",
    "MouthTightenerRight",
    "TongueOut",
    "TongueDown",
    "TongueUp",
    "TongueLeft",
    "TongueRight",
)

# Unified Expressions Base Shapes used by tracking interfaces, in reference order.
UNIFIED_EXPRESSION_FULL_NAMES = (
    # Eye gaze
    "EyeLookOutRight",
    "EyeLookInRight",
    "EyeLookUpRight",
    "EyeLookDownRight",
    "EyeLookOutLeft",
    "EyeLookInLeft",
    "EyeLookUpLeft",
    "EyeLookDownLeft",
    # Eyelids and pupils
    "EyeClosedRight",
    "EyeClosedLeft",
    "EyeSquintRight",
    "EyeSquintLeft",
    "EyeWideRight",
    "EyeWideLeft",
    "EyeDilationRight",
    "EyeDilationLeft",
    "EyeConstrictRight",
    "EyeConstrictLeft",
    # Brows
    "BrowPinchRight",
    "BrowPinchLeft",
    "BrowLowererRight",
    "BrowLowererLeft",
    "BrowInnerUpRight",
    "BrowInnerUpLeft",
    "BrowOuterUpRight",
    "BrowOuterUpLeft",
    # Nose
    "NoseSneerRight",
    "NoseSneerLeft",
    "NasalDilationRight",
    "NasalDilationLeft",
    "NasalConstrictRight",
    "NasalConstrictLeft",
    # Cheeks
    "CheekSquintRight",
    "CheekSquintLeft",
    "CheekPuffRight",
    "CheekPuffLeft",
    "CheekSuckRight",
    "CheekSuckLeft",
    # Jaw
    "JawOpen",
    "MouthClosed",
    "JawRight",
    "JawLeft",
    "JawForward",
    "JawBackward",
    "JawClench",
    "JawMandibleRaise",
    # Lips
    "LipSuckUpperRight",
    "LipSuckUpperLeft",
    "LipSuckLowerRight",
    "LipSuckLowerLeft",
    "LipSuckCornerRight",
    "LipSuckCornerLeft",
    "LipFunnelUpperRight",
    "LipFunnelUpperLeft",
    "LipFunnelLowerRight",
    "LipFunnelLowerLeft",
    "LipPuckerUpperRight",
    "LipPuckerUpperLeft",
    "LipPuckerLowerRight",
    "LipPuckerLowerLeft",
    # Mouth
    "MouthUpperUpRight",
    "MouthUpperUpLeft",
    "MouthLowerDownRight",
    "MouthLowerDownLeft",
    "MouthUpperDeepenRight",
    "MouthUpperDeepenLeft",
    "MouthUpperRight",
    "MouthUpperLeft",
    "MouthLowerRight",
    "MouthLowerLeft",
    "MouthCornerPullRight",
    "MouthCornerPullLeft",
    "MouthCornerSlantRight",
    "MouthCornerSlantLeft",
    "MouthFrownRight",
    "MouthFrownLeft",
    "MouthStretchRight",
    "MouthStretchLeft",
    "MouthDimpleRight",
    "MouthDimpleLeft",
    "MouthRaiserUpper",
    "MouthRaiserLower",
    "MouthPressRight",
    "MouthPressLeft",
    "MouthTightenerRight",
    "MouthTightenerLeft",
    # Tongue
    "TongueOut",
    "TongueUp",
    "TongueDown",
    "TongueRight",
    "TongueLeft",
    "TongueRoll",
    "TongueBendDown",
    "TongueCurlUp",
    "TongueSquish",
    "TongueFlat",
    "TongueTwistRight",
    "TongueTwistLeft",
)

VISEME_PREFIX = "VIS_vrc_v_"
ARKIT_PREFIX = "ARK_"
UNIFIED_PREFIX = "UE_vrc_ue_"

ACTION_SETS = {
    "VISEME": tuple(VISEME_PREFIX + name for name in VISEME_NAMES),
    "ARKIT": tuple(ARKIT_PREFIX + name for name in ARKIT_NAMES),
    "UNIFIED": tuple(UNIFIED_PREFIX + name for name in UNIFIED_EXPRESSION_CONDENSED_NAMES),
    "UNIFIED_FULL": tuple(UNIFIED_PREFIX + name for name in UNIFIED_EXPRESSION_FULL_NAMES),
}

# Documented sizes. A mismatch means a table was edited by mistake.
EXPECTED_COUNTS = {
    "VISEME": 15,
    "ARKIT": 52,
    "UNIFIED": 61,
    "UNIFIED_FULL": 98,
}

# Sets whose sided shapes (names ending in Left/Right) can be generated one side
# at a time and mirrored to the other side.
SIDED_SETS = ("UNIFIED", "UNIFIED_FULL")
SIDES = ("LEFT", "RIGHT")
_SIDE_SUFFIXES = {"LEFT": "Left", "RIGHT": "Right"}

# Blender 4.5 limits ID names to 63 bytes; longer names are silently truncated.
MAX_ACTION_NAME_BYTES = 63
_ACTION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_]+$")


def shape_side(name):
    """Return "LEFT", "RIGHT", or None for a shape or Action name."""
    for side, suffix in _SIDE_SUFFIXES.items():
        if name.endswith(suffix):
            return side
    return None


def other_side(side):
    return "RIGHT" if side == "LEFT" else "LEFT"


def mirror_shape_name(name):
    """Swap a trailing Left/Right; names without a side are returned unchanged."""
    side = shape_side(name)
    if side is None:
        return name
    return name[: -len(_SIDE_SUFFIXES[side])] + _SIDE_SUFFIXES[other_side(side)]


def side_names(names, side):
    """Names for one side plus every name that has no side, in table order."""
    return tuple(name for name in names if shape_side(name) in (side, None))


def mirror_pairs(names, source_side):
    """(source, target) pairs that mirror ``source_side`` names onto the other side."""
    present = set(names)
    pairs = []
    for name in names:
        if shape_side(name) == source_side:
            target = mirror_shape_name(name)
            if target not in present:
                raise ValueError(f"{name!r} has no mirrored partner {target!r}")
            pairs.append((name, target))
    return tuple(pairs)


def validate_action_sets(action_sets=None, expected_counts=None):
    """Return a list of problems found in the Action name tables.

    An empty list means every set is safe to create.
    """
    action_sets = ACTION_SETS if action_sets is None else action_sets
    expected_counts = EXPECTED_COUNTS if expected_counts is None else expected_counts
    problems = []

    for set_id, names in action_sets.items():
        expected = expected_counts.get(set_id)
        if expected is None:
            problems.append(f"{set_id}: no expected count is defined")
        elif len(names) != expected:
            problems.append(f"{set_id}: expected {expected} names, found {len(names)}")

        seen = set()
        for name in names:
            if name in seen:
                problems.append(f"{set_id}: duplicate name {name!r}")
            seen.add(name)
            if not _ACTION_NAME_PATTERN.match(name):
                problems.append(f"{set_id}: invalid characters in {name!r}")
            if len(name.encode("utf-8")) > MAX_ACTION_NAME_BYTES:
                problems.append(f"{set_id}: {name!r} exceeds {MAX_ACTION_NAME_BYTES} bytes")
            if set_id in SIDED_SETS and shape_side(name) and mirror_shape_name(name) not in names:
                problems.append(f"{set_id}: {name!r} has no mirrored partner")

    return problems


def parse_name_list(text):
    """Split comma- or newline-delimited text into unique names.

    Whitespace around names is trimmed, blank entries and lines starting with
    ``#`` are ignored, and the first occurrence of a repeated name wins.
    Returns ``(names, problems)``; ``problems`` lists duplicates and names
    longer than Blender's limit.
    """
    names = []
    seen = set()
    problems = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.strip().startswith("#"):
            continue
        for entry in line.split(","):
            name = entry.strip()
            if not name:
                continue
            if name in seen:
                problems.append(f"line {line_number}: duplicate name {name!r} ignored")
                continue
            if len(name.encode("utf-8")) > MAX_ACTION_NAME_BYTES:
                problems.append(
                    f"line {line_number}: {name!r} exceeds {MAX_ACTION_NAME_BYTES} bytes"
                )
                continue
            seen.add(name)
            names.append(name)
    return names, problems
