"""Recording broker adapters for deterministic transaction tests.

These doubles do not call OS services. Each factory call owns fresh mutable
state; failure flags and callbacks are explicit test inputs.
"""

from datetime import datetime
from contextlib import contextmanager
from contextvars import ContextVar
from time import time
from zoneinfo import ZoneInfo

from oh_no_parent_control.config import validate
from oh_no_parent_control.core import (
    Broker, NativeBridgeScheduleChanged, NativeGrantRefused, NativeTimerUnexpired, UserAccount,
)
from oh_no_parent_control.preferences import default_preferences, validate_preferences, validate_language
from tests.support.configuration import valid_config

class Authorizer:
    def __init__(self, outcome="approved", callback=None, resolve_session=None):
        self.outcome = outcome
        self.calls = []
        self.callback = callback
        self.resolve_session = resolve_session
        self.pending = None

    @contextmanager
    def check(self, request_kind, sender, correlation_id, target_label, approver_username,
              message):
        self.calls.append((
            request_kind, sender, correlation_id, target_label, approver_username,
            message,
        ))
        if self.callback:
            self.callback()
        self.pending = Approval(self.outcome)
        try:
            yield self.pending
        finally:
            self.pending.closed = True

    @contextmanager
    def watch_deferred(self, request_kind, sender, correlation_id, caller_uid):
        pending = Approval("denied")
        pending.session = self.resolve_session(sender, timeout_seconds=5)

        def authenticate(target_label, approver_username, message):
            pending.challenge_started = True
            self.calls.append((request_kind, sender, correlation_id, target_label,
                               approver_username, message))
            if self.callback:
                self.callback()
            pending.outcome = self.outcome
            self.pending = pending
            return pending.outcome

        pending.authenticate = authenticate
        try:
            yield pending
        finally:
            pending.closed = True


class Approval:
    def __init__(self, outcome):
        self.outcome = outcome
        self.admitted = False
        self.closed = False
        self.challenge_started = False

    def cancel(self):
        if not self.admitted and not self.closed:
            self.outcome = "cancelled"

    def admit(self, *, validate=None, without_authentication=False):
        authorized = (not self.challenge_started and self.outcome != "cancelled"
                      if without_authentication else self.outcome == "approved")
        if not authorized or self.admitted or self.closed:
            return False
        if validate is not None:
            validate()
        self.admitted = True
        return True


class Accounts:
    def __init__(self):
        self.users = {
            1001: UserAccount(1001, "child", "Child", False, False, True),
            1002: UserAccount(1002, "other", "Other", False, False, True),
            1003: UserAccount(1003, "admin", "Admin", True, False, True),
            1004: UserAccount(1004, "system", "System", False, True, True),
            1005: UserAccount(1005, "remote", "Remote", False, False, False),
            991: UserAccount(991, "kiosk", "Kiosk", False, False, True),
        }
        self.filter = (False, ("old.App",))
        self.extension = (1, 2)
        self.limit_type = 2
        self.daily_limit = 3600
        self.daily_schedule = (0, 86400)
        self.saved_session = {"Session": "", "XSession": "", "SessionType": ""}
        self.events = []
        self.fail_extension = False
        self.fail_rollback = False
        self.fail_limit_type = False
        self._require_enabled_limits = ContextVar("require_enabled_limits", default=False)
        self.native_time = lambda: time()

    def list_users(self, *, strict=False):
        return tuple(self.users.values())

    def diagnostic_user_roles(self, *, excluded_uid, deadline, limit):
        users = [(user.uid, "administrator" if user.is_admin else "non-administrator")
                 for user in self.users.values()
                 if 1000 <= user.uid <= 2**32 - 1 and user.uid != excluded_uid
                 and user.is_local and not user.is_system and user.is_interactive]
        return ("partial" if len(users) > limit else "complete"), users[:limit]

    def get_user(self, uid):
        return self.users[uid]

    @contextmanager
    def bind_grant_mutations(self, uid, username, *, publication_deadline=None,
                             expected_extension=None, require_active_extension=False, require_enabled_limits=False):
        token = self._require_enabled_limits.set(require_enabled_limits)
        try:
            yield
        finally:
            self._require_enabled_limits.reset(token)

    def get_filter(self, uid):
        self.events.append(("get_filter", uid))
        return self.filter

    def set_filter(self, uid, value, *, expected=None):
        if expected is not None:
            if self.filter != expected:
                return False
            if value == expected:
                return True
        self.events.append(("set_filter", uid, value))
        if self.fail_rollback and value == (False, ("old.App",)):
            raise RuntimeError("rollback failed")
        self.filter = value
        return True if expected is not None else None

    def validate_filter(self, uid, value):
        pass

    def confirm_blocked(self, uid, targets, patterns):
        self.events.append(("confirm_blocked", uid, targets, patterns))

    def get_extension(self, uid, *, deadline=None):
        self.events.append(("get_extension", uid))
        return self.extension

    def set_extension(self, uid, value, *, deadline=None, wall_deadline=None):
        if self._require_enabled_limits.get() and not self.limit_type:
            raise NativeGrantRefused("native limits were disabled before the grant write")
        self.events.append(("set_extension", uid, value))
        if self.fail_extension and value != (1, 2):
            raise RuntimeError("failed")
        self.extension = value

    def get_limit_type(self, uid):
        self.events.append(("get_limit_type", uid))
        return self.limit_type

    def set_limit_type(self, uid, value, *, expected=None, require_inactive_extension=False,
                       require_active_extension=False, expected_schedule=None):
        if expected is not None and self.limit_type != expected:
            return False
        if expected_schedule is not None and self.daily_schedule != expected_schedule:
            raise NativeBridgeScheduleChanged("native schedule changed before enabling the time bridge")
        if require_active_extension or require_inactive_extension:
            issued, duration = self.extension
            now = self.native_time()
            if require_active_extension and not issued <= now < issued + duration:
                raise NativeGrantRefused("the native timer is no longer active")
            if require_inactive_extension and duration and now < issued + duration:
                raise NativeTimerUnexpired("native limits cannot be disabled while a timer is scheduled or running")
        self.events.append(("set_limit_type", uid, value))
        if self.fail_limit_type and value != self.limit_type:
            raise RuntimeError("failed")
        self.limit_type = value
        return True

    def get_daily_limit(self, uid):
        self.events.append(("get_daily_limit", uid))
        return self.daily_limit

    def set_daily_limit(self, uid, value, *, expected=None):
        if expected is not None and self.daily_limit != expected:
            return False
        self.events.append(("set_daily_limit", uid, value))
        self.daily_limit = value
        return True

    def get_daily_schedule(self, uid):
        self.events.append(("get_daily_schedule", uid))
        return self.daily_schedule

    def set_daily_schedule(self, uid, value, *, expected=None):
        if expected is not None and self.daily_schedule != expected:
            return False
        self.events.append(("set_daily_schedule", uid, value))
        self.daily_schedule = value
        return True

    def get_saved_session(self, uid):
        return dict(self.saved_session)

    def set_saved_session(self, uid, name, value):
        self.events.append(("set_saved_session", uid, name, value))
        self.saved_session[name] = value

    def clear_session_runtime_max(self, uid):
        self.events.append(("clear-runtime-max", uid))
        return (f"session-{uid}.scope",)


class Preferences:
    def __init__(self):
        self.values = {}
        value = default_preferences()
        value["apps"] = {
            "game.desktop": {"state": "permanent", "targets": ["org.example.Game"], "patterns": [], "user_saved_match_rule": False},
            "soft.desktop": {"state": "conditional", "targets": ["/usr/bin/game"], "patterns": [], "user_saved_match_rule": False},
        }
        self.values[1001] = value

    def load(self, uid):
        return validate_preferences(self.values.get(uid, default_preferences()))

    def load_committed_daily_allowance(self, uid, minutes):
        current = self.load(uid)
        return current if current["daily_time_limit_minutes"] == minutes else None

    def save(self, uid, value):
        normalized = validate_preferences(value)
        normalized["personal"] = self.load(uid)["personal"]
        self.values[uid] = normalized
        return self.load(uid)

    def update_language(self, uid, language):
        language = validate_language(language)
        value = self.load(uid)
        value["personal"]["language"] = language
        self.values[uid] = value
        return language

    def update_request(self, uid, selected, custom, allow_soft,
                       last_selected_approver_uid=0, custom_unit="minutes"):
        value = self.load(uid)
        value["request"] = {
            **value["request"],
            "last_selected_duration": selected,
            "last_custom_minutes": custom,
            "last_custom_unit": custom_unit,
            "allow_soft_blocked_apps": allow_soft,
            "last_selected_approver_uid": last_selected_approver_uid,
        }
        return self.save(uid, value)

    def update_request_muted(self, uid, surface, muted):
        value = self.load(uid)
        key = "kiosk_muted" if surface == "kiosk" else "child_muted"
        value["request"] = {**value["request"], key: muted}
        return self.save(uid, value)


class Extensions:
    def __init__(self):
        self.calls = []
        self.recoveries = []

    def set_enabled(self, uid, enabled, *, recover_global_switch=False):
        self.calls.append((uid, enabled))
        if recover_global_switch:
            self.recoveries.append(uid)


class TimerUsage:
    def __init__(self, entries=(), callback=None, error=None):
        self.entries = tuple(entries)
        self.calls = []
        self.as_calls = []
        self.callback = callback
        self.error = error

    def query_usage(self, uid, *, timeout_seconds=None):
        self.calls.append(uid)
        return self.entries

    def query_usage_as(self, uid, approver):
        self.as_calls.append((uid, approver.uid, approver.username))
        if self.callback:
            self.callback()
        if self.error:
            raise self.error
        return self.entries

    def record_usage(self, uid, start, end):
        self.entries += ((start, end),)


class SignedOut:
    """Logind with no child session, so GNOME counts no use."""

    def for_user(self, _uid, *, timeout_seconds):
        return ()


class RunningApps:
    def __init__(self, events=None, *, terminated=0, error=None, running=False):
        self.calls = []
        self.events = events
        self.terminated = terminated
        self.error = error
        self.running = running  # True, False, or an exception for an unknown answer.

    def has_running(self, uid, targets, patterns):
        self.calls.append(("has_running", uid, targets, patterns))
        if isinstance(self.running, Exception):
            raise self.running
        return self.running

    def preflight(self, uid, targets, patterns):
        self.calls.append(("preflight", uid, targets, patterns))

    def terminate(self, uid, targets, patterns):
        self.calls.append(("terminate", uid, targets, patterns))
        if self.events is not None:
            self.events.append(("terminate_apps", uid, targets, patterns))
        if self.error:
            raise self.error
        return self.terminated


def make_broker(authorizer=None, accounts=None, preferences=None, extensions=None,
                clock=None, alive=lambda _s: True, timer_usage=None,
                application_catalog=None, running_apps=None, grant_store=None, sessions=None):
    config = validate(valid_config())
    now = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
    return Broker(lambda: config, authorizer or Authorizer(), accounts or Accounts(),
                  preferences or Preferences(), extensions or Extensions(), timer_usage or TimerUsage(),
                  application_catalog,
                  running_apps or RunningApps(),
                  monotonic=clock or (lambda: 100),
                  realtime=now.timestamp, now=lambda: now,
                  caller_alive=alive, grant_store=grant_store, sessions=sessions or SignedOut())
