"""Small synchronous client used by the administrator UI."""

import json
import logging
import time
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, error_code
from common.oh_no_parent_control_ui.diagnostic_events import record_payload, record_exception, gio_error_category
from common.oh_no_parent_control_ui.errors import broker_reboot_required
from common.oh_no_parent_control_ui.grant_client import (
    BUS_NAME, OBJECT_PATH, INTERFACE, GRANT_STATUS_SIGNATURE, STATUS_TIMEOUT_MS,
    GrantStatus, elapsed_running_grant_seconds, remaining_allowance_seconds, saved_time_method_missing,
)

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

LOG = get_logger("parent-client")


def management_access_denied(error):
    """Distinguish the broker's explicit authorization refusal from outages."""
    return (isinstance(error, GLib.Error) and
            Gio.DBusError.get_remote_error(error) == f"{BUS_NAME}.Error.AccessDenied")


def broker_unavailable(error):
    """Recognize a missing broker or one that exits during a call."""
    return (isinstance(error, GLib.Error) and
            Gio.DBusError.get_remote_error(error) in (
                "org.freedesktop.DBus.Error.NameHasNoOwner",
                "org.freedesktop.DBus.Error.ServiceUnknown",
                "org.freedesktop.DBus.Error.NoReply"))


def project_screen_time_status(status, now, monotonic_us):
    """Project the daily and grant deadlines onto the same balance breakdown."""
    daily = status["daily_remaining_seconds"]
    deadline = status.get("allowance_deadline_us", 0)
    if deadline:
        daily = remaining_allowance_seconds(deadline, monotonic_us)
    allowance_running = bool(deadline and daily)

    grant = status["grant_remaining_seconds"]
    mode = status["running_mode"]
    running_grant = False
    evaluated = status.get("evaluated_at_epoch_seconds")
    if evaluated is not None:
        running_grant = now < status["running_end_epoch_seconds"]
        grant -= elapsed_running_grant_seconds(evaluated, now, grant - status["saved_seconds"])
        if not running_grant:
            mode = "none"

    displayed = dict(status, daily_remaining_seconds=daily, allowance_running=allowance_running,
                     grant_remaining_seconds=grant, total_seconds=daily + grant, running_mode=mode)
    return displayed, allowance_running or running_grant


class BrokerClient:
    def __init__(self, connection=None):
        self.connection = connection or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

    def _call(self, method, parameters, signature, *, timeout=120_000, allow_unknown_method=False):
        try:
            result = self.connection.call_sync(
                BUS_NAME, OBJECT_PATH, INTERFACE, method, parameters,
                GLib.VariantType.new(signature), Gio.DBusCallFlags.NONE, timeout, None,
            )
            return result.unpack()
        except Exception as error:
            if allow_unknown_method and saved_time_method_missing(error):
                return None
            LOG.warning("parent-client.call-failed", method=method,
                        error_type=error_code(error), category=gio_error_category(error))
            record_exception(error)
            raise

    def list_users(self):
        users, = self._call("ListManagedUsers", None, "(a(uss))")
        return users

    def get_own_language(self):
        language, = self._call("GetOwnLanguage", None, "(s)")
        return language

    def get_own_whats_new(self):
        encoded, = self._call("GetOwnWhatsNew", None, "(s)")
        return json.loads(encoded)

    def acknowledge_own_whats_new(self, version):
        encoded, = self._call("AcknowledgeOwnWhatsNew",
                              GLib.Variant("(s)", (version,)), "(s)")
        return json.loads(encoded)

    def set_own_language(self, language):
        saved, = self._call("SetOwnLanguage", GLib.Variant("(s)", (language,)), "(s)")
        return saved

    def get_preferences(self, uid):
        encoded, = self._call("GetPreferences", GLib.Variant("(u)", (uid,)), "(s)")
        return json.loads(encoded)

    def recover_child_extension(self, uid):
        recovered, = self._call(
            "RecoverChildExtension", GLib.Variant("(u)", (uid,)), "(b)",
        )
        return recovered

    def get_policy_warnings(self, uid):
        affected, = self._call("GetPolicyWarnings", GLib.Variant("(u)", (uid,)), "(as)")
        return affected

    def list_apps(self, uid):
        applications, = self._call(
            "ListApplications", GLib.Variant("(u)", (uid,)), "(a(ssssasas))",
        )
        return [
            {"id": app_id, "name": name, "description": description,
             "icon": icon, "targets": list(targets),
             "suggested_patterns": list(patterns)}
            for app_id, name, description, icon, targets, patterns in applications
        ]

    def list_running_soft_blocked_apps(self, uid):
        applications, = self._call(
            "ListRunningSoftBlockedApps", GLib.Variant("(u)", (uid,)), "(as)",
        )
        return applications

    def get_time_status(self, uid, additional_seconds=0):
        # AccountsService's cross-account grant read requires separate Polkit
        # authentication. The broker already authorizes the caller and target,
        # reads the grant, and queries usage through the child's own identity.
        # Periodic refresh must not depend on retained Polkit authorization.
        try:
            daily, grant, additional, calculated = self._call(
                "GetTimeStatus", GLib.Variant("(uu)", (uid, additional_seconds)),
                "(uuuu)",
            )
        except Exception as error:
            LOG.warning("parent-client.001", error_type=error_code(error))
            raise
        status = {
            "daily_allowance_remaining_seconds": daily,
            "one_time_grant_remaining_seconds": grant,
            "additional_one_time_grant_seconds": additional,
            "calculated_active_extension_seconds": calculated,
        }
        if calculated == 0:
            status["has_running_soft_blocked_apps"] = self._has_running_soft_blocked_apps(uid)
        return status

    def _has_running_soft_blocked_apps(self, uid):
        running, = self._call(
            "HasRunningSoftBlockedApps", GLib.Variant("(u)", (uid,)), "(b)",
        )
        return running

    def get_grant_status(self, uid, requested_seconds=0):
        """Return the saved-time snapshot, or None if the broker lacks it."""
        values = self._call(
            "GetGrantStatus", GLib.Variant("(uu)", (uid, requested_seconds)),
            GRANT_STATUS_SIGNATURE, timeout=STATUS_TIMEOUT_MS, allow_unknown_method=True,
        )
        return None if values is None else GrantStatus(*values)

    def _get_allowance_deadline(self, uid):
        try:
            status = self._call(
                "GetAllowanceStatus", GLib.Variant("(u)", (uid,)), "(st)",
                timeout=STATUS_TIMEOUT_MS, allow_unknown_method=True,
            )
        except GLib.Error as error:
            if Gio.DBusError.get_remote_error(error) not in {
                f"{BUS_NAME}.Error.BackendFailure", f"{BUS_NAME}.Error.AccessDenied",
            }:
                raise
            # Older brokers only allowed the child and kiosk to make this read.
            return 0
        return status[1] if status is not None and status[0] == "running" else 0

    def get_screen_time_status(self, uid):
        """Read the balances and the running-app fallback used by Parent."""
        # Read completed usage after observing native activity so a pause can
        # contribute its just-recorded usage to the balance.
        allowance_deadline = self._get_allowance_deadline(uid)
        grant = self.get_grant_status(uid)
        if grant is None:
            legacy = self.get_time_status(uid, 0)
            daily = legacy["daily_allowance_remaining_seconds"]
            total = legacy["calculated_active_extension_seconds"]
            evaluated = int(time.time())
            status = {
                "evaluated_at_epoch_seconds": evaluated,
                "daily_remaining_seconds": daily,
                "grant_remaining_seconds": total - daily,
                "total_seconds": total,
                "saved_seconds": 0,
                "running_mode": "none",
                "running_end_epoch_seconds": evaluated + total if total > daily else 0,
            }
            if "has_running_soft_blocked_apps" in legacy:
                status["has_running_soft_blocked_apps"] = legacy["has_running_soft_blocked_apps"]
            return status
        monotonic_us = GLib.get_monotonic_time()
        # An endpoint beyond the recorded balance can be a stale native
        # estimate. A deadline synthesized from that balance would restart
        # on every read while the usage interval is still open.
        if (grant.running_end_epoch_seconds or not grant.daily_remaining_seconds or
                remaining_allowance_seconds(allowance_deadline, monotonic_us) > grant.daily_remaining_seconds):
            allowance_deadline = 0
        status = {
            "evaluated_at_epoch_seconds": grant.evaluated_at_epoch_seconds,
            "daily_remaining_seconds": grant.daily_remaining_seconds,
            "grant_remaining_seconds": grant.grant_remaining_seconds,
            "total_seconds": grant.total_seconds,
            "saved_seconds": grant.saved_seconds,
            "running_mode": grant.running_mode,
            "running_end_epoch_seconds": grant.running_end_epoch_seconds,
            "allowance_deadline_us": allowance_deadline,
        }
        displayed, _ = project_screen_time_status(status, int(time.time()), monotonic_us)
        if displayed["total_seconds"] == 0:
            status["has_running_soft_blocked_apps"] = self._has_running_soft_blocked_apps(uid)
        return status

    def set_preferences(self, uid, value):
        encoded, = self._call(
            "SetPreferences", GLib.Variant("(us)", (uid, json.dumps(value))), "(s)",
        )
        return json.loads(encoded)

    def set_parent_control(self, uid, enabled, daily_limit_minutes):
        encoded, = self._call(
            "SetParentControl",
            GLib.Variant("(ubu)", (uid, enabled, daily_limit_minutes)), "(s)",
        )
        return json.loads(encoded)

    def revoke_one_time_grant(self, uid):
        self._call("RevokeOneTimeGrant", GLib.Variant("(u)", (uid,)), "()")

    def log_event(self, level, message):
        self.connection.call(
            BUS_NAME, OBJECT_PATH, INTERFACE, "LogEvent",
            GLib.Variant("(sss)", ("parent", level, message)),
            GLib.VariantType.new("()"), Gio.DBusCallFlags.NONE, 5_000, None, None,
        )


class BrokerLogHandler(logging.Handler):
    """Forward parent-app records to the broker-owned daily log."""

    def __init__(self):
        super().__init__()
        self._client = None

    def emit(self, record):
        try:
            if self._client is None:
                self._client = BrokerClient()
            self._client.log_event(record.levelname, record_payload(record))
        except Exception:
            # Logging must never prevent the management UI from opening.
            self._client = None


def configure_logging():
    handler = BrokerLogHandler()
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
