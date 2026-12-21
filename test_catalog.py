import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request as http
from pathlib import Path

# Windows cannot execute the extensionless shebang script directly. Run it with
# the interpreter doing the tests there; elsewhere keep exercising ./swarmholler.
COMMAND = (
    [sys.executable, "swarmholler"] if sys.platform == "win32" else ["./swarmholler"]
)


@unittest.skipUnless(
    Path("swarmholler.db").exists(), "Build the book catalog for integration tests"
)
class Catalog(unittest.TestCase):
    def query(self, *args):
        return json.loads(
            subprocess.check_output(
                [*COMMAND, "--json", "--catalog", "books", *args]
            )
        )

    def test_fields_and_hash(self):
        hits = self.query("-a", "Le Guin", "-t", "darkness")
        self.assertTrue(hits)
        for r in hits:
            self.assertIn("guin", r["author"].lower())
            self.assertIn("darkness", r["title"].lower())
        item = next(x for x in hits if x["md5"])
        self.assertIn(item, self.query(item["md5"].upper()))

    def test_prefix(self):
        self.assertTrue(self.query("-t", "cryptograph*"))
        self.assertEqual(self.query("--", "---"), [])

    def test_gutenberg(self):
        self.assertTrue(
            any(
                r["source_id"] == -1342
                for r in self.query("-a", "Austen", "-t", "pride prejudice")
            )
        )

    def test_browser_api(self):
        # Never share the live server's jobs DB or downloads directory: starting
        # a JobManager retires every active row, which would fail real downloads
        # while the test server is running.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with subprocess.Popen(
                [
                    *COMMAND,
                    "--serve",
                    "--port",
                    "0",
                    "--jobs-db",
                    str(root / "jobs.db"),
                    "--output-dir",
                    str(root / "downloads"),
                ],
                stdout=subprocess.PIPE,
                text=True,
            ) as p:
                try:
                    base = p.stdout.readline().strip()

                    def page(n):
                        with http.urlopen(
                            base + "/search?q=algebra&offset=" + str(n)
                        ) as r:
                            return json.load(r)

                    self.assertEqual(len(page(0)), 41)
                    self.assertEqual(page(0)[40], page(40)[0])
                    with http.urlopen(base) as r:
                        self.assertIn("Swarmholler", r.read().decode())
                finally:
                    p.terminate()


if __name__ == "__main__":
    unittest.main()
