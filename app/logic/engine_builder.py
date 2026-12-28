"""Run and monitor Godot WebAssembly template builds."""
import os
import re
import signal
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from collections import deque
from pathlib import Path

from app.logic.command_manager import CommandManager
from app.logic.emsdk_environment import activate_emsdk, merge_path
from app.logic.tool_installer import add_scons_packages_to_env, get_scons_packages_dir
from app.utils.process_output import decode_process_output


def _configure_scons_windows_spawn(platform_module=None):
    """Route SCons Windows shell commands through the hidden command launcher."""
    if os.name != "nt":
        return False

    if platform_module is None:
        import SCons.Platform.win32 as platform_module

    if not hasattr(platform_module, "_command_manager_originals"):
        platform_module._command_manager_originals = {
            name: getattr(platform_module, name)
            for name in ("spawnve", "spawn")
            if hasattr(platform_module, name)
        }

    originals = platform_module._command_manager_originals

    def hidden_spawnve(mode, file, args, env):
        if mode != os.P_WAIT:
            return originals["spawnve"](mode, file, args, env)

        # SCons passes a shell command line here (usually cmd.exe /C ...),
        # not the compiler executable as the CreateProcess application name.
        child_env = dict(env or {})
        parent_count = int(os.environ.get("GIT_CONFIG_COUNT", "0") or 0)
        child_count = int(child_env.get("GIT_CONFIG_COUNT", "0") or 0)
        for index in range(parent_count):
            key = os.environ.get(f"GIT_CONFIG_KEY_{index}")
            value = os.environ.get(f"GIT_CONFIG_VALUE_{index}")
            if key is not None and value is not None:
                child_env[f"GIT_CONFIG_KEY_{child_count}"] = key
                child_env[f"GIT_CONFIG_VALUE_{child_count}"] = value
                child_count += 1
        if child_count:
            child_env["GIT_CONFIG_COUNT"] = str(child_count)
        try:
            result = CommandManager.run(
                " ".join(args),
                executable=file,
                env=child_env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            output = decode_process_output(result.stdout or b"")
            if output:
                sys.stdout.write(output)
                sys.stdout.flush()
            return result.returncode
        except OSError as exc:
            message = f"Unable to launch SCons command {file!r}: {exc}"
            sys.stdout.write(message + "\n")
            sys.stdout.flush()
            return 127

    def hidden_spawn(sh, escape, cmd, args, env):
        if not sh:
            return 127
        shell_args = [sh, "/C", escape(" ".join(args))]
        return hidden_spawnve(os.P_WAIT, sh, shell_args, env)

    platform_module.spawnve = hidden_spawnve
    platform_module.spawn = hidden_spawn
    # Keep SCons' piped_spawn implementation: it resolves spawnve from this
    # module at call time, so it automatically uses the centralized launcher.
    return True


class _SConsProgressStdout:
    """Expose the SCons progress display as a TTY while preserving pipe output."""

    def __init__(self, stream):
        self._stream = stream

    def isatty(self):
        return True

    def __getattr__(self, name):
        return getattr(self._stream, name)


def _enable_scons_progress_output():
    sys.stdout = _SConsProgressStdout(sys.stdout)


def _allow_git_repository_ownership(env: dict[str, str], repository: Path) -> None:
    """Trust this checkout for Git operations without changing global config."""
    count = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
    env[f"GIT_CONFIG_KEY_{count}"] = "safe.directory"
    env[f"GIT_CONFIG_VALUE_{count}"] = repository.resolve().as_posix()
    env["GIT_CONFIG_COUNT"] = str(count + 1)


class BuildJob:
    def __init__(self, source: Path, emsdk: Path, target: str, jobs: int, threads: bool,
                 build_profile: Path, custom_script: Path | None, wasm_opt: Path | None,
                 apply_wasm_opt: bool = False, keep_going: bool = False,
                 explain_build: bool = False, wasm_opt_level: str = "-Oz",
                 wasm_opt_flags: list[str] | None = None):
        self.id = uuid.uuid4().hex
        self.source = source
        self.emsdk = emsdk
        self.target = target
        self.jobs = jobs
        self.threads = threads
        self.keep_going = keep_going
        self.explain_build = explain_build
        self.build_profile = build_profile
        self.custom_script = custom_script
        self.wasm_opt = wasm_opt if apply_wasm_opt else None
        self.wasm_opt_level = wasm_opt_level
        self.wasm_opt_flags = list(wasm_opt_flags or [])
        self.status = "starting"
        self.return_code = None
        self.error = ""
        self.command = []
        self.logs = deque(maxlen=5000)
        self.log_offset = 0
        self.progress = None
        self.process = None
        self.stop_requested = threading.Event()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True)

    @property
    def output_dir(self) -> Path:
        return self.source / "bin"

    def start(self):
        self.thread.start()

    def append_log(self, line: str):
        clean_line = line.rstrip("\r\n")
        progress_match = re.match(r"^\[\s*(\d{1,3})%\]\s*(.*)$", clean_line)
        if progress_match:
            self.progress = max(0, min(100, int(progress_match.group(1))))
            clean_line = progress_match.group(2).strip()
        if not clean_line.strip():
            return
        with self.lock:
            self.logs.append(clean_line)
            self.log_offset += 1

    def snapshot(self, offset: int = 0):
        with self.lock:
            first_index = max(0, self.log_offset - len(self.logs))
            start = max(0, offset - first_index)
            return {
                "ok": True, "id": self.id, "status": self.status,
                "return_code": self.return_code, "error": self.error,
                "progress": self.progress,
                "logs": list(self.logs)[start:], "next_offset": self.log_offset,
                "output_dir": str(self.output_dir), "command": self.command,
            }

    def stop(self):
        self.stop_requested.set()
        process = self.process
        if process and process.poll() is None:
            try:
                if os.name == "nt":
                    process.send_signal(signal.CTRL_BREAK_EVENT)
                else:
                    os.killpg(process.pid, signal.SIGTERM)
            except (OSError, ProcessLookupError, ValueError):
                CommandManager.terminate_tree(process)

            def force_stop():
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                # The launcher can exit while compiler descendants still hold
                # the output pipe open; terminate the whole job after the grace period.
                CommandManager.terminate_tree(process)
            threading.Thread(target=force_stop, daemon=True).start()
        return True

    @staticmethod
    def _decode_output(data: bytes) -> str:
        return decode_process_output(data)

    def _check_stop(self):
        if self.stop_requested.is_set():
            raise InterruptedError("Build stopped by user.")

    def _run_command_cancellable(self, command, timeout=None, **options):
        self._check_stop()
        process = CommandManager.start(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **options)
        self.process = process
        deadline = time.monotonic() + timeout if timeout is not None else None
        try:
            while True:
                if self.stop_requested.is_set():
                    CommandManager.terminate_tree(process)
                    output, _ = process.communicate()
                    raise InterruptedError("Build command cancelled.")
                remaining = deadline - time.monotonic() if deadline is not None else 0.25
                if deadline is not None and remaining <= 0:
                    CommandManager.terminate_tree(process)
                    output, _ = process.communicate()
                    raise subprocess.TimeoutExpired(command, timeout, output=output)
                try:
                    output, _ = process.communicate(timeout=min(0.25, remaining) if deadline is not None else 0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
            self._check_stop()
            return subprocess.CompletedProcess(command, process.returncode, output, b"")
        finally:
            self.process = None
            CommandManager.close_process_job(process)

    def _load_emsdk_environment(self):
        env = activate_emsdk(self.emsdk, self.source, self.stop_requested, timeout=60)
        if self.wasm_opt:
            merge_path(env, self.wasm_opt.parent)
        return env

    def _optimize_archive(self, archive: Path):
        self.append_log(f"Running wasm-opt ({self.wasm_opt_level})...")
        with tempfile.TemporaryDirectory(prefix="godot_wasm_opt_", dir=str(self.output_dir)) as temp_dir:
            temp_path = Path(temp_dir)
            optimized_archive = temp_path / archive.name
            with zipfile.ZipFile(archive, "r") as source_zip:
                wasm_entry = next(
                    (info for info in source_zip.infolist()
                     if not info.is_dir() and Path(info.filename).name == "godot.wasm"),
                    None,
                )
                if wasm_entry is None:
                    raise RuntimeError("godot.wasm was not found inside the build archive")

                input_wasm = temp_path / "godot.wasm"
                output_wasm = temp_path / "godot.optimized.wasm"
                input_wasm.write_bytes(source_zip.read(wasm_entry))
                command = [
                    str(self.wasm_opt), str(input_wasm), self.wasm_opt_level,
                    *self.wasm_opt_flags, "-o", str(output_wasm),
                ]
                self.append_log("$ " + subprocess.list2cmdline(command))
                result = self._run_command_cancellable(
                    command, cwd=self.source, env=self._load_emsdk_environment(),
                )
                if result.returncode != 0:
                    details = self._decode_output(result.stderr or result.stdout or b"").strip()
                    raise RuntimeError("wasm-opt failed" + (f": {details}" if details else ""))
                if not output_wasm.is_file() or output_wasm.stat().st_size == 0:
                    raise RuntimeError("wasm-opt did not create an optimized WebAssembly file")

                with zipfile.ZipFile(optimized_archive, "w") as target_zip:
                    for info in source_zip.infolist():
                        if info.filename == wasm_entry.filename:
                            target_zip.writestr(info, output_wasm.read_bytes())
                        else:
                            target_zip.writestr(info, source_zip.read(info))
            os.replace(optimized_archive, archive)
        self.append_log("WASM archive updated with optimized godot.wasm")

    def _run(self):
        try:
            if self.stop_requested.is_set():
                self.status = "stopped"
                return

            env = self._load_emsdk_environment()

            detected_engine_version = "the selected Godot version"
            version_file = self.source / "version.py"
            if version_file.is_file():
                version_source = version_file.read_text(encoding="utf-8")
                import re
                version_parts = [
                    re.search(rf"^\s*{part}\s*=\s*(\d+)", version_source, re.MULTILINE)
                    for part in ("major", "minor", "patch")
                ]
                if all(version_parts):
                    detected_engine_version = ".".join(match.group(1) for match in version_parts)
                    self.append_log("Godot " + detected_engine_version)

            # emsdk may prepend its own Python-related variables. Those can make
            # the app's virtualenv Python unable to import its installed SCons.
            # Keep all Emscripten PATH/SDK variables, but isolate Python itself.
            build_env = env.copy()
            _allow_git_repository_ownership(build_env, self.source)
            for variable in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONUSERBASE"):
                build_env.pop(variable, None)
            build_env["PYTHONIOENCODING"] = "utf-8"
            build_env["PYTHONUTF8"] = "1"
            build_env["NO_COLOR"] = "1"
            add_scons_packages_to_env(build_env)

            scons_package_dir = get_scons_packages_dir()
            scons_probe_code = (
                "import sys; sys.path.insert(0, %r); "
                "import SCons; from SCons.Script import main; print(SCons.__version__)"
            ) % str(scons_package_dir)
            scons_check = self._run_command_cancellable(
                CommandManager.python_command("-c", scons_probe_code),
                cwd=self.source, env=build_env, timeout=30,
            )
            scons_output = self._decode_output(scons_check.stdout + scons_check.stderr).strip()
            if scons_check.returncode or "no module named scons" in scons_output.lower():
                self.append_log(scons_output or "SCons is not available.")
                raise RuntimeError(
                    "SCons is not installed in the Python environment used by this app. "
                    "Install SCons from the application's Tools settings."
                )
            scons_version_match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", scons_output)
            if not scons_version_match or tuple(int(part or 0) for part in scons_version_match.groups()) < (4, 4, 0):
                raise RuntimeError("SCons 4.4 or newer is required. Detected: " + (scons_output[:120] or "unknown"))
            if scons_output:
                self.append_log(scons_output)

            if os.name == "nt":
                emcc_check = self._run_command_cancellable(
                    ["cmd.exe", "/d", "/s", "/c", "emcc --version"], cwd=self.source,
                    env=env, timeout=30,
                )
            else:
                emcc_check = self._run_command_cancellable(
                    ["emcc", "--version"], cwd=self.source, env=env, timeout=30,
                )
            emcc_output = self._decode_output((emcc_check.stdout or b"") + (emcc_check.stderr or b"")).strip()
            if emcc_check.returncode:
                raise RuntimeError(emcc_output or "emcc is not available")
            import re
            version_match = re.search(r"\bemcc .*?\b(\d+\.\d+\.\d+)\b", emcc_output, re.IGNORECASE)
            if not version_match:
                raise RuntimeError("Could not determine Emscripten version. Please update Emscripten SDK.")
            emcc_version = tuple(int(part) for part in version_match.group(1).split("."))
            if emcc_version < (6, 0, 1):
                raise RuntimeError(
                    f"Godot {detected_engine_version} requires Emscripten 6.0.1 or newer. "
                    "Detected: " + version_match.group(1) + ". Update the Emscripten SDK from Settings."
                )
            self.append_log("Emscripten " + version_match.group(1))

            if self.stop_requested.is_set():
                self.status = "stopped"
                return

            if self.custom_script:
                destination = self.source / "custom.py"
                shutil.copy2(self.custom_script, destination)
                self.append_log(f"Copied custom.py: {self.custom_script} -> {destination}")
            elif (self.source / "custom.py").is_file():
                self.append_log("WARNING: custom.py exists in the Godot source folder, but no custom script was selected. The existing file will be kept.")


            scons_entry = (
                "import sys; sys.path.insert(0, %r); "
                "from SCons.Script import main; "
                "from app.logic.engine_builder import _configure_scons_windows_spawn, _enable_scons_progress_output; "
                "_configure_scons_windows_spawn(); _enable_scons_progress_output(); main()"
            ) % str(scons_package_dir)
            args = [
                *CommandManager.python_command("-c", scons_entry),
                "platform=web", f"target={self.target}", "arch=wasm32",
                f"threads={'yes' if self.threads else 'no'}",
                f"-j{self.jobs}", f"build_profile={self.build_profile}",
            ]
            if self.keep_going:
                args.append("--keep-going")
            if self.explain_build:
                args.append("--debug=explain")
            self.command = args
            self.append_log("$ " + subprocess.list2cmdline(args))
            self.status = "running"

            self.process = CommandManager.start(
                args, cwd=self.source, env=build_env,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=(subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0),
                start_new_session=(os.name != "nt"),
            )
            # SCons progress uses carriage returns as well as newlines. readline()
            # waits for LF, so consume chunks and publish CR/LF records immediately.
            pending = bytearray()
            while True:
                chunk = self.process.stdout.read(4096)
                if not chunk:
                    break
                pending.extend(chunk)
                while True:
                    positions = [pos for pos in (pending.find(b"\n"), pending.find(b"\r")) if pos >= 0]
                    if not positions:
                        break
                    end = min(positions)
                    record = bytes(pending[:end])
                    separator = pending[end:end + 1]
                    del pending[:end + 1]
                    if separator == b"\r" and pending[:1] == b"\n":
                        del pending[:1]
                    decoded_record = decode_process_output(record)
                    if decoded_record.strip():
                        self.append_log(decoded_record)
            if pending:
                decoded_pending = decode_process_output(bytes(pending))
                if decoded_pending.strip():
                    self.append_log(decoded_pending)
            self.return_code = self.process.wait()
            if self.stop_requested.is_set():
                self.status = "stopped"
            elif self.return_code != 0:
                self.status = "error"
                self.append_log(f"Build failed with exit code {self.return_code}.")
            else:
                archive_suffix = "threads" if self.threads else "nothreads"
                expected_archive = self.output_dir / f"godot.web.{self.target}.wasm32.{archive_suffix}.zip"
                # Godot's Web templates include the threading mode in the archive filename.
                # Keep a compatibility fallback for source revisions using the older name.
                if not expected_archive.is_file():
                    legacy_archive = self.output_dir / f"godot.web.{self.target}.wasm32.zip"
                    if legacy_archive.is_file():
                        expected_archive = legacy_archive
                if not expected_archive.is_file() or expected_archive.stat().st_size == 0:
                    self.status = "error"
                    self.error = f"Build process exited with code 0, but expected output was not created: {expected_archive}"
                    self.append_log(f"ERROR: {self.error}")
                else:
                    if self.wasm_opt:
                        self._optimize_archive(expected_archive)
                    self.status = "success"
                    self.append_log(f"Build completed successfully: {expected_archive}")
        except Exception as exc:
            self.error = str(exc)
            self.status = "stopped" if self.stop_requested.is_set() else "error"
            self.append_log(f"ERROR: {exc}")
        finally:
            if self.process and self.process.poll() is None:
                CommandManager.terminate_tree(self.process)
                self.process.wait()
            CommandManager.close_process_job(self.process)


class EngineBuilder:
    _job = None
    _lock = threading.Lock()

    @classmethod
    def start(cls, source_path: str, emsdk_path: str, target: str,
              jobs: int, threads: bool = False, build_profile_name: str = "", profile_dir: str = "",
              custom_script_name: str = "", custom_dir: str = "",
              wasm_opt_path: str = "", apply_wasm_opt: bool = False,
              keep_going: bool = False, explain_build: bool = False,
              wasm_opt_level: str = "-Oz", wasm_opt_flags: list[str] | None = None):
        source = Path(source_path).expanduser().resolve()
        emsdk = Path(emsdk_path).expanduser().resolve()

        if not source.is_dir() or not (source / "SConstruct").is_file():
            raise ValueError("build_invalid_source")
        if not emsdk.is_dir():
            raise ValueError("build_invalid_emsdk")
        if target not in ("template_release", "template_debug"):
            raise ValueError("build_invalid_target")
        if not isinstance(jobs, int) or jobs < 1 or jobs > 128:
            raise ValueError("build_invalid_jobs")

        if not build_profile_name or Path(build_profile_name).name != build_profile_name:
            raise ValueError("build_profile_required")
        profile_folder = Path(profile_dir).expanduser().resolve()
        if not profile_dir or not profile_folder.is_dir():
            raise ValueError("build_invalid_profile_dir")
        build_profile = (profile_folder / build_profile_name).resolve()
        if build_profile.parent != profile_folder or not build_profile.is_file() or build_profile.suffix.lower() not in (".build", ".gdbuild"):
            raise ValueError("build_invalid_build_profile")

        custom_script = None
        if custom_script_name:
            if Path(custom_script_name).name != custom_script_name or not custom_script_name.endswith(".py"):
                raise ValueError("build_invalid_profile")
            custom_folder = Path(custom_dir).expanduser().resolve()
            if not custom_dir or not custom_folder.is_dir():
                raise ValueError("build_invalid_profile_dir")
            custom_script = (custom_folder / custom_script_name).resolve()
            if custom_script.parent != custom_folder or not custom_script.is_file():
                raise ValueError("build_invalid_profile")

        allowed_opt_levels = {"-Oz", "-Os", "-O3", "-O2", "-O1", "-O0"}
        allowed_wasm_flags = {
            "--converge", "--enable-exception-handling",
            "--enable-nontrapping-float-to-int", "--enable-bulk-memory-opt",
            "--strip-debug", "--strip-dwarf", "--strip-producers",
            "--remove-unused-module-elements", "--duplicate-function-elimination",
            "--memory-packing", "--enable-simd", "--enable-multivalue",
        }
        if wasm_opt_level not in allowed_opt_levels:
            raise ValueError("build_invalid_wasm_opt_level")
        if any(flag not in allowed_wasm_flags for flag in (wasm_opt_flags or [])):
            raise ValueError("build_invalid_wasm_opt_flags")

        wasm_opt = None
        if apply_wasm_opt:
            if not wasm_opt_path:
                raise ValueError("build_wasm_opt_path_required")
            selected_wasm_opt = Path(wasm_opt_path).expanduser().resolve()
            executable_name = "wasm-opt.exe" if os.name == "nt" else "wasm-opt"
            if selected_wasm_opt.is_dir():
                matches = sorted(selected_wasm_opt.rglob(executable_name))
                wasm_opt = matches[0] if matches else None
            else:
                wasm_opt = selected_wasm_opt if selected_wasm_opt.is_file() and selected_wasm_opt.name.lower() == executable_name.lower() else None
            if wasm_opt is None or not wasm_opt.is_file():
                raise ValueError("build_invalid_wasm_opt")

        with cls._lock:
            if cls._job and cls._job.status in ("starting", "running"):
                raise RuntimeError("build_already_running")
            job = BuildJob(
                source, emsdk, target, jobs, threads, build_profile, custom_script,
                wasm_opt, apply_wasm_opt, keep_going, explain_build,
                wasm_opt_level, wasm_opt_flags,
            )
            cls._job = job
            job.start()
            return job.snapshot()

    @classmethod
    def status(cls, job_id: str, offset: int = 0):
        with cls._lock:
            job = cls._job
        if not job or job.id != job_id:
            return None
        return job.snapshot(offset)

    @classmethod
    def stop(cls, job_id: str):
        with cls._lock:
            job = cls._job
        if not job or job.id != job_id:
            return None
        job.stop()
        return job.snapshot()
