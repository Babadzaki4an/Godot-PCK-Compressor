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

    assert _configure_scons_windows_spawn(platform) is True
    assert platform.spawnve(
        os.P_WAIT, "cl.exe", ["cl.exe", "/c", "file.cpp"], {"PATH": "x"}
    ) == 23
    assert calls == [
        (["cl.exe", "/c", "file.cpp"], {"executable": "cl.exe", "env": {"PATH": "x"}})
    ]

    assert platform.spawnve(1, "other.exe", ["other.exe"], {}) == 99
    assert len(original_calls) == 1
