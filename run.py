from pathlib import Path
import runpy
import sys
import os


def _attach_worker_streams():
    """Restore redirected stdio in PyInstaller's windowed executable."""
    if os.name != "nt":
        return
    import ctypes
    import msvcrt

    ctypes.windll.kernel32.GetStdHandle.restype = ctypes.c_void_p
    ctypes.windll.kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]

    for stream_name, handle_id in (("stdin", -10), ("stdout", -11), ("stderr", -12)):
        handle = ctypes.windll.kernel32.GetStdHandle(handle_id)
        if not handle or handle == ctypes.c_void_p(-1).value:
            continue
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_TEXT)
            mode = "r" if stream_name == "stdin" else "w"
            stream = os.fdopen(fd, mode, encoding="utf-8", errors="replace")
            setattr(sys, stream_name, stream)
        except (OSError, ValueError):
            pass


def _run_command_worker():
    """Execute Python CLI requests without importing or opening the GUI."""
    _attach_worker_streams()
    args = sys.argv[2:]
    if not args:
        raise SystemExit("Missing worker command")
    if args[0] == "-c":
        if len(args) < 2:
            raise SystemExit("Missing Python command")
        code, script_args = args[1], args[2:]
        sys.argv = ["-c", *script_args]
        namespace = {"__name__": "__main__", "__file__": "<string>"}
        exec(compile(code, "<string>", "exec"), namespace)
        return
    if args[0] == "-m":
        if len(args) < 2:
            raise SystemExit("Missing module name")
        module, module_args = args[1], args[2:]
        sys.argv = [module, *module_args]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
        return
    raise SystemExit("Unsupported worker command")


# Dispatch before importing Uvicorn, pywebview, or the application package.
if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--command-worker":
    _run_command_worker()
else:
    import uvicorn
    from app import App
    import webview
    import threading

    USER_DATA_DIR = Path.home() / ".godot_pck_compressor" / "webview_data"
    USER_DATA_DIR.mkdir(parents=True, exist_ok=True)

    def start_server():
        """Запускает Uvicorn-сервер на локальном хосте"""
        uvicorn.run(
            App().app,
            host="0.0.0.0",
            port=4000,
            log_level="info"
        )

    if __name__ == "__main__":
        server_thread = threading.Thread(target=start_server, daemon=True)
        server_thread.start()
        window = webview.create_window(
            title="Godot PCK Compressor",
            url="http://127.0.0.1:4000",
            width=1024,
            height=768,
        )
        webview.start(
            icon='app/static/icons/favicon.ico',
            storage_path=str(USER_DATA_DIR),
            private_mode=False,
        )
