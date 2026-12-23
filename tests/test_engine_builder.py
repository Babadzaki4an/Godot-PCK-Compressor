import os
import subprocess
from types import SimpleNamespace

from app.logic.engine_builder import _configure_scons_windows_spawn


def test_scons_windows_spawn_uses_command_manager(monkeypatch):
    from app.logic import engine_builder

    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=23)

    monkeypatch.setattr(engine_builder.CommandManager, "run", fake_run)
    original_calls = []
    platform = SimpleNamespace(
        spawnve=lambda *args: original_calls.append(args) or 99
    )

    platform.spawn = lambda *args: 99
    platform.piped_spawn = lambda *args: 98

    assert _configure_scons_windows_spawn(platform) is True
    command = ["cl.exe", "/c", "file.cpp"]
    environment = {"PATH": "x"}
    assert platform.spawnve(os.P_WAIT, "cl.exe", command, environment) == 23
    assert platform.spawn("cmd.exe", lambda value: value, "cl.exe", command, environment) == 23
    assert platform.piped_spawn(
        "cmd.exe", lambda value: value, "cl.exe", command, environment, -1, -2
    ) == 23
    assert calls == [
        (command, {"executable": "cl.exe", "env": environment}),
        (command, {"executable": "cl.exe", "env": environment}),
        (command, {"executable": "cl.exe", "env": environment, "stdout": -1, "stderr": -2}),
    ]

    assert platform.spawnve(1, "other.exe", ["other.exe"], {}) == 99
    assert len(original_calls) == 1


def test_git_safe_directory_is_scoped_to_build_environment(tmp_path):
    from app.logic.engine_builder import _allow_git_repository_ownership

    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "some.setting"}
    _allow_git_repository_ownership(env, tmp_path)
    assert env["GIT_CONFIG_COUNT"] == "2"
    assert env["GIT_CONFIG_KEY_1"] == "safe.directory"
    assert env["GIT_CONFIG_VALUE_1"] == str(tmp_path.resolve()).replace("\\\\", "/")
