import subprocess
import sys

from app.logic.command_manager import CommandManager


def test_run_captures_python_output():
    result = CommandManager.run(
        CommandManager.python_command("-c", "print('command-manager-ok')"),
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "command-manager-ok"


def test_start_launches_process():
    process = CommandManager.start(
        CommandManager.python_command("-c", "print('stream-ok')"),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    output, _ = process.communicate(timeout=10)
    assert process.returncode == 0
    assert b"stream-ok" in output


def test_python_command_uses_headless_mode_when_frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert CommandManager.python_command("-m", "pip") == [
        sys.executable, "--command-worker", "-m", "pip"
    ]
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert CommandManager.python_command("-c", "pass") == [
        sys.executable, "-c", "pass"
    ]

def test_windows_commands_hide_console(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr("app.logic.command_manager.IS_WINDOWS", True)
    monkeypatch.setattr(subprocess, "CREATE_NEW_CONSOLE", 0x10, raising=False)
    monkeypatch.setattr(subprocess, "STARTF_USESHOWWINDOW", 0x01, raising=False)
    monkeypatch.setattr(subprocess, "SW_HIDE", 0, raising=False)
    monkeypatch.setattr(
        subprocess, "STARTUPINFO",
        lambda: SimpleNamespace(dwFlags=0, wShowWindow=1),
        raising=False,
    )
    command = [sys.executable, "--command-worker", "-m", "pip"]
    prepared, options = CommandManager._prepare_command(command, {})
    assert prepared == subprocess.list2cmdline(command)
    assert options["shell"] is True
    assert options["creationflags"] & 0x10
    assert options["startupinfo"].dwFlags & 0x01
    assert options["startupinfo"].wShowWindow == 0

def test_scons_stdlib_dependencies_are_bundled():
    from pathlib import Path

    workflow = Path(".github/workflows/build.yml").read_text(encoding="utf-8")
    assert "--hidden-import cmd" in workflow
    assert "--hidden-import optparse" in workflow
