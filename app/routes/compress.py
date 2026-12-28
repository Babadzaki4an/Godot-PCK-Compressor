# Compression routes run blocking file operations in Starlette's worker pool.
import os
import threading
from pathlib import Path

from starlette.concurrency import run_in_threadpool

from .router_base import BaseRouter
from app.models import PlatformRequest, CompressRequest, ZippackRequest
from app.logic import (
    ZipPacker, Compressor, GzipCompressor, BrotliCompressor,
    ZstdCompressor, NoCompressor, PlatformSdkInjector,
)


class CompressRouter(BaseRouter):
    _folder_locks: dict[str, threading.Lock] = {}
    _folder_locks_guard = threading.Lock()

    @classmethod
    def _folder_lock(cls, folder: str) -> threading.Lock:
        key = os.path.normcase(str(Path(folder).expanduser().resolve()))
        with cls._folder_locks_guard:
            return cls._folder_locks.setdefault(key, threading.Lock())

    def __init__(self, prefix: str = "/"):
        super().__init__(prefix=prefix)

        @self.post("/compress")
        async def compress(request: CompressRequest):
            compressor: Compressor = self._select_compressor(request.compression_type)
            folder_lock = self._folder_lock(request.folder)
            if not folder_lock.acquire(blocking=False):
                return {
                    "success": False,
                    "message": "api_compress_error",
                    "message_extra": "Compression is already running for this folder.",
                }
            try:
                result, wasm_msg, pck_msg = await run_in_threadpool(
                    compressor.compress,
                    folder=request.folder,
                    filename=request.filename,
                    pck_compress_level=request.pck_level,
                    wasm_compress_level=request.wasm_level,
                    create_backups=request.create_backup,
                )
                return {
                    "success": result,
                    "message": "api_compress_done" if result else "api_compress_error",
                    "message_extra": f"{wasm_msg} {pck_msg}".strip(),
                }
            except Exception as exc:
                return {"success": False, "message": "api_error", "message_extra": str(exc)}
            finally:
                folder_lock.release()

        @self.post("/platform")
        async def platform(request: PlatformRequest):
            try:
                result = await run_in_threadpool(
                    PlatformSdkInjector.inject_sdk, request.platform, request.folder, request.filename
                )
            except Exception as exc:
                return {"success": False, "message": "api_sdk_failed", "message_extra": str(exc)}
            if result:
                return {"success": True, "message": "api_sdk_added", "message_extra": request.platform}
            return {"success": False, "message": "api_sdk_failed", "message_extra": request.platform}

        @self.post("/zippack")
        async def zippack(request: ZippackRequest):
            try:
                success, message = await run_in_threadpool(
                    ZipPacker.create_zip, request.folder, request.filename, request.exclude_extensions
                )
                return {
                    "success": bool(success),
                    "message": "api_zipped" if success else "api_zip_error",
                    "message_extra": message,
                }
            except Exception as exc:
                return {"success": False, "message": "api_zip_error", "message_extra": str(exc)}

    def _select_compressor(self, compression_type: str):
        match compression_type:
            case "gzip":
                return GzipCompressor
            case "brotli":
                return BrotliCompressor
            case "zstd":
                return ZstdCompressor
            case "none":
                return NoCompressor
            case _:
                return Compressor
