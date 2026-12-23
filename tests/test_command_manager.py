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


def test_python_command_uses_bundled_worker_when_frozen(monkeypatch, tmp_path):
    worker = tmp_path / "GodotPCKCompressor-Worker.exe"
    worker.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr("app.logic.command_manager.IS_WINDOWS", True)
    assert CommandManager.python_command("-m", "pip") == [
        str(worker), "-m", "pip"
    ]
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    assert CommandManager.python_command("-c", "pass") == [
        sys.executable, "-c", "pass"
    ]
