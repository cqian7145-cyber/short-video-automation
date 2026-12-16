"""Own all Windows descendants by attaching the launcher before it can spawn."""

import ctypes
from ctypes import wintypes as win

KILL_ON_JOB_CLOSE = 0x2000
EXTENDED_LIMIT_INFORMATION = 9
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100


class BasicLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_time", ctypes.c_int64), ("per_job_time", ctypes.c_int64),
        ("flags", win.DWORD), ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t), ("active_processes", win.DWORD),
        ("affinity", ctypes.c_size_t), ("priority_class", win.DWORD),
        ("scheduling_class", win.DWORD),
    ]


class ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", BasicLimits), ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory_limit", ctypes.c_size_t), ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t),
    ]


def kernel_api():
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, result, args in (
        ("CreateJobObjectW", win.HANDLE, [win.LPVOID, win.LPCWSTR]),
        ("SetInformationJobObject", win.BOOL, [win.HANDLE, ctypes.c_int, win.LPVOID, win.DWORD]),
        ("OpenProcess", win.HANDLE, [win.DWORD, win.BOOL, win.DWORD]),
        ("AssignProcessToJobObject", win.BOOL, [win.HANDLE, win.HANDLE]),
        ("CloseHandle", win.BOOL, [win.HANDLE]),
    ):
        function = getattr(api, name)
        function.restype = result
        function.argtypes = args
    return api


class WindowsJob:
    def __init__(self):
        self.api = kernel_api()
        self.job = self.api.CreateJobObjectW(None, None)
        if not self.job:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.job, EXTENDED_LIMIT_INFORMATION,
                                                ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def attach(self, pid):
        handle = self.api.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self.api.AssignProcessToJobObject(self.job, handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.api.CloseHandle(handle)

    def close(self):
        if self.job:
            self.api.CloseHandle(self.job)
            self.job = None
