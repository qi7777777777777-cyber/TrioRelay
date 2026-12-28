import ast
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parent


class SearchUiTest(unittest.TestCase):
    def setUp(self):
        from PySide6.QtWidgets import QApplication
        import studio

        self.app = QApplication.instance() or QApplication([])
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.object(studio.w, "DB", Path(tmp.name) / "db")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.s = studio.Studio()

        def close():
            self.s.close()
            self.s.db.close()

        self.addCleanup(close)
        self.live = self.s.shell.live
        self.box = self.s.chat_search
        self.db = self.s.db
        with self.db:
            for cid, slot, owner, title, prompt, reply in [
                ("a1", 0, "alice", "Deploy plan", "ship it", "ok"),
                ("a2", 0, "alice", "Lunch", "pizza", "Ｄｅｐｌｏｙ later"),
                ("a3", 0, "alice", "Notes", "nothing", "here"),
                ("b1", 1, "bob", "Deploy bob", "x", "y"),
                ("b2", 1, "bob", "Garden", "roses", "tulips"),
            ]:
                self.db.execute(
                    "INSERT INTO chats(cid,slot,owner,remote,title) VALUES(?,?,?,?,?)",
                    (cid, slot, owner, "r-" + cid, title),
                )
                self.db.execute(
                    "INSERT INTO chat_messages(cid,prompt,model,images,reply,state) "
                    "VALUES(?,?,'m',0,?,'完成')",
                    (cid, prompt, reply),
                )
        self.connect(0, "alice")

    def connect(self, slot, identity):
        v = self.live
        v.busy = "inspect"
        v.target = slot
        v.cancel = threading.Event()
        v.process("done", {"identity": identity, "models": [("m", "M", True, True)]})
        self.app.processEvents()

    def listed(self):
        from PySide6.QtCore import Qt

        items = self.s.chats
        return [items.item(i).data(Qt.UserRole) for i in range(items.count())]

    def test_typing_filters_and_clearing_restores(self):
        full = self.listed()
        self.assertEqual(sorted(full), ["a1", "a2", "a3"])
        self.assertTrue(self.box.isVisibleTo(self.s.side))
        self.box.setText("deploy")
        self.assertEqual(sorted(self.listed()), ["a1", "a2"])
        self.box.setText("deploy PLAN")
        self.assertEqual(self.listed(), ["a1"])
        self.box.setText("missing")
        self.assertEqual(self.listed(), [])
        self.assertTrue(self.box.isVisibleTo(self.s.side))
        self.box.setText("garden")
        self.assertEqual(self.listed(), [])
        self.box.clear()
        self.assertEqual(self.listed(), full)

    def test_results_use_search_history(self):
        import chat_ui

        calls = []
        real = chat_ui.search_history

        def spy(db, slot, owner, query):
            calls.append((slot, owner, query))
            return real(db, slot, owner, query)

        with patch.object(chat_ui, "search_history", spy):
            self.box.setText("lunch")
        self.assertIn((0, "alice", "lunch"), calls)
        self.assertEqual(self.listed(), ["a2"])

    def test_account_switch_clears_query_and_isolates(self):
        self.box.setText("deploy")
        self.assertEqual(sorted(self.listed()), ["a1", "a2"])
        self.connect(1, "bob")
        self.assertEqual(self.box.text(), "")
        self.assertEqual(sorted(self.listed()), ["b1", "b2"])
        self.box.setText("deploy")
        self.assertEqual(self.listed(), ["b1"])
        self.box.setText("lunch")
        self.assertEqual(self.listed(), [])
        self.connect(0, "alice")
        self.assertEqual(self.box.text(), "")
        self.assertEqual(sorted(self.listed()), ["a1", "a2", "a3"])

    def test_identity_change_on_same_slot_clears_query(self):
        self.box.setText("deploy")
        self.connect(0, "carol")
        self.assertEqual(self.box.text(), "")
        self.assertEqual(self.listed(), [])

    def test_click_result_opens_correct_cid(self):
        self.box.setText("pizza")
        self.assertEqual(self.listed(), ["a2"])
        item = self.s.chats.item(0)
        self.s.chats.itemClicked.emit(item)
        self.app.processEvents()
        self.assertEqual(self.live.cid, "a2")
        self.assertEqual(self.live.remote, "r-a2")
        self.assertTrue(self.live.active())
        self.assertIn("pizza", self.live.view.toPlainText())
        self.assertTrue(self.s.chats.item(0).isSelected())
        self.box.clear()
        self.assertEqual(sorted(self.listed()), ["a1", "a2", "a3"])
        selected = [i.text() for i in self.s.chats.selectedItems()]
        self.assertEqual(selected, ["Lunch"])

    def test_other_account_cid_rejected(self):
        self.live.open("b1")
        self.assertIsNone(self.live.cid)


class PackageSourcesTest(unittest.TestCase):
    def sources(self):
        tree = ast.parse((ROOT / "build_msi.py").read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                getattr(t, "id", None) == "SOURCES" for t in node.targets
            ):
                return ast.literal_eval(node.value.func.value).split()
        self.fail("SOURCES not found")

    def test_chat_search_shipped(self):
        self.assertIn("chat_search.py", self.sources())

    def test_shipped_modules_have_local_imports(self):
        shipped = set(self.sources())
        for name in shipped:
            self.assertTrue((ROOT / name).is_file(), name)
        for name in sorted(n for n in shipped if n.endswith(".py")):
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    local = module.split(".")[0] + ".py"
                    if (ROOT / local).is_file() and not local.startswith("test_"):
                        with self.subTest(source=name, module=local):
                            self.assertIn(local, shipped)


if __name__ == "__main__":
    unittest.main()
