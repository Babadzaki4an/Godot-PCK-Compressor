import os
import re
import shutil
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.resources import ChangeResource
from app.utils.string_operations import find_spans_ignoring_whitespace


class Compressor:
    COMPRESSION_FORMAT = None
    CHUNK_SIZE = 1024 * 1024

    @classmethod
    def compress(cls, folder: str, filename: str, pck_compress_level: int,
                 wasm_compress_level: int, create_backups: bool) -> tuple[bool, str, str]:
        """Prepare every output in a staging directory and commit as one transaction."""
        root = Path(folder).resolve()
        required = [root / f"{filename}{suffix}" for suffix in (".js", ".pck", ".wasm", ".html")]
        missing = [path.name for path in required if not path.is_file()]
        if missing:
            message = "Required build files are missing: " + ", ".join(missing)
            return False, message, message

        with tempfile.TemporaryDirectory(prefix=".autopck-stage-", dir=root) as temp:
            stage = Path(temp)
            for source in required:
                shutil.copy2(source, stage / source.name)

            staged_pck = stage / f"{filename}.pck"
            staged_wasm = stage / f"{filename}.wasm"
            detected_formats = {
                ".pck": cls._detect_compression_format(staged_pck),
                ".wasm": cls._detect_compression_format(staged_wasm),
            }
            for suffix, detected in detected_formats.items():
                if detected and detected != cls.COMPRESSION_FORMAT:
                    message = (
                        f"{suffix} is already compressed with {detected}; "
                        f"it cannot be recompressed as {cls.COMPRESSION_FORMAT}."
                    )
                    return False, message, message

            if not cls._change_js(str(stage), filename):
                message = "JavaScript patch validation failed; no build files were changed."
                return False, message, message

            if not cls._additional(str(stage), filename):
                message = "HTML/decoder validation failed; no build files were changed."
                return False, message, message

            with ThreadPoolExecutor(max_workers=2) as executor:
                pck_future = executor.submit(
                    cls._compress_file, str(stage), filename, ".pck", pck_compress_level
                )
                wasm_future = executor.submit(
                    cls._compress_file, str(stage), filename, ".wasm", wasm_compress_level
                )
                pck_ok, pck_message = pck_future.result()
                wasm_ok, wasm_message = wasm_future.result()

            if not pck_ok:
                return False, pck_message, pck_message
            if not wasm_ok:
                return False, wasm_message, pck_message

            staged_outputs = [
                stage / f"{filename}.js",
                stage / f"{filename}.pck",
                stage / f"{filename}.wasm",
                stage / f"{filename}.html",
            ]
            decoder_names = cls._decoder_names()
            staged_outputs.extend(stage / name for name in decoder_names if (stage / name).is_file())

            if create_backups:
                for suffix in (".pck", ".wasm", ".js"):
                    original = root / f"{filename}{suffix}"
                    backup = root / f"{filename}{suffix}.backup"
                    detected = (
                        detected_formats[suffix]
                        if suffix in detected_formats
                        else cls._detect_compression_format(original)
                    )
                    if detected is not None:
                        continue
                    if suffix == ".js" and backup.exists() and cls._is_js_patched(original):
                        continue
                    shutil.copy2(original, stage / f"{filename}{suffix}.backup")
                    staged_outputs.append(stage / f"{filename}{suffix}.backup")

            try:
                cls._commit_outputs(root, stage, staged_outputs)
            except OSError as exc:
                message = f"Could not commit compressed build; original files were restored: {exc}"
                return False, message, pck_message

        return True, wasm_message, pck_message

    @classmethod
    def _decoder_names(cls) -> list[str]:
        return []

    @classmethod
    def _decoder_name(cls) -> str:
        names = cls._decoder_names()
        return names[0] if names else ""

    @classmethod
    def _decoder_path(cls) -> str:
        raise NotImplementedError

    @classmethod
    def _js_patch_changes(cls) -> list[ChangeResource]:
        return []

    @classmethod
    def _is_js_patched(cls, filepath: Path) -> bool:
        try:
            content = filepath.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return False
        changes = cls._js_patch_changes()
        return bool(changes) and all(
            len(find_spans_ignoring_whitespace(content, change.to)) == 1
            for change in changes
        )

    @classmethod
    def _commit_outputs(cls, root: Path, stage: Path, outputs: list[Path]) -> None:
        rollback = stage / ".rollback"
        rollback.mkdir()
        committed: list[tuple[Path, Path | None]] = []
        try:
            for staged in outputs:
                destination = root / staged.name
                previous = None
                if destination.exists():
                    previous = rollback / staged.name
                    shutil.copy2(destination, previous)
                committed.append((destination, previous))
                os.replace(staged, destination)
        except OSError:
            for destination, previous in reversed(committed):
                if previous is None:
                    destination.unlink(missing_ok=True)
                else:
                    os.replace(previous, destination)
            raise

    @classmethod
    def _additional(cls, folder: str, filename: str) -> bool:
        try:
            name = cls._decoder_name()
            if not name:
                return True
            shutil.copy2(cls._decoder_path(), os.path.join(folder, name))
            html_path = os.path.join(folder, f"{filename}.html")
            with open(html_path, "r", encoding="utf-8") as file:
                content = file.read()
            pattern = rf'<script\s+src=["\']{re.escape(filename)}\.js["\']\s*></script>'
            match = re.search(pattern, content)
            if not match:
                return False
            tag = f'<script src="{name}"></script>\n'
            if tag not in content:
                content = content[:match.start()] + tag + content[match.start():]
                with open(html_path, "w", encoding="utf-8") as file:
                    file.write(content)
            return True
        except (OSError, UnicodeError):
            return False

    @classmethod
    def _change_js(cls, folder: str, filename: str) -> bool:
        js_file = os.path.join(folder, f"{filename}.js")
        return cls._do_change_js(js_file, cls._js_patch_changes())

    @classmethod
    def _compress_file(cls, folder: str, filename: str, extention: str,
                       compress_level: int) -> tuple[bool, str]:
        path = os.path.join(folder, f"{filename}{cls._check_extention(extention)}")
        temp = path + ".tmp"
        try:
            orig = os.path.getsize(path)
            if cls._is_compressed(path):
                return True, f"{extention} уже сжат {cls._fmt(orig)}"

            with open(path, "rb") as source, open(temp, "wb") as target:
                cls._compress_stream(source, target, compress_level)
            new = os.path.getsize(temp)
            os.replace(temp, path)
            return True, cls._calculate_diff(orig, new, extention)
        except Exception as exc:
            if os.path.exists(temp):
                os.remove(temp)
            return False, f"Ошибка: {exc}"

    @classmethod
    def _compress_stream(cls, source, target, level: int) -> None:
        raise NotImplementedError

    @classmethod
    def _create_backup(cls, folder: str, filename: str, extentions: list[str]) -> bool:
        for extention in extentions:
            extention = cls._check_extention(extention)
            full_path = Path(folder) / f"{filename}{extention}"
            backup_path = Path(str(full_path) + ".backup")
            if not full_path.is_file() or cls._detect_compression_format(full_path):
                continue
            shutil.copy2(full_path, backup_path)
        return True

    @classmethod
    def _check_extention(cls, extention: str) -> str:
        return extention if extention.startswith(".") else f".{extention}"

    @classmethod
    def _fmt(cls, size):
        if size >= 1024*1024: return f"{size/(1024*1024):.2f} MB"
        if size >= 1024: return f"{size/1024:.2f} KB"
        return f"{size} B"

    @classmethod
    def _calculate_diff(cls, orig: float, new: float, extention: str) -> str:
        diff = orig - new
        ratio = (1 - new/orig)*100 if orig else 0
        diff_s = f"{diff/(1024*1024):.2f} MB" if diff > 1024*1024 else f"{diff/1024:.1f} KB" if diff > 1024 else f"{diff} B"
        return f"{extention}: {cls._fmt(orig)} → {cls._fmt(new)} (-{diff_s}, {ratio:.1f}%)"

    @classmethod
    def _do_change_js(cls, js_file: str, changes: list[ChangeResource]) -> bool:
        """Apply every patch in memory; write only after all patches validate."""
        try:
            with open(js_file, "r", encoding="utf-8") as file:
                content = file.read()
        except (OSError, UnicodeError):
            return False

        changed = False
        for change in changes:
            if len(find_spans_ignoring_whitespace(content, change.to)) == 1:
                continue
            old_matches = find_spans_ignoring_whitespace(content, change.change)
            if len(old_matches) == 1:
                start, end = old_matches[0]
                content = content[:start] + change.to + content[end:]
                changed = True
            elif len(old_matches) > 1:
                return False
            elif len(find_spans_ignoring_whitespace(content, change.to)) != 1:
                return False

        if not changed:
            return True

        try:
            with open(js_file, "w", encoding="utf-8", newline="") as file:
                file.write(content)
        except OSError:
            return False
        return True

    @classmethod
    def _detect_compression_format(cls, filepath: Path) -> str | None:
        if not filepath.is_file():
            return None
        with filepath.open("rb") as stream:
            header = stream.read(4)
            if header.startswith(b"\x1f\x8b"):
                return "gzip"
            if header == b"\x28\xb5\x2f\xfd":
                return "zstd"
        try:
            import brotli
            decoder = brotli.Decompressor()
            with filepath.open("rb") as stream:
                saw_data = False
                while chunk := stream.read(1024 * 1024):
                    saw_data = True
                    decoder.process(chunk)
                if saw_data and decoder.is_finished():
                    return "brotli"
        except Exception:
            pass
        return None

    @classmethod
    def _is_compressed(cls, filepath: str) -> bool:
        return False
