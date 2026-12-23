from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import check_upstreams

ROOT = Path(__file__).resolve().parent
KIT = "bilalgursen/liquid-glass"


class VendoredKitTests(unittest.TestCase):
    def test_recorded_local_changes_are_in_both_copies(self):
        entry = json.loads((ROOT / "upstreams.lock.json").read_text(encoding="utf-8"))["upstreams"][KIT]
        self.assertIn("glass-popup.tsx", entry["local_changes"])
        for name, sha in entry["local_changes"].items():
            for folder in entry["paths"]:
                with self.subTest(folder=folder, name=name):
                    self.assertEqual(check_upstreams.git_blob_sha((ROOT / folder / name).read_bytes()), sha)

    def test_drift_check_expects_the_recorded_change(self):
        sha = check_upstreams.git_blob_sha
        tree = {"tree": [
            {"type": "blob", "path": "LICENSE", "sha": sha(b"licence\n")},
            {"type": "blob", "path": "src/components/liquid-glass/a.tsx", "sha": sha(b"upstream\n")},
        ]}
        entry = {"pinned_commit": "pin", "paths": ["app/liquid-glass"], "local_changes": {"a.tsx": sha(b"patched\n")}}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "app" / "liquid-glass").mkdir(parents=True)
            (root / "app" / "liquid-glass.LICENSE").write_bytes(b"licence\n")
            with mock.patch.object(check_upstreams, "ROOT", root):
                for content, changed in ((b"patched\n", []), (b"upstream\n", ["a.tsx"]), (b"other\n", ["a.tsx"])):
                    with self.subTest(content=content):
                        (root / "app" / "liquid-glass" / "a.tsx").write_bytes(content)
                        report = check_upstreams.verify_vendor({"upstreams": {KIT: entry}}, lambda url: tree)
                        self.assertEqual(report["copies"][0]["changed"], changed)


if __name__ == "__main__":
    unittest.main()
