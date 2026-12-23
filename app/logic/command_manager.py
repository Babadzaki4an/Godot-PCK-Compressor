"""Centralized, windowless launcher for external commands."""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Any


class CommandManager:
    """Owns process creation so GUI code never opens child console windows."""

    @staticmethod
    def _options(options: dict[str, Any]) -> dict[str, Any]:
        options = dict(options)
        if os.name == "nt":
            no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            options["creationflags"] = options.get("creationflags", 0) | no_window
        return options

    @classmethod
    def run(cls, command, **options):
        return subprocess.run(command, **cls._options(options))

    @classmethod
    def start(cls, command, **options):
        return subprocess.Popen(command, **cls._options(options))

    @staticmethod
    def open_path(path: str) -> None:
        """Open a path through the operating system shell without a console."""
        if os.name != "nt":
            raise OSError("Shell path opening is only used directly on Windows.")
        os.startfile(path)

    @staticmethod
    def python_command(*arguments: str) -> list[str]:
        """Run Python code in a headless worker when frozen with PyInstaller."""
        if getattr(sys, "frozen", False):
            return [sys.executable, "--command-worker", *map(str, arguments)]
        return [sys.executable, *map(str, arguments)]
