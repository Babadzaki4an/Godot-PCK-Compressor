import asyncio
from types import SimpleNamespace

from app.routes.compress import CompressRouter


def endpoint(router, path):
    return next(route.endpoint for route in router.routes if getattr(route, "path", None) == path)


def test_zippack_propagates_zip_creation_failure(monkeypatch, tmp_path):
    from app.routes import compress as compress_module

    monkeypatch.setattr(
        compress_module.ZipPacker,
        "create_zip",
        lambda *args: (False, "simulated zip failure"),
    )
    monkeypatch.setattr(
        compress_module,
        "run_in_threadpool",
        lambda function, *args, **kwargs: _immediate(function, *args, **kwargs),
    )
    router = CompressRouter(prefix="/compress")
    handler = endpoint(router, "/compress/zippack")
    request = SimpleNamespace(folder=str(tmp_path), filename="index", exclude_extensions=[])

    result = asyncio.run(handler(request))

    assert result["success"] is False
    assert "simulated zip failure" in result["message_extra"]


async def _immediate(function, *args, **kwargs):
    return function(*args, **kwargs)


def test_compression_runs_in_worker_pool_and_rejects_parallel_same_folder(monkeypatch, tmp_path):
    import asyncio
    from app.routes import compress as compress_module

    entered = asyncio.Event()
    release = asyncio.Event()
    calls = []

    class FakeCompressor:
        @staticmethod
        def compress(**kwargs):
            calls.append(kwargs)
            return True, "wasm ok", "pck ok"

    async def fake_worker_pool(function, *args, **kwargs):
        assert function == FakeCompressor.compress
        entered.set()
        await release.wait()
        return True, "wasm ok", "pck ok"

    router = CompressRouter(prefix="/compress")
    monkeypatch.setattr(router, "_select_compressor", lambda kind: FakeCompressor)
    monkeypatch.setattr(compress_module, "run_in_threadpool", fake_worker_pool)
    handler = endpoint(router, "/compress/compress")
    request = SimpleNamespace(
        folder=str(tmp_path), filename="index", compression_type="gzip",
        pck_level=9, wasm_level=9, create_backup=True,
    )

    async def scenario():
        first = asyncio.create_task(handler(request))
        await entered.wait()
        second = await handler(request)
        release.set()
        first_result = await first
        return first_result, second

    first_result, second_result = asyncio.run(scenario())

    assert first_result["success"] is True
    assert second_result["success"] is False
    assert "already running" in second_result["message_extra"]
    assert len(calls) == 1
