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
    command = CommandManager.python_command("-m", "pip")
    assert command[:4] == ["cmd.exe", "/d", "/s", "/c"]
    assert sys.executable in command[4]
    assert "--command-worker" in command[4]
    assert "-m pip" in command[4]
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
    options = CommandManager._options({})
    assert options["creationflags"] & 0x10
    assert options["startupinfo"].dwFlags & 0x01
    assert options["startupinfo"].wShowWindow == 0
