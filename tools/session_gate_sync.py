#!/usr/bin/python3 -I
"""Keep Wayland entries behind the session gate for the configured manager.

The local session directory takes precedence over the vendor one. GDM keeps
its own station entry and native GNOME entries. For other entries, write
a marked local copy whose Exec starts the gate. Only marked files are
changed or removed. A removed SDDM choice is pointed back to the vendor entry.
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
import syslog

sys.path.append("/usr/lib/oh-no-parent-control/broker")
from oh_no_parent_control import sddm_gate  # noqa: E402
from oh_no_parent_control.desktops import GDM, GDM_UNGATED_DESKTOPS, KIOSK_DESKTOP, default_login_manager  # noqa: E402

GATE = "/usr/libexec/oh-no-parent-control-session-gate"
MARKER = "X-Oh-No-Parent-Control-Gate=true"
OVERRIDE_ROOT = Path("/usr/local/share")
SESSIONS = "wayland-sessions"
GDM_STATION = Path("/usr/share/gdm/greeter/wayland-sessions") / f"{KIOSK_DESKTOP}.desktop"
GROUP = "[Desktop Entry]"


def data_dirs() -> list[Path]:
    """GLib's g_get_system_data_dirs() order, as GDM reads it."""
    value = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share/:/usr/share/"
    return list(dict.fromkeys(Path(item) for item in value.split(":") if item.startswith("/")))


def read(path: Path) -> str:
    """The file's exact bytes as text, independent of the locale."""
    return path.read_bytes().decode("utf-8", "surrogateescape")


def is_marked(path: Path, *, strict: bool = False) -> bool:
    try:
        return stat.S_ISREG(path.lstat().st_mode) and MARKER in read(path).split("\n")
    except FileNotFoundError:
        return False
    except OSError:
        if strict:
            raise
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
    """Override text by id, derived from the effective source entry."""
    overrides = OVERRIDE_ROOT / SESSIONS
    manager = default_login_manager()
    ungated = GDM_UNGATED_DESKTOPS if manager.unit == GDM.unit else {KIOSK_DESKTOP}
    found: dict[str, Path] = {}
    for directory in directories:
        for path in sorted((directory / SESSIONS).glob("*.desktop")):
            identifier = path.name.removesuffix(".desktop")
            if identifier in found or identifier in ungated:
                continue
            if path.parent == overrides and is_marked(path):
                continue
            found[identifier] = path
    hidden_sessions = sddm_gate.hidden_sessions(manager, found)
    result = {}
    # A running pre-50 GDM cannot see its private directory, even during
    # an upgrade. Keep the same session ID and command in its search path.
    if manager.unit == GDM.unit and GDM_STATION.is_file():
        result[KIOSK_DESKTOP] = read(GDM_STATION).rstrip("\n") + f"\n{MARKER}\n"
    for identifier, path in found.items():
        # A file at or before our override directory cannot be shadowed.
        if OVERRIDE_ROOT not in directories or directories.index(path.parent.parent) <= directories.index(OVERRIDE_ROOT):
            syslog.syslog(syslog.LOG_WARNING,
                          f"onpc.session-gate sync outcome=not-gated session={identifier}")
            continue
        try:
            text = gated(read(path), no_display=identifier in hidden_sessions)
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
    removing = set()
    for path in overrides.glob("*.desktop") if overrides.is_dir() else ():
        if path.name.removesuffix(".desktop") not in wanted and is_marked(path, strict=remove):
            removing.add(path)
    sddm_gate.remember_originals(removing, write=write)
    for path in removing:
        if is_marked(path, strict=remove):
            path.unlink(missing_ok=True)
    if remove and overrides.is_dir() and not any(overrides.iterdir()):
        overrides.rmdir()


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
