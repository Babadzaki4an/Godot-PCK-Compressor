# app/routes/api.py
from app.utils import DialogHelper, Translator
from .router_base import BaseRouter
from app.models import CheckProjectRequest, Translation
from app.resources import ResourceManager
from app.logic.tool_installer import ToolInstaller, add_scons_packages_to_env
from app.utils.process_output import decode_process_output
import os
import sys
import subprocess
import re
import ast
from pathlib import Path
from fastapi import HTTPException, Body


EMSCRIPTEN_MIN_VERSION = (6, 0, 1)


def _emscripten_version(output: str):
    match = re.search(r"\bemcc .*?\b(\d+\.\d+\.\d+)\b", output, re.IGNORECASE)
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def _decode_process_output(data: bytes) -> str:
    return decode_process_output(data)



class ApiRouter(BaseRouter):
    def __init__(self, prefix: str = "/api"):
        super().__init__(prefix=prefix)

    def register_routes(self):
        @self.get("/select-folder")
        async def select_folder():
            folder_path = DialogHelper.select_folder(title="Выберите папку с билдом Godot")
            return {"path": folder_path or ""}

        @self.get("/select-file")
        async def select_file(filter: str = "*.*"):
            filetypes = [("All files", "*.*")]
            if filter == "exe":
                filetypes = [("Executable", "*.exe"), ("All files", "*.*")]
            elif filter == "html":
                filetypes = [("HTML files", "*.html"), ("All files", "*.*")]
            file_path = DialogHelper.select_file(title="Выберите файл", filetypes=filetypes)
            return {"path": file_path or ""}

        @self.post("/check-project")
        async def check_project(request: CheckProjectRequest):
            folder = request.folder
            html_name = request.file
            if not folder or not os.path.isdir(folder):
                raise HTTPException(status_code=400, detail="api_folder_not_exist")

            expected = {
                "js": f"{html_name}.js",
                "wasm": f"{html_name}.wasm",
                "pck": f"{html_name}.pck",
                "html": f"{html_name}.html"
            }
            result = {}
            all_exist = True
            missing = []
            for key, filename in expected.items():
                filepath = os.path.join(folder, filename)
                exists = os.path.isfile(filepath)
                result[key] = {"exists": exists, "name": filename}
                if not exists:
                    all_exist = False
                    missing.append(filename)

            message_key = "api_files_ok" if all_exist else "api_files_missing"
            message_extra = "" if all_exist else ", ".join(missing)
            return {"valid": all_exist, "files": result, "message": message_key, "message_extra": message_extra}

        @self.get("/default-extensions")
        async def get_default_extensions():
            return {
                "extensions": [".backup", ".tmp", ".gz", ".img", ".import", ".old", ".png"]
            }

        @self.get("/platforms")
        async def get_default_extensions():
            return {
                "platforms": ResourceManager.get_plarform_names()
            }

        @self.get("/build-params")
        async def get_build_params():
            params = ResourceManager.get_build_params()
            return {
                "params": [
                    {"name": p.name, "values": p.values, "description": p.description}
                    for p in params
                ]
            }

        @self.get("/open-folder/{path:path}")
        async def open_folder(path: str = None):
            if not path:
                return {"ok": False, "error": "api_path_not_passed"}

            if not os.path.exists(path):
                return {"ok": False, "error": f"api_path_not_exist: {path}"}

            try:
                opened = DialogHelper.open_in_explorer(path)
                if opened:
                    return {"ok": True}
                return {"ok": False, "error": "open folder failed"}
            except Exception as e:
                return {"ok": False, "error": str(e)}



        @self.post("/check-build-tools")
        async def check_build_tools(payload: dict = Body(default={})):
            source_value = str(payload.get("source_path") or "").strip()
            emsdk_value = str(payload.get("emsdk_path") or "").strip()
            source = Path(source_value).expanduser() if source_value else None
            emsdk = Path(emsdk_value).expanduser() if emsdk_value else None
            wasm_opt_value = str(payload.get("wasm_opt_path") or "").strip()
            result = {
                "python": {"ok": sys.version_info >= (3, 10), "version": sys.version.split()[0], "path": sys.executable},
                "scons": {"ok": False, "version": "", "path": sys.executable},
                "godot": {"ok": False, "version": "", "path": str(source) if source else ""},
                "emsdk": {"ok": False, "version": "", "path": str(emsdk) if emsdk else ""},
                "wasm_opt": {"ok": False, "version": "", "path": ""},
            }
            try:
                # Match the exact interpreter/module command used by the build.
                scons_env = os.environ.copy()
                for variable in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONUSERBASE"):
                    scons_env.pop(variable, None)
                scons_env["PYTHONIOENCODING"] = "utf-8"
                scons_env["PYTHONUTF8"] = "1"
                add_scons_packages_to_env(scons_env)
                from app.logic.tool_installer import get_scons_packages_dir
                scons_package_dir = get_scons_packages_dir()
                probe_code = (
                    "import sys; sys.path.insert(0, %r); "
                    "import SCons; from SCons.Script import main; print(SCons.__version__)"
                ) % str(scons_package_dir)
                probe = subprocess.run(
                    [sys.executable, "-c", probe_code],
                    cwd=str(source) if source and source.is_dir() else None,
                    capture_output=True, text=False, timeout=30,
                    env=scons_env
                )
                probe_output = decode_process_output((probe.stdout or b"") + (probe.stderr or b"")).strip()
                # "No module named SCons" itself contains the word "SCons";
                # never treat that diagnostic as a successful version response.
                missing_scons = (
                    "no module named scons" in probe_output.lower()
                    or "modulenotfounderror" in probe_output.lower()
                    or "no module named 'scons'" in probe_output.lower()
                )
                version_lines = [line.strip() for line in probe_output.splitlines() if line.strip()]
                if probe.returncode == 0 and not missing_scons and version_lines:
                    result["scons"].update(ok=True, version=f"SCons {version_lines[0]}")
                else:
                    result["scons"]["ok"] = False
                    result["scons"]["error"] = (
                        probe_output[-1200:] if probe_output
                        else f"SCons check exited with code {probe.returncode}."
                    )
            except Exception as exc:
                result["scons"]["ok"] = False
                result["scons"]["error"] = f"{type(exc).__name__}: {exc}"

            result["python"]["ok"] = sys.version_info >= (3, 10)
            result["python"]["version"] = f"Python {sys.version.split()[0]}"
            if not result["python"]["ok"]:
                result["python"]["error"] = "Python 3.10 or newer is required."

            if source and source.is_dir() and (source / ".git").exists() and (source / "SConstruct").is_file():
                git_probe = subprocess.run(["git", "-C", str(source), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=False, timeout=15)
                git_version = subprocess.run(["git", "-C", str(source), "describe", "--tags", "--always"], capture_output=True, text=False, timeout=15)
                git_remote = subprocess.run(["git", "-C", str(source), "remote", "get-url", "origin"], capture_output=True, text=False, timeout=15)
                remote_value = _decode_process_output(git_remote.stdout).strip().lower().removesuffix(".git").rstrip("/") if git_remote.returncode == 0 else ""
                official_remote = remote_value in ("https://github.com/godotengine/godot", "git@github.com:godotengine/godot")
                if git_probe.returncode == 0 and git_version.returncode == 0 and official_remote:
                    branch_name = _decode_process_output(git_probe.stdout).strip()
                    tag_name = _decode_process_output(git_version.stdout).strip()
                    result["godot"].update(ok=True, version=f"{tag_name} ({branch_name})")
                else:
                    result["godot"]["error"] = "Folder must be a Git clone of the official godotengine/godot repository and contain SConstruct."
            elif source and source.is_dir():
                result["godot"]["error"] = "Godot sources must be cloned from Git and contain .git and SConstruct."

            env_name = "emsdk_env.bat" if os.name == "nt" else "emsdk_env.sh"
            env_script = None
            if emsdk and emsdk.is_dir():
                # Accept the SDK root or a common nested emscripten directory.
                env_candidates = [emsdk / env_name, emsdk / "emscripten" / env_name]
                env_script = next((candidate for candidate in env_candidates if candidate.is_file()), None)
            emsdk_layout_error = ""
            if env_script is not None:
                sdk_root = env_script.parent.parent if env_script.parent.name.lower() == "emscripten" else emsdk
                emcc_script = sdk_root / "upstream" / "emscripten" / "emcc.py"
                clang_binary = sdk_root / "upstream" / "bin" / ("clang.exe" if os.name == "nt" else "clang")
                if env_script.stat().st_size == 0 or not emcc_script.is_file() or not clang_binary.is_file():
                    emsdk_layout_error = "The selected folder contains an emsdk launcher but not an installed Emscripten toolchain."
                    env_script = None
            if env_script is not None:
                if os.name == "nt":
                    # Force UTF-8 for cmd output; suppress localized activation chatter.
                    import tempfile
                    import uuid
                    wrapper_path = Path(tempfile.gettempdir()) / f"godot_emsdk_check_{uuid.uuid4().hex}.bat"
                    try:
                        with wrapper_path.open("w", encoding="ascii", newline="") as wrapper:
                            wrapper.write("@echo off\r\n")
                            wrapper.write('call "%GODOT_EMSDK_ENV_SCRIPT%" >nul 2>&1\r\n')
                            wrapper.write('set "EMSDK_ACTIVATION_ERROR=%ERRORLEVEL%"\r\n')
                            wrapper.write('if not "%EMSDK_ACTIVATION_ERROR%"=="0" (echo EMSDK_ACTIVATION_FAILED=%EMSDK_ACTIVATION_ERROR% & exit /b 21)\r\n')
                            wrapper.write("where emcc\r\n")
                            wrapper.write("if errorlevel 1 (echo EMCC_NOT_FOUND & exit /b 22)\r\n")
                            wrapper.write("emcc --version\r\n")
                            wrapper.write('set "EMCC_EXIT_CODE=%ERRORLEVEL%"\r\n')
                            wrapper.write('exit /b %EMCC_EXIT_CODE%\r\n')
                        command = f'cmd.exe /d /s /c ""{wrapper_path}""'
                        check_env = {
                            **os.environ,
                            "GODOT_EMSDK_ENV_SCRIPT": str(env_script),
                            "VSLANG": "1033",
                            "PYTHONIOENCODING": "utf-8",
                            "PYTHONUTF8": "1",
                        }
                        probe = subprocess.run(
                            command, cwd=str(emsdk), capture_output=True,
                            text=False, timeout=60, env=check_env
                        )
                    finally:
                        try:
                            wrapper_path.unlink(missing_ok=True)
                        except OSError:
                            pass
                else:
                    command_line = f'. "{env_script}" >/dev/null 2>&1 && command -v emcc >/dev/null && emcc --version'
                    command = ["/bin/sh", "-c", command_line]
                try:
                    if os.name != "nt":
                        probe = subprocess.run(command, cwd=str(emsdk), capture_output=True, text=False, timeout=60,
                                               env={**os.environ, "PYTHONIOENCODING": "cp1251"})
                    raw_output = (probe.stdout or b"") + (probe.stderr or b"")
                    stdout = _decode_process_output(raw_output).strip()
                    if probe.returncode == 0:
                        version_line = next(
                            (line.strip() for line in stdout.splitlines() if line.strip().startswith("emcc ")),
                            ""
                        )
                        detected = _emscripten_version(stdout)
                        if detected is None:
                            result["emsdk"].update(ok=False, version=version_line[:160],
                                                   error="Could not determine the Emscripten version.")
                        elif detected < EMSCRIPTEN_MIN_VERSION:
                            result["emsdk"].update(
                                ok=False, version=version_line[:160],
                                error="Godot 4.11.1 requires Emscripten 6.0.1 or newer. Detected: "
                                      + ".".join(map(str, detected)) + "."
                            )
                        else:
                            result["emsdk"].update(ok=True, version=version_line[:160] if version_line else "Emscripten ready")
                    else:
                        if probe.returncode == 21 or "EMSDK_ACTIVATION_FAILED" in stdout:
                            reason = "emsdk_env.bat could not activate the SDK."
                        elif probe.returncode == 22 or "EMCC_NOT_FOUND" in stdout:
                            reason = "emcc was not found after SDK activation."
                        else:
                            reason = f"Emscripten check failed (exit code {probe.returncode})."
                        if stdout:
                            reason += " Output: " + stdout[-1200:]
                        elif raw_output:
                            reason += " Output bytes (hex): " + raw_output[:96].hex(" ")
                        result["emsdk"]["ok"] = False
                        result["emsdk"]["error"] = reason
                except subprocess.TimeoutExpired:
                    result["emsdk"]["ok"] = False
                    result["emsdk"]["error"] = "Emscripten environment check timed out."
                except Exception as exc:
                    result["emsdk"]["ok"] = False
                    result["emsdk"]["error"] = f"Emscripten check failed: {type(exc).__name__}."
            else:
                result["emsdk"]["ok"] = False
                result["emsdk"]["error"] = emsdk_layout_error or (
                    "emsdk_env.bat was not found in the selected folder."
                    if os.name == "nt"
                    else "emsdk_env.sh was not found in the selected folder."
                )

            wasm_candidates = []
            if wasm_opt_value:
                selected = Path(wasm_opt_value).expanduser()
                if selected.is_dir():
                    executable_name = "wasm-opt.exe" if os.name == "nt" else "wasm-opt"
                    wasm_candidates.extend(sorted(selected.rglob(executable_name)))
                else:
                    wasm_candidates.append(selected)
            if emsdk and emsdk.is_dir():
                wasm_candidates.append(emsdk / "upstream" / "bin" / ("wasm-opt.exe" if os.name == "nt" else "wasm-opt"))
            wasm = next((p for p in wasm_candidates if p.is_file()), None)
            if wasm:
                try:
                    probe = subprocess.run([str(wasm), "--version"], capture_output=True, text=False, timeout=15)
                    output = decode_process_output(probe.stdout or probe.stderr).strip()
                    if probe.returncode == 0:
                        result["wasm_opt"].update(ok=True, version=output.splitlines()[0][:160] if output else "wasm-opt ready", path=str(wasm))
                    else:
                        result["wasm_opt"]["error"] = output[-1000:]
                        result["wasm_opt"]["path"] = str(wasm)
                except Exception as exc:
                    result["wasm_opt"]["error"] = str(exc)
            elif wasm_opt_value:
                result["wasm_opt"]["error"] = "wasm-opt executable was not found at the selected path."
            return {"ok": True, "tools": result, "python_executable": sys.executable}

        @self.post("/install-scons")
        async def install_scons():
            try:
                result = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "SCons>=4.4,<5"],
                    capture_output=True, text=False, timeout=600,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                )
                stdout = decode_process_output(result.stdout)
                stderr = decode_process_output(result.stderr)
                if result.returncode != 0:
                    raise HTTPException(status_code=500, detail=(stderr or stdout)[-3000:])
                verify = subprocess.run(
                    [sys.executable, "-m", "SCons", "--version"],
                    capture_output=True, text=False, timeout=30,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                )
                verify_output = decode_process_output((verify.stdout or b"") + (verify.stderr or b"")).strip()
                if verify.returncode != 0:
                    raise HTTPException(
                        status_code=500,
                        detail="SCons installation completed but the build entry point still fails: " + verify_output[-2000:]
                    )
                return {
                    "ok": True, "python_executable": sys.executable,
                    "output": stdout[-2000:], "verified": verify_output
                }
            except subprocess.TimeoutExpired:
                raise HTTPException(status_code=504, detail="SCons installation timed out.")

        @self.get("/godot-versions")
        async def godot_versions():
            import json
            import re
            import urllib.request
            try:
                versions = []
                for page in range(1, 11):
                    url = f"https://api.github.com/repos/godotengine/godot/tags?per_page=100&page={page}"
                    request = urllib.request.Request(url, headers={"User-Agent": "Godot-PCK-Compressor", "Accept": "application/vnd.github+json"})
                    with urllib.request.urlopen(request, timeout=20) as response:
                        tags = json.loads(response.read().decode("utf-8"))
                    if not tags:
                        break
                    versions.extend(
                        item["name"] for item in tags
                        if re.fullmatch(r"4\.\d+(?:\.\d+)?-stable", item.get("name", ""))
                    )
                def version_key(tag):
                    numbers = re.match(r"4\.(\d+)(?:\.(\d+))?-stable", tag)
                    return tuple(int(part or 0) for part in numbers.groups())
                versions = sorted(set(versions), key=version_key, reverse=True)
                return {"versions": versions}
            except Exception as exc:
                return {"versions": ["4.8-stable", "4.7-stable", "4.6-stable", "4.5-stable", "4.4-stable", "4.3-stable", "4.2-stable", "4.1-stable", "4.0-stable"], "error": str(exc)}

        @self.get("/godot-source-version")
        async def godot_source_version(path: str = ""):
            def debug(message: str):
                print(f"[Godot source version] {message}", file=sys.stdout, flush=True)

            debug("=" * 60)
            debug(f"Requested path: {path!r}")
            source = Path(path).expanduser() if path else None
            if not source or not source.exists():
                debug(f"Path check failed: source={str(source)!r}, exists={bool(source and source.exists())}")
                return {"ok": False, "tag": "", "description": "Source path does not exist."}
            try:
                debug(f"Resolved path: {source.resolve()}")
                debug(f"Is directory: {source.is_dir()}")
                root = subprocess.run(
                    ["git", "-C", str(source), "rev-parse", "--show-toplevel"],
                    capture_output=True, text=False, timeout=15
                )
                root_stdout = _decode_process_output(root.stdout).strip()
                root_stderr = _decode_process_output(root.stderr).strip()
                debug(f"git rev-parse exit={root.returncode}, stdout={root_stdout!r}, stderr={root_stderr!r}")
                git_root = Path(root_stdout) if root.returncode == 0 and root_stdout else source
                debug(f"Selected Git root: {git_root}")
                if not git_root.is_dir():
                    debug("Git root is not a directory")
                    return {"ok": False, "tag": "", "description": "Git root does not exist."}

                version_text = ""
                version_file = git_root / "version.py"
                debug(f"version.py path: {version_file}")
                debug(f"version.py exists: {version_file.is_file()}")
                if version_file.is_file():
                    version_text = version_file.read_text(encoding="utf-8", errors="replace")
                    debug(f"Read version.py from working tree ({len(version_text)} characters)")
                else:
                    shown = subprocess.run(
                        ["git", "-C", str(git_root), "show", "HEAD:version.py"],
                        capture_output=True, text=False, timeout=15
                    )
                    shown_stdout = _decode_process_output(shown.stdout)
                    shown_stderr = _decode_process_output(shown.stderr).strip()
                    debug(f"git show HEAD:version.py exit={shown.returncode}, stdout_length={len(shown_stdout)}, stderr={shown_stderr!r}")
                    if shown.returncode == 0:
                        version_text = shown_stdout

                fields = {}
                try:
                    parsed = ast.parse(version_text) if version_text else None
                    if parsed:
                        for node in parsed.body:
                            if isinstance(node, ast.Assign):
                                for target in node.targets:
                                    if isinstance(target, ast.Name) and target.id in ("major", "minor", "patch", "status"):
                                        try:
                                            fields[target.id] = str(ast.literal_eval(node.value))
                                        except (ValueError, TypeError):
                                            pass
                    debug(f"AST parsed version fields: {fields!r}")
                except SyntaxError as exc:
                    debug(f"version.py AST syntax error: {exc}")

                if not fields:
                    for key in ("major", "minor", "patch", "status"):
                        found = re.search(
                            rf"^\\s*{key}\\s*=\\s*['\\\"]?([^#'\\\"]+?)['\\\"]?\\s*(?:#.*)?$",
                            version_text, re.MULTILINE
                        )
                        if found:
                            fields[key] = found.group(1).strip()
                    debug(f"Regex fallback fields: {fields!r}")

                if fields.get("major", "").isdigit() and fields.get("minor", "").isdigit():
                    version = fields["major"] + "." + fields["minor"]
                    patch = fields.get("patch", "0")
                    if patch.isdigit() and int(patch):
                        version += "." + patch
                    status = fields.get("status", "stable").strip("'\\\"")
                    tag = version + ("-" + status if status else "")
                    debug(f"SUCCESS from version.py: {tag}")
                    return {"ok": True, "tag": tag, "description": tag + " · version.py"}
                debug(f"Could not build version from version.py; fields={fields!r}")

                current = subprocess.run(
                    ["git", "-C", str(git_root), "branch", "--show-current"],
                    capture_output=True, text=False, timeout=15
                )
                branch_name = _decode_process_output(current.stdout).strip()
                branch_error = _decode_process_output(current.stderr).strip()
                debug(f"git branch --show-current exit={current.returncode}, stdout={branch_name!r}, stderr={branch_error!r}")
                match = re.search(
                    r"(?:^|[/_-])(\\d+\\.\\d+)(?:[-_](stable|rc[0-9]*|beta[0-9]*|dev[0-9]*))?$",
                    branch_name, re.IGNORECASE
                )
                if match:
                    tag = match.group(1) + "-" + (match.group(2) or "stable").lower()
                    debug(f"SUCCESS from branch: {tag}")
                    return {"ok": True, "tag": tag, "description": tag + " · branch " + branch_name}

                exact = subprocess.run(
                    ["git", "-C", str(git_root), "describe", "--tags", "--exact-match", "HEAD"],
                    capture_output=True, text=False, timeout=15
                )
                exact_tag = _decode_process_output(exact.stdout).strip()
                exact_error = _decode_process_output(exact.stderr).strip()
                debug(f"git describe exact exit={exact.returncode}, stdout={exact_tag!r}, stderr={exact_error!r}")
                if exact.returncode == 0 and exact_tag:
                    debug(f"SUCCESS from Git tag: {exact_tag}")
                    return {"ok": True, "tag": exact_tag, "description": exact_tag + " · Git tag"}

                commit = subprocess.run(
                    ["git", "-C", str(git_root), "rev-parse", "--short", "HEAD"],
                    capture_output=True, text=False, timeout=15
                )
                commit_id = _decode_process_output(commit.stdout).strip()
                commit_error = _decode_process_output(commit.stderr).strip()
                debug(f"git rev-parse HEAD exit={commit.returncode}, stdout={commit_id!r}, stderr={commit_error!r}")
                debug("FAILED: no version source matched")
                return {"ok": False, "tag": "", "description": "Version not found · " + (commit_id or "not a Git checkout")}
            except Exception as exc:
                debug(f"EXCEPTION: {type(exc).__name__}: {exc}")
                import traceback
                traceback.print_exc()
                return {"ok": False, "tag": "", "description": type(exc).__name__ + ": " + str(exc)}

        @self.post("/install-tool")
        async def install_tool(payload: dict = Body(default={})):
            try:
                return ToolInstaller.start(
                    str(payload.get("tool") or ""),
                    str(payload.get("destination") or ""),
                    str(payload.get("version") or "4.8-stable")
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc))

        @self.get("/install-tool/{job_id}")
        async def install_tool_status(job_id: str):
            result = ToolInstaller.status(job_id)
            if result is None:
                raise HTTPException(status_code=404, detail="Installation task was not found.")
            return result

        @self.post("/install-tool/{job_id}/cancel")
        async def cancel_install_tool(job_id: str):
            result = ToolInstaller.cancel(job_id)
            if result is None:
                raise HTTPException(status_code=404, detail="Installation task was not found.")
            return result

        @self.post("/get-translation")
        async def get_translation(request: Translation):
            translation = Translator().get_translations(request.lang)
            return {"t": translation}

            