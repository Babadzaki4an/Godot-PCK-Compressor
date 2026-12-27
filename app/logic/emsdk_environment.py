"""Shared, UTF-8-safe Emscripten environment activation."""
from __future__ import annotations

import os
import subprocess
import tempfile
import time
import threading
from pathlib import Path

from app.logic.command_manager import CommandManager
from app.utils.process_output import decode_process_output


def merge_path(env: dict[str, str], *prepend: str | Path) -> dict[str, str]:
    """Prepend paths while respecting Windows' case-insensitive PATH key."""
    matching = [name for name in env if name.casefold() == "path"]
    key = matching[0] if os.name == "nt" and matching else "PATH"
    current_values = [env.get(name, "") for name in matching] if os.name == "nt" else [env.get(key, "")]
    current = next((value for value in current_values if value), "")
    additions = [str(item) for item in prepend if item]
    for duplicate in matching:
        if duplicate != key:
            env.pop(duplicate, None)
    env[key] = os.pathsep.join([*additions, *([current] if current else [])])
    return env

def _communicate_cancellable(process, stop_event: threading.Event | None, timeout: int):
    started = time.monotonic()
    while True:
        try:
            output, _ = process.communicate(timeout=0.25)
            return output or b""
        except subprocess.TimeoutExpired:
            if stop_event and stop_event.is_set():
                CommandManager.terminate_tree(process)
                process.communicate()
                raise InterruptedError("Emscripten activation cancelled.")
            if time.monotonic() - started >= timeout:
                CommandManager.terminate_tree(process)
                process.communicate()
                raise subprocess.TimeoutExpired(process.args, timeout)
            if process.poll() is not None:
                output, _ = process.communicate()
                return output or b""


def activate_emsdk(emsdk: Path, cwd: Path, stop_event: threading.Event | None = None, timeout: int = 60) -> dict[str, str]:
    """Return the environment produced by emsdk_env without changing parent process state."""
    script_name = "emsdk_env.bat" if os.name == "nt" else "emsdk_env.sh"
    candidates = (emsdk / script_name, emsdk / "emscripten" / script_name)
    script = next((item for item in candidates if item.is_file()), None)
    if script is None:
        raise RuntimeError(f"{script_name} not found in {emsdk}")

    if os.name == "nt":
        fd, wrapper_name = tempfile.mkstemp(prefix="godot_emsdk_", suffix=".bat", dir=str(cwd))
        wrapper = Path(wrapper_name)
        try:
            with os.fdopen(fd, "w", encoding="ascii", newline="") as stream:
                stream.write("@echo off\r\n")
                stream.write("chcp 65001 >nul\r\n")
                stream.write('call "%GODOT_EMSDK_ENV_SCRIPT%" >nul 2>&1\r\n')
                stream.write('set "EMSDK_EXIT_CODE=%ERRORLEVEL%"\r\n')
                stream.write('if not "%EMSDK_EXIT_CODE%"=="0" exit /b %EMSDK_EXIT_CODE%\r\n')
                stream.write("set\r\n")
            env = dict(os.environ)
            env.update({"GODOT_EMSDK_ENV_SCRIPT": str(script), "VSLANG": "1033", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
            command = f'call "{wrapper}"'
            process = CommandManager.start(command, cwd=cwd, env=env, shell=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                raw = _communicate_cancellable(process, stop_event, timeout)
            finally:
                CommandManager.close_process_job(process)
            if process.returncode:
                raise RuntimeError(decode_process_output(raw)[-3000:] or "Failed to activate Emscripten SDK")
            result = {}
            for line in decode_process_output(raw).splitlines():
                if "=" in line:
                    name, value = line.split("=", 1)
                    if name:
                        result[name] = value
        finally:
            wrapper.unlink(missing_ok=True)
    else:
        command = ["bash", "-c", 'source "$1" >/dev/null 2>&1 && env -0', "_", str(script)]
        process = CommandManager.start(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            raw = _communicate_cancellable(process, stop_event, timeout)
        finally:
            CommandManager.close_process_job(process)
        if process.returncode:
            raise RuntimeError(decode_process_output(raw)[-3000:] or "Failed to activate Emscripten SDK")
        result = {}
        for item in raw.split(b"\0"):
            if b"=" in item:
                name, value = item.split(b"=", 1)
                result[os.fsdecode(name)] = os.fsdecode(value)

    result["PYTHONIOENCODING"] = "utf-8"
    result["PYTHONUTF8"] = "1"
    return result
