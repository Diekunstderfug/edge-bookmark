"""Check automatic relocations against packaged rules using synthetic bookmarks."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "node is required for extension JS tests")
class ExtensionFastRuleAccuracyTest(unittest.TestCase):
    def forced_actions(self, *rows):
        script = """
          require('./extension/ai/plan_compiler.js');
          const rules = require('./extension/fast_rules.json');
          const compiler = BookmarkAdvisor.AI.PlanCompiler.create({getFastRules: () => rules});
          const bookmarks = JSON.parse(process.argv[1]).map(([title, url], index) => ({
            id: String(index + 1), title, url, folder_path: '/收藏夹栏/AI'
          }));
          const snapshot = { bookmarks, focus_path: '/收藏夹栏/AI' };
          console.log(JSON.stringify(compiler.forcedRuleActions(snapshot, new Map())));
        """
        result = subprocess.run(
            ["node", "-e", script, json.dumps(rows)],
            cwd=ROOT, capture_output=True, check=True, text=True, timeout=15,
        )
        return json.loads(result.stdout)

    def test_incidental_url_mentions_do_not_force_a_move(self):
        self.assertEqual(self.forced_actions(
            ("Search", "https://example.org/?q=modelcontextprotocol"),
            ("Redirect", "https://example.org/#skillsmp.com"),
            ("Blog", "https://notskillsmp.com/"),
            ("Directory", "https://skillsmp.com.example.org/"),
            ("Blog", "https://example.org/mcpcn.com"),
            ("Login", "https://skillsmp.com@example.org/"),
        ), [])

    def test_hosts_subdomains_and_project_paths_still_match(self):
        actions = self.forced_actions(
            ("Catalog", "https://SKILLSMP.com/?q=modelcontextprotocol"),
            ("Reference", "https://docs.mcpcn.com:443/start"),
            ("SDK", "https://github.com/modelcontextprotocol/python-sdk"),
        )
        self.assertEqual(len(actions), 3)
        self.assertEqual(
            {a["bookmark_locator"]["id"]: a["to_path"] for a in actions},
            {"1": "/收藏夹栏/AI/skill", "2": "/收藏夹栏/AI/mcp", "3": "/收藏夹栏/AI/mcp"},
        )
        self.assertTrue(all(a["status"] == "approved" for a in actions))

    def test_overlapping_rules_yield_one_decision_per_bookmark(self):
        actions = self.forced_actions(
            ("FastMCP", "https://docs.mcpcn.com/"),
            ("MCP Skills Marketplace", "https://skillsmp.com/"),
        )
        self.assertEqual(len(actions), 2)
        move, review = actions
        self.assertEqual(move["to_path"], "/收藏夹栏/AI/mcp")
        self.assertEqual(review["action_type"], "keep_for_review")
        self.assertEqual(review["bookmark_locator"]["id"], "2")
        self.assertEqual(review["status"], "blocked")
        self.assertEqual(review["to_path"], "")
        self.assertIn("/收藏夹栏/AI/mcp", review["reason"])
        self.assertIn("/收藏夹栏/AI/skill", review["reason"])


if __name__ == "__main__":
    unittest.main()
