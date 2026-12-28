from app.logic.emsdk_environment import merge_path


def test_windows_path_merge_is_case_insensitive(monkeypatch, tmp_path):
    monkeypatch.setattr("app.logic.emsdk_environment.os.name", "nt")
    env = {"Path": "C:/Windows/System32"}
    merge_path(env, tmp_path)
    assert "Path" in env
    assert "PATH" not in env
    assert env["Path"].startswith(str(tmp_path))
    assert env["Path"].endswith("C:/Windows/System32")
