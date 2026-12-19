"""Launch the production Parent window with scripted, local broker outcomes."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import sys
import time

from gi.repository import Gio, GLib

from common.oh_no_parent_control_ui.grant_client import GrantStatus
from parent.oh_no_parent_control_parent.client import BUS_NAME
from parent.oh_no_parent_control_parent.main import Application
from tests.support.language_fixture import LanguageFixture
from parent.oh_no_parent_control_parent.preview_data import (
    PREVIEW_APPS,
    PREVIEW_PREFERENCES,
    PREVIEW_USERS,
)

if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") in ("policy-warning", "denied"):
    from tests.support.application_ui_diagnostics import enable_provider_diagnostics
    enable_provider_diagnostics()


class ScriptedParentBroker:
    """Deterministic component-test broker; it contains no authorization logic."""

    def __init__(self):
        self._language = LanguageFixture(self._record)
        self._mode = os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO", "normal")
        self._preferences = copy.deepcopy(PREVIEW_PREFERENCES)
        if self._mode in ('catalogue', 'rejected-rule'):
            from tests.fixtures.native_assets import ASSETS, desktop_id, executable_path
            self._preferences[1002]['apps'] = {
                desktop_id(role): {'state': {'H': 'permanent', 'S': 'conditional'}.get(role, 'allowed'),
                    'targets': [executable_path(role)],
                    'patterns': [], 'user_saved_match_rule': False}
                for role, filename, _name, _description, _match in ASSETS}
        if self._mode == "custom-limit":
            self._preferences[1001]["daily_time_limit_minutes"] = 73
        if self._mode in {"grant-only", "exact-hours", "zero-total", "saved-only",
                          "saved-revoke-fails"}:
            self._preferences[1001]["daily_time_limit_minutes"] = 0
        self._status_attempts = 0
        self._timer_started = None
        self._revoked = set()
        self._events_path = os.environ.get("ONPC_PARENT_COMPONENT_EVENTS_PATH")
        self._whats_new_seen = False

    def get_own_whats_new(self):
        from tests.support.paths import ROOT
        from tools.whats_new_catalogs import read_catalog
        # Exercise language ordering with the English source that the release
        # catalogue translates. The live draft history can change independently
        # of explicitly requested translation syncs, invalidating exact lookup.
        # Keep the German text oracle in the case and use the real translator.
        records = []
        if self._mode.startswith('whats-new'):
            entries = read_catalog(ROOT / 'po/whats-new/1.4/whats-new.pot')
            source, = (entry['msgid'] for entry in entries
                       if entry.get('msgctxt') == 'whats-new:1.4:Parent')
            records.append({'ProductVersion': '1.4', 'record_id': '1.4:Parent',
                            'Content': source})
        value = {'product_version': '1.4', 'records': records}
        for record in value['records']:
            record['auto_show'] = self._mode != 'whats-new-manual' and not self._whats_new_seen
            record['SeeMore'] = 'https://example.com/releases/' + value['product_version']
        self._record('whats-new-read', count=len(value['records']))
        return value

    def acknowledge_own_whats_new(self, version):
        self._record('whats-new-acknowledge', version=version)
        if self._mode == 'whats-new-ack-fails':
            raise RuntimeError('synthetic acknowledgement failure')
        self._whats_new_seen = True
        return self.get_own_whats_new()

    def _record(self, event, **details):
        """Expose fake-broker call order to the black-box component harness."""
        if not self._events_path:
            return
        with open(self._events_path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"event": event, **details}, sort_keys=True) + "\n")

    def list_users(self):
        self._record("list_users")
        if self._mode == 'startup-loading':
            self._wait_for_loading_release()
        if self._mode == 'startup-reboot':
            from gi.repository import Gio
            raise Gio.DBusError.new_for_dbus_error(
                'com.puffyslippers.OhNoParentControl1.Error.RebootRequired', 'private detail')
        if self._mode == "no-users":
            return []
        if self._mode in {"denied", "unavailable"}:
            raise RuntimeError("service unavailable")
        return PREVIEW_USERS

    def get_own_language(self):
        return self._language.read()

    def set_own_language(self, language):
        return self._language.save(language)

    def _wait_for_loading_release(self, suffix=""):
        # The component test must observe both disabled controls before this
        # scripted response completes. A fixed sleep races public tree reads.
        release = Path(os.environ["ONPC_PARENT_COMPONENT_LOADING_RELEASE"] + suffix)
        deadline = time.monotonic() + 60
        while not release.is_file():
            if time.monotonic() >= deadline:
                raise TimeoutError("loading fixture was not released")
            time.sleep(0.02)

    def get_policy_warnings(self, _uid):
        if self._mode == "policy-warning":
            return ["thunderbird_thunderbird.desktop"]
        return []

    def get_preferences(self, uid):
        self._record("get_preferences", uid=uid)
        if self._mode == "loading":
            self._wait_for_loading_release()
            self._record("get_preferences_ready", uid=uid)
        return copy.deepcopy(self._preferences[uid])

    def recover_child_extension(self, uid):
        return self._preferences[uid]["parent_control_enabled"]

    def list_apps(self, _uid):
        self._record("list_apps")
        if self._mode == "loading":
            self._wait_for_loading_release()
        if self._mode in ('catalogue', 'rejected-rule'):
            from tests.fixtures.native_assets import ASSETS, desktop_id, executable_path, version_pattern
            return [{'id': desktop_id(role), 'name': name, 'description': description,
                     'icon': 'applications-system', 'targets': [executable_path(role)],
                     'suggested_patterns': [version_pattern()]
                        if match == 'pattern' else []}
                    for role, filename, name, description, match in ASSETS]
        return copy.deepcopy(PREVIEW_APPS)

    def list_running_soft_blocked_apps(self, uid):
        self._record("list_running_soft_blocked_apps", uid=uid)
        if self._mode == "no-running-apps":
            return []
        return [app_id for app_id, policy in self._preferences[uid]["apps"].items()
                if policy["state"] == "conditional"]

    def get_screen_time_status(self, uid):
        self._status_attempts += 1
        self._record("get_screen_time_status", uid=uid, attempt=self._status_attempts)
        held_failure = {"status-unavailable": "BackendFailure", "status-busy": "Busy",
                        "status-recovery": "RecoveryPending"}.get(self._mode)
        if held_failure:
            if not Path(os.environ["ONPC_PARENT_COMPONENT_LOADING_RELEASE"]).is_file():
                raise Gio.DBusError.new_for_dbus_error(
                    f"{BUS_NAME}.Error.{held_failure}", "temporarily unavailable",
                )
        if self._mode == "status-retries" and self._status_attempts < 3:
            kind = "Busy" if self._status_attempts == 1 else "RecoveryPending"
            raise Gio.DBusError.new_for_dbus_error(f"{BUS_NAME}.Error.{kind}", "temporarily unavailable")
        saved_only = self._mode in {"saved-only", "saved-revoke-fails"}
        daily = 0 if saved_only or self._mode in {
            "grant-only", "daily-exhausted", "exact-hours", "zero-total",
        } else 47 * 60
        grant = saved = soft_app_seconds = 0
        mode = "none"
        # A sample dated in the future shows fixed amounts that never count down.
        evaluated = GLib.DateTime.new_local(2100, 11, 28, 21, 30, 0).to_unix() - daily - 15 * 60
        if self._mode == "daily-running":
            daily, evaluated = 155, int(time.time())
        if uid not in self._revoked:
            if saved_only:
                grant = saved = 8 * 60
                soft_app_seconds = saved
            elif self._mode == "deadline":
                grant, mode = 15 * 60, "deadline"
            elif self._mode == "status-old-broker":
                grant = 15 * 60
            elif self._mode == "soft-apps-running":
                evaluated = int(time.time())
                self._timer_started = self._timer_started or evaluated
                soft_app_seconds = max(0, self._timer_started + 12 - evaluated)
                mode = "fixed"
            elif self._mode in {"started-saved-timer", "legacy-timer"}:
                if uid == 1001:
                    evaluated = self._timer_started = self._timer_started or int(time.time())
                    grant = 15 * 60
                    mode = "fixed" if self._mode == "started-saved-timer" else "none"
            elif self._mode not in {"zero-total", "daily-only", "daily-running"}:
                mode = "fixed"
                if self._mode == "exact-hours":
                    grant = 2 * 60 * 60
                elif daily == 0 or self._mode == "mixed":
                    grant = 15 * 60
        if self._mode == "status-stale-child":
            self._wait_for_loading_release("" if uid == 1001 else ".next")
            if uid == 1001:
                grant = saved = 8 * 60
                mode = "none"
        running = grant > saved or mode != "none"
        return GrantStatus(
            1, evaluated, daily, grant, daily + grant, grant if mode == "fixed" else 0, saved, mode,
            evaluated + daily + grant if running else 0, 0, self._mode == "daily-running",
            soft_app_seconds,
        ), None

    def set_preferences(self, uid, value):
        self._record("set_preferences", uid=uid)
        if self._mode == 'rejected-rule' and any(
                pattern.startswith('/opt/onpc-test-fixtures/Rejected/')
                for policy in value['apps'].values() for pattern in policy.get('patterns', [])):
            from gi.repository import GLib
            raise GLib.Error('synthetic rejected pattern')
        if self._mode == "save-fails":
            raise RuntimeError("save rejected")
        self._preferences[uid] = copy.deepcopy(value)
        return self.get_preferences(uid)

    def set_parent_control(self, uid, enabled, daily_limit_minutes):
        self._record(
            "set_parent_control", uid=uid, enabled=enabled,
            daily_limit_minutes=daily_limit_minutes,
        )
        if self._mode == "slow-save":
            time.sleep(1)
        if self._mode == "held-save":
            self._wait_for_loading_release()
        if self._mode == "save-fails":
            raise RuntimeError("save rejected")
        self._preferences[uid]["parent_control_enabled"] = enabled
        self._preferences[uid]["daily_time_limit_minutes"] = daily_limit_minutes
        return self.get_preferences(uid)

    def revoke_one_time_grant(self, uid):
        self._record("revoke_one_time_grant", uid=uid)
        if self._mode == "saved-only":
            self._wait_for_loading_release()
        if self._mode == "saved-revoke-fails":
            raise RuntimeError("revoke rejected")
        self._revoked.add(uid)


# Every component preview uses a fake feedback transport, so UI interaction
# cannot send real email. Exercise the production encoder and retry controller.
from unittest.mock import Mock
import requests
from common.oh_no_parent_control_ui import feedback, feedback_transport

from common.oh_no_parent_control_ui.diagnostic_bundle import build_bundle


def feedback_logs(_monitors):
    if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "feedback-collecting":
        release = Path(os.environ["ONPC_FEEDBACK_COLLECTION_RELEASE"])
        deadline = time.monotonic() + 60
        while not release.is_file():
            if time.monotonic() >= deadline:
                raise TimeoutError("feedback collection fixture was not released")
            time.sleep(0.02)
    return build_bundle([])


feedback.collect_logs = feedback_logs

feedback_status = int(os.environ.get("ONPC_FEEDBACK_STATUS", "202"))
feedback_attempts = 0
feedback_retry_release = os.environ.get("ONPC_FEEDBACK_RETRY_RELEASE")
feedback_first_request = None


def feedback_post(_url, **kwargs):
    global feedback_attempts, feedback_first_request
    feedback_attempts += 1
    # A payload-free receipt lets component tests distinguish confirmation from
    # an actual request through the real encoder and submission worker.
    print("component-feedback-post", flush=True)
    part_names = [name for name, _part in kwargs["files"]]
    assert "body" in part_names
    assert "bodyHtml" in part_names
    if feedback_retry_release:
        request = (tuple(kwargs["files"]), dict(kwargs["headers"]))
        if feedback_attempts == 1:
            feedback_first_request = request
        else:
            assert feedback_attempts == 2
            assert request == feedback_first_request
            release = Path(feedback_retry_release)
            deadline = time.monotonic() + 60
            while not release.is_file():
                if time.monotonic() >= deadline:
                    raise TimeoutError("feedback retry fixture was not released")
                time.sleep(0.02)
            print("component-feedback-frozen-retry", flush=True)
    if feedback_status == 413 and feedback_attempts > 1:
        assert not any(name == "attachments" and part[0] == "oh-no-parent-control-logs.zip"
                       for name, part in kwargs["files"])
    result = requests.Response()
    result.status_code = feedback_status if feedback_attempts == 1 else 202
    result._content = json.dumps({"ok": result.status_code == 202}).encode()
    result._content_consumed = True
    return result


feedback_session = Mock()
feedback_session.__enter__ = Mock(return_value=feedback_session)
feedback_session.__exit__ = Mock(return_value=False)
feedback_session.post.side_effect = feedback_post
feedback_transport.requests.Session = lambda: feedback_session

if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "feedback-restored-blocks":
    class RestoredBlockEditor(feedback.RichTextEditor):
        """Engineering fixture: ordinary startup restore of a declared delta."""
        def __init__(self, attachment_requested, **kwargs):
            super().__init__(attachment_requested, **kwargs)
            lines = (('Heading sample', {'header': 1}),
                     ('Subheading sample', {'header': 2}),
                     ('Number sample', {'list': 'ordered'}),
                     ('Bullet sample', {'list': 'bullet'}),
                     ('Quote sample', {'blockquote': True}),
                     ('Code sample', {'code-block': 'plain'}), ('Plain sample', {}))
            self._delta = json.dumps({'ops': [op for text, attrs in lines for op in (
                {'insert': text}, {'insert': '\n', 'attributes': attrs})]})

    feedback.RichTextEditor = RestoredBlockEditor


if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "feedback-restored-link":
    class RestoredLinkEditor(feedback.RichTextEditor):
        """Engineering startup restoration; observations still use public Text."""
        def __init__(self, attachment_requested, **kwargs):
            super().__init__(attachment_requested, **kwargs)
            from tests.e2e.block_semantics import BODY
            self._delta = json.dumps({'ops': [
                {'insert': BODY[:-len('Plain sample')]},
                {'insert': 'Plain', 'attributes': {
                    'bold': True, 'italic': True, 'underline': True, 'strike': True,
                    'link': 'https://example.com/feedback'}},
                {'insert': ' sample\n'}]})

    feedback.RichTextEditor = RestoredLinkEditor


if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "feedback-attachments":
    class AttachedFeedbackDialog(feedback.FeedbackDialog):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._attachments_loaded([
                feedback_transport.Attachment.create(f"sample-{index}.txt", b"test attachment")
                for index in range(feedback_transport.MAX_ATTACHMENT_COUNT)
            ], None)

    feedback.FeedbackDialog = AttachedFeedbackDialog


if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "attachment-items":
    class AttachmentItemsDialog(feedback.FeedbackDialog):
        def _collection_done(self, data):
            result = super()._collection_done(data)
            # Match the live entry: add only after collection has cleared its
            # status, using real rows and their normal removal callbacks.
            if data is not None and not getattr(self, "_items_prepared", False):
                self._items_prepared = True
                self._attachments_loaded([
                    feedback_transport.Attachment.create("Second note.txt", b"ONPC second synthetic attachment\n"),
                    feedback_transport.Attachment.create("Synthetic note.txt", b"ONPC synthetic attachment\n"),
                ], None)
            return result

    feedback.FeedbackDialog = AttachmentItemsDialog


startup_error = None
from tests.support.update_required import install_reboot_stub
install_reboot_stub(ScriptedParentBroker()._record)
scenario = os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO")
if scenario in ("fedora-kde", "fedora-workstation"):
    from dataclasses import replace
    from types import SimpleNamespace
    from broker.oh_no_parent_control import desktops
    from common.oh_no_parent_control_ui import platform_support

    platform_support.platform = SimpleNamespace(
        freedesktop_os_release=lambda: {"ID": "fedora", "NAME": "Fedora Linux", "VERSION_ID": "44"},
        machine=lambda: "x86_64",
    )
    desktops.configured_login_manager = lambda: "plasmalogin" if scenario == "fedora-kde" else "gdm"
    desktops._running_os_id = lambda: "fedora"
    desktops.LOGIN_MANAGERS = (desktops.GDM, replace(desktops.PLASMA_LOGIN, hooks=None))
if os.environ.get("ONPC_PARENT_COMPONENT_SCENARIO") == "startup-denied":
    from gi.repository import Gio
    startup_error = Gio.DBusError.new_for_dbus_error(
        "com.puffyslippers.OhNoParentControl1.Error.AccessDenied", "private-account-detail")
application = Application(client_factory=ScriptedParentBroker, startup_error=startup_error,
                          check_startup=os.environ.get('ONPC_PARENT_COMPONENT_SCENARIO') in
                          ('startup-reboot', 'startup-loading'))
raise SystemExit(application.run([sys.argv[0]]))
