"""Fetch only the packaged extension from the latest published GitHub release."""

import hashlib
import io
import json
import os
import re
import tomllib
import urllib.request
import zipfile
from urllib.error import HTTPError

_API = "https://api.github.com/repos/Rionquosue/riryblendworkflow/releases"
_ID = "riry_blend_workflow"


def _get(endpoint, accept):
    request = urllib.request.Request(_API + endpoint, headers={"Accept": accept})
    token = os.environ.get("RIRY_GITHUB_TOKEN")
    if token:
        # Private assets redirect to signed storage URLs. Keep credentials on GitHub.
        request.add_unredirected_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.read()
    except HTTPError as exc:
        if exc.code in (401, 403, 404):
            raise ValueError("Check RIRY_GITHUB_TOKEN and release access") from exc
        raise


def _version(value):
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise ValueError("Invalid release version")
    return tuple(map(int, value.split(".")))


def download(installed, blender):
    release = json.loads(_get("/latest", "application/vnd.github+json"))
    if release["draft"] or release["prerelease"]:
        return None
    version = release["tag_name"].removeprefix("v")
    if _version(version) <= installed:
        return None
    name = f"{_ID}-{version}.zip"
    asset = next((a for a in release["assets"] if a["name"] == name), None)
    if not asset:
        raise ValueError("Missing extension ZIP")
    data = _get(f"/assets/{int(asset['id'])}", "application/octet-stream")
    if asset.get("digest") != "sha256:" + hashlib.sha256(data).hexdigest():
        raise ValueError("Release checksum mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = tomllib.loads(archive.read("blender_manifest.toml").decode())
        if manifest["id"] != _ID or manifest["version"] != version:
            raise ValueError("Release manifest mismatch")
        if blender < _version(manifest["blender_version_min"]) or (
                "blender_version_max" in manifest and blender >= _version(manifest["blender_version_max"])):
            raise ValueError("Release incompatible with this Blender version")
    return name, data
