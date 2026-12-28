import asyncio
from types import SimpleNamespace

from app.logic.platform_sdk import PlatformSdkInjector
from app.routes.preview import PreviewRouter


def route_endpoint(router, path):
    return next(route.endpoint for route in router.routes if getattr(route, "path", None) == path)


def test_switching_platform_removes_previous_owned_sdk_block(tmp_path):
    html = tmp_path / "index.html"
    html.write_text("<html><head></head><body></body></html>", encoding="utf-8")

    assert PlatformSdkInjector.inject_sdk("Poki", str(tmp_path), "index")
    first = html.read_text(encoding="utf-8")
    assert "poki-sdk.js" in first

    assert PlatformSdkInjector.inject_sdk("CrazyGames", str(tmp_path), "index")
    switched = html.read_text(encoding="utf-8")
    assert "crazygames-sdk-v3.js" in switched
    assert "poki-sdk.js" not in switched
    assert switched.count(PlatformSdkInjector.START_MARKER) == 1

    assert PlatformSdkInjector.inject_sdk("None", str(tmp_path), "index")
    cleaned = html.read_text(encoding="utf-8")
    assert "crazygames-sdk-v3.js" not in cleaned
    assert PlatformSdkInjector.START_MARKER not in cleaned


def test_preview_rejects_parent_traversal_after_resolving_paths(tmp_path):
    root = tmp_path / "build"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("secret", encoding="utf-8")
    (root / "index.html").write_text("<html></html>", encoding="utf-8")

    router = PreviewRouter(prefix="/preview")
    start = route_endpoint(router, "/preview/start")
    serve = route_endpoint(router, "/preview/serve/{token}/{file_path:path}")

    redirect = asyncio.run(start(path=str(root / "index.html")))
    token = redirect.headers["location"].split("/")[3]
    response = asyncio.run(serve(token=token, file_path="../secret.txt"))

    assert response.status_code == 400


def test_preview_rejects_symlink_escape_when_supported(tmp_path):
    root = tmp_path / "build"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret", encoding="utf-8")
    (root / "index.html").write_text("<html></html>", encoding="utf-8")
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        import pytest
        pytest.skip("Directory symlinks are unavailable on this runner")

    router = PreviewRouter(prefix="/preview")
    start = route_endpoint(router, "/preview/start")
    serve = route_endpoint(router, "/preview/serve/{token}/{file_path:path}")
    redirect = asyncio.run(start(path=str(root / "index.html")))
    token = redirect.headers["location"].split("/")[3]
    response = asyncio.run(serve(token=token, file_path="linked/secret.txt"))

    assert response.status_code == 400
