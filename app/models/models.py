from typing import Dict, List
from pydantic import BaseModel


class CheckProjectRequest(BaseModel):
    folder: str
    file: str = "index"

class Translation(BaseModel):
    lang: str = "en"

# ---------- Базовая модель с общими полями для сжатия----------
class BaseCompressRequest(BaseModel):
    """Общие поля для всех этапов сжатия"""
    folder: str
    filename: str = "index"
    

# ---------- Модель для эндпоинта /compress ----------
class CompressRequest(BaseCompressRequest):
    """Параметры сжатия (WASM, PCK, тип)"""
    compression_type: str = "zip"
    create_backup: bool = True
    wasm_level: int = 9
    pck_level: int = 9

# ---------- Модель для эндпоинта /platform ----------
class PlatformRequest(BaseCompressRequest):
    """Добавление SDK конкретной платформы"""
    platform: str

# ---------- Модель для эндпоинта /zippack ----------
class ZippackRequest(BaseCompressRequest):
    """Упаковка в ZIP (без дополнительных параметров)"""
    exclude_extensions: List[str] = []

# ---------- Модель для эндпоинта /build ----------

class CustomPyCreate(BaseCompressRequest):
    """Параметры для создания custom.py файла"""
    params: Dict[str, str] = {}

class EngineBuildRequest(BaseModel):
    """Параметры сборки WebAssembly-шаблона Godot."""
    source_path: str
    emsdk_path: str
    target: str = "template_release"
    engine_version: str = "4.11.1"
    jobs: int = 4
    threads: bool = False
    keep_going: bool = False
    explain_build: bool = False
    build_profile_name: str = ""
    profile_dir: str = ""
    custom_script_name: str = ""
    custom_dir: str = ""
    wasm_opt_path: str = ""
    apply_wasm_opt: bool = False
    wasm_opt_level: str = "-Oz"
    wasm_opt_flags: List[str] = [
        "--converge",
        "--enable-exception-handling",
        "--enable-nontrapping-float-to-int",
        "--enable-bulk-memory-opt",
        "--strip-debug",
        "--strip-dwarf",
        "--strip-producers",
        "--remove-unused-module-elements",
        "--duplicate-function-elimination",
        "--memory-packing",
        "--enable-simd",
    ]
