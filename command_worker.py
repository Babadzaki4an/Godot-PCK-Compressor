"""Console-only Python worker bundled separately from the GUI executable."""
from __future__ import annotations
import os, runpy, sys

def _attach_streams() -> None:
    if os.name != "nt":
        return
    import ctypes, msvcrt
    kernel32 = ctypes.windll.kernel32
    kernel32.GetStdHandle.restype = ctypes.c_void_p
    kernel32.GetStdHandle.argtypes = [ctypes.c_ulong]
    handles = {name: kernel32.GetStdHandle(value) for name, value in (("stdin", -10), ("stdout", -11), ("stderr", -12))}
    invalid = ctypes.c_void_p(-1).value
    for name in ("stdin", "stdout"):
        handle = handles[name]
        if not handle or handle == invalid:
            continue
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_TEXT)
            setattr(sys, name, os.fdopen(fd, "r" if name == "stdin" else "w", encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            pass
    if handles["stderr"] and handles["stderr"] == handles["stdout"]:
        sys.stderr = sys.stdout
    elif handles["stderr"] and handles["stderr"] != invalid:
        try:
            fd = msvcrt.open_osfhandle(handles["stderr"], os.O_TEXT)
            sys.stderr = os.fdopen(fd, "w", encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass

def main() -> None:
    _attach_streams()
    args = sys.argv[1:]
    if not args:
        raise SystemExit("Missing Python worker command")
    if args[0] == "-c":
        if len(args) < 2:
            raise SystemExit("Missing Python command")
        code, script_args = args[1], args[2:]
        sys.argv = ["-c", *script_args]
        namespace = {"__name__": "__main__", "__file__": "<string>"}
        exec(compile(code, "<string>", "exec"), namespace)
    elif args[0] == "-m":
        if len(args) < 2:
            raise SystemExit("Missing module name")
        module, module_args = args[1], args[2:]
        sys.argv = [module, *module_args]
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    else:
        raise SystemExit("Unsupported worker command: " + args[0])

if __name__ == "__main__":
    main()
