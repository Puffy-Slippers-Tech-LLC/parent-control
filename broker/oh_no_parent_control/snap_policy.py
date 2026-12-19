"""Per-child Snap denial. The broker holds the account policy lock throughout."""

from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
import pwd
import re
import secrets
import stat
import struct
import subprocess
import time

from .core import check_entry_effect
from .execution_policy import ExecutionPolicyError, SYSTEMD_RUN
from .snap_identity import SnapError, is_snap_target, resolve_snap


HELPER = "/usr/libexec/oh-no-parent-control-snap-policy"
STATE = Path("/var/lib/oh-no-parent-control/snap-policy")
HEADER = struct.Struct("<II")
RULE = struct.Struct("<Q256s")
MAX_FILES = 1024
KEEP_PREVIOUS = 1 << 31


def _invoke(path):
    # Keep BPF privileges out of the broker and all inputs out of argv.
    subprocess.run((
        SYSTEMD_RUN, "--quiet", "--wait", "--collect", "--service-type=exec",
        "--unit=onpc-execution-probe-snap-" + secrets.token_hex(16) + ".service",
        "--no-ask-password", "--expand-environment=no", "--working-directory=/",
        "--property=StandardInput=file:" + str(path),
        "--property=CapabilityBoundingSet=CAP_BPF CAP_PERFMON CAP_DAC_OVERRIDE CAP_SETUID CAP_SETGID",
        "--property=LimitNOFILE=4096", "--property=LimitCORE=0",
        "--property=RuntimeMaxSec=5", "--property=TimeoutStopSec=1",
        "--property=KillSignal=SIGKILL", "--property=NoNewPrivileges=yes",
        "--", HELPER,
    ), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=True, env={"LC_ALL": "C"}, timeout=8)


def _deadline(soft_end):
    if not soft_end:
        return 0
    # Sample boot time first. The kernel expires exceptions during suspend
    # and while the broker is restarting, even if the next pass runs late.
    boot = time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    remaining = soft_end * 1_000_000_000 - time.time_ns()
    return boot + remaining if remaining > 0 else 0


class SnapPolicy:
    def __init__(self, directory=STATE, *, owner=0):
        self.directory = directory
        self.owner = owner
        self._issues = {}
        self._verified = {}

    @property
    def rule_issues(self):
        return tuple((uid, "target", target) for uid, targets in self._issues.items()
                     for target in sorted(targets))

    def _directory_exists(self):
        try:
            info = self.directory.lstat()
        except FileNotFoundError:
            return False
        if (info.st_uid != self.owner or not stat.S_ISDIR(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ExecutionPolicyError("unsafe Snap policy directory")
        return True

    def _path(self, uid, expected_username=None):
        if type(uid) is not int or not 0 < uid < 2**32 - 1:
            raise ExecutionPolicyError("invalid Snap policy account")
        try:
            name = pwd.getpwuid(uid).pw_name
        except KeyError as error:
            raise ExecutionPolicyError("Snap policy account disappeared") from error
        if expected_username is not None and name != expected_username:
            raise ExecutionPolicyError("Snap policy account changed")
        # Bind the request and the eventual marker to the account even if
        # the broker dies between the rename and the helper's reply.
        owner = hashlib.sha256(os.fsencode(name)).hexdigest()
        return self.directory / f"{uid}-{owner}"

    def owns(self, uid):
        return self._directory_exists() and self._path(uid).exists()

    def _owners(self):
        if not self._directory_exists():
            return
        for path in self.directory.iterdir():
            match = re.fullmatch(r"([1-9][0-9]{0,9})-[0-9a-f]{64}", path.name)
            if match and int(match[1]) < 2**32 - 1:
                yield int(match[1]), path

    @contextmanager
    def _previous(self, path):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            yield
            return
        with os.fdopen(fd, "rb"):
            fcntl.flock(fd, fcntl.LOCK_EX)
            info = os.fstat(fd)
            if (info.st_uid != self.owner or not stat.S_ISREG(info.st_mode) or
                    stat.S_IMODE(info.st_mode) not in (0o600, 0o400) or
                    info.st_nlink != 1 or not os.path.samestat(info, path.lstat())):
                raise ExecutionPolicyError("unsafe Snap policy request")
            yield

    def _discard_staging(self):
        # The broker holds the policy lock, or has been stopped for removal.
        # Only this fixed, validated file can precede an interrupted rename.
        staging = self.directory / "pending"
        with self._previous(staging):
            staging.unlink(missing_ok=True)
        return staging

    def _publish(self, uid, rules, path, *, keep_previous=False, retiring=False):
        if len(rules) > MAX_FILES:
            raise ExecutionPolicyError("too many Snap files")
        payload = bytearray(HEADER.pack(uid, len(rules) | (KEEP_PREVIOUS if keep_previous else 0)))
        for filename, deadline in sorted(rules.items()):
            encoded = os.fsencode(filename)
            if len(encoded) >= 256 or b"\0" in encoded:
                raise ExecutionPolicyError("unrepresentable Snap file")
            payload.extend(RULE.pack(deadline, encoded))
        if not retiring and any(other == uid and marker != path for other, marker in self._owners()):
            raise ExecutionPolicyError("Snap policy account changed")
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self._directory_exists()
        # A new inode for each transaction. Replacing the last one under
        # flock invalidates a queued loader across broker restart. The loader
        # requires one link and acknowledges the exact inode by changing mode.
        staging = self._discard_staging()
        with os.fdopen(os.open(staging, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600), "wb") as request:
            try:
                request.write(payload)
                request.flush()
                with self._previous(path):
                    if not retiring and path != self._path(uid):
                        raise ExecutionPolicyError("Snap policy account changed")
                    check_entry_effect()
                    os.replace(staging, path)
            finally:
                staging.unlink(missing_ok=True)
            try:
                _invoke(path)
            finally:
                fcntl.flock(request, fcntl.LOCK_EX)
                request.truncate(0)  # Leave only an empty ownership marker.
            info = os.fstat(request.fileno())
            if stat.S_IMODE(info.st_mode) != 0o400 or not os.path.samestat(info, path.lstat()):
                raise ExecutionPolicyError("unconfirmed Snap policy request")
            if not retiring and path != self._path(uid):
                raise ExecutionPolicyError("Snap policy account changed")
            if not rules and not keep_previous:
                path.unlink()

    def sync(self, uid, strict, active, soft_end=0, *, required=True, expected_username=None):
        """Only a verified grant can relax a strict rule until its deadline."""
        targets = {target for target in strict if is_snap_target(target)}
        active = {target for target in active if is_snap_target(target)}
        self._verified.pop(uid, None)
        issues = set()
        rules = {}
        resolved = {}
        try:
            if not active <= targets:
                raise ExecutionPolicyError("inconsistent Snap policy")
            if not targets and not self.owns(uid):
                self._issues.pop(uid, None)
                return
            marker = self._path(uid, expected_username)
            deadline = _deadline(soft_end)
            incomplete = False
            for target in sorted(targets):
                try:
                    app = resolve_snap(target)
                except SnapError:
                    issues.add(target)
                    incomplete = True
                    continue
                if app is None:
                    continue  # Keep the saved preference for an uninstalled app.
                if not app.supports_closure:
                    issues.add(target)
                resolved[target] = app
                expiry = 0 if target in active else deadline
                for path in app.files:
                    # A Hard identity wins over every alias or Soft choice.
                    rules[path] = min(expiry, rules.get(path, expiry))
            if rules or (self._directory_exists() and marker.exists()):
                if issues:
                    # Preserve denial of retained rules even on machines
                    # without a trustworthy process label. Never relax them.
                    rules = dict.fromkeys(rules, 0)
                self._publish(uid, rules, marker, keep_previous=incomplete)
                for target, app in resolved.items():
                    if resolve_snap(target) != app:
                        raise ExecutionPolicyError("Snap changed during policy publication")
            self._verified[uid] = {target: app for target, app in resolved.items()
                                   if all(not rules[path] for path in app.files)}
        except (ExecutionPolicyError, OSError, SnapError, subprocess.SubprocessError) as error:
            self._issues[uid] = targets or {""}
            if required:
                raise ExecutionPolicyError("Snap policy could not be verified") from error
            return
        self._issues[uid] = issues
        if required and issues:
            raise ExecutionPolicyError("Snap application identity unavailable")

    def confirm_blocked(self, uid, targets):
        # The loader checks refusal under the child's credentials before
        # acknowledging the swap. Bind that proof to this resolved inventory.
        for target in targets:
            if is_snap_target(target):
                try:
                    app = resolve_snap(target)
                except (OSError, SnapError) as error:
                    raise ExecutionPolicyError("Snap inventory unavailable") from error
                if (target in self._issues.get(uid, ()) or (app is not None and not self.owns(uid)) or
                        app != self._verified.get(uid, {}).get(target)):
                    raise ExecutionPolicyError("Snap refusal unverified")

    def prune(self, uids):
        for uid, path in tuple(self._owners()):
            if uid not in uids or path != self._path(uid):
                self._verified.pop(uid, None)
                self._issues.pop(uid, None)
                self._publish(uid, {}, path, retiring=True)

    def remove(self):
        # The package manager has already masked and stopped the broker.
        if self._directory_exists():
            self._discard_staging()
        for _, path in tuple(self._owners()):
            with self._previous(path):
                path.unlink()
        subprocess.run((HELPER, "--remove"), check=True, timeout=10,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if self._directory_exists():
            self.directory.rmdir()
