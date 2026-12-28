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
    monkeypatch.delenv("GODOT_PCK_COMMAND_WORKER", raising=False)
    assert CommandManager.python_command("-m", "pip") == [
        sys.executable, "--command-worker", "-m", "pip"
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

def test_single_executable_bundles_scons_stdlib_dependencies():
    from pathlib import Path

    workflow = Path(".github/workflows/build.yml").read_text(encoding="utf-8")
    assert "--hidden-import cmd" in workflow
    assert "--hidden-import optparse" in workflow
    assert "Build console worker" not in workflow
    assert "--add-binary" not in workflow
    assert "--verify-bundled-worker" in workflow


def test_frozen_worker_does_not_reset_pyinstaller_environment(monkeypatch):
    from types import SimpleNamespace
    from app.logic import command_manager

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("GODOT_PCK_COMMAND_WORKER", "1")
    captured = {}

    class FakeProcess:
        returncode = 0

        def __init__(self, command, **options):
            captured.update(options)

        def communicate(self, input=None, timeout=None):
            return b"", b""

    monkeypatch.setattr(command_manager.subprocess, "Popen", FakeProcess)
    monkeypatch.setattr(CommandManager, "_attach_process_job", lambda process: None)
    monkeypatch.setattr(CommandManager, "close_process_job", lambda process: None)
    CommandManager.run([sys.executable, "--command-worker", "-c", "pass"])
    assert "PYINSTALLER_RESET_ENVIRONMENT" not in captured.get("env", {})

def test_run_timeout_terminates_process_tree(monkeypatch):
    from app.logic.command_manager import CommandManager

    class FakeProcess:
        returncode = -1

        def __init__(self, command, **options):
            self.communicate_calls = 0

        def communicate(self, input=None, timeout=None):
            self.communicate_calls += 1
            if timeout is not None:
                raise subprocess.TimeoutExpired("fake", timeout)
            return b"terminated", b""

    process_holder = []
    terminated = []
    def create_process(command, **options):
        process = FakeProcess(command, **options)
        process_holder.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", create_process)
    monkeypatch.setattr(CommandManager, "_attach_process_job", lambda process: None)
    monkeypatch.setattr(CommandManager, "terminate_tree", lambda process: terminated.append(process))
    monkeypatch.setattr(CommandManager, "close_process_job", lambda process: None)

    import pytest
    with pytest.raises(subprocess.TimeoutExpired):
        CommandManager.run(["fake"], timeout=0.01)

    assert terminated == process_holder
    assert process_holder[0].communicate_calls == 2

def test_frozen_self_relaunch_marks_command_worker(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("GODOT_PCK_COMMAND_WORKER", raising=False)

    command = [sys.executable, "--command-worker", "-c", "print('worker')"]
    prepared, options = CommandManager._prepare_command(command, {})

    assert prepared == command
    assert options["env"]["GODOT_PCK_COMMAND_WORKER"] == "1"
    assert "PYINSTALLER_RESET_ENVIRONMENT" not in options["env"]
