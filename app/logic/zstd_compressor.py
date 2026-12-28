import zstandard

from app.resources import ResourceManager
from .compressor import Compressor


class ZstdCompressor(Compressor):
    """Сжатие файлов Godot алгоритмом ZStandard."""

    COMPRESSION_FORMAT = "zstd"
    ZSTD_MAGIC = b"\x28\xb5\x2f\xfd"

    @classmethod
    def _decoder_names(cls):
        return [ResourceManager.get_zstd_decoder_name()]

    @classmethod
    def _decoder_path(cls):
        return ResourceManager.get_zstd_decoder_path()

    @classmethod
    def _js_patch_changes(cls):
        return ResourceManager.get_zstd_js_changes()

    @classmethod
    def _compress_stream(cls, source, target, level):
        compressor = zstandard.ZstdCompressor(level=level).compressobj()
        while chunk := source.read(cls.CHUNK_SIZE):
            target.write(compressor.compress(chunk))
        target.write(compressor.flush())

    @classmethod
    def _is_compressed(cls, filepath: str) -> bool:
        with open(filepath, "rb") as file:
            return file.read(4) == cls.ZSTD_MAGIC
