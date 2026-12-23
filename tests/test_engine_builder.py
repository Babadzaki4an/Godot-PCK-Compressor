import os
import subprocess
from types import SimpleNamespace

from app.logic.engine_builder import _configure_scons_windows_spawn


def test_scons_windows_spawn_uses_hidden_inheritable_console(monkeypatch):
    monkeypatch.setattr("app.logic.engine_builder.os.name", "nt")
    monkeypatch.setattr(subprocess, "CREATE_NEW_CONSOLE", 0x10, raising=False)
    monkeypatch.setattr(subprocess, "STARTF_USESHOWWINDOW", 0x01, raising=False)
    monkeypatch.setattr(subprocess, "SW_HIDE", 0, raising=False)
    startup = SimpleNamespace(dwFlags=0, wShowWindow=1)
    monkeypatch.setattr(subprocess, "STARTUPINFO", lambda: startup, raising=False)

    calls = {}

    class FakeProcess:
        def wait(self):
            return 23

    def fake_popen(args, **kwargs):
        calls["args"] = args
        calls.update(kwargs)
        return FakeProcess()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    original_calls = []
    platform = SimpleNamespace(
        spawnve=lambda *args: original_calls.append(args) or 99
    )

    assert _configure_scons_windows_spawn(platform) is True
    assert platform.spawnve(os.P_WAIT, "cmd.exe", ["cmd.exe", "/C", "cl.exe"], {"PATH": "x"}) == 23
    assert calls["creationflags"] == 0x10
    assert calls["startupinfo"].dwFlags & 0x01
    assert calls["startupinfo"].wShowWindow == 0
    assert calls["executable"] == "cmd.exe"

    assert platform.spawnve(1, "other.exe", ["other.exe"], {}) == 99
    assert len(original_calls) == 1
