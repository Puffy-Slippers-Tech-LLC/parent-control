"""Discover desktop launchers for the managed account, not the administrator."""

from __future__ import annotations

import configparser
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, error_code
import os
import pwd
import shlex
import shutil
import re
from pathlib import Path

from .core import UserAccount
from .snap_identity import (
    SnapError, is_snap_image, is_snap_target, is_snap_wrapper, resolve_snap_command,
)


GENERIC_LAUNCHERS = {
    "/usr/bin/env", "/bin/sh", "/usr/bin/sh", "/bin/bash", "/usr/bin/bash",
    "/usr/bin/flatpak", "/usr/bin/snap",
}
APPIMAGE_LAUNCHERS = {"/usr/bin/AppImageLauncher"}
SYSTEM_APPLICATION_DIRS = (
    Path("/usr/local/share/applications"),
    Path("/usr/share/applications"),
    Path("/var/lib/flatpak/exports/share/applications"),
    Path("/var/lib/snapd/desktop/applications"),
)
SYSTEM_EXECUTABLE_DIRS = (
    Path("/usr/local/bin"), Path("/usr/bin"), Path("/bin"),
)
LOG = get_logger("catalog")


def suggested_patterns(target: str) -> tuple[str, ...]:
    """Offer a conservative version-stable AppImage filename pattern."""
    if not target.endswith(".AppImage"):
        return ()
    directory, basename = os.path.split(target)
    stem = basename.removesuffix(".AppImage")
    # Replace a dotted version wherever it occurs as a filename component.
    # Integration/update suffixes after that version can disappear entirely
    # (for example ``-ow_GUID`` becomes ``-ow``). Keep the application prefix,
    # but do not require those volatile suffix components in the default glob.
    suggested = re.sub(
        r"(?:(?<=^)|(?<=[-_]))v?\d+(?:\.\d+)+(?=$|[-_])", "*", stem,
    )
    if suggested != stem:
        suggested = re.sub(r"([_-]\*)(?:[-_][A-Za-z0-9]+)+$", r"\1", suggested)
    # Hash-only names and hashes outside that suffix retain their existing
    # prefix and separators while allowing the hash to change.
    suggested = re.sub(r"(?<=[-_])[0-9A-Fa-f]{8,}(?=$|[-_])", "*", suggested)
    suggested += ".AppImage"
    if suggested == basename:
        return ()
    return (os.path.join(os.path.realpath(directory), suggested),)


def _bool(entry, key):
    return entry.get(key, "").strip().lower() in {"1", "true", "yes"}


def _desktop_id(directory: Path, filename: Path) -> str:
    relative = filename.relative_to(directory)
    return "-".join(relative.parts)


def _launcher_files(directory: Path):
    if not directory.is_dir():
        return
    for root, directories, filenames in os.walk(directory, followlinks=False):
        directories.sort()
        for name in sorted(filenames):
            if not name.endswith(".desktop"):
                continue
            filename = Path(root, name)
            # Flatpak exports desktop entries as symlinks into the active
            # deployment.  GNOME follows those links, so excluding them makes
            # the broker's catalog disagree with the managed user's app grid.
            # ``is_file()`` still rejects dangling links and links whose target
            # is not a regular file.
            if filename.is_file():
                yield filename


def _flatpak_target(entry, arguments):
    flatpak_id = entry.get("X-Flatpak", "")
    if not flatpak_id or "." not in flatpak_id:
        return None
    arch = branch = None
    for index, argument in enumerate(arguments):
        if argument.startswith("--arch="):
            arch = argument.partition("=")[2]
        elif argument == "--arch" and index + 1 < len(arguments):
            arch = arguments[index + 1]
        elif argument.startswith("--branch="):
            branch = argument.partition("=")[2]
        elif argument == "--branch" and index + 1 < len(arguments):
            branch = arguments[index + 1]
    return f"app/{flatpak_id}/{arch}/{branch}" if arch and branch else None


def _snap_target(entry, executable: str):
    """Keep the canonical public Snap command as the launcher's app identity.

    Desktop metadata can check the result but cannot assert a Snap identity.
    """
    instance_name = entry.get("X-SnapInstanceName", "").strip()
    app_name = entry.get("X-SnapAppName", "").strip()
    if bool(instance_name) != bool(app_name):
        LOG.warning("catalog.001")
        return None
    try:
        identity = resolve_snap_command(executable)
    except SnapError:
        LOG.warning("catalog.004")
        return None
    if identity is None:
        LOG.warning("catalog.003")
        return None
    if instance_name and (instance_name, app_name) != (identity.instance, identity.app):
        LOG.warning("catalog.002")
        return None
    LOG.debug("catalog.005")
    return identity.command


def _executable_target(entry, home: Path, *, native_only=False):
    try:
        arguments = shlex.split(entry["Exec"])
    except (KeyError, ValueError):
        return None
    if not arguments:
        return None
    executable = arguments[0]
    if (is_snap_target(executable) or entry.get("X-SnapInstanceName", "") or
            entry.get("X-SnapAppName", "")):
        return None if native_only else _snap_target(entry, executable)
    flatpak_target = _flatpak_target(entry, arguments)
    if flatpak_target:
        return None if native_only else flatpak_target
    if os.path.isabs(executable):
        resolved = os.path.realpath(executable)
    else:
        working_directory = entry.get("Path", "")
        candidates = []
        if working_directory and os.path.isabs(working_directory):
            candidates.append(Path(working_directory, executable))
        candidates.extend((home / ".local/bin" / executable, home / "bin" / executable))
        resolved = next(
            (os.path.realpath(candidate) for candidate in candidates if candidate.is_file()),
            "",
        )
        if not resolved and not os.path.dirname(executable):
            # Never use the broker's inherited administrator PATH. A relative
            # path with a directory component must not make which() consult
            # the broker's working directory either.
            system_path = os.pathsep.join(map(str, SYSTEM_EXECUTABLE_DIRS))
            system_target = shutil.which(executable, path=system_path)
            if system_target:
                resolved = os.path.realpath(system_target)
    if resolved in APPIMAGE_LAUNCHERS:
        # The supported wrapper takes the AppImage as its first argument.
        # TryExec is availability metadata, not the executable being launched.
        if (not os.path.isfile(resolved) or len(arguments) < 2 or not os.path.isabs(arguments[1])
                or not arguments[1].endswith(".AppImage")):
            return None
        resolved = os.path.realpath(arguments[1])
    if (not resolved or resolved in GENERIC_LAUNCHERS or resolved in APPIMAGE_LAUNCHERS
            or is_snap_image(resolved) or is_snap_wrapper(resolved) or not os.path.isfile(resolved)):
        LOG.debug("catalog.006")
        return None
    return resolved


def _application(filename: Path, desktop_id: str, home: Path, *, native_scopes=False):
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(filename, encoding="utf-8")
        entry = parser["Desktop Entry"]
    except (OSError, UnicodeError, configparser.Error, KeyError):
        return None
    if (entry.get("Type") != "Application" or _bool(entry, "Hidden") or
            _bool(entry, "NoDisplay")):
        return None
    target = _executable_target(entry, home, native_only=native_scopes)
    if not target:
        return None
    if native_scopes:
        return {"id": desktop_id, "targets": (target,)}
    return {
        "id": desktop_id,
        "name": entry.get("Name") or desktop_id,
        "description": entry.get("Comment") or desktop_id,
        "localized_names": {key[5:-1].casefold(): value for key, value in entry.items()
                            if key.startswith("name[") and key.endswith("]")},
        "localized_descriptions": {key[8:-1].casefold(): value for key, value in entry.items()
                                   if key.startswith("comment[") and key.endswith("]")},
        "icon": entry.get("Icon", ""),
        "targets": (target,),
        "suggested_patterns": suggested_patterns(target) if target.startswith("/") else (),
    }


def list_apps(user: UserAccount, *, native_scopes=False):
    """Return the launchable applications visible to *user*.

    App filters use executable paths (or Flatpak refs), rather than desktop
    IDs.  Reading the target user's XDG application directories is therefore
    both necessary for per-user AppImages and sufficient to create a filter
    Malcontent can enforce.

    Native process matching needs only desktop IDs and executable paths.
    Preserve launcher precedence but skip translations, pattern suggestions
    and unrelated Snap identities in that case.
    """
    try:
        account = pwd.getpwnam(user.username)
    except KeyError:
        LOG.warning("catalog.007")
        return ()
    if account.pw_uid != user.uid:
        LOG.warning("catalog.008")
        return ()
    home = Path(account.pw_dir)
    directories = (
        home / ".local/share/applications",
        home / ".local/share/flatpak/exports/share/applications",
        *SYSTEM_APPLICATION_DIRS,
    )
    result = {}
    seen = set()
    for directory in directories:
        for filename in _launcher_files(directory) or ():
            desktop_id = _desktop_id(directory, filename)
            if desktop_id in seen:
                continue
            # Precedence belongs to the desktop ID, even when its selected
            # entry is hidden or cannot be listed. A lower-priority copy must
            # not resurrect a launcher suppressed by the child's override.
            seen.add(desktop_id)
            application = _application(filename, desktop_id, home, native_scopes=native_scopes)
            if application:
                result[desktop_id] = application
    if native_scopes:
        LOG.info("catalog.native-scopes", app_count=len(result))
        return tuple(result.values())
    applications = tuple(sorted(result.values(), key=lambda app: app["name"].casefold()))
    LOG.info("catalog.009", app_count=len(applications))
    return applications
