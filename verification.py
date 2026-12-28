"""Local acceptance for trusted Git projects. This is not a sandbox."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import stat
import winjob

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUNNER = """
import json, os, sys, unittest
result_stream = open(sys.argv.pop(), "x", encoding="utf8")
sys.stdout = sys.stderr = open(os.devnull,"w")
sys.stdin = open(os.devnull,"r")
sys.path.insert(0, ".")
suite = unittest.defaultTestLoader.discover(".")
r = unittest.TextTestRunner().run(suite)
failed = sorted(t.id() for t, _ in r.failures + r.errors)
print(json.dumps([r.testsRun, len(r.skipped) + len(r.expectedFailures), failed]), file=result_stream, flush=True)
sys.exit(0 if r.wasSuccessful() else 1)
"""


def snapshot(folder, copy_to=None):
    git = shutil.which("git")
    if not git or not os.path.isabs(git):
        raise ValueError("需要已安装的 Git")

    def query(*args):
        return subprocess.check_output(
            [git, *args],
            cwd=folder,
            timeout=30,
            stderr=subprocess.DEVNULL,
            creationflags=FLAGS,
        )

    if query("rev-parse", "--show-prefix").strip():
        raise ValueError("请选择 Git 仓库根目录")
    head = query("rev-parse", "--verify", "HEAD").decode().strip()
    files = query("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    digest = hashlib.sha256()
    tests = {}
    root = Path(folder)
    for name in sorted(set(files.split(b"\0")) - {b""}):
        path = root / name.decode("utf8")
        if not path.is_relative_to(root) or ".." in path.parts:
            raise ValueError("非法文件路径")
        for part in (path, *path.parents):
            if part == root:
                break
            if part.is_symlink() or part.is_junction():
                raise ValueError("验收不支持链接路径")
        if path.exists():
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ):
                raise ValueError("验收不支持重解析点或嵌套仓库")
            with path.open("rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise ValueError("复制期间文件被替换")
                if copy_to is None:
                    value = hashlib.file_digest(stream, "sha256").hexdigest()
                else:
                    target = copy_to / path.relative_to(root)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    h = hashlib.sha256()
                    with target.open("xb") as dest:
                        while chunk := stream.read(1024 * 1024):
                            h.update(chunk)
                            dest.write(chunk)
                    value = h.hexdigest()
            if path.match("test*.py"):
                tests[path.relative_to(root).as_posix()] = value
        else:
            value = "deleted"
        digest.update(name + b"\0" + value.encode() + b"\0")
    return head, digest.hexdigest(), tests


def verify(folder, pinned, stop=None, timeout=120):
    with tempfile.TemporaryDirectory(prefix="triorelay-check-") as temp:
        work = Path(temp).resolve()
        if work.is_relative_to(Path(folder).resolve()):
            raise ValueError("临时目录不能位于原项目内")
        project = work / "project"
        project.mkdir()
        before = snapshot(folder, project)
        head, digest, tests = before
        result = dict(
            head=head, digest=digest, code=None, count=0, failed=[], passed=False
        )
        if not pinned or any(tests.get(k) != v for k, v in pinned.items()):
            return dict(result, reason="原测试发生变化，需人工验收")
        output = work / "result.json"
        try:
            result["code"] = winjob.run(RUNNER, project, output, timeout, stop)
        except TimeoutError:
            return dict(result, reason="测试超时，已停止测试进程树")
        except InterruptedError:
            return dict(result, reason="测试已中止，请人工核查")
        except OSError:
            return dict(result, reason="测试隔离或清理失败，请人工核查")
        return evaluate(folder, before, result, output)


def evaluate(folder, before, result, output):
    try:
        if (
            not output.is_file()
            or output.is_symlink()
            or output.stat().st_size > 1048576
        ):
            raise ValueError
        count, skipped, failed = json.loads(output.read_text(encoding="utf8"))
        if (
            type(count) is not int
            or type(skipped) is not int
            or not isinstance(failed, list)
        ):
            raise ValueError
    except (ValueError, IndexError, TypeError):
        return dict(result, reason="测试结果缺失或无效")
    result.update(count=count, skipped=skipped, failed=failed)
    if before != snapshot(folder):
        return dict(result, reason="测试期间项目发生变化")
    result["passed"] = result["code"] == 0 and count > 0 and skipped == 0 and not failed
    return result
