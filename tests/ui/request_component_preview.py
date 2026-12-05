"""Production request window with deterministic asynchronous broker replies."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
import time
from broker.oh_no_parent_control.grant_store import fixed_credit_fits
from tests.support.language_fixture import LanguageFixture
from broker.oh_no_parent_control.preferences import (
    default_notifications, validate_notifications, DEFAULT_TIME_GRANT_PRESETS, validate_time_grant_presets,
)

from gi.repository import Gio, GLib

from kiosk.oh_no_parent_control_kiosk.main import Application, RequestWindow, configure_logging
from kiosk.oh_no_parent_control_kiosk.selection_store import SelectionStore
from gi.repository import Gtk


USERS = ((1001, "Alex Morgan", ""), (1002, "Sam Rivera", ""))
APPROVERS = ((1000, "Taylor Morgan", ""), (1010, "Avery Quinn", ""))
if os.environ.get('ONPC_REQUEST_COMPONENT_SCENARIO') == 'installed-language':
    # Host-only identity projection for the shared installed LANG01 reader.
    USERS = ((1001, 'Jordan (Child)', ''), (1002, 'Riley (Child)', ''))
    APPROVERS = ((1000, 'Jamie (Parent)', ''), (1010, 'Casey (Parent)', ''))
    if os.environ.get('ONPC_REQUEST_COMPONENT_OVERLAY') == '1':
        USERS = ((1002, 'Riley (Child)', ''), (1001, 'Jordan (Child)', ''))
        APPROVERS = ((1010, 'Casey (Parent)', ''), (1000, 'Jamie (Parent)', ''))
REQUEST_ID = "11111111-1111-4111-8111-111111111111"
PREFERENCES = {
    uid: {"parent_control_enabled": True, "request": {
        "last_selected_duration": "1800", "last_custom_minutes": 7.5,
        "allow_soft_blocked_apps": False, "last_selected_approver_uid": 1000,
        "kiosk_muted": False, "child_muted": True,
    }} for uid, _label, _icon in USERS
}


class Reply:
    def __init__(self, value=None, error=None):
        self.value, self.error = value, error

    def unpack(self):
        if self.error:
            raise self.error
        return self.value


class Broker:
    def __init__(self):
        scenario = os.environ.get("ONPC_REQUEST_COMPONENT_SCENARIO", "normal")
        # A "-soft-apps" scenario keeps soft-app time on its grant, running or saved.
        self.soft_apps = scenario.endswith("-soft-apps")
        self.scenario = scenario.removesuffix("-soft-apps")
        self.overlay = os.environ.get("ONPC_REQUEST_COMPONENT_OVERLAY") == "1"
        self.grants = {}
        self.status_reads = 0
        self.grant_evaluated_at = int(time.time())
        self.redeem_status_read = None
        self.path = os.environ.get("ONPC_REQUEST_COMPONENT_EVENTS_PATH")
        self.pending_slow_reply = None
        self.preferences = copy.deepcopy(PREFERENCES)
        self.language = LanguageFixture(self.record)
        self.child_languages = {uid: LanguageFixture(self.record) for uid, *_ in USERS}
        self.notifications = {uid: default_notifications() for uid, *_ in USERS}
        presets = validate_time_grant_presets(json.loads(os.environ.get(
            'ONPC_PRESET_VALUES', json.dumps(list(DEFAULT_TIME_GRANT_PRESETS)))))
        for prefs in self.preferences.values():
            prefs['personal'] = {'time_grant_presets': list(presets)}
        self.preset_load_failures = int(os.environ.get('ONPC_PRESET_LOAD_FAILURES', '0'))
        self.preset_save_failures = int(os.environ.get('ONPC_PRESET_SAVE_FAILURES', '0'))
        self.whats_new_seen = set()
        self.notification_load_failures = int(os.environ.get('ONPC_NOTIFICATION_LOAD_FAILURES', '0'))
        self.notification_save_failures = int(os.environ.get('ONPC_NOTIFICATION_SAVE_FAILURES', '0'))
        if self.scenario == "estimate-unavailable":
            # This fault opens a modal report during startup. Language setup is
            # a prerequisite, not part of the footer failure scenario.
            self.language.language = "en"
            self.child_languages[1001].language = "en"
        if self.scenario != 'language-switch':
            self.child_languages[1002].language = self.child_languages[1002].language or 'en'
        if self.scenario == "expired-opening-balance":
            # The snapshot had one second left when evaluated, even though its timer has since ended.
            self.grant_evaluated_at -= 60
        if self.scenario == "two-hours-grant-only":
            self.preferences[1001]["request"]["last_selected_duration"] = "7200"
        if self.scenario in {"control-disabled", "control-disabled-single-approver"}:
            self.preferences[1001]["parent_control_enabled"] = False
        elif self.scenario == "remembered":
            self.preferences[1001]["request"].update({
                "last_selected_duration": "custom",
                "last_custom_minutes": 2.5,
                "allow_soft_blocked_apps": True,
                "last_selected_approver_uid": 1010,
                "kiosk_muted": False,
                "child_muted": True,
            })
        elif self.scenario in {"custom-too-small", "custom-too-large"}:
            self.preferences[1001]["request"].update({
                "last_selected_duration": "custom",
                "last_custom_minutes": (
                    0.09 if self.scenario == "custom-too-small" else 1440.1
                ),
            })
        elif self.scenario == "rest-of-day":
            self.preferences[1001]["request"]["last_selected_duration"] = "0"

    def record(self, event, **details):
        if self.path:
            with open(self.path, "a", encoding="utf-8") as output:
                output.write(json.dumps({"event": event, **details}, sort_keys=True) + "\n")

    def call(self, _name, _path, _interface, method, parameters, _reply_type,
             _flags, _timeout, _cancellable, callback):
        values = () if parameters is None else parameters.unpack()
        self.record("call", method=method, values=values)
        if method in ('SetOwnLanguage', 'SetChildLanguage'):
            language = self.language if method == 'SetOwnLanguage' else self.child_languages[values[0]]
            self.record('language-save-started', language=values[-1])
            deadline = time.monotonic() + 60

            def finish_save():
                if not language.released() and time.monotonic() < deadline:
                    return GLib.SOURCE_CONTINUE
                reply = (self.reply(method, values) if language.released() else
                         Reply(error=TimeoutError('language save fixture was not released')))
                callback(self, reply)
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(20, finish_save)
            return
        reply = self.reply(method, values)
        release_path = None
        if ((self.scenario in {"slow-request", "deferred-cancelled"} and method.startswith("Request"))
                or (self.scenario in {"approved-running", "approved-used-up"} and method == "PauseGrant")):
            release_path = os.environ["ONPC_REQUEST_COMPONENT_REQUEST_RELEASE"]
        elif method == "UseSavedTime":
            release_path = os.environ.get("ONPC_REQUEST_COMPONENT_REQUEST_RELEASE")
        elif method == "GetGrantStatus" and (
                self.scenario in {"normal", "expired-opening-balance", "denied-with-delayed-saved-time"}
                or (self.scenario == "approved-running" and values[0] in self.grants)):
            release_path = os.environ.get("ONPC_REQUEST_COMPONENT_LOADING_RELEASE")
        if release_path:
            if self.pending_slow_reply is not None:
                raise RuntimeError("duplicate pending request reply")
            self.pending_slow_reply = callback, reply
            release = Path(release_path)
            deadline = time.monotonic() + 60

            def finish_request():
                if release.is_file():
                    self.record("slow-reply", released=self.release_slow_reply())
                elif time.monotonic() >= deadline:
                    self.pending_slow_reply = None
                    self.record("request-release-timeout")
                    callback(self, Reply(error=TimeoutError("request fixture was not released")))
                else:
                    return GLib.SOURCE_CONTINUE
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(20, finish_request)
            return
        if self.scenario == "loading" and method == "GetPreferences":
            # Hold the response until the test has observed the public disabled
            # state. A timed delay can expire during startup/accessibility reads.
            release = Path(os.environ["ONPC_REQUEST_COMPONENT_LOADING_RELEASE"])
            deadline = time.monotonic() + 60

            def finish_loading():
                if release.is_file():
                    self.record("preferences-ready")
                    callback(self, reply)
                elif time.monotonic() >= deadline:
                    self.record("preferences-release-timeout")
                    callback(self, Reply(error=TimeoutError("loading fixture was not released")))
                else:
                    return GLib.SOURCE_CONTINUE
                return GLib.SOURCE_REMOVE

            GLib.timeout_add(20, finish_loading)
            return
        delay = 0
        if method == 'GetChildLanguageContext':
            delay = int(os.environ.get('ONPC_CHILD_LANGUAGE_DELAY_MS', '0'))
        source = GLib.timeout_add if delay else GLib.idle_add
        source(delay, lambda: (callback(self, reply), GLib.SOURCE_REMOVE)[1]) if delay else source(
            lambda: (callback(self, reply), GLib.SOURCE_REMOVE)[1],
        )

    def release_slow_reply(self):
        if self.pending_slow_reply is None:
            return False
        callback, reply = self.pending_slow_reply
        self.pending_slow_reply = None
        GLib.idle_add(lambda: (callback(self, reply), GLib.SOURCE_REMOVE)[1])
        return True

    @staticmethod
    def call_finish(reply):
        return reply

    @staticmethod
    def grant_error(kind):
        return Reply(error=Gio.DBusError.new_for_dbus_error(
            f"com.puffyslippers.OhNoParentControl1.Error.{kind}", "fixture grant error"))

    def grant_status(self, uid, requested):
        self.status_reads += 1
        if self.scenario == "approved-retry":
            results = ("Busy", "BackendFailure", "Busy", "RecoveryPending")
            if self.status_reads <= len(results):
                return self.grant_error(results[self.status_reads - 1])
        if self.scenario == "estimate-unavailable":
            return self.grant_error("BackendFailure")
        if self.scenario == "older-broker":
            return Reply(error=Gio.DBusError.new_for_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", "fixture older broker"))
        if self.status_reads == self.redeem_status_read:
            return self.grant_error("RecoveryPending")
        revision, daily, running, saved, mode = self.grant(uid)
        now = self.grant_evaluated_at
        excess = max(0, running - daily)
        beyond = excess if mode == "fixed" else 0
        if self.scenario == "approved-redeemed":
            beyond = min(beyond, 18 * 60)
        grant = excess + saved
        estimate = (daily + beyond + saved + requested
                    if requested and fixed_credit_fits(beyond + saved, requested) else 0)
        # Soft-app time covers the whole one-time grant, so Rest of the day keeps it until midnight,
        # except where it ends ten minutes into Rest of the day.
        soft_app_seconds = (excess or saved) if self.soft_apps else 0
        if self.scenario == "approved-deadline-short":
            soft_app_seconds = min(soft_app_seconds, 10 * 60)
        # Soft-app time ended while a game stayed open behind the lock.
        soft_app_open = self.scenario == "approved-game-open" and self.request_phase() != "game-closed"
        return Reply((revision, now, daily, grant, daily + grant, beyond, saved,
                      mode, now + running if running else 0, estimate, self.counting(uid),
                      soft_app_seconds, soft_app_open))

    def counting(self, uid):
        """GNOME counts the overlay's child, and a child left signed in at the station."""
        if self.scenario == "approved-retry" and not self.overlay:
            return self.request_phase() == "running"
        return (self.scenario == "approved-saved-with-running-allowance"
                or (self.overlay and uid == 1001 and self.scenario != "approved-saved"))

    def grant(self, uid):
        if uid in self.grants:
            return self.grants[uid]
        if self.scenario in {"approved-saved", "approved-saved-with-running-allowance"}:
            return ((5, 7 * 60 + 54, 0, 65 * 60 + 9, "none") if uid == 1001
                    else (6, 0, 0, 480, "none"))
        if self.scenario in {"approved-saved-no-daily", "deferred-stale"}:
            return 5, 0, 0, 480, "none"
        if self.scenario == "approved-covered":
            return 5, 720, 600, 0, "fixed"
        if self.scenario == "approved-redeemed":
            # A fresh daily sample leaves a minute of timer time above the saved credit ceiling.
            return 5, 720, 1860, 0, "fixed"
        if self.scenario in {"approved-deadline", "approved-deadline-short"}:
            now = self.grant_evaluated_at
            local = time.localtime(now + 15 * 60)
            end = int(time.mktime((local.tm_year, local.tm_mon, local.tm_mday + 1,
                                   0, 0, 0, 0, 0, -1)))
            return 5, 0, end - now, 0, "deadline"
        if self.scenario == "approved-other-deadline":
            remaining = 3600
            if time.localtime(self.grant_evaluated_at + remaining).tm_hour == 0:
                remaining += 3600
            return 5, 0, remaining, 0, "deadline"
        if self.scenario == "approved-running":
            return 5, 720, 1800, 0, "fixed"
        if self.scenario in {"approved-game-open", "approved-used-up", "pause-stale", "pause-after-lock"}:
            return 5, 0, 1080, 0, "fixed"
        if self.scenario == "approved-retry":
            return 5, 665 if self.request_phase() == "paused" else 720, 0, 0, "none"
        if self.scenario in {"redeem-lost", "denied-with-delayed-saved-time"}:
            return 5, 0, 0, 480, "none"
        if self.scenario == "expired-opening-balance":
            return 5, 0, 1, 0, "fixed"
        if self.scenario in {"two-hours-grant-only", "no-remaining-time", "deferred-cancelled"}:
            return 5, 0, 0, 0, "none"
        return (5, 47 * 60, 0, 0, "none") if uid == 1001 else (5, 0, 900, 0, "fixed")

    @staticmethod
    def request_phase():
        path = Path(os.environ["ONPC_REQUEST_COMPONENT_REQUEST_RELEASE"])
        return path.read_text() if path.is_file() else ""

    def grant_mutation(self, method, values):
        uid, *_, revision = values
        current, daily, running, saved, mode = self.grant(uid)
        if revision != current:
            return self.grant_error("Stale")
        if method == "PauseGrant":
            if self.scenario == "pause-stale":
                return self.grant_error("Stale")
            if self.scenario == "pause-after-lock":
                return self.grant_error("BackendFailure")
            self.grants[uid] = (revision + 1, daily, 0, max(0, running - daily), "none")
            return Reply(())
        if method == "UseSavedTime":
            self.grants[uid] = (revision + 1, daily, daily + saved, 0, "fixed")
            if self.scenario == "redeem-lost" and revision == 5:
                self.redeem_status_read = self.status_reads + 1
                return Reply(error=Gio.DBusError.new_for_dbus_error(
                    "org.freedesktop.DBus.Error.NoReply", "fixture lost reply"))
            return Reply(())
        _approver, requested, _soft = values[1:-1]
        if (self.scenario == "deferred-stale" or mode == "deadline"
                or (mode == "fixed" and running > daily)
                or (daily and (self.overlay or self.counting(uid)))):
            return self.grant_error("Stale")
        if not requested or not fixed_credit_fits(saved, requested):
            return self.grant_error("InvalidRequest")
        if self.scenario == "deferred-cancelled":
            return Reply((REQUEST_ID, "cancelled", ""))
        self.grants[uid] = (revision + 1, daily, 0, saved + requested, "none")
        return Reply((REQUEST_ID, "saved", ""))

    def reply(self, method, values):
        if self.scenario == 'reboot-required' and method not in (
                'ListKioskUsers', 'GetChildLanguageContext'):
            return Reply(error=Gio.DBusError.new_for_dbus_error(
                'com.puffyslippers.OhNoParentControl1.Error.RebootRequired', 'private detail'))
        if method in ('GetOwnWhatsNew', 'GetChildWhatsNew',
                      'AcknowledgeOwnWhatsNew', 'AcknowledgeChildWhatsNew'):
            from broker.oh_no_parent_control.whats_new import read_metadata, validate_metadata
            uid = USERS[0][0] if 'Own' in method else values[0]
            if method.startswith('Acknowledge'):
                self.record('whats-new-acknowledge', uid=uid, version=values[-1])
                if self.scenario == 'whats-new-ack-fails':
                    return Reply(error=RuntimeError('synthetic acknowledgement failure'))
                self.whats_new_seen.add(uid)
            records = [dict(record, auto_show=(self.scenario != 'whats-new-manual'
                                               and uid not in self.whats_new_seen))
                       for record in validate_metadata(read_metadata(
                           Path(__file__).resolve().parents[2] / 'data/whats-new-child.toml'))
                       if record['ProductVersion'] == '1.4' and self.scenario.startswith('whats-new')]
            for record in records:
                record['SeeMore'] = 'https://example.com/releases/1.4'
            self.record('whats-new-read', uid=uid, count=len(records))
            return Reply((json.dumps({'product_version': '1.4', 'records': records}),))
        if method in ('GetOwnNotifications', 'GetChildNotifications'):
            uid = USERS[0][0] if method == 'GetOwnNotifications' else values[0]
            if self.notification_load_failures:
                self.notification_load_failures -= 1
                return Reply(error=RuntimeError('notification load failed'))
            return Reply((json.dumps(self.notifications[uid]),))
        if method in ('SetOwnNotifications', 'SetChildNotifications'):
            uid = USERS[0][0] if method == 'SetOwnNotifications' else values[0]
            if self.notification_save_failures:
                self.notification_save_failures -= 1
                return Reply(error=RuntimeError('notification save failed'))
            self.notifications[uid] = validate_notifications(json.loads(values[-1]))
            self.record('notifications-committed', uid=uid, settings=self.notifications[uid])
            return Reply((json.dumps(self.notifications[uid]),))
        if method in ('GetChildLanguage', 'GetChildLanguageContext'):
            try:
                language = self.child_languages[values[0]].read()
                if method == 'GetChildLanguageContext':
                    desktop = os.environ.get(f'ONPC_CHILD_{values[0]}_DESKTOP_LANGUAGE', '')
                    return Reply((language, desktop))
                return Reply((language,))
            except RuntimeError as error:
                return Reply(error=error)
        if method == 'SetChildLanguage':
            try:
                return Reply((self.child_languages[values[0]].commit(values[1]),))
            except RuntimeError as error:
                return Reply(error=error)
        if method == "GetOwnLanguage":
            try:
                return Reply((self.language.read(),))
            except RuntimeError as error:
                return Reply(error=error)
        if method == "SetOwnLanguage":
            try:
                return Reply((self.language.commit(values[0]),))
            except RuntimeError as error:
                return Reply(error=error)
        if self.scenario.startswith("service-failure") and method.startswith("Request"):
            return Reply(error=RuntimeError("org.example.Secret /private/path"))
        if method == "GetOwnAccount":
            return Reply(USERS[0])
        if method in ("ListManagedUsers", "ListKioskUsers"):
            return Reply((() if self.scenario == "no-children" else USERS,))
        if method == "ListApprovers":
            if self.scenario == "control-disabled-single-approver":
                # Keep the baseline-reader qualification's single-parent input
                # separate from the other cases' two-parent station fixture.
                return Reply((APPROVERS[:1],))
            return Reply((() if self.scenario == "no-approvers" else APPROVERS,))
        if method == "GetPreferences":
            return Reply((json.dumps(self.preferences[values[0]]),))
        if method in ('GetOwnTimeGrantPresets', 'GetChildTimeGrantPresets'):
            uid = USERS[0][0] if method == 'GetOwnTimeGrantPresets' else values[0]
            if self.preset_load_failures:
                self.preset_load_failures -= 1
                return Reply(error=RuntimeError('preset load failed'))
            return Reply((json.dumps(self.preferences[uid]['personal']['time_grant_presets']),))
        if method in ('SetOwnTimeGrantPresets', 'SetChildTimeGrantPresets'):
            uid = USERS[0][0] if method == 'SetOwnTimeGrantPresets' else values[0]
            if self.preset_save_failures:
                self.preset_save_failures -= 1
                return Reply(error=RuntimeError('preset save failed'))
            presets = validate_time_grant_presets(json.loads(values[-1]))
            self.preferences[uid]['personal']['time_grant_presets'] = presets
            self.record('presets-committed', uid=uid, presets=presets)
            return Reply((json.dumps(presets),))
        if method == "GetTimeStatus":
            if self.scenario == "estimate-unavailable":
                return Reply(error=RuntimeError("org.example.Secret /private/path"))
            uid, additional = values
            daily = 47 * 60 if uid == 1001 else 0
            grant = 15 * 60
            if self.scenario == "two-hours-grant-only":
                daily = grant = 0
            return Reply((daily, grant, additional, max(daily, grant) + additional))
        if method == "GetGrantStatus":
            return self.grant_status(*values)
        if method == "PauseAllowance":
            uid, = values
            revision, daily, running, saved, mode = self.grant(uid)
            if not daily or mode == "deadline":
                return self.grant_error("Stale")
            if running:
                self.grants[uid] = (revision + 1, daily, 0, max(0, running - daily), "none")
            return Reply((True,))
        if method in {"RequestDeferredAccess", "PauseGrant", "UseSavedTime"}:
            return self.grant_mutation(method, values)
        if method in {"UpdateRequestPreferences", "UpdateRequestPreferencesWithUnit"}:
            uid, duration, custom, soft, approver = values[:5]
            self.preferences[uid]["request"].update({
                "last_selected_duration": duration, "last_custom_minutes": custom,
                "allow_soft_blocked_apps": soft, "last_selected_approver_uid": approver,
                "last_custom_unit": values[5] if len(values) == 6 else "minutes",
            })
            return Reply(("saved",))
        if method == "SetRequestMuted":
            uid, surface, muted = values
            self.preferences[uid]["request"][f"{surface}_muted"] = muted
            return Reply(("saved",))
        if method.startswith("Request"):
            outcome = {
                "denied": "denied",
                "denied-with-delayed-saved-time": "denied",
                "cancelled": "cancelled",
            }.get(self.scenario, "approved")
            return Reply((REQUEST_ID, outcome, 300) if method == "RequestOwnAccess"
                         else (REQUEST_ID, outcome))
        return Reply(error=RuntimeError("unexpected request-form call"))


BROKER = Broker()
class ScriptedAgentLocale:
    def prepare(self, language, desktop_language, done):
        BROKER.record('agent-language-prepared', language=language, desktop_language=desktop_language)
        GLib.idle_add(lambda: (done(None), GLib.SOURCE_REMOVE)[1])

    def close(self):
        pass


from kiosk.oh_no_parent_control_kiosk import main as request_main
request_main.KioskAgentLocale = ScriptedAgentLocale
from tests.support.update_required import install_reboot_stub
install_reboot_stub(BROKER.record)

# Exercise the real dialog/encoder without any external feedback submission.
from common.oh_no_parent_control_ui import feedback, feedback_transport
from common.oh_no_parent_control_ui.diagnostic_bundle import build_bundle
from unittest.mock import Mock

def feedback_logs():
    if BROKER.scenario == "service-failure-logs-unavailable":
        raise PermissionError("component-test diagnostic access denied")
    return build_bundle([])


feedback.collect_logs = feedback_logs

feedback_status = int(os.environ.get("ONPC_FEEDBACK_STATUS", "202"))
feedback_retry_release = os.environ.get("ONPC_FEEDBACK_RETRY_RELEASE")
feedback_retry_status = int(os.environ.get("ONPC_FEEDBACK_RETRY_STATUS", "202"))
feedback_attempts = 0

def feedback_post(_url, **kwargs):
    global feedback_attempts
    feedback_attempts += 1
    parts = dict(kwargs["files"])
    BROKER.record("feedback", subject=parts["title"][1], message=parts["body"][1],
                  attachments=[part[0] for name, part in kwargs["files"]
                               if name == "attachments"])
    status = feedback_status
    if feedback_retry_release and feedback_attempts > 1:
        assert feedback_attempts == 2
        release = Path(feedback_retry_release)
        deadline = time.monotonic() + 60
        while not release.is_file():
            if time.monotonic() >= deadline:
                raise TimeoutError("feedback retry fixture was not released")
            time.sleep(0.02)
        status = feedback_retry_status
    response = Mock(status_code=status,
                    json=Mock(return_value={"ok": status == 202}))
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock()
    return response

feedback_session = Mock(post=Mock(side_effect=feedback_post))
feedback_session.__enter__ = Mock(return_value=feedback_session)
feedback_session.__exit__ = Mock()
feedback_transport.requests.Session = lambda: feedback_session


class ComponentWindow(RequestWindow):
    def _build(self):
        super()._build()
        # Explicit test-local storage exercises the production form's persistence
        # without enabling writes to the developer's normal preview state.
        path = os.environ.get("ONPC_REQUEST_COMPONENT_SELECTIONS_PATH")
        if path:
            self._request_content._selection_store = SelectionStore(
                path, child_overlay=self._child_overlay,
            )

    def __init__(self, application, **kwargs):
        super().__init__(application, broker_connection=BROKER, **kwargs)
        # Bare Mutter has no shell to activate a windowed preview.  Exercise
        # the production request-surface state so RemoteDesktop keyboard input
        # has an active fullscreen target in both request modes.
        self.fullscreen()

    def _logout(self, *_args):
        BROKER.record("logout", overlay=self._child_overlay)
        self._stack.set_visible_child_name("request")

    def _close_overlay(self, *_args):
        BROKER.record("close_overlay", overlay=self._child_overlay)
        self._stack.set_visible_child_name("request")

    def _escape_pressed(self, *args):
        handled = super()._escape_pressed(*args)
        BROKER.record("escape", handled=handled, in_flight=self._state.in_flight)
        return handled

    def _show_result(self, title, detail):
        BROKER.record(
            "result", title=title, detail=detail, overlay=self._child_overlay,
        )
        super()._show_result(title, detail)


class ComponentApplication(Application):
    def request_countdown_refresh(self):
        BROKER.record("countdown-refresh")
        super().request_countdown_refresh()

    def _watch_preview_files(self):
        # Component checks pin one endpoint and retain in-progress fixture state.
        # Developer edits must not relaunch it or reload assets during a check.
        # Interactive development previews keep the production file watcher.
        pass


overlay = os.environ.get("ONPC_REQUEST_COMPONENT_OVERLAY") == "1"
configure_logging(preview=True, component="child" if overlay else "kiosk")
raise SystemExit(ComponentApplication(
    preview=True, child_overlay=overlay, window_factory=ComponentWindow,
).run([sys.argv[0]]))
