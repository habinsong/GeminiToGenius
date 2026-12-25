"""Windows의 Job Object로 프로세스 묶음을 다룹니다. Windows에서만 불러옵니다.

https://learn.microsoft.com/windows/win32/procthread/job-objects (2026-12-25 확인)
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes


PROCESS_LIST, EXTENDED_LIMITS = 3, 9
ERROR_MORE_DATA = 234
KILL_ON_JOB_CLOSE = 0x2000
QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
WAIT_FAILED = 0xFFFFFFFF

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
for name, result, arguments in (
        ("CreateJobObjectW", wintypes.HANDLE, (ctypes.c_void_p, wintypes.LPCWSTR)),
        ("SetInformationJobObject", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)),
        ("QueryInformationJobObject", wintypes.BOOL,
         (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)),
        ("AssignProcessToJobObject", wintypes.BOOL, (wintypes.HANDLE, wintypes.HANDLE)),
        ("TerminateJobObject", wintypes.BOOL, (wintypes.HANDLE, wintypes.UINT)),
        ("OpenProcess", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)),
        ("GetExitCodeProcess", wintypes.BOOL, (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))),
        ("WaitForSingleObject", wintypes.DWORD, (wintypes.HANDLE, wintypes.DWORD)),
        ("CloseHandle", wintypes.BOOL, (wintypes.HANDLE,))):
    function = getattr(kernel32, name)
    function.restype, function.argtypes = result, arguments
ntdll.NtResumeProcess.restype, ntdll.NtResumeProcess.argtypes = ctypes.c_long, (wintypes.HANDLE,)


class BasicLimits(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class ProcessList(ctypes.Structure):
    _fields_ = [("Assigned", wintypes.DWORD), ("Listed", wintypes.DWORD), ("Ids", ctypes.c_size_t * 1024)]


def checked(value):
    if not value:
        raise ctypes.WinError(ctypes.get_last_error())
    return value


class Job:
    SUSPENDED = 0x4

    def __init__(self):
        self.handle = checked(kernel32.CreateJobObjectW(None, None))
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = KILL_ON_JOB_CLOSE
        checked(kernel32.SetInformationJobObject(self.handle, EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)))

    def adopt(self, process: int):
        """멈춘 프로세스를 묶음에 넣고 깨웁니다."""
        checked(kernel32.AssignProcessToJobObject(self.handle, process))
        if ntdll.NtResumeProcess(process) < 0:
            raise OSError("프로세스를 시작하지 못했습니다.")

    def active(self) -> bool:
        """실행 중인 프로세스가 있는지 봅니다. 묶음의 목록은 프로세스가 끝난 뒤에 늦게 줄어들어 하나씩 확인합니다."""
        if not self.handle:
            return False
        found = ProcessList()
        if not kernel32.QueryInformationJobObject(self.handle, PROCESS_LIST, ctypes.byref(found), ctypes.sizeof(found), None):
            if ctypes.get_last_error() == ERROR_MORE_DATA:
                return True
            raise ctypes.WinError(ctypes.get_last_error())
        return any(process_exists(pid) for pid in found.Ids[:found.Listed])

    def terminate(self):
        if self.handle:
            kernel32.TerminateJobObject(self.handle, 1)

    def close(self):
        handle, self.handle = self.handle, None
        if handle:
            kernel32.CloseHandle(handle)

    def __del__(self):
        self.close()


def wait_for(process: int, seconds: float):
    """프로세스가 끝나거나 시간이 지날 때까지 기다립니다."""
    if kernel32.WaitForSingleObject(process, max(1, int(seconds * 1000))) == WAIT_FAILED:
        raise ctypes.WinError(ctypes.get_last_error())


def process_exists(pid: int) -> bool:
    handle = kernel32.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)
