import os
import tempfile
import time
from unittest.mock import patch


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        import studio

        app = QApplication([])
        panel = studio.Studio()
        panel.setAttribute(Qt.WA_DontShowOnScreen)
        panel.show()
        with patch.object(studio.w.api, "bridge", side_effect=AssertionError) as bridge:
            uid = studio.w.create(panel.db, "离线回归")
            panel.launch(uid)
            deadline = time.monotonic() + 20
            while panel.active and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()
            assert not panel.active and panel.db.execute("select status from jobs where uid=?", (uid,)).fetchone()[0] == "通过"
            assert panel.db.execute("select count(*) from sends").fetchone()[0] == 3
            bridge.assert_not_called()
            if os.environ.get("SAVE_DEMO") == "1":
                assert panel.grab().save("docs/demo.png")
        panel.close()
        panel.db.close()
        print("GUI demo PASS: 3 stages, no bridge calls")


if __name__ == "__main__":
    main()
