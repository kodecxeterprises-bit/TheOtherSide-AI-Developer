from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.workspace import apply_project_file_change, preview_project_file_change


class WorkspaceWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "TheOtherSide.uproject").write_text("{}", encoding="utf-8")
        self.previous = os.environ.get("THE_OTHER_SIDE_PROJECT")
        os.environ["THE_OTHER_SIDE_PROJECT"] = str(self.root)

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("THE_OTHER_SIDE_PROJECT", None)
        else:
            os.environ["THE_OTHER_SIDE_PROJECT"] = self.previous
        self.temp.cleanup()

    def test_preview_does_not_write(self):
        preview = preview_project_file_change("Source/Example.cpp", "int main() {}\n")
        self.assertTrue(preview["approval_required"])
        self.assertFalse((self.root / "Source/Example.cpp").exists())

    def test_create_and_update_with_backup(self):
        path = self.root / "Source" / "Example.cpp"
        created = apply_project_file_change("Source/Example.cpp", "int value = 1;\n")
        self.assertTrue(created["written"])
        import hashlib
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        updated = apply_project_file_change("Source/Example.cpp", "int value = 2;\n", digest)
        self.assertTrue(updated["backup_path"])
        self.assertEqual(path.read_text(encoding="utf-8"), "int value = 2;\n")
        self.assertTrue((self.root / updated["backup_path"]).is_file())

    def test_existing_file_requires_matching_hash(self):
        path = self.root / "Source" / "Example.cpp"
        path.parent.mkdir()
        path.write_text("original", encoding="utf-8")
        with self.assertRaises(ValueError):
            apply_project_file_change("Source/Example.cpp", "replacement", "wrong-hash")
        self.assertEqual(path.read_text(encoding="utf-8"), "original")

    def test_binary_asset_and_path_traversal_are_blocked(self):
        with self.assertRaises(ValueError):
            preview_project_file_change("Content/Maps/Map.umap", "not a map")
        with self.assertRaises(ValueError):
            preview_project_file_change("../outside.py", "print('no')")


if __name__ == "__main__":
    unittest.main()
