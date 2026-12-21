import importlib.util
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


def load_tool():
    path = Path(__file__).resolve().parent / "tools" / "deploy_worker.py"
    spec = importlib.util.spec_from_file_location("deploy_worker_tool", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DeployWorkerToolTests(unittest.TestCase):
    def setUp(self):
        self.tool = load_tool()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.tool.DEPLOY_LOG = self.root / "worker-deployments.md"

    def test_local_hash_normalises_line_endings(self):
        worker = self.root / "sg_worker.py"
        worker.write_bytes(b"a\r\nb\r\n")
        original = self.tool.LOCAL_WORKER
        self.tool.LOCAL_WORKER = worker
        try:
            self.assertEqual(
                self.tool.local_hash(),
                hashlib.sha256(b"a\nb\n").hexdigest(),
            )
        finally:
            self.tool.LOCAL_WORKER = original

    def test_ssh_args_validate_alias_and_append_log(self):
        with self.assertRaises(ValueError):
            self.tool.ssh_args("-oProxyCommand=x", "true")
        args = self.tool.ssh_args("sg-01", "true")
        self.assertEqual(args[-3:], ["--", "sg-01", "true"])
        self.tool.append_log("check", "sg-01", "a" * 64, "unit")
        text = self.tool.DEPLOY_LOG.read_text(encoding="utf-8")
        self.assertIn("| check | sg-01 |", text)
        self.assertIn("a" * 64, text)

    def test_deploy_refuses_dirty_worker_before_network(self):
        with (
            patch.object(self.tool, "dirty_worker", return_value=True),
            patch.object(self.tool, "remote_hash") as remote,
            patch.object(sys, "argv", ["deploy_worker.py", "--deploy"]),
        ):
            code = self.tool.main()
        self.assertEqual(code, 2)
        remote.assert_not_called()


if __name__ == "__main__":
    unittest.main()
