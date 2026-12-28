"""Run only in a disposable Windows user account with no previous installation."""

import os
import sys
import subprocess
import ctypes
import hashlib
import sqlite3
import tempfile

if __name__ != "__main__" or sys.argv[1:] not in (["--test-install"], ["--test-upgrade-030"], ["--test-upgrade-031"]) or not __debug__:
    raise SystemExit(
        "Explicit --test-install required. This installs and removes both test MSIs."
    )
from pathlib import Path
import build_msi as b

src = Path(__file__).resolve().parent
old = {"--test-upgrade-031":"0.3.1","--test-upgrade-030":"0.3.0"}.get(sys.argv[1],"0.2.0")
new = b.VERSION
app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "TrioRelay"


def state(v):
    return ctypes.windll.msi.MsiQueryProductStateW(b.guid(v))


def shelldir(n):
    buf = ctypes.create_unicode_buffer(1024)
    assert ctypes.windll.shell32.SHGetFolderPathW(None, n, None, 0, buf) == 0
    return Path(buf.value)


links = [shelldir(n) / "TrioRelay.lnk" for n in (16, 2)]
assert not any(x.exists() for x in [app] + links)
assert all(state(v) == -1 for v in ("0.2.0", "0.2.1", "0.3.0", "0.3.1", new))
assert ctypes.windll.msi.MsiEnumRelatedProductsW(
    b.UPGRADE, 0, 0, ctypes.create_unicode_buffer(39)) == 259


def install(ver, remove=False):
    pack = src / "dist" / f"TrioRelay-{ver}-win-x64.msi"
    assert (
        hashlib.sha256(pack.read_bytes()).hexdigest()
        == pack.with_suffix(".msi.sha256").read_text().split()[0]
    )
    log = t / ("remove" if remove else ver)
    log = log.with_suffix(".log")
    action = ["/x", b.guid(ver)] if remove else ["/i", str(pack)]
    p = subprocess.run(
        [
            str(Path(os.environ["SYSTEMROOT"]) / "System32" / "msiexec.exe"),
            *action,
            "/qn",
            "/norestart",
            "/l*v",
            str(log),
        ]
    )
    print(action[0], ver, p.returncode, state(ver), flush=True)
    if p.returncode:
        data = log.read_bytes()
        data = data.decode("utf-16" if b"\0" in data[:45] else "mbcs", errors="replace")
        print(
            [
                line[:180]
                for line in data.splitlines()
                if "Error " in line or "Return value 3" in line or "错误" in line
            ][-12:]
        )
        raise RuntimeError(p.returncode)
    if not remove:
        assert all(x.exists() for x in links), "missing shortcut after MSI success"
        command = """$shell=New-Object -ComObject WScript.Shell
foreach($dir in @([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'))){
$link=$shell.CreateShortcut((Join-Path $dir 'TrioRelay.lnk'))
if($link.TargetPath -ne (Join-Path $env:LOCALAPPDATA 'Programs\\TrioRelay\\pythonw.exe') -or $link.Arguments -ne '-I -B -m triorelay_start'){exit 4}
}"""
        subprocess.run(
            [
                str(
                    Path(os.environ["SYSTEMROOT"])
                    / "System32"
                    / "WindowsPowerShell"
                    / "v1.0"
                    / "powershell.exe"
                ),
                "-NoProfile",
                "-Command",
                command,
            ],
            check=True,
        )
        assert app.is_dir() and state(ver) == 5
        rows = (app / "SHA256SUMS.txt").read_text(encoding="utf8").splitlines()
        for row in rows:
            h, f = row.split("  ", 1)
            assert hashlib.sha256((app / f).read_bytes()).hexdigest() == h, f
        print(len(rows), "installed files verified", flush=True)
        if ver == new:
            for name in b.SOURCES:
                assert (app / "app" / name).read_bytes() == (src / name).read_bytes(), name
            print("packaged sources match", len(b.SOURCES), flush=True)


def smoke():
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC", "SYSTEMDRIVE")
    }
    env.update(
        PATH=str(Path(os.environ["SYSTEMROOT"]) / "System32"),
        LOCALAPPDATA=str(t / "中文 资料"),
        QT_QPA_PLATFORM="offscreen",
    )
    test = """import sys,runpy,sqlite3,os
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
assert Path(sys.prefix)==Path.cwd()
def check():
    app=QApplication.instance()
    win=next(w for w in app.topLevelWidgets() if w.windowTitle().startswith("TrioRelay"))
    if win.active: return QTimer.singleShot(100,check)
    if not hasattr(win, 'probe_uid'):
        import workflow
        win.probe_uid=workflow.create(win.db, 'offline probe')
        win.launch(win.probe_uid)
        return QTimer.singleShot(100,check)
    assert win.db.execute('select status from jobs where uid=?',(win.probe_uid,)).fetchone()[0]=='通过'
    assert win.db.execute("select count(*) from jobs").fetchone()[0]>=1
    win.close()
    app.exit(23)
orig=QApplication.exec
def launch(self):
    QTimer.singleShot(500,check)
    QTimer.singleShot(22000,lambda:self.exit(11))
    return orig()
QApplication.exec=launch
sys.argv=['triorelay_start']
runpy.run_module('triorelay_start',run_name='__main__')
"""
    p = subprocess.run(
        [str(app / "pythonw.exe"), "-I", "-B", "-c", test], env=env, cwd=app, timeout=35
    )
    print("pythonw demo", p.returncode, flush=True)
    assert p.returncode == 23
    test2 = """import sys,tempfile
from pathlib import Path
sys.path.insert(0,'app')
import setup_ui,winjob
with tempfile.TemporaryDirectory() as folder:
    out=Path(folder)/'result'
    assert winjob.run("import sys;open(sys.argv[1],'w').write('verified')",Path(folder),out,10)==0
    assert out.read_text()=='verified'
"""
    subprocess.run(
        [str(app / "python.exe"), "-I", "-B", "-c", test2],
        env=env,
        cwd=app,
        check=True,
        timeout=25,
    )
    print("packaged Job Object PASS", flush=True)


def count():
    db = sqlite3.connect(t / "中文 资料" / "TrioRelay" / "studio.db")
    try:
        return db.execute("select count(*) from jobs").fetchone()[0]
    finally:
        db.close()


with tempfile.TemporaryDirectory(dir=src / "build") as td:
    t = Path(td)
    try:
        install(old)
        smoke()
        assert count() == 1
        install(new)
        assert state(old) != 5 and count() == 1
        smoke()
        assert count() == 2
        print("Upgrade PASS", flush=True)
    finally:
        for ver in (new, old):
            if state(ver) == 5:
                install(ver, True)
    assert not any(p.exists() for p in links) and not (app / "pythonw.exe").exists()
    assert count() == 2
    print("Uninstall PASS: retained 2 demo jobs, shortcuts removed", flush=True)
