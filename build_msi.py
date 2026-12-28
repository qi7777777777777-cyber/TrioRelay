"""Build on Windows x64 with uv's standalone CPython 3.12. Never copy a user venv."""

import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import uuid
import msilib as m
from msilib import schema, sequence

ROOT = Path(__file__).resolve().parent
VERSION = "0.3.1"
UPGRADE = "{9D992C45-E614-47C2-89B2-55A6628B5A87}"
SOURCES = """account_panel.py account_usage.py adapter.py board.py board_ui.py chat_rpc.py chat_search.py chat_ui.py model_picker.py conversation.py grants.py recovery.py space_manager.py space_ui.py studio.py team.py
verification.py winjob.py workflow.py ledger_link.py changes.py inspector.py setup_tools.py setup_ui.py README.md LICENSE
project_flow.py AGENTS.md docs/product.md docs/progress.md docs/roadmap.md docs/desktop-evidence.png docs/desktop-live.png docs/desktop-changes.png requirements.lock build_msi.py""".split()


def stage(target):
    runtime = Path(sys.base_prefix)

    def copy(src, rel):
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if src.is_symlink() or src.is_junction():
            raise ValueError(src)
        shutil.copyfile(src, path)

    for name in (
        "python.exe",
        "pythonw.exe",
        "python3.dll",
        "python312.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
        "LICENSE.txt",
    ):
        copy(runtime / name, name)
    for path in (runtime / "DLLs").iterdir():
        if path.suffix in (".dll", ".pyd") and not path.name.startswith(
            ("_test", "_tkinter", "tcl", "tk8")
        ):
            copy(path, "DLLs/" + path.name)
    for path in (runtime / "Lib").rglob("*"):
        rel = path.relative_to(runtime)
        if (
            rel.parts[1]
            in {
                "site-packages",
                "ensurepip",
                "idlelib",
                "turtledemo",
                "tkinter",
                "test",
            }
            or "__pycache__" in rel.parts
            or path.suffix not in {".py", ".txt", ".pem", ".json"}
        ):
            continue
        if path.is_file():
            copy(path, rel)
    packages = Path("Lib/site-packages")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        deps = Path(temp)
        subprocess.run(
            [
                "uv",
                "pip",
                "install",
                "--no-deps",
                "--link-mode",
                "copy",
                "--target",
                temp,
                "--python",
                str(runtime / "python.exe"),
                "-r",
                str(ROOT / "requirements.lock"),
            ],
            check=True,
        )
        for path in deps.rglob("*"):
            rel = path.relative_to(deps)
            if (
                not path.is_file()
                or rel.parts[0].lower() in {"scripts", "bin", ".lock"}
                or path.suffix in {".pyc", ".pth"}
            ):
                continue
            if rel.parts[0] == "PySide6":
                n = path.name
                if not (
                    n
                    in {
                        "__init__.py",
                        "QtCore.pyd",
                        "QtGui.pyd",
                        "QtWidgets.pyd",
                        "Qt6Core.dll",
                        "Qt6Gui.dll",
                        "Qt6Widgets.dll",
                        "pyside6.abi3.dll",
                        "qtbase_zh_CN.qm",
                        "qwindows.dll",
                        "qoffscreen.dll",
                        "qico.dll",
                        "qjpeg.dll",
                        "qmodernwindowsstyle.dll",
                    }
                    or n.startswith(("msvcp", "vcruntime", "concrt", "LICENSE"))
                    or rel.parts[1] == "support"
                ):
                    continue
            if path.is_symlink() or path.is_junction():
                raise ValueError(path)
            dest = target / packages / rel
            dest.parent.mkdir(exist_ok=True, parents=True)
            path.rename(dest)
    for name in SOURCES:
        copy(ROOT / name, "app/" + name)
    (target / packages / "triorelay_start.py").write_text(
        "import sys, runpy\\nfrom pathlib import Path\\nsys.path.insert(0,str(Path(sys.prefix)/'app'))\\n"
        "runpy.run_module('studio',run_name='__main__')\\n".replace("\\n", "\n"),
        encoding="utf8",
    )
    subprocess.run(
        [
            str(target / "python.exe"),
            "-I",
            "-B",
            "-c",
            "import sys;sys.path.insert(0,'app');import studio;from PySide6.QtWidgets import QApplication;"
            "a=QApplication([]);assert studio.app_icon().pixmap(64).save('TrioRelay.ico')",
        ],
        cwd=target,
        check=True,
    )
    files = sorted(p for p in target.rglob("*") if p.is_file())
    manifest = target / "SHA256SUMS.txt"
    with manifest.open("w", encoding="utf8") as out:
        for p in files:
            if (
                p.suffix in {".db", ".log", ".pyc", ".env", ".sqlite"}
                or p.name == "direct_url.json"
            ):
                raise ValueError(p)
            out.write(
                hashlib.sha256(p.read_bytes()).hexdigest()
                + "  "
                + p.relative_to(target).as_posix()
                + "\n"
            )
    return files + [manifest]


def guid(text):
    return "{" + str(uuid.uuid5(uuid.UUID(UPGRADE), text)).upper() + "}"


def package(target, files, version, dest):
    product = guid(version)
    db = m.init_database(str(dest), schema, "TrioRelay", product, version, "TrioRelay")
    try:
        populate(db, target, files, version)
    finally:
        db.Close()
    print(version, product, len(files), dest)


def populate(db, target, files, version):

    tables = {}

    def add(table, *rows):
        tables.setdefault(table, []).extend(rows)

    si = db.GetSummaryInformation(5)
    si.SetProperty(m.PID_WORDCOUNT, 10)
    si.SetProperty(m.PID_TEMPLATE, "x64;1033")
    si.Persist()
    for name in ("InstallExecuteSequence", "InstallUISequence"):
        rows = [
            (
                action,
                cond,
                {"RemoveExistingProducts": 1510, "LaunchConditions": 300}.get(
                    action, num
                ),
            )
            for action, cond, num in getattr(sequence, name)
            if num > 0
        ]
        m.add_data(db, name, rows)
    add(
        "Property",
        ("UpgradeCode", UPGRADE),
        ("SecureCustomProperties", "OLDAPP;NEWAPP"),
        ("MSIRESTARTMANAGERCONTROL", "DisableShutdown"),
        ("ARPNOMODIFY", "1"),
        ("REINSTALLMODE", "amus"),
        ("ARPPRODUCTICON", "relay.ico"),
    )
    add(
        "Upgrade",
        (UPGRADE, None, version, None, 0, None, "OLDAPP"),
        (UPGRADE, version, None, None, 2, None, "NEWAPP"),
    )
    add(
        "LaunchCondition",
        ("NOT NEWAPP", "A newer TrioRelay version is already installed."),
    )
    add("Icon", ("relay.ico", m.Binary(str(target / "TrioRelay.ico"))))
    add(
        "Directory",
        ("TARGETDIR", None, "SourceDir"),
        ("LocalAppDataFolder", "TARGETDIR", "."),
        ("Programs", "LocalAppDataFolder", "Programs"),
        ("INSTALLDIR", "Programs", "TRIORE~1|TrioRelay"),
        ("ProgramMenuFolder", "TARGETDIR", "."),
        ("DesktopFolder", "TARGETDIR", "."),
    )
    add("Feature", ("Main", None, "TrioRelay", None, 1, 1, "INSTALLDIR", 0))
    dirs = {target: "INSTALLDIR"}
    cab = m.CAB("app.cab")
    components = set()
    for i, path in enumerate(files):
        parent = target
        for part in path.parent.relative_to(target).parts:
            base = parent
            parent = parent / part
            if parent not in dirs:
                key = "D" + str(len(dirs))
                dirs[parent] = key
                add("Directory", (key, dirs[base], key + "|" + part))
        directory = dirs[path.parent]
        fid = "F" + str(i)
        seq, _ = cab.append(str(path), path.name, fid)
        # A private directory is our repair unit. A DLL/EXE as unversioned
        # keypath can get suppressed during costing before the old MSI is removed.
        cid = "C" + directory
        if cid not in components:
            components.add(cid)
            add(
                "Component",
                (
                    cid,
                    guid("dir/" + path.parent.relative_to(target).as_posix()),
                    directory,
                    256,
                    None,
                    None,
                ),
            )
            add("FeatureComponents", ("Main", cid))
        add(
            "File",
            (
                fid,
                cid,
                fid + "|" + path.name,
                path.stat().st_size,
                None,
                None,
                512,
                seq,
            ),
        )
        if path == target / "pythonw.exe":
            for destdir in ("DesktopFolder", "ProgramMenuFolder"):
                add(
                    "Shortcut",
                    (
                        "Link" + destdir,
                        destdir,
                        "TRIORE~1|TrioRelay",
                        cid,
                        "[INSTALLDIR]pythonw.exe",
                        "-I -B -m triorelay_start",
                        "TrioRelay",
                        None,
                        "relay.ico",
                        0,
                        1,
                        "INSTALLDIR",
                    ),
                )
    cabfile = target.parent / "payload.cab"
    if not cabfile.exists():
        # The Windows FCI library uses ANSI paths, even for TEMP.
        from contextlib import chdir

        original = {key: os.environ.get(key) for key in ("TEMP", "TMP")}
        try:
            os.environ.update(TEMP=".", TMP=".")
            with chdir(target.parent):
                m.FCICreate(
                    cabfile.name,
                    [
                        (str(Path(p).relative_to(target.parent)), key)
                        for p, key in cab.files
                    ],
                )
        finally:
            for key, value in original.items():
                if value is None:
                    del os.environ[key]
                else:
                    os.environ[key] = value
    add("Media", (1, cab.index, None, "#app.cab", None, None))
    for table, rows in tables.items():
        m.add_data(db, table, rows)
    m.add_stream(db, "app.cab", str(cabfile))
    db.Commit()


def main():
    if sys.version_info[:2] != (3, 12) or not m.AMD64:
        raise RuntimeError("Use Windows x64 CPython 3.12")
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-upgrade-fixture", action="store_true")
    args = parser.parse_args()
    for name in ("build", "dist"):
        folder = ROOT / name
        folder.mkdir(exist_ok=True)
        if folder.resolve() != folder or folder.is_junction():
            raise ValueError(folder)
    with tempfile.TemporaryDirectory(dir=ROOT / "build") as temp:
        target = Path(temp) / "runtime"
        files = stage(target)
        versions = ["0.2.0", VERSION] if args.with_upgrade_fixture else [VERSION]
        for version in versions:
            name = f"TrioRelay-{version}-win-x64.msi"
            candidate = target.parent / name
            package(target, files, version, candidate)
            final = ROOT / "dist" / name
            candidate.rename(final)
            final.with_suffix(".msi.sha256").write_text(
                hashlib.sha256(final.read_bytes()).hexdigest() + "  " + name + "\n",
                encoding="ascii",
            )


if __name__ == "__main__":
    main()
