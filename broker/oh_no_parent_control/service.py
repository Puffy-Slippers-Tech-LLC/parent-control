"""System-bus service entry point."""

from __future__ import annotations

import json
import math
from pathlib import Path
from common.oh_no_parent_control_ui.diagnostic_events import (
    bind_operation, configure_console, emit_failure, emit_failure_once, error_code, get_logger,
    gio_error_category, log_version, operation_scope, record_exception,
)
from common.oh_no_parent_control_ui.reboot import product_reboot_required
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

from . import config
from .adapters import (
    ACCOUNTS_NAME, APP_FILTER_INTERFACE, BROKER_NAME as BUS_NAME, LOGIN_NAME, LOGIN_SESSION_INTERFACE,
    PROPERTIES_INTERFACE,
    SYSTEMD_MANAGER_INTERFACE, SYSTEMD_NAME, SYSTEMD_PATH,
    AccountsService, CallerCredentials, LogindSessions, TimerUsage,
)
from .authorization import PolkitAuthorizer
from .app_termination import RunningAppTerminator
from .catalog import list_apps
from .config import CONFIG_PATH
from .core import (
    ZERO_TIME_LOCK_CHECK_SECONDS,
    AccessDenied, BackendFailure, Broker, BrokerError, Busy, InvalidRequest, RollbackFailure,
    SessionReadFailure, emit_backend_failure, local_now,
)
from .extension_manager import ExtensionManager
from .extension_monitor import ExtensionMonitor
from .execution_policy import FapolicydPolicy, originally_permissive_policy
from .desktops import broker_manages_use, needs_logind_protection
from .dependency_diagnostics import (
    collect_dependency_diagnostics, collect_kiosk_admission_diagnostics, collect_kiosk_diagnostics,
    collect_sign_in_diagnostics,
)
from .logs import DailyLogWriter, configure_broker_logging
from .grant_store import GrantStore
from .plasma_panel import PlasmaPanel
from .plasma_policy import PlasmaPolicy
from .preferences import PreferenceStore, decode_preferences
from .greeter_return import GreeterReturnEvidence
from .snap_policy import SnapPolicy

LOG = get_logger("service")
OBJECT_PATH = "/com/puffyslippers/OhNoParentControl1"
INTERFACE = BUS_NAME
PLASMA_EXPIRY_UNIT = "oh-no-parent-control-plasma-expiry.service"
MAX_SAVED_TIME_WORKERS = 4
MAX_RUNNING_APP_WORKERS = 2
MAX_QUEUED_GRANT_RECOVERIES = 32

INTROSPECTION_XML = f"""
<node>
  <interface name="{INTERFACE}">
    <method name="GetOwnWhatsNew">
      <arg name="whats_new_json" type="s" direction="out"/>
    </method>
    <method name="GetChildWhatsNew">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="whats_new_json" type="s" direction="out"/>
    </method>
    <method name="AcknowledgeOwnWhatsNew">
      <arg name="product_version" type="s" direction="in"/>
      <arg name="whats_new_json" type="s" direction="out"/>
    </method>
    <method name="AcknowledgeChildWhatsNew">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="product_version" type="s" direction="in"/>
      <arg name="whats_new_json" type="s" direction="out"/>
    </method>
    <method name="GetOwnSoftAppLockSeconds">
      <arg name="soft_app_lock_seconds" type="u" direction="out"/>
    </method>
    <method name="GetOwnTimeGrantPresets">
      <arg name="presets_json" type="s" direction="out"/>
    </method>
    <method name="GetChildTimeGrantPresets">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="presets_json" type="s" direction="out"/>
    </method>
    <method name="SetOwnTimeGrantPresets">
      <arg name="presets_json" type="s" direction="in"/>
      <arg name="saved_presets_json" type="s" direction="out"/>
    </method>
    <method name="SetChildTimeGrantPresets">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="presets_json" type="s" direction="in"/>
      <arg name="saved_presets_json" type="s" direction="out"/>
    </method>
    <method name="GetOwnNotifications">
      <arg name="notifications_json" type="s" direction="out"/>
    </method>
    <method name="GetChildNotifications">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="notifications_json" type="s" direction="out"/>
    </method>
    <method name="SetChildNotifications">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="notifications_json" type="s" direction="in"/>
      <arg name="saved_notifications_json" type="s" direction="out"/>
    </method>
    <method name="SetOwnNotifications">
      <arg name="notifications_json" type="s" direction="in"/>
      <arg name="saved_notifications_json" type="s" direction="out"/>
    </method>
    <method name="GetOwnLanguage">
      <arg name="language" type="s" direction="out"/>
    </method>
    <method name="GetChildLanguage">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="language" type="s" direction="out"/>
    </method>
    <method name="GetChildLanguageContext">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="language" type="s" direction="out"/>
      <arg name="desktop_language" type="s" direction="out"/>
    </method>
    <method name="GetChildMonitorsConfig">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="monitors_xml" type="s" direction="out"/>
    </method>
    <method name="SetChildLanguage">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="language" type="s" direction="in"/>
      <arg name="saved_language" type="s" direction="out"/>
    </method>
    <method name="SetOwnLanguage">
      <arg name="language" type="s" direction="in"/>
      <arg name="saved_language" type="s" direction="out"/>
    </method>
    <method name="ListManagedUsers">
      <arg name="users" type="a(uss)" direction="out"/>
    </method>
    <method name="ListKioskUsers">
      <arg name="users" type="a(uss)" direction="out"/>
    </method>
    <method name="ListApprovers">
      <arg name="users" type="a(uss)" direction="out"/>
    </method>
    <method name="GetOwnAccount">
      <arg name="uid" type="u" direction="out"/>
      <arg name="label" type="s" direction="out"/>
      <arg name="icon_file" type="s" direction="out"/>
    </method>
    <method name="RequestAccess">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="approver_uid" type="u" direction="in"/>
      <arg name="duration_seconds" type="u" direction="in"/>
      <arg name="allow_soft_blocked_apps" type="b" direction="in"/>
      <arg name="correlation_id" type="s" direction="out"/>
      <arg name="result_code" type="s" direction="out"/>
    </method>
    <method name="RequestOwnAccess">
      <arg name="approver_uid" type="u" direction="in"/>
      <arg name="duration_seconds" type="u" direction="in"/>
      <arg name="allow_soft_blocked_apps" type="b" direction="in"/>
      <arg name="correlation_id" type="s" direction="out"/>
      <arg name="result_code" type="s" direction="out"/>
      <arg name="granted_duration_seconds" type="u" direction="out"/>
    </method>
    <method name="GetPreferences">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="preferences_json" type="s" direction="out"/>
    </method>
    <method name="GetPolicyWarnings">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="affected_apps" type="as" direction="out"/>
    </method>
    <method name="ListApplications">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="applications" type="a(ssssasas)" direction="out"/>
    </method>
    <method name="ListRunningSoftBlockedApps">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="application_ids" type="as" direction="out"/>
    </method>
    <method name="HasRunningSoftBlockedApps">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="running" type="b" direction="out"/>
    </method>
    <method name="GetTimeStatus">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="additional_one_time_grant_seconds" type="u" direction="in"/>
      <arg name="daily_allowance_remaining_seconds" type="u" direction="out"/>
      <arg name="one_time_grant_remaining_seconds" type="u" direction="out"/>
      <arg name="additional_grant_seconds" type="u" direction="out"/>
      <arg name="calculated_active_extension_seconds" type="u" direction="out"/>
    </method>
    <method name="CalculateRemainingTime">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="daily_allowance_remaining_seconds" type="u" direction="in"/>
      <arg name="one_time_grant_remaining_seconds" type="u" direction="in"/>
      <arg name="additional_one_time_grant_seconds" type="u" direction="in"/>
      <arg name="calculated_active_extension_seconds" type="u" direction="out"/>
    </method>
    <method name="CalculateOwnRemainingTime">
      <arg name="daily_allowance_remaining_seconds" type="u" direction="in"/>
      <arg name="calculated_active_extension_seconds" type="u" direction="out"/>
    </method>
    <method name="CalculateOwnDeadline">
      <arg name="native_deadline_realtime_usec" type="t" direction="in"/>
      <arg name="timer_deadline_realtime_usec" type="t" direction="in"/>
      <arg name="deadline_monotonic_usec" type="t" direction="out"/>
    </method>
    <method name="RecoverChildExtension">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="recovered" type="b" direction="out"/>
    </method>
    <method name="RecoverChildGrants">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="recovered" type="b" direction="out"/>
    </method>
    <method name="EnterDesktop">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="allowed" type="b" direction="out"/>
    </method>
    <method name="EnterDesktopForService">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="service" type="s" direction="in"/>
      <arg name="retained_session_id" type="s" direction="in"/>
      <arg name="retained_started_monotonic" type="t" direction="in"/>
      <arg name="helper_started_boottime_ns" type="t" direction="in"/>
      <arg name="attempt_deadline_boottime_ns" type="t" direction="in"/>
      <arg name="allowed" type="b" direction="out"/>
    </method>
    <method name="EnterLockedDesktop">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="service" type="s" direction="in"/>
      <arg name="retained_session_id" type="s" direction="in"/>
      <arg name="retained_started_monotonic" type="t" direction="in"/>
      <arg name="native_peer_pid" type="u" direction="in"/>
      <arg name="attempt_deadline_boottime_ns" type="t" direction="in"/>
      <arg name="allowed" type="b" direction="out"/>
    </method>
    <method name="PrepareOwnSession">
      <arg name="reconciled" type="b" direction="out"/>
    </method>
    <method name="ObserveGreeter">
      <arg name="greeter_service" type="s" direction="in"/>
      <arg name="daemon_pid" type="u" direction="in"/>
      <arg name="observed" type="b" direction="out"/>
    </method>
    <method name="GetGreeterReturn">
      <arg name="uid" type="u" direction="in"/>
      <arg name="username" type="s" direction="in"/>
      <arg name="service" type="s" direction="in"/>
      <arg name="daemon_pid" type="u" direction="in"/>
      <arg name="helper_started_boottime_ns" type="t" direction="in"/>
      <arg name="verified_uid" type="u" direction="out"/>
      <arg name="verified_service" type="s" direction="out"/>
      <arg name="session_id" type="s" direction="out"/>
      <arg name="session_started_monotonic" type="t" direction="out"/>
    </method>
    <method name="VerifyFreshStart">
      <arg name="uid" type="u" direction="in"/>
      <arg name="username" type="s" direction="in"/>
      <arg name="service" type="s" direction="in"/>
      <arg name="daemon_pid" type="u" direction="in"/>
      <arg name="helper_started_boottime_ns" type="t" direction="in"/>
      <arg name="verified" type="b" direction="out"/>
    </method>
    <method name="SetPreferences">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="preferences_json" type="s" direction="in"/>
      <arg name="saved_json" type="s" direction="out"/>
    </method>
    <method name="UpdateRequestPreferences">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="selected_duration" type="s" direction="in"/>
      <arg name="custom_minutes" type="d" direction="in"/>
      <arg name="allow_soft_blocked_apps" type="b" direction="in"/>
      <arg name="last_selected_approver_uid" type="u" direction="in"/>
      <arg name="saved_json" type="s" direction="out"/>
    </method>
    <method name="UpdateRequestPreferencesWithUnit">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="selected_duration" type="s" direction="in"/>
      <arg name="custom_minutes" type="d" direction="in"/>
      <arg name="allow_soft_blocked_apps" type="b" direction="in"/>
      <arg name="last_selected_approver_uid" type="u" direction="in"/>
      <arg name="custom_unit" type="s" direction="in"/>
      <arg name="saved_json" type="s" direction="out"/>
    </method>
    <method name="SetRequestMuted">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="surface" type="s" direction="in"/>
      <arg name="muted" type="b" direction="in"/>
      <arg name="saved_json" type="s" direction="out"/>
    </method>
    <method name="SetParentControl">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="enabled" type="b" direction="in"/>
      <arg name="daily_limit_minutes" type="u" direction="in"/>
      <arg name="saved_json" type="s" direction="out"/>
    </method>
    <method name="RevokeOneTimeGrant">
      <arg name="target_uid" type="u" direction="in"/>
    </method>
    <method name="ExportDiagnosticLogs">
      <arg name="archive" type="ay" direction="out"/>
    </method>
    <method name="GetStartupTimings">
      <arg name="timings" type="a{{st}}" direction="out"/>
    </method>
    <method name="LogEvent">
      <arg name="component" type="s" direction="in"/>
      <arg name="level" type="s" direction="in"/>
      <arg name="message" type="s" direction="in"/>
    </method>
    <method name="RequestDeferredAccess">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="approver_uid" type="u" direction="in"/>
      <arg name="duration_seconds" type="u" direction="in"/>
      <arg name="allow_soft_blocked_apps" type="b" direction="in"/>
      <arg name="revision" type="t" direction="in"/>
      <arg name="correlation_id" type="s" direction="out"/>
      <arg name="result_code" type="s" direction="out"/>
      <arg name="pause_error" type="s" direction="out"/>
    </method>
    <method name="PauseGrant">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="revision" type="t" direction="in"/>
    </method>
    <method name="PauseAllowance">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="logged_out" type="b" direction="out"/>
    </method>
    <method name="UseSavedTime">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="revision" type="t" direction="in"/>
    </method>
    <method name="GetGrantStatus">
      <arg name="target_uid" type="u" direction="in"/>
      <arg name="requested_seconds" type="u" direction="in"/>
      <arg name="revision" type="t" direction="out"/>
      <arg name="evaluated_at_epoch_seconds" type="t" direction="out"/>
      <arg name="daily_remaining_seconds" type="u" direction="out"/>
      <arg name="grant_remaining_seconds" type="u" direction="out"/>
      <arg name="total_seconds" type="u" direction="out"/>
      <arg name="running_beyond_daily_seconds" type="u" direction="out"/>
      <arg name="saved_seconds" type="u" direction="out"/>
      <arg name="running_mode" type="s" direction="out"/>
      <arg name="running_end_epoch_seconds" type="t" direction="out"/>
      <arg name="estimate_seconds" type="u" direction="out"/>
      <arg name="counting" type="b" direction="out"/>
      <arg name="soft_app_seconds" type="u" direction="out"/>
      <arg name="soft_app_open" type="b" direction="out"/>
    </method>
  </interface>
</node>
"""


@dataclass(frozen=True)
class ServiceDependencies:
    """Injectable adapters used to compose the broker and D-Bus transport."""

    credentials: Any
    accounts: Any
    config_loader: Any
    authorizer: Any
    preferences: Any
    extensions: Any
    timer_usage: Any
    application_catalog: Any
    running_apps: Any
    monotonic: Any = time.monotonic
    now: Any = local_now
    broker_factory: Any = Broker
    policy_rescan_interval_seconds: float | None = 30
    extension_monitor_factory: Any = None
    grant_store: Any = None
    sessions: Any = None
    realtime: Any = time.time
    plasma_policy: Any = None
    plasma_panel_factory: Any = None
    take_over_plasma_expiry: Any = None


def production_dependencies(connection) -> ServiceDependencies:
    """Build the production dependency graph for one bus connection."""
    credentials = CallerCredentials(connection)
    preferences = PreferenceStore()
    accounts = AccountsService(
        connection, FapolicydPolicy(tolerate_rule_errors=True,
                                   early_pattern_guards=originally_permissive_policy()), preferences,
        snap_policy=SnapPolicy(),
    )
    supports_plasma = needs_logind_protection()
    extensions = ExtensionManager()
    sessions = LogindSessions(connection)
    return ServiceDependencies(
        credentials=credentials,
        accounts=accounts,
        config_loader=lambda: config.load(CONFIG_PATH),
        authorizer=PolkitAuthorizer(connection),
        preferences=preferences,
        extensions=extensions,
        timer_usage=TimerUsage(connection),
        application_catalog=list_apps,
        running_apps=RunningAppTerminator(
            application_catalog=lambda uid: list_apps(accounts.get_user(uid), native_scopes=True),
        ),
        extension_monitor_factory=ExtensionMonitor,
        grant_store=GrantStore(),
        sessions=sessions,
        plasma_policy=PlasmaPolicy(connection, sessions=sessions, transport=extensions) if supports_plasma else None,
        plasma_panel_factory=PlasmaPanel if supports_plasma else None,
        take_over_plasma_expiry=_stop_plasma_expiry if supports_plasma else None,
    )


def _start_dbus_worker(worker, *args):
    threading.Thread(target=bind_operation(worker), args=args, daemon=True).start()


class Service:
    diagnostics_only = False
    _has_plasma_policy = False
    _has_snap_policy = False
    _plasma_panel = None
    _taking_over_plasma_expiry = False
    _session_read_failures = 0

    def __init__(self, connection, log_writer, *, dependencies=None, diagnostics_only=False):
        # Real monotonic time, independent of injected policy/usage clocks.
        self._startup_times = {"started_ns": time.monotonic_ns()}
        self.connection = connection
        self.diagnostics_only = diagnostics_only
        self._greeter_return = GreeterReturnEvidence(connection)
        self._diagnostic_export_lock = threading.Lock()
        self._saved_time_slots = threading.BoundedSemaphore(MAX_SAVED_TIME_WORKERS)
        self._running_app_slots = threading.BoundedSemaphore(MAX_RUNNING_APP_WORKERS)
        self._soft_app_lock_slot = threading.Lock()
        self._grant_observation_lock = threading.Lock()
        self._grant_recovery_lock = threading.Lock()
        self._grant_recovery_queued: set[int] = set()
        self._grant_recovery_executor = None
        self._policy_rescan_stop = threading.Event()
        self._policy_pass_wake = threading.Event()
        if dependencies is None and diagnostics_only:
            # Presentation reads need identity and saved language, but no
            # enforcement adapters or preference writes before reboot.
            credentials = CallerCredentials(connection)
            accounts = AccountsService(connection)
            self.credentials = credentials
            self.accounts = accounts
            self.broker = Broker(lambda: config.load(CONFIG_PATH), None, accounts,
                                 PreferenceStore())
        else:
            dependencies = dependencies or production_dependencies(connection)
            self._compose_broker(dependencies)
        self.node_info = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)
        self.log_writer = log_writer
        self._registration_id = None
        self._app_filter_signal_id = None
        self._grant_signal_id = None
        self._login_signal_id = None
        self._policy_rescan_thread = None
        self._extension_monitor = None
        if diagnostics_only:
            # No policy reconciliation, extension activation, cap cleanup,
            # subscriptions or background workers are safe before this reboot.
            return
        try:
            self._start_policy(dependencies)
        except Exception:
            self.close()
            raise

    def _compose_broker(self, dependencies):
        self.credentials = dependencies.credentials
        self.accounts = dependencies.accounts
        self._now = dependencies.now
        self._has_plasma_policy = dependencies.plasma_policy is not None
        self._has_snap_policy = getattr(dependencies.accounts, "snap_policy_enabled", False) is True
        self.broker = dependencies.broker_factory(
            dependencies.config_loader,
            dependencies.authorizer,
            self.accounts,
            dependencies.preferences,
            dependencies.extensions,
            dependencies.timer_usage,
            application_catalog=dependencies.application_catalog,
            running_apps=dependencies.running_apps,
            monotonic=dependencies.monotonic,
            realtime=dependencies.realtime,
            now=dependencies.now,
            caller_alive=self.credentials.alive,
            grant_store=dependencies.grant_store,
            sessions=dependencies.sessions,
            on_soft_app_end=self._policy_pass_wake.set,
            **({"plasma_policy": dependencies.plasma_policy} if self._has_plasma_policy else {}),
        )

    def _start_policy(self, dependencies):
        # Rules persist across broker restarts, then are reconciled against
        # AccountsService before accepting calls so deleted or changed users
        # cannot inherit stale execution policy.
        self._refresh_snap_policy(strict=True)
        self.accounts.sync_execution_policy()
        if self._has_plasma_policy:
            self.broker.reconcile_plasma_policy(required=True)
        self._startup_times["policy_ready_ns"] = time.monotonic_ns()
        refreshed_uids = self.broker.refresh_enabled_extensions()
        self._startup_times["extensions_ready_ns"] = time.monotonic_ns()
        if refreshed_uids:
            LOG.info("service.001", child_count=len(refreshed_uids))
        try:
            cap_uids = self.broker.clear_live_session_runtime_caps()
        except Exception as error:
            emit_failure("broker", "operation")
            LOG.error("service.002", error_type=error_code(error))
            record_exception(error)
        else:
            if cap_uids:
                LOG.info("service.003", child_count=len(cap_uids))
        self._startup_times["caps_attempted_ns"] = time.monotonic_ns()
        # Keep the continuation running through required policy setup. Grant
        # recovery is the first step that can change the balance it enforces.
        if dependencies.take_over_plasma_expiry is not None:
            dependencies.take_over_plasma_expiry()
            self._taking_over_plasma_expiry = True
        if dependencies.grant_store is not None:
            self.broker.recover_grants_at_startup()
        if self._taking_over_plasma_expiry:
            # Check for expiry now, before the second Snap reconciliation.
            self._apply_usable_time()
            if self._session_read_failures == 1:
                # The periodic worker cannot schedule a recheck until registration.
                self._apply_usable_time()
        self._refresh_snap_policy()
        self._app_filter_signal_id = self.connection.signal_subscribe(
            ACCOUNTS_NAME, PROPERTIES_INTERFACE, "PropertiesChanged",
            None, APP_FILTER_INTERFACE, Gio.DBusSignalFlags.NONE,
            self._app_filter_changed,
        )
        # Directory guards are the security boundary; this bounded periodic
        # reconciliation only admits newly discovered safe nonmatches after
        # they have been classified.  A dropped filesystem notification can
        # therefore cause inconvenience, never a wildcard bypass.
        self._policy_rescan_interval_seconds = (
            dependencies.policy_rescan_interval_seconds
        )
        if self._policy_rescan_interval_seconds is not None:
            # Desktop transitions wake app reconciliation and use recording.
            self._login_signal_id = self.connection.signal_subscribe(
                LOGIN_NAME, None, None, None, None, Gio.DBusSignalFlags.NONE, self._login_changed,
            )
        self._grant_signal_id = self.connection.signal_subscribe(
            ACCOUNTS_NAME, PROPERTIES_INTERFACE, "PropertiesChanged",
            None, "com.endlessm.ParentalControls.SessionLimits",
            Gio.DBusSignalFlags.NONE, self._grant_changed,
        )
        if dependencies.extension_monitor_factory is not None:
            self._extension_monitor = dependencies.extension_monitor_factory(
                self.broker, dependencies.extensions, self.connection)
        if dependencies.plasma_panel_factory is not None:
            self._plasma_panel = dependencies.plasma_panel_factory(self.broker, dependencies.extensions)
        if dependencies.grant_store is not None:
            self._grant_recovery_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="broker-grant-recovery",
            )

    def _periodic_policy_rescan(self):
        """Run the 30-second pass, waking early for deadlines and pending lock retries.

        Its first step applies soft-app end times that passed while the broker
        was stopped, and counts desktop use from the current sessions and grants.
        Session-limit and logind changes can wake it early.
        Deadlines come first after each wake, because sleep and shutdown wait
        only briefly for the use record.
        """
        interval = self._policy_rescan_interval_seconds
        woken = False
        retrying_lock = False
        while not self._policy_rescan_stop.is_set():
            deadline = self._apply_deadlines(retrying_lock=retrying_lock)
            retrying_lock = self.broker.expiry_lock_retry_delay() is not None
            if woken and not retrying_lock and self._session_read_failures != 1:
                if self._has_plasma_policy:
                    self._reconcile_plasma_policy()
                self._sync_execution_policy_after_signal()
                self._observe_grants()
            delay = None if deadline is None else max(0, deadline - time.monotonic())
            self._wait_for_pass(interval if delay is None else min(interval, delay))
            woken = True

    def _wait_for_pass(self, timeout):
        """Wait for a wake or the timeout, but run the pass at once when a lock at zero is gone.

        Only a desktop the last pass left locked at zero is checked meanwhile.
        """
        due = time.monotonic() + timeout
        while (held := self.broker.zero_time_locks_hold()) is not False:
            remaining = max(0, due - time.monotonic())
            step = remaining if held is None else min(remaining, ZERO_TIME_LOCK_CHECK_SECONDS)
            if self._policy_pass_wake.wait(step) or step == remaining:
                break
        self._policy_pass_wake.clear()

    @operation_scope
    def _apply_deadlines(self, *, retrying_lock=False):
        """Apply due time work, retry app policy and return the next monotonic wake-up time."""
        try:
            soft_app = self.broker.apply_soft_app_ends()
            soft_deadline = None if soft_app is None else time.monotonic() + soft_app
        except Exception as error:
            LOG.warning("service.soft-app-end-failed", error_type=error_code(error))
            record_exception(error)
            soft_deadline = None
        usable_deadline = self._apply_usable_time(retrying_lock=retrying_lock)
        # Slow maintenance must not delay a lock or the first session recheck.
        if self.broker.expiry_lock_retry_delay() is None and self._session_read_failures != 1:
            try:
                self.broker.retry_session_entries()
            except Exception as error:
                emit_failure_once("broker", "operation", error)
                record_exception(error)
        return min((deadline for deadline in (soft_deadline, usable_deadline) if deadline is not None),
                   default=None)

    def _apply_usable_time(self, *, retrying_lock=False):
        try:
            usable = self.broker.apply_usable_time(retrying_lock=retrying_lock)
            if self._session_read_failures:
                self._session_read_failures = 0
                LOG.info("service.session-read-recovered")
            return None if usable is None else time.monotonic() + usable
        except Exception as error:
            retry = self.broker.expiry_lock_retry_delay()
            cause = error.__cause__
            if isinstance(error, SessionReadFailure) and isinstance(cause, (GLib.Error, TimeoutError)):
                reason = "timeout"
                if isinstance(cause, GLib.Error):
                    remote = Gio.DBusError.get_remote_error(cause)
                    reason = "vanished" if remote in (
                        "org.freedesktop.DBus.Error.UnknownObject", "org.freedesktop.login1.NoSuchSession",
                    ) else gio_error_category(cause)
                # A sign-out can race ListSessions/GetAll. Re-read the whole
                # snapshot soon, never accept a partial list or extend a lock retry.
                self._session_read_failures += 1
                LOG.warning("service.session-read", reason=reason, retrying=self._session_read_failures == 1)
                if self._session_read_failures == 1:
                    retry = min(1, retry) if retry is not None else 1
                    if reason == "vanished":
                        return time.monotonic() + retry
            else:
                self._session_read_failures = 0
            LOG.warning("service.usable-time-failed",
                        error_type="BackendFailure" if isinstance(error, BackendFailure) else error_code(error))
            record_exception(error)
            return None if retry is None else time.monotonic() + retry

    def _login_changed(self, _connection, _sender, _path, _interface, member, parameters, *_args):
        if member == "PropertiesChanged":
            interface_name, changed, invalidated = parameters.unpack()
            if interface_name != LOGIN_SESSION_INTERFACE or not {"Active", "LockedHint"} & {*changed, *invalidated}:
                return
            if changed.get("LockedHint") is True or changed.get("Active") is False:
                self.broker.note_session_unavailable(_path)
        elif member in ("PrepareForSleep", "PrepareForShutdown"):
            if not broker_manages_use():
                return
        elif member not in ("SessionNew", "SessionRemoved"):
            return
        self._policy_pass_wake.set()
        if self._plasma_panel is not None:
            self._plasma_panel.wake()

    @operation_scope
    def _reconcile_plasma_policy(self):
        try:
            self.broker.reconcile_plasma_policy()
        except Exception as error:
            LOG.warning("service.plasma-policy-failed", error_type=error_code(error))
            record_exception(error)

    def _app_filter_changed(self, *_args):
        # Mirror supported AccountsService changes regardless of which broker
        # transaction or administrator operation initiated them.
        threading.Thread(
            target=self._sync_execution_policy_after_signal,
            daemon=True,
        ).start()

    @operation_scope
    def _observe_grants(self):
        try:
            self.broker.observe_grants()
        except Exception as error:
            LOG.warning("service.grant-observation-failed", error_type=error_code(error))
            record_exception(error)

    def _grant_changed(self, *_args):
        if self._has_snap_policy or broker_manages_use():
            self._policy_pass_wake.set()
        # Coalesce signal bursts; diagnostics must not create an unbounded
        # number of workers or hold up the main D-Bus loop.
        if not self._grant_observation_lock.acquire(blocking=False):
            return
        try:
            threading.Thread(target=self._grant_observation_worker, daemon=True).start()
        except Exception:
            self._grant_observation_lock.release()

    def _grant_observation_worker(self):
        try:
            self._observe_grants()
        finally:
            self._grant_observation_lock.release()

    def _schedule_grant_recovery(self, target_uid: int) -> None:
        """Coalesce status requests without waiting for a transaction slot."""
        with self._grant_recovery_lock:
            executor = self._grant_recovery_executor
            if (executor is None or target_uid in self._grant_recovery_queued or
                    len(self._grant_recovery_queued) >= MAX_QUEUED_GRANT_RECOVERIES):
                return
            self._grant_recovery_queued.add(target_uid)
            try:
                executor.submit(self._grant_recovery_worker, target_uid)
            except RuntimeError as error:
                self._grant_recovery_queued.remove(target_uid)
                record_exception(error)

    @operation_scope
    def _grant_recovery_worker(self, target_uid: int) -> None:
        try:
            self.broker.recover_grant(target_uid)
        finally:
            with self._grant_recovery_lock:
                self._grant_recovery_queued.remove(target_uid)

    def _health_snapshot(self):
        result = {}
        for key, name in (("accounts", "org.freedesktop.Accounts"),
                          ("timer", "org.freedesktop.MalcontentTimer1"),
                          ("polkit", "org.freedesktop.PolicyKit1"),
                          ("systemd", "org.freedesktop.systemd1")):
            try:
                owned, = self.connection.call_sync(
                    "org.freedesktop.DBus", "/org/freedesktop/DBus",
                    "org.freedesktop.DBus", "NameHasOwner", GLib.Variant("(s)", (name,)),
                    GLib.VariantType.new("(b)"), Gio.DBusCallFlags.NONE, 1000, None,
                ).unpack()
                result[key] = "available" if owned else "inactive"
            except Exception:
                result[key] = "unknown"
        try:
            incomplete = Path("/var/lib/oh-no-parent-control/migration-in-progress").exists()
            result["migration"] = "incomplete" if incomplete else "available"
        except OSError:
            result["migration"] = "unknown"
        result["storage"] = self.log_writer.storage_state()
        for probe, status in result.items():
            get_logger("runtime").info("runtime.health", probe=probe, status=status)
        return result

    @operation_scope
    def _sync_execution_policy_after_signal(self):
        try:
            self.accounts.sync_execution_policy()
        except Exception as error:
            emit_failure_once("broker", "operation", error)
            LOG.error("service.004")
            record_exception(error)
        self._refresh_snap_policy()

    def _refresh_snap_policy(self, *, strict=False):
        if self._has_snap_policy:
            try:
                self.broker.reconcile_snap_policy(strict=strict)
            except Exception as error:
                emit_failure_once("broker", "operation", error)
                LOG.error("service.004")
                record_exception(error)

    def register(self):
        if self._registration_id is not None:
            raise RuntimeError("D-Bus service is already registered")
        self._startup_times["register_started_ns"] = time.monotonic_ns()
        self._registration_id = self.connection.register_object_with_closures2(
            OBJECT_PATH, self.node_info.interfaces[0], self._method_call, None, None
        )
        if not self._registration_id:
            self._registration_id = None
            raise RuntimeError("D-Bus object registration failed")
        self._startup_times["register_finished_ns"] = time.monotonic_ns()
        if self.diagnostics_only:
            LOG.warning("service.diagnostics-only")
            return
        if self._plasma_panel is not None:
            try:
                self._plasma_panel.start()
            except RuntimeError as error:
                get_logger("core").warning("core.plasma-panel", stage="startup", error_type=error_code(error))
        # Start the recorder after registration. Failed setup can return
        # enforcement to the continuation without racing a background pass.
        if self._policy_rescan_interval_seconds is not None:
            thread = threading.Thread(
                target=self._periodic_policy_rescan,
                name="broker-policy-rescan",
                daemon=True,
            )
            thread.start()
            self._policy_rescan_thread = thread
        start = self._startup_times["started_ns"]
        LOG.info("service.ready",
                 policy_ms=(self._startup_times["policy_ready_ns"] - start) // 1_000_000,
                 extensions_ms=(self._startup_times["extensions_ready_ns"] - start) // 1_000_000,
                 register_ms=(self._startup_times["register_finished_ns"] -
                              self._startup_times["register_started_ns"]) // 1_000_000,
                 total_ms=(self._startup_times["register_finished_ns"] - start) // 1_000_000)
        self._grant_changed()
        self._taking_over_plasma_expiry = False

    def close(self):
        """Release transport resources owned by this service instance."""
        failed_takeover = self._taking_over_plasma_expiry
        self._taking_over_plasma_expiry = False
        self._greeter_return.close()
        if self._plasma_panel is not None:
            self._plasma_panel.close()
            self._plasma_panel = None
        with self._grant_recovery_lock:
            recovery_executor = self._grant_recovery_executor
            self._grant_recovery_executor = None
        if recovery_executor is not None:
            recovery_executor.shutdown(cancel_futures=True)
            self._grant_recovery_queued.clear()
        self._policy_rescan_stop.set()
        self._policy_pass_wake.set()
        if self._extension_monitor is not None:
            self._extension_monitor.close()
            self._extension_monitor = None
        if self._policy_rescan_thread is not None:
            # The continuation waits for our name. Keep it until the recorder
            # has stopped. Systemd bounds the service's shutdown.
            self._policy_rescan_thread.join(timeout=None if self._has_plasma_policy else 1)
            self._policy_rescan_thread = None
        if self._grant_signal_id is not None:
            self.connection.signal_unsubscribe(self._grant_signal_id)
            self._grant_signal_id = None
        if self._login_signal_id is not None:
            self.connection.signal_unsubscribe(self._login_signal_id)
            self._login_signal_id = None
        if self._app_filter_signal_id is not None:
            self.connection.signal_unsubscribe(self._app_filter_signal_id)
            self._app_filter_signal_id = None
        if self._registration_id is not None:
            self.connection.unregister_object(self._registration_id)
            self._registration_id = None
        if failed_takeover:
            # We may never have owned the bus name, so drain the service
            # before the continuation can begin recording again.
            _start_plasma_expiry(self.connection)

    @operation_scope
    def _method_call(self, _connection, sender, _path, _interface, method,
                     parameters, invocation):
        caller_uid = None
        try:
            caller_uid = self.credentials.uid(sender)
            deferred_reply = False
            log_call = method not in ("LogEvent", "CalculateOwnRemainingTime", "CalculateOwnDeadline",
                                      "GetOwnSoftAppLockSeconds")
            if log_call:
                LOG.info("service.006", method=method)
            if self.diagnostics_only and method not in (
                    "LogEvent", "ExportDiagnosticLogs", "ListKioskUsers",
                    "GetChildLanguageContext"):
                # Name ownership indicates transport availability, not policy
                # readiness. No management/readiness method may report success.
                LOG.warning("service.diagnostics-only")
                invocation.return_dbus_error(
                    f"{BUS_NAME}.Error.RebootRequired", "product activation requires a reboot",
                )
                return
            if method == "GetOwnWhatsNew":
                value = self.broker.get_own_whats_new(caller_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(value),)))
            elif method == "GetChildWhatsNew":
                target_uid, = parameters.unpack()
                value = self.broker.get_child_whats_new(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(value),)))
            elif method == "AcknowledgeOwnWhatsNew":
                version, = parameters.unpack()
                value = self.broker.acknowledge_own_whats_new(caller_uid, version)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(value),)))
            elif method == "AcknowledgeChildWhatsNew":
                target_uid, version = parameters.unpack()
                value = self.broker.acknowledge_child_whats_new(caller_uid, target_uid, version)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(value),)))
            elif method == "GetOwnTimeGrantPresets":
                saved = self.broker.get_own_time_grant_presets(caller_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method == "GetChildTimeGrantPresets":
                target_uid, = parameters.unpack()
                saved = self.broker.get_child_time_grant_presets(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method in ("SetOwnTimeGrantPresets", "SetChildTimeGrantPresets"):
                values = parameters.unpack()
                encoded = values[-1]
                if len(encoded.encode("utf-8")) > 512 * 1024:
                    raise InvalidRequest("time grant presets are too large")
                try:
                    presets = decode_preferences(encoded)
                except (ValueError, RecursionError) as error:
                    raise InvalidRequest("invalid time grant presets") from error
                saved = (self.broker.set_own_time_grant_presets(caller_uid, presets)
                         if method == "SetOwnTimeGrantPresets" else
                         self.broker.set_child_time_grant_presets(caller_uid, values[0], presets))
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method == "GetOwnNotifications":
                saved = self.broker.get_own_notifications(caller_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method == "GetChildNotifications":
                target_uid, = parameters.unpack()
                saved = self.broker.get_child_notifications(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method in ("SetOwnNotifications", "SetChildNotifications"):
                values = parameters.unpack()
                encoded = values[-1]
                if len(encoded.encode("utf-8")) > 512 * 1024:
                    raise InvalidRequest("notification preferences are too large")
                try:
                    notifications = decode_preferences(encoded)
                except (ValueError, RecursionError) as error:
                    raise InvalidRequest("invalid notification preferences") from error
                saved = (self.broker.set_own_notifications(caller_uid, notifications)
                         if method == "SetOwnNotifications" else
                         self.broker.set_child_notifications(caller_uid, values[0], notifications))
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method == "GetOwnLanguage":
                language = self.broker.get_own_language(caller_uid)
                invocation.return_value(GLib.Variant("(s)", (language,)))
            elif method == "SetOwnLanguage":
                language, = parameters.unpack()
                saved = self.broker.set_own_language(caller_uid, language)
                invocation.return_value(GLib.Variant("(s)", (saved,)))
            elif method == "GetChildLanguage":
                target_uid, = parameters.unpack()
                language = self.broker.get_child_language(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (language,)))
            elif method == "GetChildLanguageContext":
                target_uid, = parameters.unpack()
                context = self.broker.get_child_language_context(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(ss)", context))
            elif method == "GetChildMonitorsConfig":
                target_uid, = parameters.unpack()
                config = self.broker.get_child_monitors_config(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (config,)))
            elif method == "SetChildLanguage":
                target_uid, language = parameters.unpack()
                saved = self.broker.set_child_language(caller_uid, target_uid, language)
                invocation.return_value(GLib.Variant("(s)", (saved,)))
            elif method == "ListManagedUsers":
                users = self.broker.list_managed_users(caller_uid)
                invocation.return_value(GLib.Variant(
                    "(a(uss))",
                    ([(user.uid, user.label, user.icon_file) for user in users],),
                ))
            elif method == "ListKioskUsers":
                users = self.broker.list_kiosk_users(caller_uid)
                invocation.return_value(GLib.Variant(
                    "(a(uss))",
                    ([(user.uid, user.label, user.icon_file) for user in users],),
                ))
            elif method == "ListApprovers":
                users = self.broker.list_approvers(caller_uid)
                invocation.return_value(GLib.Variant(
                    "(a(uss))",
                    ([(user.uid, user.label, user.icon_file) for user in users],),
                ))
            elif method == "GetOwnAccount":
                user = self.broker.get_own_account(caller_uid)
                invocation.return_value(GLib.Variant(
                    "(uss)", (user.uid, user.label, user.icon_file),
                ))
            elif method == "RequestAccess":
                target_uid, approver_uid, duration_seconds, allow_soft = parameters.unpack()
                deferred_reply = True
                _start_dbus_worker(self._request_worker, invocation, caller_uid, sender,
                                   target_uid, approver_uid, duration_seconds, allow_soft)
            elif method == "RequestOwnAccess":
                approver_uid, duration_seconds, allow_soft = parameters.unpack()
                deferred_reply = True
                _start_dbus_worker(self._request_own_worker, invocation, caller_uid, sender,
                                   approver_uid, duration_seconds, allow_soft)
            elif method == "GetPreferences":
                target_uid, = parameters.unpack()
                value = self.broker.get_preferences(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(s)", (json.dumps(value),)))
            elif method == "GetPolicyWarnings":
                target_uid, = parameters.unpack()
                # Reuse the preference read's caller/target authorization.
                self.broker.get_preferences(caller_uid, target_uid)
                warnings = self.accounts.get_policy_warnings(target_uid)
                invocation.return_value(GLib.Variant("(as)", (list(warnings),)))
            elif method == "ListApplications":
                target_uid, = parameters.unpack()
                applications = self.broker.list_applications(caller_uid, target_uid)
                invocation.return_value(GLib.Variant("(a(ssssasas))", ([
                    (app["id"], app["name"], app["description"], app["icon"],
                     list(app["targets"]), list(app.get("suggested_patterns", ())))
                    for app in applications
                ],)))
            elif method in ("ListRunningSoftBlockedApps", "HasRunningSoftBlockedApps"):
                self._dispatch_bounded(self._running_app_slots, "running application status is busy",
                                       invocation, caller_uid, sender, method, parameters.unpack())
                deferred_reply = True
            elif method == "GetTimeStatus":
                target_uid, additional = parameters.unpack()
                status = self.broker.get_time_status(
                    caller_uid, target_uid, additional,
                    schedule_recovery=self._schedule_grant_recovery,
                )
                invocation.return_value(GLib.Variant("(uuuu)", (
                    status.daily_allowance_remaining_seconds,
                    status.one_time_grant_remaining_seconds,
                    status.additional_one_time_grant_seconds,
                    status.calculated_active_extension_seconds,
                )))
            elif method == "CalculateRemainingTime":
                target_uid, daily, grant, additional = parameters.unpack()
                calculated = self.broker.calculate_remaining_time(
                    caller_uid, target_uid, daily, grant, additional,
                )
                invocation.return_value(GLib.Variant("(u)", (calculated,)))
            elif method == "CalculateOwnRemainingTime":
                daily, = parameters.unpack()
                calculated = self.broker.calculate_own_remaining_time(
                    caller_uid, daily,
                )
                invocation.return_value(GLib.Variant("(u)", (calculated,)))
            elif method == "CalculateOwnDeadline":
                native, timer = parameters.unpack()
                deadline = self.broker.calculate_own_deadline(caller_uid, native, timer)
                invocation.return_value(GLib.Variant("(t)", (deadline,)))
            elif method in ("RecoverChildExtension", "RecoverChildGrants", "EnterDesktop",
                            "EnterDesktopForService", "EnterLockedDesktop", "PrepareOwnSession"):
                if method == "EnterLockedDesktop" and caller_uid != 0:
                    raise AccessDenied("root required")
                deferred_reply = True
                _start_dbus_worker(self._transaction_worker, invocation, method, caller_uid,
                                   *parameters.unpack())
            elif method in ("ObserveGreeter", "GetGreeterReturn", "VerifyFreshStart"):
                if caller_uid != 0:
                    invocation.return_dbus_error(f"{BUS_NAME}.Error.AccessDenied", "root required")
                    return
                deferred_reply = True
                _start_dbus_worker(self._greeter_return_worker, invocation, method, parameters.unpack())
            elif method == "SetPreferences":
                target_uid, encoded = parameters.unpack()
                try:
                    value = json.loads(encoded)
                except (ValueError, RecursionError) as error:
                    raise InvalidRequest("preferences are not valid JSON") from error
                deferred_reply = True
                _start_dbus_worker(self._transaction_worker, invocation, method, caller_uid,
                                   target_uid, value)
            elif method in {"UpdateRequestPreferences", "UpdateRequestPreferencesWithUnit"}:
                values = parameters.unpack()
                target_uid, selected, custom, allow_soft, approver_uid = values[:5]
                saved = self.broker.update_request_preferences(
                    caller_uid, target_uid, selected, custom, allow_soft,
                    approver_uid, *values[5:],
                )
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method == "SetRequestMuted":
                target_uid, surface, muted = parameters.unpack()
                saved = self.broker.set_request_muted(
                    caller_uid, target_uid, surface, muted,
                )
                invocation.return_value(GLib.Variant("(s)", (json.dumps(saved),)))
            elif method in ("SetParentControl", "RevokeOneTimeGrant"):
                deferred_reply = True
                _start_dbus_worker(self._transaction_worker, invocation, method, caller_uid,
                                   *parameters.unpack())
            elif method in ("RequestDeferredAccess", "PauseGrant", "PauseAllowance", "UseSavedTime",
                            "GetGrantStatus", "GetOwnSoftAppLockSeconds"):
                # The child's frequent soft-app query cannot occupy the slots for parent
                # actions. A status read scans only for a game behind the child's lock.
                if method == "GetOwnSoftAppLockSeconds":
                    slot, busy_message = self._soft_app_lock_slot, "soft-app query is busy"
                else:
                    slot, busy_message = self._saved_time_slots, "saved-time service is busy"
                self._dispatch_bounded(slot, busy_message, invocation, caller_uid, sender,
                                       method, parameters.unpack())
                deferred_reply = True
            elif method == "ExportDiagnosticLogs":
                self.broker.authorize_diagnostic_export(caller_uid)
                if not self._diagnostic_export_lock.acquire(blocking=False):
                    raise Busy("a diagnostic export is already in progress")
                try:
                    _start_dbus_worker(self._export_logs_worker, invocation, caller_uid)
                except Exception:
                    self._diagnostic_export_lock.release()
                    raise
                deferred_reply = True
            elif method == "GetStartupTimings":
                self.broker.authorize_diagnostic_export(caller_uid)
                invocation.return_value(GLib.Variant("(a{st})", (dict(self._startup_times),)))
            elif method == "LogEvent":
                component, level, message = parameters.unpack()
                self.broker.authorize_log_component(caller_uid, component)
                try:
                    self.log_writer.write(component, level, message, source_uid=caller_uid,
                                          sender=sender)
                except ValueError as error:
                    raise InvalidRequest(str(error)) from error
                invocation.return_value(None)
            else:
                LOG.warning("service.007", method=method)
                invocation.return_dbus_error(
                    f"{BUS_NAME}.Error.InvalidRequest", "unknown method"
                )
            if log_call and not deferred_reply:
                LOG.info("service.008", method=method)
        except BrokerError as error:
            emit_backend_failure(error)
            LOG.warning("service.009", method=method, error_type=error_code(error))
            if isinstance(error, (BackendFailure, RollbackFailure)):
                record_exception(error)
            invocation.return_dbus_error(error.dbus_name, str(error))
        except Exception as error:
            # A racing client disconnect can end the call before UID lookup.
            if caller_uid is not None or gio_error_category(error) != "no-owner":
                emit_failure_once("broker", "unexpected", error)
            LOG.error("service.010", method=method, error_type=error_code(error))
            record_exception(error)
            invocation.return_dbus_error(f"{BUS_NAME}.Error.Failed", "service failure")

    def _export_logs_worker(self, invocation, caller_uid):
        data = None
        try:
            try:
                collect_kiosk_admission_diagnostics()
            except Exception:
                get_logger("kiosk").warning(
                    "kiosk.admission-observation", outcome="unavailable", count=0,
                    recognized_count=0, rejected_count=0, dropped_count=0)
            collect_sign_in_diagnostics(self.broker.sign_in_roles())
            try:
                collect_kiosk_diagnostics(CONFIG_PATH)
            except Exception:
                get_logger("kiosk").warning(
                    "kiosk.session-observation", source="identity", outcome="unavailable", count=0)
            try:
                collect_dependency_diagnostics()
            except Exception:
                get_logger("execution-policy").warning(
                    "execution-policy.backend-observation", source="service",
                    outcome="unavailable", count=0)
            try:
                if not self.diagnostics_only:
                    self.broker.collect_extension_diagnostics()
                else:
                    LOG.warning("service.diagnostics-only")
            except Exception:
                get_logger("extension-manager").warning(
                    "extension-manager.load-observation", outcome="unavailable")
            user_languages = self.broker.diagnostic_user_languages(caller_uid)
            data = self.log_writer.snapshot(health=self._health_snapshot(), user_languages=user_languages)
        except Exception as error:
            if isinstance(error, BrokerError):
                emit_backend_failure(error)
            else:
                emit_failure("broker", "backend")
            LOG.warning("service.011", error_type=error_code(error))
            record_exception(error)
        GLib.idle_add(bind_operation(self._export_logs_done), invocation, caller_uid, data)

    def _export_logs_done(self, invocation, caller_uid, data):
        try:
            # Recheck live roles before releasing the archive. Keep the lock
            # through delivery so queued replies cannot accumulate archives.
            self.broker.authorize_diagnostic_export(caller_uid)
            if data is None:
                invocation.return_dbus_error(
                    f"{BUS_NAME}.Error.BackendFailure", "diagnostic logs unavailable",
                )
            else:
                archive = GLib.Variant.new_from_bytes(
                    GLib.VariantType.new("ay"), GLib.Bytes.new(data), True,
                )
                invocation.return_value(GLib.Variant.new_tuple(archive))
                LOG.info("service.012", bytes=len(data))
        except BrokerError as error:
            if data is not None:
                emit_backend_failure(error)
            invocation.return_dbus_error(error.dbus_name, str(error))
        finally:
            self._diagnostic_export_lock.release()
        return GLib.SOURCE_REMOVE

    def _request_worker(self, invocation, caller_uid, sender, target_uid,
                        approver_uid, duration_seconds, allow_soft):
        try:
            result = self.broker.request_access(
                caller_uid, sender, target_uid, approver_uid, duration_seconds, allow_soft
            )
            LOG.info("service.013")
            GLib.idle_add(self._return_value, invocation, result)
        except BrokerError as error:
            emit_backend_failure(error)
            LOG.warning("service.014", error_type=error_code(error))
            if isinstance(error, (BackendFailure, RollbackFailure)):
                record_exception(error)
            GLib.idle_add(self._return_error, invocation, error.dbus_name, str(error))
        except Exception as error:
            emit_failure("broker", "unexpected")
            LOG.error("service.015", error_type=error_code(error))
            record_exception(error)
            GLib.idle_add(
                self._return_error, invocation, f"{BUS_NAME}.Error.Failed", "service failure"
            )

    def _request_own_worker(self, invocation, caller_uid, sender,
                            approver_uid, duration_seconds, allow_soft):
        try:
            result = self.broker.request_own_access(
                caller_uid, sender, approver_uid, duration_seconds, allow_soft,
            )
            LOG.info("service.016")
            GLib.idle_add(self._return_own_value, invocation, result)
        except BrokerError as error:
            emit_backend_failure(error)
            LOG.warning("service.017", error_type=error_code(error))
            if isinstance(error, (BackendFailure, RollbackFailure)):
                record_exception(error)
            GLib.idle_add(self._return_error, invocation, error.dbus_name, str(error))
        except Exception as error:
            emit_failure("broker", "unexpected")
            LOG.error("service.018", error_type=error_code(error))
            record_exception(error)
            GLib.idle_add(
                self._return_error, invocation, f"{BUS_NAME}.Error.Failed", "service failure"
            )

    def _dispatch_bounded(self, slot, busy_message, invocation, caller_uid, sender, method, args):
        if not slot.acquire(blocking=False):
            LOG.info("service.worker-busy", method=method)
            raise Busy(busy_message)
        try:
            _start_dbus_worker(self._bounded_worker, slot, invocation, caller_uid, sender, method, args)
        except BaseException:
            slot.release()
            raise

    def _bounded_worker(self, slot, invocation, caller_uid, sender, method, args):
        try:
            reply = self._bounded_reply(invocation, caller_uid, sender, method, args)
            GLib.idle_add(self._send_bounded_reply, slot, *reply)
        except BaseException:
            slot.release()
            raise

    def _send_bounded_reply(self, slot, callback, *args):
        # Retain the slot while the completed invocation waits for the main loop.
        slot.release()
        return callback(*args)

    def _bounded_reply(self, invocation, caller_uid, sender, method, args):
        try:
            value = None
            if method == "ListRunningSoftBlockedApps":
                applications = self.broker.list_running_soft_blocked_apps(caller_uid, *args)
                value = GLib.Variant("(as)", (list(applications),))
            elif method == "HasRunningSoftBlockedApps":
                running = self.broker.has_running_soft_blocked_apps(caller_uid, *args)
                value = GLib.Variant("(b)", (running,))
            elif method == "GetGrantStatus":
                status = self.broker.get_grant_status(
                    caller_uid, *args, schedule_recovery=self._schedule_grant_recovery,
                )
                value = GLib.Variant("(ttuuuuustubub)", (
                    status.revision,
                    status.evaluated_at_epoch_seconds,
                    status.daily_remaining_seconds,
                    status.grant_remaining_seconds,
                    status.total_seconds,
                    status.running_beyond_daily_seconds,
                    status.saved_seconds,
                    status.running_mode,
                    status.running_end_epoch_seconds,
                    status.estimate_seconds,
                    status.counting,
                    status.soft_app_seconds,
                    status.soft_app_open,
                ))
            elif method == "GetOwnSoftAppLockSeconds":
                end = self.broker.get_own_soft_app_lock_end(caller_uid)
                return bind_operation(self._return_soft_app_lock_seconds), invocation, end
            elif method == "RequestDeferredAccess":
                result = self.broker.request_deferred_access(caller_uid, sender, *args)
                value = GLib.Variant("(sss)", (
                    result.correlation_id, result.result_code, "",
                ))
            elif method == "PauseGrant":
                self.broker.pause_grant(caller_uid, sender, *args)
            elif method == "PauseAllowance":
                logged_out = self.broker.pause_allowance(caller_uid, sender, *args)
                value = GLib.Variant("(b)", (logged_out,))
            elif method == "UseSavedTime":
                self.broker.use_saved_time(caller_uid, sender, *args)
            LOG.info("service.008", method=method)
            return self._return_value_variant, invocation, value
        except BrokerError as error:
            emit_backend_failure(error)
            LOG.warning("service.009", method=method, error_type=error_code(error))
            if isinstance(error, (BackendFailure, RollbackFailure)):
                record_exception(error)
            return self._return_error, invocation, error.dbus_name, str(error)
        except Exception as error:
            emit_failure("broker", "unexpected")
            LOG.error("service.010", method=method, error_type=error_code(error))
            record_exception(error)
            return self._return_error, invocation, f"{BUS_NAME}.Error.Failed", "service failure"

    def _transaction_worker(self, invocation, method, caller_uid, *args):
        """Run a method that can wait for another transaction, off the main loop."""
        try:
            result = None
            if method == "SetPreferences":
                result = json.dumps(self.broker.set_preferences(caller_uid, *args))
            elif method == "SetParentControl":
                result = json.dumps(self.broker.set_parent_control(caller_uid, *args))
                plasma_panel = self._plasma_panel
                if plasma_panel is not None:
                    plasma_panel.wake()
            elif method == "RevokeOneTimeGrant":
                self.broker.revoke_one_time_grant(caller_uid, *args)
            elif method == "PrepareOwnSession":
                result = self.broker.prepare_own_session(caller_uid)
            elif method in ("EnterDesktopForService", "EnterLockedDesktop"):
                target_uid, service, session_id, started, route_binding, deadline = args
                greeter_entry = method == "EnterDesktopForService"
                sender = invocation.get_sender()

                def check_attempt():
                    # The synchronous reply also drains earlier invalidation
                    # signals through the greeter evidence filter.
                    if (time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= deadline
                            or not self.credentials.alive(sender)
                            or time.clock_gettime_ns(time.CLOCK_BOOTTIME) >= deadline):
                        raise AccessDenied("desktop entry attempt is no longer active")
                    if greeter_entry and not self._greeter_return.current(service, route_binding):
                        raise AccessDenied("greeter evidence is no longer current")

                result = self.broker.enter_desktop(
                    caller_uid, target_uid, service, session_id, started, check_attempt=check_attempt,
                    **({} if greeter_entry else {"locked_peer_pid": route_binding}),
                )
            elif method == "EnterDesktop":
                result = self.broker.enter_desktop(caller_uid, *args)
            elif method == "RecoverChildGrants":
                result = self.broker.recover_child_grants(caller_uid, *args)
            else:
                monitor = self._extension_monitor
                result = self.broker.recover_child_extension(
                    caller_uid, *args, on_recovered=monitor.recovered if monitor is not None else None)
            LOG.info("service.008", method=method)
            signature = {"SetPreferences": "(s)", "SetParentControl": "(s)",
                         "RevokeOneTimeGrant": None}.get(method, "(b)")
            value = None if signature is None else GLib.Variant(signature, (result,))
            GLib.idle_add(self._return_value_variant, invocation, value)
        except BrokerError as error:
            emit_backend_failure(error)
            LOG.warning("service.009", method=method, error_type=error_code(error))
            if isinstance(error, (BackendFailure, RollbackFailure)):
                record_exception(error)
            GLib.idle_add(self._return_error, invocation, error.dbus_name, str(error))
        except Exception as error:
            emit_failure_once("broker", "unexpected", error)
            LOG.error("service.010", method=method, error_type=error_code(error))
            record_exception(error)
            GLib.idle_add(
                self._return_error, invocation, f"{BUS_NAME}.Error.Failed", "service failure"
            )

    def _greeter_return_worker(self, invocation, method, args):
        try:
            if method == "ObserveGreeter":
                result = self._greeter_return.observe(*args)
                outcome = "observed" if result else "unconfirmed"
            else:
                result = self._greeter_return.lookup(*args, fresh=method == "VerifyFreshStart")
                outcome = "verified" if result is not None else "unconfirmed"
        except (GLib.Error, KeyError, OSError, TypeError, ValueError):
            result = None
            outcome = "unavailable"
        if method == "GetGreeterReturn":
            fields = ((result.uid, result.service, result.session_id, result.started_monotonic)
                      if result else (0, "", "", 0))
            value = GLib.Variant("(usst)", fields)
        elif method == "ObserveGreeter":
            value = GLib.Variant("(b)", (bool(result),))
        else:
            value = GLib.Variant("(b)", (result is not None,))
        LOG.info("service.greeter-return", method=method, outcome=outcome)
        GLib.idle_add(self._return_value_variant, invocation, value)

    @staticmethod
    def _return_value(invocation, result):
        invocation.return_value(GLib.Variant("(ss)", result))
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _return_own_value(invocation, result):
        invocation.return_value(GLib.Variant("(ssu)", result))
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _return_value_variant(invocation, result):
        invocation.return_value(result)
        return GLib.SOURCE_REMOVE

    def _return_soft_app_lock_seconds(self, invocation, end):
        # Use the grant's wall clock at delivery so queue delays and suspend count.
        try:
            remaining = math.ceil(end - self._now().timestamp()) if end else 0
        except BackendFailure as error:
            emit_backend_failure(error)
            LOG.warning("service.009", method="GetOwnSoftAppLockSeconds", error_type=error_code(error))
            record_exception(error)
            return self._return_error(invocation, error.dbus_name, str(error))
        invocation.return_value(GLib.Variant("(u)", (max(0, min(config.UINT32_MAX, remaining)),)))
        return GLib.SOURCE_REMOVE

    @staticmethod
    def _return_error(invocation, name, message):
        invocation.return_dbus_error(name, message)
        return GLib.SOURCE_REMOVE


def _stop_plasma_expiry():
    # Wait for the worker's final pass before taking over its usage recorder.
    # This runs after the launcher's trust wait, which can take two minutes.
    subprocess.run(
        ["/usr/bin/systemctl", "--no-ask-password", "stop", PLASMA_EXPIRY_UNIT],
        stdin=subprocess.DEVNULL, check=True, timeout=15,
    )


def _start_plasma_expiry(connection):
    try:
        if LogindSessions(connection).preparing_for_shutdown(timeout_seconds=1):
            return
    except (GLib.Error, TimeoutError, RuntimeError) as error:
        # An unavailable shutdown hint cannot cancel protection.
        record_exception(error)
    # A runtime mask can remove unit drop-ins while this broker is running.
    # Queue the handoff here, without waiting for our name to be released or
    # replacing a conflicting job such as system shutdown.
    try:
        connection.call_sync(
            SYSTEMD_NAME, SYSTEMD_PATH, SYSTEMD_MANAGER_INTERFACE, "StartUnit",
            GLib.Variant("(ss)", (PLASMA_EXPIRY_UNIT, "fail")), GLib.VariantType.new("(o)"),
            Gio.DBusCallFlags.NO_AUTO_START, 2000, None,
        )
    except GLib.Error as error:
        emit_failure_once("broker", "dependency", error)
        record_exception(error)


def main(*, diagnostics_only=False):
    if os.geteuid() != 0:
        emit_failure("broker", "startup")
        configure_console()
        LOG.critical("service.022")
        return 1
    # Both launcher and direct service entry reuse the same detection. Fresh
    # installs and upgrades return the status already handled by all frontends.
    diagnostics_only = diagnostics_only or product_reboot_required()
    log_writer = DailyLogWriter()
    configure_broker_logging(log_writer)
    log_version()
    LOG.info("service.023")
    loop = GLib.MainLoop()
    service_holder = []
    startup_failed = []

    def on_bus_acquired(_connection, _name):
        try:
            service = Service(_connection, log_writer, diagnostics_only=diagnostics_only)
            service_holder.append(service)
            service.register()
            if not diagnostics_only:
                LOG.info("service.024")
        except Exception as error:
            emit_failure_once("broker", "startup", error)
            startup_failed.append(True)
            record_exception(error)
            LOG.error("service.025")
            loop.quit()

    def on_name_lost(_connection, _name):
        emit_failure("broker", "dependency" if service_holder else "startup")
        LOG.critical("service.026")
        loop.quit()

    def on_stop():
        if not diagnostics_only and service_holder and service_holder[0]._has_plasma_policy:
            _start_plasma_expiry(service_holder[0].connection)
        loop.quit()
        return GLib.SOURCE_REMOVE

    owner_id = Gio.bus_own_name(
        Gio.BusType.SYSTEM, BUS_NAME, Gio.BusNameOwnerFlags.NONE,
        on_bus_acquired, None, on_name_lost,
    )
    for signum in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, signum, on_stop)
    try:
        loop.run()
    finally:
        LOG.info("service.027")
        if service_holder:
            service_holder[0].close()
        Gio.bus_unown_name(owner_id)
    return 1 if startup_failed else 0


if __name__ == "__main__":
    from common.oh_no_parent_control_ui.diagnostic_events import run_cli
    sys.exit(run_cli(main, failure_component="broker"))
