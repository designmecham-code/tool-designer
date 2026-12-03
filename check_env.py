"""Environment verification script for UNSM Tool Designer."""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

REQUIRED_PACKAGES = [
    ("cadquery", "cadquery"),
    ("gmsh", "gmsh"),
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("ezdxf", "ezdxf"),
    ("reportlab", "reportlab"),
    ("matplotlib", "matplotlib"),
    ("streamlit", "streamlit"),
]


def check_python_package(import_name: str) -> tuple[bool, str]:
    """Attempt to import a package and return (ok, version_or_error)."""
    try:
        mod = importlib.import_module(import_name)
        version = getattr(mod, "__version__", None)
        if version is None:
            try:
                from importlib.metadata import version as pkg_version

                version = pkg_version(import_name)
            except Exception:
                version = "installed (version unknown)"
        return True, str(version)
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


def find_ccx_executable() -> Path | None:
    """Locate CalculiX (ccx) executable on PATH or standard install locations."""
    for name in ("ccx", "ccx.exe", "ccx_static", "ccx_static.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)

    search_roots = [
        Path(r"C:\CalculiX"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "CalculiX",
        Path(__file__).resolve().parent / "tools" / "calculix",
    ]
    for root in search_roots:
        if not root.exists():
            continue
        for exe_name in ("ccx.exe", "ccx_static.exe", "ccx"):
            for match in root.rglob(exe_name):
                if match.is_file():
                    return match
    return None


def check_ccx() -> tuple[bool, str]:
    """Check CalculiX availability and query its version string."""
    exe = find_ccx_executable()
    if exe is None:
        return False, "ccx executable not found in PATH or C:\\CalculiX / %LOCALAPPDATA%\\CalculiX"

    try:
        proc = subprocess.run(
            [str(exe), "-v"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = (proc.stdout or proc.stderr or "").strip().splitlines()
        first_line = out[0] if out else f"exit={proc.returncode}"
        return True, f"{exe} ({first_line})"
    except Exception as exc:
        return False, f"Found {exe} but failed to execute: {exc}"


def main() -> int:
    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    print("-" * 72)

    all_ok = True
    for display_name, import_name in REQUIRED_PACKAGES:
        ok, info = check_python_package(import_name)
        status = "OK" if ok else "MISSING"
        if not ok:
            all_ok = False
        print(f"[{status:7s}] {display_name:<14s} -> {info}")

    ccx_ok, ccx_info = check_ccx()
    if not ccx_ok:
        all_ok = False
    print(f"[{'OK' if ccx_ok else 'MISSING':7s}] {'ccx (CalculiX)':<14s} -> {ccx_info}")
    print("-" * 72)

    if all_ok:
        print("Environment check PASSED: all required dependencies are ready.")
        return 0
    print("Environment check FAILED: some dependencies are missing.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
