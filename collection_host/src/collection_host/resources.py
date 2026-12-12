"""Extraction memory limits: OS ceilings, or monitored resident memory on macOS."""

import os
import sys
import time


def constrain_memory(max_bytes):
    if sys.platform == "darwin":
        # Darwin rejects RLIMIT_AS; the parent monitors the spawned worker instead.
        return None
    if os.name != "nt":
        import resource

        # RLIMIT_AS only prevents future allocations. A small capture can finish
        # entirely inside the memory already mapped by the Python worker.
        if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024 > max_bytes:
            raise MemoryError("capture memory limit exceeded")
        resource.setrlimit(resource.RLIMIT_AS, (max_bytes, max_bytes))
        return None
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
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

    class IO(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount",
                "WriteOperationCount",
                "OtherOperationCount",
                "ReadTransferCount",
                "WriteTransferCount",
                "OtherTransferCount",
            )
        ]

    class Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", Basic),
            ("IoInfo", IO),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    job = kernel.CreateJobObjectW(None, None)
    info = Extended()
    info.BasicLimitInformation.LimitFlags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
    info.ProcessMemoryLimit = max_bytes
    if not job or not kernel.SetInformationJobObject(
        job, 9, ctypes.byref(info), ctypes.sizeof(info)
    ):
        raise OSError("Cannot establish extraction memory limit")
    if not kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess()):
        raise OSError("Cannot assign extraction memory limit")
    # Keep the handle live for the short-lived child; the OS closes it on exit.
    return job


def wait_for_capture(process, seconds, max_bytes):
    """Keep the deadline and terminate macOS workers that exceed resident memory."""
    if sys.platform != "darwin":
        process.join(seconds)
        return
    import psutil

    worker = None
    deadline = time.monotonic() + seconds
    while process.is_alive():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        try:
            if worker is None:
                worker = psutil.Process(process.pid)
            if worker.memory_info().rss > max_bytes:
                raise RuntimeError("capture memory limit exceeded")
        except psutil.NoSuchProcess:
            # Process statistics can disappear before multiprocessing observes the exit.
            worker = None
        process.join(min(remaining, 0.02))
    process.join(0)
