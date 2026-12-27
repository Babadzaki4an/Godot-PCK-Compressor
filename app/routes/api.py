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

from app.logic.command_manager import CommandManager
from app.logic.emsdk_environment import activate_emsdk, merge_path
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


def _git_environment(repository: Path) -> dict[str, str]:
    env = os.environ.copy()
    count = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
    env[f"GIT_CONFIG_KEY_{count}"] = "safe.directory"
    env[f"GIT_CONFIG_VALUE_{count}"] = repository.resolve().as_posix()
    env["GIT_CONFIG_COUNT"] = str(count + 1)
    return env


def godot_version_label(source: Path | None) -> str:
    if source:
        file = source / "version.py"
        if file.is_file():
            try:
                tree = ast.parse(file.read_text(encoding="utf-8", errors="replace"))
                fields = {}
                for node in tree.body:
                    if isinstance(node, ast.Assign):
                        for target in node.targets:
                            if isinstance(target, ast.Name) and target.id in ("major", "minor", "patch"):
                                try:
                                    fields[target.id] = int(ast.literal_eval(node.value))
                                except (ValueError, TypeError):
                                    pass
                if "major" in fields and "minor" in fields:
                    return ".".join(str(fields.get(key, 0)) for key in ("major", "minor", "patch"))
            except (OSError, SyntaxError):
                pass
    return "the selected version"

class ApiRouter(BaseRouter):
    def __init__(self, prefix: str = "/api"):
        super().__init__(prefix=prefix)

    def register_routes(self):
        @self.get("/default-build-paths")
        async def default_build_paths():
            root = Path.home() / ".godot_pck_compressor"
            folders = {
                "engineSrcPath": root / "godot-source",
                "emsdkPath": root / "emsdk",
                "wasmOptPath": root / "binaryen",
                "customBuildScript": root / "build-scripts",
                "gdbuildProfilesPath": root / "build-profiles",
            }
            for folder in folders.values():
                folder.mkdir(parents=True, exist_ok=True)
            return {key: str(folder) for key, folder in folders.items()}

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
        def check_build_tools(payload: dict = Body(default={})):
            source_value = str(payload.get("source_path") or "").strip()
            emsdk_value = str(payload.get("emsdk_path") or "").strip()
            source = Path(source_value).expanduser() if source_value else None
            emsdk = Path(emsdk_value).expanduser() if emsdk_value else None
            wasm_opt_value = str(payload.get("wasm_opt_path") or "").strip()
            result = {
                "python": {"ok": sys.version_info >= (3, 10), "version": sys.version.split()[0], "path": sys.executable},
                "scons": {"ok": False, "version": "", "path": sys.executable},
                "git": {"ok": False, "version": "", "path": ""},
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
                probe = CommandManager.run(
                    CommandManager.python_command("-c", probe_code),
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
                    detected_scons = tuple(int(part) for part in re.findall(r"\d+", version_lines[0])[:3])
                    result["scons"].update(ok=detected_scons >= (4, 4, 0), version=f"SCons {version_lines[0]}")
                    if detected_scons < (4, 4, 0):
                        result["scons"]["error"] = "SCons 4.4 or newer is required."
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

            if source and source.is_dir():
                try:
                    git_version_probe = CommandManager.run(["git", "--version"], capture_output=True, text=False, timeout=10, env=_git_environment(source))
                    if git_version_probe.returncode == 0:
                        result["git"].update(ok=True, version=_decode_process_output(git_version_probe.stdout).strip(), path="git")
                    else:
                        result["git"]["error"] = _decode_process_output(git_version_probe.stderr).strip() or "Git is unavailable."
                except (OSError, subprocess.SubprocessError) as exc:
                    result["git"]["error"] = "Git is unavailable: " + str(exc)

            if source and source.is_dir() and (source / ".git").exists() and (source / "SConstruct").is_file():
                try:
                    git_probe = CommandManager.run(["git", "-C", str(source), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=False, timeout=15, env=_git_environment(source))
                    git_version = CommandManager.run(["git", "-C", str(source), "describe", "--tags", "--always"], capture_output=True, text=False, timeout=15, env=_git_environment(source))
                    git_remote = CommandManager.run(["git", "-C", str(source), "remote", "get-url", "origin"], capture_output=True, text=False, timeout=15, env=_git_environment(source))
                    remote_value = _decode_process_output(git_remote.stdout).strip().lower().removesuffix(".git").rstrip("/") if git_remote.returncode == 0 else ""
                    official_remote = remote_value in ("https://github.com/godotengine/godot", "git@github.com:godotengine/godot")
                    if git_probe.returncode == 0 and git_version.returncode == 0 and official_remote:
                        branch_name = _decode_process_output(git_probe.stdout).strip()
                        tag_name = _decode_process_output(git_version.stdout).strip()
                        result["godot"].update(ok=True, version=tag_name + " (" + branch_name + ")")
                    else:
                        result["godot"]["error"] = "Folder must be a Git clone of the official godotengine/godot repository and contain SConstruct."
                except (OSError, subprocess.SubprocessError) as exc:
                    result["godot"]["error"] = "Git source check failed: " + str(exc)
            elif source and source.is_dir():
                result["godot"]["error"] = "Godot sources must be cloned from Git and contain .git and SConstruct."
            if emsdk and emsdk.is_dir():
                try:
                    emsdk_env = activate_emsdk(emsdk, emsdk, timeout=60)
                    if wasm_opt_value:
                        wasm_selected = Path(wasm_opt_value).expanduser()
                        merge_path(emsdk_env, wasm_selected.parent if wasm_selected.is_file() else wasm_selected)
                    probe = CommandManager.run(["emcc", "--version"], cwd=str(emsdk), env=emsdk_env, capture_output=True, text=False, timeout=30)
                    raw_output = (probe.stdout or b"") + (probe.stderr or b"")
                    stdout = _decode_process_output(raw_output).strip()
                    if probe.returncode == 0:
                        version_line = next((line.strip() for line in stdout.splitlines() if line.strip().startswith("emcc ")), "")
                        detected = _emscripten_version(stdout)
                        if detected is None:
                            result["emsdk"].update(ok=False, version=version_line[:160], error="Could not determine the Emscripten version.")
                        elif detected < EMSCRIPTEN_MIN_VERSION:
                            result["emsdk"].update(ok=False, version=version_line[:160], error="Godot " + godot_version_label(source) + " requires Emscripten 6.0.1 or newer. Detected: " + ".".join(map(str, detected)) + ".")
                        else:
                            result["emsdk"].update(ok=True, version=version_line[:160] if version_line else "Emscripten ready")
                    else:
                        result["emsdk"]["error"] = stdout[-1200:] or f"Emscripten check failed (exit code {probe.returncode})."
                except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                    result["emsdk"]["error"] = "Emscripten activation/check failed: " + str(exc)
            else:
                result["emsdk"]["error"] = "emsdk folder does not exist."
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
                    probe = CommandManager.run([str(wasm), "--version"], capture_output=True, text=False, timeout=15)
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
                result = CommandManager.run(
                    CommandManager.python_command("-m", "pip", "install", "SCons==4.11.1"),
                    capture_output=True, text=False, timeout=600,
                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
                )
                stdout = decode_process_output(result.stdout)
                stderr = decode_process_output(result.stderr)
                if result.returncode != 0:
                    raise HTTPException(status_code=500, detail=(stderr or stdout)[-3000:])
                verify = CommandManager.run(
                    CommandManager.python_command("-m", "SCons", "--version"),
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
                # Releases API returns published releases directly. The tags API
                # also contains thousands of non-release tags and can push stable
                # maintenance releases far beyond the first pages.
                for page in range(1, 21):
                    url = f"https://api.github.com/repos/godotengine/godot/releases?per_page=100&page={page}"
                    request = urllib.request.Request(
                        url,
                        headers={"User-Agent": "Godot-PCK-Compressor", "Accept": "application/vnd.github+json"}
                    )
                    with urllib.request.urlopen(request, timeout=20) as response:
                        releases = json.loads(response.read().decode("utf-8"))
                    if not releases:
                        break
                    versions.extend(
                        release.get("tag_name", "")
                        for release in releases
                        if re.fullmatch(r"4\.\d+(?:\.\d+)?-stable", release.get("tag_name", ""))
                        and not release.get("draft", False)
                        and not release.get("prerelease", False)
                    )
                    if len(releases) < 100:
                        break

                def version_key(tag):
                    numbers = re.fullmatch(r"4\.(\d+)(?:\.(\d+))?-stable", tag)
                    return (4, int(numbers.group(1)), int(numbers.group(2) or 0))

                versions = sorted(set(versions), key=version_key, reverse=True)
                if not versions:
                    raise RuntimeError("GitHub returned no stable Godot 4 releases.")
                return {"versions": versions}
            except Exception as exc:
                return {
                    "versions": [
                        "4.8-stable", "4.7.2-stable", "4.7.1-stable", "4.7-stable",
                        "4.6.3-stable", "4.6.2-stable", "4.6.1-stable", "4.6-stable",
                        "4.5.2-stable", "4.5.1-stable", "4.5-stable",
                        "4.4.1-stable", "4.4-stable", "4.3-stable", "4.2-stable",
                        "4.1-stable", "4.0-stable"
                    ],
                    "error": str(exc)
                }

        @self.get("/godot-source-version")
        async def godot_source_version(path: str = ""):
            source = Path(path).expanduser() if path else None
            if not source or not source.exists():
                return {"ok": False, "tag": "", "description": "Source path does not exist."}
            try:
                root = CommandManager.run(
                    ["git", "-C", str(source), "rev-parse", "--show-toplevel"],
                    capture_output=True, text=False, timeout=15, env=_git_environment(source)
                )
                root_stdout = _decode_process_output(root.stdout).strip()
                git_root = Path(root_stdout) if root.returncode == 0 and root_stdout else source
                if not git_root.is_dir():
                    return {"ok": False, "tag": "", "description": "Git root does not exist."}

                version_text = ""
                version_file = git_root / "version.py"
                if version_file.is_file():
                    version_text = version_file.read_text(encoding="utf-8", errors="replace")
                else:
                    shown = CommandManager.run(
                        ["git", "-C", str(git_root), "show", "HEAD:version.py"],
                        capture_output=True, text=False, timeout=15
                    )
                    if shown.returncode == 0:
                        version_text = _decode_process_output(shown.stdout)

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
                except SyntaxError:
                    pass

                if fields.get("major", "").isdigit() and fields.get("minor", "").isdigit():
                    version = fields["major"] + "." + fields["minor"]
                    patch = fields.get("patch", "0")
                    if patch.isdigit() and int(patch):
                        version += "." + patch
                    status = fields.get("status", "stable").strip("'\\\"")
                    tag = version + ("-" + status if status else "")
                    return {"ok": True, "tag": tag, "description": tag + " · version.py"}

                current = CommandManager.run(
                    ["git", "-C", str(git_root), "branch", "--show-current"],
                    capture_output=True, text=False, timeout=15
                )
                branch_name = _decode_process_output(current.stdout).strip()
                match = re.search(
                    r"(?:^|[/_-])(\d+\.\d+(?:\.\d+)?)(?:[-_](stable|rc[0-9]*|beta[0-9]*|dev[0-9]*))?$",
                    branch_name, re.IGNORECASE
                )
                if match:
                    tag = match.group(1) + "-" + (match.group(2) or "stable").lower()
                    return {"ok": True, "tag": tag, "description": tag + " · branch " + branch_name}

                exact = CommandManager.run(
                    ["git", "-C", str(git_root), "describe", "--tags", "--exact-match", "HEAD"],
                    capture_output=True, text=False, timeout=15
                )
                exact_tag = _decode_process_output(exact.stdout).strip()
                if exact.returncode == 0 and exact_tag:
                    return {"ok": True, "tag": exact_tag, "description": exact_tag + " · Git tag"}

                commit = CommandManager.run(
                    ["git", "-C", str(git_root), "rev-parse", "--short", "HEAD"],
                    capture_output=True, text=False, timeout=15
                )
                commit_id = _decode_process_output(commit.stdout).strip()
                return {"ok": False, "tag": "", "description": "Version not found · " + (commit_id or "not a Git checkout")}
            except Exception as exc:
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

            