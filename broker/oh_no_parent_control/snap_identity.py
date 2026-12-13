"""Resolve snapd's public commands to mounted application file identities."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

import yaml


SNAP_COMMAND_DIRS = (Path("/snap/bin"), Path("/var/lib/snapd/snap/bin"))
SNAP_BINARY = Path("/usr/bin/snap")
APPARMOR_PROFILES = Path("/sys/kernel/security/apparmor/profiles")
MOUNTINFO = Path("/proc/self/mountinfo")
MAX_MOUNTINFO_BYTES = 4 * 1024 * 1024
MAX_PROFILES_BYTES = 4 * 1024 * 1024
MAX_METADATA_BYTES = 128 * 1024
MAX_REVISIONS = 32
_ROOT_UID = 0
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_FILE = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
_PUBLIC_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")
_INSTANCE = re.compile(r"(?=[a-z0-9-]*[a-z])[a-z0-9](?:-?[a-z0-9])*(?:_[a-z0-9]{1,10})?")
_APP = re.compile(r"[A-Za-z0-9](?:-?[A-Za-z0-9])*")
_REVISION = re.compile(r"x?[1-9][0-9]{0,9}")
_FILE_PATH = re.compile(r"[A-Za-z0-9_.+/-]{1,4095}")
_SHARED_COMMAND = re.compile(
    r"(?:sh|bash|dash|zsh|ash|ksh|fish|env|busybox|desktop-launch|snap|snap-exec|"
    r"python(?:[0-9.]+)?|perl|ruby|node(?:js)?|java|php|lua(?:[0-9.]+)?|mono|dotnet|"
    r"ld(?:-linux)?[^/]*\.so(?:\.[0-9]+)?)"
)
# These files are independent browser entry points in Firefox's Snap layout.
# The extra file belongs only to the browser app, not Firefox's GeckoDriver app.
_FIREFOX_LAUNCHER = "firefox.launcher"
_FIREFOX_BINARY = "usr/lib/firefox/firefox"


class SnapError(RuntimeError):
    """A Snap identity or its enforcement coverage cannot be verified."""


@dataclass(frozen=True)
class SnapApp:
    instance: str
    app: str
    command: str
    files: tuple[str, ...] = ()
    supports_closure: bool = False
    file_ids: tuple[tuple[int, int, int], ...] = ()  # st_dev, st_ino, mount ID in file order

    @property
    def label(self) -> str:
        return f"snap.{self.instance}.{self.app}"


def is_snap_target(target: str) -> bool:
    """Classify public command paths before any native realpath conversion."""
    path = Path(target)
    normalized = Path(os.path.normpath(target))
    return any(directory == path or directory in path.parents or
               directory == normalized or directory in normalized.parents
               for directory in SNAP_COMMAND_DIRS)


def is_snap_image(target: str) -> bool:
    """Identify paths within the conventional mounted image roots."""
    path = Path(target)
    return not is_snap_target(target) and any(
        directory.parent in path.parents for directory in SNAP_COMMAND_DIRS
    )


def is_snap_wrapper(target: str) -> bool:
    """Exclude the shared launcher even when /usr/bin/snap is a symlink."""
    return target == os.path.realpath(SNAP_BINARY)


def _root_owned(info: os.stat_result) -> bool:
    return info.st_uid == _ROOT_UID and not info.st_mode & 0o022


@contextmanager
def _open_at(parent: int, parts: tuple[str, ...], flags: int):
    """Open a root-owned descendant without following directory or file links."""
    descriptor = os.dup(parent)
    try:
        for position, component in enumerate(parts, 1):
            child = os.open(component, flags if position == len(parts) else _DIRECTORY,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
            if not _root_owned(os.fstat(descriptor)):
                raise SnapError("Snap inventory ownership is unsafe")
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def _trusted_directory(path: Path):
    root = os.open("/", _DIRECTORY)
    try:
        with _open_at(root, path.parts[1:], _DIRECTORY) as directory:
            yield directory
    finally:
        os.close(root)


def _readlink(directory: int, name: str) -> str:
    metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if metadata.st_uid != _ROOT_UID or not stat.S_ISLNK(metadata.st_mode):
        raise SnapError("Snap command inventory entry is unsafe")
    return os.readlink(name, dir_fd=directory)


def _image_root(root: Path) -> Path:
    # snapd supports /snap as an administrative symlink to Fedora's root.
    if root == SNAP_COMMAND_DIRS[0].parent and root.is_symlink():
        with _trusted_directory(root.parent) as parent:
            if _readlink(parent, root.name) != str(SNAP_COMMAND_DIRS[1].parent):
                raise SnapError("Snap image root is unsafe")
        return SNAP_COMMAND_DIRS[1].parent
    return root


def _read_bounded(stream, maximum: int) -> bytes:
    content = stream.read(maximum + 1)
    if len(content) > maximum:
        raise SnapError("Snap inventory exceeds its size limit")
    return content


def _mount_id(descriptor: int) -> int:
    with open(f"/proc/self/fdinfo/{descriptor}", "rb") as stream:
        for line in _read_bounded(stream, 4096).splitlines():
            key, _, value = line.partition(b":")
            if key == b"mnt_id":
                return int(value)
    raise SnapError("Snap mount identity is unavailable")


def _mount_inventory(image_root: Path, instance: str) -> dict[str, int]:
    """Get the distinct read-only revision mounts in the broker namespace."""
    image = image_root / instance
    mounts = {}
    devices = set()
    other_devices = set()
    image_roots = {command_dir.parent for command_dir in SNAP_COMMAND_DIRS}
    with MOUNTINFO.open("rb") as stream:
        for line in _read_bounded(stream, MAX_MOUNTINFO_BYTES).splitlines():
            mount, _, filesystem = line.partition(b" - ")
            fields = mount.split()
            if len(fields) < 6:
                continue
            mountpoint = Path(os.fsdecode(fields[4]))
            if (mountpoint.parent.parent not in image_roots or
                    not _REVISION.fullmatch(mountpoint.name)):
                continue
            if mountpoint.parent != image:
                other_devices.add(fields[2])
                continue
            fs = filesystem.split()
            if (len(fs) != 3 or fs[0] != b"squashfs" or fields[3] != b"/" or
                    b"ro" not in fields[5].split(b",") or b"ro" not in fs[2].split(b",") or
                    mountpoint.name in mounts or len(mounts) >= MAX_REVISIONS):
                raise SnapError("Snap revision mount is unsafe or ambiguous")
            mounts[mountpoint.name] = int(fields[0])
            devices.add(fields[2])
    # Multiple loop mounts of the same image can share a superblock. Inode
    # keys would then block the other Snap instance as well.
    if devices & other_devices:
        raise SnapError("Snap instances share a revision device")
    return mounts


class _MetadataLoader(yaml.SafeLoader):
    """Snap metadata needs no aliases, duplicate keys or deeply nested YAML."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.depth = 0
        self.nodes = 0

    def compose_node(self, parent, index):
        self.depth += 1
        self.nodes += 1
        if self.check_event(yaml.AliasEvent) or self.depth > 32 or self.nodes > 8192:
            raise SnapError("Snap metadata exceeds its structural limits")
        try:
            return super().compose_node(parent, index)
        finally:
            self.depth -= 1

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            raise SnapError("Snap metadata has duplicate keys")
        return result


@contextmanager
def _revision_file(revision: int, mount_id: int, path: str):
    parts = tuple(path.split("/"))
    if (not _FILE_PATH.fullmatch(path) or any(part in {"", ".", ".."} for part in parts)
            or len(parts) > 32):
        raise SnapError("Snap contains an unsupported file path")
    with _open_at(revision, parts, _FILE) as descriptor:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or _mount_id(descriptor) != mount_id:
            raise SnapError("Snap file does not belong to its revision mount")
        # Reopen the pinned regular file only after verifying its type and mount.
        # In particular, no named device or FIFO inside a Snap is ever opened.
        readable = os.open(f"/proc/self/fd/{descriptor}", os.O_RDONLY | os.O_CLOEXEC)
        try:
            yield readable, metadata
        finally:
            os.close(readable)


def _app_metadata(revision: int, mount_id: int, base: str):
    with _revision_file(revision, mount_id, "meta/snap.yaml") as (descriptor, _):
        with os.fdopen(os.dup(descriptor), "rb") as stream:
            metadata = yaml.load(_read_bounded(stream, MAX_METADATA_BYTES), Loader=_MetadataLoader)
    if (not isinstance(metadata, dict) or metadata.get("name") != base or
            metadata.get("type", "app") != "app" or
            not isinstance(metadata.get("apps"), dict) or
            not all(isinstance(name, str) and _APP.fullmatch(name) and isinstance(app, dict)
                    for name, app in metadata["apps"].items())):
        raise SnapError("Snap metadata does not describe its installed instance")
    return metadata


def _entry_point(app: dict) -> str:
    command = app.get("command", "")
    if not isinstance(command, str):
        raise SnapError("Snap command is malformed")
    # snap-exec treats the first space-delimited token as the relative path.
    return command.partition(" ")[0]


def _file_identity(revision: int, mount_id: int, path: str) -> tuple[tuple[int, int], bytes]:
    with _revision_file(revision, mount_id, path) as (descriptor, info):
        if not info.st_mode & 0o111:
            raise SnapError("Snap command is not executable")
        return (info.st_dev, info.st_ino), os.read(descriptor, 4)


def _other_files(apps, app):
    for name, definition in apps.items():
        chain = definition.get("command-chain", [])
        if not isinstance(chain, list) or not all(isinstance(part, str) for part in chain):
            raise SnapError("Snap command chain is malformed")
        yield from chain
        if name != app and (path := _entry_point(definition)):
            yield path


def _app_files(revision: int, mount_id: int, metadata: dict, base: str, app: str, others):
    apps = metadata["apps"]
    command = _entry_point(apps[app])
    if not command or _SHARED_COMMAND.fullmatch(Path(command).name):
        raise SnapError("Snap has no app-specific executable")
    identity, magic = _file_identity(revision, mount_id, command)
    files = {command: identity}
    if base == app == "firefox":
        if command != _FIREFOX_LAUNCHER or not magic.startswith(b"#!"):
            raise SnapError("Firefox Snap launcher layout has changed")
        browser, browser_magic = _file_identity(revision, mount_id, _FIREFOX_BINARY)
        if browser_magic != b"\x7fELF":
            raise SnapError("Firefox Snap browser layout has changed")
        files[_FIREFOX_BINARY] = browser
    elif magic != b"\x7fELF":
        raise SnapError("Snap launcher payload is unverified")

    for path in others:
        if _file_identity(revision, mount_id, path)[0] in files.values():
            raise SnapError("Snap applications share an enforcement file")
    return files


def _enforcing_profile(label: str) -> bool:
    try:
        with APPARMOR_PROFILES.open("rb") as stream:
            return f"{label} (enforce)".encode("ascii") in _read_bounded(
                stream, MAX_PROFILES_BYTES
            ).splitlines()
    except (OSError, SnapError):
        return False


def _command_identity(name: str) -> tuple[str, str, str]:
    instance, dot, app = name.partition(".")
    base = instance.partition("_")[0]
    if not _INSTANCE.fullmatch(instance) or not 2 <= len(base) <= 40:
        raise SnapError("Snap instance is malformed")
    if not dot:
        app = base
    if not _APP.fullmatch(app) or (dot and app == base):
        raise SnapError("Snap app command is malformed")
    return instance, base, app


def _verify_wrapper() -> None:
    wrapper = SNAP_BINARY.resolve(strict=True)
    with _trusted_directory(wrapper.parent) as directory:
        with _open_at(directory, (wrapper.name,), _FILE) as descriptor:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o111:
                raise SnapError("Snap public wrapper is unavailable")


def _verify_command_absent(root: Path, name: str) -> None:
    try:
        instance, base, app = _command_identity(name)
    except SnapError:
        return
    mounts = _mount_inventory(root, instance)
    if not mounts:
        return
    with _trusted_directory(root / instance) as image:
        for number, mount_id in mounts.items():
            with _open_at(image, (number,), _DIRECTORY) as revision:
                if _mount_id(revision) != mount_id:
                    raise SnapError("Snap revision mount changed")
                definition = _app_metadata(revision, mount_id, base)["apps"].get(app)
                if definition is not None and not definition.get("daemon"):
                    raise SnapError("Installed Snap has no verified public command")
    if mounts != _mount_inventory(root, instance):
        raise SnapError("Snap revisions changed during resolution")


def _resolve(target: str, *, include_files: bool) -> SnapApp | None:
    command = Path(target)
    if (str(command) != target or command.parent not in SNAP_COMMAND_DIRS or
            not _PUBLIC_NAME.fullmatch(command.name)):
        raise SnapError("Snap command path is malformed")
    root = _image_root(command.parent.parent)
    alias = None
    try:
        with _trusted_directory(root / "bin") as directory:
            alias = _readlink(directory, command.name)
            if alias == str(SNAP_BINARY):
                canonical = command.name
            else:
                if (not _PUBLIC_NAME.fullmatch(alias) or
                        _readlink(directory, alias) != str(SNAP_BINARY)):
                    raise SnapError("Snap alias has no unique public command")
                canonical = alias
    except FileNotFoundError:
        if alias is not None:
            raise SnapError("Snap alias has no installed public command") from None
        _verify_command_absent(root, command.name)
        return None
    # The root-owned wrapper records are sufficient to distinguish commands,
    # even when a distribution symlinks /usr/bin/snap to its snapd executable.
    _verify_wrapper()
    instance, base, app = _command_identity(canonical)
    if canonical != command.name:
        if include_files:
            # Discovery follows aliases and saves their canonical names.
            # An existing rule that became an alias cannot change owners.
            raise SnapError("Snap command has been reassigned")
        alias_instance = command.name.partition(".")[0]
        if alias_instance != instance and _mount_inventory(root, alias_instance):
            raise SnapError("Snap alias collides with an installed instance")
    public_command = str(command.with_name(canonical))
    mount_ids = _mount_inventory(root, instance)
    files = {}
    protected_paths = set()
    shared_paths = set()
    strict = True
    with _trusted_directory(root / instance) as image:
        current = _readlink(image, "current")
        if current not in mount_ids:
            raise SnapError("Snap current revision has no verified mount")
        revisions = sorted(mount_ids) if include_files else (current,)
        for number in revisions:
            with _open_at(image, (number,), _DIRECTORY) as revision:
                mount_id = mount_ids[number]
                if _mount_id(revision) != mount_id:
                    raise SnapError("Snap revision mount changed")
                metadata = _app_metadata(revision, mount_id, base)
                if include_files:
                    others = set(_other_files(metadata["apps"], app))
                    shared_paths.update(others)
                definition = metadata["apps"].get(app)
                if definition is None or definition.get("daemon"):
                    if number == current:
                        raise SnapError("Snap public command does not select an installed app")
                    continue
                if include_files:
                    paths = _app_files(revision, mount_id, metadata, base, app, others)
                    protected_paths.update(paths)
                    for path, (device, inode) in paths.items():
                        files[str(root / instance / number / path)] = (device, inode, mount_id)
                    strict = strict and metadata.get("confinement", "strict") == "strict"
        # The refresh guard deliberately ignores revision numbers. A path
        # cannot switch apps even in a revision that omits the selected app.
        if protected_paths & shared_paths:
            raise SnapError("Snap applications share a path across revisions")
        if _readlink(image, "current") != current or mount_ids != _mount_inventory(root, instance):
            raise SnapError("Snap revisions changed during resolution")
    with _trusted_directory(root / "bin") as directory:
        if (_readlink(directory, command.name) != alias or
                _readlink(directory, canonical) != str(SNAP_BINARY)):
            raise SnapError("Snap public command changed during resolution")
    filenames = tuple(sorted(files))
    return SnapApp(
        instance, app, public_command, filenames,
        include_files and strict and _enforcing_profile(f"snap.{instance}.{app}"),
        tuple(files[path] for path in filenames),
    )


def resolve_snap(target: str) -> SnapApp | None:
    """Resolve an installed public command and require identifiable denial files."""
    return _resolve_checked(target, include_files=True)


def resolve_snap_command(target: str) -> SnapApp | None:
    """Resolve an installed public command for display, including unsupported apps."""
    return _resolve_checked(target, include_files=False)


def _resolve_checked(target: str, *, include_files: bool) -> SnapApp | None:
    try:
        return _resolve(target, include_files=include_files)
    except (OSError, ValueError, yaml.YAMLError) as error:
        raise SnapError("Snap command inventory is unavailable") from error
