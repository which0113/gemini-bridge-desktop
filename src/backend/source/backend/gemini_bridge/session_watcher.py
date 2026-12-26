"""Supervise gb_watcher.py inside the active interactive desktop session (Session 1).

When GeminiBridgeMCPService runs as LocalSystem in Session 0, it cannot directly
query UI Automation trees or send input to Gemini.exe in Session 1. This supervisor
uses the standard Win32 WTS APIs (WTSGetActiveConsoleSessionId, WTSQueryUserToken,
DuplicateTokenEx, CreateEnvironmentBlock, CreateProcessAsUserW) to launch the
headless gb_watcher.py worker inside the user's desktop session, attached to a
Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE so the worker's lifecycle is
strictly bound to the service.

If running directly in a normal user session (dev mode), it falls back to a normal
hidden child process bound to the same Job Object.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Optional

LOG = logging.getLogger(__name__)

MAXIMUM_ALLOWED = 0x02000000
TOKEN_DUPLICATE = 0x0002
SecurityIdentification = 2
TokenPrimary = 1
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_NO_WINDOW = 0x08000000
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9
NO_ACTIVE_SESSION = 0xFFFFFFFF


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _current_session_id() -> int:
    k32 = ctypes.windll.kernel32
    sid = wintypes.DWORD(0)
    k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k32.ProcessIdToSessionId.restype = wintypes.BOOL
    if k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid)):
        return int(sid.value)
    return 0


def _create_kill_job():
    k32 = ctypes.windll.kernel32
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    job = k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(
        job, JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
    ):
        k32.CloseHandle(job)
        return None
    return job


def _assign_to_job(job, proc_handle) -> bool:
    if not job or not proc_handle:
        return False
    k32 = ctypes.windll.kernel32
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    return bool(k32.AssignProcessToJobObject(job, proc_handle))


def _resolve_python_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        pyw = exe.with_name("pythonw.exe")
        if pyw.is_file():
            return str(pyw)
    return str(exe)


class SessionWatcherSupervisor:
    """Owns the gb_watcher.py worker for the lifetime of the MCP service."""

    def __init__(self, state_dir: Path):
        self._state_dir = Path(state_dir)
        self._stop_flag = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stop_event_name = f"Global\\GeminiBridgeWatcherStop_{os.getpid()}"
        self._stop_event_handle = None
        self._job_handle = None
        self._proc_handle = None
        self._proc_session: Optional[int] = None
        self._subproc: Optional[subprocess.Popen] = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_flag.clear()
        self._thread = threading.Thread(target=self._run_loop, name="gb-session-watcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if sys.platform != "win32":
            return
        self._stop_flag.set()
        k32 = ctypes.windll.kernel32
        if self._stop_event_handle:
            k32.SetEvent(self._stop_event_handle)
        if self._thread is not None:
            self._thread.join(timeout=4.0)
            self._thread = None
        self._terminate_child()
        if self._job_handle:
            k32.CloseHandle(self._job_handle)
            self._job_handle = None
        if self._stop_event_handle:
            k32.CloseHandle(self._stop_event_handle)
            self._stop_event_handle = None

    def _ensure_handles(self) -> None:
        k32 = ctypes.windll.kernel32
        if not self._job_handle:
            self._job_handle = _create_kill_job()
        if not self._stop_event_handle:
            k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
            k32.CreateEventW.restype = ctypes.c_void_p
            self._stop_event_handle = k32.CreateEventW(None, True, False, self._stop_event_name)

    def _child_alive(self) -> bool:
        if self._subproc is not None:
            return self._subproc.poll() is None
        if self._proc_handle:
            k32 = ctypes.windll.kernel32
            k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            k32.WaitForSingleObject.restype = wintypes.DWORD
            return k32.WaitForSingleObject(self._proc_handle, 0) == WAIT_TIMEOUT
        return False

    def _terminate_child(self) -> None:
        k32 = ctypes.windll.kernel32
        if self._subproc is not None:
            try:
                self._subproc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self._subproc.terminate()
                try:
                    self._subproc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    self._subproc.kill()
            self._subproc = None
        if self._proc_handle:
            k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
            k32.WaitForSingleObject.restype = wintypes.DWORD
            if k32.WaitForSingleObject(self._proc_handle, 2000) == WAIT_TIMEOUT:
                k32.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]
                k32.TerminateProcess.restype = wintypes.BOOL
                k32.TerminateProcess(self._proc_handle, 0)
            k32.CloseHandle(self._proc_handle)
            self._proc_handle = None
        self._proc_session = None

    def _spawn_in_session(self, session_id: int) -> bool:
        worker_script = Path(__file__).with_name("gb_watcher.py")
        if not worker_script.is_file():
            LOG.warning("gb_watcher.py not found at %s", worker_script)
            return False
        py_exe = _resolve_python_exe()
        k32 = ctypes.windll.kernel32
        if self._stop_event_handle:
            k32.ResetEvent(self._stop_event_handle)

        # Dev mode / non-Session-0: spawn directly in current session.
        if _current_session_id() != 0:
            try:
                cmd = [
                    py_exe, str(worker_script),
                    "--state-dir", str(self._state_dir),
                    "--stop-event", self._stop_event_name,
                ]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                self._subproc = proc
                self._proc_session = session_id
                if self._job_handle and hasattr(proc, "_handle"):
                    _assign_to_job(self._job_handle, ctypes.c_void_p(int(proc._handle)))
                LOG.info("Started gb_watcher in current session %s (pid=%s)", session_id, proc.pid)
                return True
            except OSError:
                LOG.exception("Failed to spawn gb_watcher in current session")
                return False

        # Service mode (Session 0): spawn inside active interactive console session.
        wts = ctypes.windll.wtsapi32
        adv = ctypes.windll.advapi32
        userenv = ctypes.windll.userenv
        wts.WTSQueryUserToken.argtypes = [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
        wts.WTSQueryUserToken.restype = wintypes.BOOL
        adv.DuplicateTokenEx.argtypes = [
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        adv.DuplicateTokenEx.restype = wintypes.BOOL
        userenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.BOOL]
        userenv.CreateEnvironmentBlock.restype = wintypes.BOOL
        userenv.DestroyEnvironmentBlock.argtypes = [ctypes.c_void_p]
        userenv.DestroyEnvironmentBlock.restype = wintypes.BOOL
        adv.CreateProcessAsUserW.argtypes = [
            ctypes.c_void_p, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
            wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
            ctypes.POINTER(_STARTUPINFOW), ctypes.POINTER(_PROCESS_INFORMATION),
        ]
        adv.CreateProcessAsUserW.restype = wintypes.BOOL

        user_token = ctypes.c_void_p()
        if not wts.WTSQueryUserToken(session_id, ctypes.byref(user_token)):
            return False
        primary_token = ctypes.c_void_p()
        env_block = ctypes.c_void_p()
        try:
            if not adv.DuplicateTokenEx(
                user_token, MAXIMUM_ALLOWED, None, SecurityIdentification, TokenPrimary, ctypes.byref(primary_token)
            ):
                return False
            has_env = bool(userenv.CreateEnvironmentBlock(ctypes.byref(env_block), primary_token, False))
            cmdline = subprocess.list2cmdline([
                py_exe, str(worker_script),
                "--state-dir", str(self._state_dir),
                "--stop-event", self._stop_event_name,
            ])
            si = _STARTUPINFOW()
            si.cb = ctypes.sizeof(_STARTUPINFOW)
            si.lpDesktop = "WinSta0\\Default"
            pi = _PROCESS_INFORMATION()
            flags = CREATE_NO_WINDOW | (CREATE_UNICODE_ENVIRONMENT if has_env else 0)
            ok = adv.CreateProcessAsUserW(
                primary_token, None, ctypes.create_unicode_buffer(cmdline),
                None, None, False, flags,
                env_block if has_env else None,
                str(worker_script.parent),
                ctypes.byref(si), ctypes.byref(pi),
            )
            if not ok:
                LOG.warning("CreateProcessAsUserW failed in session %s (err=%s)", session_id, ctypes.GetLastError())
                return False
            k32.CloseHandle(pi.hThread)
            self._proc_handle = ctypes.c_void_p(pi.hProcess)
            self._proc_session = session_id
            _assign_to_job(self._job_handle, self._proc_handle)
            LOG.info("Started gb_watcher in desktop session %s (pid=%s)", session_id, pi.dwProcessId)
            return True
        finally:
            if env_block:
                userenv.DestroyEnvironmentBlock(env_block)
            if primary_token:
                k32.CloseHandle(primary_token)
            if user_token:
                k32.CloseHandle(user_token)

    def _run_loop(self) -> None:
        self._ensure_handles()
        k32 = ctypes.windll.kernel32
        k32.WTSGetActiveConsoleSessionId.argtypes = []
        k32.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
        backoff_s = 5.0
        while not self._stop_flag.is_set():
            try:
                active_sid = int(k32.WTSGetActiveConsoleSessionId())
                if active_sid == NO_ACTIVE_SESSION:
                    if self._child_alive():
                        self._terminate_child()
                    self._stop_flag.wait(5.0)
                    continue
                if self._child_alive() and self._proc_session == active_sid:
                    backoff_s = 5.0
                    self._stop_flag.wait(5.0)
                    continue
                if self._child_alive():
                    self._terminate_child()
                if self._spawn_in_session(active_sid):
                    backoff_s = 5.0
                    self._stop_flag.wait(5.0)
                else:
                    self._stop_flag.wait(backoff_s)
                    backoff_s = min(30.0, backoff_s * 1.5)
            except Exception:
                LOG.exception("SessionWatcherSupervisor loop error")
                self._stop_flag.wait(10.0)
