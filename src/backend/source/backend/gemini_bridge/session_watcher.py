"""Supervise gb_watcher.py inside the active interactive desktop session (Session 1).

When GeminiBridgeMCPService runs as LocalSystem in Session 0, it uses the standard
Win32 WTS APIs (WTSGetActiveConsoleSessionId, WTSQueryUserToken, DuplicateTokenEx,
CreateEnvironmentBlock, CreateProcessAsUserW) with CREATE_SUSPENDED -> Job Object
(JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE) -> ResumeThread so the worker's lifecycle is
strictly bound to the service with zero orphan processes or handle leaks.

The Global stop event is created with an explicit SDDL DACL granting SYNCHRONIZE to
Authenticated Users (AU) so Session-1 user processes can open and wait on it.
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
from typing import Optional

LOG = logging.getLogger(__name__)

MAXIMUM_ALLOWED = 0x02000000
SecurityIdentification = 2
TokenPrimary = 1
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_NO_WINDOW = 0x08000000
CREATE_SUSPENDED = 0x00000004
WAIT_TIMEOUT = 0x00000102
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JobObjectExtendedLimitInformation = 9
NO_ACTIVE_SESSION = 0xFFFFFFFF
SDDL_REVISION_1 = 1
# SYSTEM + Administrators full control; Authenticated Users SYNCHRONIZE (0x00100000)
_STOP_EVENT_SDDL = "D:(A;;GA;;;SY)(A;;GA;;;BA)(A;;0x00100000;;;AU)"


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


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


def _win32_dlls():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    wts = ctypes.WinDLL("wtsapi32", use_last_error=True)
    userenv = ctypes.WinDLL("userenv", use_last_error=True)

    k32.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    k32.ProcessIdToSessionId.restype = wintypes.BOOL
    k32.WTSGetActiveConsoleSessionId.argtypes = []
    k32.WTSGetActiveConsoleSessionId.restype = wintypes.DWORD
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL
    k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateEventW.restype = ctypes.c_void_p
    k32.SetEvent.argtypes = [ctypes.c_void_p]
    k32.SetEvent.restype = wintypes.BOOL
    k32.ResetEvent.argtypes = [ctypes.c_void_p]
    k32.ResetEvent.restype = wintypes.BOOL
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.TerminateProcess.argtypes = [ctypes.c_void_p, wintypes.UINT]
    k32.TerminateProcess.restype = wintypes.BOOL
    k32.ResumeThread.argtypes = [ctypes.c_void_p]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.LocalFree.argtypes = [ctypes.c_void_p]
    k32.LocalFree.restype = ctypes.c_void_p

    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.ULONG)
    ]
    adv.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = wintypes.BOOL
    adv.DuplicateTokenEx.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    adv.DuplicateTokenEx.restype = wintypes.BOOL
    adv.CreateProcessAsUserW.argtypes = [
        ctypes.c_void_p, wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(_STARTUPINFOW), ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    adv.CreateProcessAsUserW.restype = wintypes.BOOL

    wts.WTSQueryUserToken.argtypes = [wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)]
    wts.WTSQueryUserToken.restype = wintypes.BOOL

    userenv.CreateEnvironmentBlock.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.BOOL]
    userenv.CreateEnvironmentBlock.restype = wintypes.BOOL
    userenv.DestroyEnvironmentBlock.argtypes = [ctypes.c_void_p]
    userenv.DestroyEnvironmentBlock.restype = wintypes.BOOL
    return k32, adv, wts, userenv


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
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._stop_event_name = f"Global\\GeminiBridgeWatcherStop_{os.getpid()}"
        self._stop_event_handle: Optional[ctypes.c_void_p] = None
        self._job_handle: Optional[ctypes.c_void_p] = None
        self._proc_handle: Optional[ctypes.c_void_p] = None
        self._proc_session: Optional[int] = None
        self._subproc: Optional[subprocess.Popen] = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_flag.clear()
            self._thread = threading.Thread(target=self._run_loop, name="gb-session-watcher", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        if sys.platform != "win32":
            return
        k32, _, _, _ = _win32_dlls()
        self._stop_flag.set()
        with self._lock:
            if self._stop_event_handle:
                k32.SetEvent(self._stop_event_handle)
            thread = self._thread
        if thread is not None:
            thread.join(timeout=2.5)
        with self._lock:
            self._thread = None
            self._cleanup_child_locked(force_terminate=True)
            if self._job_handle:
                k32.CloseHandle(self._job_handle)
                self._job_handle = None
            if self._stop_event_handle:
                k32.CloseHandle(self._stop_event_handle)
                self._stop_event_handle = None

    def _create_kill_job(self, k32) -> Optional[ctypes.c_void_p]:
        job = k32.CreateJobObjectW(None, None)
        if not job:
            LOG.warning("CreateJobObjectW failed (err=%s)", ctypes.get_last_error())
            return None
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k32.SetInformationJobObject(
            ctypes.c_void_p(job), JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info)
        ):
            LOG.warning("SetInformationJobObject failed (err=%s)", ctypes.get_last_error())
            k32.CloseHandle(ctypes.c_void_p(job))
            return None
        return ctypes.c_void_p(job)

    def _create_stop_event(self, k32, adv) -> Optional[ctypes.c_void_p]:
        sd = ctypes.c_void_p()
        sa = None
        if adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            _STOP_EVENT_SDDL, SDDL_REVISION_1, ctypes.byref(sd), None
        ):
            sa = _SECURITY_ATTRIBUTES(
                nLength=ctypes.sizeof(_SECURITY_ATTRIBUTES),
                lpSecurityDescriptor=sd.value,
                bInheritHandle=False,
            )
        try:
            handle = k32.CreateEventW(ctypes.byref(sa) if sa is not None else None, True, False, self._stop_event_name)
            if not handle:
                LOG.warning("CreateEventW failed (err=%s)", ctypes.get_last_error())
                return None
            return ctypes.c_void_p(handle)
        finally:
            if sd:
                k32.LocalFree(sd)

    def _ensure_handles_locked(self, k32, adv) -> None:
        if not self._job_handle:
            self._job_handle = self._create_kill_job(k32)
        if not self._stop_event_handle:
            self._stop_event_handle = self._create_stop_event(k32, adv)

    def _child_alive_locked(self, k32) -> bool:
        if self._subproc is not None:
            return self._subproc.poll() is None
        if self._proc_handle:
            return k32.WaitForSingleObject(self._proc_handle, 0) == WAIT_TIMEOUT
        return False

    def _cleanup_child_locked(self, force_terminate: bool = True) -> None:
        """Always close stale process handles and reap exited children."""
        k32, _, _, _ = _win32_dlls()
        if self._subproc is not None:
            proc = self._subproc
            self._subproc = None
            if force_terminate and proc.poll() is None:
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=1.0)
            else:
                try:
                    proc.poll()
                except OSError:
                    pass
        if self._proc_handle:
            handle = self._proc_handle
            self._proc_handle = None
            if force_terminate and k32.WaitForSingleObject(handle, 1000) == WAIT_TIMEOUT:
                k32.TerminateProcess(handle, 0)
            k32.CloseHandle(handle)
        self._proc_session = None

    def _spawn_in_session_locked(self, session_id: int, cur_sid: int) -> bool:
        k32, adv, wts, userenv = _win32_dlls()
        worker_script = Path(__file__).with_name("gb_watcher.py")
        if not worker_script.is_file():
            LOG.warning("gb_watcher.py not found at %s", worker_script)
            return False
        # Reap/close any prior exited handle before spawning to avoid leaks.
        self._cleanup_child_locked(force_terminate=False)
        py_exe = _resolve_python_exe()
        if self._stop_event_handle:
            k32.ResetEvent(self._stop_event_handle)

        worker_args = [
            py_exe,
            str(worker_script),
            "--state-dir", str(self._state_dir),
            "--stop-event", self._stop_event_name,
            "--parent-pid", str(os.getpid()),
        ]

        # Dev mode / non-Session-0: spawn directly in current user session.
        if cur_sid != 0:
            try:
                proc = subprocess.Popen(
                    worker_args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=CREATE_NO_WINDOW,
                )
                self._subproc = proc
                self._proc_session = cur_sid
                if self._job_handle and hasattr(proc, "_handle"):
                    if not k32.AssignProcessToJobObject(self._job_handle, ctypes.c_void_p(int(proc._handle))):
                        LOG.warning("AssignProcessToJobObject (dev) failed (err=%s)", ctypes.get_last_error())
                LOG.info("Started gb_watcher in current session %s (pid=%s)", cur_sid, proc.pid)
                return True
            except OSError:
                LOG.exception("Failed to spawn gb_watcher in current session")
                return False

        # Service mode (Session 0): spawn suspended inside active interactive desktop session,
        # attach to kill-on-close Job Object, then resume.
        user_token = ctypes.c_void_p()
        if not wts.WTSQueryUserToken(session_id, ctypes.byref(user_token)):
            return False
        primary_token = ctypes.c_void_p()
        env_block = ctypes.c_void_p()
        try:
            if not adv.DuplicateTokenEx(
                user_token, MAXIMUM_ALLOWED, None, SecurityIdentification, TokenPrimary, ctypes.byref(primary_token)
            ):
                LOG.warning("DuplicateTokenEx failed (err=%s)", ctypes.get_last_error())
                return False
            has_env = bool(userenv.CreateEnvironmentBlock(ctypes.byref(env_block), primary_token, False))
            cmdline = subprocess.list2cmdline(worker_args)
            si = _STARTUPINFOW()
            si.cb = ctypes.sizeof(_STARTUPINFOW)
            si.lpDesktop = "WinSta0\\Default"
            pi = _PROCESS_INFORMATION()
            flags = CREATE_NO_WINDOW | CREATE_SUSPENDED | (CREATE_UNICODE_ENVIRONMENT if has_env else 0)
            ok = adv.CreateProcessAsUserW(
                primary_token, None, ctypes.create_unicode_buffer(cmdline),
                None, None, False, flags,
                env_block if has_env else None,
                str(worker_script.parent),
                ctypes.byref(si), ctypes.byref(pi),
            )
            if not ok:
                LOG.warning("CreateProcessAsUserW failed in session %s (err=%s)", session_id, ctypes.get_last_error())
                return False
            proc_handle = ctypes.c_void_p(pi.hProcess)
            thread_handle = ctypes.c_void_p(pi.hThread)
            try:
                if self._job_handle and not k32.AssignProcessToJobObject(self._job_handle, proc_handle):
                    LOG.warning("AssignProcessToJobObject failed (err=%s)", ctypes.get_last_error())
                k32.ResumeThread(thread_handle)
            finally:
                k32.CloseHandle(thread_handle)
            self._proc_handle = proc_handle
            self._proc_session = session_id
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
        k32, adv, _, _ = _win32_dlls()
        sid_out = wintypes.DWORD(0)
        cur_sid = int(sid_out.value) if k32.ProcessIdToSessionId(os.getpid(), ctypes.byref(sid_out)) else 0
        with self._lock:
            self._ensure_handles_locked(k32, adv)
        backoff_s = 5.0
        while not self._stop_flag.is_set():
            try:
                target_sid = cur_sid if cur_sid != 0 else int(k32.WTSGetActiveConsoleSessionId())
                if target_sid == NO_ACTIVE_SESSION:
                    with self._lock:
                        self._cleanup_child_locked(force_terminate=True)
                    self._stop_flag.wait(5.0)
                    continue
                with self._lock:
                    if self._stop_flag.is_set():
                        break
                    if self._child_alive_locked(k32) and self._proc_session == target_sid:
                        backoff_s = 5.0
                        need_spawn = False
                    else:
                        self._cleanup_child_locked(force_terminate=True)
                        need_spawn = True
                    spawned = self._spawn_in_session_locked(target_sid, cur_sid) if need_spawn else True
                if spawned:
                    backoff_s = 5.0
                    self._stop_flag.wait(5.0)
                else:
                    self._stop_flag.wait(backoff_s)
                    backoff_s = min(30.0, backoff_s * 1.5)
            except Exception:
                LOG.exception("SessionWatcherSupervisor loop error")
                self._stop_flag.wait(10.0)
