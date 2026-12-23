import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from unittest.mock import patch


def load_tool():
    path = Path(__file__).resolve().parent / "tools" / "notices.py"
    spec = importlib.util.spec_from_file_location("notices_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class NoticeTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(self.tool.base, "STATE_DIR", self.state))
        self.log = self.enterContext(patch.object(self.tool.base, "log"))

    def waiting(self):
        return [json.loads(p.read_text(encoding="utf-8"))["text"] for p in (self.state / "notices").glob("*")]

    def test_a_notice_waits_until_it_is_shown_and_is_shown_once(self):
        self.tool.base.alert("one", "First\nbody")
        time.sleep(0.02)
        self.tool.base.alert("two", "Second\nbody")
        self.assertEqual(len(self.waiting()), 2)
        with patch.object(self.tool, "show") as show:
            self.assertEqual((self.tool.main([]), self.tool.main([])), (0, 0))
        self.assertEqual([call.args[0] for call in show.call_args_list], ["First\nbody", "Second\nbody"])
        self.assertEqual(self.waiting(), [])

    def test_the_newest_text_of_a_waiting_notice_wins(self):
        for text in ("old", "new"):
            self.tool.base.alert("same", text)
        self.assertEqual(self.waiting(), ["new"])

    def test_a_notice_that_cannot_be_shown_stays_and_does_not_block_others(self):
        self.tool.base.alert("one", "First")
        time.sleep(0.02)
        self.tool.base.alert("two", "Second")
        with patch.object(self.tool, "show", side_effect=[subprocess.TimeoutExpired("powershell", 60), None]):
            self.assertEqual(self.tool.main([]), 1)
        self.assertEqual(self.waiting(), ["First"])

    def test_the_text_is_data_and_a_github_link_can_be_opened(self):
        body = "</text><script> & \"quotes\"\nhttps://github.com/owner/repo/issues/7\n" + "x" * 1000
        root = ElementTree.fromstring(self.tool.toast("Issue #7 <needs> you\n" + body))
        title, text = (node.text for node in root.iter("text"))
        self.assertEqual((title, text), ("Issue #7 <needs> you", body[:self.tool.TEXT_CHARS]))
        self.assertEqual(root.get("scenario"), "reminder")
        self.assertEqual([a.get("arguments") for a in root.iter("action")], ["https://github.com/owner/repo/issues/7", "dismiss"])
        other = ElementTree.fromstring(self.tool.toast("Title\nhttps://example.invalid/x"))
        self.assertEqual([a.get("arguments") for a in other.iter("action")], ["dismiss"])

    @unittest.skipUnless(sys.platform == "win32", "needs Windows")
    def test_the_text_reaches_powershell_through_the_environment_only(self):
        with patch.object(self.tool, "register_name"), patch.object(self.tool.subprocess, "run") as run:
            self.tool.show("Title\n$(whoami)")
        self.assertNotIn("whoami", " ".join(run.call_args.args[0]))
        self.assertIn("$(whoami)", run.call_args.kwargs["env"]["SWARMHOLLER_NOTICE"])
        self.assertEqual(run.call_args.kwargs["env"].get("PATH"), os.environ.get("PATH"))


if __name__ == "__main__":
    unittest.main()
