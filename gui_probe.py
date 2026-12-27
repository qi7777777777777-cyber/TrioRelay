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
            panel.start()
            deadline = time.monotonic() + 20
            while panel.active and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.02)
            app.processEvents()
            assert not panel.active and panel.status == "通过", panel.status
            assert panel.db.execute("select count(*) from sends").fetchone()[0] == 3
            bridge.assert_not_called()
            if os.environ.get("SAVE_DEMO") == "1":
                assert panel.grab().save("docs/demo.png")
        panel.close()
        panel.db.close()
        print("GUI demo PASS: 3 stages, no bridge calls")


if __name__ == "__main__":
    main()
