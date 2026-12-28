"""Application entry point and headless command dispatcher."""
from __future__ import annotations

import os
import runpy
import sys
import time
from pathlib import Path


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
    os.environ.pop("GODOT_PCK_VERIFY_BUNDLED_WORKER", None)
    Path(sys.executable).with_name("verify-worker.flag").unlink(missing_ok=True)
    from app.logic.command_manager import CommandManager
    result = CommandManager.run(
        CommandManager.python_command("-c", "print('bundled-worker-ok')"),
        capture_output=True, text=False, timeout=30,
    )
    output = (result.stdout or b"").decode("utf-8", errors="replace")
    if result.returncode != 0 or "bundled-worker-ok" not in output:
        raise SystemExit("Bundled command worker verification failed: " + output[-2000:])


def _run_command_worker() -> None:
    """Execute a Python -c or -m command without starting the GUI."""
    helper = None
    if os.name == "nt":
        try:
            import ctypes
            import subprocess
            from app.logic.command_manager import CommandManager

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
            kernel32.GetStdHandle.restype = ctypes.c_void_p
            kernel32.GetConsoleWindow.restype = ctypes.c_void_p
            if not kernel32.GetConsoleWindow():
                std_ids = {"stdin": -10, "stdout": -11, "stderr": -12}
                saved_handles = {
                    name: kernel32.GetStdHandle(ctypes.c_ulong(value).value)
                    for name, value in std_ids.items()
                }
                helper = CommandManager.start(
                    "cmd.exe /d /q /k",
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    console=True,
                )
                kernel32.AttachConsole.argtypes = [ctypes.c_ulong]
                kernel32.AttachConsole.restype = ctypes.c_int
                deadline = time.monotonic() + 2.0
                attached = False
                while time.monotonic() < deadline:
                    if kernel32.AttachConsole(helper.pid):
                        attached = True
                        break
                    time.sleep(0.05)
                if attached:
                    kernel32.SetStdHandle.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
                    kernel32.SetStdHandle.restype = ctypes.c_int
                    for name, value in std_ids.items():
                        kernel32.SetStdHandle(
                            ctypes.c_ulong(value).value, saved_handles[name]
                        )
                    _attach_worker_streams(saved_handles)
        except Exception:
            # Console setup is best-effort; command execution must still proceed.
            pass

    os.environ["GODOT_PCK_COMMAND_WORKER"] = "1"
    try:
        try:
            marker_index = sys.argv.index("--command-worker", 1)
        except ValueError:
            marker_index = 0
        args = sys.argv[marker_index + 1:]
        if not args:
            raise SystemExit("Missing Python worker command")
        if args[0] == "-c":
            if len(args) < 2:
                raise SystemExit("Missing Python command")
            code, script_args = args[1], args[2:]
            sys.argv = ["-c", *script_args]
            namespace = {"__name__": "__main__", "__file__": "<string>"}
            exec(compile(code, "<string>", "exec"), namespace)
        elif args[0] == "-m":
            if len(args) < 2:
                raise SystemExit("Missing module name")
            module, module_args = args[1], args[2:]
            sys.argv = [module, *module_args]
            runpy.run_module(module, run_name="__main__", alter_sys=True)
        else:
            raise SystemExit("Unsupported worker command: " + args[0])
    finally:
        if helper is not None and helper.stdin is not None:
            try:
                helper.stdin.write(b"exit\\r\\n")
                helper.stdin.flush()
            except (OSError, ValueError):
                pass
            try:
                helper.stdin.close()
            except OSError:
                pass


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
