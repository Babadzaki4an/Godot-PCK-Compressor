import brotli

from app.resources import ResourceManager
from .compressor import Compressor


class BrotliCompressor(Compressor):
    """Сжатие файлов Godot алгоритмом Brotli."""

    COMPRESSION_FORMAT = "brotli"

    @classmethod
    def _decoder_names(cls):
        return [ResourceManager.get_brotli_decoder_name()]

    @classmethod
    def _decoder_path(cls):
        return ResourceManager.get_brotli_decoder_path()

    @classmethod
    def _js_patch_changes(cls):
        return ResourceManager.get_brotli_js_changes()

    @classmethod
    def _compress_stream(cls, source, target, level):
        compressor = brotli.Compressor(quality=level)
        while chunk := source.read(cls.CHUNK_SIZE):
            target.write(compressor.process(chunk))
        target.write(compressor.finish())

    @classmethod
    def _is_compressed(cls, filepath: str) -> bool:
        with open(filepath, "rb") as file:
            try:
                decoder = brotli.Decompressor()
                checked = 0
                while chunk := file.read(cls.CHUNK_SIZE):
                    decoder.process(chunk)
                    checked += len(chunk)
                    if checked >= 4 * 1024 * 1024 or decoder.is_finished():
                        return True
                return decoder.is_finished()
            except Exception:
                return False
