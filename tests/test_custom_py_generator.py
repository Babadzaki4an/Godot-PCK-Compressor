from pathlib import Path

from app.logic.custom_py_generator import CustomPyGenerator


def test_generate_uses_repr_and_round_trips_string_params(tmp_path):
    result = CustomPyGenerator.generate(str(tmp_path), {"name": "A \"quoted\" value", "enabled": "yes"})
    assert result["ok"] is True
    source = (tmp_path / "custom.py").read_text(encoding="utf-8")
    assert 'name=\'A "quoted" value\'' in source
    loaded = CustomPyGenerator.get_custompy_file(str(tmp_path), "custom.py")
    assert loaded.params == {"name": 'A "quoted" value', "enabled": "yes"}


def test_generate_rejects_invalid_and_keyword_identifiers(tmp_path):
    for name in ("bad-name", "class", "with space", "1value"):
        result = CustomPyGenerator.generate(str(tmp_path), {name: "value"})
        assert result["ok"] is False
        assert not (tmp_path / "custom.py").exists()


def test_get_custompy_file_does_not_execute_source(tmp_path):
    marker = tmp_path / "executed.txt"
    (tmp_path / "custom.py").write_text(
        "value = 'safe'\n__import__('pathlib').Path(" + repr(str(marker)) + ").write_text('bad')\n",
        encoding="utf-8",
    )
    loaded = CustomPyGenerator.get_custompy_file(str(tmp_path), "custom.py")
    assert loaded.params == {"value": "safe"}
    assert not marker.exists()
