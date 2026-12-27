"""Centralized launcher for external commands and their process trees."""
from __future__ import annotations
import os, subprocess, sys, weakref
from typing import Any
IS_WINDOWS = os.name == "nt"

class CommandManager:
    """Launch commands in one hidden console inherited by their descendants."""
    @staticmethod
    def _options(options: dict[str, Any]) -> dict[str, Any]:
        options = dict(options)
        if IS_WINDOWS:
            options["creationflags"] = options.get("creationflags", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
            startupinfo = options.get("startupinfo") or subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
            options["startupinfo"] = startupinfo
        return options

    @staticmethod
    def _attach_process_job(process: subprocess.Popen) -> None:
        """Attach a Windows Job Object so cancellation can stop all descendants."""
        if not IS_WINDOWS:
            return
        import ctypes
        from ctypes import wintypes
        class BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]
        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [(name, ctypes.c_ulonglong) for name in ("ReadOperationCount", "WriteOperationCount",
                "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
        class EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            return
        info = EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x00002000
        ok = kernel32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info))
        if ok:
            ok = kernel32.AssignProcessToJobObject(handle, wintypes.HANDLE(int(process._handle)))
        if not ok:
            kernel32.CloseHandle(handle)
            return
        process._command_job_handle = handle
        process._command_job_kernel32 = kernel32
        process._command_job_finalizer = weakref.finalize(process, kernel32.CloseHandle, handle)

    @staticmethod
    def terminate_tree(process: subprocess.Popen) -> None:
        handle = getattr(process, "_command_job_handle", None)
        kernel32 = getattr(process, "_command_job_kernel32", None)
        if handle and kernel32:
            kernel32.TerminateJobObject(handle, 1)
            return
        if process.poll() is not None:
            return
        if IS_WINDOWS:
            process.terminate()
        else:
            import signal
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except (OSError, ProcessLookupError):
                process.terminate()

    @staticmethod
    def close_process_job(process: subprocess.Popen | None) -> None:
        if process is None:
            return
        finalizer = getattr(process, "_command_job_finalizer", None)
        if finalizer and finalizer.alive:
            finalizer()
        process._command_job_handle = None

    @classmethod
    def _prepare_command(cls, command, options):
        # Keep the frozen worker on redirected standard handles and without
        # a console. run.py also suppresses consoles for its own descendants.
        return command, cls._options(options)

    @classmethod
    def run(cls, command, **options):
        command, options = cls._prepare_command(command, options)
        env = options.get("env")
        if getattr(sys, "frozen", False) and os.environ.get("GODOT_PCK_COMMAND_WORKER") != "1":
            env = dict(os.environ if env is None else env)
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            options["env"] = env
        return subprocess.run(command, **options)

    @classmethod
    def start(cls, command, **options):
        command, options = cls._prepare_command(command, options)
        if getattr(sys, "frozen", False) and os.environ.get("GODOT_PCK_COMMAND_WORKER") != "1":
            env = dict(os.environ if options.get("env") is None else options["env"])
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
            options["env"] = env
        process = subprocess.Popen(command, **options)
        cls._attach_process_job(process)
        return process

    @staticmethod
    def open_path(path: str) -> None:
        if not IS_WINDOWS:
            raise OSError("Shell path opening is only used directly on Windows.")
        os.startfile(path)

    @staticmethod
    def python_command(*arguments: str) -> list[str]:
        """Run Python commands through this executable's headless entry point."""
        if getattr(sys, "frozen", False):
            if os.environ.get("GODOT_PCK_COMMAND_WORKER") == "1":
                return [sys.executable, "--command-worker", *map(str, arguments)]
            worker_name = "Godot-PCK-Worker.exe" if IS_WINDOWS else "Godot-PCK-Worker"
            worker_path = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(sys.executable)), worker_name)
            return [worker_path, "--command-worker", *map(str, arguments)]
        return [sys.executable, *map(str, arguments)]
