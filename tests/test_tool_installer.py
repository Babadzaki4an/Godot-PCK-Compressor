from types import SimpleNamespace

from app.logic.tool_installer import InstallJob


def test_git_keeps_stdout_and_stderr_separate(monkeypatch, tmp_path):
    captured = {}
    stdout_data = b" M tracked-file.txt\n"
    stderr_data = b"git warning\n"
    process = SimpleNamespace(
        communicate=lambda timeout: (stdout_data, stderr_data),
        returncode=0,
        poll=lambda: 0,
        wait=lambda: 0,
    )

    def fake_start(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return process

    monkeypatch.setattr("app.logic.tool_installer.CommandManager.start", fake_start)
    job = InstallJob("godot", tmp_path)
    stdout, stderr = job._git("-C", str(tmp_path), "status", "--porcelain")

    assert stdout == stdout_data.decode().strip()
    assert stderr == stderr_data.decode().strip()
    assert "\\n" not in stdout
    assert "\\n" not in stderr
    assert captured["stdout"] is not None
    assert captured["stderr"] is not None
    assert captured["stderr"] != -2
