#!/usr/bin/python3 -I
"""Keep every Wayland session outside GDM's paired desktops behind the session gate.

GDM takes the first session file of an id along the system data directories,
and /usr/local/share precedes /usr/share. For each id outside GDM's paired
desktops and the Kiosk Station, this writes a marked copy to /usr/local/share
whose Exec starts the gate. Only marked files are ever changed or removed;
SDDM's remembered path to a removed copy is pointed back to its original. Runs
as root from oh-no-parent-control-session-gate.service, in GDM's environment.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
import syslog

sys.path.append("/usr/lib/oh-no-parent-control/broker")
from oh_no_parent_control.desktops import SDDM, UNGATED_DESKTOPS, default_login_manager  # noqa: E402

GATE = "/usr/libexec/oh-no-parent-control-session-gate"
MARKER = "X-Oh-No-Parent-Control-Gate=true"
OVERRIDE_ROOT = Path("/usr/local/share")
SESSIONS = "wayland-sessions"
GROUP = "[Desktop Entry]"
GNOME_KIOSK_EXAMPLES = frozenset({"gnome-kiosk-script-wayland", "org.gnome.Kiosk.SearchApp.Session"})
SDDM_STATE = Path("/var/lib/sddm/state.conf")
MAX_SDDM_STATE = 64 * 1024


def data_dirs() -> list[Path]:
    """GLib's g_get_system_data_dirs() order, as GDM reads it."""
    value = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share/:/usr/share/"
    return list(dict.fromkeys(Path(item) for item in value.split(":") if item.startswith("/")))


def read(path: Path) -> str:
    """The file's exact bytes as text, independent of the locale."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def is_marked(path: Path) -> bool:
    try:
        return MARKER in read(path).split("\n")
    except OSError:
        return False


def entry_value(lines: list[str], key: str) -> str | None:
    group = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            group = stripped
        elif group == GROUP and stripped.partition("=")[0].strip() == key:
            return stripped.partition("=")[2].strip()
    return None


def gated(text: str, *, no_display: bool = False) -> str | None:
    """The original entry with the gate before its command, or None if nothing to gate."""
    lines = text.removesuffix("\n").split("\n")
    command = entry_value(lines, "Exec")
    if not command or entry_value(lines, "Hidden") == "true":
        return None
    additions = [MARKER]
    if no_display:
        additions.append("NoDisplay=true")
    result, group = [], None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("["):
            if group == GROUP:
                result.extend(additions)
            group = stripped
        elif group == GROUP:
            key = stripped.partition("=")[0].strip()
            if key == "Exec":
                line = f"Exec={GATE} {command}"
            elif no_display and key == "NoDisplay":
                continue
        result.append(line)
    if group == GROUP:
        result.extend(additions)
    return "\n".join(result) + "\n"


def desired(directories: list[Path]) -> dict[str, str]:
    """Override text by id, for each id whose effective file is not ours."""
    overrides = OVERRIDE_ROOT / SESSIONS
    found: dict[str, Path] = {}
    for directory in directories:
        for path in sorted((directory / SESSIONS).glob("*.desktop")):
            identifier = path.name.removesuffix(".desktop")
            if identifier in found or identifier in UNGATED_DESKTOPS:
                continue
            if path.parent == overrides and is_marked(path):
                continue
            found[identifier] = path
    # SDDM remembers an absolute path. Moving Plasma to the override
    # directory invalidates that choice, so the first visible entry wins.
    # Both GNOME Kiosk examples sort before Plasma on a stock install.
    hide_examples = not SDDM.desktops.isdisjoint(found) and default_login_manager() is SDDM
    result = {}
    for identifier, path in found.items():
        # A file at or before our override directory cannot be shadowed.
        if OVERRIDE_ROOT not in directories or directories.index(path.parent.parent) <= directories.index(OVERRIDE_ROOT):
            syslog.syslog(syslog.LOG_WARNING,
                          f"onpc.session-gate sync outcome=not-gated session={identifier}")
            continue
        try:
            text = gated(read(path), no_display=hide_examples and identifier in GNOME_KIOSK_EXAMPLES)
        except OSError:  # GDM skips an unreadable file too.
            syslog.syslog(syslog.LOG_WARNING,
                          f"onpc.session-gate sync outcome=unreadable session={identifier}")
            continue
        if text is not None:
            result[identifier] = text
    return result


def write(path: Path, text: str, *, mode: int = 0o644, owner: tuple[int, int] | None = None):
    temporary = path.with_name("." + path.name + ".partial")
    temporary.unlink(missing_ok=True)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            if owner is not None:
                os.fchown(stream.fileno(), *owner)
            os.fchmod(stream.fileno(), mode)  # Exact, whatever the caller's umask.
            stream.write(text.encode("utf-8", "surrogateescape"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def sync(directories: list[Path], *, remove=False):
    overrides = OVERRIDE_ROOT / SESSIONS
    wanted = {} if remove else desired(directories)
    if wanted:
        overrides.mkdir(mode=0o755, parents=True, exist_ok=True)
    for identifier, text in wanted.items():
        path = overrides / f"{identifier}.desktop"
        if path.is_symlink() or (path.exists() and not is_marked(path)):
            continue  # Administrator file; desired() already reported it.
        if not path.exists() or read(path) != text:
            write(path, text)
    removed = {}
    for path in overrides.glob("*.desktop") if overrides.is_dir() else ():
        if path.name.removesuffix(".desktop") not in wanted and not path.is_symlink() and is_marked(path):
            path.unlink()
            original = next((directory / SESSIONS / path.name for directory in directories
                             if directory != OVERRIDE_ROOT and (directory / SESSIONS / path.name).is_file()), None)
            if original is not None:
                removed[path] = original
    if removed:
        remember_originals(removed)
    if remove and overrides.is_dir() and not any(overrides.iterdir()):
        overrides.rmdir()


def remember_originals(removed: dict[Path, Path]):
    """Point SDDM's remembered session from a deleted copy to its original file.

    SDDM remembers the last session by path. When that file is gone it starts
    the first visible session instead, which can be a GNOME Kiosk example.
    Best effort: an unreadable or unusual state file is left alone.
    """
    try:
        fd = os.open(SDDM_STATE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            data = stream.read(MAX_SDDM_STATE + 1) if stat.S_ISREG(info.st_mode) else b""
        if len(data) > MAX_SDDM_STATE:
            raise OSError("oversized SDDM state")
        text = data.decode("utf-8", "surrogateescape")
        lines, section = text.split("\n"), None
        for index, line in enumerate(lines):
            stripped = line.strip()
            if stripped.startswith("["):
                section = stripped
                continue
            key, equals, value = stripped.partition("=")
            if section == "[Last]" and equals and key.strip() == "Session" and Path(value.strip()) in removed:
                lines[index] = f"Session={removed[Path(value.strip())]}"
        if "\n".join(lines) != text:
            write(SDDM_STATE, "\n".join(lines), mode=info.st_mode & 0o777, owner=(info.st_uid, info.st_gid))
    except FileNotFoundError:
        return
    except OSError:
        syslog.syslog(syslog.LOG_WARNING, "onpc.session-gate sync outcome=sddm-state-unchanged")


def stamps(directories: list[Path]) -> list[int | None]:
    result = []
    for directory in directories:
        try:
            result.append((directory / SESSIONS).stat().st_mtime_ns)
        except OSError:
            result.append(None)
    return result


def main(arguments: list[str]) -> int:
    if arguments not in ([], ["--remove"]):
        print("usage: oh-no-parent-control-session-gate-sync [--remove]", file=sys.stderr)
        return 2
    directories = data_dirs()
    if arguments:
        sync(directories, remove=True)
        return 0
    # The watch is off while this runs: repeat until no session directory
    # changed meanwhile, so a desktop being installed now is not missed.
    for _attempt in range(5):
        before = stamps(directories)
        sync(directories)
        if stamps(directories) == before:
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
