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
    import subprocess
    monkeypatch.setattr("app.logic.command_manager.IS_WINDOWS", True)
    options = CommandManager._options({})
    assert options["creationflags"] & subprocess.CREATE_NEW_CONSOLE
    assert options["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW
    assert options["startupinfo"].wShowWindow == subprocess.SW_HIDE
