import unittest

from team import consensus, AGENTS

a = dict(lead="codex", implement="codex", review="claude", reason="熟悉项目")
b = dict(a, lead="claude")


class TeamTest(unittest.TestCase):
    def test_disagreement(self):
        result = consensus(dict(claude=a, antigravity=b), AGENTS)
        self.assertIsNone(result["plan"])
        self.assertTrue(result["disagreement"])

    def test_majority(self):
        result = consensus(dict(codex=a, claude=a, antigravity=b), AGENTS)
        self.assertEqual(result["plan"]["lead"], "codex")
        self.assertEqual(result["log"][2][2], b["reason"])

    def test_invalid(self):
        for bad in (
            dict(a, review="codex"),
            dict(a, lead=[]),
            dict(a, reason=""),
            None,
        ):
            self.assertIsNone(
                consensus(dict(claude=a, antigravity=bad, other=a), AGENTS)["plan"]
            )

    def test_unavailable(self):
        self.assertIsNone(consensus(dict(claude=a, antigravity=a), AGENTS[1:])["plan"])
