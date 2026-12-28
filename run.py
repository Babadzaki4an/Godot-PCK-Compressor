"""Application entry point and headless command dispatcher."""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path


def _trace_worker_state(message: str) -> None:
    if os.environ.get("GODOT_PCK_VERIFY_BUNDLED_WORKER_TRACE") != "1":
        return
    try:
        trace = Path(sys.executable).with_name("worker-verification.trace")
        with trace.open("a", encoding="utf-8") as stream:
            stream.write(message + "\\n")
    except OSError:
        pass


def _attach_worker_streams(handles=None) -> None:
    """Reconnect Python streams to the parent's redirected standard handles."""
    if os.name != "nt":
        return
    import ctypes
    import msvcrt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    if handles is None:
        handles = {
            "stdin": kernel32.GetStdHandle(ctypes.c_ulong(-10).value),
            "stdout": kernel32.GetStdHandle(ctypes.c_ulong(-11).value),
            "stderr": kernel32.GetStdHandle(ctypes.c_ulong(-12).value),
        }
    invalid = ctypes.c_void_p(-1).value

    def attach(name: str, mode: str) -> None:
        handle = handles[name]
        if not handle or handle == invalid:
            return
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_TEXT)
            setattr(sys, name, os.fdopen(fd, mode, encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            pass

    attach("stdin", "r")
    attach("stdout", "w")
    if handles["stderr"] and handles["stderr"] == handles["stdout"]:
        sys.stderr = sys.stdout
    else:
        attach("stderr", "w")


def _verify_bundled_worker() -> None:
    """Smoke-test the console worker embedded in the frozen GUI executable."""
    _trace_worker_state("verify: entered")
    os.environ.pop("GODOT_PCK_VERIFY_BUNDLED_WORKER", None)
    Path(sys.executable).with_name("verify-worker.flag").unlink(missing_ok=True)
    from app.logic.command_manager import CommandManager
    _trace_worker_state("verify: launching command worker")
    result = CommandManager.run(
        CommandManager.python_command("-c", "print('bundled-worker-ok')"),
        capture_output=True, text=False, timeout=30,
    )
    output = (result.stdout or b"").decode("utf-8", errors="replace")
    _trace_worker_state(f"verify: worker returned {result.returncode}; output={output!r}")
    if result.returncode != 0 or "bundled-worker-ok" not in output:
        raise SystemExit("Bundled command worker verification failed: " + output[-2000:])


def _prepare_worker_console():
    """Allocate and immediately hide a console while preserving parent pipes."""
    _trace_worker_state("worker: preparing console")
    if os.name != "nt":
        return None
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.SetStdHandle.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
    handles = {
        "stdin": kernel32.GetStdHandle(ctypes.c_ulong(-10).value),
        "stdout": kernel32.GetStdHandle(ctypes.c_ulong(-11).value),
        "stderr": kernel32.GetStdHandle(ctypes.c_ulong(-12).value),
    }
    invalid = ctypes.c_void_p(-1).value

    def valid(handle):
        return bool(handle) and handle != invalid

    # A worker launched with redirected stdout/stderr already has usable
    # parent pipes. Do not allocate a console in that case: the pipe handles
    # are the intended output channel and no console window can be shown.
    allocate_console = not (valid(handles["stdout"]) and valid(handles["stderr"]))
    if allocate_console:
        if not kernel32.AllocConsole():
            error = ctypes.get_last_error()
            # ERROR_ACCESS_DENIED means a console is already attached.
            if error != 5:
                raise OSError(error, "AllocConsole failed")
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetConsoleWindow.argtypes = []
        user32.GetConsoleWindow.restype = ctypes.c_void_p
        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        window = user32.GetConsoleWindow()
        if window:
            user32.ShowWindow(window, 0)

        for name, std_id in (("stdin", -10), ("stdout", -11), ("stderr", -12)):
            handle = handles[name]
            if valid(handle):
                if not kernel32.SetStdHandle(ctypes.c_ulong(std_id).value, handle):
                    raise ctypes.WinError(ctypes.get_last_error())
            else:
                # When the parent did not redirect a stream, retain the hidden
                # console handle created by AllocConsole as a usable fallback.
                handles[name] = kernel32.GetStdHandle(ctypes.c_ulong(std_id).value)
    return handles


def _run_command_worker() -> None:
    """Execute a Python -c or -m command without starting the GUI."""
    _trace_worker_state(f"worker: entered argv={sys.argv!r}")
    inherited_handles = _prepare_worker_console()
    _trace_worker_state("worker: console prepared")
    _attach_worker_streams(inherited_handles)
    _trace_worker_state("worker: streams attached")
    os.environ["GODOT_PCK_COMMAND_WORKER"] = "1"
    try:
        marker_index = sys.argv.index("--command-worker", 1)
    except ValueError:
        marker_index = 0
    args = sys.argv[marker_index + 1:]
    _trace_worker_state(f"worker: args={args!r}")
    if not args:
        raise SystemExit("Missing Python worker command")
    if args[0] == "-c":
        if len(args) < 2:
            raise SystemExit("Missing Python command")
        code, script_args = args[1], args[2:]
        sys.argv = ["-c", *script_args]
        namespace = {"__name__": "__main__", "__file__": "<string>"}
        exec(compile(code, "<string>", "exec"), namespace)
        _trace_worker_state("worker: code finished")
    elif args[0] == "-m":
        if len(args) < 2:
            raise SystemExit("Missing module name")
        module, module_args = args[1], args[2:]
        sys.argv = [module, *module_args]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    else:
        raise SystemExit("Unsupported worker command: " + args[0])


_trace_worker_state(f"entry: argv={sys.argv!r}; verify={os.environ.get('GODOT_PCK_VERIFY_BUNDLED_WORKER')!r}; worker={os.environ.get('GODOT_PCK_COMMAND_WORKER')!r}")
if __name__ == "__main__" and (
    (len(sys.argv) > 1 and sys.argv[1] == "--command-worker")
    or os.environ.get("GODOT_PCK_COMMAND_WORKER") == "1"
):
    _run_command_worker()
elif __name__ == "__main__" and (
    (len(sys.argv) > 1 and sys.argv[1] == "--verify-bundled-worker")
    or os.environ.get("GODOT_PCK_VERIFY_BUNDLED_WORKER") == "1"
    or (getattr(sys, "frozen", False) and Path(sys.executable).with_name("verify-worker.flag").is_file())
):
    _verify_bundled_worker()
elif __name__ == "__main__":
    import threading
    import uvicorn
    import webview
    from app import App

    USER_DATA_DIR = Path.home() / ".godot_pck_compressor" / "webview_data"
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)

    def start_server():
        """Запускает Uvicorn-сервер на локальном хосте."""
        uvicorn.run(App().app, host="0.0.0.0", port=4000, log_level="info")

    server_thread = threading.Thread(target=start_server, daemon=True)
    server_thread.start()
    webview.create_window(
        title="Godot PCK Compressor",
        url="http://127.0.0.1:4000",
        width=1024,
        height=768,
    )
    webview.start(
        icon="app/static/icons/favicon.ico",
        storage_path=str(USER_DATA_DIR),
        private_mode=False,
    )
