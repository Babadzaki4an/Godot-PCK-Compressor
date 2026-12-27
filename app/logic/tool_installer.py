"""Download and install the build tools used by the Godot WebAssembly builder."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import urllib.request
import uuid
import zipfile
from pathlib import Path

from app.logic.command_manager import CommandManager
from app.utils.process_output import decode_process_output


EMSDK_ZIP_URL = "https://codeload.github.com/emscripten-core/emsdk/zip/refs/heads/main"
EMSCRIPTEN_VERSION = "7.0.5"
SCONS_VERSION = "4.11.1"
GITHUB_HEADERS = {"User-Agent": "Godot-PCK-Compressor", "Accept": "application/vnd.github+json"}


def get_scons_packages_dir() -> Path:
    """Return the app-managed Python package directory shared by installer and builder."""
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
        return base / "GodotPCKCompressor" / "python-packages"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "GodotPCKCompressor" / "python-packages"
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "godot-pck-compressor" / "python-packages"


def add_scons_packages_to_env(env: dict[str, str]) -> dict[str, str]:
    """Add the managed SCons target without discarding the caller's other import paths."""
    package_dir = str(get_scons_packages_dir())
    current = env.get("PYTHONPATH", "")
    entries = [entry for entry in current.split(os.pathsep) if entry]
    if package_dir not in entries:
        entries.insert(0, package_dir)
    env["PYTHONPATH"] = os.pathsep.join(entries)
    return env


class InstallJob:
    def __init__(self, tool: str, destination: Path, version: str = "4.8-stable"):
        self.id = uuid.uuid4().hex
        self.tool = tool
        self.destination = destination
        self.version = version
        self.status = "starting"
        self.progress = 0
        self.message = "Preparing installation"
        self.error = ""
        self.result_path = ""
        self.cancel_event = threading.Event()
        self.process = None
        self.process_lock = threading.Lock()
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def check_cancelled(self):
        if self.cancel_event.is_set():
            raise InterruptedError("Installation cancelled by user.")

    def cancel(self):
        self.cancel_event.set()
        with self.process_lock:
            process = self.process
        if process and process.poll() is None:
            try:
                CommandManager.terminate_tree(process)
            except OSError:
                pass
        self.update("install_cancel_requested")

    def update(self, message: str, progress: int | None = None):
        with self.lock:
            self.message = message
            if progress is not None:
                self.progress = max(0, min(100, int(progress)))

    def snapshot(self):
        with self.lock:
            return {
                "ok": True, "id": self.id, "tool": self.tool,
                "status": self.status, "progress": self.progress,
                "message": self.message, "error": self.error,
                "result_path": self.result_path,
            }

    def start(self):
        self.thread.start()
        return self.snapshot()

    def _download(self, url: str, target: Path):
        request = urllib.request.Request(url, headers=GITHUB_HEADERS)
        with urllib.request.urlopen(request, timeout=60) as response, target.open("wb") as output:
            total = int(response.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                self.check_cancelled()
                chunk = response.read(256 * 1024)
                if not chunk:
                    break
                output.write(chunk)
                downloaded += len(chunk)
                downloaded_mb = downloaded / (1024 * 1024)
                if total:
                    total_mb = max(1, total // (1024 * 1024))
                    percent = min(100, int(downloaded * 100 / total))
                    self.update(
                        f"install_downloading|{downloaded_mb:.1f}|{total_mb}|{percent}",
                        min(45, int(downloaded * 45 / total))
                    )
                else:
                    # Some codeload responses are chunked and omit Content-Length.
                    # Report real bytes received and let the UI show indeterminate progress.
                    self.update(f"install_downloading|{downloaded_mb:.1f}|?|")
        if not target.is_file() or target.stat().st_size == 0:
            raise RuntimeError("The downloaded archive is empty.")

    @staticmethod
    def _safe_zip_extract(archive: zipfile.ZipFile, destination: Path):
        root = destination.resolve()
        for item in archive.infolist():
            target = (destination / item.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError("Archive contains an unsafe path.")
        archive.extractall(destination)

    @staticmethod
    def _safe_tar_extract(archive: tarfile.TarFile, destination: Path):
        root = destination.resolve()
        for item in archive.getmembers():
            target = (destination / item.name).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError("Archive contains an unsafe path.")
            if item.issym() or item.islnk():
                link = (target.parent / item.linkname).resolve()
                if link != root and root not in link.parents:
                    raise RuntimeError("Archive contains an unsafe link.")
        archive.extractall(destination)

    def _git(self, *args: str, timeout: int = 1800):
        self.check_cancelled()
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        if self.destination.exists():
            count = int(env.get("GIT_CONFIG_COUNT", "0") or 0)
            env[f"GIT_CONFIG_KEY_{count}"] = "safe.directory"
            env[f"GIT_CONFIG_VALUE_{count}"] = self.destination.resolve().as_posix()
            env["GIT_CONFIG_COUNT"] = str(count + 1)
        process = CommandManager.start(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, bufsize=0)
        with self.process_lock:
            self.process = process
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            self.check_cancelled()
            decoded_stdout = decode_process_output(stdout or b"").strip()
            decoded_stderr = decode_process_output(stderr or b"").strip()
            if process.returncode:
                details = decoded_stderr or decoded_stdout
                raise RuntimeError(details[-3500:] or f"git {args} failed with exit code {process.returncode}")
            return decoded_stdout, decoded_stderr
        except Exception:
            if process.poll() is None:
                CommandManager.terminate_tree(process)
                process.wait()
            raise
        finally:
            with self.process_lock:
                if self.process is process:
                    self.process = None
            CommandManager.close_process_job(process)
    def _git_fetch_with_progress(self, tag: str):
        command = ["git", "-C", str(self.destination), "fetch", "--depth", "1",
                   "--progress", "origin", "tag", tag]
        git_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        count = int(git_env.get("GIT_CONFIG_COUNT", "0") or 0)
        git_env[f"GIT_CONFIG_KEY_{count}"] = "safe.directory"
        git_env[f"GIT_CONFIG_VALUE_{count}"] = self.destination.resolve().as_posix()
        git_env["GIT_CONFIG_COUNT"] = str(count + 1)
        process = CommandManager.start(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env=git_env, bufsize=0
        )
        output = bytearray()
        last_percent = -1
        with self.process_lock:
            self.process = process
        while True:
            self.check_cancelled()
            chunk = process.stdout.read(4096)
            if not chunk:
                break
            output.extend(chunk)
            for match in re.findall(rb"(\d{1,3})%", chunk):
                percent = min(100, int(match))
                if percent != last_percent:
                    last_percent = percent
                    self.update(f"install_godot_fetch|{percent}", 10 + int(percent * 0.76))
        return_code = process.wait(timeout=1800)
        with self.process_lock:
            if self.process is process:
                self.process = None
        CommandManager.close_process_job(process)
        self.check_cancelled()
        decoded = decode_process_output(output).strip()
        if return_code:
            raise RuntimeError(decoded[-3500:] or f"git fetch failed with exit code {return_code}")

    def _install_godot(self, work: Path):
        if not self.version or len(self.version) > 80 or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-" for ch in self.version):
            raise RuntimeError("Invalid Godot version/tag.")
        self.destination.parent.mkdir(parents=True, exist_ok=True)
        if self.destination.exists() and any(self.destination.iterdir()):
            if not (self.destination / ".git").exists() or not (self.destination / "SConstruct").is_file():
                raise RuntimeError("The selected folder is occupied but is not a Git clone of Godot. Choose the existing Godot source folder or an empty folder.")
            remote, _ = self._git("-C", str(self.destination), "remote", "get-url", "origin", timeout=20)
            normalized_remote = remote.lower().removesuffix(".git").rstrip("/")
            if normalized_remote not in ("https://github.com/godotengine/godot", "git@github.com:godotengine/godot"):
                raise RuntimeError("The selected Git folder is not the official godotengine/godot repository.")
            changes, _ = self._git("-C", str(self.destination), "status", "--porcelain", timeout=20)
            if changes:
                raise RuntimeError("Godot source folder has local changes. Commit or stash them before switching versions; nothing was overwritten.")
            self.update("install_godot_update", 5)
            self._git_fetch_with_progress(self.version)
            self.update("install_godot_checkout", 90)
            self._git("-C", str(self.destination), "checkout", "--detach", self.version, timeout=120)
        else:
            self.update("install_godot_clone", 2)
            self._git(
                "clone", "--depth", "1", "--branch", self.version,
                "https://github.com/godotengine/godot.git", str(self.destination),
                timeout=1800,
            )
        self._git("-C", str(self.destination), "rev-parse", "--verify", "HEAD", timeout=20)
        describe, _ = self._git("-C", str(self.destination), "describe", "--tags", "--exact-match", timeout=20)
        if not (self.destination / ".git").exists() or not (self.destination / "SConstruct").is_file() or describe != self.version:
            raise RuntimeError("Godot source checkout finished, but the selected Git tag or SConstruct could not be verified.")
        self.result_path = str(self.destination)
        self.update("install_godot_done", 100)

    def _install_scons(self):
        package_dir = get_scons_packages_dir()
        package_dir.mkdir(parents=True, exist_ok=True)
        self.update("install_scons_lookup", 5)
        request = urllib.request.Request(
            f"https://pypi.org/pypi/SCons/{SCONS_VERSION}/json",
            headers={"User-Agent": "Godot-PCK-Compressor"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            metadata = json.load(response)
        wheel = next((item for item in metadata.get("urls", [])
                      if item.get("filename", "").lower().endswith("-py3-none-any.whl")), None)
        if not wheel or not wheel.get("url"):
            raise RuntimeError(f"No universal Python wheel was found for SCons {SCONS_VERSION}.")

        staging = Path(tempfile.mkdtemp(prefix="scons-staging-", dir=str(package_dir.parent)))
        try:
            archive_path = staging / f"scons-{SCONS_VERSION}.whl"
            self.update("install_scons_downloading", 25)
            self._download(wheel["url"], archive_path)
            self.update("install_scons_extracting", 75)
            with zipfile.ZipFile(archive_path) as archive:
                self._safe_zip_extract(archive, staging)
            if not (staging / "SCons" / "__init__.py").is_file():
                raise RuntimeError("The staged SCons wheel is incomplete.")
            self.update("install_scons_verifying", 88)
            verify_code = "import sys; sys.path.insert(0, %r); import SCons; print(SCons.__version__)" % str(staging)
            env = os.environ.copy()
            for variable in ("PYTHONHOME", "PYTHONPATH", "PYTHONEXECUTABLE", "PYTHONUSERBASE"):
                env.pop(variable, None)
            env.update({"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
            verify = CommandManager.run(CommandManager.python_command("-c", verify_code), capture_output=True, timeout=30, env=env)
            verified = decode_process_output((verify.stdout or b"") + (verify.stderr or b"")).strip()
            if verify.returncode or SCONS_VERSION not in verified:
                raise RuntimeError("Staged SCons verification failed: " + verified[-2500:])

            backup = Path(tempfile.mkdtemp(prefix="scons-backup-", dir=str(package_dir.parent)))
            try:
                old_items = [package_dir / "SCons", *package_dir.glob("scons-*.dist-info")]
                for item in old_items:
                    if item.exists():
                        shutil.move(str(item), str(backup / item.name))
                new_items = [staging / "SCons", *staging.glob("scons-*.dist-info")]
                for item in new_items:
                    if item.exists():
                        shutil.move(str(item), str(package_dir / item.name))
            except Exception:
                for item in [package_dir / "SCons", *package_dir.glob("scons-*.dist-info")]:
                    if item.exists():
                        shutil.rmtree(item, ignore_errors=True) if item.is_dir() else item.unlink(missing_ok=True)
                for item in backup.iterdir():
                    shutil.move(str(item), str(package_dir / item.name))
                raise
            finally:
                shutil.rmtree(backup, ignore_errors=True)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        self.result_path = str(package_dir)
        self.update("install_scons_done", 100)
    def _install_emsdk(self, work: Path):
        self.destination.mkdir(parents=True, exist_ok=True)
        script = self.destination / ("emsdk.bat" if os.name == "nt" else "emsdk")
        if not script.is_file():
            if any(self.destination.iterdir()):
                raise RuntimeError(
                    f"The selected folder is not an Emscripten SDK folder: {self.destination}. "
                    "Choose an empty folder or the existing emsdk root."
                )
            archive_path = work / "emsdk.zip"
            self.update("install_emsdk_download_repo", 1)
            self._download(EMSDK_ZIP_URL, archive_path)
            self.update("install_emsdk_extract_repo", 46)
            staging = work / "emsdk-extracted"
            staging.mkdir()
            with zipfile.ZipFile(archive_path) as archive:
                self._safe_zip_extract(archive, staging)
            roots = [p for p in staging.iterdir() if p.is_dir()]
            if len(roots) != 1:
                raise RuntimeError("Unexpected emsdk archive structure.")
            shutil.copytree(roots[0], self.destination, dirs_exist_ok=True)
            script = self.destination / ("emsdk.bat" if os.name == "nt" else "emsdk")
        if not script.is_file():
            raise RuntimeError("emsdk launcher was not found after extraction.")
        self.update("install_emsdk_toolchain", 48)
        if os.name == "nt":
            # Use the same cmd.exe invocation style as the working build launcher.
            # Passing a quoted BAT path as an argv token makes cmd try to execute
            # the quote characters as part of the command name.
            commands = [
                f'call "{script}" update',
                f'call "{script}" install {EMSCRIPTEN_VERSION}',
                f'call "{script}" activate {EMSCRIPTEN_VERSION}',
            ]
        else:
            commands = [
                ["bash", str(script), "update"],
                ["bash", str(script), "install", EMSCRIPTEN_VERSION],
                ["bash", str(script), "activate", EMSCRIPTEN_VERSION],
            ]
        step_names = ("update", "install", "activate")
        step_ranges = ((48, 58), (60, 88), (90, 96))
        for index, command in enumerate(commands):
            step = step_names[index]
            start_progress, end_progress = step_ranges[index]
            self.update(f"install_emsdk_step|{step}|", start_progress)
            process = CommandManager.start(
                command, cwd=self.destination, shell=(os.name == "nt"),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1",
                     "EMSDK_PROGRESS": "1"},
                bufsize=0
            )
            with self.process_lock:
                self.process = process
            output_tail = bytearray()
            pending = bytearray()
            last_line = ""
            try:
                # emsdk reports download progress with carriage returns as well as newlines.
                while True:
                    self.check_cancelled()
                    chunk = process.stdout.read1(4096) if hasattr(process.stdout, "read1") else process.stdout.read(4096)
                    if not chunk:
                        if process.poll() is not None:
                            break
                        continue
                    output_tail.extend(chunk)
                    if len(output_tail) > 16000:
                        del output_tail[:-12000]
                    pending.extend(chunk)
                    while b"\n" in pending or b"\r" in pending:
                        positions = [p for p in (pending.find(b"\n"), pending.find(b"\r")) if p >= 0]
                        split_at = min(positions)
                        raw_line = bytes(pending[:split_at])
                        del pending[:split_at + 1]
                        line = decode_process_output(raw_line).strip()
                        if not line:
                            continue
                        last_line = " ".join(line.split())[-220:]
                        percentages = re.findall(r"(?<!\d)(\d{1,3})%", line)
                        if percentages:
                            percent = max(0, min(100, int(percentages[-1])))
                            progress = start_progress + int((end_progress - start_progress) * percent / 100)
                            self.update(f"install_emsdk_step|{step}|{last_line}", progress)
                        else:
                            self.update(f"install_emsdk_step|{step}|{last_line}")
                    # Update even before a line terminator arrives.
                    partial = decode_process_output(pending).strip()
                    percentages = re.findall(r"(?<!\d)(\d{1,3})%", partial)
                    if percentages:
                        percent = max(0, min(100, int(percentages[-1])))
                        progress = start_progress + int((end_progress - start_progress) * percent / 100)
                        self.update(f"install_emsdk_step|{step}|{' '.join(partial.split())[-220:]}", progress)
                if pending:
                    line = decode_process_output(pending).strip()
                    if line:
                        last_line = " ".join(line.split())[-220:]
                        self.update(f"install_emsdk_step|{step}|{last_line}")
                return_code = process.wait(timeout=30)
            except Exception:
                CommandManager.terminate_tree(process)
                process.wait()
                raise
            finally:
                CommandManager.close_process_job(process)
            with self.process_lock:
                self.process = None
            self.check_cancelled()
            if return_code:
                output = decode_process_output(output_tail).strip()
                raise RuntimeError(output[-3500:] or f"emsdk {step} failed with exit code {return_code}")
            self.update(f"install_emsdk_step|{step}|{last_line}", end_progress)
        env_name = "emsdk_env.bat" if os.name == "nt" else "emsdk_env.sh"
        if not (self.destination / env_name).is_file():
            raise RuntimeError(f"{env_name} was not found after installation.")
        self.result_path = str(self.destination)

    def _install_binaryen(self):
        executable = "wasm-opt.exe" if os.name == "nt" else "wasm-opt"
        self.destination.mkdir(parents=True, exist_ok=True)
        existing = list(self.destination.rglob(executable))
        if existing:
            self.result_path = str(existing[0].parent)
            self.update("install_wasm_done", 100)
            return
        if any(self.destination.iterdir()):
            raise RuntimeError(
                f"The selected Binaryen folder is not empty and does not contain {executable}: {self.destination}"
            )
        self.update("install_wasm_lookup", 2)
        # GitHub's release HTML loads asset links dynamically, so scraping hrefs
        # from /releases/latest is unreliable. Binaryen uses predictable asset names.
        release_page = urllib.request.Request(
            "https://github.com/WebAssembly/binaryen/releases/latest",
            headers={"User-Agent": "Mozilla/5.0 Godot-PCK-Compressor"}
        )
        with urllib.request.urlopen(release_page, timeout=30) as response:
            release_url = response.geturl()
        tag_match = re.search(r"/tag/(version_\d+(?:\.[A-Za-z0-9._-]+)?)", release_url)
        if not tag_match:
            raise RuntimeError(f"Could not determine the latest Binaryen release tag from: {release_url}")
        tag = tag_match.group(1)
        version_match = re.match(r"version_(\d+)", tag)
        if not version_match:
            raise RuntimeError(f"Unrecognized Binaryen release tag: {tag}")
        version = version_match.group(1)
        if os.name == "nt":
            platform_name = "x86_64-windows"
        elif sys.platform == "darwin":
            platform_name = "x86_64-macos" if sys.maxsize > 2**32 else "arm64-macos"
        else:
            platform_name = "x86_64-linux" if sys.maxsize > 2**32 else "aarch64-linux"
        asset_name = f"binaryen-{tag}-{platform_name}.tar.gz"
        asset_url = f"https://github.com/WebAssembly/binaryen/releases/download/{tag}/{asset_name}"
        archive_path = self.destination.parent / (asset_name + ".download")
        try:
            self.update(f"Downloading Binaryen {tag}", 5)
            self._download(asset_url, archive_path)
            self.update("install_wasm_extract", 55)
            if zipfile.is_zipfile(archive_path):
                with zipfile.ZipFile(archive_path) as archive:
                    self._safe_zip_extract(archive, self.destination)
            else:
                with tarfile.open(archive_path, "r:gz") as archive:
                    self._safe_tar_extract(archive, self.destination)
        finally:
            archive_path.unlink(missing_ok=True)
        executable = "wasm-opt.exe" if os.name == "nt" else "wasm-opt"
        matches = list(self.destination.rglob(executable))
        if not matches:
            raise RuntimeError("Binaryen was extracted, but wasm-opt was not found.")
        self.result_path = str(matches[0].parent)

    def _run(self):
        self.status = "running"
        try:
            with tempfile.TemporaryDirectory(prefix="godot-tools-") as temp:
                work = Path(temp)
                if self.tool == "godot":
                    self._install_godot(work)
                elif self.tool == "scons":
                    self._install_scons()
                elif self.tool == "emsdk":
                    self._install_emsdk(work)
                elif self.tool == "wasm_opt":
                    self._install_binaryen()
                else:
                    raise RuntimeError("Unsupported tool.")
            self.status = "success"
            self.progress = 100
            self.message = "install_done"
        except InterruptedError as exc:
            self.status = "cancelled"
            self.error = str(exc)
            self.message = "install_cancelled"
        except Exception as exc:
            self.status = "error"
            self.error = f"{type(exc).__name__}: {exc}"
            self.message = "Installation failed"
        finally:
            with self.process_lock:
                process = self.process
                self.process = None
            if process:
                if process.poll() is None:
                    CommandManager.terminate_tree(process)
                    process.wait()
                CommandManager.close_process_job(process)


class ToolInstaller:
    _jobs: dict[str, InstallJob] = {}
    _lock = threading.Lock()
    _tools = {"godot", "scons", "emsdk", "wasm_opt"}

    @classmethod
    def start(cls, tool: str, destination: str = "", version: str = "4.8-stable"):
        if tool not in cls._tools:
            raise ValueError("Unsupported tool.")
        if tool != "scons" and (not destination or not destination.strip()):
            raise ValueError("Choose a destination folder first.")
        path = Path(destination).expanduser().resolve() if destination and destination.strip() else Path(sys.prefix)
        with cls._lock:
            active = next((job for job in cls._jobs.values()
                           if job.tool == tool and job.status in ("starting", "running")), None)
            if active:
                return active.snapshot()
            job = InstallJob(tool, path, version)
            cls._jobs[job.id] = job
            job.start()
            return job.snapshot()

    @classmethod
    def status(cls, job_id: str):
        with cls._lock:
            job = cls._jobs.get(job_id)
        return job.snapshot() if job else None

    @classmethod
    def cancel(cls, job_id: str):
        with cls._lock:
            job = cls._jobs.get(job_id)
        if not job:
            return None
        if job.status in ("starting", "running"):
            job.cancel()
        return job.snapshot()
