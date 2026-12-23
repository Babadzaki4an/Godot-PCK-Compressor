from pathlib import Path
import runpy
import sys


def _run_command_worker():
    """Execute Python CLI requests without importing or opening the GUI."""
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
