"""Terminate blocked applications owned by one approved child account."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import errno
import fnmatch
from common.oh_no_parent_control_ui.diagnostic_events import (
    get_logger, error_code, record_exception, exception_cause, os_error_code,
)
import os
import pwd
import re
import select
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .core import GrantAccountChanged
from .snap_identity import SnapApp, SnapError, is_snap_image, is_snap_target, resolve_snap


FLATPAK = "/usr/bin/flatpak"
PROC_ROOT = Path("/proc")
RUNTIME_ROOT = Path("/run/user")
MAX_FLATPAK_OUTPUT_BYTES = 1024 * 1024
FLATPAK_TIMEOUT_SECONDS = 5
PROCESS_EXIT_TIMEOUT_SECONDS = 2
MAX_NATIVE_TERMINATION_PASSES = 4
MAX_PROCESS_ENVIRONMENT_BYTES = 1024 * 1024
LOG = get_logger("app-termination")
FLATPAK_INSTANCE_RE = re.compile(r"^[0-9]+$")
FLATPAK_ID_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9_-]*(?:\.[A-Za-z0-9][A-Za-z0-9_-]*)+$"
)
FLATPAK_COMPONENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class AppTerminationError(RuntimeError):
    """A redacted failure while identifying or terminating child applications."""


class _ApplicationIdentityError(AppTerminationError):
    """The catalogue could not resolve the child's launch targets."""


@dataclass(frozen=True)
class _ProcessMatch:
    pid: int
    descriptor: int
    snap_label: str = ""


@contextmanager
def _diagnostic_stage(stage):
    """Retain failure provenance before the broker replaces it with BackendFailure.

    Only fixed call-site stages, exception classes, reviewed errno categories
    and shipped-module line numbers are emitted. Never inspect error messages,
    subprocess output, paths, process IDs or traceback locals.
    """
    try:
        yield
    except Exception as error:
        try:
            cause = exception_cause(error)
            if isinstance(error, _ApplicationIdentityError):
                stage = "application-identity"
            LOG.error("app-termination.failure", stage=stage,
                      cause_type=error_code(cause), os_error=os_error_code(cause))
        except Exception:
            # Keep the operation's original exception even if diagnostics fail.
            pass
        record_exception(error)
        raise


def _log_flatpak_result(arguments, result):
    # The command category comes from our fixed ps/kill call sites. Exit status
    # is subprocess metadata, never an instance ID, argv or stderr contents.
    command = arguments[0] if arguments and arguments[0] in {"ps", "kill"} else "other"
    code = result.returncode
    code = code if type(code) is int and -255 <= code <= 255 else 256
    LOG.info("app-termination.flatpak-command", command=command, exit_code=code)


def _native_targets(targets: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        target for target in targets
        if target.startswith("/") and not is_snap_target(target) and not is_snap_image(target)
    )


def _snap_termination_identity(target: str):
    try:
        identity = resolve_snap(target)
    except SnapError as error:
        raise AppTerminationError("Snap identity is unavailable") from error
    if identity is not None and not identity.supports_closure:
        raise AppTerminationError("Snap process identity is unsupported")
    return identity


def _snap_security_labels(targets: tuple[str, ...]) -> dict[str, SnapApp]:
    """Require a supported enforcing label for each installed blocked Snap."""
    return {
        identity.label: identity for target in targets
        if is_snap_target(target) and (identity := _snap_termination_identity(target)) is not None
    }


def _flatpak_targets(targets: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(target for target in targets if not target.startswith("/"))


class RunningAppTerminator:
    """Stop matching processes without ever signaling another account's process."""

    def __init__(self, *, proc_root: Path = PROC_ROOT,
                 runtime_root: Path = RUNTIME_ROOT, flatpak: str = FLATPAK,
                 monotonic=time.monotonic, application_catalog=None):
        self._proc_root = proc_root
        self._runtime_root = runtime_root
        self._flatpak = flatpak
        self._monotonic = monotonic
        self._application_catalog = application_catalog
        self._pidfd_open = getattr(os, "pidfd_open", None)
        self._pidfd_send_signal = getattr(signal, "pidfd_send_signal", None)

    @_diagnostic_stage("preflight")
    def preflight(self, target_uid: int, targets: tuple[str, ...],
                  patterns: tuple[str, ...]) -> None:
        """Reject an unsupported termination request before policy is changed."""
        self._preflight(target_uid, targets, patterns)

    def verified_targets(self, targets: tuple[str, ...]) -> tuple[str, ...]:
        """Keep independent targets available after a Snap verification failure."""
        verified = []
        for target in targets:
            if is_snap_target(target):
                try:
                    _snap_termination_identity(target)
                except AppTerminationError:
                    continue
            verified.append(target)
        return tuple(verified)

    def _preflight(self, target_uid, targets, patterns):
        identity = self._identity(target_uid)
        native_targets = _native_targets(targets)
        snap_labels = _snap_security_labels(targets)
        application_ids = self._application_ids(target_uid, targets, patterns)
        LOG.info(
            "app-termination.001",
            native_target_count=len(native_targets),
            flatpak_target_count=len(_flatpak_targets(targets)),
            snap_target_count=len(snap_labels),
            pattern_count=len(patterns),
            application_id_count=len(application_ids),
        )
        if (native_targets or snap_labels or patterns) and (
                self._pidfd_open is None or self._pidfd_send_signal is None):
            raise AppTerminationError("pidfd signaling is unavailable")
        if (_flatpak_targets(targets) and
                self._flatpak_instance_root(identity).is_dir() and
                not os.access(self._flatpak, os.X_OK)):
            raise AppTerminationError("Flatpak is unavailable")
        return identity, native_targets, snap_labels, application_ids

    @_diagnostic_stage("running-query")
    def has_running(self, target_uid: int, targets: tuple[str, ...],
                    patterns: tuple[str, ...]) -> bool:
        """Observe matching child apps without changing policy or signaling."""
        identity = self._identity(target_uid)
        snap_labels = _snap_security_labels(targets)
        flatpak_targets = _flatpak_targets(targets)
        if flatpak_targets and self._flatpak_instance_root(identity).is_dir():
            if any(ref in flatpak_targets or ref.split("/", 3)[1] in flatpak_targets
                   for _instance, ref in self._flatpak_instances(identity)):
                return True
        native_targets = _native_targets(targets)
        if not (native_targets or snap_labels or patterns):
            return False
        if self._pidfd_open is None:
            raise AppTerminationError("pidfd discovery is unavailable")
        matches = self._matching_native_processes(
            target_uid, native_targets, patterns, snap_labels,
            self._application_ids(target_uid, targets, patterns),
        )
        try:
            # A process can exit after discovery; readable pidfds mean it exited.
            exited, _, _ = select.select([match.descriptor for match in matches], (), (), 0)
            return any(match.descriptor not in exited for match in matches)
        finally:
            for match in matches:
                os.close(match.descriptor)

    def terminate(self, target_uid: int, targets: tuple[str, ...],
                  patterns: tuple[str, ...]) -> int:
        """Kill blocked apps for *target_uid* and return the number terminated."""
        with _diagnostic_stage("preflight"):
            identity, native_targets, snap_labels, application_ids = self._preflight(
                target_uid, targets, patterns,
            )
        LOG.info("app-termination.002")
        with _diagnostic_stage("flatpak-termination"):
            terminated = self._terminate_flatpaks(
                identity, _flatpak_targets(targets),
            )
        with _diagnostic_stage("native-termination"):
            terminated += self._terminate_native(
                target_uid, native_targets, patterns, snap_labels, application_ids,
            )
        LOG.info("app-termination.003", terminated_count=terminated)
        return terminated

    def _application_ids(self, target_uid, targets, patterns) -> tuple[str, ...]:
        """Resolve blocked launch targets to the child's desktop identities.

        Desktop application scopes survive a launcher exec'ing a different
        binary (Steam) or an AppImage mounting its payload. Resolve only native
        targets here; Flatpak and Snap retain their own runtime identities.
        """
        native = _native_targets(targets)
        if self._application_catalog is None or not (native or patterns):
            return ()
        try:
            return tuple(sorted({
                app["id"].removesuffix(".desktop")
                for app in self._application_catalog(target_uid)
                if any(target in native or any(
                    self._matches_native_pattern(target, pattern)
                    for pattern in patterns
                ) for target in _native_targets(app["targets"]))
            }))
        except GrantAccountChanged:
            raise
        except Exception as error:
            raise _ApplicationIdentityError("application identity discovery failed") from error

    @staticmethod
    def _unit_escape(value: str) -> str:
        # systemd.unit's string escaping, not its path escaping: desktop IDs
        # contain literal hyphens, which must not become unit separators.
        return "".join(
            chr(byte) if (65 <= byte <= 90 or 97 <= byte <= 122 or
                          48 <= byte <= 57 or byte in b":_.") and
                          not (index == 0 and byte == ord("."))
            else f"\\x{byte:02x}"
            for index, byte in enumerate(value.encode("utf-8"))
        )

    @classmethod
    def _matches_application_scope(cls, cgroup: str, target_uid: int,
                                   application_ids: tuple[str, ...]) -> bool:
        # Accept only application units underneath this child's user manager.
        # Never select a user/session slice or use a desktop ID substring.
        root = (f"0::/user.slice/user-{target_uid}.slice/"
                f"user@{target_uid}.service/app.slice/")
        for line in cgroup.splitlines():
            if not line.startswith(root):
                continue
            unit = line[len(root):].split("/", 1)[0]
            for application_id in application_ids:
                escaped = re.escape(cls._unit_escape(application_id))
                if re.fullmatch(
                    rf"app-(?:gnome-)?{escaped}"
                    rf"(?:-[A-Za-z0-9_]+\.scope|(?:@[A-Za-z0-9_]+)?\.service)",
                    unit,
                ):
                    return True
        return False

    @staticmethod
    def _identity(target_uid: int):
        if type(target_uid) is not int or not 0 < target_uid <= (1 << 32) - 1:
            raise AppTerminationError("invalid target account")
        try:
            identity = pwd.getpwuid(target_uid)
        except KeyError as error:
            raise AppTerminationError("target account is unavailable") from error
        if identity.pw_uid != target_uid or not os.path.isabs(identity.pw_dir):
            raise AppTerminationError("target account identity changed")
        return identity

    def _matching_native_processes(
            self, target_uid: int, targets: tuple[str, ...],
            patterns: tuple[str, ...],
            snap_security_labels: dict[str, SnapApp] | None = None,
            application_ids: tuple[str, ...] = ()) -> list[_ProcessMatch]:
        candidates = {}
        appimage_count = 0
        labels = snap_security_labels or {}
        images = {path for app in labels.values() for path in app.files}
        objects = {(dev, ino) for app in labels.values() for dev, ino, _ in app.file_ids}
        unverified_snap = False
        try:
            entries = tuple(self._proc_root.iterdir())
        except OSError as error:
            raise AppTerminationError("process list is unavailable") from error
        try:
            for entry in entries:
                if not entry.name.isascii() or not entry.name.isdigit():
                    continue
                pid = int(entry.name)
                if pid <= 0 or pid == os.getpid():
                    continue
                try:
                    pidfd = self._pidfd_open(pid, 0)
                except OSError as error:
                    if error.errno in {errno.ENOENT, errno.ESRCH}:
                        continue
                    raise AppTerminationError("could not pin a child process") from error
                try:
                    if entry.stat(follow_symlinks=False).st_uid != target_uid:
                        os.close(pidfd)
                        continue
                    if self._process_uids(entry / "status") != (target_uid,) * 4:
                        os.close(pidfd)
                        continue
                    parent_pid, started = self._process_lineage(entry / "stat")
                    executable = os.readlink(entry / "exe")
                    if executable.endswith(" (deleted)"):
                        executable = executable.removesuffix(" (deleted)")
                    security_label = self._process_security_label(entry)
                    profile, _, mode = security_label.partition(" ")
                    snap_process = profile.startswith("snap.") or is_snap_image(executable)
                    snap_label = (
                        profile if mode == "(enforce)" and profile in labels else ""
                    )
                    if labels and not snap_label:
                        # Image identity can disprove closure, but only an
                        # enforcing app label can authorize a signal.
                        uncertain = executable in images or profile.partition("//")[0] in labels
                        if objects and not uncertain:
                            info = (entry / "exe").stat()
                            uncertain = (info.st_dev, info.st_ino) in objects
                        if uncertain:
                            snap_process = True
                            unverified_snap = True
                    native_match = not snap_process and (
                        executable in targets or any(
                            self._matches_native_pattern(executable, pattern)
                            for pattern in patterns
                        )
                    )
                    appimage_match = False
                    if not snap_process and not native_match and (targets or patterns):
                        appimage_match = self._matches_appimage(
                            entry, executable, target_uid, targets, patterns,
                        )
                    scope_match = (
                        not snap_process and bool(application_ids) and
                        self._matches_application_scope(
                            (entry / "cgroup").read_text(encoding="utf-8"),
                            target_uid, application_ids,
                        )
                    )
                except FileNotFoundError:
                    os.close(pidfd)
                    continue
                except OSError as error:
                    os.close(pidfd)
                    if error.errno in {errno.ENOENT, errno.ESRCH}:
                        continue
                    raise AppTerminationError(
                        "could not verify child process ownership"
                    ) from error
                except AppTerminationError:
                    os.close(pidfd)
                    raise
                except UnicodeError as error:
                    os.close(pidfd)
                    raise AppTerminationError("application scope is unavailable") from error
                candidates[pid] = (pidfd, parent_pid, started,
                                   native_match or appimage_match or scope_match,
                                   snap_process, snap_label)
                appimage_count += appimage_match
            selected = {pid for pid, info in candidates.items() if info[3]}
            snap_selected = {pid for pid, info in candidates.items() if info[5]}
            direct_count = len(selected) + len(snap_selected)
            # Record every descendant before sending any signal: launchers can
            # exit first and reparent their games/helpers to the user manager.
            # Start times reject a parent PID reused after the child was born.
            while True:
                descendants = {
                    pid for pid, (_fd, parent, started, _match, snap, _label) in candidates.items()
                    if not snap and parent in selected and candidates[parent][2] <= started
                } - selected
                if not descendants:
                    break
                selected.update(descendants)
            selected.update(snap_selected)
            if unverified_snap and not selected:
                raise AppTerminationError("Snap process closure could not be verified")
            matches = []
            for pid, (pidfd, _parent, _started, _match, _snap, label) in candidates.items():
                if pid in selected:
                    matches.append(_ProcessMatch(pid, pidfd, label))
            LOG.info(
                "app-termination.004",
                verified_process_count=len(candidates),
                direct_match_count=direct_count,
                descendant_match_count=len(selected) - direct_count,
                appimage_match_count=appimage_count,
            )
        except Exception:
            for pidfd, *_rest in candidates.values():
                os.close(pidfd)
            raise
        for pid, (pidfd, *_rest) in candidates.items():
            if pid not in selected:
                os.close(pidfd)
        # Children first reduces the opportunity for a launcher exit to orphan
        # a still-running payload; all identities remain pinned by pidfd.
        def ancestry_depth(pid):
            ancestors = set()
            while pid in selected and pid not in ancestors:
                ancestors.add(pid)
                pid = candidates[pid][1]
            return len(ancestors)

        matches.sort(key=lambda match: ancestry_depth(match.pid), reverse=True)
        return matches

    def _matches_appimage(self, entry: Path, executable: str, target_uid: int,
                          targets: tuple[str, ...], patterns: tuple[str, ...]) -> bool:
        """Match a mounted payload after an AppImage update or scope change.

        APPIMAGE/APPDIR are the documented AppImage runtime interface. Require
        the kernel-reported executable to be inside that exact child-owned
        FUSE mount: inherited environment alone must not select another app.
        Paths and environment contents must never appear in diagnostic logs.
        """
        if not any(value.endswith(".AppImage") for value in (*targets, *patterns)):
            return False
        with (entry / "environ").open("rb") as stream:
            environment = stream.read(MAX_PROCESS_ENVIRONMENT_BYTES + 1)
        if len(environment) > MAX_PROCESS_ENVIRONMENT_BYTES:
            raise AppTerminationError("application runtime identity exceeds size limit")
        values = {}
        for field in environment.split(b"\0"):
            key, separator, value = field.partition(b"=")
            if separator and key in {b"APPIMAGE", b"APPDIR"}:
                if key in values:
                    return False
                values[key] = os.fsdecode(value)
        source = values.get(b"APPIMAGE", "")
        mount = values.get(b"APPDIR", "")
        if (not os.path.isabs(source) or not source.endswith(".AppImage") or
                not os.path.isabs(mount) or mount == "/" or
                os.path.normpath(mount) != mount or
                not executable.startswith(mount + "/")):
            return False
        if source not in targets and not any(
                self._matches_native_pattern(source, pattern) for pattern in patterns):
            return False
        # mountinfo escapes whitespace and backslashes as octal sequences.
        # Use this process's namespace; the broker has a private /tmp.
        with (entry / "mountinfo").open("r", encoding="utf-8", errors="surrogateescape") as stream:
            for line in stream:
                fields = line.split()
                if "-" not in fields or len(fields) < 10:
                    continue
                separator = fields.index("-")
                if separator < 6 or len(fields) <= separator + 3:
                    continue
                mountpoint = re.sub(
                    r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), fields[4],
                )
                if (mountpoint == mount and fields[separator + 1].startswith("fuse.") and
                        f"user_id={target_uid}" in fields[separator + 3].split(",")):
                    return True
        return False

    @staticmethod
    def _process_lineage(stat_path: Path) -> tuple[int, int]:
        try:
            # comm may contain spaces and parentheses. Fields after its final
            # ')' start at state (3); PPid is 4 and starttime is 22.
            fields = stat_path.read_bytes().rsplit(b")", 1)[1].split()
            parent, started = int(fields[1]), int(fields[19])
            if parent < 0 or started < 0:
                raise ValueError
            return parent, started
        except (ValueError, IndexError) as error:
            raise AppTerminationError("process lineage is unavailable") from error

    @staticmethod
    def _matches_native_pattern(executable: str, pattern: str) -> bool:
        executable_directory, executable_name = os.path.split(executable)
        pattern_directory, pattern_name = os.path.split(pattern)
        return (
            executable_directory == pattern_directory and
            fnmatch.fnmatchcase(executable_name, pattern_name)
        )

    @staticmethod
    def _process_uids(status_path: Path) -> tuple[int, int, int, int]:
        try:
            with status_path.open("r", encoding="ascii", errors="strict") as status:
                for line in status:
                    if not line.startswith("Uid:"):
                        continue
                    fields = line.removeprefix("Uid:").split()
                    if len(fields) != 4:
                        break
                    return tuple(int(field, 10) for field in fields)
        except OSError as error:
            if error.errno in {errno.ENOENT, errno.ESRCH}:
                raise
            raise AppTerminationError("process ownership is unavailable") from error
        except (UnicodeError, ValueError) as error:
            raise AppTerminationError("process ownership is unavailable") from error
        raise AppTerminationError("process ownership is unavailable")

    @staticmethod
    def _process_security_label(process: Path) -> str:
        """Read the kernel-applied AppArmor identity for one Snap process."""
        try:
            # The generic attr/current can belong to a different stacked LSM.
            with (process / "attr/apparmor/current").open("rb") as stream:
                value = stream.read(4097)
            if len(value) > 4096:
                raise AppTerminationError("process security identity exceeds size limit")
            return value.decode("utf-8", errors="surrogateescape").strip()
        except OSError as error:
            if error.errno in {errno.ENOENT, errno.ESRCH, errno.EINVAL, errno.EOPNOTSUPP}:
                return ""
            raise AppTerminationError(
                "process security identity is unavailable"
            ) from error

    def _terminate_native(self, target_uid: int, targets: tuple[str, ...],
                          patterns: tuple[str, ...],
                          snap_security_labels: dict[str, SnapApp] | None = None,
                          application_ids: tuple[str, ...] = ()) -> int:
        if not targets and not patterns and not snap_security_labels and not application_ids:
            return 0
        terminated = 0
        empty_pass = False
        for _pass in range(MAX_NATIVE_TERMINATION_PASSES):
            matches = self._matching_native_processes(
                target_uid, targets, patterns, snap_security_labels, application_ids,
            )
            if not matches:
                if not snap_security_labels or empty_pass:
                    return terminated
                # Let an in-flight exec that crossed the hook just before
                # the swap become visible. Require two consecutive scans.
                empty_pass = True
                time.sleep(0.05)
                continue
            empty_pass = False
            signaled = []
            try:
                for match in matches:
                    pidfd = match.descriptor
                    try:
                        if match.snap_label and not self._recheck_snap_process(target_uid, match):
                            continue
                        self._pidfd_send_signal(pidfd, signal.SIGKILL, None, 0)
                    except OSError as error:
                        if error.errno == errno.ESRCH:
                            continue
                        raise AppTerminationError(
                            "could not terminate a child process"
                        ) from error
                    signaled.append(pidfd)
                    terminated += 1
                self._wait_for_exit(signaled)
            finally:
                for match in matches:
                    os.close(match.descriptor)
        remaining = self._matching_native_processes(
            target_uid, targets, patterns, snap_security_labels, application_ids,
        )
        for match in remaining:
            os.close(match.descriptor)
        if remaining:
            raise AppTerminationError("blocked child processes are still running")
        return terminated

    def _recheck_snap_process(self, uid: int, match: _ProcessMatch) -> bool:
        entry = self._proc_root / str(match.pid)
        try:
            return (entry.stat(follow_symlinks=False).st_uid == uid and
                    self._process_uids(entry / "status") == (uid,) * 4 and
                    self._process_security_label(entry) == f"{match.snap_label} (enforce)")
        except OSError as error:
            if error.errno in {errno.ENOENT, errno.ESRCH}:
                return False
            raise

    def _wait_for_exit(self, pidfds: list[int]) -> None:
        remaining = set(pidfds)
        deadline = self._monotonic() + PROCESS_EXIT_TIMEOUT_SECONDS
        while remaining:
            timeout = deadline - self._monotonic()
            if timeout <= 0:
                raise AppTerminationError("child process termination timed out")
            try:
                readable, _, _ = select.select(tuple(remaining), (), (), timeout)
            except OSError as error:
                raise AppTerminationError("could not verify child process exit") from error
            if not readable:
                raise AppTerminationError("child process termination timed out")
            remaining.difference_update(readable)

    def _run_flatpak(self, identity, arguments: list[str], *, capture: bool):
        environment = {
            "HOME": identity.pw_dir,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "XDG_RUNTIME_DIR": str(self._runtime_root / str(identity.pw_uid)),
        }
        try:
            if not capture:
                result = subprocess.run(
                    [self._flatpak, *arguments],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=FLATPAK_TIMEOUT_SECONDS,
                    check=False,
                    shell=False,
                    close_fds=True,
                    cwd="/",
                    env=environment,
                    user=identity.pw_uid,
                    group=identity.pw_gid,
                    extra_groups=(),
                    umask=0o077,
                )
                _log_flatpak_result(arguments, result)
                return result
            with tempfile.TemporaryFile() as output:
                result = subprocess.run(
                    [self._flatpak, *arguments],
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.DEVNULL,
                    timeout=FLATPAK_TIMEOUT_SECONDS,
                    check=False,
                    shell=False,
                    close_fds=True,
                    cwd="/",
                    env=environment,
                    user=identity.pw_uid,
                    group=identity.pw_gid,
                    extra_groups=(),
                    umask=0o077,
                )
                _log_flatpak_result(arguments, result)
                output.flush()
                if os.fstat(output.fileno()).st_size > MAX_FLATPAK_OUTPUT_BYTES:
                    raise AppTerminationError("Flatpak process list is too large")
                output.seek(0)
                encoded = output.read(MAX_FLATPAK_OUTPUT_BYTES + 1)
                return result, encoded
        except subprocess.TimeoutExpired as error:
            raise AppTerminationError("Flatpak termination timed out") from error
        except OSError as error:
            raise AppTerminationError("Flatpak is unavailable") from error

    def _flatpak_instance_root(self, identity) -> Path:
        return self._runtime_root / str(identity.pw_uid) / ".flatpak"

    def _flatpak_instances(self, identity) -> tuple[tuple[str, str], ...]:
        result, encoded = self._run_flatpak(
            identity,
            [
                "ps",
                "--columns=instance:full,application:full,arch:full,branch:full",
            ],
            capture=True,
        )
        if result.returncode != 0:
            raise AppTerminationError("Flatpak process discovery failed")
        try:
            output = encoded.decode("utf-8", errors="strict")
        except UnicodeDecodeError as error:
            raise AppTerminationError("Flatpak returned an invalid process list") from error
        instances = []
        for index, line in enumerate(output.splitlines()):
            fields = line.split()
            if not fields:
                continue
            if index == 0 and fields == ["Instance", "Application", "Arch", "Branch"]:
                continue
            if len(fields) != 4 or not FLATPAK_INSTANCE_RE.fullmatch(fields[0]):
                raise AppTerminationError("Flatpak returned an invalid process list")
            instance, application, architecture, branch = fields
            if (not FLATPAK_ID_RE.fullmatch(application) or
                    not FLATPAK_COMPONENT_RE.fullmatch(architecture) or
                    not FLATPAK_COMPONENT_RE.fullmatch(branch)):
                raise AppTerminationError("Flatpak returned an invalid process list")
            instances.append((instance, f"app/{application}/{architecture}/{branch}"))
        return tuple(instances)

    def _terminate_flatpaks(self, identity, targets: tuple[str, ...]) -> int:
        if not targets:
            return 0
        # A missing per-UID Flatpak instance directory proves this UID has no
        # running Flatpak instance, and avoids requiring Flatpak when only a
        # stale saved target remains after the package was removed.
        if not self._flatpak_instance_root(identity).is_dir():
            LOG.info("app-termination.flatpak-stage", stage="no-runtime")
            return 0
        LOG.info("app-termination.flatpak-stage", stage="discover")
        instances = self._flatpak_instances(identity)
        selected = []
        for instance, full_ref in instances:
            application = full_ref.split("/", 3)[1]
            if full_ref in targets or application in targets:
                selected.append(instance)
        LOG.info("app-termination.flatpak-stage", stage="terminate")
        for instance in selected:
            result = self._run_flatpak(identity, ["kill", instance], capture=False)
            if result.returncode != 0:
                raise AppTerminationError("Flatpak instance termination failed")
        LOG.info("app-termination.flatpak-stage", stage="verify")
        remaining = {
            instance for instance, full_ref in self._flatpak_instances(identity)
            if full_ref in targets or full_ref.split("/", 3)[1] in targets
        }
        LOG.info("app-termination.flatpak-verification",
                 selected_count=len(selected), remaining_count=len(remaining))
        if remaining:
            raise AppTerminationError("blocked Flatpak instances are still running")
        return len(selected)
