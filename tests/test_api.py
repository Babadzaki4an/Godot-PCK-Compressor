from types import SimpleNamespace


def test_windows_emcc_probe_uses_cmd_and_activated_environment(monkeypatch, tmp_path):
    from app.routes import api

    from types import SimpleNamespace
    monkeypatch.setattr(api, "os", SimpleNamespace(name="nt"))
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured.update(kwargs)
        return SimpleNamespace(returncode=0, stdout=b"emcc 7.0.5", stderr=b"")

    monkeypatch.setattr(api.CommandManager, "run", fake_run)
    activated_env = {"PATH": "C:/emsdk/upstream/bin", "EMSDK": "C:/emsdk"}
    result = api._run_emcc_version_probe(tmp_path, activated_env)

    assert result.returncode == 0
    assert captured["command"] == ["cmd.exe", "/d", "/s", "/c", "emcc --version"]
    assert captured["env"] is activated_env
    assert captured["cwd"] == str(tmp_path)
    assert captured["timeout"] == 30
