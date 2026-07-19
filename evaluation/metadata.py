import os
import platform
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path


def _package_version(package: str) -> str | None:
    try:
        return version(package)
    except Exception:
        return None


def detect_git_commit(project_root: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=project_root,
            capture_output=True,
            check=False,
            shell=False,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = result.stdout.strip()
    return commit if result.returncode == 0 and len(commit) == 40 else None


def detect_hardware() -> dict[str, object]:
    hardware: dict[str, object] = {
        "operating_system": platform.system() or None,
        "os_release": platform.release() or None,
        "machine": platform.machine() or None,
        "logical_cpu_count": os.cpu_count(),
    }
    try:
        import ctranslate2

        hardware["cuda_device_count"] = ctranslate2.get_cuda_device_count()
    except Exception:
        hardware["cuda_device_count"] = None
    return hardware


def collect_environment_metadata(project_root: Path) -> dict[str, object]:
    return {
        "git_commit": detect_git_commit(project_root),
        "application_version": _package_version("vietmeet-ai"),
        "python_version": sys.version.split()[0],
        "package_versions": {
            "faster-whisper": _package_version("faster-whisper"),
            "jiwer": _package_version("jiwer"),
        },
        "hardware": detect_hardware(),
    }
