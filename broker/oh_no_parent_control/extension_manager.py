"""Activate the packaged child extension for one local account."""

from __future__ import annotations

import ast
from contextlib import contextmanager, suppress
from common.oh_no_parent_control_ui.diagnostic_events import (
    emit_failure_once, error_code, get_logger, gio_error_category, operation, record_exception,
)
import os
import pwd
import re
import selectors
import stat
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

from .child_bus import connect_child_bus

UUID = "oh-no-parent-control@tech.puffyslippers.com"
SHELL_NAME = "org.gnome.Shell"
DBUS_NAME = "org.freedesktop.DBus"
DBUS_PATH = "/org/freedesktop/DBus"
SCHEMA = "org.gnome.shell"
ENABLED_KEY = "enabled-extensions"
DISABLED_KEY = "disabled-extensions"
DISABLE_ALL_KEY = "disable-user-extensions"
DISABLE_VERSION_CHECK_KEY = "disable-extension-version-validation"
COMMAND_TIMEOUT_SECONDS = 10
LIVE_SETTINGS_TIMEOUT_SECONDS = 4
PRIVATE_SESSION_OUTPUT_LIMIT = 1024 * 1024
LOG = get_logger("extension-manager")
LOAD_ASSETS = {"indicatorLogic.mjs": "indicator-logic", "diagnosticEvents.mjs": "diagnostic-events"}


class ChildExtensionUnavailable(RuntimeError):
    """A child-local dependency prevents activation without changing policy."""


class ChildExtensionSessionLost(ChildExtensionUnavailable):
    """The live session required by an in-flight operation disappeared."""


class _CommandCancelled(TimeoutError):
    """The monitor requested shutdown during an operation."""


class ChildExtensionFailed(RuntimeError):
    """Shell confirmed a failed child extension; automatic retries must stop."""


def _load_error_fields(info):
    """Project untrusted Shell details; never return paths or error text."""
    states = {1: "active", 2: "inactive", 3: "error", 4: "out-of-date",
              5: "downloading", 6: "initialized", 99: "uninstalled"}
    state = info.get("state")
    error = info.get("error")
    asset, reason = "other", "other"
    if isinstance(error, str):
        # Require an exact shipped URI, not a basename in a private path.
        for name, category in LOAD_ASSETS.items():
            uri = f"file:///usr/share/gnome-shell/extensions/{UUID}/{name}"
            if error.startswith("ImportError: Unable to load file from: " + uri + " ("):
                asset = category
                if error.endswith(": Operation not permitted)"):
                    reason = "import-operation-not-permitted"
                elif error.endswith(": Permission denied)"):
                    reason = "import-permission-denied"
                elif error.endswith(": No such file or directory)"):
                    reason = "import-file-missing"
                else:
                    reason = "import-failed"
                break
        if not error:
            reason = "none"
    return {"state": states.get(state, "other") if type(state) in (int, float) else "other",
            "asset": asset, "reason": reason}


def _command_diagnostics(arguments):
    # Only fixed executable/key categories cross the privacy boundary. Never
    # include argv values: extension lists may contain private identifiers.
    tool = arguments[0] if arguments else "other"
    key = (arguments[3] if tool == "gsettings" and len(arguments) > 3
           else "none")
    return {
        "tool": tool if tool in {"gsettings", "gnome-extensions", "gdbus"} else "other",
        "key": key if key in {ENABLED_KEY, DISABLED_KEY, DISABLE_ALL_KEY,
                              DISABLE_VERSION_CHECK_KEY, "none"} else "other",
    }


def _stderr_reason(value):
    # Inspect subprocess text transiently; emit a closed category only. Force
    # the command locale below so upstream warning markers are predictable.
    if not isinstance(value, str) or not value.strip():
        return None
    if "failed to commit changes to dconf" in value:
        if "org.freedesktop.DBus.Error.ServiceUnknown" in value:
            return "dconf-service-missing"
        if "org.freedesktop.DBus.Error.Spawn" in value:
            return "dconf-service-start-failed"
        if "Permission denied" in value or "org.freedesktop.DBus.Error.AccessDenied" in value:
            return "dconf-access-denied"
        if "Read-only file system" in value:
            return "dconf-read-only"
        return "dconf-commit-failed"
    if "Using the 'memory' GSettings backend" in value:
        return "settings-memory-backend"
    if "The key is not writable" in value:
        return "settings-not-writable"
    if "No such schema" in value:
        return "settings-schema-missing"
    if "dconf will not work properly" in value:
        return "dconf-runtime-unavailable"
    return "other"


def _run_private_session(command, *, timeout, **options):
    """Capture bounded output until the private session launcher exits."""
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, **options) as process:
        try:
            with selectors.DefaultSelector() as ready, os.fdopen(os.pidfd_open(process.pid), "rb") as exited:
                ready.register(exited, selectors.EVENT_READ)
                output = {process.stdout: bytearray(), process.stderr: bytearray()}
                for stream in output:
                    ready.register(stream, selectors.EVENT_READ)
                running = True
                oversized = set()
                while ready.get_map() and (running or not oversized):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, timeout, stderr=(
                            output[process.stderr].decode(process.stderr.encoding, errors="replace")))
                    events = ready.select(remaining if running else 0)
                    # Activated services can retain the pipes. Once the
                    # launcher exits, drain available bytes without waiting for EOF.
                    if not events and not running:
                        break
                    for key, _ in events:
                        stream = key.fileobj
                        if stream is exited:
                            running = False
                            ready.unregister(exited)
                            continue
                        chunk = os.read(key.fd, 65536)
                        if not chunk:
                            ready.unregister(stream)
                        elif stream not in oversized:
                            buffer = output[stream]
                            if len(buffer) + len(chunk) > PRIVATE_SESSION_OUTPUT_LIMIT:
                                # Let the launcher shut down its bus before
                                # rejecting the result. Discard further output.
                                oversized.add(stream)
                            else:
                                buffer.extend(chunk)
                returncode = process.wait()
        except BaseException:
            process.kill()
            raise
        if oversized:
            raise OSError("private GNOME command output is too large")
        result = subprocess.CompletedProcess(
            command, returncode, output[process.stdout].decode(process.stdout.encoding),
            output[process.stderr].decode(process.stderr.encoding, errors="replace"))
    result.check_returncode()
    return result


class ExtensionManager:
    def __init__(
            self,
            installation=Path(
                "/usr/share/gnome-shell/extensions/"
                "oh-no-parent-control@tech.puffyslippers.com"
            ),
            runtime_root=Path("/run/user"),
            *,
            installation_owner=0):
        self.installation = Path(installation)
        self.runtime_root = Path(runtime_root)
        self.installation_owner = installation_owner
        self._command_context = threading.local()

    @contextmanager
    def command_budget(self, seconds, cancelled):
        """Bound a monitor operation, including all commands and rollback reads."""
        previous = getattr(self._command_context, "budget", None)
        self._command_context.budget = (time.monotonic() + seconds, cancelled)
        try:
            yield
        finally:
            if previous is None:
                del self._command_context.budget
            else:
                self._command_context.budget = previous

    def session_bus_endpoint(self, uid):
        """Resolve the account and its ownership-checked live bus together."""
        try:
            account, _home = self._account(uid)
        except KeyError:
            # A watch can outlive the NSS entry until the next refresh.
            return None
        address = self._live_session_address(account)
        return (account, address) if address is not None else None

    def session_bus_address(self, uid):
        """Return the ownership-checked live bus address when available."""
        endpoint = self.session_bus_endpoint(uid)
        return endpoint[1] if endpoint is not None else None

    @contextmanager
    def live_child_bus(self, endpoint, timeout, *, cancelled):
        """Authenticate on a previously resolved live child-bus endpoint."""
        with self.command_budget(timeout, cancelled):
            account, address = endpoint
            with self._live_child_bus(account, address, timeout) as (connection, _context, remaining):
                yield connection, remaining

    def _live_session_address(self, account):
        _command, environment, transport = self._command(account, ())
        return environment.get("DBUS_SESSION_BUS_ADDRESS") if transport == "live-session" else None

    @staticmethod
    def _account(uid):
        account = pwd.getpwuid(uid)
        home = Path(account.pw_dir).resolve()
        if (uid == 0 or not home.is_absolute() or home == Path("/") or
                home.parent != Path("/home")):
            raise RuntimeError("child account has an unsafe home directory")
        return account, home

    def _account_with_verified_home(self, uid):
        account, home = self._account(uid)
        if home.is_symlink() or not home.is_dir() or home.stat().st_uid != uid:
            raise RuntimeError("child home directory has unsafe ownership")
        return account

    def _command(self, account, arguments, *, disconnected_socket=None):
        environment = {
            "HOME": account.pw_dir,
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "LC_MESSAGES": "C",
            "LOGNAME": account.pw_name,
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "USER": account.pw_name,
        }
        runtime = self.runtime_root / str(account.pw_uid)
        bus = runtime / "bus"
        try:
            runtime_status = runtime.lstat()
        except FileNotFoundError:
            return ["dbus-run-session", "--", *arguments], environment, "offline"
        if (runtime.is_symlink() or not stat.S_ISDIR(runtime_status.st_mode) or
                runtime_status.st_uid != account.pw_uid):
            raise RuntimeError("child runtime directory is unsafe")
        try:
            bus_status = bus.lstat()
        except FileNotFoundError:
            return ["dbus-run-session", "--", *arguments], environment, "offline"
        if (bus.is_symlink() or not stat.S_ISSOCK(bus_status.st_mode) or
                bus_status.st_uid != account.pw_uid):
            raise RuntimeError("child session bus is unsafe")
        environment["XDG_RUNTIME_DIR"] = str(runtime)
        if disconnected_socket is not None and os.path.samestat(bus_status, disconnected_socket):
            # Keep dconf on the validated runtime cache used for readback.
            return ["dbus-run-session", "--", *arguments], environment, "offline"
        environment["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
        return list(arguments), environment, "live-session"

    def _run_as(self, account, *arguments):
        return self._run_command(account, arguments)

    def _retry_settings_command(self, account, arguments, deadline):
        from gi.repository import GLib

        command, environment, transport = self._command(account, arguments)
        if transport == "offline":
            return command, environment, transport
        bus = Path(environment["XDG_RUNTIME_DIR"]) / "bus"
        try:
            socket_status = bus.lstat()
        except FileNotFoundError:
            return self._command(account, arguments)
        # Let a reachable replacement bus notify Shell. If the probe loses
        # its endpoint, bypass it only while the same socket inode remains.
        try:
            with self._live_child_bus(account, environment["DBUS_SESSION_BUS_ADDRESS"],
                                      min(2, deadline - time.monotonic())):
                return command, environment, transport
        except ChildExtensionSessionLost:
            pass
        except (FileNotFoundError, GLib.Error) as error:
            # A new bus may already exist by the time the probe classifies
            # the old socket's disappearance.
            if (getattr(error, "filename", None) != str(bus) and
                    gio_error_category(error) != "not-found"):
                raise
        return self._command(account, arguments, disconnected_socket=socket_status)

    def _run_command(self, account, arguments, *, require_live=False,
                     timeout=COMMAND_TIMEOUT_SECONDS, shell_owner=None):
        budget = getattr(self._command_context, "budget", None)
        if budget is not None:
            deadline, cancelled = budget
            timeout = min(timeout, deadline - time.monotonic())
            if cancelled.is_set():
                raise _CommandCancelled("child extension operation was interrupted")
            if timeout <= 0:
                raise TimeoutError("child extension operation was interrupted")
        command, environment, transport = self._command(account, arguments)
        if require_live and transport != "live-session":
            raise ChildExtensionSessionLost("child GNOME session is unavailable")
        operation = arguments[1] if len(arguments) > 1 else "unknown"
        if operation not in {"get", "set", "reset", "list", "enable", "disable", "call", "unknown"}:
            operation = "other"
        context = _command_diagnostics(arguments)
        # Most settings reads need only the local dconf database. A service-db
        # profile can need the bus to populate its cache before reading.
        offline_read = transport == "offline" and context["tool"] == "gsettings" and operation == "get"
        retry_settings_write = (transport == "live-session" and not require_live
                                and context["tool"] == "gsettings" and operation == "set")
        attempts = ("private",) if transport == "offline" else ("live",)
        if offline_read:
            attempts = ("local", "private")
        elif retry_settings_write:
            attempts = ("live", "reconnect")
        # Without XDG_RUNTIME_DIR, GLib uses the user's cache directory. Other
        # dconf databases emit the same warning and cannot be fixed by the bus.
        cache_warning = f"unable to open file '{account.pw_dir.rstrip('/')}/.cache/dconf-service/"
        deadline = time.monotonic() + timeout
        if budget is not None:
            deadline = min(deadline, budget[0])
        logged_transport = None
        try:
            for mode in attempts:
                attempt, attempt_env = command, environment
                if mode == "local":
                    # Let dconf report an uninitialized service database without
                    # discovering a child-owned cache socket first.
                    attempt = list(arguments)
                    attempt_env = dict(environment, DBUS_SESSION_BUS_ADDRESS="unix:path=/dev/null")
                elif mode == "reconnect":
                    attempt, attempt_env, transport = self._retry_settings_command(account, arguments, deadline)
                if transport != logged_transport or mode == "reconnect":
                    LOG.info("extension-manager.001", operation=operation, transport=transport)
                    LOG.info("extension-manager.command", operation=operation, transport=transport,
                             tool=context["tool"], key=context["key"])
                    logged_transport = transport
                if budget is not None and cancelled.is_set():
                    raise _CommandCancelled("child extension operation was interrupted")
                timeout = deadline - time.monotonic()
                if timeout <= 0:
                    raise TimeoutError("child extension operation was interrupted")
                options = dict(env=attempt_env, user=account.pw_uid, group=account.pw_gid,
                               extra_groups=(), timeout=timeout)
                if transport == "offline" and mode != "local":
                    result = _run_private_session(attempt, **options)
                else:
                    result = subprocess.run(attempt, check=True, text=True, capture_output=True,
                                            **options)
                self._log_stderr(result.stderr, operation, transport, context)
                degraded_read = offline_read and any(
                        cache_warning in line and line.endswith("; expect degraded performance")
                        for line in (result.stderr or "").splitlines())
                uncommitted_write = (retry_settings_write and mode == "live"
                                     and _stderr_reason(result.stderr) == "dconf-commit-failed")
                # dconf can exit successfully even when it could not commit
                # a write or populate the service database for a read.
                if not (degraded_read or uncommitted_write):
                    break
            else:
                raise OSError("dconf settings database is unavailable")
        except _CommandCancelled:
            raise
        except (OSError, subprocess.SubprocessError) as error:
            self._log_stderr(getattr(error, "stderr", None), operation, transport, context)
            LOG.error(
                "extension-manager.002",
                operation=operation,
                transport=transport,
                error_type=error_code(error),
            )
            if budget is not None and cancelled.is_set():
                raise _CommandCancelled("child extension operation was interrupted") from error
            if (require_live and isinstance(error, subprocess.CalledProcessError) and
                    self._live_command_session_lost(account, shell_owner, deadline)):
                raise ChildExtensionSessionLost("child GNOME session is unavailable") from error
            raise RuntimeError("child GNOME interface is unavailable") from error
        LOG.info("extension-manager.003", operation=operation, transport=transport)
        return result

    def collect_diagnostics(self, uids, *, saved_states=None, operation_ids=None):
        """Read failed imports outside the extension, including before enable().

        One shared eight-second budget bounds the whole export observation.
        Nothing here enables extensions, writes settings, or changes policy.
        """
        deadline = time.monotonic() + 8
        observed_assets = set()
        for uid in uids:
            if time.monotonic() >= deadline:
                LOG.warning("extension-manager.diagnostic-probe", stage="account", outcome="budget-exhausted")
                break
            with operation(reuse=(operation_ids or {}).get(uid)):
                self._collect_account_diagnostics(uid, deadline, observed_assets, saved_states)

    def _collect_account_diagnostics(self, uid, deadline, observed_assets, saved_states):
        from gi.repository import GLib

        snapshot = dict(saved_control=(saved_states or {}).get(uid, "unknown"),
                        session_bus="unknown", global_disabled="unknown",
                        enabled_entry="unknown", disabled_entry="unknown")
        stage = "account"
        try:
            account, _home = self._account(uid)
            snapshot["session_bus"] = self._session_transport(account)
            # A failed key must not hide the other settings or Shell evidence.
            for key, field in ((ENABLED_KEY, "enabled_entry"),
                               (DISABLED_KEY, "disabled_entry"),
                               (DISABLE_ALL_KEY, "global_disabled")):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    LOG.warning("extension-manager.diagnostic-probe", stage=key, outcome="budget-exhausted")
                    continue
                try:
                    if key == DISABLE_ALL_KEY:
                        value = self._boolean(account, key, timeout=remaining)
                        snapshot[field] = "true" if value else "false"
                    else:
                        value = self._list(account, key, timeout=remaining, require_live=False)
                        snapshot[field] = "present" if UUID in value else "absent"
                    LOG.info("extension-manager.diagnostic-probe", stage=key, outcome="complete")
                except Exception as error:
                    LOG.warning("extension-manager.diagnostic-probe", stage=key, outcome="unavailable")
                    record_exception(error)
            stage = "shell"
            if snapshot["session_bus"] != "live-session":
                LOG.info("extension-manager.diagnostic-probe", stage=stage, outcome="offline")
                return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                LOG.warning("extension-manager.diagnostic-probe", stage=stage, outcome="budget-exhausted")
                return
            result = self._run_command(account, (
                "gdbus", "call", "--session", "--dest", "org.freedesktop.DBus",
                "--object-path", "/org/freedesktop/DBus", "--method",
                "org.freedesktop.DBus.NameHasOwner", "org.gnome.Shell"),
                require_live=True, timeout=remaining)
            if result.stdout.strip() == "(false,)":
                LOG.info("extension-manager.diagnostic-probe", stage=stage, outcome="no-shell")
                return
            if result.stdout.strip() != "(true,)":
                raise ValueError("invalid Shell availability")
            LOG.info("extension-manager.diagnostic-probe", stage=stage, outcome="complete")
            stage = "extension-info"
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                LOG.warning("extension-manager.diagnostic-probe", stage=stage, outcome="budget-exhausted")
                return
            result = self._run_command(account, (
                "gdbus", "call", "--session", "--dest", "org.gnome.Shell.Extensions",
                "--object-path", "/org/gnome/Shell/Extensions", "--method",
                "org.gnome.Shell.Extensions.GetExtensionInfo", UUID),
                require_live=True, timeout=remaining)
            if len(result.stdout) > 65536:
                raise ValueError("oversized extension info")
            info, = GLib.Variant.parse(GLib.VariantType.new("(a{sv})"),
                                      result.stdout, None, None).unpack()
            fields = _load_error_fields(info)
            if fields["state"] == "error":
                LOG.error("extension-manager.load-state", state=fields["state"], asset=fields["asset"], reason=fields["reason"])
            else:
                LOG.info("extension-manager.load-state", state=fields["state"], asset=fields["asset"], reason=fields["reason"])
            LOG.info("extension-manager.diagnostic-probe", stage=stage, outcome="complete")
            if fields["asset"] != "other" and fields["asset"] not in observed_assets:
                observed_assets.add(fields["asset"])
                self._payload_diagnostics(fields["asset"], deadline)
        except Exception as error:
            LOG.warning("extension-manager.diagnostic-probe", stage=stage, outcome="unavailable")
            LOG.warning("extension-manager.load-observation", outcome="unavailable")
            record_exception(error)
        finally:
            LOG.info("extension-manager.diagnostic-snapshot", saved_control=snapshot["saved_control"],
                     session_bus=snapshot["session_bus"], global_disabled=snapshot["global_disabled"],
                     enabled_entry=snapshot["enabled_entry"], disabled_entry=snapshot["disabled_entry"])

    def _payload_diagnostics(self, asset, deadline):
        name = next(name for name, category in LOAD_ASSETS.items() if category == asset)
        path = f"/usr/share/gnome-shell/extensions/{UUID}/{name}"

        def query(*arguments):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError()
            result = subprocess.run(arguments, check=True, text=True, capture_output=True,
                                    env={"PATH": "/usr/bin:/usr/sbin:/bin:/sbin", "LC_ALL": "C"},
                                    timeout=remaining)
            if len(result.stdout) > 16 * 1024 * 1024:
                raise ValueError("oversized policy observation")
            return result.stdout

        values = {"asset": asset, "file_type": "unknown", "trust": "unknown",
                  "filter": "unknown", "language_policy": "unknown"}
        # Each fixed, read-only query fails independently. Full database/rule
        # output is transient and is never attached or sent to a logger.
        try:
            kind = query("fapolicyd-cli", "--ftype", path).strip()
            values["file_type"] = "javascript" if kind in {
                "application/javascript", "text/javascript"} else "other"
        except Exception:
            pass
        try:
            rows = query("fapolicyd-cli", "--dump-db").splitlines()
            paths = []
            for row in rows:
                # Paths elsewhere in the DB can contain spaces. Parse numeric
                # size/hash from the right and discard them and every path.
                source, entry = row.split(None, 1)
                entry_path, size, digest = entry.rsplit(None, 2)
                if (source not in {"rpmdb", "file"} or not size.isdecimal() or
                        not re.fullmatch(r"[0-9a-fA-F]{64}", digest)):
                    raise ValueError("unsupported trust database format")
                paths.append(entry_path)
            values["trust"] = "present" if path in paths else "absent"
        except Exception:
            pass
        try:
            result = query("fapolicyd-cli", "--test-filter", path).splitlines()
            if result and result[-1] in {"decision include", "decision exclude"}:
                values["filter"] = "included" if result[-1] == "decision include" else "excluded"
        except Exception:
            pass
        try:
            policy = query("fapolicyd-cli", "--list")
            # Describe this reviewed rule pattern, not arbitrary policy text or
            # an acknowledgement of the daemon's active generation.
            languages = next((line for line in policy.splitlines()
                              if "%languages=" in line), "")
            if ("application/javascript" in languages or "text/javascript" in languages) and (
                    "allow perm=open all : ftype=%languages trust=1" in policy and
                    "deny_audit perm=any all : ftype=%languages" in policy):
                values["language_policy"] = "trusted-only-rule-present"
            else:
                values["language_policy"] = "other"
        except Exception:
            pass
        LOG.info("extension-manager.payload-policy", asset=values["asset"],
                 file_type=values["file_type"], trust=values["trust"],
                 filter=values["filter"], language_policy=values["language_policy"])

    @staticmethod
    def _log_stderr(value, operation, transport, context):
        # dbus-run-session can return the child's successful status even when
        # its daemon failed. Preserve that independent cause alongside dconf's
        # commit warning. Match fixed C-locale markers, never export raw stderr.
        if isinstance(value, str) and "dbus-run-session: dbus-daemon exited with code" in value:
            reason = "startup-failed"
            if "Cannot acquire AVC netlink fd: Address family not supported by protocol" in value:
                reason = "selinux-netlink-family-unavailable"
            LOG.error("extension-manager.session-bus-failure", operation=operation,
                      transport=transport, reason=reason, tool=context["tool"], key=context["key"])
        reason = _stderr_reason(value)
        if reason is not None:
            LOG.warning("extension-manager.command-warning", operation=operation,
                        transport=transport, reason=reason, tool=context["tool"], key=context["key"])

    @staticmethod
    def _verify_setting(key, matches, stage):
        if matches:
            LOG.info("extension-manager.setting-verification", key=key, matches=matches, stage=stage)
        else:
            LOG.error("extension-manager.setting-verification", key=key, matches=matches, stage=stage)
        return matches

    def _session_transport(self, account):
        return self._command(account, ("gsettings",))[2]

    def _live_command_session_lost(self, account, owner, deadline):
        try:
            if self._session_transport(account) == "offline":
                return True
            remaining = deadline - time.monotonic()
            if owner is not None and remaining > 0:
                return self._shell_owner(account, timeout=min(2, remaining)) != owner
        except ChildExtensionSessionLost:
            return True
        except _CommandCancelled:
            raise
        except (OSError, RuntimeError, ValueError):
            pass  # An inconclusive probe cannot replace the command failure.
        return False

    @contextmanager
    def _live_child_bus(self, account, address, timeout):
        from gi.repository import GLib

        context = GLib.MainContext.new()
        connection = attempt = None
        connected = []
        budget = getattr(self._command_context, "budget", None)
        deadline = time.monotonic() + timeout
        if budget is not None:
            deadline = min(deadline, budget[0])

        def check_cancelled():
            if budget is not None and budget[1].is_set():
                raise _CommandCancelled("child extension observation was interrupted")

        def remaining():
            check_cancelled()
            if connection is not None and connection.is_closed():
                raise ChildExtensionSessionLost("child GNOME session is unavailable")
            seconds = deadline - time.monotonic()
            if seconds <= 0:
                raise TimeoutError("child extension observation was interrupted")
            return seconds

        context.push_thread_default()
        try:
            attempt = connect_child_bus(account, address, context,
                lambda result, error: connected.append((result, error)),
                timeout=min(2, remaining()))
            while not connected:
                seconds = remaining()
                if not context.iteration(False):
                    time.sleep(min(0.01, seconds))
            connection, error = connected[0]
            if error is not None:
                raise error
            if address != self._live_session_address(account):
                raise ChildExtensionSessionLost("child GNOME session changed")
            remaining()
            yield connection, context, remaining
        except (GLib.Error, OSError, RuntimeError) as error:
            if isinstance(error, (ChildExtensionSessionLost, _CommandCancelled)):
                raise
            check_cancelled()
            if (gio_error_category(error) == "disconnected" or
                    isinstance(error, (GLib.Error, FileNotFoundError)) and
                    self._live_session_address(account) is None):
                raise ChildExtensionSessionLost("child GNOME session is unavailable") from error
            raise
        finally:
            if attempt is not None:
                attempt.cancel()
                while attempt.pending:
                    if not context.iteration(False):
                        time.sleep(0.01)
            try:
                if connection is None and connected:
                    connection = connected[0][0]
                if connection is not None and not connection.is_closed():
                    try:
                        connection.close_sync(None)
                    except GLib.Error as error:
                        if gio_error_category(error) != "disconnected":
                            raise
            finally:
                context.pop_thread_default()

    @staticmethod
    def _bus_shell_identity(connection, remaining):
        from gi.repository import Gio, GLib

        def call(method, parameters):
            reply = connection.call_sync(DBUS_NAME, DBUS_PATH, DBUS_NAME, method, parameters,
                GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START,
                max(1, int(remaining() * 1000)), None)
            if reply.get_size() > 65536:
                raise ValueError("oversized child session reply")
            return reply.unpack()[0]

        # A restarted bus can assign the same unique name at the same socket.
        # Read the daemon ID and Shell owner on one authenticated connection.
        bus_id = call("GetId", None)
        try:
            owner = call("GetNameOwner", GLib.Variant("(s)", (SHELL_NAME,)))
        except GLib.Error as error:
            if gio_error_category(error) != "no-owner":
                raise
            remaining()
            return None
        remaining()
        if not Gio.dbus_is_guid(bus_id) or not Gio.dbus_is_unique_name(owner):
            LOG.error("extension-manager.invalid-state", source="shell-owner")
            raise RuntimeError("D-Bus returned an invalid GNOME Shell state")
        return bus_id, owner

    def _shell_owner(self, account, *, timeout=COMMAND_TIMEOUT_SECONDS):
        address = self._live_session_address(account)
        if address is None:
            return None
        with self._live_child_bus(account, address, timeout) as (connection, _context, remaining):
            identity = self._bus_shell_identity(connection, remaining)
        LOG.info("extension-manager.004", available=identity is not None)
        return identity

    def _require_shell_owner(self, account, owner):
        if self._shell_owner(account, timeout=2) != owner:
            raise ChildExtensionSessionLost("child GNOME session changed")

    def _list(self, account, key, *, timeout=None, require_live=True):
        arguments = ("gsettings", "get", SCHEMA, key)
        result = (self._run_as(account, *arguments) if timeout is None else
                  self._run_command(account, arguments, require_live=require_live, timeout=timeout))
        try:
            value = ast.literal_eval(result.stdout.strip().removeprefix("@as "))
        except (SyntaxError, ValueError) as error:
            LOG.error("extension-manager.invalid-state", source=key)
            raise RuntimeError("GNOME returned an invalid extension list") from error
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            LOG.error("extension-manager.invalid-state", source=key)
            raise RuntimeError("GNOME returned an invalid extension list")
        LOG.info("extension-manager.list-read", key=key, present=UUID in value,
                 other_count=min(65535, sum(item != UUID for item in value)))
        return value

    def _boolean(self, account, key, *, timeout=None):
        arguments = ("gsettings", "get", SCHEMA, key)
        result = (self._run_as(account, *arguments) if timeout is None else
                  self._run_command(account, arguments, timeout=timeout))
        value = result.stdout.strip()
        if value not in {"true", "false"}:
            LOG.error("extension-manager.invalid-state", source=key)
            raise RuntimeError("GNOME returned an invalid extension switch")
        LOG.info("extension-manager.switch-read", disabled=value == "true")
        return value == "true"

    def _set_list(self, account, key, values):
        self._run_as(account, "gsettings", "set", SCHEMA, key, repr(values))

    def _set_boolean(self, account, key, value):
        self._run_as(account, "gsettings", "set", SCHEMA, key,
                     "true" if value else "false")
        if not self._verify_setting(key, self._boolean(account, key) == value, "switch"):
            raise RuntimeError("GNOME extension switch verification failed")

    def _set_version_check(self, account, value, *, live, shell_owner=None):
        """Observe this setting's unload/reload, never an old active instance."""
        if not live or self._boolean(account, DISABLE_VERSION_CHECK_KEY) == value:
            self._set_boolean(account, DISABLE_VERSION_CHECK_KEY, value)
            return
        from gi.repository import Gio, GLib

        address = self._live_session_address(account)
        if shell_owner is None:
            shell_owner = self._shell_owner(account)
        if address is None or shell_owner is None:
            raise ChildExtensionSessionLost("child GNOME session is unavailable")
        _, unique_name = shell_owner
        owner_departed = False
        unloaded = reloaded = False
        budget = getattr(self._command_context, "budget", None)

        def owner_changed(_connection, _sender, _path, _interface, _member, parameters):
            nonlocal owner_departed
            if parameters.get_size() <= 65536 and parameters.get_type_string() == "(sss)":
                name, old, new = parameters.unpack()
                owner_departed |= name == SHELL_NAME and old == unique_name and old != new

        def changed(_connection, _sender, _path, _interface, _member, parameters):
            nonlocal unloaded, reloaded
            if parameters.get_size() > 65536 or parameters.get_type_string() != "(sa{sv})":
                return
            uuid, info = parameters.unpack()
            state = info.get("state")
            if uuid != UUID or type(state) not in (int, float):
                return
            if state == 99:
                unloaded = True
            # INACTIVE can precede asynchronous enable; the final load states
            # are ACTIVE, ERROR, OUT_OF_DATE or INITIALIZED (not enabled).
            elif unloaded and state in {1, 3, 4, 6}:
                reloaded = True

        with self._live_child_bus(account, address, LIVE_SETTINGS_TIMEOUT_SECONDS) as (connection, context, remaining):
            owner_subscription = connection.signal_subscribe(DBUS_NAME, DBUS_NAME,
                "NameOwnerChanged", DBUS_PATH, SHELL_NAME, Gio.DBusSignalFlags.NONE, owner_changed)
            subscription = None
            try:
                subscription = connection.signal_subscribe(unique_name, "org.gnome.Shell.Extensions",
                    "ExtensionStateChanged", "/org/gnome/Shell", UUID,
                    Gio.DBusSignalFlags.NONE, changed)
                # The round trips order both AddMatch requests before the separate
                # settings write and verify that it still targets the same session.
                if self._bus_shell_identity(connection, remaining) != shell_owner:
                    raise ChildExtensionSessionLost("child GNOME session changed")
                cancelled = budget[1] if budget else threading.Event()
                with self.command_budget(remaining(), cancelled):
                    self._set_boolean(account, DISABLE_VERSION_CHECK_KEY, value)
                while not (reloaded or owner_departed):
                    seconds = remaining()
                    if not context.iteration(False):
                        time.sleep(min(0.01, seconds))
                remaining()
                if owner_departed:
                    raise ChildExtensionSessionLost("child GNOME session changed")
            except (GLib.Error, OSError, RuntimeError) as error:
                if isinstance(error, (ChildExtensionSessionLost, _CommandCancelled)):
                    raise
                if not connection.is_closed():
                    context.iteration(False)  # A synchronous write may have queued owner loss.
                if owner_departed or connection.is_closed():
                    raise ChildExtensionSessionLost("child GNOME session is unavailable") from error
                raise
            finally:
                if subscription is not None:
                    connection.signal_unsubscribe(subscription)
                connection.signal_unsubscribe(owner_subscription)

    def _runtime_state(self, account, *, shell_owner=None):
        from gi.repository import Gio, GLib

        address = self._live_session_address(account)
        if address is None:
            raise ChildExtensionSessionLost("child GNOME session is unavailable")
        # The CLI's separate Extensions proxy can exit while Shell stays up.
        # Read both values from one reply on the authenticated Shell connection.
        elapsed_ms = None
        query_outcome = "other"
        owner_check = "unverified"
        try:
            with self._live_child_bus(account, address, COMMAND_TIMEOUT_SECONDS) as (connection, _, remaining):
                identity = self._bus_shell_identity(connection, remaining)
                if identity is None or (shell_owner is not None and identity != shell_owner):
                    raise ChildExtensionSessionLost("child GNOME session changed")
                try:
                    parameters = GLib.Variant("(s)", (UUID,))
                    reply_type = GLib.VariantType.new("(a{sv})")
                    timeout_ms = max(1, int(remaining() * 1000))
                    started_ns = None
                    with suppress(Exception):
                        started_ns = time.monotonic_ns()
                    try:
                        reply = connection.call_sync(identity[1], "/org/gnome/Shell",
                            "org.gnome.Shell.Extensions", "GetExtensionInfo", parameters,
                            reply_type, Gio.DBusCallFlags.NO_AUTO_START, timeout_ms, None)
                    finally:
                        if started_ns is not None:
                            with suppress(Exception):
                                elapsed_ms = (time.monotonic_ns() - started_ns) // 1_000_000
                    query_outcome = "reply"
                except GLib.Error as error:
                    if elapsed_ms is not None:
                        query_outcome = gio_error_category(error)
                    raise
                finally:
                    # A replaced bus can leave the original connection usable.
                    if self._shell_owner(account, timeout=min(2, remaining())) != identity:
                        owner_check = "changed"
                        raise ChildExtensionSessionLost("child GNOME session changed")
                    owner_check = "same"
                if reply.get_size() > 65536:
                    raise RuntimeError("oversized child extension state")
                info, = reply.unpack()
        except GLib.Error as error:
            raise RuntimeError("child GNOME interface is unavailable") from error
        finally:
            # Emit after the owner recheck and bus cleanup, even if either failed.
            if elapsed_ms is not None:
                with suppress(Exception):
                    LOG.info("extension-manager.runtime-query",
                             timeout_ms=min(2**31 - 1, timeout_ms),
                             elapsed_ms=max(0, min(2**31 - 1, elapsed_ms)),
                             outcome=query_outcome, owner_check=owner_check)

        configured, state = info.get("enabled"), info.get("state")
        if info and (info.get("uuid") != UUID or type(configured) is not bool or
                     type(state) not in (int, float) or state not in {1, 2, 3, 4, 5, 6, 7, 8, 99}):
            raise RuntimeError("invalid child extension state")
        configured = configured is True
        active = state == 1
        LOG.info("extension-manager.runtime-observed", configured=configured, active=active)
        return configured, active

    def _failed_live_extension(self, account, *, shell_owner):
        from gi.repository import GLib

        _, unique_name = shell_owner
        result = self._run_command(account, (
            "gdbus", "call", "--session", "--dest", unique_name,
            "--object-path", "/org/gnome/Shell", "--method",
            "org.gnome.Shell.Extensions.GetExtensionInfo", UUID),
            require_live=True, shell_owner=shell_owner)
        if len(result.stdout) > 65536:
            raise ValueError("oversized extension info")
        info, = GLib.Variant.parse(GLib.VariantType.new("(a{sv})"),
                                  result.stdout, None, None).unpack()
        state = _load_error_fields(info)["state"]
        if state != "error":
            return False
        # During async import GNOME uses ERROR before recording any error.
        # Its public history also preserves actual exceptions with empty text.
        result = self._run_command(account, (
            "gdbus", "call", "--session", "--dest", unique_name,
            "--object-path", "/org/gnome/Shell", "--method",
            "org.gnome.Shell.Extensions.GetExtensionErrors", UUID),
            require_live=True, shell_owner=shell_owner)
        if len(result.stdout) > 65536:
            raise ValueError("oversized extension errors")
        errors, = GLib.Variant.parse(GLib.VariantType.new("(as)"),
                                    result.stdout, None, None).unpack()
        if errors:
            self._require_shell_owner(account, shell_owner)
        return bool(errors)

    def report_failure(self, uid):
        """Launch the existing child error flow with the user manager's display env.

        A fixed transient unit keeps at most one report process per child,
        including across broker restarts. No Shell message or user data is sent.
        The frontend flag selects its existing fixed child-operation-failed error.
        """
        account, _home = self._account(uid)
        # A live Shell/user bus can precede the user manager's graphical
        # environment. Type=exec only acknowledges execve(), so launching then
        # would lose the report when GTK exits without a display. Keep it
        # pending in the monitor instead; never log this private environment.
        result = self._run_command(account, (
            "systemctl", "--user", "show-environment"), require_live=True)
        if len(result.stdout) > 65536:
            raise ValueError("oversized child session environment")
        if not any(key in {"DISPLAY", "WAYLAND_DISPLAY"} and value.strip()
                   for key, separator, value in
                   (line.partition("=") for line in result.stdout.splitlines()) if separator):
            raise ChildExtensionUnavailable("child graphical session is unavailable")
        try:
            self._run_command(account, (
                "systemd-run", "--user", "--quiet", "--collect",
                "--unit=oh-no-parent-control-extension-error.service", "--property=Type=exec",
                "--", "/usr/bin/oh-no-parent-control-child", "--child-overlay",
                "--error-report-stdin"), require_live=True)
        except RuntimeError:
            # A previous broker may already own this user's visible report.
            self._run_command(account, ("systemctl", "--user", "is-active", "--quiet",
                "oh-no-parent-control-extension-error.service"), require_live=True)

    def _set_offline(self, account, enabled, old_enabled, old_disabled):
        new_enabled = [value for value in old_enabled if value != UUID]
        new_disabled = [value for value in old_disabled if value != UUID]
        if enabled:
            new_enabled.append(UUID)
        writes = (
            ((DISABLED_KEY, new_disabled), (ENABLED_KEY, new_enabled))
            if enabled else
            ((ENABLED_KEY, new_enabled), (DISABLED_KEY, new_disabled))
        )
        for key, values in writes:
            previous = old_enabled if key == ENABLED_KEY else old_disabled
            if values != previous:
                self._set_list(account, key, values)
        if (not self._verify_setting(
                ENABLED_KEY, self._list(account, ENABLED_KEY) == new_enabled, "offline") or
                not self._verify_setting(
                    DISABLED_KEY, self._list(account, DISABLED_KEY) == new_disabled, "offline")):
            raise RuntimeError("GNOME extension activation verification failed")

    def _set_live(self, account, enabled, *, shell_owner, version_check_changed=False):
        operation = "enable" if enabled else "disable"
        self._require_shell_owner(account, shell_owner)
        self._run_command(
            account, ("gnome-extensions", operation, "--quiet", UUID),
            require_live=True, shell_owner=shell_owner,
        )
        # Changing version validation asynchronously reloads Shell's extensions.
        # Wait for that transition without replaying the enable request.
        configured, active = (self._wait_runtime_state(account, (enabled, enabled),
                                  shell_owner=shell_owner, check_failed=enabled)
                              if version_check_changed else
                              self._runtime_state(account, shell_owner=shell_owner))
        LOG.info("extension-manager.runtime-verification", expected=enabled,
                 configured=configured, active=active)
        if configured != enabled or active != enabled:
            raise RuntimeError("GNOME extension runtime verification failed")
        enabled_settings = self._list(account, ENABLED_KEY)
        disabled_settings = self._list(account, DISABLED_KEY)
        waited = False
        deadline = time.monotonic() + LIVE_SETTINGS_TIMEOUT_SECONDS
        # Shell can acknowledge the runtime transition before its asynchronous
        # settings write is visible to another process. Observe that write;
        # never replay the activation or replace Shell's extension lists.
        while ((UUID in enabled_settings) != enabled or
               enabled and UUID in disabled_settings):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(0.25, remaining))
            settings = []
            for key in (ENABLED_KEY, DISABLED_KEY):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                settings.append(self._list(account, key, timeout=remaining))
            if len(settings) != 2 or time.monotonic() >= deadline:
                break
            enabled_settings, disabled_settings = settings
            waited = True
        self._require_shell_owner(account, shell_owner)
        if (not self._verify_setting(
                ENABLED_KEY, (UUID in enabled_settings) == enabled, "live") or
                not self._verify_setting(
                    DISABLED_KEY, not enabled or UUID not in disabled_settings, "live")):
            if not enabled:
                self._observe_disable_settings(account)
            raise RuntimeError("GNOME extension activation verification failed")
        if waited:
            # A settings match cannot hide a runtime change during the wait.
            configured, active = self._runtime_state(account, shell_owner=shell_owner)
            LOG.info("extension-manager.runtime-verification", expected=enabled,
                     configured=configured, active=active)
            if configured != enabled or active != enabled:
                raise RuntimeError("GNOME extension runtime verification failed")
        LOG.info("extension-manager.005", configured=configured, active=active)

    def _wait_runtime_state(self, account, expected, *, shell_owner, check_failed=False):
        budget = getattr(self._command_context, "budget", None)
        seconds = LIVE_SETTINGS_TIMEOUT_SECONDS
        if budget is not None:
            seconds = min(seconds, budget[0] - time.monotonic())
        cancelled = budget[1] if budget is not None else threading.Event()
        with self.command_budget(seconds, cancelled):
            deadline = self._command_context.budget[0]
            while True:
                state = self._runtime_state(account, shell_owner=shell_owner)
                if state == expected:
                    return state
                if check_failed and self._failed_live_extension(account, shell_owner=shell_owner):
                    raise ChildExtensionFailed("child GNOME extension has failed")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return state
                time.sleep(min(0.25, remaining))

    def _observe_disable_settings(self, account):
        # Diagnose delayed persistence versus a persistent Shell/settings
        # disagreement. These reads never turn the original failure into a pass
        # and never write settings or emit extension identifiers.
        deadline = time.monotonic() + 4
        try:
            for delay, stage in ((0.25, "live-observation-1"),
                                 (1, "live-observation-2")):
                if deadline - time.monotonic() <= delay:
                    return
                time.sleep(delay)
                for key in (ENABLED_KEY, DISABLED_KEY):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return
                    present = UUID in self._list(account, key, timeout=remaining)
                    LOG.info("extension-manager.setting-observation",
                             key=key, present=present, stage=stage)
        except Exception:
            # Command/parse failures have their existing diagnostics. Keep the
            # original activation error and the caller's rollback path intact.
            pass

    def _verify_installation(self):
        try:
            directory_status = self.installation.lstat()
        except FileNotFoundError as error:
            raise RuntimeError("installed extension payload is unavailable") from error
        if (self.installation.is_symlink() or
                not stat.S_ISDIR(directory_status.st_mode) or
                directory_status.st_uid != self.installation_owner):
            raise RuntimeError("installed extension payload is unsafe")
        for name in ("metadata.json", "extension.js"):
            path = self.installation / name
            try:
                file_status = path.lstat()
            except FileNotFoundError as error:
                raise RuntimeError("installed extension payload is unavailable") from error
            if (path.is_symlink() or not stat.S_ISREG(file_status.st_mode) or
                    file_status.st_uid != self.installation_owner):
                raise RuntimeError("installed extension payload is unsafe")

    def set_enabled(self, uid: int, enabled: bool, *,
                    recover_global_switch: bool = False) -> Callable[[], None] | None:
        """Activate the extension; return recovery undo for an enclosing transaction.

        Callers allowing global-switch recovery must invoke the returned undo if
        their later writes fail. Successful startup reassertion needs no undo.
        """
        LOG.info("extension-manager.006", enabled=enabled)
        # Shared payload failure must not be hidden by a child's unavailable home.
        if enabled:
            LOG.info("extension-manager.activation-step", stage="payload")
            self._verify_installation()
        LOG.info("extension-manager.activation-step", stage="account")
        try:
            account = self._account_with_verified_home(uid)
        except (OSError, RuntimeError) as error:
            raise ChildExtensionUnavailable("child home directory is unavailable") from error

        LOG.info("extension-manager.activation-step", stage="settings")
        old_enabled = self._list(account, ENABLED_KEY)
        old_disabled = self._list(account, DISABLED_KEY)
        restore_switch = enabled and self._boolean(account, DISABLE_ALL_KEY)
        if restore_switch and not recover_global_switch:
            LOG.error("extension-manager.007")
            raise RuntimeError("GNOME user extensions are disabled")
        restore_version_check = enabled and not self._boolean(account, DISABLE_VERSION_CHECK_KEY)

        LOG.info("extension-manager.activation-step", stage="shell")
        shell_owner = self._shell_owner(account)
        shell_available = shell_owner is not None
        LOG.info("extension-manager.activation-context", shell_available=shell_available,
                 recover_global_switch=recover_global_switch, switch_recovery_needed=bool(restore_switch))
        LOG.info("extension-manager.activation-step", stage="runtime")
        old_runtime = self._runtime_state(account, shell_owner=shell_owner) if shell_available else None
        if enabled and shell_available and not old_runtime[1]:
            try:
                failed = self._failed_live_extension(account, shell_owner=shell_owner)
            except (ChildExtensionSessionLost, _CommandCancelled):
                raise
            except Exception:
                failed = False
            if failed:
                raise ChildExtensionFailed("child GNOME extension has failed")
        if (enabled and not restore_switch and not restore_version_check and UUID in old_enabled and
                UUID not in old_disabled and
                (not shell_available or old_runtime == (True, True))):
            return None
        if not enabled and UUID not in old_enabled and (not shell_available or old_runtime == (False, False)):
            return None

        def restore_lists():
            LOG.info("extension-manager.activation-step", stage="rollback-lists")
            self._set_list(account, ENABLED_KEY, old_enabled)
            self._set_list(account, DISABLED_KEY, old_disabled)

        def lists_restored():
            LOG.info("extension-manager.activation-step", stage="rollback-verification")
            return (self._verify_setting(
                        ENABLED_KEY, self._list(account, ENABLED_KEY) == old_enabled, "rollback") and
                    self._verify_setting(
                        DISABLED_KEY, self._list(account, DISABLED_KEY) == old_disabled, "rollback"))

        def restore(*, session_lost=False):
            runtime = "not-observed"
            LOG.info("extension-manager.rollback-result", outcome="started", restore_switch=bool(restore_switch), runtime=runtime)
            try:
                try:
                    try:
                        if restore_version_check:
                            try:
                                self._set_version_check(account, False, live=shell_available,
                                                        shell_owner=shell_owner)
                            except ChildExtensionSessionLost:
                                self._set_version_check(account, False, live=False)
                    finally:
                        if restore_switch:
                            LOG.info("extension-manager.activation-step", stage="rollback-switch")
                            self._set_boolean(account, DISABLE_ALL_KEY, True)
                finally:
                    restore_lists()
                if not lists_restored():
                    # A dying user bus can acknowledge the first write while
                    # it is still pending. Retry the complete pair once when
                    # session loss is known, then verify both durable values.
                    if session_lost:
                        restore_lists()
                    if not session_lost or not lists_restored():
                        raise RuntimeError("GNOME extension rollback verification failed")
                try:
                    if shell_available and self._shell_owner(account) == shell_owner:
                        restored_runtime = (self._wait_runtime_state(account, old_runtime, shell_owner=shell_owner)
                                            if restore_version_check else
                                            self._runtime_state(account, shell_owner=shell_owner))
                        if restored_runtime != old_runtime:
                            raise RuntimeError("GNOME extension runtime rollback verification failed")
                        runtime = "matched"
                except ChildExtensionSessionLost:
                    pass  # Durable settings have already been verified.
            except Exception as rollback_error:
                failure = RuntimeError("child GNOME extension rollback could not be verified")
                emit_failure_once("broker", "backend", failure, original=rollback_error)
                LOG.error("extension-manager.rollback-result", outcome="failed", restore_switch=bool(restore_switch), runtime=runtime)
                record_exception(rollback_error)
                LOG.critical("extension-manager.010", enabled=enabled,
                             error_type=error_code(rollback_error))
                raise failure from rollback_error
            LOG.info("extension-manager.rollback-result", outcome="accepted", restore_switch=bool(restore_switch), runtime=runtime)

        try:
            if restore_version_check:
                # Shell metadata has no open-ended version range. This is an
                # account-wide preference, intentionally retained after success.
                self._set_version_check(account, True, live=shell_available, shell_owner=shell_owner)
            if restore_switch:
                # GNOME can set this switch after a failed session startup.
                # Preserve the original state until the caller commits its
                # preference transaction, as well as during activation itself.
                LOG.info("extension-manager.008")
                LOG.info("extension-manager.activation-step", stage="recover-switch")
                self._set_boolean(account, DISABLE_ALL_KEY, False)
            if shell_available:
                LOG.info("extension-manager.activation-step", stage="live")
                # Use GNOME's supported extension-management interface when a
                # Shell owns it, and confirm that Shell actually activated or
                # deactivated the extension rather than trusting settings only.
                self._set_live(account, enabled, shell_owner=shell_owner,
                               version_check_changed=restore_version_check)
            else:
                LOG.info("extension-manager.activation-step", stage="offline")
                # Persist the desired state for Shell to consume at next login.
                self._set_offline(account, enabled, old_enabled, old_disabled)
        except Exception as error:
            session_lost = isinstance(error, ChildExtensionSessionLost)
            session_ended = session_lost or isinstance(error, _CommandCancelled)
            if not session_ended:
                emit_failure_once("broker", "operation", error)
            # Preserve the shipped failure location before the broker converts
            # it to BackendFailure; never format private exception details.
            record_exception(error)
            failed = False
            if not session_ended and enabled and shell_available:
                try:
                    failed = self._failed_live_extension(account, shell_owner=shell_owner)
                except Exception:
                    pass
            if shell_available and not session_ended:
                try:
                    self.collect_diagnostics((uid,))
                except Exception:
                    LOG.warning("extension-manager.load-observation", outcome="unavailable")
            LOG.warning("extension-manager.009", enabled=enabled, error_type=error_code(error))
            if getattr(self._command_context, "budget", None) is not None:
                # A cancelled/exhausted observation must still undo writes.
                # This separate small allowance is also bounded during stop.
                with self.command_budget(3, threading.Event()):
                    restore(session_lost=session_lost)
            else:
                restore(session_lost=session_lost)
            if failed:
                failure = ChildExtensionFailed("child GNOME extension has failed")
                emit_failure_once("broker", "operation", failure, original=error)
                raise failure from error
            raise
        if restore_switch:
            LOG.info("extension-manager.011")
        LOG.info("extension-manager.012", enabled=enabled)
        return restore if restore_switch or restore_version_check else None

    def removal_state(self, uid: int) -> tuple[bool, bool, bool]:
        """Read the enabled and disabled list entries and active Shell state."""
        account = self._account_with_verified_home(uid)
        enabled = UUID in self._list(account, ENABLED_KEY)
        disabled = UUID in self._list(account, DISABLED_KEY)
        shell_owner = self._shell_owner(account)
        active = shell_owner is not None and self._runtime_state(account, shell_owner=shell_owner)[1]
        return enabled, disabled, active

    def restore_removal_state(self, uid: int, state: tuple[bool, bool, bool]) -> None:
        """Restore the saved extension state without changing account-wide switches."""
        account = self._account_with_verified_home(uid)
        enabled, disabled, active = state
        if active and enabled and not disabled:
            shell_owner = self._shell_owner(account)
            if shell_owner is not None and not self._boolean(account, DISABLE_ALL_KEY):
                self._verify_installation()
                self._set_live(account, True, shell_owner=shell_owner)
                return
        self._set_list_entries(account, (enabled, disabled))

    def _set_list_entries(self, account, entries: tuple[bool, bool]) -> None:
        keys = (ENABLED_KEY, DISABLED_KEY)
        current = [self._list(account, key) for key in keys]
        expected = []
        for key, values, present in zip(keys, current, entries):
            if present:
                desired = values if UUID in values else [*values, UUID]
            else:
                desired = [value for value in values if value != UUID]
            if desired != values:
                self._set_list(account, key, desired)
            expected.append(desired)
        if [self._list(account, key) for key in keys] != expected:
            raise RuntimeError("GNOME extension list verification failed")

    def remove(self, uid: int) -> None:
        """Disable the product extension and remove its per-user list entries."""
        LOG.info("extension-manager.013")
        account = self._account_with_verified_home(uid)

        shell_owner = self._shell_owner(account)
        if shell_owner is not None:
            configured, active = self._runtime_state(account, shell_owner=shell_owner)
            if configured or active:
                self._set_live(account, False, shell_owner=shell_owner)

        self._set_list_entries(account, (False, False))
        if shell_owner is not None and self._runtime_state(account, shell_owner=shell_owner) != (False, False):
            raise RuntimeError("GNOME extension runtime removal verification failed")
        LOG.info("extension-manager.014")
