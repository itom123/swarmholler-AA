import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def project_settings():
    return json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))


class AgentToolingTests(unittest.TestCase):
    def test_pstack_marketplace_is_declared(self):
        source = project_settings()["extraKnownMarketplaces"]["cursor-plugins"]["source"]
        self.assertEqual(source, {"source": "github", "repo": "cursor/plugins"})

    def test_pstack_plugin_is_enabled(self):
        self.assertIs(project_settings()["enabledPlugins"]["pstack@cursor-plugins"], True)

    def test_agents_md_routes_agents_to_pstack_and_the_runbook(self):
        text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("/pstack:poteto-mode", text)
        self.assertIn("docs/PSTACK.md", text)

    def test_runbook_names_the_installed_release(self):
        text = (ROOT / "docs" / "PSTACK.md").read_text(encoding="utf-8")
        self.assertIn("`pstack@cursor-plugins`", text)
        self.assertIn("0.15.51", text)
        self.assertIn("claude plugin update pstack@cursor-plugins", text)


if __name__ == "__main__":
    unittest.main()
