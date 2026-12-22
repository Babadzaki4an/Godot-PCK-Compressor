# app/routes/build.py
from pathlib import Path
import re
from fastapi import HTTPException, Query
from .router_base import BaseRouter
from app.logic import CustomPyGenerator
from app.logic.engine_builder import EngineBuilder
from app.models import CustomPyCreate, EngineBuildRequest


class BuildRouter(BaseRouter):
    def register_routes(self):
        @self.get("/engine-version")
        async def engine_version(path: str = Query(..., description="Путь к исходникам Godot")):
            version_file = Path(path).expanduser() / "version.py"
            if not version_file.is_file():
                return {"ok": False, "version": None}
            source = version_file.read_text(encoding="utf-8")
            parts = []
            for name in ("major", "minor", "patch"):
                match = re.search(rf"^\s*{name}\s*=\s*(\d+)", source, re.MULTILINE)
                if not match:
                    return {"ok": False, "version": None}
                parts.append(match.group(1))
            return {"ok": True, "version": ".".join(parts)}

        @self.get("/list-files")
        async def list_files(path: str = Query(..., description="Путь к папке")):
            return CustomPyGenerator.list_py_files(path)

        @self.get("/list-build-profiles")
        async def list_build_profiles(path: str = Query(..., description="Путь к папке")):
            folder = Path(path).expanduser()
            if not folder.is_dir():
                return {"ok": False, "files": []}
            files = sorted(
                entry.name for entry in folder.iterdir()
                if entry.is_file() and entry.suffix.lower() in (".build", ".gdbuild")
            )
            return {"ok": True, "files": files}

        @self.get("/get-custom-py/{file:path}")
        async def get_file(file: str, path: str = Query(..., description="Путь к папке")):
            return CustomPyGenerator.get_custompy_file(path, file)

        @self.post("/generate-custom-py")
        async def generate_custom_py(request: CustomPyCreate):
            return CustomPyGenerator.generate(request.folder, request.params, request.filename)

        @self.post("/run-build")
        async def run_build(request: EngineBuildRequest):
            try:
                return EngineBuilder.start(
                    source_path=request.source_path,
                    emsdk_path=request.emsdk_path,
                    target=request.target,
                    jobs=request.jobs,
                    threads=request.threads,
                    keep_going=request.keep_going,
                    explain_build=request.explain_build,
                    build_profile_name=request.build_profile_name,
                    profile_dir=request.profile_dir,
                    custom_script_name=request.custom_script_name,
                    custom_dir=request.custom_dir,
                    wasm_opt_path=request.wasm_opt_path,
                    apply_wasm_opt=request.apply_wasm_opt,
                    wasm_opt_level=request.wasm_opt_level,
                    wasm_opt_flags=request.wasm_opt_flags,
                )
            except RuntimeError as exc:
                message = str(exc)
                status_code = 409 if message == "build_already_running" else 400
                raise HTTPException(status_code=status_code, detail=message)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

        @self.get("/status/{job_id}")
        async def build_status(job_id: str, offset: int = Query(0, ge=0)):
            result = EngineBuilder.status(job_id, offset)
            if result is None:
                raise HTTPException(status_code=404, detail="build_job_not_found")
            return result

        @self.post("/stop-build/{job_id}")
        async def stop_build(job_id: str):
            result = EngineBuilder.stop(job_id)
            if result is None:
                raise HTTPException(status_code=404, detail="build_job_not_found")
            return result
