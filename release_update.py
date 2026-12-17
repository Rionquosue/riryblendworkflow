"""Fetch only the packaged extension from the latest published GitHub release."""

import hashlib
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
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


def install(directory, binary, repo, installed, blender):
    result = download(_version(installed), _version(blender))
    if result is None:
        return "Already up to date"
    name, data = result
    path = directory / name
    path.write_bytes(data)
    # A separate Blender process leaves the running add-on and preferences intact.
    subprocess.run([binary, "--background", "--offline-mode", "--command", "extension",
                    "install-file", "--repo", repo, "--no-prefs", str(path)],
                   check=True, timeout=120)
    return "Update installed. Restart Blender"


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    try:
        message = install(folder, *sys.argv[2:])
    except ValueError as error:
        message = str(error)
    except subprocess.SubprocessError:
        message = "Extension installation failed"
    except Exception:
        message = "Could not retrieve or verify release"
    (folder / "status").write_text(message, encoding="utf8")
