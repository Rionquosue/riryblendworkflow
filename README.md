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

### `arpexport.py`

Auto-Rig Pro export-preparation workflow. Its first tool creates an ARP basic-face
scratch export, poses `ACT_JawOpen`, provides iterative head/jaw seam smoothing,
supports manual Weight Paint cleanup, and hands the result to Better FBX using a
saved exporter preset.

The short module name is intentional so it is easy to type and manipulate from
Git or a shell.

## Planned integration

Existing standalone workflow scripts will be migrated into isolated feature modules rather than accumulated in the root package. Features that need persistent UI state should expose their Blender properties through their own module and register them from the package entry point.

## Boilerplate basis

The initial project organization was adapted from the modular ideas in
[SuperFLEB/blender_addon_template](https://github.com/SuperFLEB/blender_addon_template),
with the implementation reduced and rewritten for this project's workflow.
See `THIRD_PARTY_NOTICES.md`.
