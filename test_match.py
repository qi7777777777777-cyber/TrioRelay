import unittest

from chat_search import matches


class MatchesTest(unittest.TestCase):
    def test_unicode_compatibility_characters(self):
        self.assertTrue(matches("ＨＥＬＬＯ ｗｏｒｌｄ", "hello"))
        self.assertTrue(matches("hello world", "ｗｏｒｌｄ"))
        self.assertTrue(matches("ﬁle saved", "file"))
        self.assertTrue(matches("① item", "1"))

    def test_case_insensitive(self):
        self.assertTrue(matches("Hello World", "hELLO"))
        self.assertTrue(matches("Straße", "STRASSE"))
        self.assertTrue(matches("STRASSE", "straße"))

    def test_various_whitespace_in_query(self):
        text = "alpha beta gamma"
        self.assertTrue(matches(text, "  alpha\tbeta\ngamma  "))
        self.assertTrue(matches(text, "alpha\u3000gamma"))
        self.assertTrue(matches(text, "beta\u00a0alpha"))
        self.assertTrue(matches(text, "gamma\r\n\x0bbeta\x0c"))

    def test_all_keywords_required_any_order(self):
        self.assertTrue(matches("deploy the build to staging", "staging deploy"))
        self.assertTrue(matches("deploy the build to staging", "BUILD Deploy staging"))

    def test_missing_keyword_does_not_match(self):
        self.assertFalse(matches("deploy the build to staging", "deploy production"))
        self.assertFalse(matches("hello", "world"))
        self.assertFalse(matches("", "x"))

    def test_empty_and_whitespace_query_matches_all(self):
        for query in ("", " ", "\t\n", "\u3000", "\u00a0 \r\n"):
            with self.subTest(query=repr(query)):
                self.assertTrue(matches("anything", query))
                self.assertTrue(matches("", query))


if __name__ == "__main__":
    unittest.main()
