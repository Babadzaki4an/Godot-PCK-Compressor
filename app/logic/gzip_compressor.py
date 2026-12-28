import gzip
import shutil

from app.resources import ResourceManager
from .compressor import Compressor


class GzipCompressor(Compressor):
    COMPRESSION_FORMAT = "gzip"

    @classmethod
    def _decoder_names(cls):
        return [ResourceManager.get_pako_name()]

    @classmethod
    def _decoder_path(cls):
        return ResourceManager.get_pako_path()

    @classmethod
    def _js_patch_changes(cls):
        return ResourceManager.get_gzip_js_changes()

    @classmethod
    def _compress_stream(cls, source, target, level):
        with gzip.GzipFile(filename="", mode="wb", fileobj=target, compresslevel=level) as output:
            shutil.copyfileobj(source, output, length=cls.CHUNK_SIZE)

    @classmethod
    def _is_compressed(cls, filepath: str) -> bool:
        with open(filepath, "rb") as file:
            return file.read(2) == b"\x1f\x8b"
