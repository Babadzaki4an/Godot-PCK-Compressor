import os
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
    monkeypatch.setattr(sys, "_MEIPASS", "/bundle", raising=False)
    monkeypatch.delenv("GODOT_PCK_COMMAND_WORKER", raising=False)
    monkeypatch.setattr("app.logic.command_manager.IS_WINDOWS", False)
    assert CommandManager.python_command("-m", "pip") == [
        os.path.join("/bundle", "Godot-PCK-Worker"), "--command-worker", "-m", "pip"
    ]
    monkeypatch.setenv("GODOT_PCK_COMMAND_WORKER", "1")
    assert CommandManager.python_command("-m", "pip") == [
        sys.executable, "--command-worker", "-m", "pip"
    ]
    monkeypatch.delenv("GODOT_PCK_COMMAND_WORKER", raising=False)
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
    assert options["creationflags"] & 0x08000000

    command = [sys.executable, "--command-worker", "-m", "pip"]
    prepared, worker_options = CommandManager._prepare_command(command, {})
    assert prepared == command
    assert "shell" not in worker_options
    assert worker_options["creationflags"] & 0x08000000
    assert not worker_options["creationflags"] & 0x10

def test_scons_stdlib_dependencies_are_bundled():
    from pathlib import Path

    workflow = Path(".github/workflows/build.yml").read_text(encoding="utf-8")
    assert "--hidden-import cmd" in workflow
    assert "--hidden-import optparse" in workflow
    worker_step = workflow.split("Build console worker", 1)[1].split("Build executable", 1)[0]
    executable_step = workflow.split("Build executable", 1)[1].split("Verify bundled worker", 1)[0]
    assert "--add-binary" not in worker_step
    assert "--add-binary" in executable_step
    assert "--verify-bundled-worker" in workflow


def test_frozen_worker_processes_reset_pyinstaller_environment(monkeypatch):
    from types import SimpleNamespace
    from app.logic import command_manager

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("GODOT_PCK_COMMAND_WORKER", "1")
    captured = {}

    def fake_run(command, **options):
        captured.update(options)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(command_manager.subprocess, "run", fake_run)
    CommandManager.run([sys.executable, "--command-worker", "-c", "pass"])
    assert captured["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
