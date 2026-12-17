import hashlib
import io
import json
import unittest
import zipfile
from unittest.mock import patch

import release_update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("blender_manifest.toml", 'id="riry_blend_workflow"\n'
                             'version="0.4.3"\nblender_version_min="4.5.0"')
        self.data = buffer.getvalue()
        self.asset = dict(id=12, name="riry_blend_workflow-0.4.3.zip",
                          digest="sha256:" + hashlib.sha256(self.data).hexdigest())
        self.release = dict(tag_name="v0.4.3", assets=[self.asset], draft=False, prerelease=False)

    def fetch(self, installed=(0, 4, 2), blender=(5, 1, 2)):
        with patch.object(release_update, "_get", side_effect=[json.dumps(self.release), self.data]) as get:
            result = release_update.download(installed, blender)
            self.assertEqual(get.call_args_list[0].args[0], "/latest")
            if result:
                self.assertEqual(get.call_args_list[1].args[0], "/assets/12")
            else:
                self.assertEqual(get.call_count, 1)
            return result

    def test_update(self):
        self.assertEqual(self.fetch(), (self.asset["name"], self.data))

    def test_skip(self):
        self.assertIsNone(self.fetch((0, 4, 3)))
        self.assertIsNone(self.fetch((0, 4, 10)))
        self.release["prerelease"] = True
        self.assertIsNone(self.fetch())

    def test_refuse(self):
        with self.assertRaisesRegex(ValueError, "incompatible"):
            self.fetch(blender=(4, 3, 2))
        self.data += b"changed"
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.fetch()
        self.asset["name"] = "other.zip"
        with self.assertRaisesRegex(ValueError, "Missing"):
            self.fetch()
