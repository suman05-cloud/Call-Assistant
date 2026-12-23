"""Read-only, bounded checks. Does not install tools or download models."""
import concurrent.futures
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request


def command(name, args, fallback=None):
    executable = shutil.which(name)
    if not executable and fallback and Path(fallback).is_file():
        executable = fallback
    if not executable:
        return {"status": "NOT FOUND"}
    try:
        result = subprocess.run([executable, *args], capture_output=True, text=True, timeout=20)
        return {"path": executable, "exit_code": result.returncode,
                "stdout": result.stdout.strip(), "stderr": result.stderr.strip()}
    except subprocess.TimeoutExpired:
        return {"path": executable, "status": "TIMEOUT"}


def main():
    checks = {
        "python": (sys.executable, ["--version"], None),
        "flutter": ("flutter", ["--version"], None),
        "adb": ("adb", ["devices", "-l"], "D:/AndroidSDK/platform-tools/adb.exe"),
        "java": ("java", ["-version"], None),
        "docker": ("docker", ["version"], None),
        "compose": ("docker", ["compose", "version"], None),
        "gpu": ("nvidia-smi", ["--query-gpu=name,memory.total,driver_version", "--format=csv"], None),
    }
    with concurrent.futures.ThreadPoolExecutor() as pool:
        futures = {name: pool.submit(command, *args) for name, args in checks.items()}
        report = {name: future.result() for name, future in futures.items()}
    # Query the API rather than starting Ollama implicitly via its CLI.
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=5) as response:
            report["ollama"] = json.load(response)
    except Exception as error:
        report["ollama"] = {"status": "UNAVAILABLE", "detail": str(error)}
    if os.name == "nt":
        class Memory(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (name, ctypes.c_ulonglong) for name in
                ("total", "available", "page", "freepage", "virtual", "freevirtual", "extended")]
        memory = Memory()
        memory.length = ctypes.sizeof(memory)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
            report["physical_ram_gib"] = round(memory.total / 1024**3, 2)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
