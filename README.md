# Riry Blend Workflow

A modular Blender add-on for Riry's rigging, animation-cleanup, shape-key, Auto-Rig Pro, and export workflows.

## Baseline

This repository begins with a minimal Blender 4.5+ extension-compatible add-on scaffold:

- `blender_manifest.toml` for Blender Extensions packaging.
- `__init__.py` with a legacy `bl_info` entry point and centralized module registration.
- `operators/` for Blender operators.
- `ui/` for panels and UI components.
- `core/` for shared workflow state and feature logic.
- `utils/` for reusable helpers.
- A `Riry Tools` 3D View sidebar panel.
- A small diagnostics operator used as a registration smoke test.

## Development install

For active development, place or symlink the repository into a Blender add-on path, or install a packaged build.

After enabling the add-on, open:

`3D View > Sidebar > Riry Tools`

and run **Check Riry Workflow**.

## Integrated modules

### De-Triangulator

In Mesh Edit Mode, select triangles and use **3D View > Sidebar > Riry Tools > De-Triangulator**.
The tool follows triangle pairs from strip ends and ranks ambiguous diagonals by
flatness, opposite-edge alignment, and corner angles. It skips UV splits, seams,
sharp edges, and material or shading boundaries. Ambiguous topology may differ
from the original quad layout.

Use **Adjust Last Operation (F9) > Symmetry** to choose local X (default),
Y, Z, or Off. Matching quads on the opposite side can guide ambiguous pairs
even when unselected. Mirrored triangle pairs can use different diagonals.
Only selected triangles are modified.

### Updates

Install the release ZIP as a Blender extension and enable Blender's online access.
For this private repository, set the environment variable `RIRY_GITHUB_TOKEN`
before launching Blender. Use a fine-grained token scoped to this repository
with read-only Contents access. The add-on does not store the token.

Use **Riry Tools > Update to Latest Release** to check and install once.
Enable **Preferences > Add-ons > Riry Blend Workflow > Auto-update on startup**
for automatic installation at launch. This is off by default. The updater uses
GitHub's latest published stable release and checks the ZIP's SHA-256 digest,
extension ID, version, and Blender compatibility before invoking Blender's command-line installer. Restart Blender to use the update.

### `arpexport.py`

Auto-Rig Pro export-preparation workflow. Its first tool creates an ARP basic-face
scratch export, poses `ACT_JawOpen`, provides iterative head/jaw seam smoothing,
supports manual Weight Paint cleanup, and hands the result to Better FBX using a
saved exporter preset.

After one normal export, **Quick Export** repeats the whole loop in one click
(ARP scratch export → re-import → seam smoothing with the remembered step
count → Better FBX export to the remembered path). Manual Weight Paint tweaks
are not repeated, so use the normal flow when a pass needs hand cleanup.

The short module name is intentional so it is easy to type and manipulate from
Git or a shell.


### `blendshapes.py`

Action-to-blendshape generation for meshes in the active collection. The module
finds the armature referenced by those meshes, bakes compatible `FT_`, `VIS_`, `ARK_`,
and `UE_` actions into shape keys, removes each prefix from the generated
name, applies 0–20 tangent-smoothing iterations to displaced vertices only, and
removes keys with no displacement. A sample command processes only the
armature's active action and resets its pose without changing the frame.

Both feature panels are grouped beneath **Riry Blend Workflow** in the shared
`Riry Tools` sidebar tab.


### `riry_make_blank_actions.py`

Creates neutral, editable Action templates keyed only on Auto-Rig Pro facial
controllers. Each set has its own section under **Riry Tools**:
**Generate Visemes** (15 VRChat visemes), **Generate ARKit** (52 shapes), and
**Generate Unified Expressions**, which works in one of two modes:

- **Condensed** (default): the 61 yellow-highlighted essential Unified
  Expressions from the supplied worksheet.
- **Full**: the 98 Unified Expressions Base Shapes used by tracking
  interfaces (the four throat/neck shapes marked "unused by all interfaces"
  are left out). Blended Shapes are excluded because they only combine Base
  Shapes to save synced parameters.

The Unified Expressions section can also work one side at a time:

- **Only Left / Only Right** create blank Actions for that side's shapes plus
  the shapes with no side (JawOpen, TongueOut, ...): 40 in Condensed, 57 in
  Full.
- **Generate Right from Left / Generate Left from Right** create each missing
  opposite-side Action by mirroring the finished one with Blender's own Copy
  Pose and Paste X-Flipped Pose, keyed on the same frames. Before anything is
  created, every source Action must exist and every face control and keyed
  bone must have a left/right partner by Blender's name flipping (`.l`/`.r`,
  `_L`/`_R`, `Left`/`Right`, ...); otherwise the run aborts and names the
  bones. Source Actions may only key bone transforms. Hidden bones and bone
  collections are shown for the copy and hidden again afterwards; the rig's
  pose, selection and mode are restored, but the pose clipboard is replaced.

Existing Actions are skipped rather than overwritten, so running Full after
Condensed only adds the missing shapes. Generated Actions use fake users so
Blender retains them while they are not active.

Creation is all-or-nothing: each new Action is checked for exactly one neutral
key per controller channel, and if anything fails, every Action from that run
is removed and the rig's Action, pose, and frame are restored. The name tables
live in `riry_facial_shape_sets.py`, which has no Blender dependency.

Reference sets: [Meta visemes](https://developers.meta.com/horizon/documentation/unity/audio-ovrlipsync-viseme-reference/),
[ARKit shapes](https://miniface.org/), and
[Unified Expressions](https://docs.vrcft.io/docs/tutorial-avatars/tutorial-avatars-extras/unified-blendshapes).

### `riry_name_lists.py`

**Name lists and checks**, under **Riry Blend Workflow** in the
`Riry Tools` sidebar tab. Everything is set and shown in that panel:

- **Create from text file**: pick the file and an optional prefix in the
  panel, then click **Actions** or **Shape keys**. Names may be separated by
  commas or new lines (blank entries and `#` comment lines are ignored,
  repeated names are reported once). Actions use the same neutral, verified,
  all-or-nothing creator as the preset buttons; a prefix such as `FT_` lets
  Generate Blendshapes pick them up. Shape keys are added empty to the
  selected meshes. Existing names are skipped.
- **Check for unpopulated**: lists, in the panel, shape keys with no
  displacement (the same test CATS' "Remove Unused" uses), Actions whose keys
  are all still neutral, and optionally names from a preset set that have no
  Action yet. Nothing is deleted.

### `riry_arp_generate.py`

**Generate ARP rig**, under **Riry Blend Workflow** in the `Riry Tools`
sidebar tab. Turns an armature you placed yourself into an Auto-Rig Pro rig,
for any body plan: biped, quadruped, extra arms or legs, tails, tentacles.
The rig is built limb by limb from ARP's empty rig, not its human template.

1. Select a bone (Pose or Edit Mode) and pick its **role**:
   - Body: Hips / Root, Spine (any count), Neck (any count), Head.
   - Face: Jaw, Eye, Muzzle / Snout.
   - Arm: Shoulder, Upper arm, Forearm, Hand / Front paw, finger metacarpals
     and joints.
   - Leg: Upper thigh (makes a 3-bone leg, like ARP's dog), Thigh, Shin,
     Foot / Paw, Toes.
   - Tail, Ear and Chain (Spline IK, any count, for tentacles, extra limbs,
     wings...).

   Limbs are found from the hierarchy, so four Thigh → Shin → Foot runs
   become four legs, and a chain that branches becomes one Chain per branch.
   **Fill chain** tags the rest of a limb (Thigh → Shin → Foot → Toes) or
   repeats Spine/Tail/Ear/Chain down the bones. Sides come from the bone name
   (`.L`, `_r`, `Left`...) or else from which side of X the limb sits on. If
   arms, legs or ears are tagged on one side only, the other side is mirrored
   and takes its weights from the untagged bones that mirror the tagged ones.
2. The panel shows the limbs it found ("1 spine, 1 head, 4 legs, 1 tail...")
   and lists exactly what is wrong (a leg with no Foot, two spines, a `.L`
   bone on the right, unequal ears, feet facing +Y...). The button stays
   disabled until that list is empty.
3. Pick **Face**: Standard, Long muzzle (ARP's muzzle controller; the mouth
   is stretched along the tagged Muzzle / Snout bone so its front reaches the
   snout tip) or No face.
4. **Generate ARP rig** adds an ARP limb per tagged limb (extra ones as
   duplicates), sets bone counts, fingers, 3-bone legs and face options,
   parents each limb to the reference of its tagged parent bone, places every
   reference bone on its tagged bone, runs Match to Rig, then moves each
   mesh's weights onto the ARP deform bones lying along the tagged bone
   (split by nearest bone, e.g. twist/stretch). Untagged bones' weights merge
   into their tagged parent unless **Merge untagged weights** is off. The
   Armature modifiers and parents switch to the new rig and the old armature
   is hidden, not deleted.

Nothing is created until the checks pass; if Auto-Rig Pro fails part way,
everything it added is removed. Reference bones you did not tag (heels, foot
banks, eyelids, lips...) follow the nearest placed bone and usually want a
quick look in ARP's reference edit mode. Give elbows and knees a slight bend:
ARP's IK needs it to know which way they fold (the panel warns when one is
straight). Seam weights still benefit from a smoothing pass afterwards.

## Tests

```sh
python3 -m unittest discover -s tests -p "test_*.py"
blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_blank_actions.py
blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_name_lists.py
blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_arp_generate.py
blender -b --factory-startup --python-exit-code 1 --python tests/blender_test_detriangulator.py
```

All run in CI on every push (`.github/workflows/tests.yml`).

## Planned integration

Existing standalone workflow scripts will be migrated into isolated feature modules rather than accumulated in the root package. Features that need persistent UI state should expose their Blender properties through their own module and register them from the package entry point.

## Boilerplate basis

The initial project organization was adapted from the modular ideas in
[SuperFLEB/blender_addon_template](https://github.com/SuperFLEB/blender_addon_template),
with the implementation reduced and rewritten for this project's workflow.
See `THIRD_PARTY_NOTICES.md`.
