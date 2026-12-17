"""Reconcile the saved panel choice on the child's unprivileged Plasma bus."""

import threading
import time
from pathlib import Path

from gi.repository import Gio, GLib

from common.oh_no_parent_control_ui.diagnostic_events import error_code, get_logger


LOG = get_logger("core")
SHELL = "org.kde.plasmashell"
SHELL_INTERFACE = "org.kde.PlasmaShell"
BUS = "org.freedesktop.DBus"
CALL_SECONDS = 3
RETRY_SECONDS = 5
VERIFY_SECONDS = 60
SUCCESS = "onpc-panel-ready"
SCRIPT = Path(__file__).with_suffix(".js")


class _PanelStarting(RuntimeError):
    """A sign-in prerequisite is not ready yet."""

    def __init__(self, stage):
        super().__init__("Plasma did not confirm the widget change")
        self.stage = stage


def panel_script(enabled):
    state = "true" if enabled else "false"
    return f"{SCRIPT.read_text(encoding='utf-8').rstrip()}({state});"


class PlasmaPanel:
    def __init__(self, broker, transport):
        self._broker = broker
        self._transport = transport
        self._stop = threading.Event()
        self._cancel = Gio.Cancellable.new()
        self._activation = threading.Lock()
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, name="broker-plasma-panel", daemon=True)
        self._applied = {}
        self._pending = set()

    def start(self):
        self._thread.start()

    def wake(self):
        self._wake.set()

    def close(self):
        self._stop.set()
        self._cancel.cancel()
        self.wake()
        # Authentication and scripting share one deadline. Let their owning
        # thread finish cancelling, closing the bus and reaping its helper.
        # Account/session discovery does not hold this lock or own either.
        with self._activation:
            pass
        if self._thread.ident is not None:
            self._thread.join(timeout=1)

    def _run(self):
        while not self._stop.is_set():
            self._wake.clear()
            previous = self._pending
            self.reconcile()
            self._wake.wait(1 if self._pending - previous else RETRY_SECONDS)

    def reconcile(self):
        """Converge after startup, sign-in or a changed preference without holding a policy lock."""
        if self._stop.is_set():
            return
        try:
            targets = self._broker.plasma_panel_targets()
        except Exception as error:
            if not self._stop.is_set():
                self._log_failure("sessions", error)
            return
        if targets is None:
            return  # A policy transaction is in progress.
        current = {}
        pending = set()
        seen = set()
        for session, user, enabled in targets:
            if self._stop.is_set():
                return
            if user.uid in seen:
                continue  # A user's Plasma service and layout belong to their user bus.
            seen.add(user.uid)
            choice = (session.path, session.started_monotonic, user.username, enabled)
            applied = self._applied.get(user.uid)
            if applied is not None and applied[0] == choice and applied[1] > time.monotonic():
                current[user.uid] = applied
                continue
            try:
                script = panel_script(enabled)
                endpoint = self._transport.session_bus_endpoint(user.uid)
                if self._stop.is_set():
                    return
                if endpoint is None:
                    raise _PanelStarting("bus")
                account, _address = endpoint
                if account.pw_uid != user.uid or account.pw_name != user.username:
                    continue
                revision = self._broker.plasma_panel_target_revision(session, user, enabled)
                if revision is None:
                    continue
                with self._activation:
                    if self._stop.is_set():
                        return
                    applied = self._set_enabled(endpoint, script, revision)
            except _PanelStarting as error:
                pending.add(choice)
                if choice in self._pending:
                    self._log_failure(error.stage, error)
                else:
                    LOG.info("core.panel-wait", stage=error.stage)
            except Exception as error:
                if not self._stop.is_set():
                    pending.add(choice)
                    self._log_failure("widget", error)
            else:
                if applied:
                    if choice in self._pending:
                        LOG.info("core.panel-recovered", enabled=enabled)
                    current[user.uid] = choice, time.monotonic() + VERIFY_SECONDS
        self._applied = current
        self._pending = pending

    def _set_enabled(self, endpoint, script, revision):
        with self._transport.live_child_bus(endpoint, CALL_SECONDS, cancelled=self._stop) as (connection, remaining):
            if self._stop.is_set() or not self._broker.plasma_panel_revision_is_current(revision):
                return False
            try:
                owner_reply = connection.call_sync(
                    BUS, "/org/freedesktop/DBus", BUS, "GetNameOwner", GLib.Variant("(s)", (SHELL,)),
                    GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START,
                    max(1, int(1000 * remaining())), self._cancel,
                )
            except GLib.Error as error:
                if error.matches(Gio.dbus_error_quark(), Gio.DBusError.NAME_HAS_NO_OWNER):
                    raise _PanelStarting("shell") from error
                raise
            if owner_reply.get_size() > 65536:
                raise ValueError("oversized child session reply")
            owner, = owner_reply.unpack()
            if not Gio.dbus_is_unique_name(owner):
                raise RuntimeError("invalid Plasma shell owner")
            if self._stop.is_set() or not self._broker.plasma_panel_revision_is_current(revision):
                return False
            reply = connection.call_sync(
                owner, "/PlasmaShell", SHELL_INTERFACE, "evaluateScript", GLib.Variant("(s)", (script,)),
                GLib.VariantType.new("(s)"), Gio.DBusCallFlags.NO_AUTO_START,
                max(1, int(1000 * remaining())), self._cancel,
            )
            remaining()
            result = reply.get_child_value(0)
            if result.get_size() > 64:
                raise RuntimeError("Plasma did not confirm the widget change")
            confirmation = result.get_string().strip()
            if confirmation == "onpc-panel-starting":
                raise _PanelStarting("layout")
            if confirmation != SUCCESS:
                raise RuntimeError("Plasma did not confirm the widget change")
        return not self._stop.is_set() and self._broker.plasma_panel_revision_is_current(revision)

    @staticmethod
    def _log_failure(stage, error):
        LOG.warning("core.plasma-panel", stage=stage,
                    error_type="RuntimeError" if isinstance(error, _PanelStarting) else error_code(error))
