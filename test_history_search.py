import sqlite3
import unittest

import chat_rpc
from chat_search import search_history


class SearchHistoryTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        chat_rpc.setup(self.db)

    def add_chat(self, cid, slot, owner, title, remote="r"):
        self.db.execute(
            "INSERT INTO chats(cid,slot,owner,remote,title) VALUES(?,?,?,?,?)",
            (cid, slot, owner, remote, title),
        )

    def add_message(self, cid, prompt, reply=""):
        self.db.execute(
            "INSERT INTO chat_messages(cid,prompt,model,images,reply,state) "
            "VALUES(?,?,?,?,?,'完成')",
            (cid, prompt, "m", 0, reply),
        )

    def cids(self, rows):
        return [row[0] for row in rows]

    def test_matches_title_prompt_and_reply(self):
        self.add_chat("t", 1, "alice", "Deploy Plan")
        self.add_message("t", "hi", "ok")
        self.add_chat("p", 1, "alice", "untitled")
        self.add_message("p", "please DEPLOY now", "ok")
        self.add_chat("r", 1, "alice", "untitled")
        self.add_message("r", "hi", "deploy finished")
        self.add_chat("n", 1, "alice", "untitled")
        self.add_message("n", "hello", "world")
        self.assertEqual(
            sorted(self.cids(search_history(self.db, 1, "alice", "deploy"))),
            ["p", "r", "t"],
        )

    def test_keywords_may_hit_different_fields_and_messages(self):
        self.add_chat("a", 1, "alice", "Ｓｔａｇｉｎｇ notes")
        self.add_message("a", "first prompt about build", "")
        self.add_message("a", "second", "reply mentions rollback")
        self.add_chat("b", 1, "alice", "staging")
        self.add_message("b", "build", "no match here")
        self.assertEqual(
            self.cids(search_history(self.db, 1, "alice", "staging BUILD rollback")),
            ["a"],
        )
        self.assertEqual(search_history(self.db, 1, "alice", "staging missing"), [])

    def test_keyword_does_not_span_field_boundary(self):
        self.add_chat("a", 1, "alice", "foo")
        self.add_message("a", "bar", "baz")
        self.assertEqual(search_history(self.db, 1, "alice", "foobar"), [])
        self.assertEqual(search_history(self.db, 1, "alice", "barbaz"), [])

    def test_isolated_by_slot_and_owner(self):
        self.add_chat("mine", 1, "alice", "secret topic")
        self.add_message("mine", "x")
        self.add_chat("other_owner", 1, "bob", "secret topic")
        self.add_message("other_owner", "x")
        self.add_chat("other_slot", 2, "alice", "secret topic")
        self.add_message("other_slot", "x")
        self.assertEqual(self.cids(search_history(self.db, 1, "alice", "secret")), ["mine"])
        self.assertEqual(self.cids(search_history(self.db, 1, "bob", "secret")), ["other_owner"])
        self.assertEqual(self.cids(search_history(self.db, 2, "alice", "secret")), ["other_slot"])
        self.assertEqual(search_history(self.db, 3, "alice", "secret"), [])

    def test_empty_owner_returns_empty(self):
        self.add_chat("a", 1, "", "topic")
        self.add_message("a", "topic")
        self.add_chat("b", 1, None, "topic")
        self.add_message("b", "topic")
        for owner in ("", None):
            for query in ("", "topic"):
                with self.subTest(owner=owner, query=query):
                    self.assertEqual(search_history(self.db, 1, owner, query), [])

    def test_empty_query_equals_history(self):
        self.add_chat("a", 1, "alice", "one")
        self.add_message("a", "x")
        self.add_chat("b", 1, "alice", "two", remote=None)
        self.add_message("b", "y")
        self.add_message("a", "z")
        self.add_chat("empty", 1, "alice", "no messages")
        self.add_chat("c", 1, "bob", "three")
        self.add_message("c", "w")
        expected = chat_rpc.history(self.db, 1, "alice")
        for query in ("", "   ", "\u3000\t"):
            with self.subTest(query=repr(query)):
                self.assertEqual(search_history(self.db, 1, "alice", query), expected)

    def test_chat_with_many_hits_returned_once(self):
        self.add_chat("a", 1, "alice", "deploy")
        for _ in range(3):
            self.add_message("a", "deploy", "deploy")
        self.assertEqual(self.cids(search_history(self.db, 1, "alice", "deploy")), ["a"])

    def test_order_and_structure_match_history(self):
        self.add_chat("old", 1, "alice", "topic old", remote="r-old")
        self.add_message("old", "topic")
        self.add_chat("new", 1, "alice", "topic new", remote=None)
        self.add_message("new", "topic")
        self.add_chat("skip", 1, "alice", "other")
        self.add_message("skip", "other")
        self.add_message("old", "latest activity")
        result = search_history(self.db, 1, "alice", "topic")
        self.assertEqual(result, [("old", "topic old", "r-old"), ("new", "topic new", None)])
        history = chat_rpc.history(self.db, 1, "alice")
        self.assertEqual(result, [row for row in history if row[0] != "skip"])
        for row in result:
            self.assertIsInstance(row, tuple)
            self.assertEqual(len(row), 3)

    def test_null_fields_are_tolerated(self):
        self.add_chat("a", 1, "alice", None)
        self.db.execute(
            "INSERT INTO chat_messages(cid,prompt,model,images,reply,state) "
            "VALUES('a',NULL,'m',0,NULL,'完成')"
        )
        self.add_message("a", "needle")
        self.assertEqual(self.cids(search_history(self.db, 1, "alice", "needle")), ["a"])
        self.assertEqual(search_history(self.db, 1, "alice", "none"), [])


if __name__ == "__main__":
    unittest.main()
