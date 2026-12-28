"""Supervise a trusted Python test process and its descendants on Windows x64."""

import ctypes as c
from ctypes import wintypes as w
import os
import subprocess
import sys
import time

CREATE_SUSPENDED = 4
KILL_ON_JOB_CLOSE = 0x2000


class Basic(c.Structure):
    _fields_ = [
        ("process_time", c.c_longlong),
        ("job_time", c.c_longlong),
        ("flags", w.DWORD),
        ("min_ws", c.c_size_t),
        ("max_ws", c.c_size_t),
        ("limit", w.DWORD),
        ("affinity", c.c_size_t),
        ("priority", w.DWORD),
        ("scheduling", w.DWORD),
    ]


class Extended(c.Structure):
    _fields_ = [("basic", Basic), ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4)]


def checked(value, func, args):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


def api(name, result, *args):
    fn = getattr(c.WinDLL("kernel32", use_last_error=True), name)
    fn.argtypes = list(args)
    fn.restype = result
    fn.errcheck = checked
    return fn


def attach(job, proc):
    api("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)(job, proc)


def run(script, folder, output, timeout, stop=None):
    if sys.platform != "win32" or c.sizeof(c.c_void_p) != 8:
        raise OSError("需要 Windows x64")
    import _winapi as win

    limits = Extended()
    limits.basic.flags = KILL_ON_JOB_CLOSE
    job = api("CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)(None, None)
    proc = thread = None
    attached = False
    try:
        api("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)(
            job, 9, c.byref(limits), c.sizeof(limits)
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "WINDIR",
                "PATH",
                "PATHEXT",
                "COMSPEC",
                "SYSTEMDRIVE",
                "NUMBER_OF_PROCESSORS",
            }
        }
        # Give libraries an isolated home without exposing the operator's profile.
        home = str(output.parent)
        env.update(TEMP=home, TMP=home, USERPROFILE=home, LOCALAPPDATA=home,
                   APPDATA=home, QT_QPA_PLATFORM="offscreen")
        cmd = subprocess.list2cmdline(
            [sys.executable, "-I", "-B", "-c", script, str(output)]
        )
        proc, thread, _, _ = win.CreateProcess(
            sys.executable,
            cmd,
            None,
            None,
            False,
            CREATE_SUSPENDED | subprocess.CREATE_NO_WINDOW,
            env,
            str(folder),
            subprocess.STARTUPINFO(),
        )
        attach(job, proc)
        attached = True
        resume = c.WinDLL("kernel32", use_last_error=True).ResumeThread
        resume.argtypes = [w.HANDLE]
        resume.restype = w.DWORD
        if resume(thread) != 1:
            raise OSError("无法启动受管测试")
        end = time.monotonic() + timeout
        while True:
            if stop is not None and stop.is_set():
                raise InterruptedError("测试已暂停")
            left = end - time.monotonic()
            if left <= 0:
                raise TimeoutError("测试超时")
            if win.WaitForSingleObject(proc, min(100, max(1, int(left * 1000)))) == 0:
                return win.GetExitCodeProcess(proc)
    finally:
        try:
            if attached:
                api("TerminateJobObject", w.BOOL, w.HANDLE, w.UINT)(job, 1)
                # Basic accounting: four LARGE_INTEGER, then page faults,
                # total processes, active processes and terminated processes.
                stats = (w.DWORD * 12)()
                query = api(
                    "QueryInformationJobObject",
                    w.BOOL,
                    w.HANDLE,
                    c.c_int,
                    c.c_void_p,
                    w.DWORD,
                    c.c_void_p,
                )
                until = time.monotonic() + 5
                while True:
                    query(job, 1, c.byref(stats), c.sizeof(stats), None)
                    if not stats[10]:
                        break
                    if time.monotonic() >= until:
                        raise OSError("测试进程树尚未完全退出")
                    time.sleep(0.01)
            elif proc is not None:
                win.TerminateProcess(proc, 1)
                win.WaitForSingleObject(proc, 5000)
        finally:
            for handle in (thread, proc, job):
                if handle is not None:
                    win.CloseHandle(handle)
