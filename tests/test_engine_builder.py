import os
import subprocess
import sys
import threading
from types import SimpleNamespace

from app.logic.engine_builder import _configure_scons_windows_spawn


def test_scons_windows_spawn_uses_command_manager(monkeypatch):
    from app.logic import engine_builder

    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=23, stdout=b"")

    monkeypatch.setattr(engine_builder.CommandManager, "run", fake_run)
    original_calls = []
    platform = SimpleNamespace(
        spawnve=lambda *args: original_calls.append(args) or 99
    )

    assert _configure_scons_windows_spawn(platform) is True
    command = ["cmd.exe", "/C", '"emcc" -c "file.cpp"']
    environment = {"PATH": "x"}
    assert platform.spawnve(os.P_WAIT, "cmd.exe", command, environment) == 23
    assert calls[-1][0] == " ".join(command)
    assert calls[-1][1]["executable"] == "cmd.exe"
    assert calls[-1][1]["env"]["PATH"] == "x"
    assert calls[-1][1]["stdin"] == subprocess.DEVNULL
    assert calls[-1][1]["stdout"] == subprocess.PIPE
    assert calls[-1][1]["stderr"] == subprocess.STDOUT

    assert platform.spawn(
        "cmd.exe", lambda value: value, "emcc",
        ["emcc", "-c", "file.cpp"], environment
    ) == 23
    assert calls[-1][0] == "cmd.exe /C emcc -c file.cpp"
    assert calls[-1][1]["executable"] == "cmd.exe"

    assert platform.spawnve(1, "other.exe", ["other.exe"], {}) == 99
    assert len(original_calls) == 1


def test_git_config_environment_is_forwarded_to_scons_commands(monkeypatch):
    from app.logic import engine_builder

    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "D:/godot/godot")
    captured = {}

    def fake_run(command, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(engine_builder.CommandManager, "run", fake_run)
    platform = SimpleNamespace(spawnve=lambda *args: 99)
    _configure_scons_windows_spawn(platform)
    platform.spawnve(os.P_WAIT, "cmd.exe", ["cmd.exe", "/C", "git status"], {})
    assert captured["env"]["GIT_CONFIG_COUNT"] == "1"
    assert captured["env"]["GIT_CONFIG_VALUE_0"] == "D:/godot/godot"


def test_git_safe_directory_is_scoped_to_build_environment(tmp_path):
    from app.logic.engine_builder import _allow_git_repository_ownership

    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "some.setting"}
    _allow_git_repository_ownership(env, tmp_path)
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_KEY_1"] == "safe.directory"
    assert env["GIT_CONFIG_VALUE_1"] == tmp_path.resolve().as_posix()


def test_scons_spawn_forwards_output_and_preserves_quoted_paths(monkeypatch, capsys):
    from app.logic import engine_builder

    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout=b"compiler output\n")

    monkeypatch.setattr(engine_builder.CommandManager, "run", fake_run)
    platform = SimpleNamespace(spawnve=lambda *args: 99)
    _configure_scons_windows_spawn(platform)
    args = ["cmd.exe", "/C", '"C:\\Program Files\\emsdk\\upstream\\bin\\emcc.bat" -c "file with spaces.cpp"']
    assert platform.spawnve(os.P_WAIT, "cmd.exe", args, {}) == 0
    assert calls == [" ".join(args)]
    assert "compiler output" in capsys.readouterr().out


def test_scons_spawn_oserror_returns_127_and_prints_newline(monkeypatch, capsys):
    from app.logic import engine_builder

    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    def fail_run(*args, **kwargs):
        raise OSError("missing compiler")

    monkeypatch.setattr(engine_builder.CommandManager, "run", fail_run)
    platform = SimpleNamespace(spawnve=lambda *args: 99)
    _configure_scons_windows_spawn(platform)
    assert platform.spawnve(os.P_WAIT, "missing.exe", ["missing.exe"], {}) == 127
    assert capsys.readouterr().out.endswith("missing compiler\n")


def test_real_scons_action_uses_spawn_interceptor_and_forwards_output(tmp_path):
    if os.name != "nt":
        import pytest
        pytest.skip("The SCons win32 spawn interceptor is Windows-only")
    from pathlib import Path
    from app.logic.command_manager import CommandManager

    action = '"' + sys.executable + '" -c "print(40+83)"'
    (tmp_path / "SConstruct").write_text(
        "from SCons.Script import Command\nCommand('interceptor-artifact.txt', [], " + repr(action) + ")\n",
        encoding="utf-8",
    )
    repo_root = str(Path(__file__).resolve().parents[1])
    bootstrap = (
        "import sys; sys.path.insert(0, " + repr(repo_root) + "); "
        "import SCons.Platform.win32 as win32; "
        "from app.logic.engine_builder import _configure_scons_windows_spawn; "
        "_configure_scons_windows_spawn(win32); "
        "from SCons.Script import main; main()"
    )
    child_env = os.environ.copy()
    child_env["PYTHONPATH"] = repo_root + os.pathsep + child_env.get("PYTHONPATH", "")
    result = CommandManager.run(
        [sys.executable, "-c", bootstrap], cwd=str(tmp_path), env=child_env,
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "123" in result.stdout


def test_cancellable_command_timeout_terminates_process_tree(monkeypatch):
    from app.logic import engine_builder
    from app.logic.engine_builder import BuildJob
    from app.logic.command_manager import CommandManager

    class FakeProcess:
        returncode = -1

        def __init__(self):
            self.communicate_calls = 0

        def communicate(self, timeout=None):
            self.communicate_calls += 1
            if timeout is not None:
                raise subprocess.TimeoutExpired("fake-command", timeout)
            return b"stopped", None

    process = FakeProcess()
    terminated = []
    clock = iter((0.0, 1.0))
    monkeypatch.setattr(engine_builder.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(CommandManager, "start", lambda *args, **kwargs: process)
    monkeypatch.setattr(CommandManager, "terminate_tree", lambda child: terminated.append(child))
    monkeypatch.setattr(CommandManager, "close_process_job", lambda child: None)
    job = object.__new__(BuildJob)
    job.stop_requested = threading.Event()
    job.process = None

    import pytest
    with pytest.raises(subprocess.TimeoutExpired):
        job._run_command_cancellable(["fake-command"], timeout=0.01)

    assert terminated == [process]
    assert process.communicate_calls >= 1

def test_scons_progress_stdout_reports_tty_and_forwards_output():
    import io
    from app.logic.engine_builder import _SConsProgressStdout

    original = io.StringIO()
    stream = _SConsProgressStdout(original)

    assert stream.isatty() is True
    stream.write("Compiling source.cpp")
    stream.flush()
    assert original.getvalue() == "Compiling source.cpp"
