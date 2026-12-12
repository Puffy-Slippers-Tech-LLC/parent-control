"""Check live target refusals outside the broker's private mounts."""

import ctypes
import errno
import fnmatch
import json
import os
import pwd
import stat
import sys
import time


# A clean service stop may be reported as zero by systemd-run. Only the
# probe's explicit completion status can confirm refusal.
REFUSED, OPENED, FAILED = 42, 43, 1
OPEN_FLAGS = os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC
PR_SET_DUMPABLE = 4


def _become_child(uid: int) -> None:
    if not 0 < uid < 2**32 - 1 or os.getresuid() != (0, 0, 0):
        raise ValueError("invalid probe identity")
    # Linux resets dumpability on an identity change. A host setting of 1
    # would let another child process attach during the credential change.
    with open("/proc/sys/fs/suid_dumpable", "rb") as source:
        if source.read(8).strip() not in (b"0", b"2"):
            raise ValueError("unsafe probe dumpability")
    libc = ctypes.CDLL(None)
    child = pwd.getpwuid(uid)
    gid = child.pw_gid
    if child.pw_uid != uid:
        raise ValueError("invalid probe identity")
    groups = os.getgrouplist(child.pw_name, gid)
    os.setgroups(groups)
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    if (libc.prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0 or
            os.getresuid() != (uid, uid, uid) or os.getresgid() != (gid, gid, gid) or
            set(os.getgroups()) != set(groups)):
        raise ValueError("could not establish probe identity")


def _uses_userspace_mount(descriptor: int) -> bool:
    # A FUSE server can return its own EPERM independently of fanotify.
    with open(f"/proc/self/fdinfo/{descriptor}", "rb") as info:
        mount = next((line.split()[1] for line in info if line.startswith(b"mnt_id:")), None)
    with open("/proc/self/mountinfo", "rb") as mounts:
        for line in mounts:
            before, _, after = line.partition(b" - ")
            if before.split(maxsplit=1)[0] == mount:
                fs_type = after.split(maxsplit=1)[0]
                return fs_type in (b"fuse", b"fuseblk") or fs_type.startswith(b"fuse.")
    raise ValueError("probe mount could not be identified")


def _check_path(path: str, *, exact: bool, omitted: bool) -> int:
    # Pin the object before opening it for data. An exact identity can resolve
    # through a link, while a wildcard matches regular entries only.
    flags = os.O_PATH | os.O_CLOEXEC | (0 if exact else os.O_NOFOLLOW)
    try:
        pinned = os.open(path, flags)
    except (FileNotFoundError, NotADirectoryError):
        return REFUSED  # no current payload
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode):
            return FAILED if exact else REFUSED
        if exact and omitted:
            return FAILED
        pinned_path = f"/proc/self/fd/{pinned}"
        try:
            readable = os.open(pinned_path, OPEN_FLAGS)
        except OSError as error:
            if (error.errno != errno.EPERM or omitted or _uses_userspace_mount(pinned) or
                    not os.path.samestat(info, os.stat(path))):
                return FAILED
            return REFUSED
        try:
            if exact or os.read(readable, 4) == b"\x7fELF":
                return OPENED
            # The wildcard read guard leaves documents readable. For another
            # readable format, effective execute access is inconclusive about
            # the separate execute guard. Keep the object pinned for this check.
            if os.access(pinned_path, os.X_OK, effective_ids=True):
                return FAILED
            return REFUSED
        finally:
            os.close(readable)
    finally:
        os.close(pinned)


def probe(uid, deadline, targets, patterns, omitted_targets, omitted_patterns) -> int:
    if time.monotonic() >= deadline:
        return FAILED
    _become_child(uid)
    # The policy daemon may have cached the original process's UID while it
    # opened the interpreter and modules. Start the reads in a new process
    # after dropping privileges and disabling dumps, without executing again.
    pid = os.fork()
    if pid:
        _, status = os.waitpid(pid, 0)
        return os.WEXITSTATUS(status) if os.WIFEXITED(status) else FAILED
    result = FAILED
    try:
        result = _check_targets(deadline, targets, patterns, omitted_targets, omitted_patterns)
    finally:
        os._exit(result)


def _check_targets(deadline, targets, patterns, omitted_targets, omitted_patterns) -> int:
    # Positive same-UID control on a fixed native file outside user inputs.
    os.close(os.open("/usr/bin/python3", OPEN_FLAGS))
    checked = set(targets)
    omitted_targets = set(omitted_targets)
    omitted_patterns = set(omitted_patterns)
    for path in targets:
        result = _check_path(path, exact=True, omitted=path in omitted_targets)
        if result != REFUSED:
            return result
    groups = {}
    for pattern in patterns:
        directory, _, basename = pattern.rpartition("/")
        groups.setdefault(directory or "/", []).append((basename, pattern in omitted_patterns))
    for directory, basenames in groups.items():
        try:
            entries = os.scandir(directory)
        except (FileNotFoundError, NotADirectoryError):
            continue  # the directory and its payloads are absent
        with entries:
            for entry in entries:
                matches = [omitted for basename, omitted in basenames
                           if fnmatch.fnmatchcase(entry.name, basename)]
                if matches and entry.path not in checked:
                    result = _check_path(entry.path, exact=False, omitted=all(matches))
                    if result != REFUSED:
                        return result
    return REFUSED if time.monotonic() < deadline else FAILED


def main() -> int:
    try:
        return probe(*json.load(sys.stdin))
    except (OSError, KeyError, ValueError):
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
