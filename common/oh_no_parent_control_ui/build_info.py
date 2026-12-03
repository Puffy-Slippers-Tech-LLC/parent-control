"""Source identity shared by About and structured startup diagnostics."""

from pathlib import Path
import re
import subprocess


COMMIT_ID = re.compile(r"[0-9a-f]{40}")
SOURCE_DATA_DIR = Path(__file__).resolve().parents[2] / "data"
INSTALLED_DATA_DIR = Path("/usr/share/oh-no-parent-control")


def data_dir() -> Path:
    # Source-run frontends must not mix checkout code with an older installation.
    # Packaged modules have no adjacent data directory and use the installed assets.
    return SOURCE_DATA_DIR if SOURCE_DATA_DIR.is_dir() else INSTALLED_DATA_DIR


def source_commit() -> str | None:
    data_dir_path = data_dir()
    try:
        commit = (data_dir_path / "source-commit").read_text(encoding="ascii").strip()
        if COMMIT_ID.fullmatch(commit):
            return commit
        # Only source-run processes may look up Git metadata for an unstamped file.
        if (commit == "$Format:%H$" and data_dir_path == SOURCE_DATA_DIR
                and (SOURCE_DATA_DIR.parent / ".git").exists()):
            commit = subprocess.check_output(
                ["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=SOURCE_DATA_DIR.parent,
                stderr=subprocess.DEVNULL, text=True, timeout=2,
            ).strip()
            if COMMIT_ID.fullmatch(commit):
                return commit
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None
