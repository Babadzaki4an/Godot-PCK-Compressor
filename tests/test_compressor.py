from pathlib import Path
from types import SimpleNamespace

from app.logic.compressor import Compressor


class StagedFailureCompressor(Compressor):
    COMPRESSION_FORMAT = "gzip"

    @classmethod
    def _change_js(cls, folder, filename):
        (Path(folder) / f"{filename}.js").write_text("patched", encoding="utf-8")
        return True

    @classmethod
    def _compress_file(cls, folder, filename, extension, level):
        return True, f"{extension} staged"

    @classmethod
    def _additional(cls, folder, filename):
        return False


class GzipOnlyCompressor(Compressor):
    COMPRESSION_FORMAT = "gzip"

    @classmethod
    def _change_js(cls, folder, filename):
        raise AssertionError("JS must not be changed before compression format validation")


def make_build(folder: Path, pck=b"raw-pck", wasm=b"raw-wasm"):
    (folder / "game.js").write_text("original-js", encoding="utf-8")
    (folder / "game.pck").write_bytes(pck)
    (folder / "game.wasm").write_bytes(wasm)
    (folder / "game.html").write_text("<html><head></head></html>", encoding="utf-8")


def test_html_validation_failure_does_not_change_any_build_file(tmp_path):
    make_build(tmp_path)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}

    result = StagedFailureCompressor.compress(str(tmp_path), "game", 9, 9, True)

    assert result[0] is False
    after = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    assert after == before
    assert not list(tmp_path.glob("*.backup"))


def test_other_compression_algorithm_is_rejected_before_patching(tmp_path):
    make_build(tmp_path, pck=b"\x28\xb5\x2f\xfd" + b"zstd-data")
    before_js = (tmp_path / "game.js").read_bytes()

    result = GzipOnlyCompressor.compress(str(tmp_path), "game", 9, 9, False)

    assert result[0] is False
    assert "zstd" in result[1].lower()
    assert (tmp_path / "game.js").read_bytes() == before_js


def test_backups_refresh_for_new_export_but_keep_uncompressed_original(tmp_path):
    original = tmp_path / "game.pck"
    backup = tmp_path / "game.pck.backup"
    original.write_bytes(b"first export")
    backup.write_bytes(b"old export")

    assert Compressor._create_backup(str(tmp_path), "game", [".pck"])
    assert backup.read_bytes() == b"first export"

    original.write_bytes(b"\x1f\x8b" + b"compressed")
    assert Compressor._create_backup(str(tmp_path), "game", [".pck"])
    assert backup.read_bytes() == b"first export"


def test_mid_commit_failure_restores_every_original_file(tmp_path, monkeypatch):
    import app.logic.compressor as compressor_module

    stage = tmp_path / "stage"
    stage.mkdir()
    first = tmp_path / "first.bin"
    second = tmp_path / "second.bin"
    first.write_bytes(b"old-first")
    second.write_bytes(b"old-second")
    staged_first = stage / "first.bin"
    staged_second = stage / "second.bin"
    staged_first.write_bytes(b"new-first")
    staged_second.write_bytes(b"new-second")

    real_replace = compressor_module.os.replace
    calls = {"count": 0}

    def fail_once(source, destination):
        calls["count"] += 1
        if calls["count"] == 2:
            raise OSError("simulated commit failure")
        return real_replace(source, destination)

    monkeypatch.setattr(compressor_module.os, "replace", fail_once)
    import pytest
    with pytest.raises(OSError, match="simulated commit failure"):
        Compressor._commit_outputs(tmp_path, stage, [staged_first, staged_second])

    assert first.read_bytes() == b"old-first"
    assert second.read_bytes() == b"old-second"

class BackupPreservingCompressor(Compressor):
    COMPRESSION_FORMAT = "gzip"

    @classmethod
    def _js_patch_changes(cls):
        return [SimpleNamespace(change="original-code", to="patched-code")]

    @classmethod
    def _change_js(cls, folder, filename):
        return True

    @classmethod
    def _compress_file(cls, folder, filename, extension, level):
        return True, extension + " unchanged"

    @classmethod
    def _additional(cls, folder, filename):
        return True


def test_repeated_compression_does_not_replace_original_js_backup(tmp_path):
    make_build(tmp_path)
    (tmp_path / "game.js").write_text("patched-code", encoding="utf-8")
    (tmp_path / "game.js.backup").write_text("original-code", encoding="utf-8")

    result = BackupPreservingCompressor.compress(str(tmp_path), "game", 9, 9, True)

    assert result[0] is True
    assert (tmp_path / "game.js.backup").read_text(encoding="utf-8") == "original-code"
