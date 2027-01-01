import threading
import tempfile
import unittest
import pytest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from dataclasses import replace
from datetime import datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest import mock
from zipfile import ZipFile
from zoneinfo import ZoneInfo

from common.oh_no_parent_control_ui import diagnostic_events
from common.oh_no_parent_control_ui.approval_prompt import format_requested_duration
from common.oh_no_parent_control_ui.diagnostic_report import read_report
from common.oh_no_parent_control_ui.grant_client import GrantStatus as ClientGrantStatus
from oh_no_parent_control import data_migration, grant_store
from oh_no_parent_control.app_termination import RunningAppTerminator
from oh_no_parent_control.core import (
    AccessDenied, AccountMissing, BackendFailure, Broker, Busy, DesktopInUse, GrantAccountChanged,
    SoftAppsDeadlineRunning, SoftAppsGrantRunning,
    InvalidRequest, RollbackFailure,
    NativeGrantRefused, RecoveryPending, SessionOwnerChanged, SessionReadFailure, SessionState, Stale, UserAccount,
    TRANSFER_MARGIN_SECONDS, USAGE_RECORD_SECONDS, calculate_active_extension_seconds,
    emit_backend_failure,
    seconds_until_local_midnight,
)
from oh_no_parent_control.preferences import (
    PreferencesError, default_preferences, validate_preferences, PreferenceStore, FORMAT_VERSION,
    MAX_DAILY_LIMIT_MINUTES,
)
from oh_no_parent_control.config import UINT32_MAX, validate
from oh_no_parent_control.grant_store import (
    MAX_SAVED_SECONDS, UINT64_MAX, DailyCreditEdit, FixedGrant, GrantRecord, GrantStore, GrantStoreError, PauseIntent,
    RedeemIntent, RedeemTimeState, SavedBalance, TimeSettingOwnership, remaining_seconds, running_mode,
)
from oh_no_parent_control.execution_policy import ExecutionPolicyError
from oh_no_parent_control.extension_manager import (
    ChildExtensionFailed, ChildExtensionSessionLost, ChildExtensionUnavailable,
)
from oh_no_parent_control.logs import BrokerFileHandler, DailyLogWriter


from tests.support.broker import (
    Accounts, Authorizer, Extensions, Preferences, RunningApps, TimerUsage, make_broker,
)
from tests.support.configuration import valid_config

FAILURE_SINK = "common.oh_no_parent_control_ui.diagnostic_events.emit_failure"
PRIVATE_DIAGNOSTIC_INPUT = "Private Name /home/private-child private@example.test :1.42"


@pytest.fixture
def saved_time_events(caplog, tmp_path):
    caplog.set_level("INFO")

    def check(*expected):
        selected = {
            "grant.deferred-approval", "grant.pause", "grant.redemption", "grant.recovery",
            "grant.lock", "grant.pause-overrun", "core.transaction-busy",
        }
        selected.update(event for event, _ in expected)
        writer = DailyLogWriter(tmp_path / "logs")
        handler = BrokerFileHandler(writer)
        produced = []
        for record in caplog.records:
            if not hasattr(record, "onpc_payload"):
                continue
            decoded = diagnostic_events.decode(record.onpc_payload, component="broker")
            if decoded["event"] in selected:
                produced.append((decoded["event"], decoded["fields"]))
            handler.emit(record)
        assert produced == list(expected)
        with ZipFile(BytesIO(writer.snapshot())) as archive:
            logs, _ = read_report(archive)
            retained = [row for rows in logs.values() for row in rows]
            assert [(row["event"], row["fields"]) for row in retained if row["event"] in selected] == produced
            text = "".join(archive.read(name).decode() for name in archive.namelist())
            for private in ("Private Name", "/home/private-child", "private@example.test", ":1.42"):
                assert private not in text and private not in caplog.text
        return {row["event"] for row in retained}

    return check


def local_session(session_id, uid, **changes):
    return replace(SessionState(
        path=f"/org/freedesktop/login1/session/{session_id}", session_id=session_id,
        uid=uid, remote=False, active=True, locked=False, state="active", kind="wayland",
        started_monotonic=1, idle=True,
    ), **changes)


@pytest.fixture
def saved_time_session(tmp_path):
    accounts, preferences = Accounts(), Preferences()
    preferences.values[1001].update(parent_control_enabled=True, daily_time_limit_minutes=2)
    kiosk, child = local_session("kiosk", 991), local_session("child", 1001)
    sessions = mock.Mock(spec=("resolve", "get", "for_user", "lock", "locker_session", "pin", "verify_owner"))
    sessions.resolve.return_value = child
    sessions.pin.return_value = sessions

    def sessions_for_user(uid, **_kwargs):
        session = sessions.resolve.return_value
        return (session,) if session is not None and uid in (None, session.uid) else ()

    sessions.for_user.side_effect = sessions_for_user
    usage = mock.Mock(spec=TimerUsage)
    usage.query_usage.return_value = ()
    now = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
    elapsed = 0.0

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    def clock():
        return now + timedelta(seconds=elapsed)

    def monotonic():
        return 100 + elapsed

    broker = Broker(
        lambda: validate(valid_config()), Authorizer(), accounts, preferences,
        timer_usage=usage, sessions=sessions, now=clock, monotonic=monotonic, sleep=sleep,
        grant_store=GrantStore(tmp_path),
    )
    return SimpleNamespace(broker=broker, sessions=sessions, usage=usage, accounts=accounts,
                           preferences=preferences, child=child, kiosk=kiosk,
                           grant_record=GrantRecord(child.uid, accounts.users[child.uid].username),
                           epoch=int(now.timestamp()), elapsed=lambda: elapsed,
                           clock=clock, monotonic=monotonic, sleep=sleep)


def counting(fixture, since, *, started=1, **changes):
    """GNOME has counted the child's use since monotonic second ``since``."""
    return replace(fixture.child, idle=False, idle_since_monotonic=int(since * 1_000_000),
                   started_monotonic=int(started * 1_000_000), **changes)


def daily_left(state):
    return state.broker.get_time_status(1003, 1001).daily_allowance_remaining_seconds


def grant_status(state, *, caller=1003):
    return state.broker.get_grant_status(caller, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))


# The fixture starts at monotonic second 100 with a two-minute allowance.
@pytest.mark.parametrize(("started", "idle_since", "recorded", "expected"), [
    (70, 0, (), 90),                      # The first stretch since sign-in.
    (10, 80, (), 100),                    # A later stretch since the child came back.
    (10, 80, ((-85, -25),), 40),          # Earlier stretches count too.
    (70, 0, ((-30, -10),), 90),           # GNOME recorded the stretch so far at a limit or grant change.
    (70, 0, ((-60, -20),), 60),           # Overlapping time counts once.
    (1, 0, ((-99, -40), (3600, 3700)), 21),  # A record from a corrected clock bounds nothing.
], ids=("sign-in", "came back", "earlier stretches", "recorded part", "overlap", "corrected clock"))
def test_daily_allowance_counts_the_unrecorded_part_of_the_open_stretch(
        saved_time_session, started, idle_since, recorded, expected):
    state = saved_time_session
    state.sessions.resolve.return_value = counting(state, idle_since, started=started)
    state.usage.query_usage.return_value = tuple((state.epoch + a, state.epoch + b) for a, b in recorded)
    assert daily_left(state) == expected
    state.sleep(10)
    assert daily_left(state) == expected - 10
    state.sleep(200)
    assert daily_left(state) == 0


def test_open_stretch_counts_only_since_midnight(saved_time_session):
    state = saved_time_session
    state.sessions.resolve.return_value = counting(state, 0, started=100)
    state.sleep(seconds_until_local_midnight(state.clock()) - 1)
    assert daily_left(state) == 0
    state.sleep(31)
    assert daily_left(state) == 90


def test_time_asleep_or_a_clock_change_adds_no_use(saved_time_session):
    state = saved_time_session
    state.sessions.resolve.return_value = counting(state, 0, started=70)
    state.broker._now = lambda: state.clock() + timedelta(hours=1)
    assert daily_left(state) == 90


@pytest.mark.parametrize("session", [
    {"idle": True, "idle_since_monotonic": 60_000_000},                  # Idle or locked.
    {"idle": False, "started_monotonic": 70_000_000, "state": "closing"},
    {"idle": False, "started_monotonic": 70_000_000, "kind": "tty"},
    None,
], ids=("idle", "closing", "text console", "signed out"))
def test_daily_allowance_holds_still_while_gnome_is_not_counting(saved_time_session, session):
    state = saved_time_session
    state.sessions.resolve.return_value = replace(state.child, **session) if session else None
    state.usage.query_usage.return_value = ((state.epoch - 60, state.epoch - 40),)
    assert daily_left(state) == 100
    state.sleep(30)
    assert daily_left(state) == 100
    assert grant_status(state).counting is False


def test_any_counting_desktop_spends_the_allowance_from_the_earliest_stretch(saved_time_session):
    state = saved_time_session
    sessions = (counting(state, 80), counting(state, 60, locked=True), replace(state.child, idle=True))
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: sessions
    assert daily_left(state) == 80


@pytest.mark.parametrize(("record_after", "expected", "waited"), [(0.2, 90, 0.2), (None, 120, 4)])
def test_a_stretch_that_just_ended_waits_for_its_record(saved_time_session, record_after, expected, waited):
    state = saved_time_session
    state.sessions.resolve.return_value = replace(state.child, idle=True, idle_since_monotonic=99_000_000)

    def usage(_uid, **_kwargs):
        recorded = record_after is not None and state.elapsed() >= record_after
        return ((state.epoch - 31, state.epoch - 1),) if recorded else ()

    state.usage.query_usage.side_effect = usage
    assert daily_left(state) == expected
    assert state.elapsed() == pytest.approx(waited)


@pytest.mark.parametrize("failure", ["logind", "idle state"])
def test_unreadable_activity_is_an_error_and_not_unused_time(saved_time_session, failure):
    state = saved_time_session
    if failure == "logind":
        state.sessions.for_user.side_effect = OSError
    else:
        state.sessions.resolve.return_value = replace(state.child, idle=None)
    with pytest.raises(BackendFailure):
        state.broker.get_time_status(1001, 1001)
    with pytest.raises(BackendFailure):
        grant_status(state)


def test_grant_status_reports_a_locked_desktop_that_gnome_still_counts(saved_time_session):
    state = saved_time_session
    state.sessions.resolve.return_value = counting(state, 80, active=False, locked=True, state="online")
    state.accounts.extension = (0, 0)
    for caller in (991, 1003, 1001):
        status = grant_status(state, caller=caller)
        assert (status.daily_remaining_seconds, status.counting) == (100, True)
    state.sessions.lock.assert_not_called()
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


def test_grant_status_refuses_other_children_and_a_replaced_account(saved_time_session):
    state = saved_time_session
    state.accounts.extension = (0, 0)
    with pytest.raises(AccessDenied):
        grant_status(state, caller=1002)
    state.sessions.for_user.assert_not_called()

    def replaced(uid, **_kwargs):
        state.accounts.users[uid] = replace(state.accounts.users[uid], username="replacement")
        return ()

    state.usage.query_usage.side_effect = replaced
    with pytest.raises(Busy, match="selected account changed"):
        grant_status(state)


@pytest.fixture
def allowance_pause(saved_time_session):
    state = saved_time_session
    state.accounts.extension = (0, 0)
    child = replace(state.child, service="gdm-password", desktop="gnome", idle=False,
                    started_monotonic=90_000_000)
    kiosk = replace(state.kiosk, service="gdm-password", desktop="oh-no-parent-control")
    live = {child.path: child}
    actions = []
    sessions = mock.Mock(spec=("pin", "verify_owner", "resolve", "find", "for_user", "send_session_action"))
    sessions.pin.return_value = sessions
    sessions.resolve.return_value = child
    sessions.find.side_effect = lambda path, **_kwargs: live.get(path)
    sessions.for_user.side_effect = lambda uid, **_kwargs: tuple(s for s in live.values() if s.uid == uid)

    def send(session, method):
        actions.append((method, session.path, state.elapsed()))
        if method == "Lock":
            state.sleep(0.1)
            live[session.path] = replace(session, locked=True, idle=True,
                                         idle_since_monotonic=int(state.monotonic() * 1_000_000))
        else:
            del live[session.path]

    sessions.send_session_action.side_effect = send
    state.broker._sessions = sessions
    auth = Authorizer(resolve_session=sessions.resolve)
    state.broker._authorizer = auth
    return SimpleNamespace(**{**vars(state), "sessions": sessions, "child": child, "kiosk": kiosk},
                           live=live, actions=actions, auth=auth)


@pytest.mark.parametrize("start_offset, expected_seconds", [(-10, 0.1), (-1, 5)])
def test_allowance_pause_requires_complete_usage_for_early_termination(
        allowance_pause, start_offset, expected_seconds):
    state = allowance_pause
    state.usage.query_usage.return_value = ((state.epoch + start_offset, state.epoch),)
    assert state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert state.auth.calls == []
    assert state.actions == [("Lock", state.child.path, 0),
                             ("Kill", state.child.path, pytest.approx(expected_seconds))]


@pytest.mark.parametrize("has_other_child", [False, True])
def test_kiosk_allowance_pause_authenticates_only_when_another_child_exists(allowance_pause, has_other_child):
    state = allowance_pause
    state.sessions.resolve.return_value = state.kiosk
    if not has_other_child:
        del state.accounts.users[1002]
    # The child's password prompt leaves other transactions free.
    state.auth.callback = lambda: state.broker.get_own_soft_app_lock_end(state.child.uid)
    assert state.broker.pause_allowance(state.kiosk.uid, ":1.42", state.child.uid)
    assert len(state.auth.calls) == int(has_other_child)
    if has_other_child:
        assert state.auth.calls[0][0] == "kiosk-pause"
        assert state.auth.calls[0][4] == str(state.child.uid)
    assert state.actions[1:] == [("Kill", state.child.path, pytest.approx(5))]


@pytest.mark.parametrize("caller, usage_start, expected", [
    ("child", -10, {"outcome": "signed-out", "wait": "cutoff", "end": "kill"}),
    ("kiosk", -1, {"outcome": "signed-out", "wait": "deadline", "end": "kill"}),
    ("kiosk", None, {"outcome": "not-approved", "wait": "none", "end": "none"}),
])
def test_allowance_pause_reports_how_the_desktop_ended(allowance_pause, caplog, caller, usage_start, expected):
    state = allowance_pause
    caplog.set_level("INFO")
    if caller == "kiosk":
        state.sessions.resolve.return_value = state.kiosk
    if usage_start is None:
        state.auth.outcome = "cancelled"
    else:
        state.usage.query_usage.return_value = ((state.epoch + usage_start, state.epoch),)
        del state.accounts.users[1002]
    assert state.broker.pause_allowance(getattr(state, caller).uid, ":1.42", state.child.uid) is (
        usage_start is not None)
    reports = [diagnostic_events.decode(record.onpc_payload, component="broker")["fields"]
               for record in caplog.records if getattr(record, "onpc_payload", None)
               and '"grant.allowance-pause"' in record.onpc_payload]
    assert reports == [{"surface": caller, **expected, "elapsed_ms": mock.ANY}]


def test_kiosk_cancelled_child_authentication_leaves_the_desktop_alone(allowance_pause):
    state = allowance_pause
    state.sessions.resolve.return_value = state.kiosk
    state.auth.outcome = "cancelled"
    assert not state.broker.pause_allowance(state.kiosk.uid, ":1.42", state.child.uid)
    assert state.actions == []


def test_kiosk_passwordless_allowance_pause_rechecks_account_count(allowance_pause, monkeypatch):
    state = allowance_pause
    state.sessions.resolve.return_value = state.kiosk
    list_users = state.accounts.list_users
    other = state.accounts.users.pop(1002)
    selections = iter((list_users(), (*list_users(), other)))
    monkeypatch.setattr(state.accounts, "list_users", lambda *, strict: next(selections))
    with pytest.raises(Stale, match="requires child authentication"):
        state.broker.pause_allowance(state.kiosk.uid, ":1.42", state.child.uid)
    assert state.auth.calls == [] and state.actions == []


def test_kiosk_allowance_pause_authenticates_when_the_sibling_count_is_unknown(allowance_pause, monkeypatch):
    state = allowance_pause
    state.sessions.resolve.return_value = state.kiosk
    monkeypatch.setattr(state.accounts, "list_users", mock.Mock(side_effect=OSError))
    state.auth.outcome = "cancelled"
    assert not state.broker.pause_allowance(state.kiosk.uid, ":1.42", state.child.uid)
    state.accounts.list_users.assert_called_once_with(strict=True)
    assert state.auth.calls[0][4] == str(state.child.uid)
    assert state.actions == []


def test_allowance_pause_never_signals_replacement_desktop(allowance_pause):
    state = allowance_pause

    def on_lock(original, method):
        state.actions.append(method)
        state.live[original.path] = replace(original, started_monotonic=120_000_000)

    state.sessions.send_session_action.side_effect = on_lock
    assert state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert state.actions == ["Lock"]
    assert state.live[state.child.path].started_monotonic == 120_000_000


def test_allowance_pause_skips_non_gnome_and_recognizes_closing(allowance_pause):
    state = allowance_pause
    other = local_session("other-desktop", state.child.uid, desktop="plasmawayland", service="gdm-password")
    state.live[other.path] = other
    send = state.sessions.send_session_action.side_effect

    def end_desktop(session, method):
        send(session, method)
        if method == "Kill":
            state.live[session.path] = replace(session, state="closing")

    state.sessions.send_session_action.side_effect = end_desktop
    assert state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert state.actions == [("Lock", state.child.path, 0), ("Kill", state.child.path, pytest.approx(5))]
    assert state.live[other.path] == other


@pytest.mark.parametrize("caller", ["child", "kiosk"])
@pytest.mark.parametrize("service,desktop,kind,hooks,end", [
    ("gdm-password", "ubuntu", "wayland", False, "Kill"),  # a clean exit would leave the station
    ("gdm-password", "gnome", "x11", False, None),         # X11 is never a limited desktop
    ("gdm-password", "KDE", "wayland", False, None),       # another manager's desktop
    ("login", "gnome", "wayland", False, None),            # not a login manager
    ("sddm", "KDE", "wayland", False, None),               # SDDM hooks absent
    ("sddm", "KDE", "wayland", True, "Terminate"),         # killing Plasma breaks the next sign-in
    ("sddm", "", "wayland", True, None),                   # SDDM always names its desktop
    ("plasmalogin", "KDE", "wayland", True, "Terminate"),
])
def test_allowance_pause_follows_the_login_manager_pairing(
        allowance_pause, plasma_hooks, caller, service, desktop, kind, hooks, end):
    state = allowance_pause
    if hooks:
        manager = next(manager for manager in plasma_hooks if manager.signs_in(service))
        manager.hooks.touch()
    child = replace(state.child, service=service, desktop=desktop, kind=kind)
    source = child if caller == "child" else state.kiosk
    state.sessions.resolve.return_value = source
    state.live[child.path] = child
    if end:
        assert state.broker.pause_allowance(source.uid, ":1.42", child.uid)
        assert state.actions[-1] == (end, child.path, pytest.approx(5))
    else:
        error, message = ((AccessDenied, "requires a local desktop") if caller == "child"
                          else (Stale, "no selected local desktop"))
        with pytest.raises(error, match=message):
            state.broker.pause_allowance(source.uid, ":1.42", child.uid)
        assert state.actions == []


def test_allowance_pause_accepts_gdm_graphical_login_without_desktop_name(allowance_pause):
    state = allowance_pause
    child = replace(state.child, desktop="")
    state.sessions.resolve.return_value = child
    state.live[child.path] = child
    assert state.broker.pause_allowance(child.uid, ":1.42", child.uid)
    assert state.actions[-1] == ("Kill", child.path, pytest.approx(5))


def test_allowance_pause_does_not_sign_out_an_ambiguous_unnamed_desktop(allowance_pause):
    state = allowance_pause
    unnamed = local_session("unnamed-desktop", state.child.uid, service="gdm-password")
    state.live[unnamed.path] = unnamed
    assert state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert state.actions[-1] == ("Kill", state.child.path, pytest.approx(5))
    assert state.live[unnamed.path] == unnamed


def test_allowance_pause_rechecks_unnamed_desktop_after_reading_usage(allowance_pause):
    state = allowance_pause
    child = replace(state.child, desktop="")
    state.sessions.resolve.return_value = child
    state.live[child.path] = child

    def usage(_uid, **_kwargs):
        other = local_session("new-desktop", child.uid, service="gdm-password", desktop="plasmawayland")
        if sessions_read:
            state.live[other.path] = other
        return ()

    sessions_read = False

    def admitted(*_args, **_kwargs):
        nonlocal sessions_read
        sessions_read = True
        return True

    state.usage.query_usage.side_effect = usage
    state.sessions.verify_owner.side_effect = admitted
    with pytest.raises(Stale, match="selected desktop changed"):
        state.broker.pause_allowance(child.uid, ":1.42", child.uid)
    assert state.actions == []


@pytest.mark.parametrize("caller", ["child", "kiosk"])
@pytest.mark.parametrize("idle", [False, True])
def test_pausing_daily_allowance_saves_a_running_grant_before_signing_out(allowance_pause, caller, idle):
    state = allowance_pause
    if caller == "kiosk":
        state.sessions.resolve.return_value = state.kiosk
    if idle:  # The child confirmed. GNOME may have stopped counting since.
        state.child = replace(state.child, idle=True, idle_since_monotonic=90_000_000)
        state.live[state.child.path] = state.child
        if caller == "child":
            state.sessions.resolve.return_value = state.child
    store = state.broker._grant_store
    state.accounts.extension = source = (state.epoch - 60, 660)
    seed_record(store, fixed=FixedGrant(source, sum(source)))
    send = state.sessions.send_session_action.side_effect

    def check_saved(session, method):
        assert store.load(1001, "child").saved is not None
        assert sum(state.accounts.extension) <= state.clock().timestamp()
        send(session, method)

    state.sessions.send_session_action.side_effect = check_saved
    assert state.broker.pause_allowance(getattr(state, caller).uid, ":1.42", state.child.uid)

    # Ten seconds were used at the start. The stretch keeps spending daily
    # allowance until the cutover, where the grant part is 595 - 105 seconds.
    daily = 120 if idle else 120 - 10 - TRANSFER_MARGIN_SECONDS
    saved = 600 - TRANSFER_MARGIN_SECONDS - daily
    assert store.load(1001, "child").saved == SavedBalance(saved, saved)
    assert [action[0] for action in state.actions] == ["Lock", "Kill"]
    assert state.actions[0][2] >= TRANSFER_MARGIN_SECONDS


@pytest.mark.parametrize("grant", ["saved", "adds nothing"])
def test_pausing_daily_allowance_leaves_other_grants_alone(allowance_pause, grant):
    state = allowance_pause
    store = state.broker._grant_store
    if grant == "saved":
        before = seed_record(store, saved=SavedBalance(300, 300))
    else:
        state.accounts.extension = (state.epoch - 60, 100)
        before = seed_record(store, fixed=FixedGrant(state.accounts.extension, sum(state.accounts.extension)))
    assert state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert store.load(1001, "child") == before
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    assert [action[0] for action in state.actions] == ["Lock", "Kill"]


@pytest.mark.parametrize("reason", ["rest of the day", "daily used up", "save fails", "corrupt record"])
def test_pausing_daily_allowance_refuses_before_signing_out(allowance_pause, reason):
    state = allowance_pause
    store = state.broker._grant_store
    state.accounts.extension = source = (state.epoch - 60, 660)
    seed_record(store, **({"deadline": source} if reason == "rest of the day"
                          else {"fixed": FixedGrant(source, sum(source))}))
    error = Stale
    if reason == "daily used up":
        state.usage.query_usage.return_value = ((state.epoch - 120, state.epoch),)
    elif reason == "save fails":
        state.accounts.set_extension = mock.Mock(side_effect=OSError("write failed"))
        error = BackendFailure
    elif reason == "corrupt record":
        record, = store.directory.iterdir()
        record.write_bytes(b"corrupt")
        error = BackendFailure
    with pytest.raises(error):
        state.broker.pause_allowance(state.child.uid, ":1.42", state.child.uid)
    assert state.actions == [] and state.accounts.extension == source


@pytest.mark.parametrize("caller_uid", [0, 1002, 1003])
def test_saved_time_refuses_cross_account_callers_before_target_lookup(saved_time_session, caller_uid):
    fixture = saved_time_session
    with mock.patch.object(fixture.accounts, "get_user", wraps=fixture.accounts.get_user) as lookup:
        with pytest.raises(AccessDenied):
            fixture.broker._saved_time_context(caller_uid, ":1.42", 1001)
    lookup.assert_not_called()
    fixture.sessions.resolve.assert_not_called()


@pytest.mark.parametrize(("caller_uid", "target_uid"), [(1003, 1003), (991, 991), (991, 1002)])
def test_saved_time_refuses_ineligible_or_disabled_targets(saved_time_session, caller_uid, target_uid):
    fixture = saved_time_session
    with pytest.raises(AccessDenied):
        fixture.broker._saved_time_context(caller_uid, ":1.42", target_uid)
    fixture.sessions.resolve.assert_not_called()


@pytest.mark.parametrize("changes", [None, {"uid": 1002}, {"remote": True}, {"state": "closing"},
                                     {"active": False}, {"locked": True}])
def test_saved_time_requires_the_callers_own_active_unlocked_local_session(saved_time_session, changes):
    fixture = saved_time_session
    fixture.sessions.resolve.return_value = None if changes is None else replace(fixture.child, **changes)
    with pytest.raises(AccessDenied):
        fixture.broker._saved_time_context(1001, ":1.42", 1001)
    fixture.sessions.lock.assert_not_called()
    fixture.usage.query_usage.assert_not_called()


@pytest.mark.parametrize("changes", [{"uid": 1002}, {"started_monotonic": 2}, {"remote": True},
                                     {"active": False}, {"locked": True}])
def test_saved_time_admission_requires_the_original_eligible_session(saved_time_session, changes):
    fixture = saved_time_session
    context = fixture.broker._saved_time_context(1001, ":1.42", 1001)
    fixture.sessions.resolve.return_value = replace(fixture.child, **changes)
    with pytest.raises(AccessDenied):
        fixture.broker._recheck_saved_time_context(context, fixture.grant_record)


@pytest.mark.parametrize("change", ["account", "disabled"])
def test_saved_time_admission_rechecks_the_target(saved_time_session, change):
    fixture = saved_time_session
    context = fixture.broker._saved_time_context(1001, ":1.42", 1001)
    if change == "account":
        fixture.accounts.users[1001] = replace(fixture.accounts.users[1001], username="replacement")
    else:
        fixture.preferences.values[1001]["parent_control_enabled"] = False
    with pytest.raises(AccessDenied):
        fixture.broker._recheck_saved_time_context(context, fixture.grant_record)


@pytest.mark.parametrize('approval_utc, midnight_utc', (
    ((2027, 3, 14, 9, 30), (2027, 3, 15, 7, 0)),
    ((2027, 11, 7, 8, 30), (2027, 11, 8, 8, 0)),
))
def test_default_clock_resolves_midnight_after_a_seasonal_change(approval_utc, midnight_utc):
    from datetime import timezone
    from oh_no_parent_control import core
    from builtins import open as real_open

    instant = datetime(*approval_utc, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromtimestamp(instant.timestamp(), tz)

    def localtime(path, mode):
        assert (path, mode) == ('/etc/localtime', 'rb')
        return real_open('/usr/share/zoneinfo/America/Los_Angeles', 'rb')

    # Exercise the actual Broker default shared by production_dependencies,
    # with real OS TZif rules. Freeze only the instant and OS timezone file.
    broker = Broker(lambda: None, Authorizer(), Accounts())
    with mock.patch.object(core, 'datetime', Clock), mock.patch.object(core, 'open', localtime, create=True):
        now = broker._now()
        duration = seconds_until_local_midnight(now)
    expected = datetime(*midnight_utc, tzinfo=timezone.utc).timestamp()
    assert int(now.timestamp()) + duration == expected
    assert now.utcoffset() != datetime.fromtimestamp(expected, now.tzinfo).utcoffset()


@pytest.mark.parametrize("caller", [1001, 991])
def test_extension_recovery_requires_administrator(caller):
    extensions = Extensions()
    on_recovered = mock.Mock()
    with pytest.raises(AccessDenied):
        make_broker(extensions=extensions).recover_child_extension(caller, 1001,
                                                                 on_recovered=on_recovered)
    assert extensions.calls == []
    on_recovered.assert_not_called()


@pytest.mark.parametrize("caller", [0, 1003])
def test_login_recovery_respects_saved_control_and_preserves_account_state(caller):
    preferences, extensions, accounts = Preferences(), Extensions(), Accounts()
    broker = make_broker(preferences=preferences, extensions=extensions, accounts=accounts)

    def notified(uid):
        assert broker._request_lock.locked()
        assert extensions.recoveries == [uid]

    on_recovered = mock.Mock(side_effect=notified)
    assert not broker.recover_child_extension(caller, 1001, on_recovered=on_recovered)
    assert extensions.calls == []
    on_recovered.assert_not_called()
    preferences.values[1001]["parent_control_enabled"] = True
    assert broker.recover_child_extension(caller, 1001, on_recovered=on_recovered)
    on_recovered.assert_called_once_with(1001)
    assert extensions.recoveries == [1001]
    assert accounts.events == []
    with mock.patch.object(extensions, "set_enabled", side_effect=RuntimeError("failure")) as activate:
        with pytest.raises(BackendFailure):
            broker.recover_child_extension(caller, 1001, on_recovered=on_recovered)
        activate.assert_called_once()
    on_recovered.assert_called_once_with(1001)
    assert broker.recover_child_extension(caller, 1001)  # Failure released the transaction lock.


@pytest.mark.parametrize("session_still_lost", [False, True])
def test_login_recovery_retries_once_after_session_loss(session_still_lost):
    preferences, extensions = Preferences(), Extensions()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(preferences=preferences, extensions=extensions)
    on_recovered = mock.Mock()
    outcomes = iter([True, session_still_lost])

    def activate(*_args, **_kwargs):
        assert broker._request_lock.locked()
        if next(outcomes):
            raise ChildExtensionSessionLost("session ended during logout")

    with mock.patch.object(extensions, "set_enabled", side_effect=activate) as activation:
        if session_still_lost:
            with pytest.raises(BackendFailure) as failure:
                broker.recover_child_extension(0, 1001, on_recovered=on_recovered)
            assert isinstance(failure.value.__cause__, ChildExtensionSessionLost)
            on_recovered.assert_not_called()
        else:
            assert broker.recover_child_extension(0, 1001, on_recovered=on_recovered)
            on_recovered.assert_called_once_with(1001)

    assert activation.call_args_list == [mock.call(1001, True, recover_global_switch=True)] * 2
    assert not broker._request_lock.locked()


@pytest.mark.parametrize("changed_uid", [1001, 1003])
def test_login_recovery_rechecks_roles_after_session_loss(changed_uid):
    preferences, extensions, accounts = Preferences(), Extensions(), Accounts()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(preferences=preferences, extensions=extensions, accounts=accounts)
    on_recovered = mock.Mock()

    def activate(*_args, **_kwargs):
        account = accounts.users[changed_uid]
        accounts.users[changed_uid] = replace(account, is_admin=not account.is_admin)
        raise ChildExtensionSessionLost("session ended during logout")

    with mock.patch.object(extensions, "set_enabled", side_effect=activate) as activation:
        with pytest.raises(AccessDenied):
            broker.recover_child_extension(1003, 1001, on_recovered=on_recovered)

    activation.assert_called_once_with(1001, True, recover_global_switch=True)
    on_recovered.assert_not_called()
    assert not broker._request_lock.locked()


def test_session_extension_hints_revalidate_policy_and_roles_under_transaction_lock():
    accounts, preferences = Accounts(), Preferences()
    broker = make_broker(accounts=accounts, preferences=preferences)
    action = mock.Mock()
    assert not broker.reconcile_child_extension(1001, action)
    preferences.values[1001]["parent_control_enabled"] = True
    revision = broker.extension_reconciliation_revision()
    assert not broker.extension_reconciliation_busy()
    assert broker.reconcile_child_extension(1001, lambda: None, expected_revision=revision)
    # A completed recovery between observation and locking invalidates even
    # an otherwise eligible, saved-enabled action; its try-lock is released.
    revision = broker.extension_reconciliation_revision()
    assert broker.recover_child_extension(0, 1001)
    with pytest.raises(Busy):
        broker.reconcile_child_extension(1001, action, expected_revision=revision)
    action.assert_not_called()
    with mock.patch.object(action, "side_effect", RuntimeError()):
        with pytest.raises(RuntimeError):
            broker.reconcile_child_extension(1001, action)
    assert broker.reconcile_child_extension(1001, lambda: None)
    broker._request_lock.acquire()
    try:
        with pytest.raises(Busy):
            broker.reconcile_child_extension(1001, action)
    finally:
        broker._request_lock.release()
    accounts.users[1001] = replace(accounts.users[1001], is_admin=True)
    action.reset_mock()
    assert not broker.reconcile_child_extension(1001, action)
    assert 1001 not in broker.extension_watch_uids()
    action.assert_not_called()
    assert accounts.events == []


@pytest.mark.parametrize("change", ["none", "disable", "demote-caller"])
def test_login_recovery_waits_for_monitor_and_reloads_policy(change):
    preferences, extensions, accounts = Preferences(), Extensions(), Accounts()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(preferences=preferences, extensions=extensions, accounts=accounts)
    entered, finished = threading.Event(), threading.Event()
    result, errors = [], []
    lock = broker._request_lock

    def acquire(**kwargs):
        # Require blocking admission before handing scheduling back to the
        # lock owner; otherwise a fail-fast implementation could win the race.
        assert 0 < kwargs["timeout"] <= 30
        entered.set()
        return lock.acquire(**kwargs)

    def recover():
        try:
            result.append(broker.recover_child_extension(1003, 1001))
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()

    assert broker._acquire_request_lock("extension-monitor")
    held_by_test = True
    thread = threading.Thread(target=recover)
    try:
        with mock.patch.object(broker, "_request_lock", mock.Mock(
                acquire=acquire, release=lock.release)):
            thread.start()
            assert entered.wait(2)
            assert not finished.is_set()
            assert extensions.calls == []
            # A policy change ordered before recovery must win even though
            # the login began while the old saved control was enabled.
            if change == "disable":
                preferences.values[1001]["parent_control_enabled"] = False
            elif change == "demote-caller":
                accounts.users[1003] = replace(accounts.users[1003], is_admin=False)
            broker._release_request_lock()
            held_by_test = False
            thread.join(2)
            assert not thread.is_alive()
    finally:
        if held_by_test:
            lock.release()
        if thread.ident is not None:
            thread.join(2)
    if change == "demote-caller":
        assert len(errors) == 1 and isinstance(errors[0], AccessDenied)
        assert result == []
    else:
        assert errors == []
        assert result == [change == "none"]
    assert extensions.recoveries == ([1001] if change == "none" else [])


def test_login_recovery_lock_timeout_keeps_enforcement_closed(monkeypatch):
    from oh_no_parent_control import core

    preferences, extensions = Preferences(), Extensions()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(preferences=preferences, extensions=extensions)
    monkeypatch.setattr(core, "TRANSACTION_WAIT_SECONDS", 0)
    assert broker._acquire_request_lock("extension-monitor")
    try:
        with pytest.raises(Busy):
            broker.recover_child_extension(0, 1001)
        assert broker._request_lock.locked()
        assert extensions.calls == []
    finally:
        broker._release_request_lock()
    assert broker.recover_child_extension(0, 1001)


def test_startup_confirmed_extension_failure_keeps_saved_policy_and_broker_available():
    preferences, extensions, accounts = Preferences(), Extensions(), Accounts()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)
    before = preferences.load(1001)
    with mock.patch.object(extensions, "set_enabled", side_effect=ChildExtensionFailed("failed")):
        assert broker.refresh_enabled_extensions() == ()
    assert preferences.load(1001) == before
    assert accounts.events == []


@pytest.mark.parametrize(('service', 'plasma'), (('gdm-password', False), ('sddm', True), ('plasmalogin', True)))
def test_request_station_reads_its_paired_desktop_layout_for_a_signed_out_child(plasma_hooks, service, plasma):
    for manager in plasma_hooks:
        manager.hooks.touch()
    station = local_session('station', 991, desktop='oh-no-parent-control', service=service)
    sessions = mock.Mock()
    sessions.for_user.side_effect = lambda uid, **_: (station,) if uid == 991 else ()
    reader = mock.Mock(return_value='saved layout')
    broker = Broker(make_broker()._config_loader, Authorizer(), Accounts(), sessions=sessions, monitors_reader=reader)
    assert broker.get_child_monitors_config(991, 1001) == 'saved layout'
    reader.assert_called_once_with(1001, **({'plasma': True} if plasma else {}))


def test_request_station_layout_falls_back_without_one_live_pairing(plasma_hooks):
    sddm, _plasmalogin = plasma_hooks
    sddm.hooks.touch()
    station = local_session('station', 991, desktop='oh-no-parent-control', service='sddm')
    sessions = mock.Mock()
    reader = mock.Mock()
    broker = Broker(make_broker()._config_loader, Authorizer(), Accounts(), sessions=sessions, monitors_reader=reader)
    sessions.for_user.return_value = (replace(station, state='closing'),)
    assert broker.get_child_monitors_config(991, 1001) == ''
    sessions.for_user.return_value = (
        station, local_session('other', 991, desktop='oh-no-parent-control', service='sddm'),
    )
    assert broker.get_child_monitors_config(991, 1001) == ''
    reader.assert_not_called()


class CoreTests(unittest.TestCase):
    def test_child_deadline_selects_native_fallback_and_live_grant(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        wall = int(broker._now().timestamp())
        for native, fallback, grant_remaining, expected in (
                (40, 80, 0, 40), (100, 80, 0, 100),
                (-10, 80, 0, -10), (-10, 80, 60, 60),
                (None, 80, 0, 80), (None, None, 60, 60),
                (40, 80, 60, 60), (80, 120, 40, 80),
                (80, 120, -10, 80), (None, None, 0, -100)):
            with self.subTest(native=native, fallback=fallback, grant=grant_remaining):
                accounts.extension = (wall + grant_remaining - 120, 120) if grant_remaining else (0, 0)
                deadline = broker.calculate_own_deadline(
                    1001, 0 if native is None else (wall + native) * 1_000_000,
                    0 if fallback is None else (wall + fallback) * 1_000_000)
                self.assertEqual(deadline, max(0, (100 + expected) * 1_000_000))
        # A timer that has not started counts only when the allowance lasts until it does.
        for native, start, expected in ((40, 30, 150), (40, 60, 40), (-10, 60, -10)):
            with self.subTest(native=native, start=start):
                accounts.extension = (wall + start, 120)
                deadline = broker.calculate_own_deadline(1001, (wall + native) * 1_000_000, 0)
                self.assertEqual(deadline, max(0, (100 + expected) * 1_000_000))

    def test_child_deadline_latency_consumes_the_original_interval_without_rounding(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        wall = broker._realtime()
        elapsed = [0.0]
        broker._realtime = lambda: wall + elapsed[0]
        broker._now = mock.Mock(side_effect=AssertionError("deadline read the local timezone"))
        broker._monotonic = lambda: 100 + elapsed[0]
        accounts.extension = (0, 0)

        def delayed_read(_uid):
            elapsed[0] += 2.25
            return accounts.extension

        accounts.get_extension = delayed_read
        endpoint = round(wall * 1_000_000) + 10_123_456
        self.assertEqual(broker.calculate_own_deadline(1001, endpoint, 0), 110_123_456)
        elapsed[0] += 1
        self.assertEqual(broker.calculate_own_deadline(1001, endpoint, 0), 110_123_456)

    def test_child_deadline_retries_uncertain_samples_around_one_grant_read(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        wall = broker._realtime()
        broker._realtime = mock.Mock(side_effect=[wall, wall + 0.25, wall + 2.25, wall + 2.5])
        broker._monotonic = mock.Mock(side_effect=[
            100, 100.25, 100.25, 100.25,
            102.25, 102.5, 102.5, 102.5,
        ])
        accounts.extension = (int(wall), 30)
        with (mock.patch.object(accounts, 'get_extension', wraps=accounts.get_extension) as read,
              self.assertLogs('onpc.core', level='INFO') as logs):
            self.assertEqual(broker.calculate_own_deadline(1001, 0, 0), 130_000_000)
        read.assert_called_once_with(1001)
        self.assertEqual([diagnostic_events.decode(record.onpc_payload)['fields']
                          for record in logs.records], [
            {'stage': 'before-grant', 'outcome': 'recovered'},
            {'stage': 'after-grant', 'outcome': 'recovered'},
        ])

    def test_child_deadline_refuses_other_roles_and_bad_observations_before_grant_read(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        for caller in (0, 991, 1003, 1004, 1005):
            with self.subTest(caller=caller), self.assertRaises((AccessDenied, InvalidRequest)):
                broker.calculate_own_deadline(caller, 0, 0)
        for value in (True, -1, 1.5, float('nan'), 1 << 53):
            for endpoints in ((value, 0), (0, value)):
                with self.subTest(endpoints=endpoints), self.assertRaises(InvalidRequest):
                    broker.calculate_own_deadline(1001, *endpoints)
        self.assertEqual(accounts.events, [])

    def test_child_deadline_refuses_failed_grants_and_clock_discontinuities(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        wall = broker._realtime()
        endpoint = round(wall * 1_000_000) + 30_000_000
        for grant in ((-1, 1), (1, True), (0, 1 << 32), (1 << 63, 1)):
            accounts.extension = grant
            with self.subTest(grant=grant), self.assertRaises(BackendFailure):
                broker.calculate_own_deadline(1001, endpoint, 0)
        with mock.patch.object(accounts, 'get_extension', side_effect=OSError):
            with self.assertRaises(BackendFailure):
                broker.calculate_own_deadline(1001, endpoint, 0)
        accounts.extension = (0, 0)
        for jump in (-10, 10):
            broker._realtime = mock.Mock(side_effect=[wall, wall + jump])
            with self.subTest(jump=jump), self.assertRaises(BackendFailure):
                broker.calculate_own_deadline(1001, endpoint, 0)
        broker._realtime = lambda: wall
        broker._monotonic = mock.Mock(side_effect=[100, 99])
        with self.assertRaises(BackendFailure):
            broker.calculate_own_deadline(1001, endpoint, 0)
        broker._monotonic = mock.Mock(side_effect=[100, 100.1, 100.1, 100.2, 100.2, 100.3])
        with self.assertRaisesRegex(BackendFailure, "deadline clock sample is uncertain"):
            broker.calculate_own_deadline(1001, endpoint, 0)

    def test_child_deadline_reports_clock_read_failure_without_private_details(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        broker._realtime = mock.Mock(side_effect=[broker._realtime(), OSError(PRIVATE_DIAGNOSTIC_INPUT)])
        with (mock.patch.object(accounts, 'get_extension', wraps=accounts.get_extension) as read,
              self.assertLogs('onpc.core', level='WARNING') as logs,
              self.assertRaisesRegex(BackendFailure, 'deadline clocks are unavailable')):
            broker.calculate_own_deadline(1001, 0, 0)
        read.assert_called_once_with(1001)
        self.assertEqual([diagnostic_events.decode(record.onpc_payload)['fields']
                          for record in logs.records], [{'stage': 'after-grant', 'outcome': 'unavailable'}])

    def test_time_grant_presets_child_and_kiosk_crud_is_isolated_without_policy_effects(self):
        with tempfile.TemporaryDirectory() as directory:
            accounts, authorizer = Accounts(), Authorizer()
            store = PreferenceStore(Path(directory))
            broker = make_broker(accounts=accounts, preferences=store, authorizer=authorizer)
            before = store.load(1001)
            self.assertEqual(broker.set_own_time_grant_presets(1001, [7200, 123, 6]), [6, 123, 7200])
            self.assertEqual(broker.get_child_time_grant_presets(991, 1001), [6, 123, 7200])
            broker.update_request_preferences(1001, 1001, "123", 0.1, False)
            self.assertEqual(broker.set_child_time_grant_presets(991, 1001, []), [])
            restarted = make_broker(preferences=PreferenceStore(Path(directory)))
            self.assertEqual(restarted.get_own_time_grant_presets(1001), [])
            self.assertEqual(restarted.get_child_time_grant_presets(991, 1002),
                             before["personal"]["time_grant_presets"])
            self.assertEqual(store.load(1001)["request"]["last_selected_duration"], "123")
            self.assertEqual(accounts.events, [])
            self.assertEqual(authorizer.calls, [])

    def test_time_grant_preset_deletion_during_authorization_preserves_request(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PreferenceStore(Path(directory))
            policy = default_preferences()
            policy["parent_control_enabled"] = True
            policy["daily_time_limit_minutes"] = 60
            store.save(1001, policy)
            store.update_time_grant_presets(1001, [123])
            store.update_request(1001, "123", 0.1, True)
            before = store.load(1001)
            authorizer = Authorizer(callback=lambda: broker.set_own_time_grant_presets(1001, []))
            accounts = Accounts()
            broker = make_broker(preferences=store, authorizer=authorizer, accounts=accounts)
            _correlation, result, duration = broker.request_own_access(1001, ":1.42", 1003, 123, True)
            self.assertEqual((result, duration), ("approved", 3723))
            self.assertEqual(store.load(1001), {**before, "personal": {
                **before["personal"], "time_grant_presets": []}})
            self.assertEqual(accounts.extension[1], duration)

    def test_failed_policy_commit_keeps_presets_changed_after_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            store = PreferenceStore(Path(directory))
            accounts = Accounts()
            broker = make_broker(accounts=accounts, preferences=store)
            store.update_time_grant_presets(1001, [123])
            before = store.load(1001)
            requested = store.load(1001)
            requested["daily_time_limit_minutes"] = 42
            original = accounts.set_filter
            calls = []

            def fail_commit(uid, value):
                calls.append(value)
                if len(calls) == 1:
                    broker.set_child_time_grant_presets(991, 1001, [])
                    raise RuntimeError("filter write failed")
                original(uid, value)

            accounts.set_filter = fail_commit
            with self.assertRaises(BackendFailure):
                broker.set_preferences(1003, 1001, requested)
            self.assertEqual(store.load(1001), {**before, "personal": {
                **before["personal"], "time_grant_presets": []}})
            self.assertEqual(accounts.filter, (False, ("old.App",)))

    def test_time_grant_preset_authorization_validation_and_storage_failures(self):
        store = mock.Mock()
        accounts = Accounts()
        accounts.users[0] = UserAccount(0, "root", "Root", True, True, True)
        broker = make_broker(preferences=store, accounts=accounts)
        for uid in (0, 991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_own_time_grant_presets(uid)
            with self.assertRaises(AccessDenied):
                broker.set_own_time_grant_presets(uid, [])
        for caller in (0, 1001, 1003, True):
            with self.assertRaises(AccessDenied):
                broker.get_child_time_grant_presets(caller, 1001)
            with self.assertRaises(AccessDenied):
                broker.set_child_time_grant_presets(caller, 1001, [])
        for target in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_child_time_grant_presets(991, target)
            with self.assertRaises(AccessDenied):
                broker.set_child_time_grant_presets(991, target, [])
        for uid in (True, -1, 12345):
            with self.assertRaises(InvalidRequest):
                broker.get_own_time_grant_presets(uid)
        store.load.assert_not_called()
        store.update_time_grant_presets.assert_not_called()
        with self.assertRaises(InvalidRequest):
            broker.set_own_time_grant_presets(1001, [0])
        store.update_time_grant_presets.assert_not_called()
        for error in (PreferencesError("future"), OSError("unavailable")):
            store.load.side_effect = store.update_time_grant_presets.side_effect = error
            with self.assertRaises(BackendFailure):
                broker.get_own_time_grant_presets(1001)
            with self.assertRaises(BackendFailure):
                broker.set_own_time_grant_presets(1001, [])
        broker._preferences = None
        with self.assertRaises(BackendFailure):
            broker.get_own_time_grant_presets(1001)
        with self.assertRaises(BackendFailure):
            broker.set_own_time_grant_presets(1001, [])
        self.assertEqual(accounts.events, [])

    def test_running_soft_app_list_excludes_hard_allowed_and_stopped_apps(self):
        preferences = Preferences()
        soft = preferences.values[1001]["apps"]["soft.desktop"]
        soft["patterns"] = ["/usr/bin/game-*"]
        preferences.values[1001]["apps"]["stopped.desktop"] = {
            **soft, "targets": ["/usr/bin/stopped"], "patterns": [],
        }
        preferences.values[1001]["apps"]["allowed.desktop"] = {
            **soft, "state": "allowed",
        }
        accounts, running_apps = Accounts(), mock.Mock()
        running_apps.list_running.return_value = ("soft.desktop",)
        broker = make_broker(accounts=accounts, preferences=preferences, running_apps=running_apps)
        self.assertEqual(broker.list_running_soft_blocked_apps(1003, 1001), ("soft.desktop",))
        running_apps.list_running.assert_called_once_with(1001, {
            "soft.desktop": (("/usr/bin/game",), ("/usr/bin/game-*",)),
            "stopped.desktop": (("/usr/bin/stopped",), ()),
        })
        self.assertEqual(accounts.events, [])
        running_apps.terminate.assert_not_called()
        running_apps.preflight.assert_not_called()
        for caller in (991, 1001, 1002):
            with self.assertRaises(AccessDenied):
                broker.list_running_soft_blocked_apps(caller, 1001)
        with self.assertRaises(AccessDenied):
            broker.list_running_soft_blocked_apps(1003, 1003)
        self.assertEqual(running_apps.list_running.call_count, 1)

    def test_running_soft_app_list_reports_discovery_failure_and_empty_policy(self):
        running_apps = mock.Mock()
        running_apps.list_running.side_effect = RuntimeError("discovery failed")
        broker = make_broker(running_apps=running_apps)
        with self.assertRaises(BackendFailure):
            broker.list_running_soft_blocked_apps(1003, 1001)
        self.assertEqual(broker.list_running_soft_blocked_apps(1003, 1002), ())
        self.assertEqual(running_apps.list_running.call_count, 1)

    def test_application_names_use_parent_language_with_os_fallback(self):
        preferences = Preferences()
        preferences.update_language(1003, "pt-BR")
        preferences.update_language(1001, "de")
        source = ({"id": "game.desktop", "name": "OS Game", "description": "OS description",
                   "localized_names": {"pt_br": "Jogo", "pt": "Jogo português", "de": "Spiel"},
                   "localized_descriptions": {"pt": "Descrição"}, "icon": "game", "targets": ()},
                  {"id": "other.desktop", "name": "Untranslated", "description": "Default",
                   "icon": "other", "targets": ()})
        broker = make_broker(preferences=preferences, application_catalog=lambda _user: source)
        apps = broker.list_applications(1003, 1001)
        self.assertEqual([(app["name"], app["description"]) for app in apps],
                         [("Jogo", "Descrição"), ("Untranslated", "Default")])
        self.assertEqual(source[0]["name"], "OS Game")
        for language, expected in (("pt", "Jogo português"), ("de", "Spiel"), ("", "OS Game")):
            preferences.update_language(1003, language)
            self.assertEqual(broker.list_applications(1003, 1001)[0]["name"], expected)

    def test_application_names_support_chinese_and_serbian_script_choices(self):
        preferences = Preferences()
        app = {"id": "game.desktop", "name": "Default", "description": "Default",
               "localized_names": {"zh_cn": "简体", "zh_tw": "繁體", "sr@latin": "Igra", "sr": "Игра"}}
        broker = make_broker(preferences=preferences, application_catalog=lambda _user: (app,))
        for language, expected in (("zh-Hans", "简体"), ("zh-Hant", "繁體"),
                                   ("sr-Latn", "Igra"), ("sr", "Игра"), ("fr", "Default")):
            preferences.update_language(1003, language)
            self.assertEqual(broker.list_applications(1003, 1001)[0]["name"], expected)

    def test_running_soft_apps_query_is_authorized_scoped_and_read_only(self):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["apps"]["soft.desktop"]["patterns"] = ["/usr/bin/game-*"]
        running_apps = mock.Mock()
        running_apps.has_running.return_value = True
        broker = make_broker(accounts=accounts, preferences=preferences, running_apps=running_apps)
        self.assertTrue(broker.has_running_soft_blocked_apps(1003, 1001))
        running_apps.has_running.assert_called_once_with(
            1001, ("/usr/bin/game",), ("/usr/bin/game-*",),
        )
        self.assertEqual(accounts.events, [])
        for caller in (991, 1001, 1002):
            with self.assertRaises(AccessDenied):
                broker.has_running_soft_blocked_apps(caller, 1001)
        accounts.users[1003] = replace(accounts.users[1003], is_admin=False)
        with self.assertRaises(AccessDenied):
            broker.has_running_soft_blocked_apps(1003, 1001)
        self.assertEqual(running_apps.has_running.call_count, 1)

    def test_running_soft_apps_query_skips_empty_policy_and_reports_discovery_failure(self):
        preferences = Preferences()
        running_apps = mock.Mock()
        broker = make_broker(preferences=preferences, running_apps=running_apps)
        running_apps.has_running.side_effect = RuntimeError("discovery failed")
        with self.assertRaises(BackendFailure):
            broker.has_running_soft_blocked_apps(1003, 1001)
        self.assertFalse(broker.has_running_soft_blocked_apps(1003, 1002))
        self.assertEqual(running_apps.has_running.call_count, 1)

    def test_revoke_empty_grant_still_stops_blocked_apps(self):
        accounts = Accounts()
        accounts.extension = (0, 0)
        running_apps = RunningApps(terminated=1)
        make_broker(accounts=accounts, running_apps=running_apps).revoke_one_time_grant(1003, 1001)
        self.assertEqual(accounts.extension, (0, 0))
        self.assertEqual(running_apps.calls[-1], (
            "terminate", 1001, ("/usr/bin/game", "org.example.Game"), (),
        ))
        self.assertEqual(accounts.daily_limit, 3600)

    def test_kiosk_notifications_require_kiosk_and_eligible_selected_child(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        accounts, preferences = Accounts(), PreferenceStore(Path(directory.name))
        broker = make_broker(accounts=accounts, preferences=preferences)
        settings = {'show_in_fullscreen': False, 'reminders': []}
        defaults = broker.get_child_notifications(991, 1002)
        self.assertEqual(broker.set_child_notifications(991, 1001, settings), settings)
        self.assertEqual(broker.get_own_notifications(1001), settings)
        self.assertEqual(broker.get_child_notifications(991, 1002), defaults)
        for caller in (0, 1001, 1003, True):
            with self.assertRaises(AccessDenied):
                broker.get_child_notifications(caller, 1001)
            with self.assertRaises(AccessDenied):
                broker.set_child_notifications(caller, 1001, settings)
        for target in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.set_child_notifications(991, target, settings)
        with self.assertRaises(InvalidRequest):
            broker.set_child_notifications(991, 1001, {})
        self.assertEqual(accounts.events, [])

    def test_time_until_lock_is_own_only_and_preserves_read_failure(self):
        accounts = Accounts()
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = GrantStore(Path(directory.name) / "grants")
        broker = make_broker(accounts=accounts, grant_store=store)
        for uid in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_own_soft_app_lock_end(uid)
        self.assertEqual(accounts.events, [])
        self.assertEqual(broker.get_own_soft_app_lock_end(1001), 0)
        accounts.extension = (TRACKING_SECONDS, 60)
        seed_record(store, fixed=FixedGrant(accounts.extension, sum(accounts.extension)))
        with mock.patch.object(accounts, "get_extension", side_effect=OSError("unavailable")):
            with self.assertRaises(BackendFailure):
                broker.get_own_soft_app_lock_end(1001)
        # It takes no transaction lock, and a running transaction answers Busy.
        self.assertTrue(broker._request_lock.acquire(blocking=False))
        try:
            with self.assertRaises(Busy):
                broker.get_own_soft_app_lock_end(1001)
        finally:
            broker._request_lock.release()

    def test_child_notification_api_is_own_only_persistent_and_has_no_policy_effects(self):
        accounts, authorizer = Accounts(), Authorizer()
        with tempfile.TemporaryDirectory() as directory:
            store = PreferenceStore(Path(directory))
            broker = make_broker(accounts=accounts, preferences=store, authorizer=authorizer)
            before = store.load(1001)
            settings = {"show_in_fullscreen": False, "reminders": []}
            self.assertEqual(broker.set_own_notifications(1001, settings), settings)
            restarted = make_broker(accounts=accounts, preferences=PreferenceStore(Path(directory)))
            self.assertEqual(restarted.get_own_notifications(1001), settings)
            self.assertEqual(restarted.get_own_notifications(1002),
                             before["personal"]["notifications"])
            self.assertEqual(store.load(1001), {**before, "personal": {
                **before["personal"], "notifications": settings}})
            self.assertEqual(accounts.events, [])
            self.assertEqual(authorizer.calls, [])

    def test_notification_authorization_validation_and_storage_failure_boundaries(self):
        store = mock.Mock()
        broker = make_broker(preferences=store)
        for uid in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_own_notifications(uid)
            with self.assertRaises(AccessDenied):
                broker.set_own_notifications(uid, {})
        for uid in (True, -1, 12345):
            with self.assertRaises(InvalidRequest):
                broker.get_own_notifications(uid)
        store.load.assert_not_called()
        store.update_notifications.assert_not_called()
        with self.assertRaises(InvalidRequest):
            broker.set_own_notifications(1001, {})
        store.update_notifications.assert_not_called()
        settings = {"show_in_fullscreen": True, "reminders": []}
        for error in (PreferencesError("future"), OSError("unavailable")):
            store.load.side_effect = store.update_notifications.side_effect = error
            with self.assertRaises(BackendFailure):
                broker.get_own_notifications(1001)
            with self.assertRaises(BackendFailure):
                broker.set_own_notifications(1001, settings)
        broker._preferences = None
        with self.assertRaises(BackendFailure):
            broker.get_own_notifications(1001)

    def test_kiosk_language_context_preserves_unset_preference_and_desktop_locale(self):
        accounts, preferences = Accounts(), Preferences()
        accounts.users[1001] = replace(accounts.users[1001], desktop_language='zh_CN.UTF-8')
        broker = make_broker(accounts=accounts, preferences=preferences)
        self.assertEqual(broker.get_child_language_context(991, 1001), ('', 'zh_CN.UTF-8'))
        broker.set_child_language(991, 1001, 'fr')
        self.assertEqual(broker.get_child_language_context(991, 1001), ('fr', 'zh_CN.UTF-8'))
        for caller in (0, 1001, 1003):
            with self.assertRaises(AccessDenied):
                broker.list_kiosk_users(caller)
            with self.assertRaises(AccessDenied):
                broker.get_child_language_context(caller, 1001)
        for target in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_child_language_context(991, target)
        self.assertEqual(broker.list_kiosk_users(991), broker.list_managed_users(991))
        self.assertEqual(accounts.events, [])

    def test_kiosk_language_shares_child_preference_and_preserves_policy(self):
        preferences = Preferences()
        broker = make_broker(preferences=preferences)
        before = preferences.load(1001)
        self.assertEqual(broker.get_child_language(991, 1001), '')
        self.assertEqual(broker.set_child_language(991, 1001, 'de'), 'de')
        self.assertEqual(broker.get_own_language(1001), 'de')
        self.assertEqual(broker.get_child_language(991, 1002), '')
        self.assertEqual(broker.get_own_language(991), '')
        self.assertEqual(preferences.load(1001), {**before, 'personal': {**before['personal'], 'language': 'de'}})

    def test_child_language_restricts_caller_and_target_before_storage_access(self):
        store = mock.Mock()
        broker = Broker(make_broker()._config_loader, Authorizer(), Accounts(), store)
        for caller in (0, 1001, 1003, True, -1):
            with self.assertRaises(AccessDenied):
                broker.get_child_language(caller, 1001)
            with self.assertRaises(AccessDenied):
                broker.set_child_language(caller, 1001, 'de')
        for target in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_child_language(991, target)
            with self.assertRaises(AccessDenied):
                broker.set_child_language(991, target, 'de')
        with self.assertRaises(InvalidRequest):
            broker.set_child_language(991, 1001, '../en')
        store.load.assert_not_called()
        store.update_language.assert_not_called()

    def test_child_monitors_config_is_kiosk_only_and_reports_unreadable_layout(self):
        reader = mock.Mock(return_value='<monitors version="2"/>')
        broker = Broker(make_broker()._config_loader, Authorizer(), Accounts(), monitors_reader=reader)
        for caller in (0, 1001, 1003, True):
            with self.assertRaises(AccessDenied):
                broker.get_child_monitors_config(caller, 1001)
        for target in (991, 1003, 1004, 1005):
            with self.assertRaises(AccessDenied):
                broker.get_child_monitors_config(991, target)
        reader.assert_not_called()
        self.assertEqual(broker.get_child_monitors_config(991, 1001), '<monitors version="2"/>')
        reader.assert_called_once_with(1001)
        reader.side_effect = PermissionError('foreign file')
        with self.assertRaises(BackendFailure):
            broker.get_child_monitors_config(991, 1001)

    def test_own_language_is_shared_by_uid_and_independent_of_policy(self):
        accounts, authorizer = Accounts(), Authorizer()
        with tempfile.TemporaryDirectory() as directory:
            store = PreferenceStore(Path(directory))
            broker = Broker(make_broker()._config_loader, authorizer, accounts, store)
            before = store.load(1001)
            for uid, language in ((0, "en"), (991, "de"), (1001, "fr"), (1003, "es")):
                self.assertEqual(broker.get_own_language(uid), "")
                self.assertEqual(broker.set_own_language(uid, language), language)
            restarted = Broker(broker._config_loader, authorizer, accounts,
                               PreferenceStore(Path(directory)))
            self.assertEqual(restarted.get_own_language(1001), "fr")
            self.assertEqual(restarted.get_own_language(991), "de")
            self.assertEqual(restarted.get_own_language(1003), "es")
            expected = {**before, "personal": {**before["personal"], "language": "fr"}}
            self.assertEqual(store.load(1001), expected)
            self.assertEqual(accounts.events, [])
            self.assertEqual(authorizer.calls, [])

    def test_own_language_authorizes_before_access_and_validates_before_save(self):
        store = mock.Mock()
        broker = Broker(make_broker()._config_loader, Authorizer(), Accounts(), store)
        for uid in (1004, 1005, 12345, -1, True):
            with self.subTest(uid=uid):
                with self.assertRaises(AccessDenied):
                    broker.get_own_language(uid)
                with self.assertRaises(AccessDenied):
                    broker.set_own_language(uid, "fr")
        store.load.assert_not_called()
        store.update_language.assert_not_called()
        with self.assertRaises(InvalidRequest):
            broker.set_own_language(1001, "../en")
        store.update_language.assert_not_called()
        for error in (PreferencesError("future version"), OSError("unavailable")):
            store.load.side_effect = store.update_language.side_effect = error
            with self.assertRaises(BackendFailure):
                broker.get_own_language(1001)
            with self.assertRaises(BackendFailure):
                broker.set_own_language(1001, "fr")
        unavailable = Broker(broker._config_loader, Authorizer(), Accounts())
        with self.assertRaises(BackendFailure):
            unavailable.get_own_language(1001)

    def test_policy_editor_cannot_replace_child_personal_preferences(self):
        preferences = Preferences()
        preferences.update_language(1001, "fr")
        stale = preferences.load(1001)
        stale["personal"]["language"] = "de"
        saved = make_broker(preferences=preferences).set_preferences(1003, 1001, stale)
        self.assertEqual(saved["personal"]["language"], "fr")

    def test_language_change_during_authorization_does_not_invalidate_approval(self):
        preferences = Preferences()
        preferences.values[1001]["parent_control_enabled"] = True
        broker = None

        def change_language():
            broker.set_own_language(1001, "fr")

        broker = make_broker(Authorizer(callback=change_language), preferences=preferences)
        _correlation, result, _duration = broker.request_own_access(1001, ":1.42", 1003, 300, True)
        self.assertEqual(result, "approved")
        self.assertEqual(broker.get_own_language(1001), "fr")

    def test_failed_policy_commit_keeps_language_changed_after_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            preferences = PreferenceStore(Path(directory))
            accounts = Accounts()
            broker = make_broker(accounts=accounts, preferences=preferences)
            before = preferences.load(1001)
            requested = preferences.load(1001)
            requested["daily_time_limit_minutes"] = 42
            original = accounts.set_filter
            calls = []

            def fail_commit(uid, value):
                calls.append(value)
                if len(calls) == 1:
                    broker.set_own_language(1001, "fr")
                    raise RuntimeError("filter write failed")
                original(uid, value)

            accounts.set_filter = fail_commit
            with self.assertRaises(BackendFailure):
                broker.set_preferences(1003, 1001, requested)
            self.assertEqual(preferences.load(1001),
                             {**before, "personal": {**before["personal"], "language": "fr"}})

    def test_extension_diagnostic_collection_targets_only_eligible_children(self):
        extensions = mock.Mock()
        broker = make_broker(extensions=extensions)
        observed = []
        extensions.collect_diagnostics.side_effect = lambda uids, **_kwargs: observed.extend(uids)
        with mock.patch("oh_no_parent_control.dependency_diagnostics.collect_gnome_shell_diagnostics"):
            broker.collect_extension_diagnostics()
        self.assertEqual(set(observed), {user.uid for user in broker.list_managed_users(1003)})
        extensions.set_enabled.assert_not_called()
        self.assertEqual(set(extensions.collect_diagnostics.call_args.kwargs["saved_states"]), set(observed))

    def test_management_revalidates_administrator_locality_before_read_or_write(self):
        accounts, preferences = Accounts(), Preferences()
        broker = make_broker(accounts=accounts, preferences=preferences)
        self.assertTrue(broker.list_managed_users(1003))
        accounts.users[1003] = UserAccount(1003, 'admin', 'Admin', True, False, False)
        accounts.events.clear()
        before = dict(preferences.values)
        with self.assertRaises(AccessDenied):
            broker.list_managed_users(1003)
        with self.assertRaises(AccessDenied):
            broker.set_parent_control(1003, 1001, True, 60)
        self.assertEqual(accounts.events, [])
        self.assertEqual(preferences.values, before)
        self.assertTrue(broker.list_managed_users(0))

    def test_startup_reasserts_only_preference_enabled_managed_children(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        preferences.values[1001]["parent_control_enabled"] = True
        preferences.values[1003] = default_preferences()
        preferences.values[1003]["parent_control_enabled"] = True
        broker = make_broker(
            accounts=accounts, preferences=preferences, extensions=extensions,
        )

        refreshed = broker.refresh_enabled_extensions()

        self.assertEqual(refreshed, (1001,))
        self.assertEqual(extensions.calls, [(1001, True)])
        self.assertEqual(extensions.recoveries, [1001])

    def test_startup_extension_refresh_reports_activation_failure(self):
        class FailingExtensions(Extensions):
            def set_enabled(self, uid, enabled, *, recover_global_switch=False):
                raise RuntimeError("activation failed")

        preferences = Preferences()
        preferences.values[1001]["parent_control_enabled"] = True

        with self.assertRaisesRegex(
            BackendFailure, "could not refresh the child extension"):
            make_broker(
                preferences=preferences, extensions=FailingExtensions(),
            ).refresh_enabled_extensions()

    def test_unavailable_child_activation_preserves_policy_requests_and_startup_retry(self):
        class UnavailableExtensions(Extensions):
            unavailable = True

            def set_enabled(self, uid, enabled, *, recover_global_switch=False):
                super().set_enabled(uid, enabled, recover_global_switch=recover_global_switch)
                if uid == 1001 and self.unavailable:
                    raise ChildExtensionUnavailable("child home is unavailable") from RuntimeError(
                        "/home/private-child private@example.test")

        accounts, preferences, extensions = Accounts(), Preferences(), UnavailableExtensions()
        for uid in (1001, 1002):
            value = preferences.load(uid)
            preferences.save(uid, {**value, "parent_control_enabled": True})
        saved = {uid: preferences.load(uid) for uid in (1001, 1002)}
        live = (accounts.filter, accounts.limit_type, accounts.daily_limit,
                accounts.daily_schedule, accounts.extension)
        broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)

        with self.assertLogs("onpc", "ERROR") as logs:
            self.assertEqual(broker.refresh_enabled_extensions(), (1002,))
        self.assertTrue(any("extension refresh outcome=failed" in line for line in logs.output))
        self.assertTrue(any("error_type=RuntimeError" in line for line in logs.output))
        self.assertNotIn("private-child", "\n".join(logs.output))
        self.assertNotIn("private@example.test", "\n".join(logs.output))
        self.assertEqual({uid: preferences.load(uid) for uid in saved}, saved)
        self.assertEqual((accounts.filter, accounts.limit_type, accounts.daily_limit,
                          accounts.daily_schedule, accounts.extension), live)
        self.assertEqual(accounts.events, [])
        self.assertIn(1001, {user.uid for user in broker.list_managed_users(991)})

        # Integration-dependent writes still refuse before changing policy.
        with self.assertRaises(BackendFailure):
            broker.set_parent_control(1003, 1001, False, 60)
        self.assertEqual(preferences.load(1001), saved[1001])
        self.assertEqual((accounts.filter, accounts.limit_type, accounts.daily_limit,
                          accounts.daily_schedule, accounts.extension), live)

        # Activation unavailability cannot veto requests with usable authoritative backends.
        for uid in (1002, 1001):
            _correlation, outcome, duration = broker.request_own_access(
                uid, ":1.42", 1003, 300, True)
            self.assertEqual(outcome, "approved")
            self.assertGreaterEqual(duration, 300)
        calls = list(extensions.calls)
        extensions.unavailable = False
        restarted = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)
        self.assertEqual(restarted.refresh_enabled_extensions(), (1001, 1002))
        self.assertEqual(extensions.calls[len(calls):], [(1001, True), (1002, True)])
        self.assertEqual(preferences.load(1001), saved[1001])

    def test_first_enablement_requests_transactional_switch_recovery(self):
        extensions = Extensions()
        make_broker(extensions=extensions).set_parent_control(1003, 1001, True, 60)
        self.assertEqual(extensions.calls, [(1001, True)])
        self.assertEqual(extensions.recoveries, [1001])

    def test_application_catalog_is_scoped_to_the_selected_managed_user(self):
        observed = []
        broker = make_broker(application_catalog=lambda user: observed.append(user) or ({
            "id": "lunarclient.desktop", "name": "Lunar Client",
            "description": "Minecraft client", "icon": "",
            "targets": ("/home/child/Applications/LunarClient.AppImage",),
        },))

        applications = broker.list_applications(1003, 1001)

        self.assertEqual(observed[0].uid, 1001)
        self.assertEqual(applications[0]["targets"],
                         ("/home/child/Applications/LunarClient.AppImage",))

    def test_application_catalog_requires_administrator_access(self):
        broker = make_broker(application_catalog=lambda _user: ())

        with self.assertRaises(AccessDenied):
            broker.list_applications(1002, 1001)

    def test_requested_duration_is_human_readable_for_polkit(self):
        self.assertEqual(format_requested_duration(3 * 60 * 60 + 2 * 60), "3 hours, 2 minutes")
        self.assertEqual(format_requested_duration(60), "1 minute")
        self.assertEqual(format_requested_duration(6), "6 seconds")
        self.assertEqual(format_requested_duration(0), "Rest of the day")

    def test_authorization_label_is_data_not_polkit_message_syntax(self):
        accounts, authorizer = Accounts(), Authorizer("denied")
        accounts.users[1001] = UserAccount(
            1001, "child", "Zoë <&> $(approver-user)", False, False, True)
        broker = make_broker(accounts=accounts, authorizer=authorizer)
        broker.request_access(991, ":1.42", 1001, 1003, 0, False)
        call = authorizer.calls[0]
        self.assertEqual(call[3:5], ("Zoë <&> $(approver-user)", "admin"))
        self.assertEqual(call[5], "Grant access to $(target-account)\nfor Rest of the day\n\n"
                                  "✗ Soft-blocked not allowed\n\nStart the approved time now.")

    def test_remaining_time_formula_uses_later_backend_expiry_then_adds_grant(self):
        self.assertEqual(calculate_active_extension_seconds(31 * 60, 10 * 60, 5 * 60),
                         36 * 60)
        self.assertEqual(calculate_active_extension_seconds(10 * 60, 31 * 60, 5 * 60),
                         36 * 60)

    def test_time_status_reports_formula_operands_and_calculated_extension(self):
        now = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
        start_of_day = datetime(2026, 8, 30, tzinfo=now.tzinfo)
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True
        preferences.values[1001]["daily_time_limit_minutes"] = 32
        accounts.extension = (int(now.timestamp()), 10 * 60)
        timer_usage = TimerUsage((
            (int(start_of_day.timestamp()) - 60, int(start_of_day.timestamp()) + 30),
            (int(start_of_day.timestamp()) + 60, int(start_of_day.timestamp()) + 90),
        ))

        status = make_broker(
            accounts=accounts, preferences=preferences, timer_usage=timer_usage,
        ).get_time_status(1003, 1001, 5 * 60)

        self.assertEqual(status.daily_allowance_remaining_seconds, 31 * 60)
        self.assertEqual(status.one_time_grant_remaining_seconds, 10 * 60)
        self.assertEqual(status.additional_one_time_grant_seconds, 5 * 60)
        self.assertEqual(status.calculated_active_extension_seconds, 36 * 60)

    def test_time_status_rechecks_parent_role_before_reading_child_usage_or_grant(self):
        accounts = Accounts()
        timer_usage = mock.Mock()
        timer_usage.query_usage.return_value = ()
        broker = make_broker(accounts=accounts, preferences=Preferences(),
                             timer_usage=timer_usage)
        broker.get_time_status(1003, 1001)
        timer_usage.query_usage.assert_called_once_with(1001, timeout_seconds=None)
        self.assertEqual(accounts.events, [("get_extension", 1001)])

        for is_admin, is_local in ((False, True), (True, False)):
            with self.subTest(is_admin=is_admin, is_local=is_local):
                accounts.users[1003] = UserAccount(
                    1003, "admin", "Admin", is_admin, False, is_local,
                )
                accounts.events.clear()
                timer_usage.reset_mock()

                with self.assertRaises(AccessDenied):
                    broker.get_time_status(1003, 1001)

                timer_usage.query_usage.assert_not_called()
                self.assertEqual(accounts.events, [])

    def test_child_remaining_time_uses_backend_grant_not_a_cached_claim(self):
        now = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
        accounts = Accounts()
        accounts.extension = (int(now.timestamp()) - 60, 10 * 60)
        broker = make_broker(accounts=accounts)

        self.assertEqual(broker.calculate_own_remaining_time(1001, 2 * 60), 9 * 60)
        accounts.extension = (0, 0)
        self.assertEqual(broker.calculate_own_remaining_time(1001, 2 * 60), 2 * 60)

    def test_admin_cannot_use_child_owned_remaining_time_endpoint(self):
        with self.assertRaises(AccessDenied):
            make_broker().calculate_own_remaining_time(1003, 0)

    def test_list_exposes_only_local_standard_accounts(self):
        users = make_broker().list_managed_users(991)
        self.assertEqual([(user.uid, user.label) for user in users], [
            (1001, "Child"), (1002, "Other"),
        ])

    def test_live_session_runtime_caps_are_cleared_only_for_managed_children(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)

        self.assertEqual(broker.clear_live_session_runtime_caps(), (1001, 1002))
        self.assertEqual(
            [event for event in accounts.events if event[0] == "clear-runtime-max"],
            [("clear-runtime-max", 1001), ("clear-runtime-max", 1002)],
        )

    def test_list_approvers_exposes_only_local_interactive_administrators(self):
        accounts = Accounts()
        accounts.users[1004] = UserAccount(
            1004, "system-admin", "System Admin", True, True, True,
        )
        accounts.users[1005] = UserAccount(
            1005, "remote-admin", "Remote Admin", True, False, False,
        )
        accounts.users[1006] = UserAccount(
            1006, "locked-admin", "Locked Admin", True, False, True, True,
        )
        accounts.users[1007] = UserAccount(
            1007, "noninteractive-admin", "Admin", True, False, True, is_interactive=False,
        )
        users = make_broker(accounts=accounts).list_approvers(991)
        self.assertEqual([(user.uid, user.label) for user in users], [(1003, "Admin")])

    def test_managed_child_can_list_approvers_for_its_own_request(self):
        users = make_broker().list_approvers(1001)
        self.assertEqual([(user.uid, user.label) for user in users], [(1003, "Admin")])

    def test_wrong_caller_denied(self):
        with self.assertRaises(AccessDenied):
            make_broker().list_managed_users(1001)

    def test_component_log_access_matches_caller_role(self):
        broker = make_broker()
        for caller_uid, component in (
            (1003, "parent"), (991, "kiosk"), (1001, "child"),
        ):
            with self.subTest(caller_uid=caller_uid, component=component):
                broker.authorize_log_component(caller_uid, component)
        for caller_uid, component in (
            (1001, "parent"), (1003, "child"), (991, "child"),
            (1003, "broker"), (1001, "unknown"),
        ):
            with self.subTest(caller_uid=caller_uid, component=component):
                with self.assertRaises(AccessDenied):
                    broker.authorize_log_component(caller_uid, component)

    def test_preferences_are_scoped_by_role(self):
        broker = make_broker()
        self.assertEqual(broker.get_preferences(1001, 1001)["version"], FORMAT_VERSION)
        self.assertEqual(broker.get_preferences(991, 1001)["version"], FORMAT_VERSION)
        self.assertEqual(broker.get_preferences(1003, 1001)["version"], FORMAT_VERSION)
        with self.assertRaises(AccessDenied):
            broker.get_preferences(1002, 1001)

    def test_only_admin_can_save_policy_or_toggle_extension(self):
        preferences, extensions = Preferences(), Extensions()
        broker = make_broker(preferences=preferences, extensions=extensions)
        value = preferences.load(1001)
        with self.assertRaises(AccessDenied):
            broker.set_preferences(1001, 1001, value)
        with self.assertRaises(AccessDenied):
            broker.set_parent_control(1001, 1001, True, 60)
        saved = broker.set_parent_control(1003, 1001, True, 60)
        self.assertTrue(saved["parent_control_enabled"])
        self.assertEqual(saved["daily_time_limit_minutes"], 60)
        self.assertEqual(extensions.calls, [(1001, True)])

    def test_malformed_submitted_policy_fields_are_quiet_invalid_requests(self):
        accounts, preferences = Accounts(), Preferences()
        broker = make_broker(accounts=accounts, preferences=preferences)
        current = preferences.load(1001)
        for field, value, message in (
                ("state", [], "invalid application state"),
                ("targets", ["/private/../canary"], "invalid application target"),
                ("last_custom_minutes", 10 ** 400, "invalid custom duration")):
            with self.subTest(field=field), mock.patch(FAILURE_SINK) as failure:
                submitted = preferences.load(1001)
                settings = (next(iter(submitted["apps"].values())) if field != "last_custom_minutes"
                            else submitted["request"])
                settings[field] = value
                with self.assertRaises(InvalidRequest) as raised:
                    broker.set_preferences(1003, 1001, submitted)
                self.assertEqual(str(raised.exception), message)
                emit_backend_failure(raised.exception)
                failure.assert_not_called()
        self.assertEqual(preferences.load(1001), current)
        self.assertEqual(accounts.events, [])

    def test_enabling_parent_control_initializes_exhausted_account(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        accounts.limit_type = 0
        accounts.daily_limit = 7200

        make_broker(
            accounts=accounts, preferences=preferences, extensions=extensions,
        ).set_parent_control(1003, 1001, True, 120)

        self.assertEqual(accounts.limit_type, 2)
        self.assertEqual(accounts.daily_limit, 7200)
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        self.assertEqual(accounts.extension, (0, 0))

    def test_disabling_daily_limit_removes_only_time_restrictions(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        preferences.values[1001]["parent_control_enabled"] = True

        saved = make_broker(
            accounts=accounts, preferences=preferences, extensions=extensions,
        ).set_parent_control(1003, 1001, False, 90)

        self.assertFalse(saved["parent_control_enabled"])
        self.assertEqual(saved["daily_time_limit_minutes"], 90)
        self.assertEqual(accounts.limit_type, 0)
        self.assertEqual(accounts.daily_limit, 0)
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        self.assertEqual(accounts.extension, (0, 0))
        self.assertEqual(extensions.calls, [(1001, False)])

    @mock.patch("oh_no_parent_control.core.configured_login_manager", return_value="gdm")
    def test_turning_limits_on_resets_only_a_gated_saved_desktop(self, _configured_manager):
        gated = {"Session": "plasma", "XSession": "xfce", "SessionType": "x11"}
        for saved, expected in (
                (gated, {"Session": "", "XSession": "", "SessionType": "wayland"}),
                ({"Session": "ubuntu", "XSession": "gnome", "SessionType": "wayland"}, None),
                # GNOME on X11 is refused for a limited child too.
                ({"Session": "gnome-xorg", "XSession": "", "SessionType": "x11"},
                 {"Session": "", "SessionType": "wayland"}),
                # The station's entry opens only for the station account.
                ({"Session": "oh-no-parent-control", "XSession": "", "SessionType": "wayland"}, {"Session": ""}),
                ({"Session": "", "XSession": "", "SessionType": ""}, None)):
            with self.subTest(saved=saved):
                accounts, preferences = Accounts(), Preferences()
                accounts.saved_session = dict(saved)
                make_broker(accounts=accounts, preferences=preferences).set_parent_control(1003, 1001, True, 60)
                self.assertEqual(accounts.saved_session, {**saved, **(expected or {})})
                self.assertEqual(
                    [event for event in accounts.events if event[0] == "set_saved_session"],
                    [("set_saved_session", 1001, name, value) for name, value in (expected or {}).items()])
        for enabled_before, enabled, target in ((True, True, 1001), (True, False, 1001), (False, True, 991)):
            with self.subTest(enabled_before=enabled_before, enabled=enabled, target=target):
                accounts, preferences = Accounts(), Preferences()
                accounts.saved_session = dict(gated)
                preferences.values[1001]["parent_control_enabled"] = enabled_before
                broker = make_broker(accounts=accounts, preferences=preferences)
                try:
                    broker.set_parent_control(1003, target, enabled, 60)
                except AccessDenied:
                    self.assertEqual(target, 991)  # The kiosk account is never a target.
                self.assertEqual(accounts.saved_session, gated)

    @mock.patch("oh_no_parent_control.core.configured_login_manager", return_value="gdm")
    def test_saved_desktop_reset_failure_keeps_limits_on(self, _configured_manager):
        accounts, preferences = Accounts(), Preferences()
        accounts.limit_type = 0
        accounts.saved_session = {"Session": "plasma", "XSession": "", "SessionType": "wayland"}
        accounts.set_saved_session = mock.Mock(side_effect=RuntimeError(PRIVATE_DIAGNOSTIC_INPUT))
        broker = make_broker(accounts=accounts, preferences=preferences)
        with mock.patch(FAILURE_SINK) as failure, self.assertLogs("onpc.core", level="WARNING") as logs:
            saved = broker.set_parent_control(1003, 1001, True, 60)
        self.assertTrue(saved["parent_control_enabled"])
        self.assertEqual(accounts.limit_type, 2)
        accounts.set_saved_session.assert_called_once_with(1001, "Session", "")
        failure.assert_not_called()
        self.assertEqual([(event["event"], event["fields"]) for event in
                          map(diagnostic_events.decode, (record.onpc_payload for record in logs.records))],
                         [("core.saved-session-reset-failed", {"error_type": "RuntimeError"})])
        self.assertNotIn("Private Name", "".join(logs.output))

    def test_gdm_entry_resets_a_gated_saved_desktop_for_a_limited_child(self):
        # GDM saves the chosen desktop before entry, and the gate may refuse it.
        gated = {"Session": "plasma", "XSession": "", "SessionType": "wayland"}
        reset = {**gated, "Session": ""}
        for configured, native, expected in ((True, 2, reset), (False, 2, reset), (False, 0, gated)):
            with self.subTest(configured=configured, native=native):
                accounts, preferences = Accounts(), Preferences()
                accounts.saved_session = dict(gated)
                accounts.limit_type = native
                preferences.values[1001]["parent_control_enabled"] = configured
                make_broker(accounts=accounts, preferences=preferences).enter_desktop(0, 1001)
                self.assertEqual(accounts.saved_session, expected)

    def test_parent_control_failure_restores_account_and_extension(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        accounts.limit_type = 0
        accounts.fail_limit_type = True

        broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)
        events = mock.Mock()
        with (mock.patch(FAILURE_SINK, events.failure),
              mock.patch.object(broker, "_restore", wraps=broker._restore) as restore):
            events.attach_mock(restore, "restore")
            with self.assertRaises(BackendFailure) as raised:
                broker.set_parent_control(1003, 1001, True, 60)
            emit_backend_failure(raised.exception)
        self.assertEqual([call[0] for call in events.mock_calls], ["failure", "restore"])
        events.failure.assert_called_once_with("broker", "backend")

        self.assertFalse(preferences.load(1001)["parent_control_enabled"])
        self.assertEqual(accounts.limit_type, 0)
        self.assertEqual(accounts.daily_limit, 3600)
        self.assertEqual(accounts.filter, (False, ("old.App",)))
        self.assertEqual(accounts.extension, (1, 2))
        self.assertEqual(extensions.calls, [(1001, True), (1001, False)])

    def test_parent_control_render_failure_precedes_all_mutations(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
                preferences.values[1001]["parent_control_enabled"] = not enabled
                before = preferences.load(1001)
                with mock.patch.object(
                        accounts, "validate_filter",
                        side_effect=ExecutionPolicyError("private path")) as validate:
                    with self.assertRaisesRegex(BackendFailure, "Review App Limits") as raised:
                        make_broker(
                            accounts=accounts, preferences=preferences, extensions=extensions,
                        ).set_parent_control(1003, 1001, enabled, 60)
                validate.assert_called_once_with(
                    1001, (False, ("/usr/bin/game", "org.example.Game")),
                )
                self.assertNotIn("private path", str(raised.exception))
                self.assertFalse(any(event[0].startswith("set_") for event in accounts.events))
                self.assertEqual(extensions.calls, [])
                self.assertEqual(preferences.load(1001), before)
                self.assertEqual(accounts.extension, (1, 2))
                self.assertEqual(accounts.filter, (False, ("old.App",)))
                self.assertEqual(accounts.limit_type, 2)
                self.assertEqual(accounts.daily_limit, 3600)

    def test_daily_limit_requires_integer_in_range_before_writes(self):
        accounts, extensions = Accounts(), Extensions()
        broker = make_broker(accounts=accounts, extensions=extensions)

        for value in (-1, 1441, 1.5, True):
            with self.subTest(value=value):
                with self.assertRaises(InvalidRequest):
                    broker.set_parent_control(1003, 1001, True, value)

        self.assertEqual(accounts.events, [])
        self.assertEqual(extensions.calls, [])

    def test_admin_can_revoke_a_grant_without_changing_daily_allowance(self):
        accounts = Accounts()
        accounts.extension = (123, 900)
        accounts.filter = (False, ("org.example.Game",))
        running_apps = RunningApps(accounts.events, terminated=2)

        make_broker(
            accounts=accounts, running_apps=running_apps,
        ).revoke_one_time_grant(1003, 1001)

        self.assertEqual(accounts.extension, (0, 0))
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        expected_targets = ("/usr/bin/game", "org.example.Game")
        self.assertEqual(running_apps.calls, [
            ("preflight", 1001, expected_targets, ()),
            ("terminate", 1001, expected_targets, ()),
        ])
        names = [event[0] for event in accounts.events]
        self.assertLess(names.index("set_filter"), names.index("terminate_apps"))
        self.assertLess(names.index("terminate_apps"), names.index("set_extension"))
        self.assertEqual(accounts.limit_type, 2)
        self.assertEqual(accounts.daily_limit, 3600)

    def test_revoke_uses_saved_patterns_and_only_selected_child_uid(self):
        preferences = Preferences()
        preferences.values[1001]["apps"]["soft.desktop"]["patterns"] = [
            "/usr/bin/game-*",
        ]
        running_apps = RunningApps()

        make_broker(
            preferences=preferences, running_apps=running_apps,
        ).revoke_one_time_grant(1003, 1001)

        self.assertEqual(running_apps.calls, [
            (
                "preflight", 1001,
                ("/usr/bin/game", "org.example.Game"),
                ("/usr/bin/game-*",),
            ),
            (
                "terminate", 1001,
                ("/usr/bin/game", "org.example.Game"),
                ("/usr/bin/game-*",),
            ),
        ])

    def test_revoke_preflight_failure_makes_no_account_writes(self):
        accounts = Accounts()
        running_apps = RunningApps()
        running_apps.preflight = mock.Mock(side_effect=RuntimeError("unsupported"))

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, running_apps=running_apps,
            ).revoke_one_time_grant(1003, 1001)

        self.assertFalse(any(event[0].startswith("set_") for event in accounts.events))

    def test_revoke_failure_keeps_strict_filter_and_old_grant(self):
        for failure, old_grant in (("termination", (123, 900)), ("grant-write", (1, 2))):
            with self.subTest(failure=failure):
                accounts = Accounts()
                accounts.extension = old_grant
                accounts.fail_extension = failure == "grant-write"
                running_apps = RunningApps(
                    terminated=1,
                    error=RuntimeError("partial termination") if failure == "termination" else None,
                )
                with self.assertRaises(BackendFailure):
                    make_broker(
                        accounts=accounts, running_apps=running_apps,
                    ).revoke_one_time_grant(1003, 1001)
                self.assertEqual(accounts.extension, old_grant)
                self.assertEqual(accounts.filter, (False, ("/usr/bin/game", "org.example.Game")))

    def test_revoke_with_no_blocked_apps_skips_process_enumeration(self):
        preferences = Preferences()
        preferences.values[1001]["apps"] = {}
        running_apps = RunningApps()

        make_broker(
            preferences=preferences, running_apps=running_apps,
        ).revoke_one_time_grant(1003, 1001)

        self.assertEqual(running_apps.calls, [])

    def test_changing_daily_limit_preserves_active_grant_and_reapplies_filter(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        preferences.values[1001]["parent_control_enabled"] = True

        saved = make_broker(
            accounts=accounts, preferences=preferences, extensions=extensions,
        ).set_parent_control(1003, 1001, True, 1440)

        self.assertEqual(saved["daily_time_limit_minutes"], 1440)
        self.assertEqual(accounts.daily_limit, 24 * 60 * 60)
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        self.assertEqual(accounts.extension, (1, 2))
        self.assertEqual(extensions.calls, [])

    def test_saving_app_policy_applies_filter_when_daily_limit_is_disabled(self):
        accounts, preferences = Accounts(), Preferences()
        running_apps = RunningApps(accounts.events, terminated=2)
        value = preferences.load(1001)
        self.assertFalse(value["parent_control_enabled"])

        saved = make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        ).set_preferences(1003, 1001, value)

        self.assertFalse(saved["parent_control_enabled"])
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        self.assertEqual(running_apps.calls, [])

    def test_new_hard_block_stops_app_for_selected_child_uid(self):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["apps"] = {
            "thunderbird.desktop": {
                "state": "conditional",
                "targets": ["/snap/bin/thunderbird"],
                "patterns": [],
                "user_saved_match_rule": False,
            },
        }
        value = preferences.load(1001)
        value["apps"]["thunderbird.desktop"] = {
            "state": "permanent",
            "targets": ["/snap/bin/thunderbird"],
            "patterns": [],
            "user_saved_match_rule": False,
        }
        running_apps = RunningApps(accounts.events, terminated=1)

        make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        ).set_preferences(1003, 1001, value)

        expected_targets = ("/snap/bin/thunderbird",)
        self.assertEqual(running_apps.calls, [
            ("preflight", 1001, expected_targets, ()),
            ("terminate", 1001, expected_targets, ()),
        ])
        names = [event[0] for event in accounts.events]
        self.assertLess(names.index("set_filter"), names.index("terminate_apps"))

    def test_app_policy_preflight_failure_makes_no_policy_writes(self):
        accounts, preferences = Accounts(), Preferences()
        running_apps = RunningApps()
        running_apps.preflight = mock.Mock(side_effect=RuntimeError("unsupported"))
        value = preferences.load(1001)
        value["apps"]["new.desktop"] = {
            "state": "permanent",
            "targets": ["/usr/bin/new-app"],
            "patterns": [],
            "user_saved_match_rule": False,
        }
        current = preferences.load(1001)

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, preferences=preferences,
                running_apps=running_apps,
            ).set_preferences(1003, 1001, value)

        self.assertEqual(preferences.load(1001), current)
        self.assertFalse(any(event[0] == "set_filter" for event in accounts.events))

    def test_app_policy_termination_failure_keeps_new_strict_policy(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)
        value["apps"]["new.desktop"] = {
            "state": "permanent",
            "targets": ["/usr/bin/new-app"],
            "patterns": [],
            "user_saved_match_rule": False,
        }
        running_apps = RunningApps(error=RuntimeError("partial termination"))

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, preferences=preferences,
                running_apps=running_apps,
            ).set_preferences(1003, 1001, value)

        self.assertEqual(preferences.load(1001), value)
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "/usr/bin/new-app", "org.example.Game")),
        )

    def test_app_policy_save_with_no_blocks_skips_process_enumeration(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)
        value["apps"] = {}
        running_apps = RunningApps()

        make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        ).set_preferences(1003, 1001, value)

        self.assertEqual(running_apps.calls, [])

    def test_saving_app_policy_refreshes_target_after_app_self_update(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)
        value["apps"] = {
            "lunarclient.desktop": {
                "state": "conditional",
                "targets": [
                    "/home/child/Applications/Lunar Client-3.7.13.AppImage",
                ],
                "patterns": [],
                "user_saved_match_rule": False,
            },
        }
        catalog = lambda _user: ({
            "id": "lunarclient.desktop",
            "name": "Lunar Client",
            "description": "Minecraft client",
            "icon": "",
            "targets": (
                "/home/child/Applications/Lunar Client-3.7.17.AppImage",
            ),
        },)

        saved = make_broker(
            accounts=accounts, preferences=preferences,
            application_catalog=catalog,
        ).set_preferences(1003, 1001, value)

        expected = "/home/child/Applications/Lunar Client-3.7.17.AppImage"
        self.assertEqual(
            saved["apps"]["lunarclient.desktop"]["targets"], [expected],
        )
        self.assertEqual(accounts.filter, (False, (expected,)))

    def test_app_policy_refresh_preserves_policy_for_missing_launcher(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)

        saved = make_broker(
            accounts=accounts, preferences=preferences,
            application_catalog=lambda _user: (),
        ).set_preferences(1003, 1001, value)

        self.assertEqual(saved["apps"], value["apps"])
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )

    def test_app_policy_save_keeps_blocked_snap_when_child_shadows_launcher(self):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["apps"]["game.desktop"]["targets"] = ["/snap/bin/firefox"]
        value = preferences.load(1001)
        catalog = lambda _user: ({"id": "game.desktop", "targets": ("/usr/bin/other",)},)
        saved = make_broker(accounts=accounts, preferences=preferences,
                            application_catalog=catalog).set_preferences(1003, 1001, value)
        self.assertEqual(saved["apps"]["game.desktop"]["targets"], ["/snap/bin/firefox"])
        self.assertIn("/snap/bin/firefox", accounts.filter[1])

    def test_app_policy_save_follows_replacement_launcher_through_saved_wildcard(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)
        value['apps'] = {'old-lunar.desktop': {
            'state': 'conditional', 'targets': ['/apps/Lunar Client-1.AppImage'],
            'patterns': ['/apps/Lunar Client-*.AppImage'], 'user_saved_match_rule': True,
        }}
        catalog = lambda _user: ({'id': 'new-lunar.desktop',
                                  'targets': ('/apps/Lunar Client-2.AppImage',)},)
        saved = make_broker(accounts=accounts, preferences=preferences,
                            application_catalog=catalog).set_preferences(1003, 1001, value)
        self.assertEqual(set(saved['apps']), {'new-lunar.desktop'})
        self.assertEqual(saved['apps']['new-lunar.desktop'], {
            'state': 'conditional', 'targets': ['/apps/Lunar Client-2.AppImage'],
            'patterns': ['/apps/Lunar Client-*.AppImage'], 'user_saved_match_rule': True,
        })
        self.assertEqual(accounts.filter, (False, ('/apps/Lunar Client-2.AppImage',)))

    def test_app_policy_save_consolidates_old_wildcard_and_current_wrapper_default(self):
        accounts, preferences = Accounts(), Preferences()
        value = preferences.load(1001)
        value['apps'] = {
            'old-lunar.desktop': {
                'state': 'conditional', 'targets': ['/apps/Lunar Client-1.AppImage'],
                'patterns': ['/apps/Lunar Client-*.AppImage'], 'user_saved_match_rule': False,
            },
            'new-lunar.desktop': {
                'state': 'conditional', 'targets': ['/usr/bin/AppImageLauncher'],
                'patterns': [], 'user_saved_match_rule': False,
            },
        }
        catalog = lambda _user: ({'id': 'new-lunar.desktop',
                                  'targets': ('/apps/Lunar Client-2.AppImage',),
                                  'suggested_patterns': ['/apps/Lunar Client-*.AppImage']},)
        saved = make_broker(accounts=accounts, preferences=preferences,
                            application_catalog=catalog).set_preferences(1003, 1001, value)

        self.assertEqual(set(saved['apps']), {'new-lunar.desktop'})
        self.assertEqual(saved['apps']['new-lunar.desktop']['patterns'],
                         ['/apps/Lunar Client-*.AppImage'])
        self.assertEqual(accounts.filter, (False, ('/apps/Lunar Client-2.AppImage',)))

    def test_app_policy_save_failure_restores_live_filter(self):
        class FailingPreferences(Preferences):
            def save(self, uid, value):
                raise PreferencesError("failed")

        accounts = Accounts()
        preferences = FailingPreferences()

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, preferences=preferences,
            ).set_preferences(1003, 1001, preferences.load(1001))

        self.assertEqual(accounts.filter, (False, ("old.App",)))

    def test_disabling_daily_limit_reapplies_saved_app_filter(self):
        accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
        # A prior one-off extension allowed soft-blocked applications.
        accounts.filter = (False, ("org.example.Game",))
        broker = make_broker(
            accounts=accounts, preferences=preferences, extensions=extensions,
        )

        broker.set_parent_control(1003, 1001, True, 60)
        broker.set_parent_control(1003, 1001, False, 60)

        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )

    def test_session_entry_after_expired_grant_restores_and_terminates_blocks(self):
        accounts, preferences, running_apps = Accounts(), Preferences(), RunningApps()
        # The remembered form toggle is not grant authority after expiry.
        preferences.values[1001]["request"]["allow_soft_blocked_apps"] = True
        accounts.extension = (1, 2)
        accounts.filter = (False, ("org.example.Game",))
        broker = make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        )

        self.assertTrue(broker.prepare_own_session(1001))

        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )
        self.assertEqual(running_apps.calls, [
            ("preflight", 1001, ("/usr/bin/game", "org.example.Game"), ()),
            ("terminate", 1001, ("/usr/bin/game", "org.example.Game"), ()),
        ])

    def test_session_entry_with_renewed_grant_preserves_apps_and_soft_access(self):
        accounts, preferences, running_apps = Accounts(), Preferences(), RunningApps()
        preferences.values[1001]["parent_control_enabled"] = True
        accounts.extension = (1, 2)
        accounts.filter = (False, ("org.example.Game",))
        broker = make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        )

        _correlation_id, outcome, granted = broker.request_own_access(
            1001, ":1.20", 1003, 10 * 60, True,
        )
        self.assertEqual(outcome, "approved")
        self.assertGreater(granted, 0)
        # The replacement grant is current by the time the child unlocks and
        # must win over the older expired grant.
        self.assertFalse(broker.prepare_own_session(1001))

        self.assertEqual(accounts.filter, (False, ("org.example.Game",)))
        self.assertEqual(running_apps.calls, [])
        self.assertNotIn(
            ("set_filter", 1001, (False, ("/usr/bin/game", "org.example.Game"))),
            accounts.events,
        )

    def test_child_and_kiosk_share_request_menu_values(self):
        preferences = Preferences()
        broker = make_broker(preferences=preferences)
        broker.update_request_preferences(1001, 1001, "custom", 22.5, True, 1003)
        request = broker.get_preferences(991, 1001)["request"]
        self.assertEqual(request["last_selected_duration"], "custom")
        self.assertEqual(request["last_custom_minutes"], 22.5)
        self.assertTrue(request["allow_soft_blocked_apps"])
        self.assertEqual(request["last_selected_approver_uid"], 1003)
        self.assertEqual(request["last_custom_unit"], "minutes")
        broker.update_request_preferences(991, 1001, "custom", 90, False, 1003, "hours")
        request = broker.get_preferences(1001, 1001)["request"]
        self.assertEqual(request["last_custom_minutes"], 90)
        self.assertEqual(request["last_custom_unit"], "hours")
        with self.assertRaises(AccessDenied):
            broker.update_request_preferences(1002, 1001, "custom", 90, False, 1003, "hours")

    def test_kiosk_and_child_mutes_are_independent(self):
        preferences = Preferences()
        broker = make_broker(preferences=preferences)
        broker.set_request_muted(991, 1001, "kiosk", True)
        broker.set_request_muted(1001, 1001, "child", False)
        request = broker.get_preferences(1001, 1001)["request"]
        self.assertTrue(request["kiosk_muted"])
        self.assertFalse(request["child_muted"])
        broker.set_request_muted(1001, 1001, "child", True)
        request = broker.get_preferences(991, 1001)["request"]
        self.assertTrue(request["kiosk_muted"])
        self.assertTrue(request["child_muted"])

    def test_request_preference_changes_signal_corrupt_storage_with_existing_reply(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch(FAILURE_SINK) as fault:
            path = Path(directory) / "1001.json"
            broker = make_broker(preferences=PreferenceStore(Path(directory)))
            with self.assertRaisesRegex(InvalidRequest, "invalid selected duration"):
                broker.update_request_preferences(1001, 1001, "private duration", 0.1, False)
            with self.assertRaisesRegex(InvalidRequest, "invalid request sound surface"):
                broker.set_request_muted(1001, 1001, "private surface", False)
            fault.assert_not_called()
            self.assertFalse(path.exists())

            for record, message in ((b'"private parse failure', "could not read preferences"),
                                    (b'{"private": 1, "private": 2}', "duplicate preference key"),
                                    (b'{"private": 1}', "preference record has invalid keys")):
                with self.subTest(message=message):
                    path.write_bytes(record)
                    fault.reset_mock()
                    with self.assertRaisesRegex(InvalidRequest, f"^{message}$"):
                        broker.update_request_preferences(1001, 1001, "custom", 0.1, False)
                    with self.assertRaisesRegex(InvalidRequest, f"^{message}$"):
                        broker.set_request_muted(1001, 1001, "child", False)
                    self.assertEqual(fault.call_args_list, [mock.call("broker", "backend")] * 2)
                    self.assertEqual(path.read_bytes(), record)

    def test_policy_rejects_submitted_surrogates_before_native_work(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts, preferences=Preferences())
        for desktop_id, target, patterns, message in (
                ("private\ud800.desktop", "/usr/bin/game", [], "invalid desktop application ID"),
                ("game.desktop", "/usr/bin/private\udcff", [], "invalid application target"),
                ("game.desktop", "/usr/bin/game", ["/usr/bin/private\udfff*"],
                 "application pattern contains unsupported characters"),
                ("game.desktop", "/usr/bin/game", ["/usr/bin/private\ud800/game*"],
                 "application pattern directory cannot be represented safely")):
            with self.subTest(message=message), mock.patch(FAILURE_SINK) as fault:
                policy = default_preferences()
                policy["apps"][desktop_id] = {
                    "state": "permanent", "targets": [target], "patterns": patterns,
                    "user_saved_match_rule": False,
                }
                with self.assertRaisesRegex(InvalidRequest, f"^{message}$"):
                    broker.set_preferences(1003, 1001, policy)
                fault.assert_not_called()
        self.assertEqual(accounts.events, [])

    def test_managed_child_can_read_its_own_account(self):
        user = make_broker().get_own_account(1001)
        self.assertEqual((user.uid, user.label), (1001, "Child"))
        with self.assertRaises(AccessDenied):
            make_broker().get_own_account(991)
        with self.assertRaises(AccessDenied):
            make_broker().get_own_account(1003)

    def test_managed_child_request_is_broker_owned_and_targets_caller(self):
        auth, accounts, preferences = Authorizer(), Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True

        correlation_id, outcome, granted_duration = make_broker(
            auth, accounts, preferences=preferences,
        ).request_own_access(1001, ":1.20", 1003, 900, True)

        self.assertTrue(correlation_id)
        self.assertEqual((outcome, granted_duration), ("approved", 900))
        self.assertEqual(auth.calls[0][0], "child")
        self.assertEqual(auth.calls[0][1], ":1.20")
        self.assertEqual(accounts.filter, (False, ("org.example.Game",)))
        self.assertIn(("set_extension", 1001, accounts.extension), accounts.events)

    def test_estimates_and_approvals_include_ongoing_use(self):
        for used, grant, expected in ((101, 600, 1729), (0, 0, 1830), (1800, 600, 630)):
            for surface in ("child", "kiosk"):
                with self.subTest(used=used, grant=grant, surface=surface):
                    accounts, preferences, usage = Accounts(), Preferences(), TimerUsage()
                    preferences.values[1001].update(parent_control_enabled=True, daily_time_limit_minutes=30)
                    sessions = mock.Mock()
                    sessions.for_user.return_value = (local_session(
                        "child", 1001, idle=False, started_monotonic=(2000 - used) * 1_000_000),)
                    broker = make_broker(accounts=accounts, preferences=preferences, timer_usage=usage,
                                         sessions=sessions, clock=lambda: 2000)
                    accounts.extension = (int(broker._now().timestamp()), grant)
                    status = broker.get_time_status(1001 if surface == "child" else 991, 1001, 30)
                    self.assertEqual(status.calculated_active_extension_seconds, expected)
                    self.assertEqual(submit_request(broker, surface, duration=30, allow_soft=True)[1], "approved")
                    self.assertEqual(accounts.extension[1], expected)
                    self.assertEqual(usage.as_calls, [(1001, 1003, "admin")])

    def test_unreadable_activity_cannot_write_a_grant(self):
        accounts, preferences, sessions = Accounts(), Preferences(), mock.Mock()
        preferences.values[1001].update(parent_control_enabled=True, daily_time_limit_minutes=30)
        sessions.for_user.side_effect = RuntimeError("private backend failure")
        broker = make_broker(accounts=accounts, preferences=preferences, sessions=sessions)
        with self.assertRaises(BackendFailure):
            broker.get_time_status(1001, 1001, 30)
        with self.assertRaises(BackendFailure):
            broker.request_own_access(1001, ":1.child", 1003, 30, True)
        self.assertFalse(any(event[0].startswith("set_") for event in accounts.events))

    def test_managed_child_no_soft_request_terminates_only_its_blocked_apps(self):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True
        running_apps = RunningApps()

        _correlation_id, outcome, _duration = make_broker(
            accounts=accounts, preferences=preferences,
            running_apps=running_apps,
        ).request_own_access(1001, ":1.20", 1003, 900, False)

        self.assertEqual(outcome, "approved")
        self.assertIn(
            (
                "terminate", 1001,
                ("/usr/bin/game", "org.example.Game"), (),
            ),
            running_apps.calls,
        )

    def test_child_request_requires_enabled_managed_caller(self):
        auth, accounts, preferences = Authorizer(), Accounts(), Preferences()
        broker = make_broker(auth, accounts, preferences=preferences)

        with self.assertRaises(AccessDenied):
            broker.request_own_access(1001, ":1.20", 1003, 900, False)
        with self.assertRaises(AccessDenied):
            broker.request_own_access(1003, ":1.21", 1003, 900, False)

        self.assertEqual(auth.calls, [])
        self.assertEqual(accounts.events, [])

    def test_child_request_revalidates_preferences_after_authorization(self):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True

        def disable():
            preferences.values[1001]["parent_control_enabled"] = False

        with self.assertRaises(AccessDenied):
            make_broker(
                Authorizer(callback=disable), accounts, preferences=preferences,
            ).request_own_access(1001, ":1.20", 1003, 900, False)

        self.assertTrue(all(event[0] == "get_extension" for event in accounts.events))

    def test_child_request_rejects_unvalidated_approver_before_polkit(self):
        auth, accounts, preferences = Authorizer(), Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True

        with self.assertRaises(AccessDenied):
            make_broker(
                auth, accounts, preferences=preferences,
            ).request_own_access(1001, ":1.20", 1002, 900, False)

        self.assertEqual(auth.calls, [])
        self.assertEqual(accounts.events, [])

    def test_noninteractive_approver_is_rejected_on_both_request_surfaces(self):
        for surface in ("child", "kiosk"):
            with self.subTest(surface=surface):
                auth, accounts, preferences = Authorizer(), Accounts(), Preferences()
                preferences.values[1001]["parent_control_enabled"] = True
                accounts.users[1003] = UserAccount(
                    1003, "parent", "Admin", True, False, True, is_interactive=False,
                )
                broker = make_broker(auth, accounts, preferences=preferences)
                with self.assertRaises(AccessDenied):
                    if surface == "child":
                        broker.request_own_access(1001, ":1.20", 1003, 900, False)
                    else:
                        broker.request_access(991, ":1.20", 1001, 1003, 900, False)
                self.assertEqual(auth.calls, [])
                self.assertEqual(accounts.events, [])

    def test_admin_target_is_rejected_without_authorization(self):
        auth, accounts = Authorizer(), Accounts()
        with self.assertRaises(AccessDenied):
            make_broker(auth, accounts).request_access(
                991, ":1.2", 1003, 1003, 900, False,
            )
        self.assertEqual(auth.calls, [])

    def test_account_created_after_broker_start_is_discovered(self):
        accounts = Accounts()
        broker = make_broker(accounts=accounts)
        accounts.users[1006] = UserAccount(
            1006, "new-child", "New Child", False, False, True,
        )
        self.assertIn(1006, [user.uid for user in broker.list_managed_users(991)])

    def test_unrestricted_account_is_initialized_after_single_authorization(self):
        auth, accounts = Authorizer(), Accounts()
        accounts.limit_type = 0
        accounts.daily_limit = 7200
        make_broker(auth, accounts).request_access(991, ":1.2", 1001, 1003, 900, False)
        self.assertEqual(len(auth.calls), 1)
        self.assertEqual(auth.calls[0][0], "kiosk")
        self.assertEqual(accounts.limit_type, 2)
        self.assertEqual(accounts.daily_limit, 0)

    def test_identity_change_during_request_causes_no_writes(self):
        for stage, uid, is_admin in (
            ("authorization", 1001, True),
            ("authorization", 1003, False),
            ("usage-query", 1003, False),
        ):
            with self.subTest(stage=stage, uid=uid):
                accounts = Accounts()

                def change_role():
                    accounts.users[uid] = replace(accounts.users[uid], is_admin=is_admin)

                authorizer = Authorizer(callback=change_role if stage == "authorization" else None)
                usage = TimerUsage(callback=change_role if stage == "usage-query" else None)
                with self.assertRaises(AccessDenied):
                    make_broker(authorizer, accounts, timer_usage=usage).request_access(
                        991, ":1.2", 1001, 1003, 900, False,
                    )
                self.assertTrue(all(event[0] == "get_extension" for event in accounts.events))

    def test_non_admin_approver_is_rejected_without_authorization(self):
        auth, accounts = Authorizer(), Accounts()
        with self.assertRaises(AccessDenied):
            make_broker(auth, accounts).request_access(
                991, ":1.2", 1001, 1002, 900, False,
            )
        self.assertEqual(auth.calls, [])
        self.assertEqual(accounts.events, [])

    def test_duration_and_toggle_are_validated_before_authorization(self):
        auth, accounts = Authorizer(), Accounts()
        broker = make_broker(auth, accounts)
        for duration, allow_soft in ((5, False), (86401, False), (900, 1)):
            with self.assertRaises(InvalidRequest):
                broker.request_access(991, ":1.2", 1001, 1003, duration, allow_soft)
        self.assertEqual(auth.calls, [])
        self.assertEqual(accounts.events, [])

    def test_rest_of_day_is_calculated_after_approval(self):
        for surface in ("child", "kiosk"):
            with self.subTest(surface=surface):
                accounts, preferences, usage = Accounts(), Preferences(), TimerUsage()
                preferences.values[1001].update(parent_control_enabled=True,
                                               daily_time_limit_minutes=30)
                usage.query_usage = mock.Mock(side_effect=RuntimeError("unavailable"))
                usage.query_usage_as = mock.Mock(side_effect=RuntimeError("unavailable"))
                broker = make_broker(accounts=accounts, preferences=preferences, timer_usage=usage)
                accounts.extension = (int(broker._now().timestamp()), 24 * 60 * 60)
                if surface == "child":
                    result = broker.request_own_access(1001, ":1.child", 1003, 0, False)
                else:
                    result = broker.request_access(991, ":1.kiosk", 1001, 1003, 0, False)
                self.assertEqual(result[1], "approved")
                self.assertEqual(accounts.extension[1], 14 * 60 * 60)
                # Only the request that lets the change reach GNOME, at best effort.
                usage.query_usage.assert_called_once_with(1001, timeout_seconds=None)
                usage.query_usage_as.assert_not_called()

    def test_denial_makes_no_writes_and_one_check(self):
        for surface in ("child", "kiosk"):
            with self.subTest(surface=surface):
                auth, accounts, timer_usage = Authorizer("denied"), Accounts(), TimerUsage()
                preferences, running_apps = Preferences(), RunningApps()
                preferences.values[1001].update(parent_control_enabled=True,
                                               daily_time_limit_minutes=30)
                broker = make_broker(auth, accounts, preferences=preferences,
                                     timer_usage=timer_usage, running_apps=running_apps)
                if surface == "child":
                    result = broker.request_own_access(1001, ":1.child", 1003, 900, False)
                else:
                    result = broker.request_access(991, ":1.kiosk", 1001, 1003, 900, False)
                self.assertEqual(result[1], "denied")
                self.assertEqual(len(auth.calls), 1)
                self.assertEqual(timer_usage.as_calls, [])
                self.assertEqual(timer_usage.calls, [])
                self.assertTrue(all(event[0] == "get_extension" for event in accounts.events))
                self.assertEqual(running_apps.calls, [])

    def test_kiosk_usage_query_runs_as_authenticated_approver(self):
        timer_usage = TimerUsage()
        result = make_broker(timer_usage=timer_usage).request_access(
            991, ":1.2", 1001, 1003, 900, False,
        )
        self.assertEqual(result[1], "approved")
        self.assertEqual(timer_usage.as_calls, [(1001, 1003, "admin")])

    def test_usage_query_failure_makes_no_account_writes(self):
        accounts = Accounts()
        timer_usage = TimerUsage(error=RuntimeError("failed"))
        with self.assertRaises(BackendFailure):
            make_broker(accounts=accounts, timer_usage=timer_usage).request_access(
                991, ":1.2", 1001, 1003, 900, False,
            )
        self.assertTrue(all(event[0] == "get_extension" for event in accounts.events))

    def test_disconnected_caller_makes_no_writes(self):
        accounts = Accounts()
        result = make_broker(accounts=accounts, alive=lambda _s: False).request_access(
            991, ":1.2", 1001, 1003, 900, False
        )
        self.assertEqual(result[1], "cancelled")
        self.assertTrue(all(event[0] == "get_extension" for event in accounts.events))

    def test_allow_soft_omits_only_soft_targets(self):
        accounts = Accounts()
        running_apps = RunningApps()
        result = make_broker(accounts=accounts, running_apps=running_apps).request_access(
            991, ":1.2", 1001, 1003, 900, True,
        )
        self.assertEqual(result[1], "approved")
        self.assertEqual(accounts.filter, (False, ("org.example.Game",)))
        self.assertEqual(running_apps.calls, [])

    def test_disallow_soft_terminates_hard_and_soft_apps_only_for_target_child(self):
        accounts = Accounts()
        preferences = Preferences()
        preferences.values[1001]["apps"]["soft.desktop"]["patterns"] = [
            "/usr/bin/game-*",
        ]
        running_apps = RunningApps()

        result = make_broker(
            accounts=accounts, preferences=preferences, running_apps=running_apps,
        ).request_access(991, ":1.2", 1001, 1003, 900, False)

        self.assertEqual(result[1], "approved")
        expected_targets = ("/usr/bin/game", "org.example.Game")
        self.assertEqual(running_apps.calls, [
            ("preflight", 1001, expected_targets, ("/usr/bin/game-*",)),
            ("terminate", 1001, expected_targets, ("/usr/bin/game-*",)),
        ])

    def test_filter_precedes_extension_and_readback(self):
        accounts = Accounts()
        running_apps = RunningApps(accounts.events)
        make_broker(accounts=accounts, running_apps=running_apps).request_access(
            991, ":1.2", 1001, 1003, 900, False,
        )
        names = [event[0] for event in accounts.events]
        self.assertLess(names.index("set_filter"), names.index("set_extension"))
        self.assertLess(names.index("set_filter"), names.index("terminate_apps"))
        self.assertLess(names.index("terminate_apps"), names.index("set_extension"))
        self.assertEqual(accounts.filter, (False, ("/usr/bin/game", "org.example.Game")))
        self.assertEqual(accounts.extension[1], 900)

    def test_termination_failure_does_not_grant_time_and_keeps_strict_filter(self):
        accounts = Accounts()
        old_extension = accounts.extension
        running_apps = RunningApps(
            accounts.events, error=RuntimeError("partial termination"),
        )

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, running_apps=running_apps,
            ).request_access(991, ":1.2", 1001, 1003, 900, False)

        self.assertEqual(accounts.extension, old_extension)
        self.assertEqual(
            accounts.filter,
            (False, ("/usr/bin/game", "org.example.Game")),
        )

    def test_preflight_failure_makes_no_account_writes(self):
        accounts = Accounts()
        running_apps = RunningApps()
        running_apps.preflight = mock.Mock(side_effect=RuntimeError("unsupported"))

        with self.assertRaises(BackendFailure):
            make_broker(
                accounts=accounts, running_apps=running_apps,
            ).request_access(991, ":1.2", 1001, 1003, 900, False)

        self.assertFalse(any(event[0].startswith("set_") for event in accounts.events))

    def test_kiosk_grant_uses_shared_accumulative_formula(self):
        now = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True
        preferences.values[1001]["daily_time_limit_minutes"] = 32
        accounts.extension = (int(now.timestamp()), 10 * 60)
        start = int(datetime(2026, 8, 30, tzinfo=now.tzinfo).timestamp())
        usage = TimerUsage(((start, start + 60),))

        broker = make_broker(
            accounts=accounts,
            preferences=preferences,
            timer_usage=usage,
        )
        status = broker.get_time_status(991, 1001, 5 * 60)
        self.assertEqual(status.daily_allowance_remaining_seconds, 31 * 60)
        self.assertEqual(status.calculated_active_extension_seconds, 36 * 60)
        broker.request_access(991, ":1.2", 1001, 1003, 5 * 60, False)

        self.assertEqual(accounts.extension[1], 36 * 60)

    def test_request_restores_configured_daily_allowance(self):
        accounts = Accounts()
        accounts.limit_type = 2
        accounts.daily_limit = 4 * 60 * 60
        preferences = Preferences()
        preferences.values[1001]["daily_time_limit_minutes"] = 120

        make_broker(accounts=accounts, preferences=preferences).request_access(
            991, ":1.2", 1001, 1003, 900, False,
        )

        self.assertEqual(accounts.limit_type, 2)
        self.assertEqual(accounts.daily_limit, 2 * 60 * 60)
        self.assertIn(("set_daily_limit", 1001, 2 * 60 * 60), accounts.events)

    def test_extension_failure_rolls_filter_back(self):
        accounts = Accounts()
        accounts.fail_extension = True
        with self.assertRaises(BackendFailure):
            make_broker(accounts=accounts).request_access(
                991, ":1.2", 1001, 1003, 900, False,
            )
        self.assertEqual(accounts.filter, (False, ("old.App",)))

    def test_rollback_failure_is_escalated(self):
        accounts = Accounts()
        accounts.fail_extension = accounts.fail_rollback = True
        broker = make_broker(accounts=accounts)
        events = mock.Mock()
        with (mock.patch(FAILURE_SINK, events.failure),
              mock.patch.object(broker, "_restore", wraps=broker._restore) as restore):
            events.attach_mock(restore, "restore")
            with self.assertRaises(RollbackFailure) as raised:
                broker.request_access(991, ":1.2", 1001, 1003, 900, False)
            # D-Bus conversion sees the same rollback exception.
            emit_backend_failure(raised.exception)
        self.assertEqual([call[0] for call in events.mock_calls],
                         ["failure", "restore", "failure"])
        self.assertEqual(events.failure.call_args_list, [mock.call("broker", "backend")] * 2)

    def test_open_prompt_refuses_only_another_approval(self):
        entered, release = threading.Event(), threading.Event()
        auth = Authorizer(callback=lambda: (entered.set(), release.wait(2)))
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        broker = make_broker(authorizer=auth, grant_store=GrantStore(Path(directory.name) / "grants"))
        outcomes = []
        thread = threading.Thread(target=lambda: outcomes.append(
            broker.request_access(991, ":1.2", 1001, 1003, 900, False)))
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            for approve in (
                lambda: broker.request_access(991, ":1.3", 1001, 1003, 900, False),
                lambda: broker.request_deferred_access(991, ":1.3", 1002, 1003, 300, False, 0),
                lambda: broker.pause_allowance(991, ":1.3", 1002),
            ):
                with self.assertRaises(Busy):
                    approve()
            self.assertEqual(broker.get_own_soft_app_lock_end(1001), 0)
            broker.set_preferences(1003, 1001, broker.get_preferences(1003, 1001))
        finally:
            release.set()
            thread.join()
        self.assertEqual([outcome[1] for outcome in outcomes], ["approved"])

    def test_local_midnight_dst_boundaries(self):
        zone = ZoneInfo("America/Los_Angeles")
        self.assertEqual(seconds_until_local_midnight(datetime(2026, 3, 7, 0, tzinfo=zone)), 86400)
        self.assertEqual(seconds_until_local_midnight(datetime(2026, 3, 8, 0, tzinfo=zone)), 23 * 3600)
        self.assertEqual(seconds_until_local_midnight(datetime(2026, 11, 1, 0, tzinfo=zone)), 25 * 3600)


def submit_request(broker, surface, duration=300, allow_soft=False):
    if surface == "child":
        return broker.request_own_access(1001, ":1.20", 1003, duration, allow_soft)
    return broker.request_access(991, ":1.20", 1001, 1003, duration, allow_soft)


@pytest.mark.parametrize("surface", ("child", "kiosk"))
def test_immediate_requests_require_fresh_approval_and_accumulate_only_approved_time(surface, saved_time_events):
    accounts, preferences, auth = Accounts(), Preferences(), Authorizer()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(auth, accounts, preferences, clock=lambda: 100)
    request_ids = []
    for expected_duration in (300, 600):
        result = submit_request(broker, surface)
        request_ids.append(result[0])
        assert result[1] == "approved"
        assert accounts.extension == (int(broker._now().timestamp()), expected_duration)
        if surface == "child":
            assert result[2] == expected_duration
    assert len(auth.calls) == 2
    for outcome in ("denied", "cancelled"):
        auth.outcome = outcome
        existing_events = len(accounts.events)
        assert submit_request(broker, surface)[1] == outcome
        assert all(event[0] == "get_extension" for event in accounts.events[existing_events:])
        assert accounts.extension[1] == 600
    auth.outcome = "approved"
    result = submit_request(broker, surface)
    request_ids.append(result[0])
    assert result[1] == "approved"
    assert accounts.extension[1] == 900
    assert len(auth.calls) == 5
    assert len(set(request_ids)) == 3
    assert len({call[2] for call in auth.calls}) == 5
    assert sum(event[0] == "set_extension" for event in accounts.events) == 3
    saved_time_events(*(("core.032", {"request": request}) for request in request_ids))


@pytest.mark.parametrize("change", ("renew", "revoke", "allowance", "disable"))
@pytest.mark.parametrize("rollback", (False, True))
def test_inflight_deadline_read_does_not_serialize_or_undo_time_decisions(
        monkeypatch, change, rollback):
    accounts, preferences = Accounts(), Preferences()
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=Extensions())
    wall = int(broker._now().timestamp())
    accounts.extension = (wall - 30, 90)
    before = (accounts.limit_type, accounts.daily_limit, accounts.daily_schedule,
              accounts.extension, accounts.filter, preferences.load(1001))
    captured, release = threading.Event(), threading.Event()
    original_read, original_write = accounts.get_extension, accounts.set_filter
    outcomes = []
    reader_ident = None

    def held_read(uid):
        value = original_read(uid)
        if threading.get_ident() == reader_ident:
            captured.set()
            assert release.wait(5), "deadline reader was not released"
        return value

    def read_deadline():
        nonlocal reader_ident
        reader_ident = threading.get_ident()
        try:
            outcomes.append(broker.calculate_own_deadline(1001, 0, 0))
        except Exception as error:
            outcomes.append(error)

    failed = False

    def fail_once(uid, value):
        nonlocal failed
        original_write(uid, value)
        if rollback and not failed:
            failed = True
            raise RuntimeError("one-shot commit failure")

    monkeypatch.setattr(accounts, "get_extension", held_read)
    monkeypatch.setattr(accounts, "set_filter", fail_once)
    actions = {
        "renew": lambda: submit_request(broker, "kiosk"),
        "revoke": lambda: broker.revoke_one_time_grant(1003, 1001),
        "allowance": lambda: broker.set_parent_control(1003, 1001, True, 15),
        "disable": lambda: broker.set_parent_control(1003, 1001, False, 0),
    }
    thread = threading.Thread(target=read_deadline)
    thread.start()
    try:
        assert captured.wait(3)
        # Reads own no transaction slot. Commit or complete rollback while the
        # original read still holds its old grant, then release that reply.
        if rollback:
            with pytest.raises(BackendFailure):
                actions[change]()
        else:
            actions[change]()
        committed = (accounts.limit_type, accounts.daily_limit, accounts.daily_schedule,
                     accounts.extension, accounts.filter, preferences.load(1001))
        if rollback:
            assert committed == before
        elif change == "renew":
            assert sum(accounts.extension) > sum(before[3])
        elif change == "revoke":
            assert accounts.extension == (0, 0) and accounts.daily_limit == before[1]
        elif change == "allowance":
            assert accounts.daily_limit == 900 and accounts.extension == before[3]
        else:
            assert (accounts.limit_type, accounts.extension) == (0, (0, 0))
            assert not preferences.load(1001)["parent_control_enabled"]
        events = list(accounts.events)
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert outcomes == [160_000_000]  # The original snapshot, never a renewed interval.
    assert accounts.events == events  # Reply completion cannot write old state back.
    assert not broker._request_lock.locked()
    assert (accounts.limit_type, accounts.daily_limit, accounts.daily_schedule,
            accounts.extension, accounts.filter, preferences.load(1001)) == committed
    expected = max(0, (sum(accounts.extension) - wall + 100) * 1_000_000)
    assert broker.calculate_own_deadline(1001, 0, 0) == (expected if accounts.extension[1] else 0)


def record_time_states(monkeypatch, accounts):
    states = []
    for name in ("set_limit_type", "set_daily_limit", "set_daily_schedule", "set_extension"):
        original = getattr(accounts, name)

        def record(uid, value, original=original, **guards):
            result = original(uid, value, **guards)
            states.append((accounts.limit_type, accounts.daily_limit,
                           accounts.daily_schedule, accounts.extension))
            return result

        monkeypatch.setattr(accounts, name, record)
    return states


def assert_time_states_usable(states, now, used):
    # Native 0.14's schedule uses local wall-clock time, independently of daily
    # active usage. Check every published state, including a 25-hour day's late
    # use, where even a 86400-second daily allowance would be exhausted.
    wall_time = (now.hour * 60 + now.minute) * 60 + now.second
    for limit_type, daily, schedule, (issued, duration) in states:
        current_grant = issued <= int(now.timestamp()) < issued + duration
        assert limit_type or not current_grant, "disabled limits with a current grant"
        if limit_type and not current_grant:
            assert not limit_type & 1 or schedule[0] <= wall_time < schedule[1]
            assert not limit_type & 2 or used < daily, "exhausted intermediate estimate"


@pytest.fixture
def active_grant_transition(monkeypatch):
    accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
    now = datetime(2026, 11, 1, 23, 30, tzinfo=ZoneInfo("America/Los_Angeles"))
    accounts.daily_limit = 0
    accounts.daily_schedule = (36000, 36001)  # Stored but inactive under type2.
    accounts.extension = (int(now.timestamp()) - 60, 3600)
    preferences.values[1001]["parent_control_enabled"] = True
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)
    broker._now = lambda: now
    states = record_time_states(monkeypatch, accounts)
    return broker, accounts, preferences, extensions, states, now


def test_disable_current_grant_never_publishes_disabled_grant_or_zero_time(active_grant_transition):
    broker, accounts, preferences, extensions, states, now = active_grant_transition
    broker.set_parent_control(1003, 1001, False, 90)
    assert_time_states_usable(states, now, used=24 * 3600 + 1800)
    assert (accounts.limit_type, accounts.daily_limit, accounts.extension) == (0, 0, (0, 0))
    assert accounts.daily_schedule == (36000, 36001)
    assert accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert not preferences.load(1001)["parent_control_enabled"]
    assert extensions.calls == [(1001, False)]


@pytest.mark.parametrize("failure", ("filter", "saved-preferences"))
def test_failed_disable_restores_live_grant_and_exact_saved_state(
        monkeypatch, active_grant_transition, failure):
    broker, accounts, preferences, extensions, states, now = active_grant_transition
    old_limit_type = accounts.limit_type = 3 if failure == "filter" else 2
    before = (accounts.extension, accounts.daily_schedule, accounts.filter, preferences.load(1001))
    owner, method = (accounts, "set_filter") if failure == "filter" else (preferences, "save")
    original = getattr(owner, method)
    failed = False

    def write_then_fail(uid, value):
        nonlocal failed
        result = original(uid, value)
        if not failed:
            failed = True
            raise RuntimeError("one-shot failure after write")
        return result

    monkeypatch.setattr(owner, method, write_then_fail)
    with pytest.raises(BackendFailure):
        broker.set_parent_control(1003, 1001, False, 90)
    assert_time_states_usable(states, now, used=24 * 3600 + 1800)
    assert (accounts.limit_type, accounts.daily_limit) == (old_limit_type, 0)
    assert (accounts.extension, accounts.daily_schedule, accounts.filter, preferences.load(1001)) == before
    assert extensions.calls == [(1001, False), (1001, True)]


def test_failed_enable_restores_disabled_time_state_through_the_bridge(monkeypatch):
    accounts, preferences, extensions = Accounts(), Preferences(), Extensions()
    accounts.limit_type, accounts.daily_limit = 0, 0
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions)
    now = broker._now()
    foreign = (int(now.timestamp()), 300)
    states = record_time_states(monkeypatch, accounts)
    set_filter = accounts.set_filter

    def fail_filter(uid, value):
        set_filter(uid, value)
        if value != (False, ("old.App",)):
            accounts.extension = foreign
            raise RuntimeError("filter failed after a native timer appeared")

    monkeypatch.setattr(accounts, "set_filter", fail_filter)
    with pytest.raises(BackendFailure):
        broker.set_parent_control(0, 1001, True, 30)

    assert_time_states_usable(states, now, used=0)
    assert (accounts.limit_type, accounts.daily_limit, accounts.extension) == (0, 0, (1, 2))
    assert not preferences.load(1001)["parent_control_enabled"]
    assert extensions.calls == [(1001, True), (1001, False)]


@pytest.mark.parametrize("terminated", (0, 1))
def test_grant_failure_restores_unrestricted_time_without_intermediate_lock(
        monkeypatch, terminated):
    accounts, preferences = Accounts(), Preferences()
    accounts.limit_type, accounts.daily_limit = 0, 12345
    accounts.extension, accounts.daily_schedule = (0, 0), (36000, 36001)
    states = record_time_states(monkeypatch, accounts)
    broker = make_broker(accounts=accounts, preferences=preferences,
                         running_apps=RunningApps(terminated=terminated))
    original = accounts.set_extension
    failed = False

    def write_then_fail(uid, value):
        nonlocal failed
        original(uid, value)
        if not failed:
            failed = True
            raise RuntimeError("one-shot grant failure after write")

    monkeypatch.setattr(accounts, "set_extension", write_then_fail)
    with pytest.raises(BackendFailure):
        broker.request_access(991, ":1.2", 1001, 1003, 900, False)
    assert_time_states_usable(states, broker._now(), used=90000)
    assert (accounts.limit_type, accounts.daily_limit, accounts.daily_schedule,
            accounts.extension) == (0, 12345, (36000, 36001), (0, 0))
    assert accounts.filter == ((False, ("/usr/bin/game", "org.example.Game")) if terminated
                               else (False, ("old.App",)))


def test_unverified_bridge_refuses_dependent_commit_and_recovers(
        monkeypatch, active_grant_transition):
    broker, accounts, preferences, extensions, states, now = active_grant_transition
    original = accounts.get_daily_schedule
    reads = 0

    def mismatched_bridge(uid):
        nonlocal reads
        reads += 1
        value = original(uid)
        return (1, 2) if reads == 2 else value

    monkeypatch.setattr(accounts, "get_daily_schedule", mismatched_bridge)
    with pytest.raises(BackendFailure):
        broker.set_parent_control(1003, 1001, False, 90)
    assert_time_states_usable(states, now, used=90000)
    assert ("set_extension", 1001, (0, 0)) not in accounts.events
    assert ("set_filter", 1001, (False, ("/usr/bin/game", "org.example.Game"))) not in accounts.events
    assert accounts.daily_schedule == (36000, 36001)
    assert preferences.load(1001)["parent_control_enabled"]
    assert extensions.calls == [(1001, False), (1001, True)]


def test_unverified_approval_preparation_does_not_change_filter_or_terminate(monkeypatch):
    accounts, running_apps = Accounts(), RunningApps(terminated=1)
    accounts.limit_type, accounts.extension = 0, (0, 0)
    original = accounts.get_daily_schedule
    reads = 0

    def mismatched_bridge(uid):
        nonlocal reads
        reads += 1
        value = original(uid)
        return (1, 2) if reads == 2 else value

    monkeypatch.setattr(accounts, "get_daily_schedule", mismatched_bridge)
    with pytest.raises(BackendFailure):
        make_broker(accounts=accounts, running_apps=running_apps).request_access(
            991, ":1.2", 1001, 1003, 900, False,
        )
    assert not any(call[0] == "terminate" for call in running_apps.calls)
    assert accounts.filter == (False, ("old.App",))
    assert not any(event[0] == "set_filter" and event[2] != accounts.filter
                   for event in accounts.events)
    assert (accounts.limit_type, accounts.daily_limit, accounts.extension) == (0, 3600, (0, 0))


def test_unverified_rollback_bridge_stays_an_error_and_refuses_later_time_writes(
        monkeypatch, active_grant_transition):
    broker, accounts, _preferences, _extensions, _states, _now = active_grant_transition
    original = accounts.set_filter
    rollback_reads = []

    def fail_commit(uid, value):
        original(uid, value)
        monkeypatch.setattr(accounts, "get_daily_schedule", lambda _uid: (1, 2))
        rollback_reads.append(len(accounts.events))
        raise RuntimeError("filter failed; rollback schedule cannot be verified")

    monkeypatch.setattr(accounts, "set_filter", fail_commit)
    with pytest.raises(RollbackFailure):
        broker.set_parent_control(1003, 1001, False, 90)
    recovery_writes = [event[0] for event in accounts.events[rollback_reads[0]:]
                       if event[0].startswith("set_")]
    assert recovery_writes == ["set_daily_schedule"]


def test_same_disabled_save_refuses_current_kiosk_grant_before_effects(active_grant_transition):
    broker, accounts, preferences, extensions, states, _now = active_grant_transition
    preferences.values[1001]["parent_control_enabled"] = False
    before = preferences.load(1001)
    with pytest.raises(BackendFailure):
        broker.set_parent_control(1003, 1001, False, 90)
    assert states == []
    assert extensions.calls == []
    assert preferences.load(1001) == before
    assert accounts.limit_type == 2


def test_ordinary_already_disabled_save_retains_expired_grant_without_bridge(monkeypatch):
    accounts = Accounts()
    accounts.limit_type = 0
    states = record_time_states(monkeypatch, accounts)
    broker = make_broker(accounts=accounts, extensions=Extensions())
    broker.set_parent_control(1003, 1001, False, 90)
    assert accounts.extension == (1, 2)
    assert accounts.daily_limit == 0
    assert all(state[0] == 0 for state in states)


def test_parent_disable_during_the_prompt_refuses_the_approval(active_grant_transition):
    broker, accounts, preferences, _extensions, _states, _now = active_grant_transition
    broker._authorizer.callback = lambda: broker.set_parent_control(1003, 1001, False, 90)
    with pytest.raises(AccessDenied, match="preferences changed"):
        broker.request_access(991, ":1.2", 1001, 1003, 300, False)
    assert not broker._authorizer.pending.admitted
    assert not preferences.load(1001)["parent_control_enabled"]
    assert (accounts.limit_type, accounts.extension) == (0, (0, 0))


def test_approval_waits_for_another_transaction_before_the_prompt():
    broker = make_broker()
    assert broker._acquire_request_lock("plasma-policy")
    threading.Timer(0.05, broker._release_request_lock).start()
    assert submit_request(broker, "kiosk")[1] == "approved"


@pytest.mark.parametrize("released", (True, False))
def test_approval_waits_for_another_transaction_after_the_prompt(monkeypatch, released):
    from oh_no_parent_control import core
    accounts = Accounts()
    broker = make_broker(accounts=accounts)
    if not released:
        monkeypatch.setattr(core, "TRANSACTION_WAIT_SECONDS", 0)

    def start_transaction():
        assert broker._acquire_request_lock("extension-monitor")
        if released:
            threading.Timer(0.05, broker._release_request_lock).start()

    broker._authorizer.callback = start_transaction
    if released:
        assert submit_request(broker, "kiosk")[1] == "approved"
        return
    with pytest.raises(Busy):
        submit_request(broker, "kiosk")
    assert not any(event[0].startswith("set_") for event in accounts.events)
    broker._release_request_lock()
    broker._authorizer.callback = None
    assert submit_request(broker, "kiosk")[1] == "approved"


@pytest.mark.parametrize("write", ("app-policy", "parent-control", "revoke"))
def test_parent_writes_wait_for_a_background_transaction(write):
    from oh_no_parent_control import core
    broker = make_broker()
    policy = broker.get_preferences(1003, 1001)
    actions = {
        "app-policy": lambda caller: broker.set_preferences(caller, 1001, policy),
        "parent-control": lambda caller: broker.set_parent_control(caller, 1001, True, 60),
        "revoke": lambda caller: broker.revoke_one_time_grant(caller, 1001),
    }
    lock = broker._request_lock
    waiting, errors = threading.Event(), []

    def acquire(**kwargs):
        # A background policy refresh must delay the parent's write, not refuse it.
        assert kwargs["timeout"] == core.TRANSACTION_WAIT_SECONDS
        waiting.set()
        return lock.acquire(**kwargs)

    def run():
        try:
            actions[write](1003)
        except Exception as error:
            errors.append(error)

    assert broker._acquire_request_lock()
    thread = threading.Thread(target=run)
    with mock.patch.object(broker, "_request_lock", mock.Mock(acquire=acquire, release=lock.release)):
        # The child is refused at once and never waits for the lock.
        with pytest.raises(AccessDenied):
            actions[write](1001)
        assert not waiting.is_set()
        thread.start()
        assert waiting.wait(5)
        broker._release_request_lock()
        thread.join(5)
    assert not thread.is_alive()
    assert errors == []


def test_parent_disable_cannot_interleave_with_admitted_approval(
        monkeypatch, active_grant_transition):
    # A parent save waits for the approval; without that wait it must refuse.
    monkeypatch.setattr("oh_no_parent_control.core.TRANSACTION_WAIT_SECONDS", 0)
    broker, accounts, preferences, extensions, states, now = active_grant_transition
    entered, release = threading.Event(), threading.Event()
    original = accounts.set_filter
    outcomes = []

    def hold_approved_filter(uid, value):
        original(uid, value)
        entered.set()
        assert release.wait(5), "approval worker was not released"

    def approve():
        try:
            outcomes.append(broker.request_access(991, ":1.2", 1001, 1003, 300, False))
        except Exception as error:
            outcomes.append(error)

    monkeypatch.setattr(accounts, "set_filter", hold_approved_filter)
    thread = threading.Thread(target=approve)
    thread.start()
    try:
        assert entered.wait(3)
        assert broker._authorizer.pending.admitted
        before = list(accounts.events)
        with pytest.raises(Busy):
            broker.set_parent_control(1003, 1001, False, 90)
        assert accounts.events == before
        assert extensions.calls == []
        assert preferences.load(1001)["parent_control_enabled"]
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert len(outcomes) == 1 and not isinstance(outcomes[0], Exception)
    assert outcomes[0][1] == "approved"
    # A fresh save after the approval owns the slot can safely clear its grant.
    broker.set_parent_control(1003, 1001, False, 90)
    assert (accounts.limit_type, accounts.extension) == (0, (0, 0))
    assert_time_states_usable(states, now, used=90000)


@pytest.mark.parametrize("rollback", (False, True))
def test_approval_cannot_snapshot_parent_disable_bridge_or_rollback(
        monkeypatch, active_grant_transition, rollback):
    monkeypatch.setattr("oh_no_parent_control.core.TRANSACTION_WAIT_SECONDS", 0)
    broker, accounts, preferences, _extensions, states, now = active_grant_transition
    entered, release = threading.Event(), threading.Event()
    original_type, original_filter = accounts.set_limit_type, accounts.set_filter
    bridge_writes = 0
    failed = False
    outcomes = []

    def hold_bridge(uid, value):
        nonlocal bridge_writes
        original_type(uid, value)
        if value == 1:
            bridge_writes += 1
            if bridge_writes == (2 if rollback else 1):
                entered.set()
                assert release.wait(5), "disable worker was not released"

    def fail_commit(uid, value):
        nonlocal failed
        original_filter(uid, value)
        if rollback and not failed:
            failed = True
            raise RuntimeError("one-shot disable failure")

    def disable():
        try:
            outcomes.append(broker.set_parent_control(1003, 1001, False, 90))
        except Exception as error:
            outcomes.append(error)

    monkeypatch.setattr(accounts, "set_limit_type", hold_bridge)
    monkeypatch.setattr(accounts, "set_filter", fail_commit)
    thread = threading.Thread(target=disable)
    thread.start()
    try:
        assert entered.wait(3)
        assert accounts.limit_type == 1
        before = list(accounts.events)
        with pytest.raises(Busy):
            broker.request_access(991, ":1.2", 1001, 1003, 300, False)
        assert accounts.events == before
        assert broker._authorizer.calls == []
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert len(outcomes) == 1
    if rollback:
        assert isinstance(outcomes[0], BackendFailure)
        assert preferences.load(1001)["parent_control_enabled"]
        assert accounts.limit_type == 2
    else:
        assert not isinstance(outcomes[0], Exception)
        assert not preferences.load(1001)["parent_control_enabled"]
        assert (accounts.limit_type, accounts.extension) == (0, (0, 0))
    assert broker.request_access(991, ":1.3", 1001, 1003, 300, False)[1] == "approved"
    assert accounts.limit_type == 2
    assert_time_states_usable(states, now, used=90000)


@pytest.mark.parametrize("surface", ("child", "kiosk"))
@pytest.mark.parametrize("duration, stage", [
    (300, "usage"),
    (300, "grant-store"),
    *((duration, stage) for duration in (0, 300) for stage in (
        "preflight", "get_limit_type", "get_daily_limit", "get_filter", "get_extension",
    )),
])
def test_departure_before_admission_has_no_effect_and_requires_fresh_authentication(
        monkeypatch, tmp_path, surface, duration, stage):
    accounts, preferences, auth = Accounts(), Preferences(), Authorizer()
    preferences.values[1001]["parent_control_enabled"] = True
    usage, apps = TimerUsage(), RunningApps()
    extensions = Extensions()
    store = GrantStore(tmp_path / "grants") if stage == "grant-store" else None
    broker = make_broker(auth, accounts, preferences, extensions=extensions,
                         timer_usage=usage, running_apps=apps, grant_store=store)
    operation, method = {
        "usage": (usage, "query_usage_as"),
        "preflight": (apps, "preflight"),
        "grant-store": (store, "load"),
    }.get(stage, (accounts, stage))
    original = getattr(operation, method)
    calls = 0
    cancel_at = 2 if stage in {"grant-store", "get_extension"} else 1

    def leave(*args):
        nonlocal calls
        value = original(*args)
        calls += 1
        if calls == cancel_at:
            assert not auth.pending.closed
            auth.pending.cancel()
        return value

    monkeypatch.setattr(operation, method, leave)
    first = submit_request(broker, surface, duration)
    assert first[1] == "cancelled"
    assert not auth.pending.admitted
    assert auth.pending.closed
    assert not any(event[0].startswith("set_") for event in accounts.events)
    assert not any(call[0] == "terminate" for call in apps.calls)
    assert extensions.calls == []
    if store is not None:
        assert not store.directory.exists()
    second = submit_request(broker, surface, duration)
    assert second[1] == "approved"
    assert first[0] != second[0]
    assert len(auth.calls) == 2
    assert sum(event[0] == "set_extension" for event in accounts.events) == 1
    assert extensions.calls == ([(1001, True)] if surface == "kiosk" else [])


@pytest.mark.parametrize("stage", ("preflight", "snapshots", "grant-store"))
@pytest.mark.parametrize("change", ("target", "approver", "preferences"))
@pytest.mark.parametrize("duration", (0, 300))
def test_slow_preflight_and_snapshots_revalidate_before_admission(
        monkeypatch, tmp_path, stage, change, duration):
    accounts, preferences, auth, apps = Accounts(), Preferences(), Authorizer(), RunningApps()
    store = GrantStore(tmp_path / "grants") if stage == "grant-store" else None
    broker = make_broker(auth, accounts, preferences, running_apps=apps, grant_store=store)
    operation, method = {
        "preflight": (apps, "preflight"),
        "snapshots": (accounts, "get_filter"),
        "grant-store": (store, "load"),
    }[stage]
    original = getattr(operation, method)
    calls = 0
    change_at = 2 if stage == "grant-store" else 1

    def change_selection(*args):
        nonlocal calls
        value = original(*args)
        calls += 1
        if calls == change_at:
            if change == "target":
                accounts.users[1001] = replace(accounts.users[1001], is_admin=True)
            elif change == "approver":
                accounts.users[1003] = replace(accounts.users[1003], username="new-parent")
            else:
                preferences.values[1001]["daily_time_limit_minutes"] += 1
        return value

    monkeypatch.setattr(operation, method, change_selection)
    with pytest.raises(AccessDenied):
        submit_request(broker, "kiosk", duration)
    assert not auth.pending.admitted
    assert auth.pending.closed
    assert not any(event[0].startswith("set_") for event in accounts.events)
    assert not any(call[0] == "terminate" for call in apps.calls)
    if store is not None:
        assert not store.directory.exists()


@pytest.mark.parametrize("surface", ("child", "kiosk"))
@pytest.mark.parametrize("fail_extension, terminated", ((False, 0), (True, 0), (True, 1)))
def test_departure_after_admission_finishes_original_transaction_or_rollback(
        monkeypatch, surface, fail_extension, terminated):
    accounts, preferences, auth = Accounts(), Preferences(), Authorizer()
    preferences.values[1001]["parent_control_enabled"] = True
    original_filter, original_extension = accounts.filter, accounts.extension
    apps = RunningApps(terminated=terminated)
    accounts.fail_extension = fail_extension
    broker = make_broker(auth, accounts, preferences, running_apps=apps)
    original = accounts.set_daily_limit

    def leave_after_admission(uid, value):
        assert auth.pending.admitted
        assert not auth.pending.admit()  # This approval cannot be consumed twice.
        auth.pending.cancel()
        # Later selections cannot alter the admitted request's immutable values.
        preferences.values[1001]["apps"] = {}
        return original(uid, value)

    monkeypatch.setattr(accounts, "set_daily_limit", leave_after_admission)
    if fail_extension:
        with pytest.raises(BackendFailure):
            submit_request(broker, surface)
        assert accounts.extension == original_extension
        expected_filter = (False, ("/usr/bin/game", "org.example.Game")) if terminated else original_filter
        assert accounts.filter == expected_filter
    else:
        assert submit_request(broker, surface)[1] == "approved"
        assert accounts.extension[1] == 300
        assert accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
        assert sum(event[0] == "set_extension" for event in accounts.events) == 1
    assert auth.pending.outcome == "approved"
    assert auth.pending.closed


@pytest.mark.parametrize("surface", ("child", "kiosk"))
def test_grant_preserves_extension_choices_outside_enabled_kiosk(surface):
    preferences, extensions = Preferences(), Extensions()
    preferences.values[1001]["parent_control_enabled"] = surface == "child"
    broker = make_broker(preferences=preferences, extensions=extensions)
    assert submit_request(broker, surface)[1] == "approved"
    assert extensions.calls == []


TRACKING_NOW = datetime(2026, 8, 30, 10, tzinfo=ZoneInfo("America/Los_Angeles"))
TRACKING_SECONDS = int(TRACKING_NOW.timestamp())
SAVED = SavedBalance(900)


@pytest.fixture
def tracked(tmp_path):
    tmp_path.chmod(0o700)
    accounts, preferences = Accounts(), Preferences()
    preferences.values[1001]["parent_control_enabled"] = True
    preferences.values[1001]["daily_time_limit_minutes"] = 30  # D = 1800 s without usage
    store = GrantStore(tmp_path / "grants")
    usage = mock.Mock(spec=TimerUsage)
    usage.query_usage.return_value = usage.query_usage_as.return_value = ()
    broker = make_broker(accounts=accounts, preferences=preferences, grant_store=store, timer_usage=usage)
    return accounts, store, broker


def seed_record(store, **fields):
    fixed = fields.get("fixed")
    if fixed is not None and "legacy_saved" not in fields and fixed.credit_seconds is None:
        credit = 0 if fixed.ended_by_pause else min(fixed.grant[1], MAX_SAVED_SECONDS)
        fields["fixed"] = replace(fixed, credit_seconds=credit)
    return store.write(replace(store.load(1001, "child"), **fields))


@pytest.fixture
def pause_transaction(saved_time_session, tmp_path, monkeypatch):
    state = saved_time_session
    state.store = GrantStore(tmp_path / "grants")
    state.running_apps = RunningApps()
    state.source = (state.epoch - 60, 660)
    state.destination = (state.source[0], 60 + TRANSFER_MARGIN_SECONDS)
    state.accounts.extension = state.source
    state.accounts.filter = (False, ("org.example.Game",))
    state.sessions.resolve.return_value = state.kiosk

    def restart():
        state.store = GrantStore(state.store.directory)
        state.broker = Broker(
            lambda: validate(valid_config()), Authorizer(resolve_session=state.sessions.resolve),
            state.accounts, state.preferences,
            timer_usage=state.usage, running_apps=state.running_apps, sessions=state.sessions,
            grant_store=state.store, now=state.clock, monotonic=state.monotonic, sleep=state.sleep,
        )

    def pause(revision, *, caller=991):
        return state.broker.pause_grant(caller, ":1.42", 1001, revision)

    def record():
        return state.store.load(1001, "child")

    def overlay_lock():
        state.sessions.resolve.return_value = state.child
        state.sessions.get.side_effect = lambda *_args, **_kwargs: state.sessions.resolve.return_value

        def lock(session_id, *, timeout_seconds):
            assert session_id == state.child.session_id and timeout_seconds > 0
            state.sessions.resolve.return_value = replace(state.child, locked=True)

        state.sessions.lock.side_effect = lock

    def read_extension(uid, *, deadline=None):
        if deadline is not None:
            assert 0 < deadline - state.monotonic() <= TRANSFER_MARGIN_SECONDS
        state.reads.append((state.elapsed(), deadline))
        return read(uid)

    def write_extension(uid, grant, *, deadline, wall_deadline):
        assert 0 < deadline - state.monotonic() <= TRANSFER_MARGIN_SECONDS
        assert state.clock().timestamp() < wall_deadline == sum(grant)
        assert record().intent.destination == grant
        state.writes.append((state.elapsed(), deadline))
        write(uid, grant)

    read, write = state.accounts.get_extension, state.accounts.set_extension
    state.reads, state.writes = [], []
    monkeypatch.setattr(state.accounts, "get_extension", read_extension)
    monkeypatch.setattr(state.accounts, "set_extension", write_extension)
    def use_up_daily():
        state.usage.query_usage.return_value = ((state.epoch - 240, state.epoch),)

    state.restart, state.pause, state.record = restart, pause, record
    state.overlay_lock, state.use_up_daily = overlay_lock, use_up_daily
    restart()
    return state


@pytest.mark.parametrize(("caller", "daily_left"), [(991, True), (991, False), (1001, False)])
@pytest.mark.parametrize("held", (0, 18 * 60))
def test_deferred_approval_adds_minutes_to_the_saved_grant_from_each_stopped_state(
        pause_transaction, caller, daily_left, held):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    if caller == 1001:
        state.sessions.resolve.return_value = state.child
    if not daily_left:
        state.use_up_daily()
    before = seed_record(state.store, saved=SavedBalance(held, held) if held else None)

    result = state.broker.request_deferred_access(caller, ":1.42", 1001, 1003, 20 * 60, False,
                                                  before.revision)

    assert (result.result_code, result.pause_error, result.saved_seconds) == ("saved", "", held + 20 * 60)
    request, = state.broker._authorizer.calls
    assert "The app choice applies when the saved time is used." in request[-1]
    # The prompt says how long the saved soft-app time keeps them allowed.
    paragraphs = request[-1].split("\n\n")
    if held:
        assert paragraphs[1:3] == ["✗ No added time for soft-blocked apps",
                                   "Soft-blocked apps stay allowed for the 18 minutes left."]
    else:
        assert paragraphs[1] == "✗ Soft-blocked not allowed"
        assert not any("stay allowed" in paragraph for paragraph in paragraphs)
    # Soft apps blocked: the saved soft-app time stays and gains nothing.
    assert state.record() == replace(before, revision=before.revision + 1,
                                     saved=SavedBalance(held + 20 * 60, held))
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    assert state.running_apps.calls == []
    state.sessions.lock.assert_not_called()


@pytest.mark.parametrize(("caller", "running"), [
    (991, "fixed"), (991, "fixed beside paused daily"), (991, "fixed behind ticking daily"),
    (991, "deadline"), (991, "ticking daily"), (991, "ticking daily beside saved"),
    (1001, "fixed"), (1001, "fixed behind ticking daily"), (1001, "deadline"), (1001, "ticking daily"),
    # Clearing this timer would lock the child out, although none of it can be saved.
    (991, "fixed without credit"), (1001, "fixed without credit"),
    (991, "fixed without credit beside paused daily"),
    # The card can lag behind GNOME, but a child in the overlay is at the desktop.
    (1001, "daily not counting yet"),
])
def test_deferred_approval_is_refused_before_the_prompt_while_a_timer_runs(pause_transaction, caller, running):
    state = pause_transaction
    if "daily" not in running:
        state.use_up_daily()
    desktop = counting(state, 90) if "ticking" in running else state.child
    state.sessions.resolve.return_value = desktop if caller == 1001 else state.kiosk
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (desktop,)
    if running.startswith("fixed"):
        before = seed_record(state.store, fixed=FixedGrant(
            state.source, sum(state.source), credit_seconds=0 if "without credit" in running else None))
    elif running == "deadline":
        before = seed_record(state.store, deadline=state.source)
    else:
        state.accounts.extension = (0, 0)
        before = seed_record(state.store, saved=SAVED if "saved" in running else None)
    extension = state.accounts.extension

    with pytest.raises(Stale, match="timer must be stopped"):
        state.broker.request_deferred_access(caller, ":1.42", 1001, 1003, 300, False, before.revision)

    assert state.broker._authorizer.calls == []
    assert state.record() == before and state.accounts.extension == extension
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    state.sessions.lock.assert_not_called()


def test_daily_use_that_starts_during_the_prompt_does_not_change_what_is_saved(pause_transaction):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    before = seed_record(state.store, saved=SAVED)

    def start_counting():
        state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (counting(state, 100),)
        state.sleep(30)

    state.broker._authorizer.callback = start_counting
    result = state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False, before.revision)
    assert (result.result_code, result.saved_seconds) == ("saved", SAVED.seconds + 300)
    assert state.record().saved == SavedBalance(SAVED.seconds + 300)


SETTINGS_SAVES = {
    "app limits": lambda state: state.broker.set_preferences(1003, 1001, state.preferences.load(1001)),
    "screen time": lambda state: state.broker.set_parent_control(1003, 1001, True, 2),
}


@pytest.mark.parametrize("save", SETTINGS_SAVES)
@pytest.mark.parametrize("mode, refusal", (("fixed", SoftAppsGrantRunning), ("deadline", SoftAppsDeadlineRunning)))
def test_settings_wait_while_soft_app_time_runs(pause_transaction, save, mode, refusal):
    state = pause_transaction
    state.broker._extensions = Extensions()
    end = state.epoch + 1  # The last second of soft-app time.
    if mode == "fixed":
        before = seed_record(state.store, fixed=FixedGrant(state.source, end))
    else:
        before = seed_record(state.store, deadline=state.source, deadline_soft_app_end=end)
    preferences = state.preferences.load(1001)
    account = (state.accounts.filter, state.accounts.extension)

    with pytest.raises(SoftAppsGrantRunning) as raised:
        SETTINGS_SAVES[save](state)

    assert type(raised.value) is refusal
    assert state.record() == before
    assert state.preferences.load(1001) == preferences
    assert (state.accounts.filter, state.accounts.extension) == account
    assert state.broker._extensions.calls == []


@pytest.mark.parametrize("save", SETTINGS_SAVES)
@pytest.mark.parametrize("grant", ("soft-app time ended", "no soft-app time", "saved with soft-app time"))
def test_settings_save_when_no_soft_app_time_runs(pause_transaction, save, grant):
    state = pause_transaction
    state.broker._extensions = Extensions()
    if grant == "saved with soft-app time":
        state.accounts.extension = (0, 0)
        seed_record(state.store, saved=SavedBalance(600, 300))
    else:
        # The one-time grant still runs; only its soft-app time has ended, if it had any.
        seed_record(state.store, fixed=FixedGrant(state.source, state.epoch if grant == "soft-app time ended" else 0))

    assert SETTINGS_SAVES[save](state)["parent_control_enabled"] is True
    assert grant_status(state).soft_app_seconds == (300 if grant == "saved with soft-app time" else 0)


@pytest.mark.parametrize("mode", ("deadline", "fixed"))
@pytest.mark.parametrize("left", (0, 300))
def test_grant_status_reports_the_soft_app_time_left_on_a_running_grant(pause_transaction, mode, left):
    state = pause_transaction
    end = state.epoch + left if left else 0
    if mode == "fixed":
        seed_record(state.store, fixed=FixedGrant(state.source, end))
    else:
        seed_record(state.store, deadline=state.source, deadline_soft_app_end=end)
    status = grant_status(state)
    assert (status.running_mode, status.soft_app_seconds) == (mode, left)
    state.sleep(100)
    assert grant_status(state).soft_app_seconds == max(0, left - 100)
    state.sleep(sum(state.source) - state.epoch - 100)
    status = grant_status(state)
    assert (status.running_mode, status.soft_app_seconds) == ("none", 0)


@pytest.mark.parametrize("soft", (0, 240))
def test_grant_status_reports_the_soft_app_time_a_saved_grant_starts_with(pause_transaction, soft):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    seed_record(state.store, saved=SavedBalance(600, soft))
    status = grant_status(state)
    assert (status.running_mode, status.saved_seconds, status.soft_app_seconds) == ("none", 600, soft)


@pytest.mark.parametrize("grant, app, expected", (
    ("soft-app time ended", "open", True), ("soft-app time ended", "none open", False),
    ("soft-app time ended", "unknown", False), ("soft-app time ended", "unknown lock", False),
    ("soft-app time ended", "at the desktop", False), ("soft-app time ended", "signed out", False),
    ("expired grant", "open", True), ("expired grant, no time left", "open", False),
    ("saved without soft-app time", "open", True), ("soft-app time left", "open", False),
    ("no soft-app time", "open", False), ("saved soft-app time", "open", False), ("no grant", "open", False),
))
def test_grant_status_reports_a_game_that_entering_the_desktop_would_close(pause_transaction, grant, app, expected):
    state = pause_transaction
    state.running_apps.running = OSError(PRIVATE_DIAGNOSTIC_INPUT) if app == "unknown" else app != "none open"
    locked = replace(state.child, locked=True)
    sessions = {"at the desktop": (state.child,), "signed out": ()}.get(app, (locked,))
    # The daily-use read comes first, then the lock read.
    state.sessions.for_user.side_effect = (
        [(locked,), RuntimeError(PRIVATE_DIAGNOSTIC_INPUT)] if app == "unknown lock"
        else lambda uid, **_kwargs: sessions if uid == 1001 else ())
    if grant == "expired grant, no time left":
        state.usage.query_usage.return_value = ((state.epoch - 300, state.epoch - 100),)
    fields = {
        "soft-app time ended": {"fixed": FixedGrant(state.source, state.epoch)},
        "expired grant": {"fixed": FixedGrant((state.epoch - 60, 60), state.epoch)},
        "expired grant, no time left": {"fixed": FixedGrant((state.epoch - 60, 60), state.epoch)},
        "saved without soft-app time": {"saved": SavedBalance(600)},
        "soft-app time left": {"fixed": FixedGrant(state.source, state.epoch + 30)},
        "no soft-app time": {"fixed": FixedGrant(state.source)},
        "saved soft-app time": {"saved": SavedBalance(600, 600)},
        "no grant": {},
    }[grant]
    state.accounts.extension = fields["fixed"].grant if "fixed" in fields else (0, 0)
    seed_record(state.store, **fields)
    assert grant_status(state).soft_app_open is expected
    # The broker looks for the app only when entering the locked desktop would close it.
    checked = (grant in ("soft-app time ended", "expired grant", "saved without soft-app time")
               and app not in ("at the desktop", "signed out", "unknown lock"))
    assert state.running_apps.calls == ([("has_running", 1001, ("/usr/bin/game",), ())] if checked else [])
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


@pytest.mark.parametrize("grant, app, expected", (
    ("soft-app time left", "open", 30), ("soft-app time left", "none open", 30),
    ("deadline soft-app time left", "none open", 30),
    ("soft-app time ended", "open", 0), ("no soft-app time", "open", 0),
    ("saved soft-app time", "open", 0), ("expired grant", "open", 0),
    ("previous account's grant", "open", 0),
))
def test_time_until_lock_is_the_soft_app_time_left_on_the_running_grant(pause_transaction, grant, app, expected):
    state = pause_transaction
    # Neither the next request's app choice nor the installed filter decides.
    state.preferences.update_request(1001, "900", 15, True)
    state.accounts.filter = (False, ())
    state.running_apps.running = app == "open"
    fields = {
        "soft-app time left": {"fixed": FixedGrant(state.source, state.epoch + 30)},
        "deadline soft-app time left": {"deadline": state.source, "deadline_soft_app_end": state.epoch + 30},
        "soft-app time ended": {"fixed": FixedGrant(state.source, state.epoch)},
        "no soft-app time": {"fixed": FixedGrant(state.source)},
        "saved soft-app time": {"saved": SavedBalance(600, 600)},
        "expired grant": {"fixed": FixedGrant((state.epoch - 60, 60), state.epoch)},
        # A replaced account's leftover record gives the new child no soft-app time.
        "previous account's grant": {"fixed": FixedGrant(state.source, state.epoch + 30), "username": "previous"},
    }[grant]
    if "saved" in fields:
        state.accounts.extension = (0, 0)
    elif "fixed" in fields:
        state.accounts.extension = fields["fixed"].grant
    seed_record(state.store, **fields)
    assert state.broker.get_own_soft_app_lock_end(1001) == (state.epoch + expected if expected else 0)
    # An open app changes nothing, so the broker does not look for one.
    assert state.running_apps.calls == []
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    if expected:
        # The capsule on Approved time counts the same soft-app time.
        assert grant_status(state).soft_app_seconds == expected


def test_time_until_lock_discards_a_read_if_maintenance_follows_a_broker_write(pause_transaction, saved_time_events):
    state = pause_transaction
    record = seed_record(state.store, fixed=FixedGrant(state.source, state.epoch + 30))
    read_live = state.broker._read_live_grant

    def commit_then_read(uid):
        with state.broker._transaction("parent-control-save"):
            pass
        with state.broker._transaction("plasma-policy"):
            pass
        return read_live(uid)

    with (mock.patch.object(state.broker, "_read_live_grant", side_effect=commit_then_read),
          pytest.raises(Busy)):
        state.broker.get_own_soft_app_lock_end(1001)
    assert state.record() == record
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    saved_time_events(("core.time-status-busy", {
        "query": "soft-app-lock", "reason": "transaction-revision", "transaction": "other",
    }))


@pytest.mark.parametrize(("query", "policies", "repeated"), (
    ("soft-app-lock", ("plasma-policy",), False),
    ("grant-status", ("plasma-policy", "snap-policy"), False),
    ("grant-status", ("plasma-policy",), True),
    ("legacy-estimate", ("plasma-policy",), False),
))
def test_status_resamples_only_once_after_completed_policy_maintenance(
        pause_transaction, saved_time_events, query, policies, repeated):
    state = pause_transaction
    broker = state.broker
    end = state.epoch + 30
    before = seed_record(state.store, fixed=FixedGrant(state.source, end))
    if query == "soft-app-lock":
        owner, sample = broker, "_read_live_grant"
    else:
        owner, sample = state.usage, "query_usage"
    original = getattr(owner, sample)
    overlapped = False

    def read():
        if query == "soft-app-lock":
            return broker.get_own_soft_app_lock_end(1001)
        if query == "grant-status":
            return state.epoch + grant_status(state).soft_app_seconds
        return broker.get_time_status(1001, 1001, 300)

    def read_during_maintenance(*args, **kwargs):
        nonlocal overlapped
        if repeated or not overlapped:
            for policy in policies:
                with broker._transaction(policy):
                    overlapped = True
        return original(*args, **kwargs)

    with mock.patch.object(owner, sample, side_effect=read_during_maintenance) as sampled:
        if repeated or query == "legacy-estimate":
            with pytest.raises(Busy):
                read()
        else:
            assert read() == end
    assert sampled.call_count == (1 if query == "legacy-estimate" else 2)
    assert state.record() == before and state.writes == []
    if repeated:
        saved_time_events(("core.time-status-busy", {
            "query": "grant-status", "reason": "transaction-revision", "transaction": policies[-1],
        }))
    else:
        assert "core.time-status-busy" not in saved_time_events()


def test_time_until_lock_leaves_a_replacement_accounts_grant_intact(pause_transaction):
    state = pause_transaction
    uid = 1001
    load_record = state.store.load_record
    replacement = None

    def replace_account_then_read(target_uid):
        nonlocal replacement
        with state.broker._transaction("test"):
            state.accounts.users[uid] = replace(state.accounts.users[uid], username="replacement")
            empty = state.store.clear(uid, "replacement")
            replacement = state.store.write(replace(empty, fixed=FixedGrant(
                state.source, state.epoch + 30, credit_seconds=300)))
        return load_record(target_uid)

    with (mock.patch.object(state.store, "load_record", side_effect=replace_account_then_read),
          pytest.raises(Busy)):
        state.broker.get_own_soft_app_lock_end(uid)

    assert replacement is not None
    state.broker.recover_grant(uid)
    assert load_record(uid) == replacement
    assert state.accounts.extension == state.source


STRICT = ("/usr/bin/game", "org.example.Game")  # The saved hard and soft blocks.


@pytest.mark.parametrize("entry", ("EnterDesktop", "PrepareOwnSession"))
@pytest.mark.parametrize("soft_app_time", ("ended", "left", "none"))
def test_session_entry_closes_soft_apps_only_after_soft_app_time_ends(pause_transaction, soft_app_time, entry):
    state = pause_transaction
    end = {"ended": state.epoch, "left": state.epoch + 1, "none": 0}[soft_app_time]
    before = seed_record(state.store, fixed=FixedGrant(state.source, end))
    closes = soft_app_time == "ended"

    if entry == "EnterDesktop":
        assert state.broker.enter_desktop(0, 1001)
    else:
        assert state.broker.prepare_own_session(1001) is closes

    assert state.accounts.filter == (False, STRICT if closes else ("org.example.Game",))
    assert state.running_apps.calls == (
        [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())] if closes else [])
    assert [event for event in state.accounts.events if event[0] == "confirm_blocked"] == (
        [("confirm_blocked", 1001, STRICT, ())] if closes else [])
    # The one-time grant keeps running.
    assert state.record() == before and state.accounts.extension == state.source


def test_session_entry_closes_apps_only_once_the_blocks_are_enforced(pause_transaction):
    """Reloaded rules take effect later; an app closed before that could start again."""
    state = pause_transaction
    state.running_apps.events = state.accounts.events
    patterns = ("/usr/bin/game-*",)
    state.preferences.values[1001]["apps"]["soft.desktop"]["patterns"] = list(patterns)
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))

    def delay_confirmation(uid, targets, patterns):
        confirm(uid, targets, patterns)
        state.sleep(1)

    confirm = state.accounts.confirm_blocked
    with mock.patch.object(state.accounts, "confirm_blocked", side_effect=delay_confirmation):
        assert state.broker.enter_desktop(0, 1001)

    names = [event[0] for event in state.accounts.events]
    assert names.index("set_filter") < names.index("confirm_blocked") < names.index("terminate_apps")
    assert ("confirm_blocked", 1001, STRICT, patterns) in state.accounts.events
    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, patterns)


@pytest.mark.parametrize("change", ("account", "role", "record", "grant", "filter", "preference"))
def test_session_entry_rejects_state_that_changed_during_the_refusal_probe(pause_transaction, change):
    state = pause_transaction
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    replacement_filter = (False, ("/usr/bin/different",))

    def changed(uid, _targets, _patterns):
        if change == "account":
            state.accounts.users[uid] = replace(state.accounts.users[uid], username="replacement")
        elif change == "role":
            state.accounts.users[uid] = replace(state.accounts.users[uid], is_admin=True)
        elif change == "record":
            seed_record(state.store, fixed=FixedGrant(state.source, state.epoch + 120))
        elif change == "grant":
            state.accounts.extension = (state.epoch, 120)
        elif change == "filter":
            state.accounts.filter = replacement_filter
        else:
            state.preferences.values[uid]["apps"]["soft.desktop"]["state"] = "allowed"

    with (mock.patch.object(state.accounts, "confirm_blocked", side_effect=changed),
          pytest.raises(AccessDenied if change in ("account", "role") else Stale)):
        state.broker.enter_desktop(0, 1001)

    assert state.running_apps.calls == [("preflight", 1001, STRICT, ())]
    assert state.accounts.filter == (replacement_filter if change == "filter" else (False, STRICT))


@pytest.mark.parametrize(("time", "failure"), (
    ("daily", "confirmation"), ("grant", "apply"), ("grant", "readback"),
    ("grant", "post-probe readback"), ("grant", "close"),
))
def test_app_failure_is_reported_and_retried_when_the_child_enters_with_time(pause_transaction, time, failure):
    state = pause_transaction
    if time == "daily":
        state.accounts.extension = (state.epoch - 60, 60)
    else:
        state.use_up_daily()
    seed_record(state.store, fixed=FixedGrant(state.accounts.extension, state.epoch))
    problem = ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)
    probe_completed = False
    read_filter = state.accounts.get_filter
    set_filter = state.accounts.set_filter

    def confirm(*_args):
        nonlocal probe_completed
        probe_completed = True
        if failure == "confirmation":
            raise problem

    def read(uid):
        if failure == "readback" or (failure == "post-probe readback" and probe_completed):
            raise problem
        return read_filter(uid)

    def apply(uid, value):
        if failure == "apply":
            raise problem
        set_filter(uid, value)

    set_close_failure = mock.patch.object(state.running_apps, "error", problem if failure == "close" else None)
    with (mock.patch.object(state.accounts, "set_filter", side_effect=apply), set_close_failure,
          mock.patch.object(state.accounts, "confirm_blocked", side_effect=confirm),
          mock.patch.object(state.accounts, "get_filter", side_effect=read), mock.patch(FAILURE_SINK) as reported):
        assert state.broker.enter_desktop(0, 1001)
    reported.assert_called_once()
    effects = [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.running_apps.calls == effects
    assert state.accounts.filter == (False, ("org.example.Game",) if failure == "apply" else STRICT)

    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()  # The desktop is open, with no call from the child panel.
    state.sleep(30)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.accounts.filter == (False, STRICT)
    assert state.running_apps.calls == effects * 2
    assert ("confirm_blocked", 1001, STRICT, ()) in state.accounts.events
    state.sleep(30)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.running_apps.calls == effects * 2
    state.sessions.lock.assert_not_called()
    assert not state.writes


def test_app_retry_survives_restart_and_reports_a_continuing_failure_once(pause_transaction):
    state = pause_transaction
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    state.running_apps.error = OSError(PRIVATE_DIAGNOSTIC_INPUT)
    with mock.patch(FAILURE_SINK) as reported:
        assert state.broker.enter_desktop(0, 1001)
        for _ in range(2):
            state.sleep(30)
            state.broker.apply_soft_app_ends()
            state.broker.retry_session_entries()
    reported.assert_called_once()
    effects = [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.running_apps.calls == effects * 3
    state.restart()
    state.broker.recover_grants_at_startup()
    state.running_apps.error = None
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    state.sleep(30)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.running_apps.calls == effects * 4
    assert state.accounts.extension == state.source and not state.writes
    state.sessions.lock.assert_not_called()


def test_app_retry_at_startup_after_the_grant_expires_before_the_first_desktop_sample(pause_transaction):
    state = pause_transaction
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    with mock.patch.object(state.running_apps, "error", OSError(PRIVATE_DIAGNOSTIC_INPUT)):
        assert state.broker.enter_desktop(0, 1001)
    state.sleep(601)
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    state.running_apps.calls.clear()
    state.restart()
    state.broker.recover_grants_at_startup()
    for _ in range(2):
        state.broker.apply_soft_app_ends()
        state.broker.retry_session_entries()
    assert state.running_apps.calls == [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.accounts.extension == state.source and not state.writes
    state.sessions.lock.assert_not_called()


@pytest.mark.parametrize("change", ("approval", "soft time", "pause", "revoke", "rules", "sign out", "account"))
def test_app_retry_respects_changes_since_entry(pause_transaction, change):
    state = pause_transaction
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    with mock.patch.object(state.running_apps, "error", OSError(PRIVATE_DIAGNOSTIC_INPUT)):
        assert state.broker.enter_desktop(0, 1001)
    state.running_apps.calls.clear()
    if change in ("approval", "soft time"):
        state.accounts.extension = (state.epoch, 900)
        end = state.epoch + 300 if change == "soft time" else 0
        seed_record(state.store, fixed=FixedGrant(state.accounts.extension, end))
    elif change == "pause":
        state.accounts.extension = (state.epoch - 60, 60)
        seed_record(state.store, fixed=FixedGrant(state.accounts.extension, ended_by_pause=True),
                    saved=SavedBalance(600))
    elif change == "revoke":
        state.accounts.extension = (0, 0)
        seed_record(state.store, fixed=None)
    elif change == "rules":
        state.preferences.values[1001]["apps"] = {}
        state.accounts.filter = (False, ())
    elif change == "sign out":
        state.sessions.resolve.return_value = replace(state.child, active=False, state="closing")
    else:
        state.accounts.users[1001] = replace(state.accounts.users[1001], username="replacement")
    grant, policy = state.accounts.extension, state.accounts.filter
    state.sleep(30)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.running_apps.calls == []
    assert (state.accounts.extension, state.accounts.filter) == (grant, policy)
    state.sessions.lock.assert_not_called()
    assert not state.writes


@pytest.mark.parametrize("fault", (None, "lookup", "confirmation"))
def test_background_entry_rechecks_the_desktop_before_closure(pause_transaction, saved_time_events, fault):
    state = pause_transaction
    expired = state.accounts.extension = (state.epoch - 60, 60)
    before = seed_record(state.store, fixed=FixedGrant(expired, ended_by_pause=True), saved=SAVED)
    state.broker.apply_soft_app_ends()
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    state.broker.apply_soft_app_ends()
    stopped = TimeoutError(PRIVATE_DIAGNOSTIC_INPUT) if fault == "lookup" else ()
    confirmation = OSError(PRIVATE_DIAGNOSTIC_INPUT) if fault == "confirmation" else state.accounts.confirm_blocked

    with (mock.patch.object(state.sessions, "for_user", side_effect=((state.child,), stopped)) as rechecked,
          mock.patch.object(state.accounts, "confirm_blocked", side_effect=confirmation)):
        state.broker.retry_session_entries()

    assert rechecked.call_count == 2
    assert state.running_apps.calls == [("preflight", 1001, STRICT, ())]
    assert state.accounts.filter == (False, STRICT) and state.record() == before
    assert not state.writes
    if fault == "lookup":
        events = saved_time_events()
        assert "core.session-entry-desktop-closed" not in events and "runtime.fault" in events
    else:
        events = saved_time_events(("core.session-entry-desktop-closed", {}))
        assert ("runtime.fault" in events) == (fault == "confirmation")


def retry_across_soft_deadline(state, seconds):
    live_grant = state.broker._read_live_grant
    reads = 0

    def cross_deadline(uid):
        nonlocal reads
        reads += 1
        if reads == 2:
            state.sleep(seconds)
        return live_grant(uid)

    with mock.patch.object(state.broker, "_read_live_grant", side_effect=cross_deadline):
        state.broker.retry_session_entries()
    assert state.elapsed() >= seconds


@pytest.mark.parametrize("delay", (
    "busy", "slow read", "before child", "after child", "unlock during scan", "other locked desktop",
))
def test_app_retry_uses_the_childs_unlock_observation_at_the_soft_deadline(pause_transaction, delay):
    state = pause_transaction
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch + 30))
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    if delay not in ("busy", "slow read"):
        scan = state.sessions.for_user.side_effect
        retained = ()
        if delay == "other locked desktop":
            other = local_session("retained", 1001, service="gdm-password", desktop="gnome",
                                  active=False, locked=True, state="online")
            retained = (other,)
            seed_record(state.store, entry_app_retry=state.source, entry_app_retry_policy="hard",
                        entry_app_retry_session=(other.session_id, other.started_monotonic))

        def slow_scan(uid, **bounds):
            if uid is not None:
                return scan(uid, **bounds) + (retained if uid == 1001 else ())
            # Reading a different desktop crosses the deadline.
            if delay == "before child":
                state.sleep(30)
            child, = scan(uid, **bounds)
            observed = replace(child, observed_at_epoch=state.clock().timestamp())
            if delay in ("unlock during scan", "other locked desktop"):
                # The child was locked at the first read. GDM releases the
                # desktop after expiry, before the targeted lock check.
                observed = replace(observed, locked=True)
                state.sleep(31)
            elif delay == "after child":
                state.sleep(30)
            return (observed, *retained)

        with mock.patch.object(state.sessions, "for_user", side_effect=slow_scan):
            state.broker.apply_soft_app_ends()
            state.broker.retry_session_entries()
    else:
        state.broker.apply_soft_app_ends()
    if delay == "busy":
        with mock.patch.object(state.broker, "_acquire_request_lock", return_value=False):
            state.broker.retry_session_entries()
        state.sleep(30)
    elif delay == "slow read":
        retry_across_soft_deadline(state, 30)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    if delay in ("before child", "unlock during scan", "other locked desktop"):
        state.sessions.lock.assert_not_called()
        assert not state.sessions.resolve.return_value.locked
        assert state.record().entry_app_retry is None
        assert state.running_apps.calls == [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    else:
        state.sessions.lock.assert_called_once()
        assert state.sessions.resolve.return_value.locked and not state.running_apps.calls
    assert state.accounts.filter == (False, STRICT) and not state.writes


@pytest.mark.parametrize("scenario", ("sampled lock", "quick unlock", "storage unavailable"))
def test_unlock_after_a_failed_gdm_entry_check_closes_apps_without_relocking(pause_transaction, scenario):
    state = pause_transaction
    state.child = replace(state.child, service="gdm-password", desktop="gnome")
    state.overlay_lock()
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.sessions.resolve.return_value.locked
    if scenario == "quick unlock":
        # Complete one successful unlock. The next lock and unlock happen
        # between passes, so both desktop samples show an unlocked session.
        assert state.broker.enter_desktop(0, 1001)
        state.sessions.resolve.return_value = state.child
        state.broker.apply_soft_app_ends()
        state.broker.retry_session_entries()
        state.running_apps.calls.clear()
        state.sessions.resolve.return_value = replace(state.child, locked=True)
        state.broker.note_session_unavailable(state.child.path)
    # GDM can release the desktop despite an error in the account step.
    with (mock.patch.object(state.broker, "_read_daily_use", side_effect=BackendFailure("unavailable")),
          pytest.raises(BackendFailure)):
        state.broker.enter_desktop(0, 1001)
    assert state.running_apps.calls == []
    state.sessions.resolve.return_value = state.child
    if scenario == "storage unavailable":
        get_user = state.accounts.get_user

        def fail_preflight(uid):
            if state.running_apps.calls and state.running_apps.calls[-1][0] == "terminate":
                raise OSError("account service unavailable")
            return get_user(uid)

        with (mock.patch.object(state.running_apps, "error", OSError(PRIVATE_DIAGNOSTIC_INPUT)),
              mock.patch(FAILURE_SINK) as reported):
            for fault in (mock.patch.object(state.accounts, "get_user", side_effect=fail_preflight),
                          mock.patch.object(state.store, "write", side_effect=GrantStoreError("write unavailable"))):
                with fault as write:
                    state.broker.apply_soft_app_ends()
                    state.broker.retry_session_entries()
                assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
                state.running_apps.calls.clear()
                state.sleep(30)
        write.assert_called_once()
        reported.assert_called_once()
    for _ in range(2):
        state.sleep(30)
        state.broker.apply_soft_app_ends()
        state.broker.retry_session_entries()
    assert state.running_apps.calls == [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    state.sessions.lock.assert_called_once()
    assert not state.sessions.resolve.return_value.locked and not state.writes


@pytest.mark.parametrize(("time", "confirmation"), (
    ("last daily second", "works"), ("last grant second", "fails"), ("unavailable", "works"),
    ("unavailable", "fails"),
))
def test_desktop_entry_rechecks_usable_time_after_the_app_check(pause_transaction, time, confirmation):
    state = pause_transaction
    if time == "last daily second":
        state.accounts.extension = (state.epoch - 60, 60)
        state.usage.query_usage.return_value = ((state.epoch - 119, state.epoch),)
        state.sessions.for_user.side_effect = None
        state.sessions.for_user.return_value = (counting(state, 100, locked=True),)
    elif time == "last grant second":
        state.accounts.extension = (state.epoch - 60, 61)
        state.use_up_daily()
    seed_record(state.store, fixed=FixedGrant(state.accounts.extension, state.epoch))

    def check_blocks(*_args):
        state.sleep(1)
        if time == "unavailable":
            state.usage.query_usage.side_effect = OSError("the time sample is unavailable")
        if confirmation == "fails":
            raise ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)

    with mock.patch.object(state.accounts, "confirm_blocked", side_effect=check_blocks):
        if time == "unavailable":
            with pytest.raises(BackendFailure, match="completed usage is unavailable"):
                state.broker.enter_desktop(0, 1001)
        else:
            assert state.broker.enter_desktop(0, 1001) is False
    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())


@pytest.mark.parametrize("grant_expires_during_closure", (False, True))
def test_entry_closes_apps_if_soft_app_time_ends_during_the_final_time_read(
        pause_transaction, grant_expires_during_closure):
    state = pause_transaction
    state.accounts.extension = (state.epoch - 60, 62)
    seed_record(state.store, fixed=FixedGrant(state.accounts.extension, state.epoch + 1))
    state.use_up_daily()
    used = state.usage.query_usage.return_value
    reads = 0

    def read_usage(*_args, **_kwargs):
        nonlocal reads
        reads += 1
        if reads == 2:
            state.sleep(1)
        return used

    def confirm(*_args):
        assert state.elapsed() == 1
        if grant_expires_during_closure:
            state.sleep(1)

    state.usage.query_usage.side_effect = read_usage
    with mock.patch.object(state.accounts, "confirm_blocked", side_effect=confirm) as blocked:
        assert state.broker.enter_desktop(0, 1001) is not grant_expires_during_closure
    blocked.assert_called_once_with(1001, STRICT, ())
    assert reads == 3
    assert state.running_apps.calls == [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.accounts.filter == (False, STRICT)


@pytest.mark.parametrize("app", ("none open", "open", "unknown"))
def test_soft_app_end_restores_blocks_and_locks_the_desktop(pause_transaction, saved_time_events, app):
    state = pause_transaction
    state.overlay_lock()
    state.running_apps.running = {"none open": False, "open": True,
                                  "unknown": OSError(PRIVATE_DIAGNOSTIC_INPUT)}[app]
    before = seed_record(state.store, fixed=FixedGrant(state.source, state.epoch + 20))

    # The pass wakes for an end time less than 30 seconds away.
    assert state.broker.apply_soft_app_ends() == 20
    state.sessions.lock.assert_not_called()
    state.sleep(20)
    assert state.broker.apply_soft_app_ends() is None

    assert state.accounts.filter == (False, STRICT)
    state.sessions.lock.assert_called_once()
    # The lock comes whether a game is open or not, so the broker does not look for one.
    assert state.running_apps.calls == []
    # Open apps stay open behind the lock, and the one-time grant keeps running.
    assert state.record() == before and state.accounts.extension == state.source
    # Each end time applies once.
    state.sleep(30)
    assert state.broker.apply_soft_app_ends() is None
    state.sessions.lock.assert_called_once()
    saved_time_events(("grant.lock", {"operation": "soft-app-end", "surface": "other", "outcome": "locked"}),
                      ("core.soft-app-end", {"outcome": "locked"}))


def test_soft_app_end_locks_and_restores_other_apps_when_snap_fails(pause_transaction, monkeypatch):
    state = pause_transaction
    state.overlay_lock()
    state.preferences.values[1001]["apps"]["game.desktop"]["targets"] = ["/snap/bin/firefox"]
    state.accounts.filter = (False, ("/snap/bin/firefox",))
    monkeypatch.setattr(state.broker, "_has_snap_policy", True)
    monkeypatch.setattr(state.accounts, "sync_snap_policy",
                        mock.Mock(side_effect=ExecutionPolicyError("Snap unavailable")), raising=False)
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    with mock.patch(FAILURE_SINK) as reported:
        assert state.broker.apply_soft_app_ends() is None
        state.sessions.resolve.return_value = state.child
        state.sleep(30)
        assert state.broker.apply_soft_app_ends() is None
    reported.assert_called_once()
    state.sessions.lock.assert_called_once()
    assert state.accounts.filter == (False, ("/snap/bin/firefox", "/usr/bin/game"))


def test_soft_app_end_skips_a_signed_out_desktop_before_locking_the_fresh_sign_in(pause_transaction):
    state = pause_transaction
    state.child = replace(state.child, started_monotonic=2)
    state.overlay_lock()
    closing = local_session("previous", state.child.uid, active=False, state="closing")
    state.sessions.for_user.side_effect = None
    state.sessions.for_user.return_value = (closing, state.child)
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))

    assert state.broker.apply_soft_app_ends() is None
    assert state.accounts.filter == (False, STRICT)
    state.sessions.lock.assert_called_once()
    assert state.sessions.lock.call_args.args == (state.child.session_id,)
    assert state.sessions.resolve.return_value.locked
    assert state.running_apps.calls == []


@pytest.mark.parametrize("failure, closed", (("request-failed", 1), ("lock-unconfirmed", 1),
                                              ("lock-unconfirmed", 0), ("replacement", 1)))
def test_soft_app_end_closes_the_apps_when_the_lock_is_not_confirmed(
        pause_transaction, saved_time_events, failure, closed):
    state = pause_transaction
    state.overlay_lock()
    if failure == "request-failed":
        state.sessions.lock.side_effect = OSError(PRIVATE_DIAGNOSTIC_INPUT)
    elif failure == "replacement":
        state.sessions.get.side_effect = None
        state.sessions.get.return_value = replace(state.child, started_monotonic=2, locked=True)
    else:
        state.sessions.lock.side_effect = None
    state.running_apps.terminated = closed  # With no app open there is nothing to close.
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))

    with mock.patch(FAILURE_SINK) as reported:
        assert state.broker.apply_soft_app_ends() is None
        state.sleep(30)
        assert state.broker.apply_soft_app_ends() is None
    reported.assert_not_called()

    assert state.accounts.filter == (False, STRICT)
    assert state.running_apps.calls == [("terminate", 1001, STRICT, ())]
    outcome = "request-failed" if failure == "request-failed" else "lock-unconfirmed"
    saved_time_events(("grant.lock", {"operation": "soft-app-end", "surface": "other", "outcome": outcome}),
                      ("core.soft-app-end", {"outcome": "closed"}))


def test_a_failed_soft_app_end_is_reported_and_tried_again_on_the_next_pass(pause_transaction):
    state = pause_transaction
    state.overlay_lock()
    state.sessions.lock.side_effect = OSError(PRIVATE_DIAGNOSTIC_INPUT)
    state.running_apps.error = OSError(PRIVATE_DIAGNOSTIC_INPUT)
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch))
    attempt = [("terminate", 1001, STRICT, ())]

    with mock.patch(FAILURE_SINK) as reported:
        assert state.broker.apply_soft_app_ends() is None
    reported.assert_called_once()
    assert state.accounts.filter == (False, STRICT) and state.running_apps.calls == attempt

    state.running_apps.error = None
    assert state.broker.apply_soft_app_ends() is None
    assert state.broker.apply_soft_app_ends() is None
    assert state.running_apps.calls == attempt * 2


@pytest.mark.parametrize("change, locks", (
    ("desktop entry", 0), ("desktop entry while the pass waits", 0),
    ("reissued grant", 1), ("reissued grant while the pass waits", 1),
))
def test_each_soft_app_end_locks_at_most_once(pause_transaction, change, locks):
    state = pause_transaction
    state.overlay_lock()
    seed_record(state.store, fixed=FixedGrant(state.source, state.epoch + 20))
    assert state.broker.apply_soft_app_ends() == 20
    state.sleep(20)

    def commit_change():
        if change.startswith("desktop entry"):
            # The pass runs late, as after a suspend, and the child enters first.
            assert state.broker.enter_desktop(0, 1001)
        else:
            # A daily-limit edit reissues the grant with the same soft-app end.
            reissued = state.accounts.extension = (state.source[0], state.source[1] + 60)
            seed_record(state.store, fixed=FixedGrant(reissued, state.epoch + 20))

    if change.endswith("while the pass waits"):
        acquire = state.broker._acquire_request_lock

        def commit_change_first(kind, **kwargs):
            if kind == "soft-app-end":
                commit_change()
            return acquire(kind, **kwargs)

        with mock.patch.object(state.broker, "_acquire_request_lock", side_effect=commit_change_first):
            assert state.broker.apply_soft_app_ends() is None
    else:
        if change == "reissued grant":
            assert state.broker.apply_soft_app_ends() is None
        commit_change()
    assert state.broker.apply_soft_app_ends() is None
    assert state.sessions.lock.call_count == locks


@pytest.mark.parametrize("change", (
    "new approval", "approval with soft apps blocked", "pause", "revoke", "rest of the day with soft apps blocked"))
def test_a_change_before_the_pass_gets_the_lock_wins_over_its_soft_app_end(
        pause_transaction, saved_time_events, change):
    state = pause_transaction
    state.overlay_lock()
    rest_of_day = change.startswith("rest of the day")
    seed_record(state.store, **({"deadline": state.source, "deadline_soft_app_end": state.epoch} if rest_of_day
                                else {"fixed": FixedGrant(state.source, state.epoch)}))
    renewed = (state.epoch, 1200)
    acquire = state.broker._acquire_request_lock

    def commit_change_first(*args, **kwargs):
        # Soft-app time has just ended, so an approval with soft apps blocked leaves none.
        if rest_of_day:
            # Rest of the day approved again issues a new grant with the same end.
            reissued = state.accounts.extension = (state.epoch, sum(state.source) - state.epoch)
            seed_record(state.store, deadline=reissued, deadline_soft_app_end=0)
        elif change == "pause":
            paused = state.accounts.extension = (state.source[0], 60)  # Cut over now.
            seed_record(state.store, fixed=FixedGrant(paused, ended_by_pause=True, credit_seconds=0),
                        saved=SavedBalance(600))
        elif change == "revoke":
            state.accounts.extension = (0, 0)
            seed_record(state.store, fixed=None)
        else:
            state.accounts.extension = renewed
            seed_record(state.store, fixed=FixedGrant(
                renewed, state.epoch + 600 if change == "new approval" else 0))
        state.changed = state.record()
        return acquire(*args, **kwargs)

    with mock.patch.object(state.broker, "_acquire_request_lock", side_effect=commit_change_first):
        assert state.broker.apply_soft_app_ends() is None

    assert state.record() == state.changed
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    assert state.running_apps.calls == []
    state.sessions.lock.assert_not_called()
    # The next pass waits for the new approval's own end time.
    assert state.broker.apply_soft_app_ends() == (600 if change == "new approval" else None)
    saved_time_events(("core.soft-app-end", {"outcome": "superseded"}))


def test_soft_app_end_at_midnight_applies_after_expiry_retires_rest_of_the_day(pause_transaction):
    state = pause_transaction
    state.overlay_lock()
    # Rest of the day with soft apps allowed ends both at midnight, and the
    # desktop locks then with no game open.
    grant = state.accounts.extension = (state.epoch - 60, 80)
    seed_record(state.store, deadline=grant, deadline_soft_app_end=sum(grant))
    assert state.broker.apply_soft_app_ends() == 20
    state.sleep(20)
    # A status read retires the expired grant's tracking before the pass runs.
    state.broker.get_grant_status(1003, 1001, schedule_recovery=lambda _uid: None)
    assert state.record().deadline is None

    assert state.broker.apply_soft_app_ends() is None
    assert state.accounts.filter == (False, STRICT)
    state.sessions.lock.assert_called_once()


@pytest.mark.parametrize("grant", ("running", "ended with it"))
def test_a_restarted_broker_applies_a_soft_app_end_that_passed_while_it_was_stopped(pause_transaction, grant):
    state = pause_transaction
    state.overlay_lock()
    if grant == "running":
        seed_record(state.store, fixed=FixedGrant(state.source, state.epoch - 10))
    else:
        # Rest of the day with soft apps allowed, with the broker stopped across midnight.
        expired = state.accounts.extension = (state.epoch - 60, 50)
        seed_record(state.store, deadline=expired, deadline_soft_app_end=sum(expired))
    state.restart()
    state.broker.recover_grants_at_startup()
    # Startup recovery retires an expired grant's tracking, and its end with it.
    tracking = state.record().fixed or state.record().deadline
    assert (tracking is None) is (grant != "running")

    assert state.broker.apply_soft_app_ends() is None
    assert state.accounts.filter == (False, STRICT)
    state.sessions.lock.assert_called_once()


class PlasmaLogind:
    """Logind holding the child's Plasma desktop, which records no use itself."""

    def __init__(self, state):
        self.state = state
        # Signed in just now. Logind starts every session with the idle hint clear.
        self.desktop = local_session("plasma", 1001, service="sddm", desktop="KDE", idle=False,
                                     started_monotonic=int(state.monotonic() * 1_000_000))
        self.sessions = {self.desktop.path: self.desktop}
        self.stopping = False  # About to sleep or shut down
        self.delays = []
        self.on_lock = None
        self.hint_error = None

    def update(self, path, **changes):
        self.sessions[path] = replace(self.sessions[path], **changes)

    def resolve(self, _sender, **_bounds):
        return None

    def for_user(self, uid, *, timeout_seconds):
        return tuple(session for session in self.sessions.values() if uid in (None, session.uid))

    def pin(self, *, timeout_seconds):
        return self

    def verify_owner(self, *, timeout_seconds):
        pass

    def get(self, path, *, timeout_seconds):
        return self.sessions[path]

    def set_idle_hint(self, path, idle, *, timeout_seconds):
        if self.hint_error is not None:
            raise self.hint_error
        if self.sessions[path].idle != idle:  # Logind keeps the time of an unchanged hint.
            self.update(path, idle=idle, idle_since_monotonic=int(self.state.monotonic() * 1_000_000))

    def lock(self, session_id, *, timeout_seconds):
        path = next(path for path, session in self.sessions.items() if session.session_id == session_id)
        if self.on_lock is None:
            self.update(path, locked=True)
        else:
            self.on_lock(path)

    def preparing_for_sleep_or_shutdown(self, *, timeout_seconds):
        return self.stopping

    def delay_sleep_and_shutdown(self, *, timeout_seconds):
        self.delays.append(mock.Mock())
        return self.delays[-1]


@pytest.fixture
def plasma(pause_transaction, sddm_hooks):
    """The child signed in to Plasma through SDDM with two minutes of daily time and no grant."""
    state = pause_transaction
    sddm_hooks.touch()
    state.accounts.extension = (0, 0)
    state.logind = state.sessions = PlasmaLogind(state)
    state.path = state.logind.desktop.path
    records = state.records = []
    state.usage.query_usage.side_effect = lambda _uid, **_bounds: tuple(records)
    state.usage.record_usage.side_effect = lambda _uid, start, end: records.append((start, end))
    state.restart()
    return state


@pytest.fixture
def offline_display_manager(tmp_path, monkeypatch, sddm_hooks):
    from oh_no_parent_control import desktops

    sddm_hooks.touch()
    alias = tmp_path / "display-manager.service"
    monkeypatch.setattr(desktops, "DISPLAY_MANAGER_UNIT", alias)

    def select(unit):
        alias.symlink_to(tmp_path / unit)

    return select


def test_plasma_panel_retries_the_saved_toggle_when_the_child_signs_in(offline_display_manager, saved_time_events):
    from oh_no_parent_control.plasma_panel import PlasmaPanel

    offline_display_manager("sddm.service")
    accounts, preferences = Accounts(), Preferences()
    accounts.limit_type = 0
    accounts.saved_session.update(Session="plasma", XSession="plasma", SessionType="wayland")
    extensions = mock.Mock(set_enabled=mock.Mock(side_effect=ChildExtensionUnavailable))
    sessions = mock.Mock(for_user=mock.Mock(return_value=()))
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions, sessions=sessions)
    endpoint = (SimpleNamespace(pw_uid=1001, pw_name="child"), "unix:path=/unused")
    transport = mock.Mock(session_bus_endpoint=mock.Mock(return_value=endpoint))
    panel = PlasmaPanel(broker, transport)
    with mock.patch.object(panel, "_set_enabled", side_effect=(RuntimeError("private@example.test"), True, True)) as set_panel:
        assert broker.set_parent_control(1003, 1001, True, 60)["parent_control_enabled"]
        assert broker.recover_child_extension(1003, 1001)
        assert broker.refresh_enabled_extensions() == ()
        assert accounts.saved_session["Session"] == "plasma"
        panel.reconcile()
        set_panel.assert_not_called()

        desktop = local_session("plasma", 1001, service="sddm", desktop="KDE")
        sessions.for_user.return_value = (desktop,)
        sessions.find.return_value = desktop
        panel.reconcile()
        assert (accounts.limit_type, accounts.daily_limit) == (2, 3600)
        assert preferences.load(1001)["parent_control_enabled"]
        panel.reconcile()
        panel.reconcile()  # The successful retry is retained for this session and choice.
        saved_time_events(("core.plasma-panel", {"stage": "widget", "error_type": "RuntimeError"}),
                          ("core.panel-recovered", {"enabled": True}))
        assert set_panel.call_args_list == [mock.call(endpoint, mock.ANY, mock.ANY)] * 2
        assert all(call.args[1].endswith("})(true);") for call in set_panel.call_args_list)

        assert not broker.set_parent_control(1003, 1001, False, 60)["parent_control_enabled"]
        panel.reconcile()
        set_panel.assert_called_with(endpoint, mock.ANY, mock.ANY)
        assert set_panel.call_args.args[1].endswith("})(false);")
        assert set_panel.call_count == 3 and accounts.limit_type == 0
    extensions.set_enabled.assert_not_called()


@pytest.mark.parametrize("change_during", ("first child's scripting", "second child's bus lookup"))
def test_panel_revalidates_the_second_child_after_a_slow_operation(offline_display_manager, change_during):
    from oh_no_parent_control.plasma_panel import PlasmaPanel

    offline_display_manager("sddm.service")
    accounts, preferences = Accounts(), Preferences()
    users = (accounts.users[1001], accounts.users[1002])
    desktops = {f"/org/freedesktop/login1/session/plasma{user.uid}": local_session(
        f"plasma{user.uid}", user.uid, service="sddm", desktop="KDE",
    ) for user in users}
    sessions = mock.Mock()
    sessions.for_user.return_value = tuple(desktops.values())
    sessions.find.side_effect = lambda path, **_bounds: desktops[path]
    broker = make_broker(accounts=accounts, preferences=preferences, sessions=sessions)
    transport = mock.Mock()
    panel = PlasmaPanel(broker, transport)
    dispatched = []

    def promote_second():
        accounts.users[1002] = replace(users[1], is_admin=True)

    def lookup(uid):
        if uid == 1002 and change_during == "second child's bus lookup" and not accounts.users[uid].is_admin:
            promote_second()
        return SimpleNamespace(pw_uid=uid, pw_name=accounts.users[uid].username), "unix:path=/unused"

    def send(endpoint, _script, _revision):
        dispatched.append(endpoint[0].pw_uid)
        if endpoint[0].pw_uid == 1001 and change_during == "first child's scripting":
            promote_second()
        return True

    transport.session_bus_endpoint.side_effect = lookup
    with mock.patch.object(panel, "_set_enabled", side_effect=send):
        panel.reconcile()
        assert dispatched == [1001]
        assert 1002 not in panel._applied

        accounts.users[1002] = users[1]
        change_during = None
        panel.reconcile()
        assert dispatched == [1001, 1002]


def test_extension_export_skips_plasma_but_keeps_live_gnome_on_sddm(offline_display_manager):
    offline_display_manager("sddm.service")
    sessions, extensions = mock.Mock(), mock.Mock()
    broker = make_broker(sessions=sessions, extensions=extensions)
    plasma = local_session("plasma", 1001, service="sddm", desktop="KDE")
    gnome = local_session("gnome", 1002, service="gdm-password", desktop="gnome")
    with mock.patch("oh_no_parent_control.dependency_diagnostics.collect_gnome_shell_diagnostics") as history:
        sessions.for_user.side_effect = TimeoutError()
        with pytest.raises(TimeoutError):
            broker.collect_extension_diagnostics()
        sessions.for_user.side_effect = None
        sessions.for_user.return_value = (plasma,)
        broker.collect_extension_diagnostics()
        history.assert_not_called()
        extensions.collect_diagnostics.assert_not_called()
        sessions.for_user.return_value = (plasma, gnome)
        broker.collect_extension_diagnostics()
        assert list(history.call_args.args[0]) == [1002]
        assert list(extensions.collect_diagnostics.call_args.args[0]) == [1002]


def test_signed_out_gdm_still_requires_the_extension_when_both_routes_are_installed(offline_display_manager):
    offline_display_manager("gdm.service")
    accounts, preferences = Accounts(), Preferences()
    accounts.limit_type = 0
    extensions = mock.Mock(set_enabled=mock.Mock(side_effect=ChildExtensionUnavailable))
    sessions = mock.Mock(for_user=mock.Mock(return_value=()))
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions, sessions=sessions)

    with pytest.raises(BackendFailure):
        broker.set_parent_control(1003, 1001, True, 60)

    extensions.set_enabled.assert_called_once_with(1001, True, recover_global_switch=True)
    assert not preferences.load(1001)["parent_control_enabled"]
    assert accounts.limit_type == 0

    # With Plasma still running, only the next GDM sign-in needs a change.
    sessions.for_user.return_value = (local_session("plasma", 1001, service="sddm", desktop="KDE"),)
    accounts.saved_session.update(Session="plasma", XSession="plasma", SessionType="wayland")
    extensions.set_enabled.reset_mock()
    assert broker.set_parent_control(1003, 1001, True, 60)["parent_control_enabled"]
    extensions.set_enabled.assert_not_called()
    assert accounts.saved_session == {"Session": "", "XSession": "", "SessionType": "wayland"}


def test_live_gnome_requires_extension_even_with_inactive_plasma_login_selected(
        plasmalogin_hooks, tmp_path, monkeypatch):
    from oh_no_parent_control import desktops

    alias = tmp_path / "display-manager.service"
    alias.symlink_to("plasmalogin.service")
    monkeypatch.setattr(desktops, "DISPLAY_MANAGER_UNIT", alias)
    gnome = local_session("gnome", 1001, service="gdm-password", desktop="gnome")
    sessions = mock.Mock(for_user=mock.Mock(return_value=(gnome,)))
    extensions = mock.Mock(set_enabled=mock.Mock(side_effect=(ChildExtensionUnavailable, None)))
    accounts, preferences = Accounts(), Preferences()
    accounts.limit_type = 0
    saved_session = {"Session": "plasma", "XSession": "xfce", "SessionType": "x11"}
    accounts.saved_session = saved_session.copy()
    broker = make_broker(accounts=accounts, preferences=preferences, extensions=extensions, sessions=sessions)

    with pytest.raises(BackendFailure):
        broker.set_parent_control(1003, 1001, True, 60)

    extensions.set_enabled.assert_called_once_with(1001, True, recover_global_switch=True)
    assert not preferences.load(1001)["parent_control_enabled"]
    assert accounts.limit_type == 0

    assert broker.set_parent_control(1003, 1001, True, 60)["parent_control_enabled"]
    assert extensions.set_enabled.call_count == 2
    assert accounts.limit_type == 2
    assert accounts.saved_session == saved_session


def test_gnome_recovery_revalidates_the_childs_desktop_on_a_system_selected_for_sddm(offline_display_manager):
    offline_display_manager("sddm.service")
    preferences, extensions = Preferences(), Extensions()
    preferences.values[1001]["parent_control_enabled"] = True
    gnome = local_session("gnome", 1001, service="gdm-password", desktop="gnome")
    plasma = local_session("plasma", 1001, service="sddm", desktop="KDE")
    sessions = mock.Mock(for_user=mock.Mock(return_value=(gnome,)))
    broker = make_broker(preferences=preferences, extensions=extensions, sessions=sessions)
    action = mock.Mock()

    assert 1001 in broker.extension_watch_uids()
    revision = broker.extension_reconciliation_revision()
    sessions.for_user.return_value = (plasma,)
    assert not broker.reconcile_child_extension(1001, action, expected_revision=revision)
    assert broker.recover_child_extension(1003, 1001, on_recovered=action)
    action.assert_not_called()
    assert not extensions.calls

    # The root PAM endpoint identifies a GDM attempt even during the switch.
    assert broker.recover_child_extension(0, 1001)
    assert extensions.calls == [(1001, True)]

    # An unavailable live-session listing cannot prove that the child is
    # signed out or on Plasma, even though SDDM is selected for the next login.
    sessions.for_user.side_effect = TimeoutError
    assert broker.recover_child_extension(1003, 1001)
    assert extensions.calls == [(1001, True), (1001, True)]


def test_return_to_gnome_clears_previous_activation_after_disabling_control_in_plasma(offline_display_manager):
    from oh_no_parent_control.extension_manager import ExtensionManager
    from oh_no_parent_control.extension_monitor import ExtensionMonitor, _Watch

    offline_display_manager("sddm.service")
    preferences, accounts = Preferences(), Accounts()
    gnome = local_session("gnome", 1001, service="gdm-password", desktop="gnome")
    plasma = local_session("plasma", 1001, service="sddm", desktop="KDE")
    sessions = mock.Mock(for_user=mock.Mock(return_value=(gnome,)))
    manager = ExtensionManager()
    broker = make_broker(preferences=preferences, accounts=accounts, extensions=manager, sessions=sessions)
    durable_enabled = False

    def set_enabled(_uid, enabled, **_kwargs):
        nonlocal durable_enabled
        if sessions.for_user.return_value == (plasma,):
            raise ChildExtensionUnavailable("GNOME is unavailable on Plasma")
        durable_enabled = enabled

    with mock.patch.object(manager, "set_enabled", side_effect=set_enabled) as activation:
        assert broker.set_parent_control(1003, 1001, True, 60)["parent_control_enabled"]
        assert durable_enabled

        sessions.for_user.return_value = (plasma,)
        assert not broker.set_parent_control(1003, 1001, False, 60)["parent_control_enabled"]
        assert accounts.limit_type == 0
        assert durable_enabled  # The GNOME settings will be available again on return.
        assert 1001 not in broker.extension_watch_uids()
        activation.assert_called_once_with(1001, True, recover_global_switch=True)

        sessions.for_user.return_value = (gnome,)
        assert 1001 in broker.extension_watch_uids()
        watch = _Watch(1001, connection=object(), shell_present=True)
        monitor = ExtensionMonitor.__new__(ExtensionMonitor)
        monitor.broker, monitor.manager, monitor.watches = broker, manager, {1001: watch}
        monitor._stopped = threading.Event()
        monitor._observe = mock.Mock(return_value=({"state": 2, "enabled": False}, True))
        monitor._check(watch)
        monitor._check(watch)
        assert not durable_enabled
        assert activation.call_args_list == [mock.call(1001, True, recover_global_switch=True), mock.call(1001, False)]


@pytest.mark.parametrize("end", ("lock", "switch away", "sleep or shut down", "sign out",
                                 "sign out, still closing"))
def test_plasma_use_counts_while_the_desktop_is_active_and_unlocked(plasma, end):
    state, logind = plasma, plasma.logind
    # Nobody needs to be at the desktop: an active, unlocked desktop counts.
    assert state.broker.apply_usable_time() == 120
    assert len(logind.delays) == 1 and not logind.delays[0].close.called
    state.sleep(30)
    assert daily_left(state) == 90

    if end == "lock":
        logind.update(state.path, locked=True)
    elif end == "switch away":
        logind.update(state.path, active=False, state="online")
    elif end == "sleep or shut down":
        logind.stopping = True
    elif end == "sign out":
        del logind.sessions[state.path]
    else:
        logind.update(state.path, state="closing")
    assert state.broker.apply_usable_time() is None
    # The finished stretch is recorded as the child, and only then may the computer sleep or shut down.
    assert state.records == [(state.epoch, state.epoch + 30)]
    state.usage.record_usage.assert_called_once_with(1001, state.epoch, state.epoch + 30)
    logind.delays[0].close.assert_called_once()
    state.sleep(60)
    assert daily_left(state) == 90
    if end.startswith("sign out"):
        return

    assert logind.sessions[state.path].idle
    logind.update(state.path, locked=False, active=True, state="active")
    logind.stopping = False
    assert state.broker.apply_usable_time() == 90
    state.sleep(20)
    assert daily_left(state) == 70


@pytest.mark.parametrize("desktop", ("GNOME", "Plasma before the SDDM hooks are installed"))
def test_a_desktop_that_records_its_own_use_is_left_to_it(pause_transaction, sddm_hooks, desktop):
    state = pause_transaction
    logind = state.sessions = PlasmaLogind(state)
    if desktop == "GNOME":
        sddm_hooks.touch()
        logind.update(logind.desktop.path, service="gdm-password", desktop="ubuntu")
    state.restart()
    before = dict(logind.sessions)

    assert state.broker.apply_usable_time() is None
    assert logind.sessions == before and logind.delays == []
    state.usage.record_usage.assert_not_called()


@pytest.mark.parametrize("interruption", ("none", "locked while stopped", "record failed", "idle hint failed"))
def test_a_restarted_broker_charges_each_stretch_once(plasma, interruption):
    state, logind = plasma, plasma.logind
    state.broker.apply_usable_time()
    state.sleep(30)
    if interruption in ("record failed", "idle hint failed"):
        logind.update(state.path, locked=True)
        if interruption == "record failed":
            state.usage.record_usage.side_effect = OSError(PRIVATE_DIAGNOSTIC_INPUT)
        else:
            logind.hint_error = OSError(PRIVATE_DIAGNOSTIC_INPUT)
        with mock.patch(FAILURE_SINK) as reported:
            state.broker.apply_usable_time()
        reported.assert_called_once()
        # The stretch stays open, so the daily arithmetic still charges it, once.
        assert not logind.sessions[state.path].idle
        assert daily_left(state) == 90
        state.usage.record_usage.side_effect = lambda _uid, start, end: state.records.append((start, end))
        logind.hint_error = None

    state.restart()
    if interruption == "locked while stopped":
        logind.update(state.path, locked=True)
    state.sleep(10)
    state.broker.apply_usable_time()
    if interruption == "none":
        # The new broker carries on with the open stretch.
        assert state.records == [] and daily_left(state) == 80
        logind.update(state.path, locked=True)
        state.broker.apply_usable_time()

    assert state.records[-1] == (state.epoch, state.epoch + 40)
    assert logind.sessions[state.path].idle
    assert daily_left(state) == 80


@pytest.mark.parametrize("session", ("gone", "still closing"))
def test_a_signed_out_stretch_is_recorded_up_to_the_sign_out_when_a_retry_succeeds(plasma, session):
    state, logind = plasma, plasma.logind
    state.broker.apply_usable_time()
    state.sleep(30)
    if session == "gone":
        del logind.sessions[state.path]
    else:
        logind.update(state.path, state="closing")
    record = state.usage.record_usage.side_effect
    while_recording = []

    def fail(*_args):
        while_recording.append(daily_left(state))
        raise OSError(PRIVATE_DIAGNOSTIC_INPUT)

    state.usage.record_usage.side_effect = fail
    with mock.patch(FAILURE_SINK) as reported:
        state.broker.apply_usable_time()
    reported.assert_called_once()
    # Until the stretch is recorded, it still counts, up to the sign-out.
    state.sleep(60)
    assert daily_left(state) == 90

    def succeed(*args):
        while_recording.append(daily_left(state))
        record(*args)

    state.usage.record_usage.side_effect = succeed
    state.broker.apply_usable_time()
    assert state.records == [(state.epoch, state.epoch + 30)]
    # It counts while each record is tried, too.
    assert while_recording == [90, 90] and daily_left(state) == 90


def test_a_stretch_hidden_by_another_program_is_recorded_before_counting_resumes(plasma):
    state, logind = plasma, plasma.logind
    state.broker.apply_usable_time()
    state.sleep(30)
    logind.set_idle_hint(state.path, True, timeout_seconds=1)  # Not the broker
    state.broker.apply_usable_time()
    assert state.records == [(state.epoch, state.epoch + 30)]
    assert not logind.sessions[state.path].idle
    state.sleep(10)
    assert daily_left(state) == 80


def test_a_record_the_child_sends_itself_does_not_hide_the_open_stretch(plasma):
    state = plasma
    state.broker.apply_usable_time()
    state.sleep(30)
    now = int(state.clock().timestamp())
    state.records.append((now - 1, now))
    state.sleep(10)
    assert daily_left(state) == 80


def test_fedora_update_keeps_charging_and_locks_the_child_after_restart(
        plasma, sddm_hooks, plasmalogin_hooks):
    from oh_no_parent_control import desktops

    state = plasma
    sddm_hooks.unlink()
    plasmalogin_hooks.touch()
    state.logind.update(state.path, service="plasmalogin")
    manager = desktops.login_manager("plasmalogin")
    assert manager.admits_limited_desktop()
    assert state.broker.apply_usable_time() == 120
    state.sleep(30)
    plasmalogin_hooks.with_suffix(".disabled").touch()
    assert not manager.admits_limited_desktop()
    state.restart()
    assert desktops.needs_logind_protection()
    assert state.broker.apply_usable_time() == 90
    state.sleep(90)
    state.broker.apply_usable_time()
    assert state.logind.sessions[state.path].locked
    state.broker.apply_usable_time()
    assert state.records == [(state.epoch, state.epoch + 120)]


def test_the_desktop_locks_when_usable_time_runs_out(plasma, saved_time_events):
    state, logind = plasma, plasma.logind
    # An administrator and a child without limits share the computer.
    for uid in (1002, 1003):
        other = local_session(f"other{uid}", uid, service="sddm", desktop="KDE", idle=False, started_monotonic=1)
        logind.sessions[other.path] = other
    assert state.broker.apply_usable_time() == 120
    state.sleep(120)
    assert state.broker.apply_usable_time() is None

    assert logind.sessions[state.path].locked
    saved_time_events(("grant.lock", {"operation": "usable-time-end", "surface": "other", "outcome": "locked"}),
                      ("core.usable-time-end", {"outcome": "locked"}))
    # Locking is the only action: the apps keep running and the other sessions stay usable.
    assert state.running_apps.calls == []
    assert not any(logind.sessions[f"/org/freedesktop/login1/session/other{uid}"].locked for uid in (1002, 1003))
    # The lock ends the stretch on the next pass. The child without limits was never charged.
    state.broker.apply_usable_time()
    assert state.records == [(state.epoch, state.epoch + 120)]
    assert {call.args[0] for call in state.usage.record_usage.call_args_list} == {1001}
    assert daily_left(state) == 0


@pytest.mark.parametrize("service", ("sddm", "plasmalogin"))
def test_paired_expiry_can_lock_with_a_supplied_balance_and_no_usage_recorder(
        plasma, plasmalogin_hooks, monkeypatch, saved_time_events, service):
    from oh_no_parent_control import desktops

    state, logind = plasma, plasma.logind
    if service == "plasmalogin":
        plasmalogin_hooks.touch()
        logind.update(state.path, service=service)
    managers = tuple(replace(manager, broker_records_use=False) for manager in desktops.LOGIN_MANAGERS)
    monkeypatch.setattr(desktops, "LOGIN_MANAGERS", managers)
    gnome = local_session("gnome", 1001, service="gdm-password", desktop="gnome", idle=False)
    logind.sessions[gnome.path] = gnome
    balance = mock.Mock(side_effect=(15, 0, 0))

    with mock.patch.object(logind, "set_idle_hint", wraps=logind.set_idle_hint) as idle_hint:
        assert state.broker.apply_usable_time(balance=balance) == 15
        assert not logind.sessions[state.path].locked
        assert state.broker.apply_usable_time(balance=balance) is None
        assert logind.sessions[state.path].locked
        assert logind.sessions[gnome.path] == gnome
        idle_hint.assert_not_called()
    assert balance.call_args_list == [mock.call(1001)] * 3
    state.usage.record_usage.assert_not_called()
    state.usage.query_usage.assert_not_called()
    saved_time_events(("grant.lock", {"operation": "usable-time-end", "surface": "other", "outcome": "locked"}),
                      ("core.usable-time-end", {"outcome": "locked"}))


def test_plasma_policy_preserves_owned_limits_during_outages_and_retries(plasma, monkeypatch):
    state, logind = plasma, plasma.logind
    owned = {1002, 1003, 1004}
    policy = mock.Mock(owned_uids=lambda: owned.copy())
    monkeypatch.setattr(state.broker, "_plasma_policy", policy)
    state.accounts.get_limit_type = mock.Mock(side_effect=lambda uid: 0 if uid == 1002 else 2)
    state.accounts.users[1004] = replace(state.accounts.users[1001], uid=1004, username="other-child")
    gnome = local_session("gnome", 1004, service="gdm-password", desktop="gnome", idle=False)
    logind.sessions[gnome.path] = gnome

    def change(uid, enabled):
        if enabled:
            owned.add(uid)
        else:
            owned.discard(uid)

    policy.set_enabled.side_effect = OSError("the bus did not reload")
    state.broker.reconcile_plasma_policy()
    assert owned == {1002, 1003, 1004}
    assert policy.set_enabled.call_args_list == [mock.call(1001, True), mock.call(1002, False),
                                                mock.call(1003, False), mock.call(1004, False)]
    policy.set_enabled.side_effect = change
    state.broker.reconcile_plasma_policy()
    assert owned == {1001}
    # A sign-out does not prematurely remove protection during fresh entry.
    del logind.sessions[state.path]
    state.broker.reconcile_plasma_policy()
    assert owned == {1001}

    # The preference switch can be off next to a running native grant.
    state.preferences.values[1001]["parent_control_enabled"] = False
    state.broker.reconcile_plasma_policy()
    assert owned == {1001}
    state.accounts.get_limit_type.side_effect = OSError("the account service is unavailable")
    state.broker.reconcile_plasma_policy()
    assert owned == {1001}
    state.accounts.get_limit_type.side_effect = None
    state.accounts.get_limit_type.return_value = 0
    state.broker.reconcile_plasma_policy()
    assert not owned


@pytest.mark.parametrize("enable", (True, False))
def test_live_plasma_policy_toggles_with_limits_and_rolls_back_after_reload_failure(plasma, monkeypatch, enable):
    state = plasma
    state.preferences.values[1001]["parent_control_enabled"] = not enable
    state.accounts.limit_type = 0 if enable else 2
    # Toggling uses the ordinary account writer, outside a timed pause transfer.
    monkeypatch.delattr(state.accounts, "set_extension")
    monkeypatch.setattr(state.broker, "_extensions", Extensions())
    owned = set() if enable else {1001}
    policy = mock.Mock(owned_uids=lambda: owned.copy())
    monkeypatch.setattr(state.broker, "_plasma_policy", policy)
    fail_once = True

    def change(uid, enabled):
        nonlocal fail_once
        # The reply can be lost after the bus has applied the change.
        if enabled:
            owned.add(uid)
        else:
            owned.discard(uid)
        if fail_once:
            fail_once = False
            raise OSError("no reload reply")

    policy.set_enabled.side_effect = change
    before = owned.copy()
    with pytest.raises(BackendFailure):
        state.broker.set_parent_control(0, 1001, enable, 2)
    assert owned == before
    assert state.preferences.load(1001)["parent_control_enabled"] is not enable
    assert state.accounts.limit_type == (0 if enable else 2)

    assert state.broker.set_parent_control(0, 1001, enable, 2)["parent_control_enabled"] is enable
    assert owned == ({1001} if enable else set())


@pytest.fixture
def plasma_station_approval(plasma, monkeypatch):
    state = plasma
    state.preferences.values[1001]["parent_control_enabled"] = False
    state.accounts.limit_type = 0
    state.usage.query_usage_as.return_value = ()
    monkeypatch.delattr(state.accounts, "set_extension")  # Use the ordinary account writer.
    owned = set()
    policy = mock.Mock(owned_uids=lambda: owned.copy())
    monkeypatch.setattr(state.broker, "_plasma_policy", policy)

    def change_policy(uid, enabled):
        state.accounts.events.append(("set_logind_policy", uid, enabled))
        if enabled:
            owned.add(uid)
        else:
            owned.discard(uid)

    policy.set_enabled.side_effect = change_policy
    return state, policy, owned


@pytest.fixture
def snap_station(plasma_station_approval, monkeypatch):
    state, _, _ = plasma_station_approval
    state.firefox = "/snap/bin/firefox"
    state.soft_app = "/snap/bin/example.game"
    state.snap_targets = (state.soft_app, state.firefox)
    state.preferences.values[1001]["apps"]["game.desktop"]["targets"] = [state.firefox]
    state.preferences.values[1001]["apps"]["soft.desktop"]["targets"] = [state.soft_app]
    state.accounts.filter = (False, state.snap_targets)
    state.accounts.extension = (0, 0)
    state.snap_rules = {1001: (state.snap_targets, 0)}

    def sync(uid, strict, active, end, *, required):
        assert state.broker._request_lock.locked()
        state.accounts.events.append(("sync_snap", uid, strict, active, end, state.accounts.extension))
        state.snap_rules[uid] = (active, end)

    monkeypatch.setattr(state.broker, "_has_snap_policy", True)
    monkeypatch.setattr(state.accounts, "sync_snap_policy", mock.Mock(side_effect=sync), raising=False)
    monkeypatch.setattr(state.accounts, "owns_snap_policy", state.snap_rules.__contains__, raising=False)
    monkeypatch.setattr(state.accounts, "prune_snap_policy", mock.Mock(), raising=False)
    return state


def test_snap_hard_block_survives_station_approval_and_sddm_entry(snap_station):
    state = snap_station
    assert submit_request(state.broker, "kiosk")[1] == "approved"
    source = state.accounts.extension
    state.accounts.events.clear()
    state.running_apps.calls.clear()
    assert submit_request(state.broker, "kiosk", allow_soft=True)[1] == "approved"

    grant = (state.epoch, 600)
    strict = ("sync_snap", 1001, state.snap_targets, state.snap_targets, 0, source)
    relaxed = ("sync_snap", 1001, state.snap_targets, (state.firefox,), state.epoch + 300, grant)
    assert state.accounts.events.index(strict) < state.accounts.events.index(("set_extension", 1001, grant))
    assert [event for event in state.accounts.events if event[0] == "sync_snap"] == [strict, relaxed]
    assert state.snap_rules[1001] == ((state.firefox,), state.epoch + 300)

    # AppFilter and the grant still agree even if Snap enforcement drifted.
    before = state.record()
    state.snap_rules[1001] = ((), 0)
    state.accounts.events.clear()
    del state.logind.sessions[state.path]
    assert state.broker.enter_desktop(0, 1001, "sddm")
    assert [event for event in state.accounts.events if event[0] == "sync_snap"] == [relaxed]
    assert state.snap_rules[1001] == ((state.firefox,), state.epoch + 300)
    assert state.record() == before and state.accounts.extension == grant
    assert state.accounts.filter == (False, (state.firefox,))
    assert not state.running_apps.calls


def test_snap_zero_grant_entry_reports_failed_verification_and_retries(snap_station):
    state = snap_station
    state.accounts.sync_snap_policy.side_effect = ExecutionPolicyError("Snap refusal unverified")
    state.preferences.values[1001]["parent_control_enabled"] = True
    state.accounts.limit_type = 2
    session = state.logind.sessions.pop(state.path)

    # Entry still admits verified daily time. Session preparation reports the app-only failure.
    assert state.broker.enter_desktop(0, 1001, "sddm")
    state.logind.sessions[state.path] = session
    with pytest.raises(BackendFailure, match="session application blocks could not be confirmed"):
        state.broker.prepare_own_session(1001)

    assert state.accounts.sync_snap_policy.call_args_list == [
        mock.call(1001, state.snap_targets, state.snap_targets, 0, required=True),
        mock.call(1001, state.snap_targets, state.snap_targets, 0, required=True),
    ]
    assert state.accounts.filter == (False, state.snap_targets) and state.accounts.extension == (0, 0)
    assert not state.running_apps.calls


def test_snap_reconciliation_preserves_hard_denial_with_a_stale_filter(snap_station):
    state = snap_station
    assert submit_request(state.broker, "kiosk", allow_soft=True)[1] == "approved"
    state.accounts.filter = (False, ())
    state.broker.reconcile_snap_policy()
    assert state.snap_rules[1001] == (state.snap_targets, 0)
    assert not state.running_apps.calls

    # Removal clears the grant, live filter and owned Snap policy. Reinstall keeps choices dormant.
    state.accounts.extension = (0, 0)
    del state.snap_rules[1001]
    state.broker.reconcile_snap_policy(strict=True)
    assert 1001 not in state.snap_rules


@pytest.mark.parametrize("failure", (None, "cancelled", "reload reply lost", "existing reload reply lost", "native refusal"))
def test_station_approval_protects_a_live_plasma_desktop_before_enabling_limits(
        plasma_station_approval, monkeypatch, failure):
    state, policy, owned = plasma_station_approval
    if failure == "cancelled":
        monkeypatch.setattr("tests.support.broker.Approval.admit", lambda self: False)
    if failure in ("reload reply lost", "existing reload reply lost"):
        if failure == "existing reload reply lost":
            owned.add(1001)
        apply_policy = policy.set_enabled.side_effect

        def lose_reply(uid, enabled):
            apply_policy(uid, enabled)
            if enabled:
                raise OSError("the bus did not reply")

        policy.set_enabled.side_effect = lose_reply
    if failure == "native refusal":
        monkeypatch.setattr(state.accounts, "set_extension", mock.Mock(side_effect=NativeGrantRefused))
    before = state.record()

    if failure in (None, "cancelled"):
        assert submit_request(state.broker, "kiosk", allow_soft=True)[1] == (
            "cancelled" if failure else "approved")
    else:
        with pytest.raises(BackendFailure):
            submit_request(state.broker, "kiosk", allow_soft=True)

    assert not state.preferences.load(1001)["parent_control_enabled"]
    if failure is None:
        assert state.accounts.limit_type == 2 and state.accounts.extension == (state.epoch, 300)
        assert owned == {1001}
        protection = state.accounts.events.index(("set_logind_policy", 1001, True))
        assert protection < next(i for i, event in enumerate(state.accounts.events) if event[0] == "set_limit_type")
    else:
        assert state.accounts.limit_type == 0 and state.accounts.extension == (0, 0)
        assert state.record().intent is None and state.record().fixed is None
        assert owned == ({1001} if failure == "existing reload reply lost" else set())
        if failure != "native refusal":
            assert state.record() == before
            assert not any(event[0].startswith("set_") and event[0] != "set_logind_policy"
                           for event in state.accounts.events)
        expected = {"cancelled": [], "existing reload reply lost": [mock.call(1001, True)]}.get(
            failure, [mock.call(1001, True), mock.call(1001, False)])
        assert policy.set_enabled.call_args_list == expected


@pytest.mark.parametrize("first_enforcement", ("broker pass", "unlock", "before logind registers a new desktop"))
def test_station_soft_app_time_ends_even_with_the_saved_switch_off(
        plasma_station_approval, monkeypatch, first_enforcement):
    state, policy, owned = plasma_station_approval
    assert submit_request(state.broker, "kiosk", allow_soft=True)[1] == "approved"
    assert submit_request(state.broker, "kiosk", allow_soft=False)[1] == "approved"
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert state.record().fixed.soft_app_end == state.epoch + 300
    assert state.accounts.extension == (state.epoch, 600)
    assert state.broker.apply_soft_app_ends() == 300
    if first_enforcement == "before logind registers a new desktop":
        previous = state.logind.sessions.pop(state.path)
        state.sleep(299)
        policy.set_enabled.reset_mock()
        assert state.broker.enter_desktop(0, 1001, "sddm")
        policy.set_enabled.assert_called_once_with(1001, True)
        assert owned == {1001}
        state.sleep(1)
        assert state.broker.apply_soft_app_ends() is None
        assert state.accounts.filter == (False, STRICT)
        entered = replace(previous, started_monotonic=int(state.monotonic() * 1_000_000))
        state.logind.sessions[state.path] = entered
        assert state.broker.apply_soft_app_ends() is None
        assert not state.logind.sessions[state.path].locked
        state.logind.update(state.path, locked=True)
    elif first_enforcement == "broker pass":
        state.sleep(300)
        assert state.broker.apply_soft_app_ends() is None
        assert state.logind.sessions[state.path].locked
        assert state.accounts.filter == (False, STRICT)
        assert state.running_apps.calls == []
    else:
        state.sleep(300)
        state.logind.update(state.path, locked=True)
    state.logind.update(state.path, idle=True)
    monkeypatch.setattr(state.logind, "locker_session", lambda *_args, **_bounds: state.logind.sessions[state.path],
                        raising=False)
    session = state.logind.sessions[state.path]

    def unlock():
        return state.broker.enter_desktop(0, 1001, session.service, session.session_id, session.started_monotonic,
                                          locked_peer_pid=12345)

    assert unlock()
    assert state.accounts.filter == (False, STRICT)
    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
    assert state.accounts.extension == (state.epoch, 600)
    assert not state.preferences.load(1001)["parent_control_enabled"]
    state.sleep(300)
    assert not unlock()
    state.accounts.limit_type = 0
    assert unlock()  # With no native limits, admission leaves the timer and apps alone.


@pytest.mark.parametrize("change", ("grant ends with daily time left", "allowance renewed",
                                    "approval while the pass waits"))
def test_a_deadline_with_usable_time_left_does_not_lock(plasma, saved_time_events, change):
    state, logind = plasma, plasma.logind
    if change.startswith("grant"):
        state.accounts.extension = (state.epoch, 60)
    assert state.broker.apply_usable_time() == 120
    state.sleep(60 if change.startswith("grant") else 120)
    acquire = state.broker._acquire_request_lock

    def approve_first(kind, **kwargs):
        if kind == "usable-time-end":
            state.accounts.extension = (int(state.clock().timestamp()), 300)
        return acquire(kind, **kwargs)

    if change == "allowance renewed":
        state.preferences.values[1001]["daily_time_limit_minutes"] = 3
    with mock.patch.object(state.broker, "_acquire_request_lock", side_effect=approve_first):
        wait = state.broker.apply_usable_time()

    assert not logind.sessions[state.path].locked
    assert wait == {"grant ends with daily time left": 60, "allowance renewed": 60,
                    "approval while the pass waits": 300}[change]
    if change == "approval while the pass waits":
        saved_time_events(("core.usable-time-end", {"outcome": "superseded"}))
        assert state.broker.apply_usable_time() == 300


@pytest.mark.parametrize("failure", ("lock unconfirmed", "session replaced"))
def test_an_unconfirmed_lock_is_reported_and_retried_within_the_original_window(plasma, saved_time_events, failure):
    state, logind = plasma, plasma.logind
    state.broker.apply_usable_time()
    state.sleep(120)
    replacement = replace(logind.desktop, path="/org/freedesktop/login1/session/new", session_id="new",
                          started_monotonic=int(state.monotonic() * 1_000_000))

    def replace_session(path):
        del logind.sessions[path]
        logind.sessions[replacement.path] = replacement

    logind.on_lock = (lambda _path: None) if failure == "lock unconfirmed" else replace_session
    with mock.patch(FAILURE_SINK) as reported:
        retry = state.broker.apply_usable_time()
    reported.assert_called_once()
    assert not any(session.locked for session in logind.sessions.values())
    assert retry is not None and 0 < retry < 15 - (state.clock().timestamp() - state.epoch - 120)

    logind.on_lock = None
    if failure == "lock unconfirmed":
        state.sleep(retry)
    # Logind wakes the pass immediately if the original session is replaced.
    assert state.broker.apply_usable_time() is None
    locked, = logind.sessions.values()
    assert locked.locked and locked.path == (state.path if failure == "lock unconfirmed" else replacement.path)
    # The replaced desktop's stretch is recorded once.
    if failure == "session replaced":
        assert state.records == [(state.epoch, state.epoch + 120)]
    saved_time_events(
        ("grant.lock", {"operation": "usable-time-end", "surface": "other", "outcome": "lock-unconfirmed"}),
        ("core.usable-time-end", {"outcome": "failed"}),
        ("grant.lock", {"operation": "usable-time-end", "surface": "other", "outcome": "locked"}),
        ("core.usable-time-end", {"outcome": "locked"}))


def test_a_lock_request_that_nothing_heard_is_repeated_until_the_desktop_locks(plasma, saved_time_events):
    state, logind = plasma, plasma.logind
    state.sleep(state.broker.apply_usable_time())
    requests = []

    def restarting_compositor(path):
        # Logind hands a request to the running lock screen only.
        requests.append(state.monotonic())
        if len(requests) == 3:
            logind.update(path, locked=True)

    logind.on_lock = restarting_compositor
    started = state.monotonic()
    with mock.patch(FAILURE_SINK) as reported:
        assert state.broker.apply_usable_time() is None
    reported.assert_not_called()
    assert logind.sessions[state.path].locked
    assert [round(request - started) for request in requests] == [0, 1, 2]
    saved_time_events(("grant.lock", {"operation": "usable-time-end", "surface": "other", "outcome": "locked"}),
                      ("core.usable-time-end", {"outcome": "locked"}))


@pytest.mark.parametrize("history", ("daily deadline", "cold grant", "cold daily and grant"))
def test_unconfirmed_locks_do_not_extend_the_original_retry_window(plasma, history):
    state, logind = plasma, plasma.logind
    if history.startswith("cold"):
        if history == "cold grant":
            state.preferences.values[1001]["daily_time_limit_minutes"] = 0
            state.usage.query_usage.side_effect = OSError("completed use is unavailable")
        state.accounts.extension = (state.epoch, 120)
        expires = state.monotonic() + 120
        state.sleep(128)
    else:
        delay = state.broker.apply_usable_time()
        expires = state.monotonic() + delay
        state.sleep(delay)
    requests = []
    logind.on_lock = lambda _path: requests.append(state.monotonic())

    # The native desktop never confirms any request. Wake only when the pass asks.
    for _ in range(4):
        delay = state.broker.apply_usable_time()
        if delay is None:
            break
        state.sleep(delay)

    assert delay is None
    assert requests and all(expires <= request < expires + 15 for request in requests)
    assert state.monotonic() <= expires + 15
    assert not logind.sessions[state.path].locked


@pytest.mark.parametrize("delay_in", ("earlier deadline work", "usage read"))
def test_a_slow_retry_pass_does_not_request_a_late_lock(plasma, delay_in):
    state, logind = plasma, plasma.logind
    state.sleep(state.broker.apply_usable_time())
    lock = mock.Mock()
    logind.on_lock = lock
    state.sleep(state.broker.apply_usable_time())
    asked = lock.call_count  # The first attempt went unconfirmed.
    read = state.usage.query_usage.side_effect

    def slow_read(*args, **options):
        state.sleep(10)
        return read(*args, **options)

    if delay_in == "usage read":
        state.usage.query_usage.side_effect = slow_read
        assert state.broker.apply_usable_time() is None
    else:
        state.sleep(10)
        assert state.broker.apply_usable_time(retrying_lock=True) is None
    assert asked and lock.call_count == asked
    assert not logind.sessions[state.path].locked

    # Ordinary enforcement can still protect the retained desktop after the outage.
    state.usage.query_usage.side_effect = read
    logind.on_lock = None
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_one_unavailable_limits_read_does_not_cancel_a_pending_lock_retry(plasma):
    state, logind = plasma, plasma.logind
    state.sleep(state.broker.apply_usable_time())
    logind.on_lock = lambda _path: None
    state.sleep(state.broker.apply_usable_time())
    logind.on_lock = None

    with mock.patch.object(state.broker, "_load_request_preferences", side_effect=BackendFailure("unavailable")):
        delay = state.broker.apply_usable_time()
    assert not logind.sessions[state.path].locked
    state.sleep(delay)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked
    assert state.clock().timestamp() < state.epoch + 120 + 15


@pytest.mark.parametrize("change, grant_seconds, elapsed", (("revoke grant", 600, 300), ("end allowance", 60, 90)))
def test_ending_usable_time_gets_a_timely_retry_when_the_change_still_holds_the_lock(
        plasma, change, grant_seconds, elapsed):
    state, logind = plasma, plasma.logind
    state.accounts.extension = (state.epoch, grant_seconds)
    assert state.broker.apply_usable_time() == max(grant_seconds, 120)
    state.sleep(elapsed)

    with state.broker._request_lock:
        if change == "revoke grant":
            state.accounts.extension = (0, 0)
        else:
            state.preferences.values[1001]["daily_time_limit_minutes"] = 0
        retry = state.broker.apply_usable_time()
        assert not logind.sessions[state.path].locked

    assert retry is not None and 0 < retry < 15
    state.sleep(retry)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_a_fractional_daily_read_does_not_move_the_original_lock_deadline(plasma):
    state, logind = plasma, plasma.logind
    assert state.broker.apply_usable_time() == 120
    state.sleep(30.6)
    assert state.broker.apply_usable_time() == pytest.approx(89.4)
    state.sleep(98.6)
    logind.on_lock = mock.Mock()

    # There is time for the first confirmation deadline, then less than a second remains.
    assert state.broker.apply_usable_time() is None
    assert logind.on_lock.call_args_list == [mock.call(state.path)] * 5  # One request each second.
    assert not logind.sessions[state.path].locked


def test_a_slow_read_crossing_expiry_still_leaves_time_for_a_lock_retry(plasma):
    state, logind = plasma, plasma.logind
    assert state.broker.apply_usable_time() == 120
    state.sleep(104)
    read = state.usage.query_usage.side_effect

    def slow_first_read(*args, **options):
        state.usage.query_usage.side_effect = read
        state.sleep(17)
        return read(*args, **options)

    state.usage.query_usage.side_effect = slow_first_read
    first_lock = logind.on_lock = mock.Mock()
    retry = state.broker.apply_usable_time()
    first_lock.assert_called_with(state.path)
    assert not logind.sessions[state.path].locked

    assert retry is not None
    state.sleep(retry)
    logind.on_lock = None
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked
    assert state.clock().timestamp() < state.epoch + 120 + 15


@pytest.mark.parametrize("daily_minutes", (0, 2))
def test_renewing_time_during_a_lock_retry_keeps_the_desktop_open(plasma, daily_minutes):
    state, logind = plasma, plasma.logind
    state.preferences.values[1001]["daily_time_limit_minutes"] = daily_minutes
    state.accounts.extension = (state.epoch, 120)
    state.sleep(state.broker.apply_usable_time())
    lock = mock.Mock()
    logind.on_lock = lock
    state.sleep(state.broker.apply_usable_time())
    asked = lock.call_count  # The first attempt went unconfirmed.
    acquire = state.broker._acquire_request_lock
    state.usage.query_usage.side_effect = OSError("completed use is unavailable")

    def renew_before_recheck(kind, **options):
        state.accounts.extension = (int(state.clock().timestamp()), 300)
        return acquire(kind, **options)

    with mock.patch.object(state.broker, "_acquire_request_lock", side_effect=renew_before_recheck):
        assert state.broker.apply_usable_time() == 300

    assert asked and lock.call_count == asked
    assert not logind.sessions[state.path].locked


def test_a_verified_deadline_holds_while_usage_reads_fail(plasma):
    state, logind = plasma, plasma.logind
    assert state.broker.apply_usable_time() == 120
    state.usage.query_usage.side_effect = OSError(PRIVATE_DIAGNOSTIC_INPUT)
    state.sleep(113)  # A failed read must not postpone expiry to the next regular pass.
    delay = state.broker.apply_usable_time()
    assert delay == 7
    assert state.broker._usable_seconds(1001) is None
    assert not logind.sessions[state.path].locked
    state.sleep(delay)
    state.broker.apply_usable_time()
    assert logind.sessions[state.path].locked
    # Unlocking does not reset the deadline while reads still fail.
    logind.update(state.path, locked=False)
    state.broker.apply_usable_time()
    assert logind.sessions[state.path].locked


def lock_at_zero(state):
    """The child uses up the two minutes and the pass locks the desktop."""
    state.sleep(state.broker.apply_usable_time())
    assert state.broker.apply_usable_time() is None
    assert state.logind.sessions[state.path].locked


def test_a_desktop_opened_without_approval_at_zero_is_locked_again_every_time(plasma, caplog):
    state, logind = plasma, plasma.logind
    caplog.set_level("INFO")
    assert state.broker.zero_time_locks_hold() is None  # Time is left, so no lock is checked.
    lock_at_zero(state)
    for _ in range(3):
        assert state.broker.zero_time_locks_hold() is True
        # The child's own process ends the native lock. Logind sends no signal.
        logind.update(state.path, locked=False)
        assert state.broker.zero_time_locks_hold() is False
        assert state.broker.apply_usable_time() is None
        assert logind.sessions[state.path].locked
        # Logind's signal wakes the next pass within the same second. It must
        # not wait for a use record of the moment the desktop was open.
        relocked = state.monotonic()
        assert state.broker.apply_usable_time() is None
        assert state.monotonic() == relocked and state.broker.zero_time_locks_hold() is True
        # Regular passes keep checking for as long as the time stays at zero.
        state.sleep(30)
        assert state.broker.apply_usable_time() is None

    # The log file drops identical events within a minute, so read the events as logged.
    events = (diagnostic_events.decode(record.onpc_payload, component="broker")
              for record in caplog.records if hasattr(record, "onpc_payload"))
    logged = [(event["event"], event["fields"]) for event in events
              if event["event"] in ("core.zero-time-unlock", "core.usable-time-end")]
    locked = ("core.usable-time-end", {"outcome": "locked"})
    assert logged == [locked, *((("core.zero-time-unlock", {}), locked) * 3)]
    assert state.running_apps.calls == []  # The child's apps keep running.


def test_a_failed_relock_at_zero_is_retried_from_the_loss_of_the_lock(plasma):
    state, logind = plasma, plasma.logind
    lock_at_zero(state)
    state.sleep(600)  # The retry window of the original expiry is long over.
    logind.update(state.path, locked=False)
    logind.on_lock = lambda _path: None
    with mock.patch(FAILURE_SINK) as reported:
        retry = state.broker.apply_usable_time()
    reported.assert_called_once()
    assert retry == 1 and not logind.sessions[state.path].locked
    assert state.broker.zero_time_locks_hold() is None

    logind.on_lock = None
    state.sleep(retry)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked and state.broker.zero_time_locks_hold() is True


@pytest.mark.parametrize("change", ("switch", "sign-out", "sleep", "grant", "limits off", "sessions unreadable"))
def test_the_lock_check_at_zero_ends_with_the_desktop_the_time_or_a_failed_pass(plasma, change):
    state, logind = plasma, plasma.logind
    lock_at_zero(state)
    if change == "switch":
        logind.update(state.path, active=False)
    elif change == "sign-out":
        del logind.sessions[state.path]
    elif change == "sleep":
        logind.stopping = True
    elif change == "grant":
        state.accounts.extension = (int(state.clock().timestamp()), 300)
    elif change == "limits off":
        state.preferences.values[1001]["parent_control_enabled"] = False
    if change in ("switch", "sign-out"):
        assert state.broker.zero_time_locks_hold() is False  # The pass runs at once and reads afresh.

    if change == "sessions unreadable":
        with mock.patch.object(logind, "for_user", side_effect=OSError("logind is unavailable")), \
                pytest.raises(SessionReadFailure):
            state.broker.apply_usable_time()
    else:
        state.broker.apply_usable_time()
    assert state.broker.zero_time_locks_hold() is None

    if change == "grant":
        # With time available an unlock is an entry: use counts from here and nothing locks.
        logind.update(state.path, locked=False)
        assert state.broker.apply_usable_time() == 300
        assert not logind.sessions[state.path].locked


@pytest.mark.parametrize("found_after", ("broker restart", "limits read failure"))
def test_a_desktop_that_stays_locked_at_zero_is_checked_after(plasma, found_after):
    state, logind = plasma, plasma.logind
    lock_at_zero(state)
    state.broker.apply_usable_time()  # The pass after the lock records the finished stretch.
    if found_after == "broker restart":
        state.restart()
        assert state.broker.zero_time_locks_hold() is None
        state.broker.apply_usable_time()
    else:
        with mock.patch.object(state.broker, "_load_request_preferences", side_effect=BackendFailure("unavailable")), \
                mock.patch(FAILURE_SINK):
            state.broker.apply_usable_time()
    assert state.broker.zero_time_locks_hold() is True
    logind.update(state.path, locked=False)
    assert state.broker.zero_time_locks_hold() is False
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


@pytest.fixture
def gnome(plasma):
    """The same child signed in to GNOME through GDM. GNOME Shell counts the use and locks at zero."""
    plasma.logind.update(plasma.path, service="gdm-password", desktop="ubuntu")
    return plasma


def gnome_locks(state, *, after):
    state.sleep(after)
    state.logind.update(state.path, locked=True)
    assert state.broker.apply_usable_time() is None  # Logind's signal wakes this pass.


def test_a_gnome_desktop_opened_at_zero_is_locked_again_every_time(gnome, caplog):
    state, logind = gnome, gnome.logind
    caplog.set_level("INFO")
    state.sleep(120)
    # Ending the time is GNOME's part. Without a lock to follow, the pass leaves the desktop alone.
    assert state.broker.apply_usable_time() is None and not logind.sessions[state.path].locked
    gnome_locks(state, after=0)
    for _ in range(3):
        # Logind signals the end of this lock, so nothing is asked in between.
        assert state.broker.zero_time_locks_hold() is None
        logind.update(state.path, locked=False)  # The child's own process ends the lock.
        assert state.broker.apply_usable_time() is None
        assert logind.sessions[state.path].locked
        assert state.broker.apply_usable_time() is None  # Logind's signal for the new lock.

    events = (diagnostic_events.decode(record.onpc_payload, component="broker")
              for record in caplog.records if hasattr(record, "onpc_payload"))
    logged = [(event["event"], event["fields"]) for event in events
              if event["event"] in ("core.zero-time-unlock", "core.usable-time-end")]
    assert logged == [("core.zero-time-unlock", {}), ("core.usable-time-end", {"outcome": "locked"})] * 3
    # GNOME keeps counting the use, and the child's apps keep running.
    state.usage.record_usage.assert_not_called()
    assert logind.sessions[state.path].idle is False and logind.delays == [] and state.running_apps.calls == []


@pytest.mark.parametrize("reason", ("time left", "grant", "limits off"))
def test_a_gnome_desktop_opened_with_time_or_without_limits_stays_open(gnome, reason):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=60 if reason == "time left" else 120)
    if reason == "grant":
        state.accounts.extension = (int(state.clock().timestamp()), 300)
    elif reason == "limits off":
        state.preferences.values[1001]["parent_control_enabled"] = False
        state.accounts.limit_type = 0
    logind.update(state.path, locked=False)
    delay = state.broker.apply_usable_time()
    assert not logind.sessions[state.path].locked
    if reason == "limits off":
        assert delay is None
    else:
        assert delay == USAGE_RECORD_SECONDS
        state.sleep(delay)
        assert state.broker.apply_usable_time() is None
        assert not logind.sessions[state.path].locked

    state.sleep(600)
    # The time is used up by now. The reopening check is settled, and expiry is GNOME's part.
    assert state.broker.apply_usable_time() is None
    assert not logind.sessions[state.path].locked


@pytest.mark.parametrize("away", ("switch", "sleep"))
def test_a_gnome_desktop_opened_at_zero_while_out_of_use_is_locked_on_return(gnome, away):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False, active=away != "switch")
    logind.stopping = away == "sleep"
    for _ in range(2):
        assert state.broker.apply_usable_time() is None
        assert not logind.sessions[state.path].locked

    logind.update(state.path, active=True)
    logind.stopping = False
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_a_gnome_desktop_seen_inactive_is_checked_on_return_without_a_signal(gnome):
    state, logind = gnome, gnome.logind
    state.sleep(120)
    logind.update(state.path, active=False)
    assert state.broker.apply_usable_time() is None
    assert not logind.sessions[state.path].locked

    logind.update(state.path, active=True)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_a_failed_relock_of_a_gnome_desktop_is_retried(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False)
    logind.on_lock = lambda _path: None  # GNOME Shell does not lock.
    with mock.patch(FAILURE_SINK) as reported:
        retry = state.broker.apply_usable_time()
    reported.assert_called_once()
    assert retry == 1 and not logind.sessions[state.path].locked

    # A pass that cannot read the sessions forgets neither the lock nor the retry.
    with mock.patch.object(logind, "for_user", side_effect=OSError("logind is unavailable")), \
            pytest.raises(SessionReadFailure):
        state.broker.apply_usable_time()
    logind.on_lock = None
    state.sleep(retry)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked

    # Nor is the new lock forgotten before a pass has seen it.
    with mock.patch.object(logind, "for_user", side_effect=OSError("logind is unavailable")), \
            pytest.raises(SessionReadFailure):
        state.broker.apply_usable_time()
    logind.update(state.path, locked=False)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


@pytest.mark.parametrize(("new_departure", "config_failure"), (
    pytest.param(False, False, id="same opening"),
    pytest.param(True, False, id="new lock and loss"),
    pytest.param(True, True, id="new lock and loss before config failure"),
))
def test_a_gnome_relock_keeps_its_retry_cutoff_until_a_new_departure(gnome, caplog, new_departure, config_failure):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False)
    logind.on_lock = lambda _path: None
    with mock.patch(FAILURE_SINK) as reported:
        retry = state.broker.apply_usable_time()
    reported.assert_called_once()
    assert retry == 1 and not logind.sessions[state.path].locked
    state.sleep(retry)

    logind.on_lock = None
    if new_departure:
        logind.update(state.path, locked=True)
        state.broker.note_session_unavailable(state.path)
        logind.update(state.path, locked=False)

    def slow_balance(_uid):
        state.sleep(10)  # The read finishes after the first attempt's retry cutoff.
        return 0

    if config_failure:
        other = local_session("other", 1003, service="sddm", desktop="KDE", active=False, idle=True)
        logind.sessions[other.path] = other
        failure = BackendFailure("broker configuration is unavailable")
        with (mock.patch.object(state.broker, "_load_config", side_effect=failure),
              pytest.raises(BackendFailure, match="broker configuration is unavailable")):
            state.broker.apply_usable_time(balance=slow_balance, retrying_lock=True)
        assert not logind.sessions[state.path].locked

    assert state.broker.apply_usable_time(balance=slow_balance, retrying_lock=True) is None
    assert logind.sessions[state.path].locked == new_departure
    if config_failure:
        assert logind.sessions[other.path] == other
    events = (diagnostic_events.decode(record.onpc_payload, component="broker")
              for record in caplog.records if hasattr(record, "onpc_payload"))
    assert sum(event["event"] == "core.zero-time-unlock" for event in events) == (2 if new_departure else 1)


def test_a_gnome_lock_that_ends_before_a_pass_reads_it_is_still_checked(gnome):
    state, logind = gnome, gnome.logind
    state.sleep(120)
    assert state.broker.apply_usable_time() is None and not logind.sessions[state.path].locked
    # GNOME locks at zero and a waiting process of the child ends that lock at
    # once. Logind signalled the lock, but every pass reads the desktop open.
    state.broker.note_session_unavailable(state.path)
    with mock.patch.object(logind, "for_user", side_effect=OSError("logind is unavailable")), \
            pytest.raises(SessionReadFailure):
        state.broker.apply_usable_time()
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


@pytest.mark.parametrize("grant_read_delay", (0, USAGE_RECORD_SECONDS + 1), ids=("prompt", "usage arrives during read"))
def test_time_left_on_a_reopened_gnome_desktop_is_believed_once_its_use_is_recorded(gnome, grant_read_delay):
    state, logind = gnome, gnome.logind
    started = int(state.clock().timestamp())
    gnome_locks(state, after=120)
    now = int(state.monotonic() * 1_000_000)
    logind.update(state.path, locked=False)
    record = (started, started + 120)
    list_sessions = logind.for_user

    def read_sessions(uid, *, timeout_seconds):
        if uid is not None:
            # GNOME starts counting anew between the two logind snapshots.
            logind.update(state.path, idle=False, idle_since_monotonic=now)
        return list_sessions(uid, timeout_seconds=timeout_seconds)

    def read_grant(_uid):
        if grant_read_delay:
            # The usage query already sampled the missing record when the grant read begins.
            state.sleep(grant_read_delay)
            state.records.append(record)
        return state.accounts.extension

    with (mock.patch.object(logind, "for_user", side_effect=read_sessions),
          mock.patch.object(state.accounts, "get_extension", side_effect=read_grant)):
        delay = state.broker.apply_usable_time()
    assert delay == max(0, USAGE_RECORD_SECONDS - grant_read_delay)
    assert not logind.sessions[state.path].locked

    if not grant_read_delay:
        state.records.append(record)
    state.sleep(delay)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_recent_idle_changes_do_not_delay_a_gnome_reopening_check(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False)
    list_sessions = logind.for_user
    idle_observations = iter((True, True, True, False))

    def read_sessions(uid, *, timeout_seconds):
        if uid is not None:
            # Several recent idle hints can otherwise keep the usage reader waiting for records.
            logind.update(state.path, idle=next(idle_observations, False),
                          idle_since_monotonic=int(state.monotonic() * 1_000_000))
        return list_sessions(uid, timeout_seconds=timeout_seconds)

    with mock.patch.object(logind, "for_user", side_effect=read_sessions):
        assert state.broker.apply_usable_time() == USAGE_RECORD_SECONDS
        state.usage.query_usage.assert_called_once()
        assert not logind.sessions[state.path].locked
        state.sleep(1)
        assert state.broker.apply_usable_time() == USAGE_RECORD_SECONDS - 1
        assert state.usage.query_usage.call_count == 2
        assert not logind.sessions[state.path].locked
        state.records.append((state.epoch, state.epoch + 120))
        state.sleep(USAGE_RECORD_SECONDS - 1)
        assert state.broker.apply_usable_time() is None
        assert state.usage.query_usage.call_count == 3
        assert logind.sessions[state.path].locked


def test_a_gnome_desktop_opened_with_its_time_unread_is_locked_again(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=60)
    assert state.broker._usable_deadlines == {}  # No earlier reading stands in for this one.
    logind.update(state.path, locked=False)
    # A process of the child can stop the read of its use. The unlock step refuses then, and so does this.
    def usage_times_out(*_args, **_bounds):
        state.sleep(30)
        raise TimeoutError("the usage read timed out")

    opened = state.monotonic()
    with mock.patch.object(state.usage, "query_usage", side_effect=usage_times_out) as query:
        assert state.broker.apply_usable_time() is None
    query.assert_called_once()
    assert state.monotonic() == opened + 30
    assert logind.sessions[state.path].locked

    # Time remains. Once it can be read, the child's next unlock stands.
    assert state.broker.apply_usable_time() is None
    logind.update(state.path, locked=False)
    assert state.broker.apply_usable_time() == USAGE_RECORD_SECONDS
    assert not logind.sessions[state.path].locked
    state.sleep(USAGE_RECORD_SECONDS)
    assert state.broker.apply_usable_time() is None
    assert not logind.sessions[state.path].locked
    assert state.broker._usable_deadlines == {}


@pytest.mark.parametrize("with_plasma", (False, True), ids=("gnome only", "inactive plasma"))
def test_a_gnome_desktop_relocks_when_the_local_clock_fails_with_a_cached_grant(gnome, with_plasma):
    state, logind = gnome, gnome.logind
    state.accounts.extension = (state.epoch, 300)
    assert state.broker._usable_seconds(1001) == 300  # Seed the cache used by broker-owned expiry.
    cached = state.broker._usable_deadlines.copy()
    gnome_locks(state, after=60)
    logind.update(state.path, locked=False)
    if with_plasma:
        other = local_session("other", 1003, service="sddm", desktop="KDE", active=False, idle=True)
        logind.sessions[other.path] = other

    with mock.patch.object(state.broker, "_now", side_effect=BackendFailure("local timezone is unavailable")):
        if with_plasma:
            with pytest.raises(BackendFailure, match="local timezone is unavailable"):
                state.broker.apply_usable_time()
            assert logind.sessions[other.path] == other
        else:
            assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked
    assert state.broker._usable_deadlines == cached


def test_a_plasma_accounting_failure_keeps_gnome_reopening_checks_scheduled(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False, idle_since_monotonic=int(state.monotonic() * 1_000_000))
    other = local_session("other", 1003, service="sddm", desktop="KDE", active=False, idle=True)
    logind.sessions[other.path] = other
    failure = BackendFailure("desktop use could not be counted")

    with (mock.patch.object(state.broker, "_count_desktop_use", side_effect=failure),
          mock.patch(FAILURE_SINK) as reported):
        with state.broker._request_lock:
            retry = state.broker.apply_usable_time()
            assert retry == 1
            assert not logind.sessions[state.path].locked
        state.sleep(retry)

        # The approval transaction has settled. The earlier usage record is still due.
        retry = state.broker.apply_usable_time()
        assert retry == USAGE_RECORD_SECONDS - 1
        assert not logind.sessions[state.path].locked
        reported.assert_called()

        state.records.append((state.epoch, state.epoch + 120))
        state.sleep(retry)
        with pytest.raises(BackendFailure, match="desktop use could not be counted"):
            state.broker.apply_usable_time()
    assert logind.sessions[state.path].locked
    assert logind.sessions[other.path] == other


def test_a_rolled_back_grant_does_not_end_the_gnome_relock_watch(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False)

    with state.broker._request_lock, mock.patch.object(state.accounts, "get_extension") as read_grant:
        # Approval has published its grant while it tries to activate the child extension.
        state.accounts.extension = (int(state.clock().timestamp()), 300)
        read_grant.return_value = state.accounts.extension
        retry = state.broker.apply_usable_time()
        assert not logind.sessions[state.path].locked
        read_grant.assert_not_called()
        # Activation fails, so approval restores the previous grant before releasing the lock.
        state.accounts.extension = (0, 0)

    assert retry == 1
    state.sleep(retry)
    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


def test_a_gnome_desktop_opened_with_its_limits_unread_is_checked_on_the_next_pass(gnome):
    state, logind = gnome, gnome.logind
    gnome_locks(state, after=120)
    logind.update(state.path, locked=False)
    with mock.patch.object(state.broker, "_load_request_preferences", side_effect=BackendFailure("unavailable")), \
            mock.patch(FAILURE_SINK):
        assert state.broker.apply_usable_time() is None
    assert not logind.sessions[state.path].locked  # Its desktop stays as it is until the limits can be read.

    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked


@pytest.mark.parametrize("prior_deadline", ("empty cache", "expired prior grant"))
def test_station_grant_expires_even_when_daily_usage_is_unavailable(plasma_station_approval, monkeypatch, prior_deadline):
    state, _, _ = plasma_station_approval
    assert submit_request(state.broker, "kiosk")[1] == "approved"
    if prior_deadline == "expired prior grant":
        assert state.broker.apply_usable_time() == 300
        state.sleep(300)
        assert submit_request(state.broker, "kiosk")[1] == "approved"
    else:
        assert state.broker._usable_deadlines == {}
    state.usage.query_usage.reset_mock()
    state.usage.query_usage.side_effect = OSError("completed use is unavailable")

    assert state.broker.apply_usable_time() == 300
    assert not state.logind.sessions[state.path].locked
    state.sleep(297)
    # The last verified deadline still applies if the native timer also goes away.
    read = mock.Mock(side_effect=OSError("the native timer is unavailable"))
    monkeypatch.setattr(state.accounts, "get_extension", read)
    assert state.broker.apply_usable_time() == 3
    assert not state.logind.sessions[state.path].locked
    state.sleep(3)
    assert state.broker.apply_usable_time() is None
    assert state.logind.sessions[state.path].locked
    assert read.call_count == 3  # The pass reads again under the lock before confirming expiry.
    state.usage.query_usage.assert_not_called()


@pytest.mark.parametrize("mode", ("native grant only", "daily and grant", "daily disabled on resume"))
def test_a_verified_grant_expires_during_suspend_even_if_the_timer_read_fails_on_resume(plasma, monkeypatch, mode):
    state, logind = plasma, plasma.logind
    monkeypatch.setattr(state.broker, "_plasma_policy", mock.Mock())
    state.preferences.values[1001]["parent_control_enabled"] = mode != "native grant only"
    state.accounts.extension = (state.epoch, 300)
    assert state.broker.apply_usable_time() == 300
    logind.stopping = True
    assert state.broker.apply_usable_time() is None
    monotonic_before_sleep = state.monotonic()

    monkeypatch.setattr(state.broker, "_now", lambda: state.clock() + timedelta(seconds=300))
    native_read = mock.Mock(side_effect=OSError("the native timer is unavailable"))
    monkeypatch.setattr(state.accounts, "get_extension", native_read)
    if mode == "daily disabled on resume":
        state.preferences.values[1001]["parent_control_enabled"] = False
    logind.stopping = False
    assert state.monotonic() == monotonic_before_sleep
    if mode == "daily and grant":
        assert state.broker.apply_usable_time() == 120
        assert not logind.sessions[state.path].locked
        state.sleep(120)
        native_read.reset_mock()

    assert state.broker.apply_usable_time() is None
    assert logind.sessions[state.path].locked
    assert native_read.call_count == 2  # Read again under the lock before accepting the cached expiry.


@pytest.mark.parametrize("remaining", (3, 30))
@pytest.mark.parametrize("source", ("native grant", "supplied balance"))
def test_the_deadline_recheck_schedules_new_usable_time(plasma_station_approval, source, remaining):
    state, _, _ = plasma_station_approval
    assert submit_request(state.broker, "kiosk")[1] == "approved"
    state.sleep(300)
    acquire = state.broker._acquire_request_lock
    if source == "supplied balance":
        balance = mock.Mock(side_effect=(0, remaining, 0, 0))
    else:
        balance = None

    def renew_before_recheck(kind, **kwargs):
        if source == "native grant" and kind == "usable-time-end":
            state.accounts.extension = (state.epoch + 300, remaining)
        return acquire(kind, **kwargs)

    with mock.patch.object(state.broker, "_acquire_request_lock", side_effect=renew_before_recheck):
        assert state.broker.apply_usable_time(balance=balance) == remaining
    assert not state.logind.sessions[state.path].locked
    state.sleep(remaining)
    assert state.broker.apply_usable_time(balance=balance) is None
    assert state.logind.sessions[state.path].locked


@pytest.mark.parametrize("tracking", (
    "fixed", "deadline", "replaced fixed", "fixed without credit", "deadline beside paused saved time",
))
def test_expired_grant_status_returns_a_settled_revision_for_deferred_approval(
        pause_transaction, saved_time_events, tracking):
    state = pause_transaction
    expired = state.accounts.extension = (state.epoch - 60, 60)
    paused = {"fixed": FixedGrant((state.epoch - 600, 65), ended_by_pause=True),
              "saved": SavedBalance(120)}
    before = seed_record(state.store, **{
        "fixed": {"fixed": FixedGrant(expired, sum(expired))},
        "deadline": {"deadline": expired},
        # Another writer replaced the tracked timer before it expired.
        "replaced fixed": {"fixed": FixedGrant((state.epoch - 600, 300), state.epoch - 300)},
        "fixed without credit": {"fixed": FixedGrant(expired, sum(expired)), "legacy_saved": False},
        "deadline beside paused saved time": {"deadline": expired, **paused},
    }[tracking])
    # Retirement keeps the paused entry and saved balance.
    kept = {"fixed": before.fixed} if before.saved else {}
    held = before.saved.seconds if before.saved else 0
    queued = []

    status = state.broker.get_grant_status(991, 1001, 300, schedule_recovery=queued.append)

    assert status.revision == before.revision + 1
    assert (status.daily_remaining_seconds, status.total_seconds, status.estimate_seconds) == (
        120, 120 + held, 420 + held)
    assert (status.running_mode, status.running_end_epoch_seconds, status.grant_remaining_seconds,
            status.running_beyond_daily_seconds, status.saved_seconds) == ("none", 0, held, 0, held)
    assert state.record() == GrantRecord(1001, "child", status.revision, saved=before.saved, **kept)
    assert state.broker.get_grant_status(991, 1001, 300, schedule_recovery=queued.append) == status
    assert "core.grant-status-recovery" not in saved_time_events(("core.grant-expiry-settled", {}))
    result = state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False, status.revision)

    assert (result.result_code, result.pause_error, result.saved_seconds) == ("saved", "", held + 300)
    assert state.record() == GrantRecord(1001, "child", status.revision + 1,
                                         saved=SavedBalance(held + 300), **kept)
    assert state.accounts.extension == expired and state.accounts.filter == (False, ("org.example.Game",))
    state.sessions.lock.assert_not_called()
    assert queued == state.writes == state.running_apps.calls == []


@pytest.mark.parametrize("changed", (
    "first timer sample", "second timer sample", "grant record", "clear fails",
    "clear fails before replacement", "clear fails after publication",
))
def test_grant_status_clears_only_its_own_app_retry_when_it_observes_a_replacement(pause_transaction, changed):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    saved = SavedBalance(300)
    before = seed_record(state.store, saved=saved, entry_app_retry=(0, 0))
    assert grant_status(state).revision == before.revision
    assert state.record() == before

    expired = (state.epoch - 60, 60)
    queued = []
    if changed.startswith("clear fails"):
        state.accounts.extension = expired
        write = state.store.write
        cleared = replace(before, revision=before.revision + 1, entry_app_retry=None)

        def fail_clear(record):
            assert record == replace(before, entry_app_retry=None)
            if changed == "clear fails after publication":
                write(record)
            raise GrantStoreError(PRIVATE_DIAGNOSTIC_INPUT)

        with mock.patch.object(state.store, "write", side_effect=fail_clear) as failed:
            with pytest.raises(RecoveryPending, match="session app retry could not be stored"):
                state.broker.get_grant_status(1001, 1001, schedule_recovery=queued.append)
            assert queued == [1001]
            state.accounts.extension = (0, 0)
            if changed == "clear fails before replacement":
                assert state.record() == before
                # The new record authorizes its own retry, even while writes
                # by the broker are still unavailable.
                state.accounts.extension = (state.epoch, 0)
                replacement = write(replace(before, saved=SavedBalance(600), entry_app_retry=state.accounts.extension))
                state.broker.recover_grant(queued[0])
                assert grant_status(state).revision == replacement.revision
                assert state.record() == replacement
                cleared = replace(replacement, revision=replacement.revision + 1, entry_app_retry=None)
                failed.assert_called_once()
            elif changed == "clear fails after publication":
                assert state.record() == cleared
                state.broker.recover_grant(queued[0])
                assert not state.broker.prepare_own_session(1001)
                failed.assert_called_once()
            else:
                state.broker.recover_grant(queued[0])
                with pytest.raises(RecoveryPending, match="session app retry could not be stored"):
                    state.broker.prepare_own_session(1001)
                assert state.record() == before and failed.call_count == 3

        state.accounts.extension = (0, 0)
        assert not state.broker.prepare_own_session(1001)
        assert state.record() == cleared
        assert state.writes == state.running_apps.calls == []
        return
    if changed == "second timer sample":
        # A replacement at the second sample invalidates the retry before
        # returning Busy for the changed time status.
        with mock.patch.object(state.accounts, "get_extension", side_effect=((0, 0), expired)):
            with pytest.raises(Busy, match="native grant changed"):
                state.broker.get_grant_status(1001, 1001, schedule_recovery=queued.append)
        assert queued == [1001]
    elif changed == "grant record":
        state.accounts.extension = expired
        used = state.usage.query_usage.return_value
        replacement = None

        def replace_before_sampling(*_args, **_kwargs):
            nonlocal replacement
            assert not state.broker._request_lock.locked()
            replacement = seed_record(state.store, saved=SavedBalance(600), entry_app_retry=expired)
            return used

        with (mock.patch.object(state.usage, "query_usage", side_effect=replace_before_sampling),
              mock.patch.object(state.accounts, "get_extension") as native_sample):
            with pytest.raises(Busy):
                state.broker.get_grant_status(1001, 1001, schedule_recovery=queued.append)
        native_sample.assert_not_called()
        assert replacement is not None and state.record() == replacement
        assert queued == []
    else:
        state.accounts.extension = expired
        read_live = state.accounts.get_extension
        contested = False

        def attempt_other_child_entry(uid, **kwargs):
            nonlocal contested
            if not contested:
                contested = True
                with pytest.raises(Busy):
                    state.broker.prepare_own_session(1002)
            return read_live(uid, **kwargs)

        with mock.patch.object(state.accounts, "get_extension", side_effect=attempt_other_child_entry):
            status = state.broker.get_grant_status(1001, 1001, schedule_recovery=queued.append)
        assert contested
        assert status.revision == before.revision + 1 and status.saved_seconds == saved.seconds
        assert queued == []
    if changed != "grant record":
        assert state.record() == replace(before, revision=before.revision + 1, entry_app_retry=None)

    state.accounts.extension = (0, 0)
    assert not state.broker.prepare_own_session(1001)
    assert state.record().entry_app_retry is None
    assert state.writes == state.running_apps.calls == []


@pytest.mark.parametrize("change", ("native tuple", "wall clock", "persistence failure"))
def test_grant_status_requires_verified_expiry_retirement(pause_transaction, monkeypatch, saved_time_events, change):
    state = pause_transaction
    expired = state.accounts.extension = (state.epoch - 60, 60)
    before = seed_record(state.store, fixed=FixedGrant(expired, sum(expired)))
    read = state.accounts.get_extension

    def change_during_retirement(uid):
        if state.reads:
            if change == "native tuple":
                state.accounts.extension = (state.epoch, 300)
            elif change == "wall clock":
                state.broker._now = lambda: state.clock() - timedelta(seconds=1)
        return read(uid)

    monkeypatch.setattr(state.accounts, "get_extension", change_during_retirement)
    if change == "persistence failure":
        monkeypatch.setattr(state.store, "write", mock.Mock(side_effect=GrantStoreError(PRIVATE_DIAGNOSTIC_INPUT)))

    def schedule_recovery(uid):
        assert not state.broker._request_lock.locked()
        queued.append(uid)

    queued = []
    expected = RecoveryPending if change == "persistence failure" else Busy
    with pytest.raises(expected):
        state.broker.get_grant_status(991, 1001, schedule_recovery=schedule_recovery)

    assert state.record() == before and state.writes == []
    assert queued == ([] if change == "wall clock" else [1001])
    if change == "persistence failure":
        logged = saved_time_events(("core.grant-status-recovery", {"reason": "expiry-retirement-unverified"}))
    else:
        logged = saved_time_events()
        assert "core.grant-status-recovery" not in logged
    assert "core.grant-expiry-settled" not in logged


@pytest.mark.parametrize("change", ("lock held", "transaction advanced", "record changed", "account renamed"))
def test_expiry_retirement_refuses_changes_after_the_unlocked_read(
        pause_transaction, monkeypatch, saved_time_events, change):
    state = pause_transaction
    broker = state.broker
    state.accounts.extension = (state.epoch - 60, 60)
    before = seed_record(state.store, fixed=FixedGrant(state.accounts.extension, sum(state.accounts.extension)))
    calculate = broker._daily_remaining

    def change_before_retirement(*args, **kwargs):
        # Status calculation follows the unlocked reads and precedes the retirement lock.
        if change == "lock held":
            broker._request_lock.acquire()
        elif change == "transaction advanced":
            assert broker._acquire_request_lock()
            broker._release_request_lock()
        elif change == "record changed":
            state.store.write(state.record())
        else:
            state.accounts.users[1001] = replace(state.accounts.users[1001], username="replacement")
        return calculate(*args, **kwargs)

    def schedule_recovery(uid):
        assert not broker._request_lock.locked()
        queued.append(uid)

    monkeypatch.setattr(broker, "_daily_remaining", change_before_retirement)
    queued = []
    try:
        with pytest.raises(RecoveryPending if change == "account renamed" else Busy):
            broker.get_grant_status(991, 1001, schedule_recovery=schedule_recovery)
    finally:
        if change == "lock held":
            broker._request_lock.release()

    revision = before.revision + (change == "record changed")
    assert state.record() == replace(before, revision=revision) and state.writes == []
    assert queued == ([1001] if change == "account renamed" else [])
    expected = {
        "lock held": [("core.transaction-busy", {"requested": "grant-recovery", "holder": "other",
                                                 "elapsed_ms": 0, "holder_known": False})],
        "account renamed": [("core.grant-status-recovery", {"reason": "account-invalidation"})],
    }.get(change, [])
    assert "core.grant-expiry-settled" not in saved_time_events(*expected)


@pytest.mark.parametrize("failure", ("account deleted", "read unavailable"))
def test_expired_grant_status_fences_only_confirmed_account_loss(pause_transaction, saved_time_events, failure):
    state = pause_transaction
    expired = state.accounts.extension = (state.epoch - 60, 60)
    before = seed_record(state.store, fixed=FixedGrant(expired, sum(expired)))
    child = state.accounts.users[1001]
    read = state.accounts.get_extension
    queued = []

    def fail_final_read(uid):
        if not state.reads:
            return read(uid)
        if failure == "read unavailable":
            raise TimeoutError("extension read timed out")
        del state.accounts.users[uid]
        missing = AccountMissing("account does not exist")
        if binding.called:
            raise GrantAccountChanged("saved-time account changed") from missing
        raise missing

    with (
        mock.patch.object(state.accounts, "bind_grant_mutations",
                          wraps=state.accounts.bind_grant_mutations) as binding,
        mock.patch.object(state.accounts, "get_extension", side_effect=fail_final_read),
        mock.patch.object(state.store, "clear", side_effect=GrantStoreError("store unavailable")),
    ):
        expected = AccessDenied if failure == "account deleted" else BackendFailure
        with pytest.raises(expected):
            state.broker.get_grant_status(991, 1001, schedule_recovery=queued.append)

    assert queued == [] and state.record() == before
    state.accounts.users[1001] = child
    if failure == "account deleted":
        with pytest.raises(RecoveryPending):
            state.broker.get_grant_status(991, 1001, schedule_recovery=queued.append)
        assert queued == [1001]
        saved_time_events(("core.grant-status-recovery", {"reason": "account-invalidation"}))
        state.broker.recover_grant(queued.pop())
    status = state.broker.get_grant_status(991, 1001, schedule_recovery=queued.append)
    assert state.record() == GrantRecord(1001, "child", before.revision + 1)
    assert status.revision == before.revision + 1 and queued == state.writes == []


def test_expired_fixed_credit_stays_retired_after_restart_and_clock_rewind(pause_transaction):
    state = pause_transaction
    expired = state.accounts.extension = (state.epoch - 300, 300)
    seed_record(state.store, fixed=FixedGrant(expired, sum(expired)))
    state.broker.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    state.restart()
    state.broker._now = lambda: state.clock() - timedelta(seconds=180)
    queued = []
    with pytest.raises(RecoveryPending):
        state.broker.get_grant_status(991, 1001, schedule_recovery=queued.append)

    assert queued == [1001]
    state.broker.recover_grant(queued.pop())
    status = state.broker.get_grant_status(991, 1001, schedule_recovery=queued.append)
    assert (status.running_mode, status.grant_remaining_seconds, status.running_beyond_daily_seconds) == (
        "deadline", 60, 0,
    )
    with pytest.raises(Stale, match="no running grant to pause"):
        state.pause(status.revision)
    assert state.record().saved is None and state.writes == queued == []


def test_deferred_approval_checks_accumulated_limit_and_preserves_daily_allowance(
        pause_transaction, saved_time_events):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    before = seed_record(state.store, saved=SavedBalance(MAX_SAVED_SECONDS - 300, MAX_SAVED_SECONDS - 300))
    with pytest.raises(InvalidRequest, match="approved-time limit"):
        state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 301, False, before.revision)
    assert state.broker._authorizer.calls == []
    assert state.record() == before

    result = state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False,
                                                  before.revision)
    assert (result.result_code, result.pause_error, result.saved_seconds) == ("saved", "", MAX_SAVED_SECONDS)
    # Without soft apps, the saved soft-app time stays as it was.
    assert state.record().saved == SavedBalance(MAX_SAVED_SECONDS, MAX_SAVED_SECONDS - 300)
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    assert state.accounts.extension == (0, 0)
    state.sessions.lock.assert_not_called()
    logged = saved_time_events(
        ("grant.deferred-approval", {"surface": "kiosk", "outcome": "failed", "saved_seconds": 0}),
        ("grant.deferred-approval", {"surface": "kiosk", "outcome": "saved", "saved_seconds": MAX_SAVED_SECONDS}),
    )
    assert logged.isdisjoint({"core.032", "core.grant-rest-of-day", "grant.observed-timed"})
    status = state.broker.get_time_status(991, 1001, 0)
    assert status.daily_allowance_remaining_seconds == 120
    assert status.one_time_grant_remaining_seconds == 0


def test_deferred_approval_reports_an_unconfirmed_save(pause_transaction):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    before = seed_record(state.store, saved=SAVED)
    with mock.patch.object(data_migration, "_fsync_directory", side_effect=OSError(PRIVATE_DIAGNOSTIC_INPUT)):
        with pytest.raises(RecoveryPending, match="saved grant durability is uncertain"):
            state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, True, before.revision)
    # The replacement is complete either way: a reader sees one whole balance.
    assert state.record() == replace(before, revision=before.revision + 1,
                                     saved=SavedBalance(SAVED.seconds + 300, 300))


def test_deferred_approval_reports_an_unconfirmed_transfer_intent(pause_transaction, saved_time_events):
    state = pause_transaction
    state.preferences.values[1001]["daily_time_limit_minutes"] = 15  # The grant adds nothing.
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    with mock.patch.object(data_migration, "_fsync_directory", side_effect=OSError(PRIVATE_DIAGNOSTIC_INPUT)):
        with pytest.raises(RecoveryPending, match="intent durability is uncertain"):
            state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, True, before.revision)

    pending = state.record()
    assert pending == replace(before, revision=before.revision + 1, intent=pending.intent)
    assert pending.intent.saved == SavedBalance(300, 300)
    assert state.accounts.extension == state.source and state.writes == []
    scheduled = []
    with pytest.raises(RecoveryPending):
        state.broker.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001]
    saved_time_events(
        ("grant.deferred-approval", {"surface": "kiosk", "outcome": "failed", "saved_seconds": 0}),
        ("core.grant-status-recovery", {"reason": "pause-intent"}),
    )
    state.broker.recover_grant(scheduled.pop())
    assert state.record() == replace(before, revision=before.revision + 2)
    assert state.accounts.extension == state.source


@pytest.mark.parametrize("allow_soft", (False, True))
@pytest.mark.parametrize(("condition", "error"), [
    ("daily covers remaining", None), ("expires at cutover", None), ("native write", BackendFailure),
])
def test_deferred_approval_first_clears_a_fixed_grant_that_adds_nothing(
        pause_transaction, condition, error, allow_soft, saved_time_events, monkeypatch):
    state = pause_transaction
    state.preferences.values[1001]["daily_time_limit_minutes"] = 15
    if condition == "expires at cutover":
        state.source = state.accounts.extension = (state.epoch - 60, 62)
    # Soft-app time runs to the grant's end.
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    if condition == "native write":
        monkeypatch.setattr(state.accounts, "set_extension",
                            mock.Mock(side_effect=OSError("shortening failed")))

    if error is not None:
        with pytest.raises(error):
            state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, allow_soft, before.revision)
        assert state.record() == replace(before, revision=before.revision + 2)
        assert state.accounts.extension == state.source
        assert state.writes == []
    else:
        result = state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, allow_soft,
                                                      before.revision)
        assert (result.result_code, result.pause_error, result.saved_seconds) == ("saved", "", 300)
        # The soft-app time left at the cutover is saved, as a pause saves it, plus
        # the minutes approved with soft apps, never more than the saved minutes:
        # 595 seconds are left, or none when the grant ends before the cutover.
        soft = 300 if allow_soft or condition == "daily covers remaining" else 0
        assert state.record().saved == SavedBalance(300, soft)
        assert state.record().intent is None
        if condition == "expires at cutover":
            assert state.accounts.extension == state.source
            assert state.writes == []
            assert sum(state.accounts.extension) <= state.clock().timestamp()
        else:
            assert state.accounts.extension == state.destination
    assert state.running_apps.calls == []
    state.sessions.lock.assert_not_called()
    recovery = [("grant.recovery", {"stage": "pause", "outcome": "source-retained"})] \
        if condition == "native write" else []
    saved_time_events(
        *recovery,
        ("grant.deferred-approval", {"surface": "kiosk", "outcome": "failed" if error else "saved",
                                     "saved_seconds": 0 if error else 300}),
    )


@pytest.mark.parametrize(("change", "error"), [
    ("rest of day", InvalidRequest), ("cross-account rest of day", AccessDenied),
    ("stale at entry", Stale), ("stale after prompt", Stale),
    ("native replacement", Stale), ("native revival after prompt", Stale),
    ("approver replaced", AccessDenied), ("preferences changed", AccessDenied),
    ("child promoted", AccessDenied),
])
def test_deferred_approval_revalidates_after_the_prompt(pause_transaction, change, error):
    state = pause_transaction
    state.preferences.values[1001]["daily_time_limit_minutes"] = 15  # The grant adds nothing.
    if change == "native revival after prompt":
        state.source = state.accounts.extension = (state.epoch - 60, 50)
    fixed = None if change == "native revival after prompt" else FixedGrant(state.source, sum(state.source))
    before = seed_record(state.store, fixed=fixed)
    authorizer = state.broker._authorizer
    original_child = state.accounts.users[1001]

    def during_prompt():
        if change == "stale after prompt":
            state.store.write(before)
        elif change == "native replacement":
            state.accounts.extension = (state.epoch, 700)
        elif change == "native revival after prompt":
            state.broker._now = lambda: state.clock() - timedelta(seconds=20)
        elif change == "approver replaced":
            admin = state.accounts.users[1003]
            state.accounts.users[1003] = replace(admin, username="replacement")
        elif change == "preferences changed":
            state.preferences.values[1001]["parent_control_enabled"] = False
        elif change == "child promoted":
            state.accounts.users[1001] = replace(original_child, is_admin=True)

    authorizer.callback = during_prompt
    revision = before.revision - 1 if change == "stale at entry" else before.revision
    caller = 1002 if change == "cross-account rest of day" else 991
    seconds = 0 if change in {"rest of day", "cross-account rest of day"} else 300
    with pytest.raises(error):
        state.broker.request_deferred_access(caller, ":1.42", 1001, 1003, seconds, True, revision)
    if change in {"rest of day", "cross-account rest of day", "stale at entry"}:
        assert authorizer.calls == []
    else:
        assert len(authorizer.calls) == 1 and authorizer.pending.closed
        # A revived timer keeps its tuple, so only the transfer itself can refuse it.
        assert authorizer.pending.admitted == (change == "native revival after prompt")
    if change == "child promoted":
        assert state.record() == GrantRecord(1001, "child", before.revision + 1)
        state.accounts.users[1001] = original_child
        state.broker.recover_grant(1001)
        after = state.record()
        assert after.deadline == state.accounts.extension == state.source
        assert (after.fixed, after.saved, after.intent) == (None, None, None)
    else:
        assert state.record() == replace(before, revision=before.revision + (change == "stale after prompt"))
    assert not any(event[0].startswith("set_") for event in state.accounts.events)
    state.sessions.lock.assert_not_called()


@pytest.mark.parametrize("change", ("expiry only", "competing save", "retry only"))
def test_deferred_approval_accepts_expiry_only_settlement_during_the_prompt(pause_transaction, change):
    state = pause_transaction
    state.preferences.values[1001]["daily_time_limit_minutes"] = 15  # The grant adds nothing.
    saved = SavedBalance(120)
    if change == "retry only":
        state.accounts.extension = (0, 0)
        before = seed_record(state.store, saved=saved, entry_app_retry=(0, 0))
    else:
        before = seed_record(state.store, fixed=FixedGrant(state.source), entry_app_retry=state.source)

    def during_prompt():
        if change == "retry only":
            assert state.broker.prepare_own_session(1001)
            assert state.record() == replace(before, revision=before.revision + 1, entry_app_retry=None)
            return
        state.sleep(sum(state.source) - state.epoch)
        if change == "competing save":
            changed = seed_record(state.store, fixed=None, saved=saved)
            assert changed.revision == before.revision + 1 and changed.entry_app_retry is None
        else:
            assert grant_status(state).running_mode == "none"
            assert state.record() == GrantRecord(1001, "child", before.revision + 1)

    state.broker._authorizer.callback = during_prompt
    if change != "expiry only":
        with pytest.raises(Stale, match="grant record changed during authorization"):
            state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False, before.revision)
        assert state.record().saved == saved
        return
    result = state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False, before.revision)
    assert (result.result_code, state.record().saved) == ("saved", SavedBalance(300))


def test_deferred_approval_refuses_a_new_deadline_between_recovery_and_prompt(
        pause_transaction, monkeypatch):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    before = seed_record(state.store, saved=SAVED)
    reconcile = state.broker._reconcile_grant_locked

    def write_native_after_reconciliation(target, record):
        settled = reconcile(target, record)
        state.accounts.extension = state.source
        return settled

    monkeypatch.setattr(state.broker, "_reconcile_grant_locked", write_native_after_reconciliation)
    with pytest.raises((Stale, RecoveryPending)):
        state.broker.request_deferred_access(991, ":1.42", 1001, 1003, 300, False, before.revision)

    assert state.record() == before
    assert state.accounts.extension == state.source
    assert state.broker._authorizer.calls == []
    state.sessions.lock.assert_not_called()
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


@pytest.mark.parametrize("phase", ("before prompt", "after approval"))
def test_deferred_approval_is_cancelled_when_the_requester_leaves(pause_transaction, monkeypatch, phase):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    state.sessions.resolve.return_value = state.child
    state.use_up_daily()
    before = seed_record(state.store, saved=SAVED)
    authorizer = state.broker._authorizer
    if phase == "before prompt":
        reconcile = state.broker._reconcile_grant_locked

        def replace_session(target, record):
            settled = reconcile(target, record)
            state.sessions.resolve.return_value = local_session("replacement", 1001)
            return settled

        monkeypatch.setattr(state.broker, "_reconcile_grant_locked", replace_session)
    else:
        def cancel_before_admission(*_args, **_kwargs):
            if authorizer.pending is not None:
                authorizer.pending.cancel()
            return state.child

        state.sessions.resolve.side_effect = cancel_before_admission

    result = state.broker.request_deferred_access(1001, ":1.42", 1001, 1003, 300, False,
                                                  before.revision)

    assert result.result_code == "cancelled" and result.saved_seconds is None
    assert len(authorizer.calls) == (phase == "after approval")
    if authorizer.pending is not None:
        assert authorizer.pending.closed and not authorizer.pending.admitted
    assert state.record() == before
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


@pytest.mark.parametrize("caller, soft_app_left", (
    (991, "whole grant"), (1001, "whole grant"), (991, 100), (991, 0),
))
def test_pause_conserves_seconds_at_boundary_and_restores_strict_policy_on_entry(
        pause_transaction, caller, soft_app_left):
    state = pause_transaction
    state.use_up_daily()
    if caller == 1001:
        state.overlay_lock()
    soft_app_end = sum(state.source) if soft_app_left == "whole grant" else state.epoch + soft_app_left
    before = seed_record(state.store, fixed=FixedGrant(state.source, soft_app_end))
    # File persistence consumes part of the same write/read-back budget.
    write_record = state.store.write

    def write_with_delay(record):
        if record.intent is not None:
            state.sleep(1)
        return write_record(record)

    with mock.patch.object(state.store, "write", side_effect=write_with_delay):
        assert state.pause(before.revision, caller=caller) is None

    transfer_at = state.epoch + TRANSFER_MARGIN_SECONDS
    running = remaining_seconds(state.source, transfer_at)
    assert (state.accounts.extension, sum(state.accounts.extension)) == (state.destination, transfer_at)
    # The saved grant keeps the soft-app time left at the cutover, and none after it ended.
    saved_soft = {"whole grant": running, 100: 100 - TRANSFER_MARGIN_SECONDS, 0: 0}[soft_app_left]
    assert state.record() == replace(before, revision=before.revision + 2, intent=None,
                                     fixed=FixedGrant(state.destination, ended_by_pause=True, credit_seconds=0),
                                     saved=SavedBalance(running, saved_soft))
    assert grant_status(state).soft_app_seconds == saved_soft
    assert state.writes == [(1, 100 + TRANSFER_MARGIN_SECONDS)]
    assert state.writes[0] in state.reads
    assert state.sessions.lock.call_count == (caller == 1001)
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert state.running_apps.calls == []

    # The saved balance is published after the cutover, then the child returns.
    assert state.elapsed() == TRANSFER_MARGIN_SECONDS
    state.sessions.resolve.return_value = state.child
    after = state.record()
    assert state.broker.prepare_own_session(1001)
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert [name for name, *_ in state.running_apps.calls] == ["preflight", "terminate"]
    assert state.record() == after
    assert state.accounts.extension == state.destination
    # Saved soft-app time does not hold back a settings save.
    state.broker._extensions = Extensions()
    assert SETTINGS_SAVES["app limits"](state)["parent_control_enabled"] is True


@pytest.mark.parametrize("failure", ["request-failed", "lock-unconfirmed"])
def test_pause_bounds_its_wait_for_the_lock(pause_transaction, failure, saved_time_events):
    state = pause_transaction
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    state.overlay_lock()
    state.sessions.lock.side_effect = OSError(PRIVATE_DIAGNOSTIC_INPUT) if failure == "request-failed" else None
    with pytest.raises(BackendFailure):
        state.pause(before.revision, caller=1001)
    # A request that stays unconfirmed is repeated each second of the wait.
    assert state.sessions.lock.call_count == (1 if failure == "request-failed" else 5)
    assert state.elapsed() == pytest.approx(0 if failure == "request-failed" else 5)
    assert state.record() == before and state.writes == []
    saved_time_events(
        ("grant.lock", {"operation": "pause", "surface": "child", "outcome": failure}),
        ("grant.pause", {"surface": "child", "outcome": "failed", "transferred_seconds": 0}),
    )


def test_overlay_pause_locks_other_desktops_before_its_own(pause_transaction):
    state = pause_transaction
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    sessions = {session.path: session for session in (
        state.child, local_session("other", 1001, active=False, state="online"),
        local_session("locked", 1001, locked=True), local_session("tty", 1001, kind="tty"),
        local_session("remote", 1001, remote=True),
    )}
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: tuple(sessions.values())
    state.sessions.get.side_effect = lambda path, **_kwargs: sessions[path]
    state.sessions.resolve.side_effect = lambda *_args, **_kwargs: sessions[state.child.path]

    def lock(session_id, **_kwargs):
        path, = (path for path, session in sessions.items() if session.session_id == session_id)
        sessions[path] = replace(sessions[path], locked=True)

    state.sessions.lock.side_effect = lock
    state.pause(before.revision, caller=1001)
    assert [call.args[0] for call in state.sessions.lock.call_args_list] == ["other", "child"]
    assert state.record().saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS, 600 - TRANSFER_MARGIN_SECONDS)


@pytest.mark.parametrize("session", ["playing", "switched away"])
def test_station_saves_the_grant_only_when_the_child_is_not_playing(pause_transaction, session):
    state = pause_transaction
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    desktop = state.child if session == "playing" else replace(state.child, active=False, state="online")
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (desktop,)
    state.sessions.get.side_effect = lambda *_args, **_kwargs: desktop

    def lock(*_args, **_kwargs):
        nonlocal desktop
        desktop = replace(desktop, locked=True)

    state.sessions.lock.side_effect = lock
    if session == "playing":
        with pytest.raises(DesktopInUse):
            state.pause(before.revision)
        state.sessions.lock.assert_not_called()
        assert state.record() == before and state.writes == []
    else:
        state.pause(before.revision)
        state.sessions.lock.assert_called_once()
        assert state.record().saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS, 600 - TRANSFER_MARGIN_SECONDS)


@pytest.mark.parametrize(("caller", "ticking"), [(1001, True), (1001, False), (991, True)])
def test_the_grant_cannot_be_saved_alone_while_daily_allowance_would_tick_on(pause_transaction, caller, ticking):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    state.overlay_lock()
    desktop = counting(state, 100) if ticking else state.child
    state.sessions.resolve.return_value = desktop if caller == 1001 else state.kiosk
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (desktop,)
    with pytest.raises(Stale, match="signs the child out"):
        state.pause(before.revision, caller=caller)
    assert state.record() == before and state.writes == []
    state.sessions.lock.assert_not_called()


def test_pause_cutover_uses_new_daily_allowance_after_midnight(pause_transaction):
    state = pause_transaction
    state.sleep(seconds_until_local_midnight(state.clock()) - 2)
    capture = int(state.clock().timestamp())
    state.source = state.accounts.extension = (capture - 60, 150)
    state.usage.query_usage.return_value = ((capture - 120, capture),)
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))

    with pytest.raises(Stale, match="no approved time beyond the daily allowance"):
        state.pause(before.revision)
    assert state.record() == before and state.accounts.extension == state.source
    assert state.writes == []


def test_pausing_waits_for_a_change_in_progress(pause_transaction):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    assert state.broker._acquire_request_lock("plasma-policy")
    threading.Timer(0.05, state.broker._release_request_lock).start()
    state.pause(before.revision)
    assert state.record().saved is not None


def test_pause_contention_reports_saved_time_operation_categories(
        pause_transaction, caplog, saved_time_events, monkeypatch):
    monkeypatch.setattr("oh_no_parent_control.core.TRANSACTION_WAIT_SECONDS", 0)
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    write = state.store.write

    def write_with_competing_request(record):
        if record.intent is not None:
            with pytest.raises(Busy):
                state.broker.use_saved_time(991, ":1.42", 1001, before.revision)
        return write(record)

    with mock.patch.object(state.store, "write", side_effect=write_with_competing_request):
        state.pause(before.revision)

    contention, = [diagnostic_events.decode(record.onpc_payload)["fields"] for record in caplog.records
                   if record.name == "onpc.core" and "core.transaction-busy" in record.onpc_payload]
    saved_time_events(
        ("core.transaction-busy", {"requested": "redemption", "holder": "pause", "holder_known": True,
                                   "elapsed_ms": contention["elapsed_ms"]}),
        ("grant.pause", {"surface": "kiosk", "outcome": "committed",
                         "transferred_seconds": 600 - TRANSFER_MARGIN_SECONDS - 120}),
    )


@pytest.mark.parametrize(("refusal", "error", "locks"), [
    ("stale revision", Stale, 0), ("deadline tuple", Stale, 0), ("expired", Stale, 0),
    ("expires at cutover", Stale, 1), ("replacement during capture", Stale, 1),
    ("failed lock", BackendFailure, 1), ("missing usage", BackendFailure, 0),
])
def test_pause_refusal_preserves_time_and_apps(pause_transaction, refusal, error, locks):
    state = pause_transaction
    source = state.source
    if refusal == "expired":
        source = (state.epoch - 70, 60)
    elif refusal == "expires at cutover":
        source = (state.epoch - 60, 60 + TRANSFER_MARGIN_SECONDS)
    elif refusal == "deadline tuple":
        source = (state.epoch, 50)
    state.accounts.extension = source
    before = (seed_record(state.store, deadline=source) if refusal == "deadline tuple"
              else seed_record(state.store, fixed=FixedGrant(source, sum(source))))
    state.overlay_lock()
    state.use_up_daily()
    if refusal == "missing usage":
        state.usage.query_usage.side_effect = OSError("usage unavailable")
    initial_lock = state.sessions.lock.side_effect
    if refusal == "failed lock":
        state.sessions.lock.side_effect = RuntimeError("lock unavailable")
    elif refusal == "replacement during capture":
        def replace_during_lock(*args, **kwargs):
            initial_lock(*args, **kwargs)
            state.accounts.extension = (state.epoch, 50)

        state.sessions.lock.side_effect = replace_during_lock
    revision = before.revision - 1 if refusal == "stale revision" else before.revision
    with pytest.raises(error):
        state.pause(revision, caller=1001)

    assert state.sessions.lock.call_count == locks
    expected = (state.epoch, 50) if refusal in {"deadline tuple", "replacement during capture"} else source
    assert state.accounts.extension == expected
    expected_record = replace(before, revision=before.revision + 1, fixed=None) if refusal == "expired" else before
    assert state.record() == expected_record
    assert state.writes == state.running_apps.calls == []
    assert state.accounts.filter == (False, ("org.example.Game",))


@pytest.mark.parametrize("outcome", (
    "source", "late write", "unreadable verify", "external", "stalled write", "stalled readback",
))
def test_pause_resolves_uncertain_write_from_live_tuple_at_boundary(pause_transaction, outcome, saved_time_events):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    replacement = (state.epoch, 50)
    read, write = state.accounts.get_extension, state.accounts.set_extension
    attempted = False
    observations = []

    def attempt(uid, grant, **bounds):
        nonlocal attempted
        assert state.record().intent.destination == grant
        attempted = True
        if outcome == "external":
            state.accounts.extension = replacement
        elif outcome == "late write":
            raise TimeoutError(PRIVATE_DIAGNOSTIC_INPUT)
        elif outcome in {"unreadable verify", "stalled write", "stalled readback"}:
            write(uid, grant, **bounds)
            if outcome == "stalled write":
                state.sleep(TRANSFER_MARGIN_SECONDS + 1)

    def observe(uid, *, deadline=None):
        if attempted:
            observations.append(state.elapsed())
            if state.elapsed() >= TRANSFER_MARGIN_SECONDS and outcome == "late write":
                state.accounts.extension = state.destination
            elif state.elapsed() < TRANSFER_MARGIN_SECONDS and outcome == "unreadable verify":
                raise TimeoutError("read-back unavailable")
        live = read(uid, deadline=deadline)
        if attempted and outcome == "stalled readback" and state.elapsed() < TRANSFER_MARGIN_SECONDS:
            state.sleep(TRANSFER_MARGIN_SECONDS + 1)
        return live

    with mock.patch.object(state.accounts, "set_extension", side_effect=attempt) as writes, \
            mock.patch.object(state.accounts, "get_extension", side_effect=observe):
        if outcome in {"source", "external"}:
            with pytest.raises(BackendFailure):
                state.pause(before.revision)
        else:
            assert state.pause(before.revision) is None

    writes.assert_called_once()
    stalled = outcome in {"stalled write", "stalled readback"}
    assert observations[-1] == pytest.approx(TRANSFER_MARGIN_SECONDS + stalled)
    if outcome in {"source", "unreadable verify", "external"}:
        assert observations[0] < TRANSFER_MARGIN_SECONDS
    result = state.record()
    assert result.revision == before.revision + 2
    assert result.intent is None
    if outcome in {"source", "external"}:
        assert (result.fixed, result.saved) == (before.fixed, None)
        if outcome == "external":
            assert state.accounts.extension == replacement
            assert running_mode(result, replacement, 45) == "deadline"
        else:
            assert state.accounts.extension == state.source
    else:
        assert state.accounts.extension == state.destination
        assert result.fixed == FixedGrant(state.destination, ended_by_pause=True, credit_seconds=0)
        assert result.saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS - 120, 600 - TRANSFER_MARGIN_SECONDS - 120)
    recovery_outcome = {"source": "source-retained", "external": "superseded"}.get(outcome, "committed")
    overrun = []
    if stalled:
        stage = "extension-write" if outcome == "stalled write" else "extension-readback"
        overrun.append(("grant.pause-overrun", {"stage": stage, "overrun_ms": 1000}))
    logged = saved_time_events(
        *overrun,
        ("grant.recovery", {"stage": "pause", "outcome": recovery_outcome}),
        ("grant.pause", {"surface": "kiosk", "outcome": "failed" if outcome in {"source", "external"}
                         else "committed", "transferred_seconds": result.saved.seconds if result.saved else 0}),
    )
    assert logged.isdisjoint({"core.020", "core.023"})


def test_pause_preserves_replacement_observed_after_intent_is_written(pause_transaction):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    replacement = (state.epoch, 50)
    write_record = state.store.write

    def replace_live_after_intent(record):
        written = write_record(record)
        if written.intent is not None:
            state.accounts.extension = replacement
        return written

    with mock.patch.object(state.store, "write", side_effect=replace_live_after_intent):
        with pytest.raises(BackendFailure):
            state.pause(before.revision)

    assert state.writes == []
    assert state.accounts.extension == replacement
    assert state.record() == replace(before, revision=before.revision + 2)


@pytest.mark.parametrize("delayed_observation", ("usage reply", "desktop check"))
def test_early_unlock_during_capture_keeps_the_original_pause_boundary(
        pause_transaction, delayed_observation, monkeypatch):
    state = pause_transaction
    state.overlay_lock()
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    delayed = False

    def unlock_during_observation():
        nonlocal delayed
        if state.sessions.lock.called and not delayed:
            delayed = True
            state.sessions.resolve.return_value = state.child
            state.sleep(3)

    if delayed_observation == "usage reply":
        def read_usage(*_args, **_kwargs):
            unlock_during_observation()
            return state.usage.query_usage.return_value

        state.usage.query_usage.side_effect = read_usage
    else:
        check = state.broker._require_no_unlocked_child_desktops

        def check_desktops(context):
            unlock_during_observation()
            check(context)

        monkeypatch.setattr(state.broker, "_require_no_unlocked_child_desktops", check_desktops)

    assert state.pause(before.revision, caller=1001) is None
    assert delayed and state.accounts.extension == state.destination
    assert state.writes == [(3, 100 + TRANSFER_MARGIN_SECONDS)]
    assert state.record().saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS, 600 - TRANSFER_MARGIN_SECONDS)


def test_pause_refuses_stale_usage_if_the_child_unlocks_during_recheck(pause_transaction):
    state = pause_transaction
    state.overlay_lock()
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    recheck = state.broker._recheck_saved_time_context

    def unlock_and_delay(context, record):
        if context.desktops_locked:
            state.sessions.resolve.return_value = state.child
            state.sleep(TRANSFER_MARGIN_SECONDS + 1)
        recheck(context, record)

    with mock.patch.object(state.broker, "_recheck_saved_time_context", side_effect=unlock_and_delay):
        with pytest.raises(BackendFailure):
            state.pause(before.revision, caller=1001)

    state.sessions.lock.assert_called_once()
    assert state.accounts.extension == state.source and state.record() == before
    assert state.writes == []


def test_pause_does_not_shorten_an_expired_grant_after_wall_clock_jump(pause_transaction):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    write_record = state.store.write

    def jump_after_persisting(record):
        written = write_record(record)
        if written.intent is not None:
            state.broker._now = lambda: state.clock() + timedelta(hours=1)
        return written

    with mock.patch.object(state.store, "write", side_effect=jump_after_persisting):
        with pytest.raises(BackendFailure):
            state.pause(before.revision)

    assert state.accounts.extension == state.source and state.writes == []
    assert remaining_seconds(state.source, int(state.broker._now().timestamp())) == 0
    assert state.record() == replace(before, revision=before.revision + 2)


def test_early_unlock_waits_for_overlapping_pause_recovery_before_restoring_apps(pause_transaction):
    state = pause_transaction
    state.overlay_lock()
    state.use_up_daily()
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    write = state.accounts.set_extension
    wait = state.broker._wait_for_active_pause
    waiting = threading.Event()
    entry_attempt = None

    def lose_reply(uid, grant, **bounds):
        write(uid, grant, **bounds)
        state.sessions.resolve.return_value = state.child
        raise TimeoutError("the shortening applied but its reply was lost")

    def observe_wait(uid):
        assert uid == 1001
        waiting.set()
        return wait(uid)

    def unlock_before_boundary(seconds):
        nonlocal entry_attempt
        assert 0 <= state.elapsed() < TRANSFER_MARGIN_SECONDS
        entry_attempt = worker.submit(state.broker.prepare_own_session, 1001)
        assert waiting.wait(2)
        assert not entry_attempt.done()
        assert state.accounts.filter == (False, ("org.example.Game",))
        state.sleep(seconds)

    with ThreadPoolExecutor(max_workers=1) as worker, \
            mock.patch.object(state.accounts, "set_extension", side_effect=lose_reply), \
            mock.patch.object(state.broker, "_wait_for_active_pause", side_effect=observe_wait), \
            mock.patch.object(state.broker, "_sleep", side_effect=unlock_before_boundary):
        assert state.pause(before.revision, caller=1001) is None
        assert entry_attempt.result(timeout=2)

    assert state.record().fixed.ended_by_pause
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert [name for name, *_ in state.running_apps.calls] == ["preflight", "terminate"]


@pytest.mark.parametrize("boundary", ("before intent", "intent", "live write", "commit"))
def test_pause_restart_never_repeats_or_loses_a_durable_transfer(pause_transaction, boundary):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    write_record, write_live = state.store.write, state.accounts.set_extension

    def interrupt_record(record):
        if boundary == "before intent" and record.intent is not None:
            raise SystemExit
        written = write_record(record)
        if boundary == ("intent" if written.intent is not None else "commit"):
            raise SystemExit
        return written

    def interrupt_live(uid, grant, **bounds):
        write_live(uid, grant, **bounds)
        if boundary == "live write":
            raise SystemExit

    with mock.patch.object(state.store, "write", side_effect=interrupt_record), \
            mock.patch.object(state.accounts, "set_extension", side_effect=interrupt_live):
        with pytest.raises(SystemExit):
            state.pause(before.revision)

    state.restart()
    recovered = state.record()
    if boundary == "before intent":
        assert recovered == before
        assert state.accounts.extension == state.source
        assert state.pause(recovered.revision) is None
    else:
        if boundary == "live write":
            assert state.elapsed() < TRANSFER_MARGIN_SECONDS
            assert recovered.intent is not None and recovered.intent.destination == state.destination
            # Early session entry waits for the cutover and restores strict policy.
            assert state.broker.prepare_own_session(1001)
            assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
            assert state.record().revision == recovered.revision + 1
            assert state.record().intent is None
        with pytest.raises(Stale):
            state.pause(recovered.revision if recovered.intent is not None else before.revision)

    after = state.record()
    assert after.revision == before.revision + 2 and after.intent is None
    if boundary == "intent":
        assert state.elapsed() == pytest.approx(TRANSFER_MARGIN_SECONDS)
        assert state.accounts.extension == state.source
        assert (after.fixed, after.saved, state.writes) == (before.fixed, None, [])
    else:
        assert state.accounts.extension == state.destination
        assert after.fixed == FixedGrant(state.destination, ended_by_pause=True, credit_seconds=0)
        assert after.saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS - 120, 600 - TRANSFER_MARGIN_SECONDS - 120)
        assert len(state.writes) == 1


@pytest.mark.parametrize("failing_write", (1, 2))
def test_pause_directory_sync_failure_does_not_claim_success(pause_transaction, failing_write):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    fsync_directory = data_migration._fsync_directory
    calls = 0

    def fail_once(path):
        nonlocal calls
        calls += 1
        if calls == failing_write:
            raise OSError("directory sync unavailable")
        fsync_directory(path)

    with mock.patch.object(data_migration, "_fsync_directory", side_effect=fail_once):
        with pytest.raises(RecoveryPending):
            state.pause(before.revision)

    state.restart()
    visible = state.record()
    if failing_write == 1:
        assert state.accounts.extension == state.source and state.writes == []
        assert visible.saved is None and visible.fixed == before.fixed
        if visible.intent is not None:
            with pytest.raises(Stale):
                state.pause(visible.revision)
        assert state.record().intent is None and state.record().saved is None
    else:
        assert state.accounts.extension == state.destination and len(state.writes) == 1
        assert visible.intent is None and visible.fixed.ended_by_pause
        assert visible.saved == SavedBalance(600 - TRANSFER_MARGIN_SECONDS - 120, 600 - TRANSFER_MARGIN_SECONDS - 120)
        with pytest.raises(Stale):
            state.pause(before.revision)
        assert state.record() == visible


def test_pause_read_outage_after_boundary_leaves_intent_for_next_mutation(pause_transaction):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)))
    read = state.accounts.get_extension

    def unavailable_after_write(uid, *, deadline=None):
        if state.writes:
            raise TimeoutError("active grant unavailable")
        return read(uid, deadline=deadline)

    with mock.patch.object(state.accounts, "get_extension", side_effect=unavailable_after_write):
        with pytest.raises(RecoveryPending):
            state.pause(before.revision)

    assert state.elapsed() == pytest.approx(TRANSFER_MARGIN_SECONDS)
    pending = state.record()
    assert pending.intent.destination == state.destination
    assert pending.saved is None
    with pytest.raises(Stale):
        state.pause(pending.revision)
    result = state.record()
    assert result.intent is None and result.saved == pending.intent.saved
    assert result.fixed.ended_by_pause and len(state.writes) == 1


@pytest.mark.parametrize("saved_soft", (0, SAVED.seconds))
def test_legacy_overlap_waits_for_lock_then_merges_fixed_credit_with_its_soft_app_time(
        pause_transaction, saved_soft):
    state = pause_transaction
    before = seed_record(state.store, fixed=FixedGrant(state.source, sum(state.source)),
                         saved=SavedBalance(SAVED.seconds, saved_soft), legacy_saved=True)
    state.sessions.for_user.side_effect = None
    state.sessions.for_user.return_value = (state.child,)
    scheduled = []
    with pytest.raises(RecoveryPending):
        state.broker.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001]

    state.broker.recover_grant(scheduled.pop())
    assert state.record() == before and state.accounts.extension == state.source
    state.sessions.lock.assert_not_called()

    state.sessions.for_user.return_value = (replace(state.child, locked=True),)
    state.broker.recover_grant(1001)
    after = state.record()
    assert not after.legacy_saved and after.intent is None and after.fixed.ended_by_pause
    # The merge keeps the soft-app time left, running and saved, never more than the saved grant.
    seconds = SAVED.seconds + 600 - TRANSFER_MARGIN_SECONDS - 120
    assert after.saved == SavedBalance(seconds, min(seconds, 600 - TRANSFER_MARGIN_SECONDS + saved_soft))
    assert state.accounts.extension == state.destination
    state.sessions.lock.assert_not_called()


@pytest.mark.parametrize("allow_soft", (True, False))
@pytest.mark.parametrize("surface", ("child", "kiosk"))
@pytest.mark.parametrize(("mode", "credit", "duration", "grant_balance", "pausable"), (
    ("none", 300, 2100, 0, 0),
    ("deadline", 300, 2100, 1800, 0),
    ("fixed", 3900, 3900, 1800, 1800),
    ("saved", 1200, 3000, 900, 0),
))
def test_immediate_fixed_approval_uses_one_grant_and_the_same_estimate(
        tracked, surface, mode, credit, duration, grant_balance, pausable, allow_soft):
    accounts, store, broker = tracked
    live = (TRACKING_SECONDS - 60, 3660)
    # Fifteen minutes of soft-app time are left on the running or saved grant.
    left = 0 if mode == "none" else 900
    fields = {}
    if mode in {"deadline", "fixed"}:
        accounts.extension = live
        fields = ({"deadline": live, "deadline_soft_app_end": TRACKING_SECONDS + left} if mode == "deadline"
                  else {"fixed": FixedGrant(live, TRACKING_SECONDS + left)})
    elif mode == "saved":
        fields = {"saved": SavedBalance(SAVED.seconds, left)}
    before = seed_record(store, **fields)
    caller = 991 if surface == "kiosk" else 1001
    status = broker.get_grant_status(caller, 1001, 300, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert status.estimate_seconds == duration
    assert status.running_mode == ("none" if mode == "saved" else mode)
    assert (status.daily_remaining_seconds, status.grant_remaining_seconds, status.total_seconds,
            status.running_beyond_daily_seconds, status.saved_seconds) == (
                1800, grant_balance, 1800 + grant_balance, pausable, SAVED.seconds if mode == "saved" else 0,
            )

    assert submit_request(broker, surface, duration=300, allow_soft=allow_soft)[1] == "approved"

    request, = broker._authorizer.calls
    if allow_soft:
        # The prompt shows the minutes asked for and the soft-app time they result in.
        assert ("✓ Soft-blocked apps allowed for 5 minutes" + (" more, 20 minutes in total" if left else "")
                in request[-1].split("\n\n"))
    grant = (TRACKING_SECONDS, duration)
    assert accounts.extension == grant
    after = store.load(1001, "child")
    assert after.saved is None and after.deadline is None and after.intent is None
    # The soft-app time left stays, and minutes approved with soft apps add to
    # it. 15 minutes saved with all of it as soft-app time, plus 5 minutes
    # without soft apps, start 20 minutes with 15 minutes of soft-app time.
    soft_app_seconds = left + 300 * allow_soft
    soft_app_end = TRACKING_SECONDS + soft_app_seconds if soft_app_seconds else 0
    assert after.fixed == FixedGrant(grant, soft_app_end, credit_seconds=credit)
    assert running_mode(after, grant, grant[1]) == "fixed"
    assert after.revision > before.revision


@pytest.mark.parametrize(("source_seconds", "ceiling"), ((1500, 1200), (90, 390)))
def test_extending_a_fixed_timer_preserves_credit_hidden_by_open_usage(tracked, source_seconds, ceiling):
    accounts, store, broker = tracked
    source = (TRACKING_SECONDS - 900, 900 + source_seconds)
    accounts.extension = source
    seed_record(store, fixed=FixedGrant(source, sum(source), credit_seconds=900))
    status = broker.get_grant_status(991, 1001, 300, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert (status.running_mode, status.grant_remaining_seconds, status.estimate_seconds) == ("fixed", 0, 2100)

    assert submit_request(broker, "kiosk", duration=300, allow_soft=True)[1] == "approved"
    destination = (TRACKING_SECONDS, 2100)
    assert accounts.extension == destination
    assert store.load(1001, "child").fixed == FixedGrant(
        destination, TRACKING_SECONDS + source_seconds + 300, credit_seconds=ceiling)

    broker._timer_usage.query_usage.return_value = ((TRACKING_SECONDS - 1200, TRACKING_SECONDS),)
    status = broker.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert (status.daily_remaining_seconds, status.grant_remaining_seconds, status.total_seconds,
            status.running_beyond_daily_seconds) == (600, 1500, 2100, ceiling)


@pytest.mark.parametrize("soft_app_end", ("left", "ended", "none"))
def test_soft_off_approval_keeps_the_soft_app_time_left_and_closes_soft_apps_only_without_it(
        tracked, soft_app_end):
    accounts, store, broker = tracked
    live = accounts.extension = (TRACKING_SECONDS - 60, 3660)
    end = {"left": sum(live), "ended": TRACKING_SECONDS, "none": 0}[soft_app_end]
    seed_record(store, fixed=FixedGrant(live, end))
    assert submit_request(broker, "kiosk", duration=300, allow_soft=False)[1] == "approved"
    after = store.load(1001, "child")
    kept = end if soft_app_end == "left" else 0
    assert (after.fixed.grant, after.fixed.soft_app_end) == (accounts.extension, kept)
    assert broker.get_own_soft_app_lock_end(1001) == kept
    if kept:
        # Soft apps stay allowed until the same end, and open apps stay open.
        assert accounts.filter == (False, ("org.example.Game",))
        assert broker._running_apps.calls == []
    else:
        targets = ("/usr/bin/game", "org.example.Game")
        assert accounts.filter == (False, targets)
        assert [call[:3] for call in broker._running_apps.calls] == [
            ("preflight", 1001, targets), ("terminate", 1001, targets)]


def test_grant_status_logs_recovery_cause_and_each_new_unclamped_daily_usage(tracked, caplog):
    caplog.set_level("INFO")
    accounts, store, broker = tracked
    broker._preferences.values[1001]["daily_time_limit_minutes"] = 1
    accounts.extension = (TRACKING_SECONDS - 100, 400)
    seed_record(store, fixed=FixedGrant((TRACKING_SECONDS - 400, 100), TRACKING_SECONDS - 300))
    scheduled = []
    # The dock polls status; only a new exhausted reading is logged again.
    for used in (364, 364, 30, 364, 400):
        broker._timer_usage.query_usage.return_value = ((TRACKING_SECONDS - used, TRACKING_SECONDS),)
        with pytest.raises(RecoveryPending):
            broker.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001] * 5

    events = [diagnostic_events.decode(record.onpc_payload, component="broker")
              for record in caplog.records if hasattr(record, "onpc_payload")]
    recovery = ("core.grant-status-recovery", {"reason": "untracked-deadline"})

    def exhausted(used):
        return "core.daily-usage-exhausted", {"allowance_seconds": 60, "used_seconds": used}

    assert [(row["event"], row["fields"]) for row in events] == [
        exhausted(364), recovery, recovery, recovery, exhausted(364), recovery, exhausted(400), recovery,
    ]


@pytest.mark.parametrize("outcome", ("approved", "cancelled", "denied", "midnight passed"))
def test_rest_of_day_replaces_saved_time_only_for_the_approved_midnight(tracked, outcome):
    accounts, store, broker = tracked
    now = TRACKING_NOW.replace(hour=23, minute=55, microsecond=250_000)
    tomorrow = now.replace(hour=0, minute=0, microsecond=0) + timedelta(days=1)
    midnight = int(tomorrow.timestamp())
    broker._now = lambda: now
    before = seed_record(store, saved=SAVED)
    original = accounts.extension
    if outcome == "midnight passed":
        after_midnight = now + timedelta(minutes=6)
        broker._authorizer.callback = lambda: setattr(broker, "_now", lambda: after_midnight)
        with pytest.raises(Stale, match="midnight"):
            submit_request(broker, "kiosk", duration=0, allow_soft=True)
    else:
        broker._authorizer.outcome = outcome
        after_prompt = now + timedelta(milliseconds=900)
        broker._authorizer.callback = lambda: setattr(broker, "_now", lambda: after_prompt)
        assert submit_request(broker, "kiosk", duration=0, allow_soft=True)[1] == outcome
    if outcome != "approved":
        assert store.load(1001, "child") == before
        assert accounts.extension == original
        return

    record = store.load(1001, "child")
    assert (record.fixed, record.saved, record.intent) == (None, None, None)
    assert record.deadline == accounts.extension
    # Soft-app time runs to midnight, with the grant.
    assert sum(accounts.extension) == record.deadline_soft_app_end == midnight
    broker._now = lambda: now + timedelta(minutes=6)
    broker.recover_grant(1001)
    status = broker.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert status.running_mode == "none" and status.saved_seconds == 0


@pytest.mark.parametrize(("grant", "left"), (
    ("running", 120), ("running", 600), ("saved", 120), ("saved", 600),
))
def test_rest_of_day_with_soft_apps_blocked_keeps_the_soft_app_time_left(tracked, grant, left):
    accounts, store, broker = tracked
    now = TRACKING_NOW.replace(hour=23, minute=55)
    epoch = int(now.timestamp())
    midnight = epoch + 300
    broker._now = lambda: now
    if grant == "running":
        running = accounts.extension = (epoch - 60, 660)
        seed_record(store, fixed=FixedGrant(running, epoch + left))
    else:
        seed_record(store, saved=SavedBalance(900, left))

    assert submit_request(broker, "kiosk", duration=0, allow_soft=False)[1] == "approved"

    request, = broker._authorizer.calls
    # The prompt names the soft-app time the approval keeps, which ends by midnight.
    assert (f"Soft-blocked apps stay allowed for the {min(left, 300) // 60} minutes left."
            in request[-1].split("\n\n"))
    record = store.load(1001, "child")
    assert (record.fixed, record.saved, record.intent) == (None, None, None)
    assert record.deadline == accounts.extension and sum(accounts.extension) == midnight
    # A running soft-app end stays and saved soft-app seconds start, never later than midnight.
    assert record.deadline_soft_app_end == min(epoch + left, midnight)
    assert accounts.filter == (False, ("org.example.Game",))
    assert broker._running_apps.calls == []


@pytest.mark.parametrize("duration", (6, 150))
def test_fractional_minute_requests_are_tracked_in_exact_seconds(tracked, duration):
    accounts, store, broker = tracked
    assert submit_request(broker, "kiosk", duration=duration)[1] == "approved"
    assert store.load(1001, "child").fixed == FixedGrant(
        (TRACKING_SECONDS, 1800 + duration), credit_seconds=duration,
    )


@pytest.mark.parametrize("change, error", (
    ("float", InvalidRequest), ("too-short", InvalidRequest), ("uint32", InvalidRequest),
    ("epoch", InvalidRequest), ("apply", BackendFailure),
))
def test_refused_or_failed_approvals_leave_tracking_unchanged(tracked, monkeypatch, change, error):
    accounts, store, broker = tracked
    # The account double can roll back only to its initial (1, 2) tuple.
    running = {"uint32": (TRACKING_SECONDS, UINT32_MAX), "apply": (1, 2)}.get(
        change, (TRACKING_SECONDS - 60, 3660))
    accounts.extension = running
    if change == "apply":
        monkeypatch.setattr(accounts, "set_extension", mock.Mock(side_effect=NativeGrantRefused("refused")))
    fixed = None if change == "apply" else FixedGrant(running, credit_seconds=0 if change == "uint32" else None)
    before = seed_record(store, fixed=fixed)
    duration = {"float": 300.0, "too-short": 5}.get(change, 300)
    if change == "epoch":
        broker._now = lambda: datetime(1970, 1, 1, tzinfo=ZoneInfo("UTC"))
    with pytest.raises(error):
        submit_request(broker, "kiosk", duration=duration)
    assert accounts.extension == running
    after = store.load(1001, "child")
    assert replace(after, revision=before.revision) == before
    if change != "apply":
        assert after.revision == before.revision


@pytest.mark.parametrize("fault", ("write", "account"))
def test_approval_requires_durable_intent_and_respects_account_binding(tracked, fault):
    accounts, store, broker = tracked
    running = (1, 2) if fault == "account" else (TRACKING_SECONDS - 60, 660)
    accounts.extension = running
    if fault == "account":
        # The record of a deleted account with this UID is cleared first.
        store.write(GrantRecord(1001, "previous-owner", saved=SAVED))
    else:
        seed_record(store, fixed=FixedGrant(running))
    before = None if fault == "account" else store.load(1001, "child")
    failure = GrantStoreError("stored") if fault == "write" else None
    with mock.patch.object(store, "write", side_effect=failure, wraps=store.write):
        if failure:
            with pytest.raises(BackendFailure):
                submit_request(broker, "kiosk", duration=300)
        else:
            assert submit_request(broker, "kiosk", duration=300)[1] == "approved"

    grant = (TRACKING_SECONDS, 2100)
    after = store.load(1001, "child")
    if fault == "account":
        assert accounts.extension == grant
        assert (after.username, after.saved, after.fixed) == (
            "child", None, FixedGrant(grant, credit_seconds=300),
        )
    else:
        assert accounts.extension == running
        assert after == before
        assert not any(event[0].startswith("set_") for event in accounts.events)


@pytest.mark.parametrize("operation", ("pause", "redeem", "unreadable"))
def test_immediate_approval_preserves_unresolved_transfer(tracked, operation):
    accounts, store, broker = tracked
    running = (TRACKING_SECONDS - 60, 660)
    accounts.extension = running
    intent = None
    if operation == "pause":
        intent = PauseIntent(running, (running[0], 61), SavedBalance(1500))
    elif operation == "redeem":
        intent = RedeemIntent(running, (TRACKING_SECONDS, 2700), 0, True)
    before = seed_record(store, fixed=FixedGrant(running), saved=SAVED, intent=intent,
                         legacy_saved=True)

    load_error = GrantStoreError("unreadable") if operation == "unreadable" else None
    live_error = None if load_error else TimeoutError("active grant unavailable")
    with (mock.patch.object(store, "load", side_effect=load_error, wraps=store.load),
          mock.patch.object(accounts, "get_extension", side_effect=live_error, wraps=accounts.get_extension)):
        with pytest.raises(BackendFailure if load_error else Busy):
            submit_request(broker, "kiosk", duration=300)

    assert broker._authorizer.calls == []
    assert accounts.extension == running
    expected_filter = ((False, ("/usr/bin/game", "org.example.Game")) if operation == "redeem"
                       else (False, ("old.App",)))
    assert accounts.filter == expected_filter
    after = store.load(1001, "child")
    assert replace(after, revision=before.revision) == before


def test_immediate_approval_calculates_from_the_recovered_live_grant(tracked):
    accounts, store, broker = tracked
    source = (TRACKING_SECONDS - 60, 660)
    recovered = (TRACKING_SECONDS, 2700)
    accounts.extension = source
    seed_record(store, saved=SAVED, intent=RedeemIntent(source, recovered, 0, True), legacy_saved=True)

    def during_prompt():
        assert accounts.extension == recovered
        assert store.load(1001, "child").intent is None

    broker._authorizer.callback = during_prompt
    assert submit_request(broker, "kiosk", duration=300)[1] == "approved"

    assert accounts.extension == (TRACKING_SECONDS, 3000)
    assert store.load(1001, "child").fixed == FixedGrant(accounts.extension, credit_seconds=1200)
    assert store.load(1001, "child").saved is None


@pytest.mark.parametrize("tracking", ("fixed", "deadline"))
def test_immediate_approval_accepts_a_timer_settled_after_expiring_during_the_prompt(tracked, tracking):
    accounts, store, broker = tracked
    running = accounts.extension = (TRACKING_SECONDS - 60, 90)
    before = seed_record(store, **{tracking: {
        "fixed": FixedGrant(running), "deadline": running}[tracking]})

    def expire():
        broker._now = lambda: TRACKING_NOW + timedelta(seconds=40)
        status = broker.get_grant_status(1003, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
        assert (status.running_mode, status.revision) == ("none", before.revision + 1)

    broker._authorizer.callback = expire
    assert submit_request(broker, "kiosk")[1] == "approved"
    assert accounts.extension == (TRACKING_SECONDS + 40, 2100)
    assert store.load(1001, "child").fixed == FixedGrant(accounts.extension, credit_seconds=300)


def test_rest_of_day_recovers_after_replacing_a_fixed_grant_at_the_same_deadline(tracked, monkeypatch):
    accounts, store, broker = tracked
    now = TRACKING_NOW.replace(hour=23, minute=50)
    epoch = int(now.timestamp())
    grant = (epoch, 600)
    accounts.extension = grant
    broker._now = lambda: now
    before = seed_record(store, fixed=FixedGrant(grant, sum(grant)))
    with monkeypatch.context() as interrupted:
        interrupted.setattr(broker, "_finish_redeem_intent", mock.Mock(side_effect=SystemExit))
        with pytest.raises(SystemExit):
            submit_request(broker, "kiosk", duration=0, allow_soft=True)
    pending = store.load(1001, "child")
    assert pending.intent.source == grant
    assert pending.intent.destination == accounts.extension != grant
    assert sum(accounts.extension) == sum(grant)
    assert pending.fixed == before.fixed
    with pytest.raises(RecoveryPending):
        broker.get_grant_status(991, 1001, schedule_recovery=lambda _: None)
    broker.recover_grant(1001)
    after = store.load(1001, "child")
    assert after.deadline == accounts.extension
    assert after.deadline_soft_app_end == pending.intent.soft_app_end == sum(grant)
    assert (after.fixed, after.saved, after.intent) == (None, None, None)


@pytest.mark.parametrize("changes, eligible_binding", (
    ({"label": "Updated display name", "desktop_language": "es"}, True),
    ({"username": "replacement"}, False),
    ({"is_admin": True}, False),
))
def test_verified_approval_tracks_only_for_the_bound_account(tracked, monkeypatch,
                                                             changes, eligible_binding):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    write_extension = accounts.set_extension

    def change_account_after_write(uid, value):
        write_extension(uid, value)
        accounts.users[uid] = replace(accounts.users[uid], **changes)

    monkeypatch.setattr(accounts, "set_extension", change_account_after_write)
    if eligible_binding:
        assert submit_request(broker, "kiosk", duration=300, allow_soft=True)[1] == "approved"
    else:
        with pytest.raises(AccessDenied):
            submit_request(broker, "kiosk", duration=300, allow_soft=True)
    assert accounts.extension == (TRACKING_SECONDS, 3000)
    after = store.load(1001, "child")
    if eligible_binding:
        assert after == replace(before, revision=after.revision, saved=None,
                                fixed=FixedGrant(accounts.extension, TRACKING_SECONDS + 300, credit_seconds=1200))
    else:
        assert after == GrantRecord(1001, "child", after.revision)
    assert after.revision > before.revision


def test_saved_time_never_reaches_usable_countdown_or_session_inputs(tmp_path):
    tmp_path.chmod(0o700)
    store = GrantStore(tmp_path / "grants")
    store.write(GrantRecord(1001, "child", saved=SavedBalance(3600, 3600)))
    results = []
    for grant_store in (None, store):
        accounts, preferences = Accounts(), Preferences()
        preferences.values[1001]["parent_control_enabled"] = True
        preferences.values[1001]["daily_time_limit_minutes"] = 30
        accounts.extension = (TRACKING_SECONDS - 100, 50)
        usage = TimerUsage(((TRACKING_SECONDS - 1800, TRACKING_SECONDS),))  # D = 0
        broker = make_broker(accounts=accounts, preferences=preferences,
                             timer_usage=usage, grant_store=grant_store)
        status = broker.get_time_status(0, 1001)  # The GDM helper asks as root.
        results.append((
            status, broker.get_time_status(1001, 1001),
            broker.calculate_own_remaining_time(1001, 0),
            broker.calculate_own_deadline(1001, TRACKING_SECONDS * 1_000_000, 0),
            broker.prepare_own_session(1001),
        ))
        assert status.calculated_active_extension_seconds == 0
        estimate = broker.get_time_status(1001, 1001, 300)
        assert estimate.calculated_active_extension_seconds == (3900 if grant_store else 300)
    assert results[0] == results[1]
    assert store.load(1001, "child").saved == SavedBalance(3600, 3600)


@pytest.fixture
def redemption(saved_time_session, tmp_path):
    state = saved_time_session
    state.store = GrantStore(tmp_path / "grants")
    state.running_apps = RunningApps(state.accounts.events, terminated=1)
    state.extensions = Extensions()
    state.authorizer = Authorizer()
    state.accounts.extension = (0, 0)
    state.accounts.daily_limit = 120
    state.accounts.native_time = lambda: state.clock().timestamp()

    def restart():
        state.store = GrantStore(state.store.directory)
        state.broker = Broker(
            lambda: validate(valid_config()), state.authorizer, state.accounts, state.preferences,
            extensions=state.extensions, timer_usage=state.usage, running_apps=state.running_apps,
            sessions=state.sessions, grant_store=state.store, now=state.clock,
            monotonic=state.monotonic, sleep=state.sleep,
        )

    def use(revision, *, caller=1001):
        state.sessions.resolve.return_value = state.kiosk if caller == 991 else state.child
        state.broker.use_saved_time(caller, ":1.42", 1001, revision)

    state.restart, state.use = restart, use
    state.record = lambda: state.store.load(1001, "child")
    restart()
    return state


@pytest.mark.parametrize("action", ("kiosk approval", "recover old approval"))
def test_a_plasma_kiosk_grant_completes_without_an_available_panel(redemption, offline_display_manager, action):
    offline_display_manager("sddm.service")
    state = redemption
    state.authorizer.resolve_session = state.sessions.resolve
    state.sessions.resolve.return_value = state.kiosk
    state.usage.query_usage_as.return_value = ()
    state.extensions.set_enabled = mock.Mock(side_effect=ChildExtensionUnavailable)
    destination = (state.epoch, 420)

    if action == "kiosk approval":
        # The station receives the decision. Verify the applied seconds
        # independently from the native timer and persisted grant below.
        assert submit_request(state.broker, "kiosk")[1] == "approved"
    else:
        # Simulate an older broker which published the grant and left an
        # activation request in the journal before it could finish the record.
        seed_record(state.store, intent=RedeemIntent(
            (0, 0), destination, 0, True, activate_child_extension=True,
            fixed_credit_seconds=300, approved_request=True, publication_started=True,
        ))
        state.accounts.extension = destination
        state.broker.recover_grants_at_startup()

    committed = state.record()
    assert committed.intent is None and committed.saved is None
    assert committed.fixed == FixedGrant(destination, 0, credit_seconds=300)
    assert state.accounts.extension == destination
    state.restart()
    state.accounts.events.clear()
    state.broker.recover_grants_at_startup()
    assert state.record() == committed and state.accounts.extension == destination
    assert not any(event[0] == "set_extension" for event in state.accounts.events)
    state.extensions.set_enabled.assert_not_called()


def test_approved_time_uses_the_same_balance_for_child_kiosk_and_parent(redemption):
    state = redemption
    seed_record(state.store, saved=SavedBalance(900, 900))
    playing = counting(state, 100)
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (playing,)

    def status(caller, requested=0):
        return state.broker.get_grant_status(
            caller, 1001, requested, schedule_recovery=lambda _: pytest.fail("unsettled"),
        )

    kiosk = status(991)
    assert status(1003) == status(1001) == kiosk
    assert (kiosk.daily_remaining_seconds, kiosk.saved_seconds, kiosk.total_seconds) == (120, 900, 1020)
    assert kiosk.running_mode == "none"

    state.sleep(95)
    child = status(1001, 300)
    assert (child.daily_remaining_seconds, child.total_seconds, child.estimate_seconds) == (25, 925, 1225)
    assert status(991, 300) == status(1003, 300) == child
    legacy = state.broker.get_time_status(1001, 1001, 300)
    assert legacy.daily_allowance_remaining_seconds == 25
    assert legacy.calculated_active_extension_seconds == child.estimate_seconds


def test_overlay_starts_saved_time_after_daily_time_and_applies_current_hard_blocks(redemption):
    state = redemption
    state.usage.query_usage.return_value = ((state.epoch - 95, state.epoch),)
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    other = state.store.write(GrantRecord(1002, "other", saved=SavedBalance(700)))
    # The parent promoted the soft app to hard and added a different soft app.
    apps = state.preferences.values[1001]["apps"]
    apps["soft.desktop"]["state"] = "permanent"
    apps["new.desktop"] = {**apps["soft.desktop"], "state": "conditional",
                           "targets": ["/usr/bin/new"]}

    state.use(before.revision)

    destination = (state.epoch, 325)
    result = state.record()
    # The saved soft-app time starts with the grant.
    assert result == replace(before, revision=result.revision,
                             fixed=FixedGrant(destination, state.epoch + 300, credit_seconds=300), saved=None)
    assert result.revision > before.revision
    assert state.accounts.extension == destination
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert state.running_apps.calls == state.authorizer.calls == []
    assert state.store.load(1002, "other") == other
    assert all(event[1] == 1001 for event in state.accounts.events)
    state.sessions.lock.assert_not_called()

    events = state.accounts.events[:]
    with pytest.raises(Stale):
        state.use(before.revision)
    assert state.record() == result and state.accounts.events == events


def test_kiosk_journals_before_stopping_blocked_apps_and_leaves_the_desktop_alone(redemption, saved_time_events):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300))
    state.usage.query_usage.return_value = ((state.epoch - 20, state.epoch),)
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (
        replace(state.child, active=False, state="online"),)
    terminate = state.running_apps.terminate

    def check_then_terminate(uid, targets, patterns):
        pending = GrantStore(state.store.directory).load(uid, "child")
        assert pending.intent.destination == (state.epoch, 400)
        assert pending.intent.termination_started
        assert state.accounts.extension == (0, 0)
        return terminate(uid, targets, patterns)

    with mock.patch.object(state.running_apps, "terminate", side_effect=check_then_terminate):
        state.use(before.revision, caller=991)

    assert state.accounts.extension == (state.epoch, 400)
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert state.running_apps.calls[-1] == ("terminate", 1001, state.accounts.filter[1], ())
    assert state.extensions.recoveries == [1001]
    assert (state.record().saved, state.record().intent) == (None, None)
    state.sessions.lock.assert_not_called()
    logged = saved_time_events(
        ("grant.redemption", {"surface": "kiosk", "outcome": "committed", "redeemed_seconds": 300}),
    )
    assert logged.isdisjoint({"core.026", "core.032", "core.grant-rest-of-day"})


@pytest.mark.parametrize("caller", (1001, 991))
def test_use_saved_time_is_refused_while_daily_allowance_ticks(redemption, caller):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    playing = counting(state, 100)
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (playing,)
    with pytest.raises(Stale, match="daily allowance is running"):
        state.use(before.revision, caller=caller)
    assert state.record() == before and state.accounts.extension == (0, 0)
    # With the allowance used up nothing ticks, although GNOME may still count.
    state.sleep(120)
    state.use(before.revision, caller=caller)
    assert state.accounts.extension == (state.epoch + 120, 300)


@pytest.mark.parametrize("entry", ("sign-in", "unlock", "unlock after a key press"))
def test_entering_the_desktop_starts_the_saved_grant_exactly_once(redemption, saved_time_events, entry):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300))
    other = state.store.write(GrantRecord(1002, "other", saved=SavedBalance(700)))
    state.usage.query_usage.return_value = ((state.epoch - 20, state.epoch),)
    # Typing the password makes GNOME count on the lock screen. A new sign-in has no session yet.
    sessions = {"sign-in": (), "unlock": (replace(state.child, locked=True),),
                "unlock after a key press": (counting(state, 100, locked=True),)}[entry]
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: sessions
    state.running_apps.events = state.accounts.events

    assert state.broker.enter_desktop(0, 1001)

    destination = (state.epoch, 400)
    result = state.record()
    assert state.accounts.extension == destination
    assert result == replace(before, revision=result.revision, saved=None,
                             fixed=FixedGrant(destination, credit_seconds=300))
    # The same activation and app-policy effects as Use saved time.
    assert state.extensions.recoveries == [1001]
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert state.running_apps.calls[-1] == ("terminate", 1001, state.accounts.filter[1], ())
    assert state.store.load(1002, "other") == other
    state.sessions.lock.assert_not_called()
    # Without soft-app time the grant closes the apps, once the blocks refuse them.
    names = [event[0] for event in state.accounts.events]
    assert names.index("set_filter") < names.index("confirm_blocked") < names.index("terminate_apps")
    assert names.count("confirm_blocked") == 1

    assert state.broker.enter_desktop(0, 1001)
    with pytest.raises(Stale):
        state.use(before.revision)
    assert state.record() == result and state.accounts.extension == destination
    saved_time_events(
        ("grant.redemption", {"surface": "entry", "outcome": "committed", "redeemed_seconds": 300}))


@pytest.mark.parametrize("failure", ("apply", "confirmation", "close"))
def test_an_app_failure_before_grant_publication_allows_entry_on_daily_time(redemption, saved_time_events, failure):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    state.usage.query_usage.return_value = ((state.epoch - 20, state.epoch),)

    owner, operation = {
        "apply": (state.accounts, "set_filter"), "confirmation": (state.accounts, "confirm_blocked"),
        "close": (state.running_apps, "terminate"),
    }[failure]
    with (mock.patch.object(owner, operation, side_effect=ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)) as fail,
          mock.patch(FAILURE_SINK) as reported):
        assert state.broker.enter_desktop(0, 1001)
        fail.assert_called_once()
    reported.assert_called_once()
    assert state.accounts.extension == (0, 0)
    assert (state.record().saved, state.record().intent) == (saved, None)
    if failure != "close":
        assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
    assert state.extensions.recoveries == []

    # The periodic retry applies the current policy without spending saved time.
    state.sessions.resolve.return_value = replace(state.child, service="gdm-password")
    state.running_apps.calls.clear()
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
    assert state.accounts.filter == (False, STRICT)
    assert state.record().saved == saved and state.accounts.extension == (0, 0)

    # The next entry must prove refusal before it can consume the saved grant.
    state.sleep(10)
    state.accounts.events.clear()
    assert state.broker.enter_desktop(0, 1001)
    events = [event[0] for event in state.accounts.events]
    assert events.index("confirm_blocked") < events.index("terminate_apps") < events.index("set_extension")
    assert state.accounts.extension == (state.epoch + 10, 400)
    saved_time_events(
        ("grant.recovery", {"stage": "redemption", "outcome": "superseded"}),
        ("grant.redemption", {"surface": "entry", "outcome": "failed", "redeemed_seconds": 0}),
        ("grant.redemption", {"surface": "entry", "outcome": "committed", "redeemed_seconds": 300}),
    )


@pytest.mark.parametrize("paused_without_soft_time", (False, True))
def test_saved_entry_uses_daily_time_after_the_native_service_refuses_issuance(redemption, paused_without_soft_time):
    state = redemption
    fixed = None
    if paused_without_soft_time:
        state.accounts.extension = (state.epoch - 60, 60)
        fixed = FixedGrant(state.accounts.extension, ended_by_pause=True)
        state.accounts.filter = (False, ("org.example.Game",))
        state.running_apps.terminated = 0
    else:
        state.accounts.filter = (False, STRICT)
    source = state.accounts.extension
    saved = SavedBalance(300, 0 if paused_without_soft_time else 120)
    seed_record(state.store, saved=saved, fixed=fixed)

    with mock.patch.object(state.accounts, "set_extension", side_effect=NativeGrantRefused("grant was refused")):
        assert state.broker.enter_desktop(0, 1001)

    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == source
    assert state.accounts.filter == (False, STRICT)
    assert state.extensions.recoveries == []
    effects = [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.running_apps.calls == (effects if paused_without_soft_time else [])


@pytest.mark.parametrize("restoration_recovers", (False, True))
def test_refused_saved_grant_keeps_daily_entry_and_retries_source_app_restoration(redemption, restoration_recovers):
    state = redemption
    saved = SavedBalance(300)
    source = (state.epoch - 60, 60)
    relaxed = (False, ("org.example.Game",))
    seed_record(state.store, saved=saved, fixed=FixedGrant(source, ended_by_pause=True))
    state.accounts.extension = source
    state.accounts.filter = relaxed
    state.running_apps.terminated = 0
    real_set_filter = state.accounts.set_filter
    refused = False
    failed_restorations = 0

    def refuse_issuance(*_args, **_kwargs):
        nonlocal refused
        assert state.accounts.filter == (False, STRICT)
        state.accounts.filter = relaxed
        refused = True
        raise NativeGrantRefused("grant was refused")

    def set_filter(uid, value):
        nonlocal failed_restorations
        if refused and (not restoration_recovers or failed_restorations == 0):
            failed_restorations += 1
            raise ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)
        real_set_filter(uid, value)

    with (mock.patch.object(state.accounts, "set_extension", side_effect=refuse_issuance) as issue,
          mock.patch.object(state.accounts, "set_filter", side_effect=set_filter)):
        assert state.broker.enter_desktop(0, 1001)
    issue.assert_called_once()
    assert failed_restorations == (1 if restoration_recovers else 2)
    assert (state.record().saved, state.record().intent, state.record().entry_app_retry) == (saved, None, source)
    assert state.accounts.extension == source
    assert state.accounts.filter == ((False, STRICT) if restoration_recovers else relaxed)

    state.restart()
    assert state.broker.prepare_own_session(1001)
    assert state.accounts.filter == (False, STRICT)
    assert state.record().entry_app_retry is None
    assert state.record().saved == saved and state.accounts.extension == source


@pytest.mark.parametrize("after_restart", ("no failure", "unchanged", "record replaced", "timer replaced"))
def test_saved_entry_closes_apps_when_the_unissued_grant_expires_during_enforcement(
        redemption, after_restart):
    state = redemption
    confirmation_fails = after_restart != "no failure"
    saved = SavedBalance(1)
    seed_record(state.store, saved=saved)
    state.usage.query_usage.return_value = ((state.epoch - 119, state.epoch),)

    def confirm(*_args):
        if state.elapsed() == 0:
            state.sleep(3)  # The two-second planned grant ends, but daily time stands still.
            if confirmation_fails:
                raise ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)

    with (mock.patch.object(state.accounts, "confirm_blocked", side_effect=confirm),
          mock.patch.object(state.accounts, "set_extension") as issued, mock.patch(FAILURE_SINK) as reported):
        assert state.broker.enter_desktop(0, 1001)
    issued.assert_not_called()
    assert reported.call_count == int(confirmation_fails)
    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == (0, 0)
    assert state.accounts.filter == (False, STRICT)
    assert [call for call in state.running_apps.calls if call[0] == "terminate"] == [("terminate", 1001, STRICT, ())]
    if confirmation_fails:
        assert state.record().entry_app_retry == (0, 0)
        state.restart()
        if after_restart == "record replaced":
            seed_record(state.store, saved=SavedBalance(120, 120))
        if after_restart == "timer replaced":
            state.accounts.extension = (state.epoch, 600)
        state.running_apps.calls.clear()
        state.sessions.resolve.return_value = replace(state.child, service="gdm-password")
        state.broker.apply_soft_app_ends()
        state.broker.retry_session_entries()
        effects = [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
        assert state.running_apps.calls == (effects if after_restart == "unchanged" else [])
        assert state.record().entry_app_retry is None
        state.accounts.extension = (0, 0)
        assert not state.broker.prepare_own_session(1001)


@pytest.mark.parametrize("paused_with_game_open", (False, True))
def test_saved_entry_does_not_depend_on_restoring_the_filter_for_an_unissued_soft_app_grant(
        redemption, paused_with_game_open):
    state = redemption
    saved = SavedBalance(300, 120)
    if paused_with_game_open:
        state.accounts.extension = (state.epoch - 60, 60)
        fixed = FixedGrant(state.accounts.extension, ended_by_pause=True)
        state.running_apps.running = True
    else:
        fixed = None
    source = state.accounts.extension
    seed_record(state.store, saved=saved, fixed=fixed)
    state.accounts.filter = (False, STRICT)
    set_filter = state.accounts.set_filter

    def apply_without_confirmation(uid, value):
        set_filter(uid, value)
        if not paused_with_game_open or value != (False, STRICT):
            raise ExecutionPolicyError(PRIVATE_DIAGNOSTIC_INPUT)

    with (mock.patch.object(state.accounts, "set_filter", side_effect=apply_without_confirmation),
          mock.patch(FAILURE_SINK) as reported):
        assert state.broker.enter_desktop(0, 1001)
    reported.assert_called_once()
    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == source
    assert state.accounts.filter == (False, STRICT)
    effects = [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.running_apps.calls == (effects if paused_with_game_open else [])
    assert state.broker.prepare_own_session(1001)
    assert state.running_apps.calls == effects * (2 if paused_with_game_open else 1)


@pytest.mark.parametrize("change", ("unchanged", "replacement", "new session",
                                    "soft time ends", "soft time ends during repair"))
def test_an_app_read_failure_after_grant_publication_preserves_the_grant_and_scopes_retry(redemption, change):
    state = redemption
    child = replace(state.child, service="gdm-password", desktop="gnome")
    state.sessions.resolve.return_value = child
    soft_seconds = 30 if change.startswith("soft time ends") else 0
    seed_record(state.store, saved=SavedBalance(300, soft_seconds))
    read_filter = state.accounts.get_filter

    def read(uid):
        if state.accounts.extension[1]:
            raise OSError(PRIVATE_DIAGNOSTIC_INPUT)
        return read_filter(uid)

    with mock.patch.object(state.accounts, "get_filter", side_effect=read), mock.patch(FAILURE_SINK) as reported:
        assert state.broker.enter_desktop(0, 1001)
    reported.assert_called_once()
    result = state.record()
    assert (result.saved, result.intent) == (None, None)
    assert result.fixed.grant == state.accounts.extension == (state.epoch, 420)
    if soft_seconds:
        state.sessions.get.side_effect = lambda *_args, **_kwargs: state.sessions.resolve.return_value

        def lock(*_args, **_kwargs):
            state.sessions.resolve.return_value = replace(child, locked=True)

        state.sessions.lock.side_effect = lock
        state.running_apps.calls.clear()
        state.broker.apply_soft_app_ends()
        if change == "soft time ends during repair":
            retry_across_soft_deadline(state, soft_seconds)
        else:
            with mock.patch.object(state.accounts, "get_filter", side_effect=read):
                state.broker.retry_session_entries()
            state.sleep(soft_seconds)
        state.broker.apply_soft_app_ends()
        state.broker.retry_session_entries()
        state.sessions.lock.assert_called_once()
        assert state.sessions.resolve.return_value.locked
        assert state.running_apps.calls == []
        assert state.accounts.filter == (False, STRICT)
        assert state.accounts.extension == result.fixed.grant
        return
    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
    state.restart()

    replaced = change == "replacement"
    if replaced:
        state.accounts.extension = (state.epoch, 600)
        state.accounts.filter = (False, ("org.example.Game",))
        seed_record(state.store, fixed=FixedGrant(state.accounts.extension, state.epoch + 300))
    state.running_apps.calls.clear()
    if change == "new session":
        state.sessions.resolve.return_value = replace(child, started_monotonic=child.started_monotonic + 1)
        assert state.broker.enter_desktop(0, 1001)
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    state.broker.apply_soft_app_ends()
    state.broker.retry_session_entries()
    expected = [] if change != "unchanged" else [("preflight", 1001, STRICT, ()), ("terminate", 1001, STRICT, ())]
    assert state.running_apps.calls == expected
    assert state.accounts.filter == (False, ("org.example.Game",) if replaced else STRICT)
    assert state.accounts.extension == (state.epoch, 600 if replaced else 420)
    state.sessions.lock.assert_not_called()


@pytest.mark.parametrize("interrupt", ("external filter while probing", "after closing apps"))
def test_recovering_an_interrupted_saved_entry_leaves_the_grant_for_the_next_entry(redemption, interrupt):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    terminate = state.running_apps.terminate
    external_filter = (False, ("/usr/bin/external",))
    during_probe = interrupt == "external filter while probing"

    def stop(uid, targets, patterns):
        if during_probe:
            state.accounts.filter = external_filter
        else:
            terminate(uid, targets, patterns)
        raise SystemExit

    with (mock.patch.object(state.accounts if during_probe else state.running_apps,
                            "confirm_blocked" if during_probe else "terminate", side_effect=stop),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, 1001)

    assert state.record().intent is not None
    state.restart()
    state.broker.recover_grants_at_startup()
    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == (0, 0)
    assert state.accounts.filter == (external_filter if during_probe else (False, STRICT))
    assert state.extensions.recoveries == []

    assert state.broker.enter_desktop(0, 1001)
    assert state.accounts.extension == (state.epoch, 420)
    assert state.record().saved is None


@pytest.mark.parametrize("phase", ("retained closure", "saved closure", "saved publication"))
def test_session_entry_refuses_a_filter_changed_after_confirmation(redemption, phase):
    state = redemption
    saved = None if phase == "retained closure" else SavedBalance(300)
    live = (state.epoch - 60, 660) if saved is None else (0, 0)
    fixed = FixedGrant(live, state.epoch) if saved is None else None
    before = seed_record(state.store, fixed=fixed, saved=saved)
    state.accounts.extension = live
    foreign_filter = (False, ("/usr/bin/external",))
    terminate = state.running_apps.terminate
    write = state.store.write

    def close_then_edit(uid, targets, patterns):
        count = terminate(uid, targets, patterns)
        state.accounts.filter = foreign_filter
        return count

    def journal_then_edit(record):
        written = write(record)
        if isinstance(written.intent, RedeemIntent) and written.intent.publication_started:
            state.accounts.filter = foreign_filter
        return written

    edit = (mock.patch.object(state.store, "write", side_effect=journal_then_edit)
            if phase == "saved publication" else
            mock.patch.object(state.running_apps, "terminate", side_effect=close_then_edit))
    with edit, pytest.raises(Stale):
        state.broker.enter_desktop(0, 1001)

    assert state.running_apps.calls[-1] == ("terminate", 1001, STRICT, ())
    assert state.accounts.filter == foreign_filter
    assert state.accounts.extension == live
    assert state.record() == replace(before, revision=state.record().revision)
    assert not any(event[0] == "set_extension" for event in state.accounts.events)


@pytest.mark.parametrize("phase", ("probe", "rollback recovery"))
def test_saved_entry_cannot_undo_a_replacement_grant_record(redemption, phase):
    state = redemption
    seed_record(state.store, saved=SavedBalance(300))
    state.accounts.daily_limit = 60
    replacement = None
    replacement_schedule = (60, 7200)

    def replace_grant(*_args):
        nonlocal replacement
        assert state.accounts.filter == (False, STRICT)
        assert state.accounts.extension == (0, 0)
        replacement = seed_record(state.store, saved=SavedBalance(900), intent=None)
        state.accounts.daily_schedule = replacement_schedule
        state.accounts.daily_limit = 180
        state.accounts.events.clear()
        return replacement_schedule

    if phase == "probe":
        with (mock.patch.object(state.accounts, "confirm_blocked", side_effect=replace_grant),
              pytest.raises(Stale)):
            state.broker.enter_desktop(0, 1001)
    else:
        with (mock.patch.object(state.accounts, "confirm_blocked", side_effect=SystemExit),
              pytest.raises(SystemExit)):
            state.broker.enter_desktop(0, 1001)
        state.restart()
        with (mock.patch.object(state.accounts, "get_daily_schedule", side_effect=replace_grant),
              pytest.raises(Stale)):
            recover_redemption(state)

    assert replacement is not None and state.record() == replacement
    assert (state.accounts.daily_schedule, state.accounts.daily_limit) == (replacement_schedule, 180)
    assert state.accounts.filter == (False, STRICT)
    assert state.accounts.extension == (0, 0)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)


@pytest.mark.parametrize("soft", (0, 120))
def test_saved_entry_leaves_the_grant_at_the_station_when_daily_time_ends_during_preparation(redemption, soft):
    state = redemption
    saved = SavedBalance(300, soft)
    seed_record(state.store, saved=saved)
    state.usage.query_usage.return_value = ((state.epoch - 119, state.epoch),)
    state.sessions.for_user.side_effect = None
    state.sessions.for_user.return_value = (counting(state, 100, locked=True),)
    set_filter = state.accounts.set_filter

    def wait_to_confirm(_uid, _targets, _patterns):
        state.sleep(1)

    def wait_to_publish_filter(uid, value):
        set_filter(uid, value)
        state.sleep(1)

    delay = (mock.patch.object(state.accounts, "set_filter", side_effect=wait_to_publish_filter) if soft else
             mock.patch.object(state.accounts, "confirm_blocked", side_effect=wait_to_confirm))
    with delay:
        assert state.broker.enter_desktop(0, 1001) is False

    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == (0, 0)
    assert not any(call[0] == "terminate" for call in state.running_apps.calls)
    assert state.extensions.recoveries == []

    state.use(state.record().revision, caller=991)
    assert state.record().saved is None
    assert state.accounts.extension[1] == saved.seconds


def test_saved_entry_daily_deadline_bounds_the_native_write_after_account_lookup(redemption):
    from oh_no_parent_control.adapters import AccountsService

    state = redemption
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    state.usage.query_usage.return_value = ((state.epoch - 119, state.epoch),)
    state.sessions.for_user.side_effect = None
    state.sessions.for_user.return_value = (counting(state, 100, locked=True),)
    native = AccountsService(mock.Mock())

    def delayed_lookup(*_args, **_kwargs):
        state.sleep(1)
        return state.accounts.users[1001]

    with (mock.patch.object(state.accounts, "bind_grant_mutations", native.bind_grant_mutations),
          mock.patch.object(state.accounts, "set_extension", native.set_extension),
          mock.patch.object(native, "_grant_checked_user_path", return_value="/org/freedesktop/Accounts/User1001"),
          mock.patch.object(native, "_account_from_path", side_effect=delayed_lookup) as account_lookup,
          mock.patch.object(native, "_get_at_path", return_value=(0, 0)),
          mock.patch.object(native, "_call") as native_call,
          mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: state.clock().timestamp())):
        assert state.broker.enter_desktop(0, 1001) is False
    account_lookup.assert_called_once()
    native_call.assert_not_called()
    assert (state.record().saved, state.record().intent) == (saved, None)
    assert state.accounts.extension == (0, 0)
    state.use(state.record().revision, caller=991)
    assert state.accounts.extension[1] == saved.seconds


@pytest.mark.parametrize("change", ("counting reaches the daily limit", "external app policy"))
def test_saved_entry_rechecks_before_closure_after_journaling_termination(redemption, change):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    state.usage.query_usage.return_value = ((state.epoch - 119, state.epoch),)
    state.sessions.for_user.side_effect = None
    state.sessions.for_user.return_value = (counting(state, 100, locked=True),)
    foreign_filter = (False, ("/usr/bin/external",))
    write = state.store.write

    def journal_then_change(record):
        written = write(record)
        if isinstance(written.intent, RedeemIntent) and written.intent.termination_started:
            if change == "external app policy":
                state.accounts.filter = foreign_filter
            else:
                state.sleep(1)
        return written

    with mock.patch.object(state.store, "write", side_effect=journal_then_change):
        if change == "external app policy":
            with pytest.raises(Stale):
                state.broker.enter_desktop(0, 1001)
            assert state.accounts.filter == foreign_filter
        else:
            assert state.broker.enter_desktop(0, 1001) is False

    assert not any(call[0] == "terminate" for call in state.running_apps.calls)
    assert state.accounts.extension == (0, 0)
    assert (state.record().saved, state.record().intent) == (saved, None)


@pytest.mark.parametrize("failure", (
    "no error", "lost Set reply", "lost Set reply and readback", "first journal write", "account lookup after readback",
    "publication journal unavailable",
))
def test_saved_entry_never_reissues_after_observing_a_destination_that_is_then_cleared(redemption, failure):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    destination = (state.epoch, 420)
    set_extension = state.accounts.set_extension
    get_extension = state.accounts.get_extension
    get_user = state.accounts.get_user
    write = state.store.write
    journal_attempts = 0
    failed_first_readback = False
    delay_lookup = False

    def set_grant(uid, grant, **kwargs):
        set_extension(uid, grant, **kwargs)
        if failure in ("lost Set reply", "lost Set reply and readback"):
            raise OSError("the native reply was lost")

    def observe_grant(uid, **kwargs):
        nonlocal failed_first_readback, delay_lookup
        if (failure == "lost Set reply and readback" and state.accounts.extension == destination and
                not failed_first_readback):
            failed_first_readback = True
            raise OSError("the first native readback failed")
        live = get_extension(uid, **kwargs)
        if live == destination:
            state.accounts.extension = (0, 0)
            delay_lookup = failure == "account lookup after readback"
        return live

    def lookup(uid):
        nonlocal delay_lookup
        if delay_lookup:
            delay_lookup = False
            raise TimeoutError("account lookup after native observation timed out")
        return get_user(uid)

    def record_grant(record):
        nonlocal journal_attempts
        if isinstance(record.intent, RedeemIntent) and record.intent.desktop_entry == "published":
            journal_attempts += 1
            if failure == "publication journal unavailable" or (failure == "first journal write" and journal_attempts == 1):
                raise GrantStoreError("the observed publication could not be stored")
        return write(record)

    unresolved = failure == "publication journal unavailable"
    error = {"publication journal unavailable": RecoveryPending,
             "account lookup after readback": InvalidRequest}.get(failure, BackendFailure)
    with (mock.patch.object(state.accounts, "set_extension", side_effect=set_grant),
          mock.patch.object(state.accounts, "get_extension", side_effect=observe_grant),
          mock.patch.object(state.accounts, "get_user", side_effect=lookup),
          mock.patch.object(state.store, "write", side_effect=record_grant),
          pytest.raises(error)):
        state.broker.enter_desktop(0, 1001)

    if unresolved:
        assert state.record().saved == saved and state.record().intent.publication_started
        # Storage is available again in this broker. Its verified receipt
        # settles the grant even though the native timer has been cleared.
        state.broker.recover_grant(1001)
    assert (state.record().saved, state.record().intent) == (None, None)
    assert state.accounts.extension == (0, 0)
    assert [event for event in state.accounts.events if event[0] == "set_extension"] == [
        ("set_extension", 1001, destination),
    ]


@pytest.mark.parametrize("phase", (
    "initial entry", "recovery", "account timeout during recovery", "record replaced during cleanup",
))
def test_saved_entry_closes_only_its_own_time_bridge_when_receipt_storage_fails(redemption, phase):
    state = redemption
    destination = (state.epoch, 420)
    saved = SavedBalance(300)
    original = RedeemTimeState(3, 480, (300, 60_000))
    if phase == "initial entry":
        seed_record(state.store, saved=saved)
        state.accounts.limit_type = original.limit_type
        state.accounts.daily_schedule = original.daily_schedule
        state.accounts.daily_limit = original.daily_limit
    else:
        seed_record(state.store, saved=saved, intent=RedeemIntent(
            (0, 0), destination, 0, True, activate_child_extension=True, time_state=original,
            publication_started=True, desktop_entry="pending",
        ))
        state.accounts.extension = destination
        state.accounts.limit_type = 1
        state.accounts.daily_schedule = (0, 86_400)

    read_schedule = state.accounts.get_daily_schedule
    read_grant = state.accounts.get_extension
    get_user = state.accounts.get_user
    write = state.store.write
    replacement = None
    replacement_schedule = (900, 7200)
    fail_receipt_lookup = False

    def reject_receipt(record):
        if (phase != "account timeout during recovery" and
                isinstance(record.intent, RedeemIntent) and record.intent.desktop_entry == "published"):
            raise GrantStoreError("the observed publication could not be stored")
        return write(record)

    def read_then_delay_account_lookup(uid, **kwargs):
        nonlocal fail_receipt_lookup
        grant = read_grant(uid, **kwargs)
        if phase == "account timeout during recovery" and grant == destination:
            fail_receipt_lookup = True
        return grant

    def lookup(uid):
        nonlocal fail_receipt_lookup
        if fail_receipt_lookup:
            fail_receipt_lookup = False
            raise TimeoutError("account lookup after native observation timed out")
        return get_user(uid)

    def read_then_replace(uid):
        nonlocal replacement
        schedule = read_schedule(uid)
        if phase == "record replaced during cleanup":
            replacement = seed_record(state.store, saved=SavedBalance(900), intent=None)
            state.accounts.daily_schedule = replacement_schedule
            state.accounts.events.clear()
        return schedule

    with (mock.patch.object(state.store, "write", side_effect=reject_receipt),
          mock.patch.object(state.accounts, "get_extension", side_effect=read_then_delay_account_lookup),
          mock.patch.object(state.accounts, "get_user", side_effect=lookup),
          mock.patch.object(state.accounts, "get_daily_schedule", side_effect=read_then_replace)):
        with pytest.raises(RecoveryPending):
            if phase == "initial entry":
                state.broker.enter_desktop(0, 1001)
            else:
                recover_redemption(state)

    assert state.accounts.extension == destination
    if phase == "record replaced during cleanup":
        assert replacement is not None and state.record() == replacement
        assert state.accounts.daily_schedule == replacement_schedule
        assert not any(event[0].startswith("set_") for event in state.accounts.events)
    else:
        assert (state.accounts.limit_type, state.accounts.daily_schedule) == (original.limit_type, original.daily_schedule)
        assert state.accounts.daily_limit == 120
        assert state.record().saved == saved and state.record().intent.desktop_entry == "pending"


@pytest.mark.parametrize("replace_record", (False, True))
def test_account_change_at_the_receipt_cleanup_write_fences_only_the_original_record(redemption, replace_record):
    state = redemption
    original_user = state.accounts.users[1001]
    destination = (state.epoch, 420)
    seed_record(state.store, saved=SavedBalance(300), intent=RedeemIntent(
        (0, 0), destination, 0, True, activate_child_extension=True,
        time_state=RedeemTimeState(3, 480, (300, 60_000)), publication_started=True, desktop_entry="pending",
    ))
    state.accounts.extension = destination
    state.accounts.limit_type = 1
    state.accounts.daily_schedule = (0, 86_400)
    write = state.store.write
    invalidated = replacement = None

    def reject_receipt(record):
        if isinstance(record.intent, RedeemIntent) and record.intent.desktop_entry == "published":
            raise GrantStoreError("the observed publication could not be stored")
        return write(record)

    def reject_schedule(uid, _value):
        nonlocal invalidated, replacement
        invalidated = state.record()
        if replace_record:
            replacement = seed_record(state.store, saved=SavedBalance(900), intent=None)
        state.accounts.users[uid] = replace(original_user, is_admin=True)
        raise GrantAccountChanged("bound native write confirmed that the account changed")

    with (mock.patch.object(state.store, "write", side_effect=reject_receipt),
          mock.patch.object(state.store, "clear", side_effect=GrantStoreError("clear unavailable")) as clear,
          mock.patch.object(state.accounts, "set_daily_schedule", side_effect=reject_schedule)):
        with pytest.raises(AccessDenied):
            recover_redemption(state)
        assert invalidated is not None
        if replace_record:
            clear.assert_not_called()
        else:
            clear.assert_called_once_with(1001, "child")
            assert state.record() == invalidated

    state.accounts.users[1001] = original_user
    state.accounts.extension = (0, 0)
    state.broker.recover_grant(1001)
    if replace_record:
        assert replacement is not None and state.record() == replacement
    else:
        assert state.record() == GrantRecord(1001, "child", invalidated.revision + 1)
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


def test_another_users_receipt_does_not_discard_a_publication_across_a_wall_clock_correction(redemption):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    state.store.write(GrantRecord(1002, "other", saved=saved))
    state.preferences.values[1002] = state.preferences.load(1001)
    write = state.store.write
    initial_clock = state.clock()
    wall_clock = initial_clock

    def reject_receipt(record):
        if isinstance(record.intent, RedeemIntent) and record.intent.desktop_entry == "published":
            raise GrantStoreError("the observed publication could not be stored")
        return write(record)

    with mock.patch.object(state.broker, "_now", side_effect=lambda: wall_clock):
        with mock.patch.object(state.store, "write", side_effect=reject_receipt):
            with pytest.raises(RecoveryPending):
                state.broker.enter_desktop(0, 1001)

            state.accounts.extension = (0, 0)
            wall_clock += timedelta(seconds=421)
            with pytest.raises(RecoveryPending):
                state.broker.enter_desktop(0, 1002)

        state.accounts.extension = (0, 0)
        wall_clock = initial_clock
        state.broker.recover_grant(1001)

    assert (state.record().saved, state.record().intent) == (None, None)
    assert state.store.load(1002, "other").saved == saved
    assert state.accounts.extension == (0, 0)
    assert [event for event in state.accounts.events if event[0] == "set_extension"] == [
        ("set_extension", 1001, (state.epoch, 420)),
        ("set_extension", 1002, (state.epoch + 421, 420)),
    ]


@pytest.mark.parametrize("resolved_by", ("policy restored", "grant expired", "parent cleared the timer"))
def test_saved_entry_keeps_a_published_grant_accounted_when_extension_activation_changes_policy(
        redemption, resolved_by):
    state = redemption
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    foreign_filter = (False, ("/usr/bin/external",))
    destination = (state.epoch, 420)
    activate = state.extensions.set_enabled

    def activate_then_edit(uid, enabled, **kwargs):
        activate(uid, enabled, **kwargs)
        state.accounts.filter = foreign_filter

    with (mock.patch.object(state.extensions, "set_enabled", side_effect=activate_then_edit),
          pytest.raises(Stale)):
        state.broker.enter_desktop(0, 1001)

    assert state.accounts.extension == destination
    assert state.accounts.filter == foreign_filter
    assert state.record().intent.desktop_entry == "published"
    state.restart()
    state.accounts.events.clear()
    with pytest.raises(RecoveryPending):
        state.broker.enter_desktop(0, 1001)
    assert not any(event[0] in {"set_filter", "set_extension", "terminate_apps"}
                   for event in state.accounts.events)
    assert state.accounts.filter == foreign_filter

    if resolved_by == "policy restored":
        state.accounts.filter = (False, STRICT)
        assert state.broker.enter_desktop(0, 1001)
        assert state.record().fixed.grant == destination
    else:
        if resolved_by == "grant expired":
            state.sleep(421)
        else:
            state.accounts.extension = (0, 0)
        state.broker.recover_grant(1001)
        assert state.accounts.filter == foreign_filter
        assert state.accounts.extension == (destination if resolved_by == "grant expired" else (0, 0))
    assert (state.record().saved, state.record().intent) == (None, None)
    assert not any(event[0] == "set_extension" for event in state.accounts.events)


def test_published_entry_recovery_restores_other_apps_when_snap_fails(redemption, monkeypatch):
    state = redemption
    firefox = "/snap/bin/firefox"
    state.preferences.values[1001]["apps"]["game.desktop"]["targets"] = [firefox]
    grant = (state.epoch - 120, 420)
    state.accounts.extension = grant
    state.accounts.filter = (False, (firefox,))
    seed_record(state.store, saved=SavedBalance(300, 120), intent=RedeemIntent(
        (0, 0), grant, state.epoch, True, activate_child_extension=True,
        publication_started=True, desktop_entry="published",
    ))
    monkeypatch.setattr(state.broker, "_has_snap_policy", True)
    monkeypatch.setattr(state.accounts, "sync_snap_policy",
                        mock.Mock(side_effect=ExecutionPolicyError("Snap unavailable")), raising=False)
    monkeypatch.setattr(state.running_apps, "verified_targets",
                        lambda targets: tuple(t for t in targets if t != firefox), raising=False)
    state.broker.recover_grants_at_startup()
    assert state.accounts.extension == grant
    assert state.accounts.filter == (False, (firefox, "/usr/bin/game"))
    assert ("terminate", 1001, ("/usr/bin/game",), ()) in state.running_apps.calls


@pytest.mark.parametrize("soft", (0, 120))
def test_starting_saved_soft_app_time_wakes_the_pass_for_its_end(redemption, soft):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300, soft))
    state.broker._on_soft_app_end = wake = mock.Mock()
    state.use(before.revision)
    assert wake.call_count == bool(soft)
    assert state.broker.apply_soft_app_ends() == (soft or None)


@pytest.mark.parametrize(("condition", "allowed"), [
    ("daily used up with a saved grant", False), ("nothing left", False),
    ("daily used up with a running grant", True), ("daily left with a running grant", True),
    ("daily only", True),
    ("parent control off", True), ("not a child", True),
])
def test_entering_the_desktop_without_a_grant_to_start(redemption, condition, allowed):
    state = redemption
    target = 1001
    before = seed_record(state.store, saved=SavedBalance(300, 300)) if condition in {
        "daily used up with a saved grant", "parent control off"} else state.record()
    if condition.endswith("with a running grant"):
        state.accounts.extension = (state.epoch, 300)
        before = seed_record(state.store, fixed=FixedGrant(state.accounts.extension, sum(state.accounts.extension)))
    if condition.startswith(("daily used up", "nothing left")):
        state.usage.query_usage.return_value = ((state.epoch - 120, state.epoch),)
    elif condition == "parent control off":
        state.preferences.values[1001]["parent_control_enabled"] = False
    elif condition == "not a child":
        target = 1003
    assert state.broker.enter_desktop(0, target) is allowed
    assert state.record() == before
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


@pytest.mark.parametrize("caller", (1001, 1003, 991))
def test_only_the_sign_in_check_can_enter_a_desktop(redemption, caller):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    with pytest.raises(AccessDenied):
        state.broker.enter_desktop(caller, 1001)
    assert state.record() == before


@pytest.mark.parametrize("attempt", ("fresh", "competing session", "ambiguous return", "owner changed", "foreign OS"))
def test_plasma_login_entry_verifies_its_destination_before_grants_and_app_closure(
        redemption, plasmalogin_hooks, monkeypatch, attempt):
    from oh_no_parent_control import desktops

    state = redemption
    plasmalogin_hooks.touch()
    before = seed_record(state.store, saved=SavedBalance(300))
    state.accounts.filter = (False, STRICT)
    activate_extension = mock.Mock(side_effect=ChildExtensionUnavailable)
    monkeypatch.setattr(state.extensions, "set_enabled", activate_extension)
    session = replace(state.child, service="plasmalogin", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = None
    identity = ("", 0)
    if attempt == "competing session":
        # A session that appears while preparing to close apps blocks entry.
        def confirm(*_args):
            state.sessions.resolve.return_value = session

        monkeypatch.setattr(state.accounts, "confirm_blocked", confirm)
    elif attempt == "ambiguous return":
        other = local_session("second", session.uid, service=session.service, desktop="KDE",
                              active=False, locked=True, state="online")
        state.sessions.for_user.side_effect = lambda *_args, **_bounds: (session, other)
        identity = (session.session_id, session.started_monotonic)
    elif attempt == "owner changed":
        state.sessions.verify_owner.side_effect = SessionOwnerChanged
    elif attempt == "foreign OS":
        monkeypatch.setattr(desktops, "_read_os_release", lambda: "ID=example\nID_LIKE=fedora\n")

    args = (0, session.uid, session.service, *identity)
    if attempt == "fresh":
        assert state.broker.enter_desktop(*args)
        assert state.record().saved is None and state.accounts.extension == (state.epoch, 420)
        assert state.running_apps.calls[-1] == ("terminate", session.uid, STRICT, ())
    else:
        with pytest.raises(AccessDenied):
            state.broker.enter_desktop(*args)
        assert state.record().intent is None and state.record().saved == before.saved
        assert state.accounts.extension == (0, 0) and state.accounts.filter == (False, STRICT)
        assert not any(call[0] == "terminate" for call in state.running_apps.calls)
    activate_extension.assert_not_called()


def test_using_saved_time_waits_for_a_change_in_progress(redemption):
    state = redemption
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    assert state.broker._acquire_request_lock("plasma-policy")
    threading.Timer(0.05, state.broker._release_request_lock).start()
    state.use(before.revision)
    assert state.record().saved is None


def test_entering_the_desktop_waits_for_a_change_in_progress(redemption):
    state = redemption
    seed_record(state.store, saved=SavedBalance(300, 300))
    lock = mock.Mock(wraps=state.broker._request_lock)
    with mock.patch.object(state.broker, "_request_lock", lock):
        assert state.broker.enter_desktop(0, 1001)
        assert lock.acquire.call_args == mock.call(timeout=30)
        lock.acquire = mock.Mock(return_value=False)
        with pytest.raises(Busy):
            state.broker.enter_desktop(0, 1001)


@pytest.mark.parametrize(("os_release", "limited", "allowed"), (
    ("ID=ubuntu\n", True, True),
    ("ID=ubuntu\nVARIANT_ID=kubuntu\n", True, True),
    ("ID=kubuntu\n", True, True),
    ("ID=fedora\n", True, False),
    ("ID=example\nID_LIKE=ubuntu\n", True, False),
    (None, True, False),
    ("ID=\n", True, False),
    ("ID=fedora\n", False, True),
), ids=("ubuntu", "shared-kubuntu-id", "explicit-kubuntu-id", "fedora",
        "ubuntu-like", "missing-id", "invalid-id", "unrestricted"))
def test_native_locker_checks_distribution_before_changing_managed_state(
        redemption, sddm_hooks, monkeypatch, os_release, limited, allowed):
    from oh_no_parent_control import desktops

    state = redemption
    sddm_hooks.touch()
    read_release = mock.Mock(return_value=os_release, side_effect=FileNotFoundError if os_release is None else None)
    monkeypatch.setattr(desktops, "_read_os_release", read_release)
    state.preferences.values[1001]["parent_control_enabled"] = limited
    if not limited:
        state.accounts.limit_type = 0
    before = seed_record(state.store, saved=SavedBalance(300))
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="sddm", desktop="KDE", locked=True, state="active")
    state.sessions.locker_session.return_value = session
    state.sessions.resolve.return_value = session
    args = (0, session.uid, session.service, session.session_id, session.started_monotonic)
    if allowed:
        assert state.broker.enter_desktop(*args, locked_peer_pid=12345)
    else:
        with pytest.raises(AccessDenied, match="running distribution"):
            state.broker.enter_desktop(*args, locked_peer_pid=12345)
    if allowed and limited:
        assert state.record().saved is None
        assert state.accounts.extension == (state.epoch, 420)
    else:
        assert state.record() == before
        assert state.accounts.extension == (0, 0)
        assert not any(event[0].startswith("set_") for event in state.accounts.events)
        assert session.locked


def test_stale_native_locker_rolls_back_a_provisional_saved_grant(redemption, sddm_hooks, monkeypatch):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="sddm", desktop="KDE", locked=True, state="active")
    state.sessions.locker_session.return_value = session
    state.sessions.resolve.return_value = session
    write_extension = state.accounts.set_extension

    def publish(uid, grant, **bounds):
        write_extension(uid, grant, **bounds)
        if grant == (state.epoch, 420):
            state.sessions.locker_session.return_value = replace(session, started_monotonic=session.started_monotonic + 1)

    monkeypatch.setattr(state.accounts, "set_extension", publish)
    with pytest.raises(AccessDenied, match="locked session changed"):
        state.broker.enter_desktop(0, 1001, session.service, session.session_id, session.started_monotonic,
                                   locked_peer_pid=12345)
    assert state.record().intent is None and state.record().saved == saved
    assert state.accounts.extension == (0, 0)
    assert [event[2] for event in state.accounts.events if event[0] == "set_extension"] == [(state.epoch, 420), (0, 0)]


@pytest.mark.parametrize("unlock", [True, False], ids=["locker", "greeter"])
def test_fedora_update_during_entry_preserves_saved_time(redemption, plasmalogin_hooks, monkeypatch, unlock):
    state = redemption
    plasmalogin_hooks.touch()
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="plasmalogin", desktop="KDE", locked=True,
                      active=unlock, state="active" if unlock else "online")
    state.sessions.locker_session.return_value = state.sessions.resolve.return_value = session
    write_extension = state.accounts.set_extension

    def publish(uid, grant, **bounds):
        write_extension(uid, grant, **bounds)
        if grant == (state.epoch, 420):
            plasmalogin_hooks.with_suffix(".disabled").touch()

    monkeypatch.setattr(state.accounts, "set_extension", publish)
    with pytest.raises(AccessDenied):
        state.broker.enter_desktop(0, 1001, session.service, session.session_id, session.started_monotonic,
                                   locked_peer_pid=12345 if unlock else None)
    assert state.record().intent is None and state.record().saved == saved
    assert state.accounts.extension == (0, 0)
    assert [event[2] for event in state.accounts.events if event[0] == "set_extension"] == [(state.epoch, 420), (0, 0)]


@pytest.mark.parametrize("change", ("missing", "during app checks", "during grant write", "newer native grant",
                                    "foreign limit type", "foreign schedule", "schedule during confirmation",
                                    "schedule just before native Set"))
def test_replaced_sddm_return_keeps_saved_time(redemption, sddm_hooks, monkeypatch, change):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120 if change == "newer native grant" else 0)
    original = seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    early_schedule_change = change in ("schedule during confirmation", "schedule just before native Set")
    if early_schedule_change or change in ("foreign limit type", "foreign schedule"):
        state.accounts.limit_type = 0 if change == "foreign limit type" else 3
        state.accounts.daily_limit = 480
        state.accounts.daily_schedule = (300, 60_000)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session

    def replace_session():
        state.sessions.resolve.return_value = replace(session, started_monotonic=session.started_monotonic + 1)

    if change == "missing":
        state.sessions.resolve.return_value = None
    elif change == "during app checks":
        monkeypatch.setattr(state.accounts, "confirm_blocked", lambda *_args: replace_session())
    elif change == "schedule during confirmation":
        def confirm(*_args):
            # This is also the bridge schedule, but the broker has not yet
            # touched the native time settings.
            state.accounts.daily_schedule = (0, 86_400)

        monkeypatch.setattr(state.accounts, "confirm_blocked", confirm)
    elif change == "schedule just before native Set":
        set_schedule = state.accounts.set_daily_schedule

        def replace_schedule(uid, value, *, expected=None):
            assert expected == (300, 60_000)
            state.accounts.daily_schedule = (0, 86_400)
            return set_schedule(uid, value, expected=expected)

        monkeypatch.setattr(state.accounts, "set_daily_schedule", replace_schedule)
    else:
        write_extension = state.accounts.set_extension

        def publish(uid, grant, **bounds):
            write_extension(uid, grant, **bounds)
            if grant == (state.epoch, 420):
                replace_session()
                if change == "newer native grant":
                    assert state.accounts.filter == (False, ("org.example.Game",))
                    state.accounts.extension = (state.epoch + 1, 900)
                elif change == "foreign limit type":
                    state.accounts.limit_type = 2  # Also the type the broker would have finalized.
                elif change == "foreign schedule":
                    state.accounts.daily_schedule = (600, 62_000)

        monkeypatch.setattr(state.accounts, "set_extension", publish)

    error = Stale if early_schedule_change else BackendFailure if change == "newer native grant" else AccessDenied
    with pytest.raises(error):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    settled = state.record()
    assert settled.intent is None and settled.saved == saved
    writes = [event[2] for event in state.accounts.events if event[0] == "set_extension"]
    if change in ("during grant write", "foreign limit type", "foreign schedule"):
        assert writes == [(state.epoch, 420), (0, 0)]
        assert state.accounts.extension == (0, 0)
        if change == "foreign limit type":
            assert state.accounts.limit_type == 2
            assert state.accounts.daily_schedule == (300, 60_000)
            assert state.accounts.daily_limit == 480
        elif change == "foreign schedule":
            assert state.accounts.limit_type == 3
            assert state.accounts.daily_schedule == (600, 62_000)
            assert state.accounts.daily_limit == 480
    elif change == "newer native grant":
        assert writes == [(state.epoch, 420)]
        assert state.accounts.extension == (state.epoch + 1, 900)
        assert state.accounts.filter == (False, STRICT)
    else:
        assert not writes
        if change == "missing":
            assert settled == original
        elif early_schedule_change:
            assert state.accounts.daily_schedule == (0, 86_400)
            assert state.accounts.limit_type == 3 and state.accounts.daily_limit == 480
            assert not any(event[0] in ("set_daily_schedule", "set_limit_type", "set_daily_limit")
                           for event in state.accounts.events)


def test_sddm_return_passes_over_a_desktop_the_child_signed_out_of(redemption, sddm_hooks):
    state = redemption
    sddm_hooks.touch()
    seed_record(state.store, saved=SavedBalance(300))
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    signed_out = replace(session, session_id="signed-out", state="closing")
    state.sessions.for_user.side_effect = lambda *_args, **_kwargs: (signed_out, session)

    with pytest.raises(AccessDenied):
        state.broker.enter_desktop(0, session.uid, session.service, signed_out.session_id, signed_out.started_monotonic)
    assert state.record().saved == SavedBalance(300)
    assert state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)
    assert state.record().saved is None and state.accounts.extension == (state.epoch, 420)


@pytest.mark.parametrize("replacement", ("none", "disabled limits", "cap beside disabled limits",
                                         "schedule beside disabled limits", "grant", "independent policy",
                                         "before publication"))
def test_broker_restart_rolls_back_the_unconfirmed_sddm_return(redemption, sddm_hooks, monkeypatch, replacement):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    disabled = replacement.endswith("disabled limits")
    original_time = (0 if disabled else 3, 480, (300, 60_000))
    state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = original_time
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    before_publication = replacement == "before publication"
    stop_at = "_write_redeem_extension" if before_publication else "_verify_entry_redemption"
    with (mock.patch.object(state.broker, stop_at, side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    assert state.record().intent.awaiting_handoff
    assert state.record().intent.publication_started is not before_publication
    assert state.accounts.extension == ((0, 0) if before_publication else (state.epoch, 420))
    assert state.accounts.filter == (False, ("org.example.Game",))
    if disabled:
        assert state.record().intent.time_state.owned.limit_type == (2,)
        assert state.accounts.limit_type == 2
    foreign_grant = replacement in ("grant", "independent policy", "before publication")
    expected_filter = (False, STRICT)
    expected_time = original_time
    if replacement == "cap beside disabled limits":
        state.accounts.daily_limit = 900
        expected_time = (0, 900, original_time[2])
    elif replacement == "schedule beside disabled limits":
        state.accounts.daily_schedule = (600, 62_000)
        expected_time = (0, original_time[1], (600, 62_000))
    if foreign_grant:
        # An exact destination tuple before publication cannot belong to the broker.
        state.accounts.extension = (state.epoch, 420) if before_publication else (state.epoch + 1, 900)
    if replacement in ("independent policy", "before publication"):
        state.accounts.filter = expected_filter = (False, ("/usr/bin/foreign",))
        expected_time = (2, 900, (600, 62_000))
        state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = expected_time
    get_filter = state.accounts.get_filter

    def replace_during_rollback(uid):
        state.accounts.extension = (state.epoch + 2, 901)
        return get_filter(uid)

    state.accounts.events.clear()
    with monkeypatch.context() as rollback:
        if replacement == "grant":
            rollback.setattr(state.accounts, "get_filter", replace_during_rollback)
        state.restart()
        state.broker.recover_grants_at_startup()

    recovered = state.record()
    assert recovered.intent is None and recovered.saved == saved
    expected_grant = ((state.epoch, 420) if before_publication else (state.epoch + 1, 900)) if foreign_grant else (0, 0)
    if replacement == "grant":
        assert recovered.deadline == (state.epoch + 2, 901)
        state.accounts.extension = expected_grant = (state.epoch + 3, 902)
        state.broker.recover_grant(session.uid)
        updated = state.record()
        assert updated == replace(recovered, revision=updated.revision, deadline=expected_grant)
        recovered = updated
    if foreign_grant:
        assert recovered.deadline == expected_grant
        state.broker.recover_grant(session.uid)
        assert state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)
        assert state.record() == recovered
    writes = [event[2] for event in state.accounts.events if event[0] == "set_extension"]
    assert state.accounts.extension == expected_grant
    assert state.accounts.filter == expected_filter
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == expected_time
    assert writes == ([] if foreign_grant else [(0, 0)])


@pytest.mark.parametrize("same_tuple", (False, True), ids=("distinct-tuple", "reused-tuple"))
def test_sddm_rollback_preserves_a_timer_installed_while_settling_the_saved_record(redemption, sddm_hooks, monkeypatch,
                                                                                  same_tuple):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_verify_entry_redemption", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    native_replacement = state.accounts.extension if same_tuple else (state.epoch + 1, 900)
    atomic_write = grant_store._atomic_write
    replaced = False

    def interrupt_settlement(path, value, stat, *, before_replace=None):
        if value["intent"] is None:
            assert before_replace is not None

            def replace_timer():
                nonlocal replaced
                replaced = True
                assert state.accounts.extension == (0, 0)
                state.accounts.extension = native_replacement
                before_replace()

            return atomic_write(path, value, stat, before_replace=replace_timer)
        return atomic_write(path, value, stat, before_replace=before_replace)

    with monkeypatch.context() as rollback:
        rollback.setattr(grant_store, "_atomic_write", interrupt_settlement)
        state.restart()
        state.broker.recover_grants_at_startup()

    assert replaced and state.record().intent.awaiting_handoff
    assert not state.record().intent.publication_started
    assert state.accounts.extension == native_replacement
    state.restart()
    state.broker.recover_grant(session.uid)
    final = state.record()
    assert final.intent is None and final.saved == saved
    assert final.deadline == state.accounts.extension == native_replacement


def test_sddm_releases_timer_ownership_before_another_native_read(redemption, sddm_hooks, monkeypatch):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_verify_entry_redemption", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    destination = state.accounts.extension
    read_extension = state.accounts.get_extension
    source_reads = 0

    def lose_native_reads(uid, **kwargs):
        nonlocal source_reads
        live = read_extension(uid, **kwargs)
        if live == (0, 0):
            source_reads += 1
            if source_reads > 1:
                raise OSError("native timer became unavailable after verified rollback")
        return live

    with monkeypatch.context() as rollback:
        rollback.setattr(state.accounts, "get_extension", lose_native_reads)
        state.restart()
        state.broker.recover_grants_at_startup()
    assert source_reads > 1
    assert state.record().intent.awaiting_handoff and not state.record().intent.publication_started

    state.accounts.extension = destination
    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.accounts.extension == destination
    assert state.record().deadline == destination and state.record().saved == saved


def test_sddm_final_native_check_preserves_a_reinstated_destination(redemption, sddm_hooks, monkeypatch):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    verify = state.broker._verify_entry_redemption
    read_extension = state.accounts.get_extension
    decision = observed = checked_release = False

    def check_decision(*args, **kwargs):
        nonlocal decision
        result = verify(*args, **kwargs)
        decision = True
        return result

    def read_replaced_timer(uid, **kwargs):
        nonlocal observed, checked_release
        live = read_extension(uid, **kwargs)
        if decision and not observed:
            observed = True
            assert live == (state.epoch, 420)
            # The original tuple has returned by the very next native read.
            return (state.epoch + 1, 900)
        if observed and not checked_release:
            checked_release = True
            assert not state.record().intent.publication_started
        return live

    monkeypatch.setattr(state.broker, "_verify_entry_redemption", check_decision)
    monkeypatch.setattr(state.accounts, "get_extension", read_replaced_timer)
    with pytest.raises(BackendFailure, match="live grant changed"):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)
    assert observed and checked_release and state.accounts.extension == (state.epoch, 420)
    assert state.record().saved == saved and state.record().deadline == state.accounts.extension
    assert state.record().intent is None


@pytest.fixture
def parked_entry_repair(redemption):
    state = redemption
    timer = state.accounts.extension = (state.epoch, 30)
    previous = RedeemTimeState(0, 480, state.accounts.daily_schedule, TimeSettingOwnership((2,), (120,)))
    seed_record(state.store, saved=SavedBalance(300), deadline=timer, entry_time_restore=previous)
    return state


@pytest.mark.parametrize("outcome", ("success", "same allowance", "failure", "crash before save", "crash after save"))
def test_parent_allowance_save_adopts_or_preserves_deferred_entry_settings(parked_entry_repair, monkeypatch, outcome):
    state = parked_entry_repair
    save = state.preferences.save
    minutes = 2 if outcome == "same allowance" else 4
    restored_original = outcome in ("failure", "crash before save")

    def save_policy(uid, prefs):
        if prefs["daily_time_limit_minutes"] == minutes:
            if outcome == "failure":
                raise OSError("preferences were not saved")
            if outcome == "crash before save":
                raise SystemExit
            if outcome == "crash after save":
                save(uid, prefs)
                raise SystemExit
        return save(uid, prefs)

    monkeypatch.setattr(state.preferences, "save", save_policy)
    if outcome in ("success", "same allowance"):
        assert state.broker.set_parent_control(0, 1001, True, minutes)["daily_time_limit_minutes"] == minutes
    else:
        with pytest.raises(BackendFailure if outcome == "failure" else SystemExit):
            state.broker.set_parent_control(0, 1001, True, minutes)

    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.record().daily_credit_edit is None
    assert (state.record().entry_time_restore is not None) == restored_original
    assert state.accounts.extension == (state.epoch, 30)
    state.sleep(30)
    state.broker.recover_grant(1001)
    expected = (0, 480) if restored_original else (2, minutes * 60)
    assert (state.accounts.limit_type, state.accounts.daily_limit) == expected
    assert state.record().saved == SavedBalance(300) and state.record().entry_time_restore is None


@pytest.mark.parametrize("outcome", ("allowance save", "interrupted allowance save", "disable"))
@pytest.mark.parametrize("schedule_replaced", (False, True), ids=("owned schedule", "independent schedule"))
def test_parent_save_settles_a_scheduled_timer_bridge(parked_entry_repair, monkeypatch, outcome, schedule_replaced):
    state = parked_entry_repair
    enabled = outcome != "disable"
    record = state.record()
    original_schedule = (300, 60_000)
    full_day = (0, 86_400)
    independent_schedule = (600, 62_000)
    state.accounts.limit_type = 1
    state.accounts.daily_schedule = independent_schedule if schedule_replaced else full_day
    timer = state.accounts.extension = (state.epoch + 5, 30)
    state.store.write(replace(record, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((1,), (120,), (full_day,)),
    )))

    if outcome == "interrupted allowance save":
        save = state.preferences.save

        def interrupt_after_save(uid, prefs):
            save(uid, prefs)
            raise SystemExit

        with monkeypatch.context() as interruption:
            interruption.setattr(state.preferences, "save", interrupt_after_save)
            with pytest.raises(SystemExit):
                state.broker.set_parent_control(0, 1001, enabled, 4)
        assert state.accounts.daily_schedule == (independent_schedule if schedule_replaced else full_day)
    else:
        state.broker.set_parent_control(0, 1001, enabled, 4)
    state.restart()
    state.broker.recover_grants_at_startup()

    settled = state.record()
    assert state.preferences.load(1001)["parent_control_enabled"] is enabled
    assert settled.entry_time_restore is None and settled.daily_credit_edit is None and settled.bridge_repair is None
    assert settled.saved == (record.saved if enabled else None)
    assert state.accounts.extension == (timer if enabled else (0, 0))
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        2 if enabled else 0, 240 if enabled else 0, independent_schedule if schedule_replaced else original_schedule,
    )


def test_interrupted_allowance_save_does_not_enable_an_independent_schedule(parked_entry_repair, monkeypatch):
    state = parked_entry_repair
    record = state.record()
    full_day = (0, 86_400)
    original_schedule = (300, 60_000)
    independent_schedule = (600, 62_000)
    state.accounts.limit_type, state.accounts.daily_schedule = 1, full_day
    timer = state.accounts.extension = (state.epoch + 5, 30)
    state.store.write(replace(record, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((1,), (120,), (full_day,)),
    )))
    with (mock.patch.object(state.preferences, "save", side_effect=SystemExit), pytest.raises(SystemExit)):
        state.broker.set_parent_control(0, 1001, True, 4)
    assert state.accounts.limit_type == 2 and state.record().daily_credit_edit is not None

    set_type = state.accounts.set_limit_type
    lookup_seen = False

    def replace_during_lookup(uid, value, **guards):
        nonlocal lookup_seen
        if value == 1:
            lookup_seen = True
            assert guards["expected_schedule"] == full_day
            state.accounts.daily_schedule = independent_schedule
        return set_type(uid, value, **guards)

    with monkeypatch.context() as recovery:
        recovery.setattr(state.accounts, "set_limit_type", replace_during_lookup)
        state.restart()
        state.broker.recover_grants_at_startup()
    assert lookup_seen
    assert state.record().daily_credit_edit is None and state.record().entry_time_restore is not None
    assert state.preferences.load(1001)["daily_time_limit_minutes"] == 2
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        2, 120, independent_schedule,
    )
    assert state.accounts.extension == timer and state.record().saved == record.saved

    state.sleep(35)
    state.restart()
    state.broker.recover_grants_at_startup()
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        0, 480, independent_schedule,
    )
    assert state.record().entry_time_restore is None and state.record().saved == record.saved
    assert state.accounts.extension == timer


@pytest.mark.parametrize("issued", (False, True), ids=("scheduled", "running"))
def test_revoke_after_an_interrupted_allowance_save_with_a_foreign_timer(parked_entry_repair, issued):
    state = parked_entry_repair
    record = state.record()
    original_schedule = (300, 60_000)
    independent_schedule = (600, 62_000)
    state.accounts.limit_type, state.accounts.daily_schedule = 0, independent_schedule
    timer = state.accounts.extension = (state.epoch + 5, 30)
    state.store.write(replace(record, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((0,), (120,)),
    )))
    with (mock.patch.object(state.preferences, "save", side_effect=SystemExit), pytest.raises(SystemExit)):
        state.broker.set_parent_control(0, 1001, True, 4)
    assert state.accounts.limit_type == 2 and state.accounts.extension == timer
    assert state.record().saved == record.saved and state.record().daily_credit_edit.entry_previous_type == 0

    if issued:
        state.sleep(5)
    state.restart()
    state.broker.revoke_one_time_grant(0, 1001)
    state.restart()
    state.broker.recover_grants_at_startup()

    assert state.preferences.load(1001)["daily_time_limit_minutes"] == 2
    assert state.accounts.extension == (0, 0)
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        0, 480, independent_schedule,
    )
    after = state.record()
    assert after.saved is None and after.daily_credit_edit is None and after.entry_time_restore is None


@pytest.mark.parametrize("approval_delay", (0, 6), ids=("scheduled", "issued during prompt"))
def test_immediate_approval_keeps_saved_soft_app_time_beside_a_scheduled_timer(parked_entry_repair, approval_delay):
    state = parked_entry_repair
    record = state.record()
    saved = SavedBalance(300, 120)
    timer = state.accounts.extension = (state.epoch + 5, 125)
    original_schedule = (300, 60_000)
    independent_schedule = (600, 62_000)
    state.accounts.daily_schedule = independent_schedule
    state.accounts.filter = (False, STRICT)
    state.store.write(replace(record, saved=saved, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
    )))
    used = ((state.epoch - 120, state.epoch),)
    state.usage.query_usage.return_value = state.usage.query_usage_as.return_value = used
    state.authorizer.callback = lambda: state.sleep(approval_delay)

    _, outcome, duration = submit_request(state.broker, "child", duration=300, allow_soft=False)

    request, = state.authorizer.calls
    assert "Soft-blocked apps stay allowed for the 2 minutes left." in request[-1]
    assert "This replaces the current approval, which ends at 10:02." in request[-1]
    assert (outcome, duration) == ("approved", 600)
    assert state.accounts.extension == (state.epoch + approval_delay, 600)
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert state.accounts.daily_schedule == independent_schedule
    assert not any(call[0] == "terminate" for call in state.running_apps.calls)
    after = state.record()
    assert after.saved is None and after.deadline is None and after.entry_time_restore is None
    assert after.fixed == FixedGrant(state.accounts.extension, state.epoch + approval_delay + 120, credit_seconds=600)


def test_large_scheduled_timer_preserves_saved_time_across_status_and_recovery(parked_entry_repair, sddm_hooks):
    state = parked_entry_repair
    sddm_hooks.touch()
    record = state.record()
    saved = SavedBalance(300, 120)
    timer = state.accounts.extension = (state.epoch + 600, UINT32_MAX - 500)
    state.store.write(replace(record, saved=saved, deadline=timer))
    state.restart()
    state.broker._realtime = lambda: state.clock().timestamp()
    state.broker.recover_grants_at_startup()

    def unexpected_recovery(_uid):
        pytest.fail("the scheduled timer is already tracked")

    for requested in (0, 300):
        legacy = state.broker.get_time_status(1001, 1001, requested, schedule_recovery=unexpected_recovery)
        status = state.broker.get_grant_status(1001, 1001, requested, schedule_recovery=unexpected_recovery)
        assert legacy.daily_allowance_remaining_seconds == status.daily_remaining_seconds == 120
        assert legacy.one_time_grant_remaining_seconds == status.running_remaining_seconds == 0
        assert legacy.calculated_active_extension_seconds == (120 + saved.seconds + requested if requested else 120)
        assert status.estimate_seconds == (120 + saved.seconds + requested if requested else 0)
        assert (status.running_mode, status.running_end_epoch_seconds) == ("none", 0)
        assert (status.grant_remaining_seconds, status.total_seconds, status.soft_app_seconds) == (300, 420, 120)

    assert state.accounts.limit_type == 1
    assert state.record().saved == saved and state.record().deadline == state.accounts.extension == timer
    assert state.broker.calculate_own_remaining_time(1001, 120) == 120
    allowance_deadline = (state.epoch + 120) * 1_000_000
    assert state.broker.calculate_own_deadline(1001, allowance_deadline, 0) == (state.monotonic() + 120) * 1_000_000
    long_allowance_deadline = (state.epoch + 900) * 1_000_000
    timer_deadline = (sum(timer) - state.epoch + int(state.monotonic())) * 1_000_000
    assert state.broker.calculate_own_deadline(1001, long_allowance_deadline, 0) == timer_deadline

    state.sessions.resolve.return_value = None
    assert state.broker.enter_desktop(0, 1001, "sddm")
    assert state.record().saved == saved and state.record().deadline == state.accounts.extension == timer

    state.sleep(timer[0] - state.epoch)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    assert state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)
    assert state.record().saved == saved and state.record().deadline == state.accounts.extension == timer
    assert state.broker.calculate_own_remaining_time(1001, 120) == timer[1]
    assert state.broker.calculate_own_deadline(1001, allowance_deadline, 0) == timer_deadline


@pytest.mark.parametrize(("daily_cap", "schedule_changed", "interrupted"), (
    (120, False, False), (240, False, False), (120, True, False), (120, False, True),
), ids=("configured cap", "different cap", "independent schedule", "restart during schedule restoration"))
def test_immediate_approval_retires_the_scheduled_timer_bridge(
        parked_entry_repair, daily_cap, schedule_changed, interrupted):
    state = parked_entry_repair
    record = state.record()
    original_schedule, full_day = (300, 60_000), (0, 86_400)
    state.accounts.limit_type, state.accounts.daily_limit = 1, daily_cap
    final_schedule = (600, 62_000) if schedule_changed else original_schedule
    state.accounts.daily_schedule = final_schedule if schedule_changed else full_day
    timer = state.accounts.extension = (state.epoch + 20, 300)
    state.store.write(replace(record, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((1,), (daily_cap,), (full_day,)),
    )))
    state.usage.query_usage_as.return_value = ()

    if interrupted:
        # The cap is already in force. Recovery still owns the schedule even
        # when the new grant has expired by the time the broker starts again.
        with mock.patch.object(state.accounts, "set_daily_schedule", side_effect=SystemExit), pytest.raises(SystemExit):
            submit_request(state.broker, "kiosk", duration=60)
        assert state.accounts.limit_type == 2 and state.accounts.daily_schedule == full_day
        assert state.record().intent is not None
    else:
        _, outcome = submit_request(state.broker, "kiosk", duration=60)
        assert outcome == "approved"

    assert state.accounts.extension == (state.epoch, 480)
    state.sleep(480)
    if not interrupted:
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
            2, 120, final_schedule,
        )
    state.restart()
    state.broker.recover_grants_at_startup()
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        2, 120, final_schedule,
    )
    assert state.record().entry_time_restore is None and state.record().saved is None


@pytest.mark.parametrize(("interrupted", "disabled", "deferred"), (
    (False, False, True), (True, False, True), (False, True, True), (False, True, False),
), ids=("verified rollback", "restart after restoring timer", "previously disabled", "disabled without deferred settings"))
def test_failed_approval_restores_the_previous_timer_and_remaining_saved_time(
        parked_entry_repair, interrupted, disabled, deferred):
    state = parked_entry_repair
    record = state.record()
    original_schedule, full_day = (300, 60_000), (0, 86_400)
    state.accounts.limit_type = 0 if disabled else 1
    state.accounts.daily_limit = 240 if disabled else 120
    schedule = (600, 62_000) if disabled else full_day
    final_schedule = (700, 63_000) if disabled else schedule
    state.accounts.daily_schedule = schedule
    state.accounts.filter = (False, STRICT)
    timer = state.accounts.extension = (state.epoch + 2, 300)
    saved = SavedBalance(300, 120)
    time_restore = replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((0,), ()) if disabled else TimeSettingOwnership((1,), (120,), (full_day,)),
    ) if deferred else None
    state.store.write(replace(record, saved=saved, deadline=timer, entry_time_restore=time_restore))
    state.usage.query_usage_as.return_value = ()

    def fail_activation(*_args, **_kwargs):
        assert state.accounts.extension == (state.epoch, 480)
        assert state.accounts.filter == (False, ("org.example.Game",))
        state.accounts.daily_schedule = final_schedule
        state.sleep(8)
        raise OSError("activation unavailable")

    set_extension = state.accounts.set_extension

    def write_timer(uid, value, **bounds):
        set_extension(uid, value, **bounds)
        if interrupted and value == timer:
            raise SystemExit

    with (mock.patch.object(state.extensions, "set_enabled", side_effect=fail_activation),
          mock.patch.object(state.accounts, "set_extension", side_effect=write_timer)):
        if interrupted:
            with pytest.raises(SystemExit):
                submit_request(state.broker, "kiosk", duration=60)
            assert state.record().intent is not None
        else:
            with pytest.raises(BackendFailure, match="account update failed"):
                submit_request(state.broker, "kiosk", duration=60)

    elapsed = 8 + TRANSFER_MARGIN_SECONDS
    assert state.elapsed() == elapsed
    settled_schedule = final_schedule if disabled else original_schedule
    if not interrupted:
        assert (state.accounts.limit_type, state.accounts.daily_schedule) == (2, settled_schedule)
    state.restart()
    state.broker.recover_grants_at_startup()
    status = grant_status(state)
    assert state.accounts.extension == timer
    assert status.running_remaining_seconds == 302 - elapsed
    assert state.accounts.filter == (False, STRICT)
    assert state.record().saved == SavedBalance(saved.seconds - elapsed, saved.soft_app_seconds - elapsed)
    assert state.record().deadline == timer and state.record().intent is None
    assert (state.accounts.limit_type, state.accounts.daily_schedule) == (2, settled_schedule)
    if disabled:
        state.sleep(302 - elapsed)
        state.broker.recover_grant(1001)
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
            0, 240, final_schedule,
        )


@pytest.mark.parametrize("external_change", ("clear", "replace", "shorten during rollback"))
def test_approval_retires_the_bridge_without_overwriting_an_independent_timer(parked_entry_repair, external_change):
    state = parked_entry_repair
    record = state.record()
    original_schedule, full_day = (300, 60_000), (0, 86_400)
    state.accounts.limit_type, state.accounts.daily_schedule = 1, full_day
    source = state.accounts.extension = (state.epoch + 2, 300)
    state.store.write(replace(record, deadline=source, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((1,), (120,), (full_day,)),
    )))
    state.usage.query_usage_as.return_value = ()
    external = {"clear": (0, 0), "replace": (state.epoch + 15, 60),
                "shorten during rollback": (state.epoch, 1)}[external_change]

    def activate(*_args, **_kwargs):
        assert state.accounts.extension == (state.epoch, 480)
        if external_change == "shorten during rollback":
            raise OSError("activation unavailable")
        state.accounts.extension = external

    set_extension = state.accounts.set_extension

    def interrupt_stop(uid, value, **kwargs):
        if value != (state.epoch, 480):
            raise SystemExit  # The cutover is durable, but no stop has been written.
        set_extension(uid, value, **kwargs)

    with mock.patch.object(state.extensions, "set_enabled", side_effect=activate):
        if external_change == "shorten during rollback":
            with (mock.patch.object(state.accounts, "set_extension", side_effect=interrupt_stop),
                  pytest.raises(SystemExit)):
                submit_request(state.broker, "kiosk", duration=60)
            assert sum(external) < state.record().intent.rollback_cutover
            state.accounts.extension = external
            state.sleep(2)
        else:
            with pytest.raises(BackendFailure, match="live grant changed"):
                submit_request(state.broker, "kiosk", duration=60)

    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.accounts.extension == external
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        2, 120, original_schedule,
    )
    after = state.record()
    assert after.saved is None and after.entry_time_restore is None and after.intent is None


def test_approval_leaves_recovery_state_when_native_limits_are_disabled_during_activation(parked_entry_repair):
    state = parked_entry_repair
    record = state.record()
    original_schedule, full_day = (300, 60_000), (0, 86_400)
    state.accounts.limit_type, state.accounts.daily_schedule = 1, full_day
    state.accounts.filter = (False, STRICT)
    timer = state.accounts.extension = (state.epoch + 86_400, 300)
    state.store.write(replace(record, saved=SavedBalance(300, 120), deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
        owned=TimeSettingOwnership((1,), (120,), (full_day,)),
    )))
    state.usage.query_usage_as.return_value = ()

    def disable_limits(*_args, **_kwargs):
        assert state.accounts.extension == (state.epoch, 480)
        assert state.accounts.filter == (False, ("org.example.Game",))
        state.accounts.limit_type = 0

    with (mock.patch.object(state.extensions, "set_enabled", side_effect=disable_limits),
          pytest.raises(RecoveryPending, match="native limits were disabled")):
        submit_request(state.broker, "kiosk", duration=60)

    assert state.accounts.filter == (False, STRICT)
    state.restart()
    state.broker.recover_grants_at_startup()
    after = state.record()
    assert after.intent is not None and after.entry_time_restore is not None
    assert state.accounts.limit_type == 0 and state.accounts.daily_schedule == full_day
    state.sleep(481)
    state.broker.apply_soft_app_ends()
    assert state.accounts.filter == (False, STRICT)
    assert state.record().intent is not None

    state.accounts.limit_type = 1
    state.broker.recover_grants_at_startup()
    assert state.record().intent is None and state.record().saved is None
    assert state.accounts.limit_type == 2 and state.accounts.daily_schedule == original_schedule
    assert state.accounts.filter == (False, STRICT)


@pytest.mark.parametrize("disabled", (False, True), ids=("enabled limits", "previously disabled limits"))
def test_approval_preserves_a_native_timer_replaced_during_account_lookup(redemption, disabled):
    from gi.repository import GLib
    from oh_no_parent_control.adapters import AccountsService

    state = redemption
    original_schedule = state.accounts.daily_schedule = (300, 60_000)
    if disabled:
        state.accounts.limit_type, state.accounts.daily_limit = 0, 240
    saved = SavedBalance(300, 120)
    timer = state.accounts.extension = (state.epoch + 20, 300)
    external = (state.epoch + 40, 600)
    seed_record(state.store, saved=saved, deadline=timer)
    state.usage.query_usage_as.return_value = ()
    native = AccountsService(mock.Mock())

    def replace_during_lookup(*_args, **_kwargs):
        state.accounts.extension = external
        return state.accounts.users[1001]

    properties = GLib.Variant("(a{sv})", ({
        "ActiveExtension": GLib.Variant("(tu)", external),
        "LimitType": GLib.Variant("u", 2),
    },))

    with (mock.patch.object(state.accounts, "bind_grant_mutations", native.bind_grant_mutations),
          mock.patch.object(state.accounts, "set_extension", native.set_extension),
          mock.patch.object(native, "_grant_checked_user_path", return_value="/org/freedesktop/Accounts/User1001"),
          mock.patch.object(native, "_account_from_path", side_effect=replace_during_lookup) as lookup,
          mock.patch.object(native, "_call", return_value=properties) as native_call,
          mock.patch("oh_no_parent_control.adapters.time.time", side_effect=lambda: state.clock().timestamp()),
          pytest.raises(NativeGrantRefused, match="native grant changed")):
        submit_request(state.broker, "kiosk", duration=60)

    lookup.assert_called_once()
    assert [call.args[2] for call in native_call.call_args_list] == ["GetAll"]
    assert state.accounts.extension == external
    assert state.record().deadline == external and state.record().saved == saved and state.record().intent is None
    if disabled:
        assert state.accounts.limit_type != 0 and state.record().entry_time_restore is not None
        state.restart()
        state.broker.recover_grants_at_startup()
        state.sleep(640)
        state.broker.recover_grant(1001)
        assert state.accounts.extension == external and state.record().saved == saved
        assert state.record().entry_time_restore is None
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
            0, 240, original_schedule,
        )


@pytest.mark.parametrize(("external_mode", "external_cap"), ((False, None), (True, None), (True, 180)),
                         ids=("interrupted disable", "independent mode", "independent mode and cap"))
def test_approval_rollback_reconciles_the_cap_independently_of_the_native_mode(redemption, external_mode, external_cap):
    state = redemption
    state.accounts.limit_type, state.accounts.daily_limit = 0, 240
    original_schedule = state.accounts.daily_schedule = (300, 60_000)
    timer = state.accounts.extension = (state.epoch + 1, 2)
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved, deadline=timer)
    state.usage.query_usage_as.return_value = ()

    def fail_activation(*_args, **_kwargs):
        assert state.accounts.extension == (state.epoch, 480)
        if external_mode:
            state.accounts.limit_type = 3
        if external_cap is not None:
            state.accounts.daily_limit = external_cap
        state.sleep(8)
        raise OSError("activation unavailable")

    set_limit_type = state.accounts.set_limit_type

    def interrupt_restore(uid, value, **guards):
        result = set_limit_type(uid, value, **guards)
        if value == 0:
            assert guards["require_inactive_extension"]
            raise SystemExit
        return result

    with mock.patch.object(state.extensions, "set_enabled", side_effect=fail_activation):
        if external_mode:
            with pytest.raises(BackendFailure, match="account update failed"):
                submit_request(state.broker, "kiosk", duration=60)
        else:
            with (mock.patch.object(state.accounts, "set_limit_type", side_effect=interrupt_restore),
                  pytest.raises(SystemExit)):
                submit_request(state.broker, "kiosk", duration=60)
            assert (state.accounts.limit_type, state.accounts.daily_limit) == (0, 120)

    state.restart()
    state.broker.recover_grants_at_startup()
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        3 if external_mode else 0, 240 if external_cap is None else external_cap, original_schedule,
    )
    elapsed = 8 + TRANSFER_MARGIN_SECONDS
    assert state.record().saved == SavedBalance(saved.seconds - elapsed, saved.soft_app_seconds - elapsed)
    assert state.record().entry_time_restore is None and state.record().intent is None


@pytest.mark.parametrize(("timer_start", "deadline"), (
    (lambda epoch: epoch + 86_400, "2026-08-31 10:02"),
    (lambda _epoch: UINT64_MAX - 120, f"@{UINT64_MAX}"),
), ids=("later calendar day", "outside local calendar range"))
def test_approval_prompt_identifies_a_scheduled_deadline(parked_entry_repair, timer_start, deadline):
    state = parked_entry_repair
    timer = state.accounts.extension = (timer_start(state.epoch), 120)
    state.store.write(replace(state.record(), deadline=timer))
    state.authorizer.outcome = "denied"

    _, outcome = submit_request(state.broker, "kiosk", duration=60)

    assert outcome == "denied"
    request, = state.authorizer.calls
    assert f"This replaces the current approval, which ends at {deadline}." in request[-1]
    assert state.accounts.extension == timer


@pytest.mark.parametrize("during_lookup", (False, True), ids=("already changed", "changed during lookup"))
def test_scheduled_timer_recovery_preserves_an_independent_schedule(parked_entry_repair, monkeypatch, during_lookup):
    state = parked_entry_repair
    record = state.record()
    original_schedule = (300, 60_000)
    independent_schedule = (600, 62_000)
    state.accounts.daily_schedule = original_schedule if during_lookup else independent_schedule
    timer = state.accounts.extension = (state.epoch + 5, 30)
    state.store.write(replace(record, deadline=timer, entry_time_restore=replace(
        record.entry_time_restore, daily_schedule=original_schedule,
    )))
    writes = state.accounts.set_limit_type
    lookup_seen = False

    def replace_during_lookup(uid, value, **guards):
        nonlocal lookup_seen
        if value == 1:
            assert guards["expected_schedule"] == (0, 86_400)
            lookup_seen = True
            state.accounts.daily_schedule = independent_schedule
        return writes(uid, value, **guards)

    with monkeypatch.context() as recovery:
        if during_lookup:
            recovery.setattr(state.accounts, "set_limit_type", replace_during_lookup)
        state.restart()
        state.broker.recover_grants_at_startup()
    assert lookup_seen is during_lookup
    assert state.accounts.limit_type == 2 and state.accounts.daily_schedule == independent_schedule
    assert state.accounts.extension == timer and state.record().saved == record.saved
    assert state.record().entry_time_restore is not None

    state.sleep(35)
    state.restart()
    state.broker.recover_grants_at_startup()
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        0, 480, independent_schedule,
    )
    assert state.accounts.extension == timer and state.record().saved == record.saved
    assert state.record().entry_time_restore is None


@pytest.mark.parametrize("outcome", ("revoke", "interrupted revoke", "disable", "interrupted disable",
                                     "bridge-interrupted disable", "clear-interrupted disable", "bridge-failed disable",
                                     "expiry after bridge-interrupted disable", "expiry in mode lookup after bridge-interrupted disable",
                                     "zero cap before bridge-interrupted disable", "future timer after clear-interrupted disable"))
def test_withdrawal_keeps_deferred_entry_repair_without_replaying_saved_time(parked_entry_repair, monkeypatch, outcome):
    state = parked_entry_repair
    disable = outcome.endswith("disable")
    revoke = state.broker.revoke_one_time_grant
    write_extension = state.accounts.set_extension
    save = state.preferences.save
    original_schedule = (300, 60_000)
    original_cap = 0 if outcome.startswith("zero cap") else 480
    scheduled = (state.epoch + 5, 30) if outcome.startswith("future timer") else None
    state.accounts.daily_schedule = original_schedule
    before = state.record()
    state.store.write(replace(before, entry_time_restore=replace(
        before.entry_time_restore, daily_schedule=original_schedule, daily_limit=original_cap,
    )))

    def interrupted_revoke(uid, live, **bounds):
        assert live == (0, 0)
        raise SystemExit

    def interrupted_disable(uid, prefs):
        result = save(uid, prefs)
        assert not prefs["parent_control_enabled"]
        raise SystemExit

    def after_disable_bridge(uid, live, **bounds):
        assert live == (0, 0)
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (1, 0, (0, 86_400))
        assert state.record().bridge_repair is not None
        if outcome == "bridge-failed disable":
            raise OSError("native grant could not be cleared")
        if "clear-interrupted" in outcome:
            write_extension(uid, live, **bounds)
        raise SystemExit

    if outcome == "interrupted revoke":
        monkeypatch.setattr(state.accounts, "set_extension", interrupted_revoke)
    elif outcome == "interrupted disable":
        monkeypatch.setattr(state.preferences, "save", interrupted_disable)
    elif "bridge-interrupted" in outcome or "clear-interrupted" in outcome or outcome == "bridge-failed disable":
        monkeypatch.setattr(state.accounts, "set_extension", after_disable_bridge)

    def withdraw():
        if disable:
            state.broker.set_parent_control(0, 1001, False, 2)
        else:
            revoke(0, 1001)

    if "interrupted" in outcome:
        with pytest.raises(SystemExit):
            withdraw()
        pending = state.record()
        if disable:
            assert pending.bridge_repair is not None and pending.entry_time_restore is None
        else:
            assert pending.entry_time_restore is not None
    elif outcome == "bridge-failed disable":
        with pytest.raises(BackendFailure):
            withdraw()
    else:
        withdraw()
    assert state.record().saved is None and state.record().intent is None

    monkeypatch.setattr(state.accounts, "set_extension", write_extension)
    if scheduled is not None:
        state.accounts.extension = scheduled
    expires_during_recovery = outcome.startswith("expiry")
    states = record_time_states(monkeypatch, state.accounts) if expires_during_recovery or outcome == "clear-interrupted disable" else None
    state.restart()
    if expires_during_recovery:
        set_cap = state.accounts.set_daily_limit
        set_type = state.accounts.set_limit_type
        expires_in_lookup = "mode lookup" in outcome

        def expire_before_returning_to_daily_mode(uid, value, **guards):
            result = set_cap(uid, value, **guards)
            assert value == 120 and state.accounts.limit_type == 1
            state.sleep(30)
            return result

        def expire_during_mode_lookup(uid, value, **guards):
            if value == 2:
                assert guards.get("require_active_extension") and state.elapsed() == 0
                state.sleep(30)
            return set_type(uid, value, **guards)

        with monkeypatch.context() as recovery:
            if expires_in_lookup:
                recovery.setattr(state.accounts, "set_limit_type", expire_during_mode_lookup)
            else:
                recovery.setattr(state.accounts, "set_daily_limit", expire_before_returning_to_daily_mode)
            state.broker.recover_grants_at_startup()
        assert state.record().bridge_repair is not None and state.accounts.limit_type == 1
        state.restart()
    state.broker.recover_grants_at_startup()
    if states is not None:
        assert states
        assert_time_states_usable(states, state.clock(), used=900)
    if scheduled is not None:
        assert state.record().entry_time_restore is not None and state.record().deadline == scheduled
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (1, 120, (0, 86_400))
        state.sleep(5)
        state.broker.apply_soft_app_ends()
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (2, 120, original_schedule)
        state.sleep(30)
        state.broker.apply_soft_app_ends()
    retains_timer = outcome in ("interrupted revoke", "bridge-interrupted disable", "bridge-failed disable",
                                "zero cap before bridge-interrupted disable")
    if retains_timer:
        assert state.accounts.extension == (state.epoch, 30)
        assert state.record().entry_time_restore is not None
        assert state.record().bridge_repair is None and state.preferences.load(1001)["parent_control_enabled"]
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (2, 120, original_schedule)
        state.sleep(30)
        state.broker.recover_grant(1001)

    assert state.record().entry_time_restore is None and state.record().saved is None
    cap = 0 if outcome in ("disable", "interrupted disable") else original_cap
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (0, cap, original_schedule)
    expected_timer = (state.epoch, 30) if retains_timer or expires_during_recovery else (0, 0)
    assert state.accounts.extension == (scheduled or expected_timer)


@pytest.mark.parametrize("outcome", ("success", "clear interrupted", "external policy", "reused bridge values"))
def test_revoke_of_a_provisional_handoff_restores_only_owned_time_settings(redemption, sddm_hooks, monkeypatch, outcome):
    state = redemption
    sddm_hooks.touch()
    seed_record(state.store, saved=SavedBalance(300, 120))
    original_schedule = (300, 60_000)
    state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = 0, 480, original_schedule
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_verify_entry_redemption", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    assert state.record().intent.awaiting_handoff
    assert (state.accounts.limit_type, state.accounts.daily_limit) == (2, 120)
    assert state.record().intent.time_state.owned == TimeSettingOwnership((2,), (120,))
    expected = (0, 480, original_schedule)
    if outcome == "external policy":
        expected = (3, 900, (600, 62_000))
        state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = expected
    elif outcome == "reused bridge values":
        state.accounts.limit_type, state.accounts.daily_schedule = 1, (0, 86_400)
        expected = (1, 480, (0, 86_400))

    if outcome == "clear interrupted":
        write_extension = state.accounts.set_extension

        def after_clear(uid, live, **bounds):
            write_extension(uid, live, **bounds)
            assert state.record().saved is None and state.record().entry_time_restore is not None
            raise SystemExit

        with monkeypatch.context() as revoke:
            revoke.setattr(state.accounts, "set_extension", after_clear)
            with pytest.raises(SystemExit):
                state.broker.revoke_one_time_grant(0, 1001)
    else:
        state.broker.revoke_one_time_grant(0, 1001)

    state.restart()
    state.broker.recover_grants_at_startup()
    final = state.record()
    assert final.saved is None and final.intent is None and final.entry_time_restore is None and final.bridge_repair is None
    assert state.accounts.extension == (0, 0)
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == expected


@pytest.mark.parametrize("writer", ("broker", "independent disable", "independent reuse after snapshot",
                                    "independent reuse during bridge", "independent reuse after verified clear"))
def test_withdrawal_recovers_only_its_final_limit_type_write(parked_entry_repair, monkeypatch, writer):
    state = parked_entry_repair
    # Management snapshots this independent native policy before opening its bridge.
    original_schedule = (300, 60_000)
    after_filter = writer == "independent reuse after verified clear"
    snapshot_type = 2 if writer == "independent reuse during bridge" or after_filter else 3
    state.accounts.limit_type, state.accounts.daily_schedule = snapshot_type, original_schedule
    external_type = {"independent disable": 0, "independent reuse after snapshot": 2,
                     "independent reuse during bridge": 2, "independent reuse after verified clear": 2}.get(writer)
    set_limit_type = state.accounts.set_limit_type
    set_filter = state.accounts.set_filter
    saw_final_write = False

    def stop_at_disable(uid, value, **guards):
        nonlocal saw_final_write
        if value != 0 or saw_final_write:
            return set_limit_type(uid, value, **guards)
        saw_final_write = True
        record = state.record()
        assert record.bridge_repair.time_state.owned.limit_type == (1, 0)
        assert record.entry_time_restore is None
        if after_filter:
            return set_limit_type(uid, value, **guards)
        if external_type is not None:
            state.accounts.limit_type = external_type
            return set_limit_type(uid, value, **guards)
        assert set_limit_type(uid, value, **guards)
        raise SystemExit

    def replace_after_clear(uid, value, **guards):
        result = set_filter(uid, value, **guards)
        if after_filter and state.accounts.limit_type == 0 and state.record().bridge_repair is not None:
            assert state.record().bridge_repair.time_state.owned.limit_type == (0,)
            state.accounts.limit_type = 2
        return result

    with monkeypatch.context() as interrupt:
        interrupt.setattr(state.accounts, "set_limit_type", stop_at_disable)
        if after_filter:
            interrupt.setattr(state.accounts, "set_filter", replace_after_clear)
        with pytest.raises(BackendFailure if external_type is not None else SystemExit):
            state.broker.set_parent_control(0, 1001, False, 2)
    assert saw_final_write and state.preferences.load(1001)["parent_control_enabled"]
    state.restart()
    state.broker.recover_grants_at_startup()

    assert state.record().entry_time_restore is None and state.record().bridge_repair is None
    assert state.record().saved is None and state.accounts.extension == (0, 0)
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        3 if external_type is None else external_type, 480, original_schedule,
    )


@pytest.mark.parametrize("expiry", ("already expired", "during filter recovery", "during settlement", "after settlement",
                                    "future issuance", "late future issuance", "late future issuance with independent schedule"))
def test_sddm_rollback_restores_disabled_limits_when_a_foreign_timer_expires(redemption, sddm_hooks, monkeypatch, expiry):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    original_schedule = (300, 60_000)
    schedule_replaced = expiry.endswith("independent schedule")
    expected_schedule = (600, 62_000) if schedule_replaced else original_schedule
    state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = 0, 480, original_schedule
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_write_redeem_extension", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    future_timer = "future issuance" in expiry
    late_timer = expiry.startswith("late future issuance")
    issued = state.epoch - 20 if expiry == "already expired" else state.epoch + int(future_timer)
    timer = issued, 15
    state.accounts.extension = (0, 0) if late_timer else timer
    set_filter = state.accounts.set_filter
    atomic_write = grant_store._atomic_write

    def expire_after_policy(uid, value, **guards):
        result = set_filter(uid, value, **guards)
        state.sleep(15)
        return result

    def schedule_after_policy(uid, value, **guards):
        result = set_filter(uid, value, **guards)
        assert state.accounts.limit_type == 0
        state.accounts.extension = timer
        if schedule_replaced:
            state.accounts.daily_schedule = expected_schedule
        return result

    def expire_before_replace(path, value, stat, *, before_replace=None):
        if value["intent"] is None:
            def expire_and_verify():
                state.sleep(15)
                before_replace()

            return atomic_write(path, value, stat, before_replace=expire_and_verify)
        return atomic_write(path, value, stat, before_replace=before_replace)

    with monkeypatch.context() as recovery:
        if expiry == "during filter recovery":
            recovery.setattr(state.accounts, "set_filter", expire_after_policy)
        elif expiry == "during settlement":
            recovery.setattr(grant_store, "_atomic_write", expire_before_replace)
        elif late_timer:
            recovery.setattr(state.accounts, "set_filter", schedule_after_policy)
        state.restart()
        state.broker.recover_grants_at_startup()
    if expiry == "during settlement":
        assert state.elapsed() == 15 and state.record().intent.awaiting_handoff
        state.restart()
        state.broker.recover_grants_at_startup()
    elif expiry == "after settlement":
        assert state.record().entry_time_restore is not None and state.record().deadline == timer
        assert state.accounts.limit_type == 2 and state.accounts.daily_limit == 120
        state.sleep(15)
        state.restart()
        state.broker.recover_grants_at_startup()
    elif future_timer:
        cap = 480 if late_timer else 120
        assert state.record().entry_time_restore is not None and state.record().deadline == timer
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
            0 if schedule_replaced else 1, cap, expected_schedule if schedule_replaced else (0, 86_400),
        )
        assert state.broker.apply_soft_app_ends() == 1
        used = ((state.epoch - 120, state.epoch),)
        state.usage.query_usage.return_value = used

        def check_status(running):
            def unexpected_recovery(_uid):
                pytest.fail("the scheduled timer is already tracked")

            for request in (0, 300):
                status = state.broker.get_time_status(session.uid, session.uid, request, schedule_recovery=unexpected_recovery)
                grant = state.broker.get_grant_status(session.uid, session.uid, request, schedule_recovery=unexpected_recovery)
                assert status.daily_allowance_remaining_seconds == grant.daily_remaining_seconds == 0
                assert status.one_time_grant_remaining_seconds == grant.running_remaining_seconds == running
                assert status.calculated_active_extension_seconds == (saved.seconds + request if request else running)
                assert grant.estimate_seconds == (saved.seconds + request if request else 0)
                assert (grant.grant_remaining_seconds, grant.total_seconds) == (saved.seconds + running,) * 2
                assert grant.saved_seconds == saved.seconds and grant.running_beyond_daily_seconds == 0
                assert grant.running_mode == ("deadline" if running else "none")
                assert grant.running_end_epoch_seconds == (sum(timer) if running else 0)
                client = ClientGrantStatus(*(getattr(grant, field) for field in ClientGrantStatus._fields))
                assert client.at(grant.evaluated_at_epoch_seconds) == client
                displayed = client.at(grant.evaluated_at_epoch_seconds + 1)
                assert displayed.grant_remaining_seconds == saved.seconds + max(0, running - 1)
                assert displayed.soft_app_seconds == (0 if running else saved.soft_app_seconds)
                assert state.record().deadline == timer

        def enter():
            return state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

        check_status(0)
        assert not enter()
        if not schedule_replaced:
            with mock.patch.object(state.usage, "query_usage", side_effect=((), used)) as usage:
                assert not enter()
                assert usage.call_count == 2
        assert state.record().saved == saved

        state.sleep(1)
        remaining = 15
        if schedule_replaced:
            with state.broker._request_lock:
                retry = state.broker.apply_soft_app_ends()
            assert 0 < retry <= 1 and state.accounts.limit_type == 0
            state.sleep(retry)
            remaining -= retry
        assert state.broker.apply_soft_app_ends() == remaining
        assert state.accounts.limit_type == 2 and state.accounts.extension == timer
        check_status(remaining)
        assert enter()
        assert state.record().saved == saved
        state.restart()
        state.broker.recover_grants_at_startup()
        assert state.record().deadline == state.accounts.extension == timer
        assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (2, cap, expected_schedule)
        state.sleep(remaining)
        state.broker.apply_soft_app_ends()

    final = state.record()
    assert final.intent is None and final.entry_time_restore is None and final.deadline is None
    assert final.saved == saved and state.accounts.extension == timer
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (0, 480, expected_schedule)


def test_sddm_rollback_leaves_an_external_filter_changed_during_the_native_write(redemption, sddm_hooks, monkeypatch):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_verify_entry_redemption", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    applied_filter = state.accounts.filter
    foreign = False, ("/usr/bin/foreign",)
    set_filter = state.accounts.set_filter

    def replace_during_lookup(uid, value, *, expected=None):
        assert expected == applied_filter
        state.accounts.filter = foreign
        return set_filter(uid, value, expected=expected)

    monkeypatch.setattr(state.accounts, "set_filter", replace_during_lookup)
    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.accounts.filter == foreign and state.accounts.extension == (0, 0)
    assert state.record().intent is None and state.record().saved == saved


@pytest.mark.parametrize("phase", ("app confirmation", "native send", "native readback"))
def test_sddm_entry_preserves_an_independent_native_disable(redemption, sddm_hooks, monkeypatch, phase):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    write_extension = state.accounts.set_extension
    destination = (state.epoch, 420)

    def confirm(*_args):
        if phase == "app confirmation":
            state.accounts.limit_type = 0

    def publish(uid, grant, **kwargs):
        if grant == destination and phase == "native send":
            state.accounts.limit_type = 0
        write_extension(uid, grant, **kwargs)
        if grant == destination and phase == "native readback":
            state.accounts.limit_type = 0

    monkeypatch.setattr(state.accounts, "confirm_blocked", confirm)
    monkeypatch.setattr(state.accounts, "set_extension", publish)
    with pytest.raises(AccessDenied, match="native limits were disabled"):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)

    assert state.accounts.limit_type == 0 and state.accounts.extension == (0, 0)
    assert state.record().intent is None and state.record().saved == saved
    writes = [event[2] for event in state.accounts.events if event[0] == "set_extension"]
    assert writes == ([destination, (0, 0)] if phase == "native readback" else [])


def test_sddm_recovery_restores_disabled_limits_after_the_native_timer_can_be_read(redemption, sddm_hooks):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 120)
    seed_record(state.store, saved=saved)
    original_schedule = (300, 60_000)
    state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule = 0, 480, original_schedule
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    with (mock.patch.object(state.broker, "_write_redeem_extension", side_effect=SystemExit),
          pytest.raises(SystemExit)):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic)
    assert state.accounts.limit_type == 1

    state.restart()
    with mock.patch.object(state.accounts, "get_extension", side_effect=OSError("timer unavailable")):
        state.broker.recover_grants_at_startup()
    assert state.record().intent.time_state.owned.limit_type == (2,)
    assert (state.accounts.limit_type, state.accounts.daily_schedule) == (2, original_schedule)

    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.record().intent is None and state.record().saved == saved
    assert state.accounts.extension == (0, 0)
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (0, 480, original_schedule)


@pytest.mark.parametrize("outcome", ("soft time ends", "grant ends", "filter fails when grant ends", "all time ends",
                                     "clock rolls back before issuance",
                                     "soft time ends during decision write", "withdrawn after failed filter",
                                     "withdrawn after failed native update"))
def test_sddm_return_rechecks_time_after_the_final_usage_read(redemption, sddm_hooks, monkeypatch, outcome):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 30)
    seed_record(state.store, saved=saved)
    state.accounts.filter = (False, STRICT)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    clock_rollback = outcome == "clock rolls back before issuance"
    exhausted = outcome == "all time ends" or clock_rollback
    withdraw = outcome.startswith("withdrawn")
    property_written = outcome == "withdrawn after failed native update"
    filter_fails = outcome == "filter fails when grant ends" or withdraw
    during_write = outcome == "soft time ends during decision write"
    elapsed = 30 if outcome.startswith("soft time ends") else 420

    def read_usage(_uid, **_bounds):
        if not during_write and state.accounts.extension == (state.epoch, 420) and not state.elapsed():
            assert state.accounts.filter == (False, ("org.example.Game",))
            state.sleep(1 if clock_rollback else elapsed)
            if clock_rollback:
                monkeypatch.setattr(state.broker, "_now", lambda: state.clock() - timedelta(seconds=2))
        if exhausted and state.elapsed():
            usage_end = state.epoch - 1 if clock_rollback else state.epoch
            return ((usage_end - 120, usage_end),)
        return ()

    state.usage.query_usage.side_effect = read_usage
    original_set_filter = state.accounts.set_filter
    original_terminate = state.running_apps.terminate
    withdrawn = False
    enforced_filter = state.accounts.filter

    def set_filter(uid, value, **guards):
        nonlocal enforced_filter
        if filter_fails and value == (False, STRICT) and state.elapsed() and not withdrawn:
            if property_written:
                original_set_filter(uid, value, **guards)
            raise ExecutionPolicyError("filter could not be installed")
        written = original_set_filter(uid, value, **guards)
        if written is not False:
            enforced_filter = value
        return written

    def terminate(*args):
        nonlocal withdrawn
        result = original_terminate(*args)
        withdrawn = withdraw
        return result

    def check_attempt():
        if withdrawn:
            raise AccessDenied("the sign-in attempt ended")

    monkeypatch.setattr(state.accounts, "set_filter", set_filter)
    monkeypatch.setattr(state.running_apps, "terminate", terminate)
    if during_write:
        verify = state.broker._verify_entry_redemption
        fsync = data_migration.os.fsync

        def sync_file(fd):
            fsync(fd)
            if not state.elapsed():
                state.sleep(elapsed)

        def sync_at_decision(*args, **kwargs):
            result = verify(*args, **kwargs)
            monkeypatch.setattr(data_migration.os, "fsync", sync_file)
            return result

        monkeypatch.setattr(state.broker, "_verify_entry_redemption", sync_at_decision)
    args = (0, session.uid, session.service, session.session_id, session.started_monotonic)
    if withdraw:
        with pytest.raises(AccessDenied, match="sign-in attempt ended"):
            state.broker.enter_desktop(*args, check_attempt=check_attempt)
        final = state.record()
        assert final.intent is None and final.saved == saved
        assert state.accounts.extension == (0, 0)
        assert state.accounts.filter == enforced_filter == (False, STRICT)
        assert state.running_apps.calls[-1] == ("terminate", session.uid, STRICT, ())
        return
    entered = state.broker.enter_desktop(*args, check_attempt=check_attempt)
    assert entered == (not exhausted)
    final = state.record()
    assert final.intent is None
    assert state.accounts.filter == (False, ("org.example.Game",) if filter_fails else STRICT)
    if exhausted:
        assert final.saved == saved and state.accounts.extension == (0, 0)
    else:
        assert final.saved is None and state.accounts.extension == (state.epoch, 420)
        assert state.running_apps.calls[-1] == ("terminate", session.uid, STRICT, ())
        if filter_fails:
            assert final.entry_app_retry == (state.epoch, 420)
        else:
            # The end has already been enforced during entry, including when
            # it fell on the grant's own end. The next pass must not relock.
            state.broker.apply_soft_app_ends()
            state.sessions.lock.assert_not_called()
            assert [call[0] for call in state.running_apps.calls].count("terminate") == 1


@pytest.mark.parametrize("fault", ("before replacement", "synced on retry", "settled survivor", "pending survivor",
                                   "notification after commit"))
def test_sddm_return_reports_the_atomic_grant_decision(redemption, sddm_hooks, monkeypatch, fault):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 60)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    ready_to_commit = False
    failed_syncs = 0
    predecision = None
    journal = state.store.directory / f"{session.uid}.json"
    verify = state.broker._verify_entry_redemption
    replace_file = data_migration.os.replace
    sync_directory = data_migration._fsync_directory

    def confirm_handoff(*args, **kwargs):
        nonlocal predecision, ready_to_commit
        result = verify(*args, **kwargs)
        predecision = journal.read_bytes()
        ready_to_commit = True
        return result

    def replace_result(*args):
        nonlocal ready_to_commit
        if ready_to_commit and fault == "before replacement":
            ready_to_commit = False
            raise OSError("the admission decision was not stored")
        return replace_file(*args)

    def sync_result(*args):
        nonlocal failed_syncs
        if ready_to_commit and (fault in ("settled survivor", "pending survivor") or
                                (fault == "synced on retry" and failed_syncs == 0)):
            failed_syncs += 1
            raise OSError("the admission decision could not be synced")
        sync_directory(*args)

    monkeypatch.setattr(state.broker, "_verify_entry_redemption", confirm_handoff)
    monkeypatch.setattr(data_migration.os, "replace", replace_result)
    monkeypatch.setattr(data_migration, "_fsync_directory", sync_result)
    monkeypatch.setattr(grant_store, "_fsync_directory", sync_result)
    if fault == "notification after commit":
        monkeypatch.setattr(state.broker, "_on_soft_app_end", mock.Mock(side_effect=OSError("wake failed")))
    args = (0, session.uid, session.service, session.session_id, session.started_monotonic)
    if fault == "before replacement":
        with pytest.raises(RecoveryPending):
            state.broker.enter_desktop(*args)
        expected_saved, expected_grant = saved, (0, 0)
    else:
        assert state.broker.enter_desktop(*args)
        assert state.record().saved is None and state.accounts.extension == (state.epoch, 420)
        expected_saved, expected_grant = None, (state.epoch, 420)
    assert failed_syncs == (2 if fault in ("settled survivor", "pending survivor") else int(fault == "synced on retry"))
    ready_to_commit = False
    if fault == "pending survivor":
        # Model the last synced directory entry surviving power loss despite
        # the visible replacement. The native timer can survive separately.
        journal.write_bytes(predecision)
        expected_saved, expected_grant = saved, (0, 0)

    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.record().intent is None and state.record().saved == expected_saved
    assert state.accounts.extension == expected_grant


@pytest.mark.parametrize(("retained", "while_reading_limits"), ((False, False), (True, False), (True, True)))
def test_sddm_attempt_ending_during_the_final_write_keeps_saved_time(redemption, sddm_hooks, monkeypatch, retained,
                                                                    while_reading_limits):
    state = redemption
    sddm_hooks.touch()
    saved = SavedBalance(300, 60)
    seed_record(state.store, saved=saved)
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session if retained else None
    final_write = False
    withdrawn = False
    verify = state.broker._verify_entry_redemption
    fsync = data_migration.os.fsync
    read_limit_type = state.accounts.get_limit_type

    def ready_to_commit(*args, **kwargs):
        nonlocal final_write
        result = verify(*args, **kwargs)
        final_write = True
        return result

    def sync_file(fd):
        nonlocal withdrawn
        fsync(fd)
        if final_write and not while_reading_limits:
            withdrawn = True

    def read_limits(uid):
        nonlocal withdrawn
        limit_type = read_limit_type(uid)
        if final_write and while_reading_limits:
            withdrawn = True
        return limit_type

    def check_attempt():
        if withdrawn:
            raise AccessDenied("the sign-in attempt ended")

    monkeypatch.setattr(state.broker, "_verify_entry_redemption", ready_to_commit)
    monkeypatch.setattr(data_migration.os, "fsync", sync_file)
    monkeypatch.setattr(state.accounts, "get_limit_type", read_limits)
    identity = (session.session_id, session.started_monotonic) if retained else ("", 0)
    with pytest.raises(AccessDenied, match="sign-in attempt ended"):
        state.broker.enter_desktop(0, session.uid, session.service, *identity, check_attempt=check_attempt)
    assert withdrawn
    assert state.record().intent is None and state.record().saved == saved
    assert state.accounts.extension == (0, 0)


@pytest.mark.parametrize("using_saved_time", (False, True))
@pytest.mark.parametrize("change", ("withdrawn attempt", "replacement timer"))
def test_sddm_revalidates_admission_after_failed_app_confirmation(redemption, sddm_hooks, monkeypatch,
                                                                 using_saved_time, change):
    state = redemption
    sddm_hooks.touch()
    if using_saved_time:
        seed_record(state.store, saved=SavedBalance(300))
    else:
        state.accounts.extension = (state.epoch - 60, 120)
        seed_record(state.store, fixed=FixedGrant(state.accounts.extension, state.epoch - 1, credit_seconds=60))
    source = state.accounts.extension
    replacement_timer = (state.epoch + 1, 900)
    state.accounts.filter = (False, ("org.example.Game",))
    session = replace(state.child, service="sddm", desktop="KDE", active=False, locked=True, state="online")
    state.sessions.resolve.return_value = session
    withdrawn = False
    filter_check_failed = False
    get_filter = state.accounts.get_filter

    def confirm(*_args):
        nonlocal withdrawn
        withdrawn = True

    def read_filter(uid):
        nonlocal filter_check_failed
        if withdrawn and not filter_check_failed:
            filter_check_failed = True
            if change == "replacement timer":
                state.accounts.extension = replacement_timer
            raise ExecutionPolicyError("filter could not be verified")
        return get_filter(uid)

    def check_attempt():
        if withdrawn and change == "withdrawn attempt":
            raise AccessDenied("the sign-in attempt ended")

    monkeypatch.setattr(state.accounts, "confirm_blocked", confirm)
    monkeypatch.setattr(state.accounts, "get_filter", read_filter)
    expected_error = AccessDenied if change == "withdrawn attempt" else BackendFailure if using_saved_time else Stale
    with pytest.raises(expected_error):
        state.broker.enter_desktop(0, session.uid, session.service, session.session_id, session.started_monotonic,
                                   check_attempt=check_attempt)
    assert withdrawn and filter_check_failed
    assert not any(call[0] == "terminate" for call in state.running_apps.calls)
    assert state.accounts.extension == (replacement_timer if change == "replacement timer" else source)
    assert state.record().saved == (SavedBalance(300) if using_saved_time else None)


@pytest.mark.parametrize("step", ("authentication", "entry"))
@pytest.mark.parametrize("problem", ("corrupt record", "unfinished transfer", "unfinished start"))
def test_signing_in_waits_for_recovery_and_refuses_if_it_fails(redemption, step, problem):
    state = redemption
    enter = state.broker.enter_desktop if step == "entry" else state.broker.recover_child_extension
    saved = SavedBalance(300, 300)
    if problem == "corrupt record":
        seed_record(state.store, saved=saved)
        path, = state.store.directory.iterdir()
        path.write_bytes(b"corrupt")
        with pytest.raises(BackendFailure):
            enter(0, 1001)
        assert path.read_bytes() == b"corrupt"
        return
    if problem == "unfinished transfer":
        source = (state.epoch - 60, 660)
        shortened = (source[0], 62)
        state.accounts.extension = shortened
        seed_record(state.store, fixed=FixedGrant(source, sum(source)), intent=PauseIntent(source, shortened, saved))
    else:
        seed_record(state.store, saved=saved, intent=RedeemIntent((0, 0), (state.epoch, 420), state.epoch + 300,
                                                                  True, fixed_credit_seconds=300))
    with mock.patch.object(state.accounts, "get_extension", side_effect=OSError):
        with pytest.raises((RecoveryPending, BackendFailure)):
            enter(0, 1001)
    assert state.record().intent is not None
    assert enter(0, 1001)
    record = state.record()
    assert record.intent is None
    if step == "entry":
        assert record.saved is None and running_mode(
            record, state.accounts.extension, remaining_seconds(
                state.accounts.extension, int(state.clock().timestamp()))) == "fixed"


@pytest.mark.parametrize("legacy", (False, True))
def test_saved_time_recovers_before_start_when_a_native_deadline_conflicts(redemption, legacy):
    state = redemption
    source = (state.epoch - 10, 210)
    state.accounts.extension = source
    before = seed_record(state.store, saved=SavedBalance(300, 300), legacy_saved=legacy)
    queued = []
    with pytest.raises(RecoveryPending):
        state.broker.get_grant_status(1001, 1001, schedule_recovery=queued.append)
    assert queued == [1001]

    state.broker.recover_grant(queued.pop())
    if legacy:
        assert state.record() == before and state.accounts.extension == source
        with pytest.raises(RecoveryPending):
            state.use(before.revision)
        state.sleep(200)
        state.broker.recover_grant(1001)
    else:
        assert state.accounts.extension == (0, 0)
    after = state.record()
    assert after.saved == before.saved and not after.legacy_saved
    if legacy:
        with pytest.raises(Stale):
            state.use(before.revision)
    state.use(after.revision)

    destination = (state.epoch + (200 if legacy else 0), 420)
    assert state.accounts.extension == destination
    assert state.record().fixed == FixedGrant(destination, destination[0] + 300, credit_seconds=300)
    assert state.record().saved is None


@pytest.mark.parametrize("action", ("use saved time", "immediate approval"))
def test_foreign_native_grant_before_publication_leaves_paused_credit_unspent(
        redemption, monkeypatch, action):
    state = redemption
    state.usage.query_usage_as.return_value = ()
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    foreign = (state.epoch, 60)
    write = state.store.write
    reserved = False

    def introduce_foreign_grant(record):
        nonlocal reserved
        published = write(record)
        if isinstance(published.intent, RedeemIntent) and not reserved:
            reserved = True
            state.accounts.extension = foreign
        return published

    with monkeypatch.context() as faults:
        faults.setattr(state.store, "write", introduce_foreign_grant)
        with pytest.raises((Stale, RecoveryPending, BackendFailure)):
            if action == "use saved time":
                state.use(before.revision)
            else:
                submit_request(state.broker, "child", duration=300, allow_soft=True)

    assert reserved
    assert state.record().saved == before.saved
    state.broker.recover_grant(1001)
    assert state.accounts.extension == (0, 0)
    assert all(event[2] == (0, 0) for event in state.accounts.events if event[0] == "set_extension")
    status = state.broker.get_grant_status(1001, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert status.running_mode == "none" and status.saved_seconds == before.saved.seconds
    assert state.record().intent is None


def test_use_saved_time_starts_full_saved_balance_with_full_daily_allowance(redemption):
    state = redemption
    state.preferences.values[1001]["daily_time_limit_minutes"] = MAX_DAILY_LIMIT_MINUTES
    state.accounts.daily_limit = MAX_DAILY_LIMIT_MINUTES * 60
    saved = SavedBalance(MAX_SAVED_SECONDS, MAX_SAVED_SECONDS)
    before = seed_record(state.store, saved=saved)

    state.use(before.revision)

    assert state.accounts.extension == (state.epoch, MAX_DAILY_LIMIT_MINUTES * 60 + saved.seconds)
    assert state.record().fixed == FixedGrant(state.accounts.extension, state.epoch + saved.seconds,
                                              credit_seconds=saved.seconds)
    assert state.record().saved is None


def test_use_saved_time_waits_for_a_revived_paused_tail_to_end(redemption):
    state = redemption
    source = (state.epoch - 60, 60 + TRANSFER_MARGIN_SECONDS)
    state.accounts.extension = source
    state.preferences.values[1001]["daily_time_limit_minutes"] = 0
    state.accounts.daily_limit = 0
    saved = SavedBalance(300, 300)
    before = seed_record(state.store, fixed=FixedGrant(source, sum(source), ended_by_pause=True),
                         saved=saved)
    scheduled = []

    with pytest.raises(RecoveryPending):
        state.broker.get_grant_status(1001, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001]
    assert state.record() == before

    state.sleep(TRANSFER_MARGIN_SECONDS)
    state.broker.recover_grant(scheduled.pop())
    assert state.record().saved == saved
    state.use(state.record().revision)

    assert state.accounts.extension == (state.epoch + TRANSFER_MARGIN_SECONDS, saved.seconds)
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert state.record().fixed == FixedGrant(state.accounts.extension, sum(state.accounts.extension),
                                              credit_seconds=saved.seconds)


@pytest.mark.parametrize(("refusal", "error"), [
    ("stale revision", Stale), ("zero saved", Stale),
    ("missing usage", BackendFailure), ("preflight fails", BackendFailure),
    ("snapshot fails", BackendFailure), ("caller left", AccessDenied),
])
def test_use_saved_time_pre_intent_refusals_preserve_time_and_apps(redemption, refusal, error):
    state = redemption
    saved = None if refusal == "zero saved" else SavedBalance(300)
    before = seed_record(state.store, saved=saved)
    original_filter = state.accounts.filter
    if refusal == "missing usage":
        state.usage.query_usage.side_effect = OSError("usage unavailable")
    elif refusal == "caller left":
        def depart(*_args, **_kwargs):
            state.sessions.resolve.return_value = replace(state.child, active=False)
            return ()

        state.usage.query_usage.side_effect = depart
    source = state.accounts.extension
    revision = before.revision - 1 if refusal == "stale revision" else before.revision

    with mock.patch.object(state.running_apps, "preflight", wraps=state.running_apps.preflight,
                           side_effect=OSError("preflight") if refusal == "preflight fails" else None), \
            mock.patch.object(state.accounts, "get_filter", wraps=state.accounts.get_filter,
                              side_effect=OSError("snapshot") if refusal == "snapshot fails" else None):
        with pytest.raises(error):
            state.use(revision)

    assert state.record() == before
    assert (state.accounts.extension, state.accounts.filter) == (source, original_filter)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)
    state.sessions.lock.assert_not_called()
    if refusal in {"stale revision", "zero saved"}:
        state.usage.query_usage.assert_not_called()


@pytest.mark.parametrize("limit_type", (0, 2))
def test_use_saved_time_refuses_to_publish_before_intent_is_durable(redemption, monkeypatch, limit_type):
    state = redemption
    state.accounts.limit_type = limit_type
    state.accounts.daily_limit = 120 if limit_type else 480
    before = seed_record(state.store, saved=SavedBalance(300, 300))

    def fail_directory_sync(_path):
        raise OSError("the intent replacement was visible but durability was unconfirmed")

    with monkeypatch.context() as patches:
        patches.setattr(data_migration, "_fsync_directory", fail_directory_sync)
        with pytest.raises(RecoveryPending):
            state.use(before.revision)

    assert state.record().intent.destination == (state.epoch, 420)
    assert state.record().saved == before.saved
    assert state.accounts.extension == (0, 0)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)

    # Seeing the renamed file on a later call still does not confirm durability.
    pending = state.record()
    with monkeypatch.context() as patches:
        patches.setattr(data_migration, "_fsync_directory", fail_directory_sync)
        with pytest.raises(RecoveryPending):
            state.use(pending.revision)
    assert state.accounts.extension == (0, 0)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)

    with pytest.raises(Stale):
        state.use(state.record().revision)
    assert state.accounts.extension == (state.epoch, 420)
    assert (state.accounts.limit_type, state.accounts.daily_limit) == (2, 120)
    assert state.record().saved is None and state.record().intent is None


@pytest.mark.parametrize("outcome", (
    "failed write", "native refusal", "native refusal during outage", "late write", "unreadable verify", "repeated read failure",
    "late with disabled limits", "external replacement", "late approved write", "late new approval",
))
def test_starting_saved_credit_resolves_uncertainty_from_the_live_tuple(redemption, outcome):
    state = redemption
    source = (state.epoch - 100, 90)
    approved_request = outcome in {"late approved write", "late new approval"}
    saved = None if outcome == "late new approval" else SavedBalance(300, 300)
    credit = 600 if outcome == "late approved write" else 300
    destination = (state.epoch, 120 + credit)
    replacement = (state.epoch + 1, 250)
    state.usage.query_usage_as.return_value = ()
    if outcome == "late with disabled limits":
        source = (0, 0)
        state.accounts.limit_type = 0
    state.accounts.extension = source
    # An external replacement matching an old fixed marker must still be a deadline.
    retired = FixedGrant(replacement, sum(replacement), ended_by_pause=True, credit_seconds=0)
    before = seed_record(state.store, fixed=retired, saved=saved)
    read = state.accounts.get_extension
    write = state.accounts.set_extension
    lookup_user = state.accounts.get_user
    attempted = []
    reads_lost = 0
    source_reads_remaining = 3 if approved_request else 0
    late = False
    account_outage = False

    def get_user(uid):
        if account_outage and uid == 1001:
            raise OSError("the account service remains unavailable")
        return lookup_user(uid)

    def set_extension(uid, value):
        nonlocal reads_lost, late, account_outage
        if value != destination:
            assert state.accounts.extension != replacement
            return write(uid, value)
        attempted.append(value)
        if len(attempted) > 1:
            return write(uid, value)
        if outcome in {"native refusal", "native refusal during outage"}:
            account_outage = outcome == "native refusal during outage"
            raise NativeGrantRefused("the native service refused the grant write")
        if outcome == "failed write":
            raise OSError("write failed before the service changed the tuple")
        if approved_request or outcome in {"late write", "late with disabled limits"}:
            late = True
            if outcome == "late with disabled limits":
                reads_lost = 2
            raise TimeoutError("the dispatched write may finish later")
        if outcome in {"unreadable verify", "repeated read failure"}:
            write(uid, value)
            reads_lost = 2 if outcome == "repeated read failure" else 1
            return
        state.accounts.extension = replacement
        raise TimeoutError("another writer replaced the grant")

    def read_extension(uid):
        nonlocal reads_lost, late, source_reads_remaining
        if reads_lost:
            reads_lost -= 1
            raise TimeoutError("read-back unavailable")
        if late:
            if source_reads_remaining:
                source_reads_remaining -= 1
                return read(uid)
            late = False
            state.accounts.extension = destination
        return read(uid)

    with (mock.patch.object(state.accounts, "set_extension", side_effect=set_extension),
          mock.patch.object(state.accounts, "get_extension", side_effect=read_extension),
          mock.patch.object(state.accounts, "get_user", side_effect=get_user),
          mock.patch.object(state.accounts, "bind_grant_mutations",
                            wraps=state.accounts.bind_grant_mutations) as binding):
        if outcome == "native refusal during outage":
            with pytest.raises(RollbackFailure):
                state.use(before.revision)
        elif outcome in {"external replacement", "native refusal"}:
            with pytest.raises(BackendFailure):
                state.use(before.revision)
        elif approved_request:
            try:
                submit_request(state.broker, "child", duration=300, allow_soft=True)
            except RecoveryPending:
                assert state.record().saved == before.saved
                assert state.record().intent.destination == destination
                state.sleep(7)
                recover_redemption(state)
        else:
            state.use(before.revision)

    result = state.record()
    if outcome in {"native refusal", "native refusal during outage"}:
        binding.assert_any_call(1001, "child", publication_deadline=sum(destination))
        assert attempted == [destination]
        assert state.accounts.extension == source
        state.sleep(421)
        if outcome == "native refusal during outage":
            assert result.intent.restore_source and not result.intent.publication_started
            state.restart()
            result = recover_redemption(state)
            assert state.accounts.extension == source
        assert replace(result, revision=before.revision) == before
        state.use(result.revision)
        assert state.accounts.extension == (state.epoch + 421, 420)
        assert state.record().fixed.credit_seconds == before.saved.seconds
        assert state.record().saved is None
        return
    assert result.saved is None and result.intent is None
    if outcome == "external replacement":
        assert state.accounts.extension == replacement
        assert running_mode(result, replacement, 250) == "deadline"
        assert attempted == [destination]
        assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    else:
        assert state.accounts.extension == destination
        # Soft-app time covers the saved soft-app seconds and any approved minutes.
        assert result.fixed == FixedGrant(destination, state.epoch + credit, credit_seconds=credit)
        if approved_request:
            assert set(attempted) == {destination}
        else:
            assert attempted == [destination] * (2 if outcome == "failed write" else 1)
        assert state.accounts.filter == (False, ("org.example.Game",))
    if outcome == "late with disabled limits":
        assert not any(event == ("set_limit_type", 1001, 0) for event in state.accounts.events)
        assert (state.accounts.limit_type, state.accounts.daily_limit) == (2, 120)


def recover_redemption(state):
    with state.broker._request_lock:
        return state.broker._recover_redeem_intent(state.record())


def test_deferred_approval_resolves_an_interrupted_redemption_before_prompting(redemption):
    state = redemption
    state.authorizer.resolve_session = state.sessions.resolve
    before = seed_record(state.store, saved=SavedBalance(SAVED.seconds, 300))
    with mock.patch.object(state.accounts, "set_extension", side_effect=SystemExit):
        with pytest.raises(SystemExit):
            state.use(before.revision)
    pending = state.record()
    assert (pending.intent.destination, pending.intent.soft_app_end) == ((state.epoch, 1020), state.epoch + 300)
    state.sleep(30)
    state.restart()

    # A retry after a lost reply still carries the last revision the client saw.
    for revision in (before.revision, pending.revision):
        with pytest.raises(Stale):
            state.broker.request_deferred_access(1001, ":1.42", 1001, 1003, 300, False, revision)

    committed = state.record()
    assert committed.saved is None and committed.intent is None
    # Recovery keeps the soft-app end time the interrupted start chose.
    assert committed.fixed.soft_app_end == state.epoch + 300
    assert state.accounts.extension == pending.intent.destination
    assert state.authorizer.calls == []
    assert state.accounts.events.count(("set_extension", 1001, pending.intent.destination)) == 1


@pytest.mark.parametrize(("operation", "open_bridge"), (
    ("revoke", False), ("toggle", False), ("revoke", True),
))
def test_failed_withdrawal_cannot_replay_a_pending_redemption(redemption, monkeypatch, operation, open_bridge):
    state = redemption
    source, destination = (state.epoch - 10, 310), (state.epoch, 1200)
    state.accounts.extension = source
    native = None
    if open_bridge:
        native = RedeemTimeState(2, 0, (60, 3600))
        state.accounts.limit_type = 1
        state.accounts.daily_schedule = (0, 86400)
    pending = seed_record(state.store, saved=SAVED,
                          intent=RedeemIntent(source, destination, 0, True, time_state=native))
    queued = []
    with pytest.raises(RecoveryPending):
        state.broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                                   schedule_recovery=queued.append)
    assert queued == [1001]
    write_extension = state.accounts.set_extension

    def fail_live_clear(uid, value):
        cleared = state.record()
        assert cleared == GrantRecord(uid, "child", cleared.revision)
        assert cleared.revision > pending.revision
        if value == (0, 0):
            raise OSError("live grant write unavailable")
        write_extension(uid, value)

    with monkeypatch.context() as patches:
        patches.setattr(state.accounts, "set_extension", fail_live_clear)
        with pytest.raises(BackendFailure):
            if operation == "revoke":
                state.broker.revoke_one_time_grant(0, 1001)
            else:
                state.broker.set_parent_control(0, 1001, False, 2)

    cleared = state.record()
    assert cleared == GrantRecord(1001, "child", cleared.revision)
    assert cleared.revision > pending.revision
    assert state.accounts.extension == source  # The native rollback restored the prior tuple.
    if open_bridge:
        assert state.accounts.limit_type == native.limit_type
        assert state.accounts.daily_limit == native.daily_limit
        assert state.accounts.daily_schedule == native.daily_schedule
    state.broker.recover_grant(queued.pop())
    state.restart()
    with pytest.raises(Stale):
        state.use(pending.revision)
    with pytest.raises(Stale):
        state.use(cleared.revision)
    assert state.record().saved is None and state.record().intent is None
    assert state.record().deadline == source
    assert state.accounts.extension == source
    assert state.broker.get_time_status(0, 1001).one_time_grant_remaining_seconds == 300
    assert ("set_extension", 1001, destination) not in state.accounts.events


@pytest.mark.parametrize(("minutes", "recorded", "source_seconds", "new_duration", "daily", "grant"), (
    (10, 0, 2700, 1500, 600, 900),
    (60, 0, 1500, 3300, 3600, 0),
    (20, 1800, 2700, None, 0, 2700),
    (10, 0, 300, 0, 600, 0),
))
def test_daily_allowance_edit_shifts_a_fixed_timer_by_the_sampled_daily_change(
        tracked, minutes, recorded, source_seconds, new_duration, daily, grant):
    accounts, store, broker = tracked
    source = (TRACKING_SECONDS - 900, 900 + source_seconds)
    accounts.extension = source
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    usage = broker._timer_usage.query_usage
    if recorded:
        usage.return_value = ((TRACKING_SECONDS - recorded, TRACKING_SECONDS),)

    assert broker.set_parent_control(0, 1001, True, minutes)["daily_time_limit_minutes"] == minutes

    destination = (source if new_duration is None else
                   (TRACKING_SECONDS, new_duration) if new_duration else (0, 0))
    writes = [event[2] for event in accounts.events if event[0] == "set_extension"]
    assert writes == ([] if new_duration is None else [destination])
    after = store.load(1001, "child")
    assert after.daily_credit_edit is None
    assert after.fixed == (FixedGrant(destination, credit_seconds=900) if new_duration != 0 else None)
    if new_duration is None:
        assert after == before
    assert (accounts.extension, accounts.daily_limit) == (destination, minutes * 60)
    status = broker.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert (status.daily_remaining_seconds, status.grant_remaining_seconds, status.total_seconds,
            status.running_mode) == (daily, grant, daily + grant, "none" if new_duration == 0 else "fixed")
    assert accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    assert broker._running_apps.calls == []


@pytest.mark.parametrize("mode", ("deadline", "saved"))
def test_daily_allowance_edit_keeps_a_deadline_or_saved_balance(tracked, mode):
    accounts, store, broker = tracked
    source = (TRACKING_SECONDS - 10, 2410)
    if mode == "deadline":
        accounts.extension = source
        before = seed_record(store, deadline=source)
    else:
        before = seed_record(store, saved=SAVED)
    old_extension = accounts.extension

    broker.set_parent_control(0, 1001, True, 15)

    assert accounts.daily_limit == 900 and accounts.extension == old_extension
    assert store.load(1001, "child") == before
    # Only the request that lets the change reach GNOME.
    broker._timer_usage.query_usage.assert_called_once_with(1001, timeout_seconds=None)
    assert not any(event[0] == "set_extension" for event in accounts.events)
    status = broker.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert (status.daily_remaining_seconds, status.grant_remaining_seconds, status.saved_seconds) == (
        (900, 1500, 0) if mode == "deadline" else (900, SAVED.seconds, SAVED.seconds)
    )


@pytest.mark.parametrize(("operation", "revoke"), (
    ("parent control", False), ("preferences", False), ("parent control", True),
    ("legacy cap-only", False),
))
def test_interrupted_daily_edit_preserves_previous_ceiling_until_preferences_commit(
        tracked, monkeypatch, operation, revoke):
    accounts, store, broker = tracked
    source = (TRACKING_SECONDS - 10, 2410)
    accounts.extension = source
    accounts.daily_limit = 1800
    preferences, usage = broker._preferences, broker._timer_usage
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=900))

    if operation == "legacy cap-only":
        store.write(replace(before, daily_credit_edit=DailyCreditEdit(15, 600, 1800)))
        accounts.daily_limit = 900
    else:
        with monkeypatch.context() as interruption:
            interruption.setattr(preferences, "save", mock.Mock(side_effect=SystemExit))
            with pytest.raises(SystemExit):
                if operation == "parent control":
                    broker.set_parent_control(0, 1001, True, 15)
                else:
                    broker.set_preferences(0, 1001, {**preferences.load(1001), "daily_time_limit_minutes": 15})

    pending = store.load(1001, "child")
    assert pending.fixed == before.fixed
    assert pending.daily_credit_edit == (
        DailyCreditEdit(15, 900, 1800, (TRACKING_SECONDS, 1500), publication_started=True)
        if operation == "parent control" else
        DailyCreditEdit(15, 600, 1800 if operation == "legacy cap-only" else None)
    )
    assert preferences.load(1001)["daily_time_limit_minutes"] == 30
    if operation == "parent control":
        assert (accounts.daily_limit, accounts.extension) == (900, pending.daily_credit_edit.destination)

    # Completed usage can reveal credit that the uncommitted reduction would have lost.
    usage.query_usage.return_value = ((TRACKING_SECONDS - 300, TRACKING_SECONDS),)
    store = GrantStore(store.directory)
    restarted = make_broker(accounts=accounts, preferences=preferences, timer_usage=usage,
                            grant_store=store)
    if revoke:
        restarted.revoke_one_time_grant(0, 1001)
        assert (accounts.extension, accounts.daily_limit) == ((0, 0), 1800)
        settled = store.load(1001, "child")
        assert not settled.has_state
        restarted.recover_grant(1001)
        assert store.load(1001, "child") == settled
        assert ("set_extension", 1001, source) not in accounts.events
        return

    scheduled = []
    with pytest.raises(RecoveryPending):
        restarted.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001]
    restarted.recover_grant(scheduled.pop())

    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None and settled.fixed == before.fixed
    assert (accounts.extension, accounts.daily_limit) == (source, 1800)
    status = restarted.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled"))
    assert (status.daily_remaining_seconds, status.running_beyond_daily_seconds) == (1500, 900)


@pytest.mark.parametrize("outcome", ("source expires", "unpublished", "replaced", "committed", "committed and replaced"))
def test_daily_edit_restart_uses_the_saved_allowance_and_exact_native_destination(tracked, outcome):
    accounts, store, broker = tracked
    preferences = broker._preferences
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    destination = (TRACKING_SECONDS, 2100)
    replacement = (TRACKING_SECONDS + 1, 3000)
    accounts.daily_limit = 1800
    seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    committed = outcome.startswith("committed")
    write_preferences = preferences.save

    def interrupt(uid, value):
        if committed:
            write_preferences(uid, value)
        raise SystemExit

    if outcome == "unpublished":
        interruption = mock.patch.object(accounts, "set_extension", side_effect=SystemExit)
    else:
        interruption = mock.patch.object(preferences, "save", side_effect=interrupt)
    with interruption, pytest.raises(SystemExit):
        broker.set_parent_control(0, 1001, True, 60)

    pending = store.load(1001, "child")
    assert pending.daily_credit_edit == DailyCreditEdit(60, 300, 1800, destination, publication_started=True)
    assert accounts.extension == (source if outcome == "unpublished" else destination)
    if "replaced" in outcome:
        accounts.extension = replacement
        accounts.daily_limit = 7200
    now = TRACKING_NOW + timedelta(seconds=301 if outcome == "source expires" else 0)
    restarted = make_broker(accounts=accounts, preferences=preferences, timer_usage=broker._timer_usage,
                            grant_store=GrantStore(store.directory))
    restarted._now = lambda: now
    accounts.events.clear()
    restarted.recover_grant(1001, at_startup=True)
    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None

    writes = [event for event in accounts.events if event[0].startswith("set_")]
    if outcome == "source expires":
        assert writes == [("set_daily_limit", 1001, 1800), ("set_extension", 1001, source)]
        assert accounts.extension == source and settled.fixed is None
        assert restarted.get_grant_status(991, 1001, schedule_recovery=lambda _: pytest.fail("unsettled")).running_mode == "none"
    elif outcome == "unpublished":
        assert writes == [("set_daily_limit", 1001, 1800)]
        assert accounts.extension == source and settled.fixed == pending.fixed
    elif "replaced" in outcome:
        assert writes == []
        assert (accounts.extension, accounts.daily_limit) == (replacement, 7200)
        assert settled.fixed is None and settled.deadline == replacement
    else:
        assert writes == []
        assert accounts.extension == destination and settled.fixed == FixedGrant(destination, credit_seconds=300)


@pytest.mark.parametrize("failure", ("before commit", "after commit", "read unavailable", "undo unavailable"))
def test_daily_edit_resolves_uncertain_saves_and_retains_unverified_rollback(tracked, failure):
    accounts, store, broker = tracked
    preferences = broker._preferences
    source = accounts.extension = (TRACKING_SECONDS - 900, 3600)
    destination = (TRACKING_SECONDS, 1500)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    write_preferences = preferences.save
    write_extension = accounts.set_extension
    save_attempted = False

    def fail_save(uid, value):
        nonlocal save_attempted
        if failure in ("after commit", "read unavailable"):
            write_preferences(uid, value)
        save_attempted = True
        raise OSError("preference save result unavailable")

    def fail_read(uid):
        if save_attempted and failure == "read unavailable":
            raise OSError("preferences unavailable")
        return read_preferences(uid)

    def write(uid, value):
        if value == source and failure == "undo unavailable":
            raise OSError("extension restore unavailable")
        write_extension(uid, value)

    read_preferences = preferences.load
    with (mock.patch.object(preferences, "save", side_effect=fail_save),
          mock.patch.object(preferences, "load", side_effect=fail_read),
          mock.patch.object(accounts, "set_extension", side_effect=write)):
        if failure == "after commit":
            assert broker.set_parent_control(0, 1001, True, 10)["daily_time_limit_minutes"] == 10
        else:
            expected = {
                "before commit": BackendFailure,
                "read unavailable": RecoveryPending,
                "undo unavailable": RollbackFailure,
            }[failure]
            with pytest.raises(expected):
                broker.set_parent_control(0, 1001, True, 10)

    pending = failure in ("read unavailable", "undo unavailable")
    assert (store.load(1001, "child").daily_credit_edit is not None) == pending
    if pending:
        scheduled = []
        with pytest.raises(RecoveryPending):
            broker.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
        assert scheduled == [1001]
        broker.recover_grant(scheduled.pop())
    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None
    if failure in ("after commit", "read unavailable"):
        assert (accounts.extension, accounts.daily_limit) == (destination, 600)
        assert settled.fixed == FixedGrant(destination, credit_seconds=900)
    else:
        assert (accounts.extension, accounts.daily_limit) == (source, 1800)
        assert settled.fixed == before.fixed


@pytest.mark.parametrize("change", ("expires", "clock rewound", "replaced", "cleared"))
def test_daily_edit_refuses_to_replace_a_source_that_changed_after_the_daily_write(tracked, change):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    replacement = (0, 0) if change == "cleared" else (TRACKING_SECONDS + 1, 3000)
    new_minutes = 10 if change == "cleared" else 60
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    write_limit = accounts.set_daily_limit

    def write(uid, value, **guards):
        written = write_limit(uid, value, **guards)
        if value == new_minutes * 60:
            if change == "expires":
                broker._now = lambda: TRACKING_NOW + timedelta(seconds=300)
            elif change == "clock rewound":
                broker._now = lambda: TRACKING_NOW - timedelta(seconds=901)
            else:
                accounts.extension = replacement
        return written

    with mock.patch.object(accounts, "set_daily_limit", side_effect=write), pytest.raises(BackendFailure):
        broker.set_parent_control(0, 1001, True, new_minutes)

    assert accounts.extension == (replacement if change in ("replaced", "cleared") else source)
    assert accounts.daily_limit == 1800
    assert store.load(1001, "child").fixed == before.fixed
    assert store.load(1001, "child").daily_credit_edit is None
    assert broker._preferences.load(1001)["daily_time_limit_minutes"] == 30
    assert not any(event[0] == "set_extension" for event in accounts.events)


def test_daily_edit_leaves_a_future_source_at_the_usage_sample_untouched(tracked):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 1, 300)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=120))

    def sample(_uid, *, timeout_seconds=None):
        broker._now = lambda: TRACKING_NOW - timedelta(seconds=2)
        return ()

    broker._timer_usage.query_usage.side_effect = sample
    broker.set_parent_control(0, 1001, True, 60)

    assert accounts.daily_limit == 3600 and accounts.extension == source
    assert store.load(1001, "child") == before
    assert not any(event[0] == "set_extension" for event in accounts.events)


@pytest.mark.parametrize("failure", ("source changed after mark", "mark sync failed", "native refused", "before mark crash"))
def test_daily_edit_does_not_restore_a_foreign_clear_when_publication_never_began(tracked, failure):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    write_record, write_limit = store.write, accounts.set_daily_limit

    def clear_at_mark(record):
        written = write_record(record)
        if written.daily_credit_edit and written.daily_credit_edit.publication_started:
            accounts.extension = (0, 0)
            if failure == "mark sync failed":
                raise GrantStoreError("mark visible after failed directory sync")
        return written

    def refuse_publication(_uid, _value):
        accounts.extension = (0, 0)
        raise NativeGrantRefused("the native service refused the write")

    def interrupt_after_limit(uid, value):
        write_limit(uid, value)
        accounts.extension = (0, 0)
        raise SystemExit

    if failure == "before mark crash":
        with mock.patch.object(accounts, "set_daily_limit", side_effect=interrupt_after_limit), pytest.raises(SystemExit):
            broker.set_parent_control(0, 1001, True, 10)
    else:
        owner, name, effect = ((accounts, "set_extension", refuse_publication) if failure == "native refused" else
                               (store, "write", clear_at_mark))
        # Policy rollback remains unverified. The retained journal must also know
        # that the equality of the live clear to the expected destination is incidental.
        with (mock.patch.object(owner, name, side_effect=effect),
              mock.patch.object(accounts, "set_filter", side_effect=RuntimeError), pytest.raises(RollbackFailure)):
            broker.set_parent_control(0, 1001, True, 10)
        assert accounts.daily_limit == 1800

    assert store.load(1001, "child").daily_credit_edit == DailyCreditEdit(
        10, 0, 1800, (0, 0), daily_undo=None if failure == "before mark crash" else "complete",
    )
    restarted = make_broker(accounts=accounts, preferences=broker._preferences, timer_usage=broker._timer_usage,
                            grant_store=GrantStore(store.directory))
    restarted.recover_grant(1001, at_startup=True)
    assert accounts.extension == (0, 0) and accounts.daily_limit == 1800
    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None and settled.fixed is None
    assert ("set_extension", 1001, source) not in accounts.events


@pytest.mark.parametrize("settlement", ("expiry", "revoke", "disable"))
def test_daily_edit_ambiguous_clear_stays_pending_until_expiry_or_withdrawal(tracked, settlement):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    with mock.patch.object(accounts, "set_extension", side_effect=SystemExit), pytest.raises(SystemExit):
        broker.set_parent_control(0, 1001, True, 10)
    pending = store.load(1001, "child")
    assert pending.daily_credit_edit == DailyCreditEdit(10, 0, 1800, (0, 0), publication_started=True)
    assert (accounts.extension, accounts.daily_limit) == (source, 600)

    # A different native writer clears the grant before the broker restarts.
    accounts.extension = (0, 0)
    restarted = make_broker(accounts=accounts, preferences=broker._preferences, timer_usage=broker._timer_usage,
                            grant_store=GrantStore(store.directory))
    restarted.recover_grant(1001, at_startup=True)
    assert accounts.daily_limit == 1800
    pending = store.load(1001, "child")
    assert pending.daily_credit_edit == DailyCreditEdit(10, 0, 1800, (0, 0), publication_started=True,
                                                       daily_undo="complete")
    accounts.daily_limit = 600  # A newer native policy reuses the attempted value.
    restarted.recover_grant(1001)
    assert accounts.daily_limit == 600 and store.load(1001, "child") == pending
    scheduled = []
    with pytest.raises(RecoveryPending):
        restarted.get_grant_status(991, 1001, schedule_recovery=scheduled.append)
    assert scheduled == [1001]

    if settlement == "expiry":
        restarted._now = lambda: TRACKING_NOW + timedelta(seconds=300)
    elif settlement == "revoke":
        restarted.revoke_one_time_grant(0, 1001)
    else:
        restarted.set_parent_control(0, 1001, False, 30)
    restarted.recover_grant(1001)
    settled = store.load(1001, "child")
    assert settled.revision > before.revision and not settled.has_state
    assert settled.daily_credit_edit is None
    assert (accounts.extension, accounts.daily_limit) == ((0, 0), 0 if settlement == "disable" else 600)
    assert ("set_extension", 1001, source) not in accounts.events


def test_daily_edit_restart_undoes_a_verified_clear_at_the_original_endpoint(tracked):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    with mock.patch.object(broker._preferences, "save", side_effect=SystemExit), pytest.raises(SystemExit):
        broker.set_parent_control(0, 1001, True, 10)

    pending = store.load(1001, "child")
    assert pending.daily_credit_edit == DailyCreditEdit(10, 0, 1800, (0, 0), publication_started=True,
                                                       clear_verified=True)
    assert (accounts.extension, accounts.daily_limit) == ((0, 0), 600)
    restarted = make_broker(accounts=accounts, preferences=broker._preferences, timer_usage=broker._timer_usage,
                            grant_store=GrantStore(store.directory))
    restarted.recover_grant(1001, at_startup=True)
    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None and settled.fixed == before.fixed
    assert (accounts.extension, accounts.daily_limit) == (source, 1800)


@pytest.mark.parametrize("recovery", (False, True))
@pytest.mark.parametrize("cutover", ("before undo", "after undo write", "after read-back and then cleared"))
def test_daily_edit_clear_undo_cannot_replay_after_interruption(tracked, recovery, cutover):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    preferences, usage = broker._preferences, broker._timer_usage
    if recovery:
        with mock.patch.object(preferences, "save", side_effect=SystemExit), pytest.raises(SystemExit):
            broker.set_parent_control(0, 1001, True, 10)
        store = GrantStore(store.directory)
        broker = make_broker(accounts=accounts, preferences=preferences, timer_usage=usage, grant_store=store)

    write_extension, read_extension, write_record = accounts.set_extension, accounts.get_extension, store.write
    undo_written = undo_read = False

    def write_live(uid, value):
        nonlocal undo_written
        if value == source:
            assert not store.load(1001, "child").daily_credit_edit.clear_verified
            if cutover == "before undo":
                raise SystemExit
            undo_written = True
        write_extension(uid, value)
        if value == source and cutover == "after undo write":
            raise SystemExit

    def read_live(uid):
        nonlocal undo_read
        value = read_extension(uid)
        if undo_written and value == source:
            undo_read = True
        return value

    def persist(record):
        if undo_read and cutover == "after read-back and then cleared":
            raise SystemExit
        return write_record(record)

    with (mock.patch.object(accounts, "set_extension", side_effect=write_live),
          mock.patch.object(accounts, "get_extension", side_effect=read_live),
          mock.patch.object(store, "write", side_effect=persist),
          mock.patch.object(preferences, "save", side_effect=OSError), pytest.raises(SystemExit)):
        if recovery:
            broker.recover_grant(1001, at_startup=True)
        else:
            broker.set_parent_control(0, 1001, True, 10)

    assert undo_read == (cutover == "after read-back and then cleared")
    pending = store.load(1001, "child")
    assert pending.daily_credit_edit == DailyCreditEdit(10, 0, 1800, (0, 0), publication_started=True,
                                                       daily_undo="complete")
    if undo_read:
        assert accounts.extension == source
        accounts.extension = (0, 0)  # An independent native clear after the verified undo.
    writes = accounts.events.count(("set_extension", 1001, source))
    restarted = make_broker(accounts=accounts, preferences=preferences, timer_usage=usage,
                            grant_store=GrantStore(store.directory))
    restarted.recover_grant(1001, at_startup=True)
    assert accounts.events.count(("set_extension", 1001, source)) == writes
    if cutover == "after undo write":
        settled = store.load(1001, "child")
        assert settled.daily_credit_edit is None and settled.fixed == before.fixed
        assert accounts.extension == source
    else:
        assert accounts.extension == (0, 0) and store.load(1001, "child") == pending
        with pytest.raises(RecoveryPending):
            restarted.get_grant_status(991, 1001, schedule_recovery=lambda _: None)


@pytest.mark.parametrize("outcome", ("not applied", "applied", "applied and replaced"))
def test_daily_edit_recovery_checks_uncertain_daily_undo_without_replaying_it(tracked, outcome):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    preferences = broker._preferences
    write_limit = accounts.set_daily_limit

    def write(uid, value, *, expected=None):
        if value != 1800:
            return write_limit(uid, value, expected=expected)
        assert expected == 600
        if outcome != "not applied":
            write_limit(uid, value, expected=expected)
        raise OSError("daily limit undo reply was lost")

    with (mock.patch.object(preferences, "save", side_effect=OSError),
          mock.patch.object(accounts, "set_daily_limit", side_effect=write),
          pytest.raises(RollbackFailure) as failure):
        broker.set_parent_control(0, 1001, True, 10)

    assert "daily limit undo reply was lost" in str(failure.value.__cause__)
    pending = store.load(1001, "child")
    assert pending.daily_credit_edit.daily_undo == "started"
    assert pending.daily_credit_edit.clear_verified and accounts.extension == (0, 0)
    if outcome == "applied and replaced":
        accounts.daily_limit = 600

    restarted = make_broker(accounts=accounts, preferences=preferences, timer_usage=broker._timer_usage,
                            grant_store=GrantStore(store.directory))
    accounts.events.clear()
    restarted.recover_grant(1001, at_startup=True)
    assert not any(event[0] == "set_daily_limit" for event in accounts.events)
    if outcome == "applied":
        assert (accounts.daily_limit, accounts.extension) == (1800, source)
        assert store.load(1001, "child").daily_credit_edit is None
    else:
        assert (accounts.daily_limit, accounts.extension) == (600, (0, 0))
        assert store.load(1001, "child") == pending
        restarted.revoke_one_time_grant(0, 1001)
        assert not store.load(1001, "child").has_state
        assert (accounts.daily_limit, accounts.extension) == (600, (0, 0))


@pytest.mark.parametrize("failure", ("before replace", "after replace", "during durability check"))
def test_daily_edit_uses_the_observed_revision_when_clear_verification_save_fails(tracked, failure):
    accounts, store, broker = tracked
    source = accounts.extension = (TRACKING_SECONDS - 900, 1200)
    accounts.daily_limit = 1800
    before = seed_record(store, fixed=FixedGrant(source, credit_seconds=120))
    write_record, confirm_durable = store.write, store.confirm_durable

    def write(record):
        if (record.daily_credit_edit and record.daily_credit_edit.clear_verified and
                record.daily_credit_edit.daily_undo is None):
            assert accounts.extension == (0, 0)
            if failure != "before replace":
                write_record(record)
            raise GrantStoreError("clear verification write failed")
        return write_record(record)

    def confirm(record):
        if failure == "during durability check":
            raise GrantStoreError("clear verification was not durable")
        confirm_durable(record)

    with (mock.patch.object(store, "write", side_effect=write),
          mock.patch.object(store, "confirm_durable", side_effect=confirm) as durability):
        expected = BackendFailure if failure == "after replace" else RollbackFailure
        with pytest.raises(expected):
            broker.set_parent_control(0, 1001, True, 10)
        assert durability.call_count == (0 if failure == "before replace" else 1)

    assert accounts.daily_limit == 1800
    assert broker._preferences.load(1001)["daily_time_limit_minutes"] == 30
    pending = store.load(1001, "child")
    if failure == "before replace":
        assert pending.daily_credit_edit == DailyCreditEdit(10, 0, 1800, (0, 0), publication_started=True,
                                                           daily_undo="complete")
        assert accounts.extension == (0, 0)
    elif failure == "during durability check":
        assert pending.daily_credit_edit.clear_verified and accounts.extension == (0, 0)
        broker.recover_grant(1001)
    if failure != "before replace":
        settled = store.load(1001, "child")
        assert settled.daily_credit_edit is None and settled.fixed == before.fixed
        assert accounts.extension == source


@pytest.mark.parametrize("mode", ("saved", "fixed"))
def test_daily_edit_undoes_native_time_even_when_filter_rollback_fails(tracked, mode):
    accounts, store, broker = tracked
    accounts.daily_limit = 1800
    if mode == "fixed":
        accounts.extension = (TRACKING_SECONDS - 900, 3600)
        before = seed_record(store, fixed=FixedGrant(accounts.extension, credit_seconds=900))
    else:
        before = seed_record(store, saved=SAVED)
    source = accounts.extension

    with mock.patch.object(accounts, "set_filter", side_effect=RuntimeError), pytest.raises(RollbackFailure):
        broker.set_parent_control(0, 1001, True, 60)

    assert (accounts.daily_limit, accounts.extension) == (1800, source)
    assert broker._preferences.load(1001)["daily_time_limit_minutes"] == 30
    if mode == "fixed":
        assert store.load(1001, "child").daily_credit_edit == DailyCreditEdit(
            60, 900, 1800, (TRACKING_SECONDS, 4500), daily_undo="complete",
        )
        broker.recover_grant(1001)
    settled = store.load(1001, "child")
    assert (settled.daily_credit_edit, settled.fixed, settled.saved) == (None, before.fixed, before.saved)


@pytest.mark.parametrize(("old_daily", "disable_fails"), ((0, False), (1800, False), (0, True)))
def test_daily_edit_rollback_preserves_usable_time_for_old_disabled_limits(tracked, monkeypatch, old_daily,
                                                                         disable_fails):
    accounts, _store, broker = tracked
    accounts.limit_type, accounts.daily_limit, accounts.extension = 0, old_daily, (0, 0)
    states = record_time_states(monkeypatch, accounts)
    set_type, set_filter = accounts.set_limit_type, accounts.set_filter
    old_filter = accounts.filter

    def rollback_type(uid, value, **guards):
        if value == 0 and disable_fails:
            assert guards == {"require_inactive_extension": True}
            raise OSError("limit-type rollback result unavailable")
        set_type(uid, value, **guards)

    def fail_filter(uid, value):
        set_filter(uid, value)
        if value != old_filter:
            raise RuntimeError("filter failed after publishing native limits")

    monkeypatch.setattr(accounts, "set_limit_type", rollback_type)
    monkeypatch.setattr(accounts, "set_filter", fail_filter)
    with pytest.raises(RollbackFailure if disable_fails else BackendFailure):
        broker.set_parent_control(0, 1001, True, 60)

    assert_time_states_usable(states, broker._now(), used=old_daily)
    assert (accounts.limit_type, accounts.daily_limit) == ((2, 3600) if disable_fails else (0, old_daily))
    assert accounts.extension == (0, 0) and accounts.filter == old_filter
    assert broker._preferences.load(1001)["daily_time_limit_minutes"] == 30


def test_daily_edit_does_not_disable_native_limits_under_a_foreign_timer(tracked, monkeypatch):
    accounts, _store, broker = tracked
    accounts.limit_type, accounts.daily_limit = 0, 1800
    now = broker._now()
    foreign = (int(now.timestamp()), 1800)
    monkeypatch.setattr("tests.support.broker.time", now.timestamp)
    states = record_time_states(monkeypatch, accounts)
    set_filter = accounts.set_filter
    old_filter = accounts.filter

    def fail_filter(uid, value):
        set_filter(uid, value)
        if value != old_filter:
            accounts.extension = foreign
            raise RuntimeError("filter failed after a native timer appeared")

    monkeypatch.setattr(accounts, "set_filter", fail_filter)
    with pytest.raises(RollbackFailure, match="parent-control rollback") as failure:
        broker.set_parent_control(0, 1001, True, 60)

    assert "cannot be disabled" in str(failure.value.__cause__)
    assert_time_states_usable(states, now, used=1800)
    assert (accounts.limit_type, accounts.daily_limit, accounts.extension) == (2, 1800, foreign)
    assert accounts.filter == old_filter
    assert not any(event[0] == "set_extension" for event in accounts.events)
    assert broker._preferences.load(1001)["daily_time_limit_minutes"] == 30


def test_daily_edit_rollback_stops_if_the_bound_account_changes(tracked):
    accounts, store, broker = tracked
    accounts.daily_limit = 1800
    source = accounts.extension = (TRACKING_SECONDS - 900, 3600)
    seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    write_daily = accounts.set_daily_limit

    def replace_on_restore(uid, value, *, expected=None):
        if value == 1800:
            assert expected == 3600
            raise GrantAccountChanged("bound account changed before rollback")
        return write_daily(uid, value, expected=expected)

    with (mock.patch.object(accounts, "set_daily_limit", side_effect=replace_on_restore),
          mock.patch.object(accounts, "set_filter", side_effect=RuntimeError) as write_filter,
          pytest.raises(AccessDenied, match="saved-time account changed")):
        broker.set_parent_control(0, 1001, True, 60)

    write_filter.assert_called_once_with(1001, (False, ("/usr/bin/game", "org.example.Game")))
    assert ("set_extension", 1001, source) not in accounts.events
    assert not store.load(1001, "child").has_state


@pytest.mark.parametrize("sync_recovers_immediately", (True, False))
def test_daily_edit_keeps_the_journal_until_the_visible_preference_is_durable(tracked, sync_recovers_immediately):
    accounts, store, broker = tracked
    preferences = PreferenceStore(store.directory.parent / "preferences")
    preferences.save(1001, broker._preferences.load(1001))
    broker._preferences = preferences
    source = accounts.extension = (TRACKING_SECONDS - 900, 3600)
    destination = (TRACKING_SECONDS, 1500)
    accounts.daily_limit = 1800
    seed_record(store, fixed=FixedGrant(source, credit_seconds=900))
    actual_sync = preferences._sync_directory
    failed_sync = OSError("preference directory sync failed after rename")

    def fail_first_sync():
        if sync.call_count == 1 or not sync_recovers_immediately:
            raise failed_sync
        actual_sync()

    with mock.patch.object(preferences, "_sync_directory", side_effect=fail_first_sync) as sync:
        if sync_recovers_immediately:
            assert broker.set_parent_control(0, 1001, True, 10)["daily_time_limit_minutes"] == 10
        else:
            with pytest.raises(RecoveryPending):
                broker.set_parent_control(0, 1001, True, 10)
        assert sync.call_count == 2

    assert preferences.load(1001)["daily_time_limit_minutes"] == 10
    assert accounts.extension == destination and accounts.daily_limit == 600
    if not sync_recovers_immediately:
        assert store.load(1001, "child").daily_credit_edit is not None
        restarted_preferences = PreferenceStore(preferences.directory)
        restarted = make_broker(accounts=accounts, preferences=restarted_preferences, timer_usage=broker._timer_usage,
                                grant_store=GrantStore(store.directory))
        with mock.patch.object(restarted_preferences, "_sync_directory", side_effect=failed_sync) as retry:
            restarted.recover_grant(1001, at_startup=True)
            retry.assert_called_once_with()
        with pytest.raises(RecoveryPending):
            restarted.get_grant_status(991, 1001, schedule_recovery=lambda _: None)
        restarted.recover_grant(1001)

    settled = store.load(1001, "child")
    assert settled.daily_credit_edit is None and settled.fixed == FixedGrant(destination, credit_seconds=900)
    assert [event for event in accounts.events if event[0] in ("set_daily_limit", "set_extension")] == [
        ("set_daily_limit", 1001, 600), ("set_extension", 1001, destination),
    ]


@pytest.mark.parametrize("external_cap", (None, 90))
def test_withdrawal_retries_a_failed_daily_cap_restoration(redemption, monkeypatch, external_cap):
    state = redemption
    source, destination = (state.epoch - 10, 90), (state.epoch, 420)
    native = RedeemTimeState(2, 0, (60, 3600))
    state.accounts.extension = source
    state.accounts.limit_type = 1
    state.accounts.daily_limit = 120
    state.accounts.daily_schedule = (0, 86400)
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved,
                intent=RedeemIntent(source, destination, 0, True, time_state=native))
    set_cap = state.accounts.set_daily_limit
    fail_once = True

    def restore_cap(uid, value):
        nonlocal fail_once
        if value == native.daily_limit and fail_once:
            fail_once = False
            raise OSError("prior daily cap temporarily unavailable")
        set_cap(uid, value)

    monkeypatch.setattr(state.accounts, "set_daily_limit", restore_cap)
    with pytest.raises(RecoveryPending):
        state.broker.revoke_one_time_grant(0, 1001)
    withdrawn = state.record()
    assert (withdrawn.saved, withdrawn.fixed, withdrawn.intent) == (None, None, None)
    assert withdrawn.bridge_repair is not None
    assert state.accounts.extension == source
    scheduled = []
    with pytest.raises(RecoveryPending):
        state.broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                                   schedule_recovery=scheduled.append)
    assert scheduled == [1001]

    if external_cap is not None:
        state.accounts.daily_limit = external_cap
    state.restart()
    state.broker.recover_grants_at_startup()
    assert state.record().bridge_repair is None
    assert state.accounts.extension == source
    assert state.accounts.filter == (False, ("old.App",))
    assert state.running_apps.calls == []
    state.broker.revoke_one_time_grant(0, 1001)

    expected_cap = native.daily_limit if external_cap is None else external_cap
    assert (state.accounts.limit_type, state.accounts.daily_limit, state.accounts.daily_schedule) == (
        native.limit_type, expected_cap, native.daily_schedule,
    )
    assert state.accounts.extension == (0, 0)
    assert state.record().saved is None and state.record().intent is None
    assert ("set_extension", 1001, destination) not in state.accounts.events


@pytest.mark.parametrize("ordinary_recovery_first", (False, True))
def test_withdrawal_waits_for_a_live_read_before_choosing_the_daily_cap(
        redemption, ordinary_recovery_first):
    state = redemption
    source, destination = (state.epoch - 10, 90), (state.epoch, 420)
    native = RedeemTimeState(2, 480, (60, 3600))
    state.accounts.extension = destination
    state.accounts.limit_type = 1
    state.accounts.daily_limit = 120
    state.accounts.daily_schedule = (0, 86400)
    seed_record(state.store, saved=SavedBalance(300),
                intent=RedeemIntent(source, destination, 0, True, time_state=native))

    with mock.patch.object(state.accounts, "get_extension", side_effect=TimeoutError):
        with pytest.raises(RecoveryPending):
            if ordinary_recovery_first:
                recover_redemption(state)
            else:
                state.broker.revoke_one_time_grant(0, 1001)

    record = state.record()
    if ordinary_recovery_first:
        assert record.intent is not None and record.intent.destination == destination
    else:
        assert record.intent is None and record.saved is None and record.bridge_repair is not None
    assert state.accounts.limit_type == native.limit_type and state.accounts.daily_schedule == native.daily_schedule
    assert state.accounts.daily_limit == 120
    state.restart()
    if not ordinary_recovery_first:
        state.broker.recover_grants_at_startup()
        assert state.record().bridge_repair is None
        assert state.accounts.daily_limit == 120 and state.accounts.extension == destination
    state.broker.revoke_one_time_grant(0, 1001)
    assert state.accounts.daily_limit == 120 and state.accounts.extension == (0, 0)


@pytest.mark.parametrize(("change", "error"), (
    ("deleted", InvalidRequest), ("promoted", AccessDenied), ("renamed", RecoveryPending),
    ("lookup unavailable", BackendFailure),
))
def test_status_defers_account_invalidation_to_the_serialized_writer(
        tracked, monkeypatch, saved_time_events, change, error):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    original_user = accounts.users[1001]
    get_user = accounts.get_user

    def lookup(uid):
        if uid == 1001:
            if change == "deleted":
                raise AccountMissing("account does not exist")
            if change == "lookup unavailable":
                raise TimeoutError("account lookup is unavailable")
        return get_user(uid)

    if change == "promoted":
        accounts.users[1001] = replace(original_user, is_admin=True)
    elif change == "renamed":
        accounts.users[1001] = replace(original_user, username="replacement")
    monkeypatch.setattr(accounts, "get_user", lookup)

    scheduled = []
    with pytest.raises(error):
        broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                             schedule_recovery=scheduled.append)
    assert store.load(1001, "child") == before
    if change == "lookup unavailable":
        assert scheduled == []
        assert "core.grant-status-recovery" not in saved_time_events()
        broker.recover_grant(1001)
        assert store.load(1001, "child") == before
    else:
        assert scheduled == [1001]
        saved_time_events(("core.grant-status-recovery", {"reason": "account-invalidation"}))
        broker.recover_grant(scheduled.pop())
        record = store.load(1001, accounts.users[1001].username)
        assert record == GrantRecord(1001, record.username, before.revision + 1)
    assert accounts.events == []


def test_confirmed_promotion_fences_saved_time_after_reversion_and_worker_contention(tracked):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    original_user = accounts.users[1001]
    scheduled = []

    def read():
        return broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                                    schedule_recovery=scheduled.append)

    accounts.users[1001] = replace(original_user, is_admin=True)
    with pytest.raises(AccessDenied):
        read()
    accounts.users[1001] = original_user
    with broker._request_lock:
        broker.recover_grant(scheduled.pop())
    assert store.load(1001, "child") == before
    with pytest.raises(RecoveryPending):
        read()

    # An allowance edit can win the lock before the retried worker.
    broker.set_parent_control(0, 1001, True, 15)
    broker.recover_grant(scheduled.pop())
    assert read()[1] == GrantRecord(1001, "child", before.revision + 1)


@pytest.mark.parametrize("operation", ("startup", "revoke"))
def test_serialized_invalidation_survives_reversion_during_account_recheck(tracked, operation):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    get_user = accounts.get_user
    renamed = True

    def lookup(uid):
        nonlocal renamed
        user = get_user(uid)
        if uid == 1001 and renamed:
            renamed = False
            return replace(user, username="replacement")
        return user

    with mock.patch.object(accounts, "get_user", side_effect=lookup):
        if operation == "startup":
            broker.recover_grants_at_startup()
        else:
            with pytest.raises(AccessDenied):
                broker.revoke_one_time_grant(0, 1001)

    cleared = store.load_record(1001)
    assert cleared == GrantRecord(1001, cleared.username, before.revision + 1)
    assert accounts.events == []


def test_failed_account_clear_still_fences_the_observed_revision(tracked):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    original_user = accounts.users[1001]
    accounts.users[1001] = replace(original_user, is_admin=True)
    with mock.patch.object(store, "clear", side_effect=GrantStoreError("store unavailable")):
        broker.recover_grant(1001)
    assert store.load(1001, "child") == before

    accounts.users[1001] = original_user
    scheduled = []
    with pytest.raises(RecoveryPending):
        broker._read_grant_record_for_status(validate(valid_config()), 1001, schedule_recovery=scheduled.append)
    broker.recover_grant(scheduled.pop())
    assert store.load(1001, "child") == GrantRecord(1001, "child", before.revision + 1)


def test_startup_fences_account_change_even_if_the_record_reread_fails(tracked, monkeypatch):
    accounts, store, broker = tracked
    before = seed_record(store, saved=SAVED)
    original_user = accounts.users[1001]
    accounts.users[1001] = replace(original_user, is_admin=True)
    load_record = store.load_record
    reads = 0

    def fail_second_read(uid):
        nonlocal reads
        reads += 1
        if reads == 2:
            raise GrantStoreError("record unavailable during invalidation")
        return load_record(uid)

    with monkeypatch.context() as patches:
        patches.setattr(store, "load_record", fail_second_read)
        broker.recover_grants_at_startup()
    accounts.users[1001] = original_user
    if load_record(1001) == before:
        with pytest.raises(RecoveryPending):
            broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                                 schedule_recovery=lambda _uid: None)
        broker.recover_grant(1001)
    assert load_record(1001) == GrantRecord(1001, "child", before.revision + 1)


def test_stale_account_observation_cannot_clear_a_newer_grant(tracked, monkeypatch):
    accounts, store, broker = tracked
    seed_record(store, saved=SAVED)
    observed, resume = threading.Event(), threading.Event()
    get_user = accounts.get_user
    reader = None
    scheduled = []

    def lookup(uid):
        if uid == 1001 and threading.current_thread() is reader:
            observed.set()
            assert resume.wait(5)
            raise AccountMissing("account deleted during the old status read")
        return get_user(uid)

    def read():
        nonlocal reader
        reader = threading.current_thread()
        return broker._read_grant_record_for_status(validate(valid_config()), 1001,
                                                    schedule_recovery=scheduled.append)

    monkeypatch.setattr(accounts, "get_user", lookup)
    with ThreadPoolExecutor(max_workers=1) as pool:
        status = pool.submit(read)
        try:
            assert observed.wait(5)
            broker.revoke_one_time_grant(0, 1001)
            assert submit_request(broker, "kiosk", duration=300)[1] == "approved"
            approved = store.load(1001, "child")
        finally:
            resume.set()
        with pytest.raises((Busy, InvalidRequest)):
            status.result(timeout=5)
    for uid in scheduled:
        broker.recover_grant(uid)
    assert store.load(1001, "child") == approved
    assert approved.fixed == FixedGrant(accounts.extension, credit_seconds=300)


@pytest.mark.parametrize("late_reply", (False, True))
def test_confirmed_invalidation_cannot_be_carried_into_a_deferred_approval(
        pause_transaction, monkeypatch, late_reply):
    state = pause_transaction
    state.accounts.extension = (0, 0)
    before = seed_record(state.store, saved=SAVED)
    account_read, return_account = threading.Event(), threading.Event()
    publishing, publish = threading.Event(), threading.Event()
    get_user, write_record = state.accounts.get_user, state.store.write
    reader = None
    scheduled = []

    def lookup(uid):
        account = get_user(uid)
        if uid == 1001 and threading.current_thread() is reader:
            account_read.set()
            assert return_account.wait(5)
            return replace(account, is_admin=True)
        return account

    def write(record):
        if record.saved == SavedBalance(SAVED.seconds + 300):
            publishing.set()
            assert publish.wait(5)
        return write_record(record)

    def read():
        nonlocal reader
        reader = threading.current_thread()
        return state.broker._read_grant_record_for_status(
            validate(valid_config()), 1001, schedule_recovery=scheduled.append,
        )

    monkeypatch.setattr(state.accounts, "get_user", lookup)
    monkeypatch.setattr(state.store, "write", write)
    with ThreadPoolExecutor(max_workers=2) as pool:
        status = pool.submit(read)
        try:
            assert account_read.wait(5)
            approval = pool.submit(state.broker.request_deferred_access,
                                   991, ":1.42", 1001, 1003, 300, False, before.revision)
            assert publishing.wait(5)
            if late_reply:
                publish.set()
                assert approval.result(timeout=5).result_code == "saved"
                assert state.record().saved == SavedBalance(SAVED.seconds + 300)
            return_account.set()
            with pytest.raises(AccessDenied):
                status.result(timeout=5)
        finally:
            return_account.set()
            publish.set()
        if not late_reply:
            with pytest.raises((AccessDenied, Stale)):
                approval.result(timeout=5)
    for uid in scheduled:
        state.broker.recover_grant(uid)

    result = state.record()
    assert result == GrantRecord(1001, "child", result.revision)
    assert result.revision > before.revision
    assert not any(event[0].startswith("set_") for event in state.accounts.events)


def test_confirmed_account_change_at_live_write_cannot_roll_redemption_forward(redemption, monkeypatch):
    state = redemption
    before = seed_record(state.store, saved=SAVED)
    observed = []

    def reject_replaced_identity(uid, value):
        assert state.record().intent.destination == value
        assert uid == 1001
        observed.extend(state.accounts.events)
        # The bound adapter observed a different identity, even though the
        # next higher-level account lookup would already see the original one.
        raise GrantAccountChanged("account binding changed at the native Set")

    monkeypatch.setattr(state.accounts, "set_extension", reject_replaced_identity)
    with pytest.raises(AccessDenied):
        state.use(before.revision)

    state.restart()
    state.broker.recover_grants_at_startup()
    result = state.record()
    assert result == GrantRecord(1001, "child", result.revision)
    assert result.revision > before.revision and state.accounts.extension == (0, 0)
    assert observed and state.accounts.events == observed


def test_confirmed_account_change_during_real_app_preflight_clears_the_balance(redemption, monkeypatch):
    state = redemption
    before = seed_record(state.store, saved=SAVED)
    catalog = mock.Mock(side_effect=GrantAccountChanged("account changed during catalog lookup"))
    terminator = RunningAppTerminator(application_catalog=catalog)
    monkeypatch.setattr(terminator, "_identity", mock.Mock())
    signal_app = mock.Mock()
    monkeypatch.setattr(terminator, "_pidfd_send_signal", signal_app)
    monkeypatch.setattr(state.broker, "_running_apps", terminator)

    with pytest.raises(AccessDenied):
        state.use(before.revision)

    catalog.assert_called_once_with(1001)
    signal_app.assert_not_called()
    state.broker.recover_grants_at_startup()
    assert state.record() == GrantRecord(1001, "child", before.revision + 1)
    assert state.accounts.extension == (0, 0)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)


@pytest.mark.parametrize("failure_point", ("grant read", "grant write", "confirmed absent on read"))
def test_failed_source_recovery_does_not_inherit_interrupted_soft_app_access(redemption, failure_point):
    state = redemption
    strict_filter = False, ("/usr/bin/game", "org.example.Game")
    state.accounts.filter = strict_filter
    saved = SavedBalance(300, 300)
    before = seed_record(state.store, saved=saved)
    with mock.patch.object(state.accounts, "set_extension", side_effect=SystemExit):
        with pytest.raises(SystemExit):
            state.use(before.revision)
    assert state.accounts.filter == (False, ("org.example.Game",))
    assert state.accounts.extension == (0, 0)

    state.restart()
    read_error = {
        "grant read": TimeoutError("grant unavailable"),
        "confirmed absent on read": GrantAccountChanged("account confirmed absent during the native read"),
    }.get(failure_point)
    missing = failure_point == "confirmed absent on read"
    observed = list(state.accounts.events)
    with mock.patch.object(state.accounts, "set_extension", side_effect=OSError("write failed")) as write, \
            mock.patch.object(state.accounts, "get_extension", wraps=state.accounts.get_extension,
                              side_effect=read_error):
        with pytest.raises(AccessDenied if missing else RecoveryPending):
            recover_redemption(state)
    if read_error is not None:
        write.assert_not_called()

    assert state.accounts.extension == (0, 0)
    result = state.record()
    if missing:
        state.broker.recover_grants_at_startup()
        assert state.record() == result == GrantRecord(1001, "child", result.revision)
        assert state.accounts.events == observed
    else:
        assert state.accounts.filter == strict_filter
        assert result.saved == saved and result.intent.destination == (state.epoch, 420)


def test_elapsed_destination_recovery_revalidates_account_before_writing_strict_filter(redemption):
    state = redemption
    destination = (state.epoch, 420)
    saved = SavedBalance(300, 300)
    pending = seed_record(state.store, saved=saved, intent=RedeemIntent(
        (0, 0), destination, state.epoch + 300, True, publication_started=True,
    ))
    state.accounts.extension = destination
    state.sleep(500)
    original_user = state.accounts.users[1001]
    complete = state.broker._complete_redeem_effects
    load = state.preferences.load

    def reassign(uid):
        state.accounts.users[uid] = replace(state.accounts.users[uid], username="replacement")
        return load(uid)

    def complete_with_reassignment(*args, **kwargs):
        with mock.patch.object(state.preferences, "load", side_effect=reassign):
            complete(*args, **kwargs)

    with mock.patch.object(state.broker, "_complete_redeem_effects", side_effect=complete_with_reassignment):
        with pytest.raises(AccessDenied):
            recover_redemption(state)

    state.accounts.users[1001] = original_user
    state.broker.recover_grant(1001)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)
    result = state.record()
    assert result.revision > pending.revision
    assert result == GrantRecord(1001, "child", result.revision)
    assert state.accounts.extension == destination


def test_destination_recovery_retries_native_policy_and_stops_apps_after_filter_rollback(redemption):
    state = redemption
    source = (state.epoch - 10, 90)
    destination = (state.epoch, 420)
    saved = SavedBalance(300)
    strict_filter = False, ("/usr/bin/game", "org.example.Game")
    state.accounts.extension = destination
    # After a reversible filter rollback, a matching process could start before
    # the late destination appeared. The next native policy update loses its reply.
    state.accounts.filter = (False, ("org.example.Game",))
    seed_record(state.store, saved=saved, intent=RedeemIntent(
        source, destination, 0, True, termination_started=True, publication_started=True,
    ))
    apply_filter = state.accounts.set_filter
    native_filter = state.accounts.filter
    matched_app_running = True
    attempts = 0

    def set_filter(uid, value):
        nonlocal native_filter, attempts
        attempts += 1
        apply_filter(uid, value)
        if attempts == 1:
            raise OSError("native policy update failed after the AccountsService property write")
        native_filter = value

    def terminate(uid, targets, patterns):
        nonlocal matched_app_running
        assert (uid, targets, patterns) == (1001, strict_filter[1], ())
        assert native_filter == strict_filter
        assert state.record().intent.termination_started
        matched_app_running = False
        return 1

    with mock.patch.object(state.accounts, "set_filter", side_effect=set_filter), \
            mock.patch.object(state.running_apps, "terminate", side_effect=terminate) as stop:
        with pytest.raises(RecoveryPending):
            recover_redemption(state)
        assert state.accounts.filter == strict_filter and native_filter != strict_filter
        assert state.record().saved == saved
        stop.assert_not_called()
        result = recover_redemption(state)

    assert attempts == 2
    stop.assert_called_once()
    assert not matched_app_running
    assert native_filter == strict_filter
    assert result.saved is None and result.intent is None
    assert not any(event[0] == "set_extension" for event in state.accounts.events)


@pytest.mark.parametrize(("outcome", "limit_type"), (
    ("source", 3), ("destination", 3), ("external replacement", 3), ("external replacement", 0),
))
def test_use_saved_time_recovers_interruption_during_native_time_initialization(
        redemption, outcome, limit_type):
    state = redemption
    source = (state.epoch - 100, 90) if limit_type else (0, 0)
    destination = (state.epoch, 420)
    replacement = (state.epoch, 85)
    original_schedule = (300, 60_000)
    state.accounts.extension = source
    state.accounts.daily_limit = 480
    state.accounts.daily_schedule = original_schedule
    state.accounts.limit_type = limit_type
    strict_filter = False, ("/usr/bin/game", "org.example.Game")
    state.accounts.filter = strict_filter
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    write = state.accounts.set_extension

    def interrupt(uid, value):
        assert value == destination
        if outcome == "destination":
            write(uid, value)
        elif outcome == "external replacement":
            state.accounts.extension = replacement
        raise SystemExit("the broker stopped before finalizing native time settings")

    with mock.patch.object(state.accounts, "set_extension", side_effect=interrupt):
        with pytest.raises(SystemExit):
            state.use(before.revision)

    assert state.record().intent.destination == destination
    assert state.accounts.limit_type == 1 and state.accounts.daily_schedule == (0, 86_400)
    assert state.accounts.filter == (False, ("org.example.Game",))
    state.restart()
    state.accounts.events.clear()
    result = recover_redemption(state)

    assert result.intent is None and result.saved is None
    assert (state.accounts.limit_type, state.accounts.daily_schedule) == (limit_type or 2, original_schedule)
    assert not any(event == ("set_limit_type", 1001, 0) for event in state.accounts.events)
    if outcome == "external replacement":
        assert state.accounts.filter == strict_filter
        assert state.running_apps.calls == []
        if limit_type:
            assert state.accounts.daily_limit == 480
    else:
        assert state.accounts.daily_limit == 120
    assert state.accounts.extension == (replacement if outcome == "external replacement" else destination)
    writes = [event[2] for event in state.accounts.events if event[0] == "set_extension"]
    assert writes == ([destination] if outcome == "source" else [])


@pytest.mark.parametrize(("live_tuple", "failure_point", "bridge_state"), (
    ("source", "app policy", "full"), ("destination", "app policy", "full"),
    ("external", "app policy", "full"), ("source", "directory sync", "full"),
    ("source", "grant read", "full"), ("source", "directory sync and grant read", "full"),
    ("source", "grant read", "type restored"), ("source", "daily cap", "type restored"),
    ("source", "directory sync", "type restored"),
    ("source", "directory sync and grant read", "type restored"),
    ("source", "grant read", "schedule restored"),
    ("source", "directory sync and grant read", "schedule restored"),
))
def test_interrupted_redemption_closes_full_day_bridge_on_recovery_failure(
        redemption, live_tuple, failure_point, bridge_state):
    state = redemption
    source = (state.epoch - 10, 90)
    destination = (state.epoch, 420)
    replacement = (state.epoch, 60)
    native = RedeemTimeState(3, 480, (300, 60_000))
    live = {"source": source, "destination": destination, "external": replacement}[live_tuple]
    state.accounts.extension = live
    state.accounts.limit_type = native.limit_type if bridge_state == "type restored" else 1
    state.accounts.daily_schedule = native.daily_schedule if bridge_state == "schedule restored" else (0, 86_400)
    saved = SavedBalance(300)
    seed_record(state.store, saved=saved, intent=RedeemIntent(
        source, destination, 0, True, time_state=native, publication_started=True,
    ))
    failure = OSError("recovery failure")
    sync_error = failure if "directory sync" in failure_point else None
    app_error = failure if failure_point == "app policy" else None
    read_error = TimeoutError("grant read did not finish") if "grant read" in failure_point else None
    cap_error = failure if "daily cap" in failure_point else None

    with mock.patch.object(state.running_apps, "preflight", side_effect=app_error), \
            mock.patch.object(state.accounts, "set_filter", side_effect=app_error), \
            mock.patch.object(state.accounts, "get_extension", wraps=state.accounts.get_extension,
                              side_effect=read_error), \
            mock.patch.object(state.accounts, "set_daily_limit", wraps=state.accounts.set_daily_limit,
                              side_effect=cap_error) as set_cap, \
            mock.patch.object(data_migration, "_fsync_directory", wraps=data_migration._fsync_directory,
                              side_effect=sync_error):
        with pytest.raises(RecoveryPending):
            recover_redemption(state)

    assert state.accounts.extension == live
    assert (state.accounts.limit_type, state.accounts.daily_schedule) == (3, native.daily_schedule)
    assert state.accounts.daily_limit == (120 if live_tuple == "destination" or cap_error or read_error else 480)
    if cap_error:
        set_cap.assert_called_once_with(1001, 480)
        assert ("set_limit_type", 1001, 1) not in state.accounts.events
    assert state.record().saved == saved and state.record().intent.destination == destination
    assert not any(event[0] == "set_extension" for event in state.accounts.events)


def test_bridge_recovery_rechecks_account_after_native_read(redemption):
    state = redemption
    destination = (state.epoch, 420)
    native = RedeemTimeState(3, 480, (300, 60_000))
    saved = SavedBalance(300, 300)
    pending = seed_record(state.store, saved=saved, intent=RedeemIntent(
        (0, 0), destination, state.epoch + 300, True, time_state=native,
    ))
    state.accounts.limit_type = 1
    state.accounts.daily_schedule = (0, 86_400)
    read = state.accounts.get_daily_schedule

    def read_then_reassign(uid):
        value = read(uid)
        state.accounts.users[uid] = replace(state.accounts.users[uid], username="replacement")
        return value

    with mock.patch.object(state.accounts, "get_daily_schedule", side_effect=read_then_reassign):
        with pytest.raises(AccessDenied):
            recover_redemption(state)

    assert state.accounts.extension == (0, 0)
    result = state.record()
    assert result.revision > pending.revision
    assert result == GrantRecord(1001, "child", result.revision)
    assert any(event[0] == "get_daily_schedule" for event in state.accounts.events)
    assert not any(event[0].startswith(("set_", "terminate")) for event in state.accounts.events)


def test_unknown_publication_closes_a_bridge_that_started_with_limits_disabled(redemption):
    state = redemption
    native = RedeemTimeState(0, 480, (300, 60_000))
    state.accounts.limit_type = 1
    state.accounts.daily_limit = native.daily_limit
    state.accounts.daily_schedule = (0, 86400)
    intent = RedeemIntent((0, 0), (state.epoch, 420), 0, True, time_state=native)
    seed_record(state.store, saved=SavedBalance(300), intent=intent)

    with mock.patch.object(state.accounts, "get_extension", side_effect=TimeoutError):
        with pytest.raises(RecoveryPending):
            recover_redemption(state)

    assert state.accounts.limit_type == 2 and state.accounts.daily_schedule == native.daily_schedule
    assert state.accounts.daily_limit == 120 and state.accounts.extension == (0, 0)
    assert state.record().intent == intent


def test_failed_redemption_roll_forward_restores_prior_time_and_keeps_strict_apps(redemption):
    state = redemption
    source = (state.epoch - 300, 200)
    destination = (state.epoch, 420)
    state.accounts.extension = source
    state.accounts.daily_limit = 480
    state.accounts.daily_schedule = (300, 60_000)
    state.accounts.limit_type = 3
    before = seed_record(state.store, fixed=FixedGrant(source, sum(source), ended_by_pause=True),
                         saved=SavedBalance(300))
    attempts = []

    def fail_new_grant(uid, value):
        attempts.append((uid, value))
        raise OSError("the new grant could not be written")

    with mock.patch.object(state.accounts, "set_extension", side_effect=fail_new_grant):
        with pytest.raises(RecoveryPending):
            state.use(before.revision, caller=991)

    assert attempts == [(1001, destination), (1001, destination)]
    assert (state.accounts.extension, state.accounts.daily_limit, state.accounts.limit_type,
            state.accounts.daily_schedule) == (source, 480, 3, (300, 60_000))
    assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
    pending = state.record()
    assert pending.saved == before.saved
    assert pending.intent.termination_started
    assert pending.intent.destination == destination

    state.sleep(86_400)
    state.restart()
    result = recover_redemption(state)

    assert result == state.record()
    assert result.saved is None and result.intent is None
    assert state.accounts.extension == destination
    assert state.broker.get_time_status(0, 1001).one_time_grant_remaining_seconds == 0


def test_activation_failure_keeps_the_published_grant_pending_without_an_inverse_write(redemption):
    state = redemption
    source = (state.epoch - 300, 200)
    destination = (state.epoch, 420)
    state.accounts.extension = source
    before = seed_record(state.store, saved=SavedBalance(300))
    writes = []
    apply_to_accounts = state.accounts.set_extension

    def write(uid, value):
        writes.append(value)
        if value == source:
            raise TimeoutError("an inverse write would be pending and could still land")
        apply_to_accounts(uid, value)

    with mock.patch.object(state.accounts, "set_extension", side_effect=write), \
            mock.patch.object(state.extensions, "set_enabled", side_effect=OSError("activation unavailable")):
        with pytest.raises(RecoveryPending):
            state.use(before.revision, caller=991)

    assert state.accounts.extension == destination
    assert state.record().saved == before.saved
    assert state.record().intent.destination == destination
    state.restart()
    with mock.patch.object(state.accounts, "set_extension", side_effect=write):
        result = recover_redemption(state)
    assert writes == [destination]
    assert state.accounts.extension == destination
    assert result.saved is None and result.intent is None
    assert state.extensions.recoveries == [1001]


@pytest.mark.parametrize("change", (
    "reassigned", "promoted", "external replacement", "external during final validation",
))
def test_kiosk_redemption_rechecks_account_and_tuple_after_activation(redemption, change):
    state = redemption
    destination = (state.epoch, 420)
    replacement = (state.epoch, 60)
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    changed_at = []
    load = state.preferences.load

    def activate(uid, *_args, **_kwargs):
        assert uid == 1001 and state.accounts.extension == destination
        changed_at.append(len(state.accounts.events))
        if change == "external replacement":
            state.accounts.extension = replacement
        elif change == "reassigned":
            state.accounts.users[uid] = replace(state.accounts.users[uid], username="new-child")
            raise OSError("the account changed while activating the extension")
        elif change == "promoted":
            state.accounts.users[uid] = replace(state.accounts.users[uid], is_admin=True)

    def load_preferences(uid):
        if change == "external during final validation" and changed_at and state.accounts.extension == destination:
            state.accounts.extension = replacement
        return load(uid)

    external = change.startswith("external")
    with mock.patch.object(state.extensions, "set_enabled", side_effect=activate), \
            mock.patch.object(state.preferences, "load", side_effect=load_preferences):
        expected = BackendFailure if external else AccessDenied
        with pytest.raises(expected):
            state.use(before.revision, caller=991)

    assert len(changed_at) == 1
    events = state.accounts.events[changed_at[0]:]
    result = state.record()
    if external:
        assert state.accounts.extension == replacement
        assert state.accounts.filter == (False, ("/usr/bin/game", "org.example.Game"))
        assert result.saved is None and result.fixed is None and result.intent is None
        assert not any(event[0] == "set_extension" for event in events)
    else:
        assert state.accounts.extension == destination
        assert result == GrantRecord(1001, "child", result.revision)
        assert result.revision > before.revision
        assert not any(event[0].startswith(("set_", "terminate")) for event in events)


@pytest.mark.parametrize("interruption", (
    "before native send", "expires during recovery", "before grant", "before result", "unconfirmed result",
))
def test_redemption_recovery_does_not_restart_or_reopen_expired_access(redemption, interruption):
    state = redemption
    source = (state.epoch - 310, 210)
    destination = (state.epoch, 420)
    state.accounts.extension = source
    before = seed_record(state.store, saved=SavedBalance(300, 300))
    write = state.store.write

    def fail_result(record):
        if record.intent is None:
            if interruption == "unconfirmed result":
                write(record)
            raise GrantStoreError("the final result write could not be confirmed")
        return write(record)

    unpublished = interruption in {"before native send", "expires during recovery"}
    if unpublished:
        with mock.patch.object(state.accounts, "set_filter", side_effect=SystemExit):
            with pytest.raises(SystemExit):
                state.use(before.revision)
        assert not state.record().intent.publication_started
        assert state.accounts.extension == source
    elif interruption == "before grant":
        with mock.patch.object(state.accounts, "set_extension", side_effect=SystemExit):
            with pytest.raises(SystemExit):
                state.use(before.revision)
        assert state.accounts.extension == source
    else:
        with mock.patch.object(state.store, "write", side_effect=fail_result):
            with pytest.raises(RecoveryPending):
                state.use(before.revision)
        assert state.accounts.extension == destination
    if interruption != "expires during recovery":
        state.sleep(86_400)
    state.restart()
    events = state.accounts.events[:]
    set_filter = state.accounts.set_filter
    if interruption == "expires during recovery":
        def finish_day_then_apply(uid, value):
            if state.clock().timestamp() < sum(destination):
                state.sleep(86_400)
            set_filter(uid, value)

        with mock.patch.object(state.accounts, "set_filter", side_effect=finish_day_then_apply):
            assert state.broker.prepare_own_session(1001)
    else:
        assert state.broker.prepare_own_session(1001)
    strict_filter = (False, ("/usr/bin/game", "org.example.Game"))
    assert state.accounts.filter == strict_filter
    result = state.record()

    assert result.fixed is None
    assert result.saved == (before.saved if unpublished else None) and result.intent is None
    assert state.accounts.extension == (source if unpublished else destination)
    assert state.accounts.filter == strict_filter
    assert state.broker.get_time_status(0, 1001).one_time_grant_remaining_seconds == 0
    with pytest.raises(Stale):
        state.use(before.revision)
    terminations = [event for event in state.accounts.events[len(events):] if event[0] == "terminate_apps"]
    assert len(terminations) == 1  # The normal expired-session preparation owns termination.
    writes = [event[2] for event in state.accounts.events[len(events):] if event[0] == "set_extension"]
    assert writes == ([destination] if interruption == "before grant" else [])
    if unpublished:
        state.use(result.revision)
        assert state.record().fixed.credit_seconds == before.saved.seconds


if __name__ == "__main__":
    unittest.main()
