"""Policy and transactional behavior independent of D-Bus bindings."""

from __future__ import annotations

from common.oh_no_parent_control_ui.diagnostic_events import (
    emit_failure_once, error_code, get_logger, operation, record_exception,
)
from common.oh_no_parent_control_ui.app_policy import replacement_policy_ids
from common.oh_no_parent_control_ui import messages as m
from common.oh_no_parent_control_ui.localization import load_translations
from common.oh_no_parent_control_ui.approval_prompt import format_approval_message
from common.oh_no_parent_control_ui.languages import desktop_language_candidates
from common.oh_no_parent_control_ui.diagnostic_report import LANGUAGE_IDS, MAX_LANGUAGE_USERS
from .grant_diagnostics import GrantDiagnostics, buffer_saved_time_logs, log_pause_overrun, log_saved_time
from .execution_policy import ExecutionPolicyError
from .extension_manager import ChildExtensionFailed, ChildExtensionSessionLost, ChildExtensionUnavailable
import math
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import IO, Callable, Iterable, Literal, Protocol
from zoneinfo import ZoneInfo

from .config import Configuration, ConfigurationError, UINT32_MAX
from .desktops import (
    GDM, configured_login_manager, default_requires_child_extension,
    desktop_pairing, login_manager, needs_logind_protection, paired_session,
)
from .display_config import read_monitors_config
from .grant_store import (
    MAX_SAVED_SECONDS, UINT64_MAX, BridgeRepair, DailyCreditEdit, EntryAppPolicy, FixedGrant, GrantAccountError,
    GrantRecord, GrantStore, GrantStoreError, GrantTuple, PauseIntent, RedeemIntent, RedeemTimeState, SavedBalance,
    TimeSettingOwnership,
    beyond_daily_seconds, fixed_credit_fits, merged_saved_seconds, remaining_seconds, running_mode,
)
from .whats_new import WhatsNewCatalog, WhatsNewError
from .preferences import (
    MAX_DAILY_LIMIT_MINUTES, MIN_DAILY_LIMIT_MINUTES, PreferencesError, StoredPreferencesError,
    blocked_patterns, blocked_targets, validate_preferences, validate_language, validate_notifications,
    validate_time_grant_presets, MIN_TIME_GRANT_SECONDS, MAX_TIME_GRANT_SECONDS,
)
from .snap_identity import is_snap_target

LOG = get_logger("core")
_NO_ACKNOWLEDGEMENT = object()
MAX_LOCAL_MIDNIGHT_SECONDS = 26 * 60 * 60
MIN_REQUEST_SECONDS = MIN_TIME_GRANT_SECONDS
MAX_REQUEST_SECONDS = MAX_TIME_GRANT_SECONDS
MIN_MANAGED_UID = 1000
DAILY_SCHEDULE_FLAG = 1 << 0
DAILY_LIMIT_FLAG = 1 << 1
FULL_DAY_SCHEDULE = (0, 86400)
# D-Bus uint64 values used by GJS must remain exactly representable in Number.
MAX_SAFE_DEADLINE_USEC = (1 << 53) - 1
CLOCK_SAMPLE_TOLERANCE_USEC = 1000
CLOCK_SAMPLE_ATTEMPTS = 3
TRANSACTION_WAIT_SECONDS = 30
TIME_STATUS_RETRY_TRANSACTIONS = frozenset({"plasma-policy", "snap-policy"})
SESSION_LOCK_TIMEOUT_SECONDS = 5
SESSION_LOCK_POLL_SECONDS = 0.05
# A request that reaches a Plasma lock screen still starting ends that process.
# Repeat only an unconfirmed request, and no faster than this.
SESSION_LOCK_REPEAT_SECONDS = 1
EXPIRY_LOCK_WINDOW_SECONDS = 15
EXPIRY_LOCK_RETRY_SECONDS = 1
ZERO_TIME_LOCK_CHECK_SECONDS = 1
ENTRY_TIMER_RETRY_SECONDS = 1
# GNOME records a stretch of use as soon as it ends. Allow its write to arrive.
USAGE_RECORD_SECONDS = 5
ALLOWANCE_CHECK_INTERVAL = 0.2
TRANSFER_MARGIN_SECONDS = 5
PAUSE_SESSION_ENTRY_TIMEOUT_SECONDS = SESSION_LOCK_TIMEOUT_SECONDS + 2 * TRANSFER_MARGIN_SECONDS
GRAPHICAL_SESSION_TYPES = frozenset({"wayland", "x11"})
APPROVER_USERNAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*[$]?$")
UsageIntervals = tuple[tuple[int, int], ...]


class BrokerError(RuntimeError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.Failed"


class InvalidRequest(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.InvalidRequest"


class AccessDenied(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.AccessDenied"


class Busy(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.Busy"

    def __init__(self, *args, reason="other", transaction="other"):
        super().__init__(*args)
        self.reason = reason
        self.transaction = transaction


class DesktopInUse(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.DesktopInUse"


class SoftAppsGrantRunning(BrokerError):
    """Soft-app time runs on a fixed grant; pause or revoke it before saving settings."""
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.SoftAppsGrantRunning"


class SoftAppsDeadlineRunning(SoftAppsGrantRunning):
    """Soft-app time runs on a deadline; revoke it before saving settings."""
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.SoftAppsDeadlineRunning"


class Stale(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.Stale"


class _EntryDesktopClosed(Stale):
    """The background entry check no longer sees the same open desktop."""


class _NoPausableTime(Stale):
    """The running fixed grant contributes no time that can be transferred."""


class RecoveryPending(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.RecoveryPending"


class BackendFailure(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.BackendFailure"

    def __init__(self, *args, expected=False):
        super().__init__(*args)
        self.expected = expected  # Preserve normal retry/refusal replies on D-Bus.


class SessionReadFailure(BackendFailure):
    """The usable-time pass could not obtain a complete logind snapshot."""


class RollbackFailure(BrokerError):
    dbus_name = "com.puffyslippers.OhNoParentControl1.Error.RollbackFailure"


class NativeGrantRefused(BackendFailure):
    """A grant-dependent write was refused before dispatch or by the native service."""


class NativeBridgeScheduleChanged(NativeGrantRefused):
    """The native mode still matches, but its bridge schedule was replaced."""


class NativeTimerUnexpired(NativeGrantRefused):
    """The native timer was verified scheduled or running before disabling limits."""


class AccountMissing(LookupError):
    """AccountsService confirmed that a UID no longer exists."""


class GrantAccountChanged(AccessDenied):
    """The adapter confirmed an identity or eligibility change at a bound write."""


class _GrantAccountInvalidated(AccessDenied):
    """The previous account's transaction must stop without retry or rollback."""


class _GrantRecordSuperseded(Stale):
    """A newer durable grant record owns the account's state."""


class _EntryDailyExhausted(BrokerError):
    """Desktop entry no longer qualifies to start saved time."""


class _EntrySoftTimeEnded(BrokerError):
    """The grant needs strict app policy before the admission decision."""


class _EntrySavedGrantNotStarted(BackendFailure):
    """The grant was never issued and redemption recovered the saved time."""

    strict_policy_checked: bool = False
    close_against: tuple[GrantRecord, GrantTuple] | None = None


class _UnpublishedGrantExpired(BackendFailure):
    """The grant's planned end time passed before it could be issued."""


class _EntryAppFailure(BackendFailure):
    """Only app enforcement failed; usable time must still be checked."""

    retry: tuple[GrantRecord, GrantTuple] | None = None
    close_against: tuple[GrantRecord, GrantTuple] | None = None
    strict_policy_checked: bool = False
    closure_completed: bool = False


class _EntryReceiptPending(RecoveryPending):
    """A verified entry publication is waiting for durable receipt storage."""


class _EntryEffectUnavailable(BackendFailure):
    """Entry evidence could not be revalidated before an effect."""


_ENTRY_EFFECT_CHECK: ContextVar[Callable[[], None] | None] = ContextVar("entry_effect_check", default=None)


@contextmanager
def entry_effect(check: Callable[[], None] | None):
    """Bind the current entry check only while dispatching one effect."""
    token = _ENTRY_EFFECT_CHECK.set(check)
    try:
        yield
    finally:
        _ENTRY_EFFECT_CHECK.reset(token)


def check_entry_effect() -> None:
    """Revalidate the entry just before an adapter applies the effect."""
    _check_entry_effect(_ENTRY_EFFECT_CHECK.get())


def _check_entry_effect(check: Callable[[], None] | None) -> None:
    if check is not None:
        try:
            check()
        except (AccessDenied, Stale, RecoveryPending, RollbackFailure):
            raise
        except Exception as error:
            raise _EntryEffectUnavailable("desktop entry could not be revalidated") from error


def emit_backend_failure(error: BrokerError, *, original=None) -> None:
    if (isinstance(error, RollbackFailure) or
            (isinstance(error, BackendFailure) and not error.expected)):
        emit_failure_once("broker", "backend", error, original=original)


@contextmanager
def _entry_app_operation(message):
    try:
        yield
    except (AccessDenied, Stale, RecoveryPending, RollbackFailure, _EntryAppFailure, _EntryEffectUnavailable):
        raise
    except Exception as error:
        raise _EntryAppFailure(message) from error


@contextmanager
def _report_grant_recovery(stage):
    try:
        yield
    except (RecoveryPending, RollbackFailure):
        log_saved_time("grant.recovery", stage=stage, outcome="pending")
        raise
    except Exception:
        log_saved_time("grant.recovery", stage=stage, outcome="failed")
        raise


@dataclass(frozen=True)
class UserAccount:
    uid: int
    username: str
    label: str
    is_admin: bool
    is_system: bool
    is_local: bool
    is_locked: bool = False
    icon_file: str = ""
    is_interactive: bool = True
    desktop_language: str = ""


@dataclass(frozen=True)
class TimeStatus:
    daily_allowance_remaining_seconds: int
    one_time_grant_remaining_seconds: int
    additional_one_time_grant_seconds: int
    calculated_active_extension_seconds: int


@dataclass(frozen=True)
class _UsableDeadline:
    daily_monotonic: float | None
    grant_epoch: int | None


@dataclass(frozen=True)
class GrantStatus:
    revision: int
    evaluated_at_epoch_seconds: int
    daily_remaining_seconds: int
    grant_remaining_seconds: int
    total_seconds: int
    running_remaining_seconds: int
    running_beyond_daily_seconds: int
    saved_seconds: int
    running_mode: str
    running_end_epoch_seconds: int
    estimate_seconds: int
    counting: bool
    soft_app_seconds: int
    soft_app_open: bool


@dataclass(frozen=True)
class SessionState:
    path: str
    session_id: str
    uid: int
    remote: bool
    active: bool
    locked: bool
    state: str
    kind: str
    started_monotonic: int
    service: str = ""  # The sign-in service of a user-class session
    desktop: str = ""
    idle: bool | None = None
    idle_since_monotonic: int = 0
    observed_at_epoch: float | None = field(default=None, compare=False)


@dataclass
class _ObservedEntry:
    session: SessionState
    observed_at: int
    reported_failure: tuple[GrantRecord, GrantTuple] | None = None


@dataclass(frozen=True)
class SavedTimeContext:
    caller_uid: int
    sender: str
    request_kind: str
    target: UserAccount
    preferences: dict
    session: SessionState | None
    desktops_locked: bool = False


@dataclass(frozen=True)
class DeferredApproval:
    correlation_id: str
    result_code: str
    pause_error: str = ""
    saved_seconds: int | None = None


@dataclass(frozen=True)
class DailyUse:
    """One reading of a child's use of the daily allowance.

    ``open_since`` is when GNOME's current stretch of use began, in epoch
    seconds. It is None while GNOME is not counting. ``counted_by_broker``
    marks a stretch on desktops whose use the broker counts and records.
    """
    recorded: UsageIntervals
    open_since: float | None = None
    counted_by_broker: bool = False


@dataclass(frozen=True)
class _ActivePause:
    uid: int
    released: threading.Event = field(default_factory=threading.Event)
    waiter: threading.Lock = field(default_factory=threading.Lock)


@dataclass(eq=False)
class _GrantObservation:
    first_revision: int
    last_revision: int


@dataclass
class _RedeemAttempt:
    record: GrantRecord
    intent: RedeemIntent
    check_handoff: Callable[[], None] | None = None
    external: GrantTuple | None = None
    termination_may_have_changed_processes: bool = False
    original_filter: tuple[bool, tuple[str, ...]] | None = None
    keep_entry_filter: bool = False
    entry_closure_attempted: bool = False
    entry_restore_failure: _EntryAppFailure | None = None
    requires_child_extension: bool = True
    publication_uncertain: bool = field(init=False)

    def __post_init__(self):
        self.publication_uncertain = self.intent.publication_started


class Approval(Protocol):
    outcome: str

    def admit(self) -> bool: ...


class DeferredAuthorization(Approval, Protocol):
    session: SessionState | None

    def authenticate(self, target_label: str, approver_username: str, message: str) -> str: ...
    def admit(self, *, validate: Callable[[], None] | None = None,
              without_authentication: bool = False) -> bool: ...


class Authorizer(Protocol):
    def check(self, request_kind: str, sender: str, correlation_id: str, target_label: str,
              approver_username: str, message: str) -> AbstractContextManager[Approval]: ...
    def watch_deferred(self, request_kind: str, sender: str, correlation_id: str,
                       caller_uid: int) -> AbstractContextManager[DeferredAuthorization]: ...


class Accounts(Protocol):
    snap_policy_enabled: bool

    def list_users(self, *, strict: bool = False) -> tuple[UserAccount, ...]: ...
    def diagnostic_user_roles(self, *, excluded_uid: int, deadline: float,
                              limit: int) -> tuple[str, list[tuple[int, str]]]: ...
    def get_user(self, uid: int) -> UserAccount: ...
    def bind_grant_mutations(self, uid: int, username: str, *,
                             publication_deadline: int | None = None,
                             expected_extension: GrantTuple | None = None,
                             require_active_extension: bool = False,
                             require_enabled_limits: bool = False) -> AbstractContextManager[None]: ...
    def get_filter(self, target_uid: int) -> tuple[bool, tuple[str, ...]]: ...
    def validate_filter(self, target_uid: int, value: tuple[bool, tuple[str, ...]]) -> None: ...
    def set_filter(self, target_uid: int, value: tuple[bool, tuple[str, ...]], *,
                   expected: tuple[bool, tuple[str, ...]] | None = None) -> bool | None: ...
    def confirm_blocked(self, target_uid: int, targets: tuple[str, ...], patterns: tuple[str, ...]) -> None: ...
    def owns_snap_policy(self, uid: int) -> bool: ...
    def sync_snap_policy(self, uid: int, strict: tuple[str, ...], active: tuple[str, ...],
                         soft_end: int, *, required: bool) -> None: ...
    def prune_snap_policy(self, uids: set[int]) -> None: ...
    def get_extension(self, target_uid: int, *, deadline: float | None = None) -> GrantTuple: ...
    def set_extension(self, target_uid: int, value: GrantTuple, *,
                      deadline: float | None = None, wall_deadline: float | None = None) -> None: ...
    def get_limit_type(self, target_uid: int) -> int: ...
    def set_limit_type(self, target_uid: int, value: int, *, require_inactive_extension: bool = False,
                       require_active_extension: bool = False, expected: int | None = None,
                       expected_schedule: tuple[int, int] | None = None) -> bool: ...
    def get_daily_limit(self, target_uid: int) -> int: ...
    def set_daily_limit(self, target_uid: int, value: int, *, expected: int | None = None) -> bool: ...
    def get_daily_schedule(self, target_uid: int) -> tuple[int, int]: ...
    def set_daily_schedule(self, target_uid: int, value: tuple[int, int], *,
                           expected: tuple[int, int] | None = None) -> bool: ...
    def get_saved_session(self, target_uid: int) -> dict[str, str]: ...
    def set_saved_session(self, target_uid: int, name: str, value: str) -> None: ...


class Preferences(Protocol):
    def load(self, uid: int) -> dict: ...
    def load_committed_daily_allowance(self, uid: int, minutes: int) -> dict | None: ...
    def save(self, uid: int, preferences: object) -> dict: ...
    def update_request(self, uid: int, selected: str, custom: float,
                       allow_soft: bool, last_selected_approver_uid: int = 0,
                       custom_unit: str = "minutes") -> dict: ...
    def update_request_muted(self, uid: int, surface: str, muted: bool) -> dict: ...
    def update_language(self, uid: int, language: object) -> str: ...
    def acknowledge_whats_new(self, uid: int, record_id: str, retained: set[str]) -> list[str]: ...


class Extensions(Protocol):
    def set_enabled(self, uid: int, enabled: bool, *,
                    recover_global_switch: bool = False) -> Callable[[], None] | None: ...


class TimerUsage(Protocol):
    def query_usage(self, uid: int, *,
                    timeout_seconds: float | None = None) -> UsageIntervals: ...
    def query_usage_as(
            self, uid: int, approver: UserAccount) -> UsageIntervals: ...
    def record_usage(self, uid: int, start: int, end: int) -> None: ...


class SessionOwnerChanged(RuntimeError):
    """The pinned session manager was replaced. Its session IDs are no longer valid."""


class Sessions(Protocol):
    def resolve(self, sender: str, *,
                timeout_seconds: float = SESSION_LOCK_TIMEOUT_SECONDS) -> SessionState | None: ...
    def get(self, path: str, *, timeout_seconds: float) -> SessionState: ...
    def find(self, path: str, *, timeout_seconds: float) -> SessionState | None: ...
    def for_user(self, uid: int | None, *, timeout_seconds: float) -> tuple[SessionState, ...]: ...
    def locker_session(self, uid: int, pid: int, *, timeout_seconds: float) -> SessionState: ...
    def lock(self, session_id: str, *, timeout_seconds: float) -> None: ...
    def set_idle_hint(self, path: str, idle: bool, *, timeout_seconds: float) -> None: ...
    def preparing_for_sleep_or_shutdown(self, *, timeout_seconds: float) -> bool: ...
    def delay_sleep_and_shutdown(self, *, timeout_seconds: float) -> IO[bytes]: ...
    def pin(self, *, timeout_seconds: float) -> Sessions: ...
    def verify_owner(self, *, timeout_seconds: float) -> None: ...
    def send_session_action(self, session: SessionState, method: str) -> None: ...


RunningAppPolicies = dict[str, tuple[tuple[str, ...], tuple[str, ...]]]


class RunningApps(Protocol):
    def verified_targets(self, targets: tuple[str, ...]) -> tuple[str, ...]: ...
    def has_running(self, target_uid: int, targets: tuple[str, ...],
                    patterns: tuple[str, ...]) -> bool: ...
    def list_running(self, target_uid: int, policies: RunningAppPolicies) -> tuple[str, ...]: ...
    def preflight(self, target_uid: int, targets: tuple[str, ...],
                  patterns: tuple[str, ...]) -> None: ...
    def terminate(self, target_uid: int, targets: tuple[str, ...],
                  patterns: tuple[str, ...]) -> int: ...


class LogindPolicy(Protocol):
    def owned_uids(self) -> set[int]: ...
    def set_enabled(self, uid: int, enabled: bool) -> None: ...


def calculate_active_extension_seconds(
        daily_allowance_remaining_seconds: int,
        one_time_grant_remaining_seconds: int,
        additional_one_time_grant_seconds: int) -> int:
    values = (
        daily_allowance_remaining_seconds,
        one_time_grant_remaining_seconds,
        additional_one_time_grant_seconds,
    )
    if any(type(value) is not int or not 0 <= value <= UINT32_MAX
           for value in values):
        raise InvalidRequest("remaining-time values must be unsigned 32-bit integers")
    calculated = max(values[0], values[1]) + values[2]
    if calculated > UINT32_MAX:
        raise InvalidRequest("calculated ActiveExtension is too large")
    return calculated


def local_now() -> datetime:
    """Read the system timezone's transition rules, including tomorrow's offset.

    Reopen the OS timezone file so a timezone change takes effect without a
    broker restart. astimezone() without a zone would retain only today's offset.
    """
    try:
        with open("/etc/localtime", "rb") as source:
            zone = ZoneInfo.from_file(source)
        return datetime.now(zone)
    except (OSError, ValueError) as error:
        raise BackendFailure("local timezone is unavailable") from error


def seconds_until_local_midnight(now: datetime) -> int:
    return _local_midnight_epoch(now) - int(now.timestamp())


def _approval_deadline_label(end: int, now: datetime) -> str:
    try:
        deadline = datetime.fromtimestamp(end, now.tzinfo)
    except (OverflowError, OSError, ValueError):
        # Preserve the exact Unix timestamp when the local date is out of range.
        return f"@{end}"
    clock = deadline.strftime("%H:%M")
    return clock if deadline.date() == now.date() else f"{deadline.date().isoformat()} {clock}"


def _local_midnight_epoch(now: datetime) -> int:
    if now.tzinfo is None:
        raise ValueError("approval time must be timezone-aware")
    tomorrow = now.date() + timedelta(days=1)
    midnight = datetime.combine(tomorrow, datetime.min.time(), tzinfo=now.tzinfo)
    end = int(midnight.timestamp())
    seconds = end - int(now.timestamp())
    if not 0 < seconds <= MAX_LOCAL_MIDNIGHT_SECONDS:
        raise BackendFailure("local-midnight duration is outside the safe range")
    return end


def _valid_usage_interval(start: int, end: int) -> bool:
    return type(start) is int and type(end) is int and 0 <= start <= end


def _merge_usage_intervals(intervals: Iterable[tuple[int, int]]) -> list[tuple[int, int]]:
    merged = []
    for start, end in sorted(intervals):
        if not merged or start > merged[-1][1]:
            merged.append((start, end))
        elif end > merged[-1][1]:
            merged[-1] = (merged[-1][0], end)
    return merged


def _same_session(left: SessionState, right: SessionState) -> bool:
    return (left.path, left.session_id, left.uid, left.started_monotonic) == (
        right.path, right.session_id, right.uid, right.started_monotonic,
    )


def _live_desktop_pairing(session: SessionState):
    if session.remote or session.state == "closing":
        return None
    return desktop_pairing(session.service, session.desktop, session.kind)


def _broker_records(session: SessionState) -> bool:
    pairing = _live_desktop_pairing(session)
    return pairing is not None and pairing.broker_records_use


def _protects_logind(session: SessionState) -> bool:
    pairing = _live_desktop_pairing(session)
    return pairing is not None and pairing.protects_logind


def _same_policy(left: dict, right: dict) -> bool:
    """Compare what policy transactions own; personal and request choices have their own writers."""
    def owned(value):
        return {key: item for key, item in value.items() if key not in ("personal", "request")}
    return owned(left) == owned(right)


class Broker:
    def __init__(self, config_loader: Callable[[], Configuration], authorizer: Authorizer,
                 accounts: Accounts, preferences: Preferences | None = None,
                 extensions: Extensions | None = None, timer_usage: TimerUsage | None = None,
                 application_catalog: Callable[[UserAccount], tuple[dict, ...]] | None = None,
                 running_apps: RunningApps | None = None,
                 *, monotonic=time.monotonic, realtime=time.time,
                 now=local_now, caller_alive=lambda _sender: True,
                 whats_new_loader=WhatsNewCatalog.load,
                 grant_store: GrantStore | None = None,
                 sessions: Sessions | None = None, sleep=time.sleep,
                 monitors_reader: Callable[..., str] = read_monitors_config,
                 on_soft_app_end: Callable[[], None] = lambda: None,
                 plasma_policy: LogindPolicy | None = None):
        self._config_loader = config_loader
        self._authorizer = authorizer
        self._accounts = accounts
        self._has_snap_policy = getattr(accounts, "snap_policy_enabled", False) is True
        self._recovering_startup = False
        self._preferences = preferences
        self._extensions = extensions
        self._timer_usage = timer_usage
        self._application_catalog = application_catalog
        self._running_apps = running_apps
        self._monotonic = monotonic
        self._realtime = realtime
        self._now = now
        self._caller_alive = caller_alive
        self._whats_new_loader = whats_new_loader
        self._grant_store = grant_store
        self._sessions = sessions
        self._plasma_policy = plasma_policy
        self._sleep = sleep
        self._monitors_reader = monitors_reader
        # Wakes the periodic pass when a grant record gets a new soft-app end time.
        self._on_soft_app_end = on_soft_app_end
        # Each child's last seen soft-app end: its grant, end time and whether it is done.
        self._soft_app_ends: dict[int, tuple[GrantTuple, int, bool]] = {}
        self._entry_desktop_lock = threading.Lock()
        self._open_entry_desktops: dict[str, SessionState] | None = None
        self._unavailable_entry_desktops: dict[str, SessionState] = {}
        self._observed_entries: dict[int, _ObservedEntry] = {}
        self._pending_session_entries: dict[int, tuple[list[SessionState], _ObservedEntry | None]] = {}
        # Unrecorded stretches on desktops the broker counts: session path to
        # child, start and, once the session is gone, end.
        self._counted_stretches: dict[str, tuple[int, int, int | None]] = {}
        self._sleep_delay = None
        # Daily use pauses during sleep. Running grants still expire on wall time.
        self._usable_deadlines: dict[int, _UsableDeadline] = {}
        self._expiry_lock_retries: dict[str, tuple[SessionState, float]] = {}
        # Desktops the last pass left natively locked with no usable time.
        # The child's own processes can end that lock without a signal.
        self._zero_time_locks: dict[str, SessionState] = {}
        # Desktops that end usable time themselves, locked or left and not yet
        # checked open. Logind signals when such a lock ends, so the pass it
        # wakes is their check. A reopened desktop keeps one deadline for
        # its previous usage record to settle.
        self._locked_desktops: dict[str, tuple[SessionState, float | None]] = {}
        # Locks and switches away that logind signalled since a pass last read
        # the sessions. A lock can end again before any pass reads it.
        self._left_desktops: set[str] = set()
        self._request_lock = threading.Lock()
        # Native entry publications whose exact grant revision could not be
        # updated durably. Access is serialized by the request lock.
        self._entry_receipts: dict[int, GrantRecord] = {}
        # A replaced timer cannot revive its old app retry while clearing the
        # marker is unavailable. These exact records are scoped to this lock.
        self._entry_retry_invalidations: dict[int, GrantRecord] = {}
        # A successful foreground check may precede logind's open transition.
        self._entry_checks: dict[int, tuple[GrantTuple, tuple[str, int] | None]] = {}
        self._approval_lock = threading.Lock()
        self._grant_fence_lock = threading.Lock()
        self._grant_fences: dict[int, tuple[int, int]] = {}
        self._grant_observations: dict[int, set[_GrantObservation]] = {}
        self._grant_publications = 0
        self._request_lock_diagnostic = None
        self._active_pause: _ActivePause | None = None
        # Keep both revisions together so a status read can distinguish a
        # policy refresh from an overlap that also included another transaction.
        self._last_transaction = (0, 0, "other")
        self._grant_diagnostics = GrantDiagnostics()
        self._exhausted_daily_usage: dict[int, tuple[int, int] | None] = {}

    @property
    def _transaction_revision(self):
        return self._last_transaction[0]

    def _acquire_request_lock(self, diagnostic_kind="other", *, timeout=0):
        if not self._request_lock.acquire(timeout=timeout):
            try:
                owner = self._request_lock_diagnostic
                LOG.info("core.transaction-busy", requested=diagnostic_kind,
                         holder=owner[0] if owner else "other",
                         elapsed_ms=min(2147483647, max(0, int((time.monotonic() - owner[1]) * 1000))) if owner else 0,
                         holder_known=owner is not None)
            except Exception:
                pass
            return False
        revision, other_revision, _ = self._last_transaction
        revision += 1
        if diagnostic_kind not in TIME_STATUS_RETRY_TRANSACTIONS:
            other_revision = revision
        self._last_transaction = revision, other_revision, diagnostic_kind
        try:
            self._request_lock_diagnostic = (diagnostic_kind, time.monotonic())
        except Exception:
            self._request_lock_diagnostic = None
        return True

    def _release_request_lock(self):
        # Clear before unlocking; a new owner must never inherit old metadata.
        # This advisory snapshot does not authorize or synchronize any work.
        self._request_lock_diagnostic = None
        pause = self._active_pause
        self._active_pause = None
        self._request_lock.release()
        if pause is not None:
            pause.released.set()

    @contextmanager
    def _transaction(self, diagnostic_kind):
        """Hold the transaction lock, first waiting for another transaction to finish."""
        if not self._acquire_request_lock(diagnostic_kind, timeout=TRANSACTION_WAIT_SECONDS):
            raise Busy("another request is already in progress")
        try:
            yield
        finally:
            self._release_request_lock()

    @contextmanager
    def _approval_slot(self):
        """Admit one request that can prompt. Its prompt never holds the transaction lock."""
        if not self._approval_lock.acquire(blocking=False):
            raise Busy("another request is already in progress")
        try:
            yield
        finally:
            self._approval_lock.release()

    def _extension_window_elapsed(self, deadline, wall_deadline):
        return ((deadline is not None and self._monotonic() >= deadline) or
                (wall_deadline is not None and self._now().timestamp() >= wall_deadline))

    def _write_extension(self, uid, value, *, deadline=None, wall_deadline=None, readback=None, check_attempt=None):
        if self._extension_window_elapsed(deadline, wall_deadline):
            raise TimeoutError("extension write window elapsed")
        self._grant_diagnostics.write_started(uid)
        bounds = {} if deadline is None else {"deadline": deadline}
        wall_bound = {} if wall_deadline is None else {"wall_deadline": wall_deadline}
        stage = "extension-write"
        try:
            with entry_effect(check_attempt):
                self._accounts.set_extension(uid, value, **bounds, **wall_bound)
            if self._extension_window_elapsed(deadline, wall_deadline):
                raise TimeoutError("extension write window elapsed")
            stage = "extension-readback"
            live = self._accounts.get_extension(uid, **bounds) if readback is None else readback()
            if live != value:
                raise BackendFailure("extension verification failed")
            if self._extension_window_elapsed(deadline, wall_deadline):
                raise TimeoutError("extension verification window elapsed")
        except Exception:
            if deadline is not None:
                log_pause_overrun(self._monotonic, deadline, stage)
            raise
        try:
            self._grant_diagnostics.wrote(uid, value)
            self._observe_grant(uid, *value)
        except Exception:
            get_logger("grant").warning("grant.invalid")

    def _prepare_time_state(self, uid, limit_type, daily_limit, *, check_account=lambda: None):
        # Malcontent 0.14 checks extensions even when LimitType is zero, then
        # asserts that a current extension has enabled limits. Clearing a grant
        # under an exhausted daily limit instead emits a lockable zero estimate.
        # A full-day, schedule-only bridge avoids both intermediate states. Its
        # local wall-clock range stays usable on 25-hour days too; a maximum
        # daily allowance does not. Keep the original schedule until finalization.
        if self._accounts.get_limit_type(uid) != 0 or limit_type != 0:
            check_account()
            self._accounts.set_daily_schedule(uid, FULL_DAY_SCHEDULE)
            if self._accounts.get_daily_schedule(uid) != FULL_DAY_SCHEDULE:
                raise BackendFailure("daily-schedule verification failed")
            check_account()
            self._accounts.set_limit_type(uid, DAILY_SCHEDULE_FLAG)
            if self._accounts.get_limit_type(uid) != DAILY_SCHEDULE_FLAG:
                raise BackendFailure("limit-type verification failed")
        check_account()
        self._accounts.set_daily_limit(uid, daily_limit)
        if self._accounts.get_daily_limit(uid) != daily_limit:
            raise BackendFailure("daily-limit verification failed")

    def _prepare_entry_time_state(self, attempt: _RedeemAttempt, state: RedeemTimeState, daily_limit: int) -> None:
        self._prepare_guarded_time_state(attempt.record, state, daily_limit, self._entry_time_writer(attempt))

    def _entry_time_writer(self, attempt: _RedeemAttempt):
        def write(record, state):
            self._write_redeem_intent(attempt, replace(record.intent, time_state=state))
            return attempt.record

        return write

    def _write_bridge_time_state(self, record: GrantRecord, state: RedeemTimeState) -> GrantRecord:
        bridge = replace(record.bridge_repair, time_state=state)
        return self._write_grant_record(record, replace(record, bridge_repair=bridge))

    def _prepare_guarded_time_state(self, record, state, daily_limit, update, *,
                                    schedule_bridge=True, expected_state=None) -> GrantRecord:
        expected_state = expected_state or state
        settings = []
        if schedule_bridge:
            settings.extend((("daily_schedule", FULL_DAY_SCHEDULE), ("limit_type", DAILY_SCHEDULE_FLAG)))
        settings.append(("daily_limit", daily_limit))
        for field, value in settings:
            bridge = record.bridge_repair
            retain_target = (field == "daily_limit" and bridge is not None and bridge.live_daily_limit is not None and
                             bridge.live_daily_limit != state.daily_limit)
            record, state = self._write_owned_time_setting(
                record, state, field, value, expected=getattr(expected_state, field), update=update, required=True,
                retain_target=retain_target,
                expected_schedule=FULL_DAY_SCHEDULE if field == "limit_type" else None,
            )
        return record

    @staticmethod
    def _time_owner(record, state, field, values, update):
        if values != getattr(state.owned, field):
            state = replace(state, owned=replace(state.owned, **{field: values}))
            record = update(record, state)
        return record, state

    def _write_owned_time_setting(self, record, state, field, value, *, expected, update, required=False,
                                   require_active_extension=False, retain_target=False, expected_schedule=None):
        uid = record.uid
        self._check_current_grant_record(record)
        read = getattr(self._accounts, f"get_{field}")
        write = getattr(self._accounts, f"set_{field}")
        owned = getattr(state.owned, field)
        live = read(uid)
        if live != expected:
            record, state = self._time_owner(record, state, field, (), update)
            if required:
                raise Stale("native time settings changed during session entry")
            return record, state
        installed = (value,) if retain_target or value != getattr(state, field) else ()
        if value == live:
            return self._time_owner(record, state, field, installed, update)
        prior = (live,) if live in owned else ()
        staged = prior + installed
        record, state = self._time_owner(record, state, field, staged, update)
        self._check_current_grant_record(record)
        guard = {"require_inactive_extension": True} if field == "limit_type" and value == 0 else {}
        if require_active_extension:
            guard["require_active_extension"] = True
        if expected_schedule is not None:
            guard["expected_schedule"] = expected_schedule
        try:
            changed = write(uid, value, expected=live, **guard)
        except NativeGrantRefused:
            self._time_owner(record, state, field, prior, update)
            raise
        if changed is False:
            record, state = self._time_owner(record, state, field, (), update)
            if required:
                raise Stale("native time settings changed during session entry")
            return record, state
        if read(uid) != value:
            self._time_owner(record, state, field, (), update)
            raise BackendFailure("entry time settings could not be verified")
        return self._time_owner(record, state, field, installed, update)

    def _restore_owned_time_setting(self, record, state, field, value, update, *, keep=False,
                                     require_active_extension=False, retain_target=False, expected_schedule=None):
        values = getattr(state.owned, field)
        if not values:
            return record, state
        self._check_current_grant_record(record)
        live = getattr(self._accounts, f"get_{field}")(record.uid)
        if live not in values:
            return self._time_owner(record, state, field, (), update)
        if keep:
            return self._time_owner(record, state, field, (live,), update)
        return self._write_owned_time_setting(record, state, field, value, expected=live, update=update,
                                               require_active_extension=require_active_extension,
                                               retain_target=retain_target, expected_schedule=expected_schedule)

    def _finish_time_state(self, uid, limit_type, daily_schedule, extension):
        self._write_extension(uid, extension)
        self._finalize_time_state(uid, limit_type, daily_schedule)

    def _finalize_time_state(self, uid, limit_type, daily_schedule, *, check_account=lambda: None,
                             handoff: _RedeemAttempt | None = None):
        check_account()
        if handoff is None:
            self._accounts.set_limit_type(uid, limit_type)
            if self._accounts.get_limit_type(uid) != limit_type:
                raise BackendFailure("limit-type verification failed")
        elif handoff.intent.time_state is not None:
            self._restore_owned_time_setting(handoff.record, handoff.intent.time_state, "limit_type", limit_type,
                                             self._entry_time_writer(handoff))
        check_account()
        if handoff is None:
            self._accounts.set_daily_schedule(uid, daily_schedule)
            if self._accounts.get_daily_schedule(uid) != daily_schedule:
                raise BackendFailure("daily-schedule verification failed")
        elif handoff.intent.time_state is not None:
            self._restore_owned_time_setting(handoff.record, handoff.intent.time_state, "daily_schedule", daily_schedule,
                                             self._entry_time_writer(handoff))

    def _write_time_state(self, uid, limit_type, daily_limit, daily_schedule, extension):
        self._prepare_time_state(uid, limit_type, daily_limit)
        self._finish_time_state(uid, limit_type, daily_schedule, extension)

    def _disable_with_entry_repair(self, target, old_type, old_cap, old_schedule) -> tuple[int, int]:
        record = self._load_saved_time_record(target)
        snapshot = RedeemTimeState(old_type, old_cap, old_schedule)
        uid = record.uid
        with self._accounts.bind_grant_mutations(uid, record.username):
            self._check_current_grant_record(record)
            deferred = record.entry_time_restore
            # The current native snapshot supersedes any stale entry claim.
            # Still-owned fields retain their original, final recovery target.
            owned = TimeSettingOwnership(
                (old_type,) if old_type in deferred.owned.limit_type else (),
                (old_cap,) if old_cap in deferred.owned.daily_limit else (),
                (old_schedule,) if old_schedule in deferred.owned.daily_schedule else (),
            )
            state = RedeemTimeState(
                deferred.limit_type if owned.limit_type else old_type,
                deferred.daily_limit if owned.daily_limit else old_cap,
                deferred.daily_schedule if owned.daily_schedule else old_schedule,
                owned,
            )
            bridge = BridgeRepair((0, 0), state, live_daily_limit=old_cap if not state.limit_type else None)
            record = self._write_grant_record(record, replace(
                record, bridge_repair=bridge, entry_time_restore=None,
            ))
            record = self._prepare_guarded_time_state(record, state, 0, self._write_bridge_time_state,
                                                      schedule_bridge=bool(old_type), expected_state=snapshot)
            self._check_current_grant_record(record)
            self._write_extension(uid, (0, 0))
            if old_type:
                record, state = self._write_owned_time_setting(
                    record, record.bridge_repair.time_state, "limit_type", 0, expected=DAILY_SCHEDULE_FLAG,
                    update=self._write_bridge_time_state, required=True, retain_target=True,
                )
            state = record.bridge_repair.time_state
            self._restore_owned_time_setting(record, state, "daily_schedule", state.daily_schedule,
                                             self._write_bridge_time_state)
            return state.daily_schedule

    def _observe_grant(self, uid, issued, duration, *, is_current=None):
        try:
            self._grant_diagnostics.observe(
                uid, (issued, duration), self._now(), time.clock_gettime(time.CLOCK_BOOTTIME),
                is_current=is_current,
            )
        except Exception:
            # Diagnostics cannot turn a policy operation into a failure.
            get_logger("grant").warning("grant.invalid")

    def observe_grants(self):
        """Read live state after supported account-change signals or periodic checks."""
        revision = self._transaction_revision

        def is_current():
            return not self._request_lock.locked() and self._transaction_revision == revision

        if not is_current():
            return
        config = self._load_config()
        for account in self._accounts.list_users():
            if not is_current():
                return
            if self._eligible(config, account):
                value = self._accounts.get_extension(account.uid)
                self._observe_grant(account.uid, *value, is_current=is_current)

    def collect_extension_diagnostics(self) -> None:
        """Observe eligible child sessions without mutating saved policy."""
        if self._extensions is None:
            return
        config = self._load_config()
        users = [user for user in self._accounts.list_users() if self._eligible(config, user)]
        if needs_logind_protection() and self._sessions is not None:
            # One bounded snapshot for the entire report, including mixed desktops.
            # On failure the export handler records an unavailable observation.
            sessions = self._sessions.for_user(None, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            pairings = {}
            for session in sessions:
                pairing = _live_desktop_pairing(session)
                if pairing is not None:
                    pairings[session.uid] = pairings.get(session.uid, False) or pairing.requires_child_extension
            default = default_requires_child_extension()
            users = [user for user in users if pairings.get(user.uid, default)]
        if not users:
            return
        states, references = {}, {}
        for user in users:
            with operation() as reference:
                references[user.uid] = reference
                try:
                    states[user.uid] = "on" if self._preferences.load(user.uid)["parent_control_enabled"] else "off"
                except Exception as error:
                    states[user.uid] = "unknown"
                    record_exception(error)
        from .dependency_diagnostics import collect_gnome_shell_diagnostics
        try:
            collect_gnome_shell_diagnostics((user.uid for user in users), operation_ids=references)
        except Exception:
            get_logger("extension-manager").warning("extension-manager.shell-history", outcome="unavailable", count=0)
        self._extensions.collect_diagnostics((user.uid for user in users), saved_states=states,
                                             operation_ids=references)

    def _requires_child_extension(self, uid: int) -> bool:
        default = default_requires_child_extension()
        if self._sessions is not None and (not default or needs_logind_protection()):
            try:
                sessions = self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            except Exception:
                # The default only describes a signed-out child. A failed
                # query could hide a live GNOME session that needs activation.
                return True
            else:
                pairings = [pairing for session in sessions if (pairing := _live_desktop_pairing(session)) is not None]
                if pairings:
                    return any(pairing.requires_child_extension for pairing in pairings)
        return default

    def plasma_panel_targets(self) -> tuple[tuple[SessionState, UserAccount, bool], ...] | None:
        """Read the saved choice for each eligible account with a paired Plasma session."""
        revision = self._transaction_revision
        if self._request_lock.locked():
            return None
        config = self._load_config()
        users = {user.uid: user for user in self._accounts.list_users() if self._eligible(config, user)}
        sessions = self._sessions.for_user(None, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        targets = []
        for session in sessions:
            pairing = _live_desktop_pairing(session)
            user = users.get(session.uid)
            if user is not None and pairing is not None and not pairing.requires_child_extension:
                try:
                    enabled = self._load_request_preferences(user.uid)["parent_control_enabled"]
                except BackendFailure as error:
                    LOG.warning("core.plasma-panel", stage="preferences", error_type=error_code(error))
                else:
                    targets.append((session, user, enabled))
        # Never knowingly publish preferences seen while a transaction was
        # still writing. The worker repeats its observation on the next pass.
        return tuple(targets) if revision == self._transaction_revision else None

    def plasma_panel_target_revision(self, expected: SessionState, user: UserAccount, enabled: bool) -> int | None:
        """Revalidate an effect after potentially slow child-bus discovery."""
        revision = self._transaction_revision
        if self._request_lock.locked():
            return None
        session = self._sessions.find(expected.path, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        pairing = _live_desktop_pairing(session) if session is not None else None
        if pairing is None or pairing.requires_child_extension or not _same_session(session, expected):
            return None
        config = self._load_config()
        try:
            current = self._accounts.get_user(user.uid)
        except AccountMissing:
            return None
        if (current == user and self._eligible(config, current) and
                self._load_request_preferences(user.uid)["parent_control_enabled"] == enabled and
                self.plasma_panel_revision_is_current(revision)):
            return revision
        return None

    def plasma_panel_revision_is_current(self, revision: int) -> bool:
        """Check whether a write overlapped a broker policy transaction."""
        return not self._request_lock.locked() and self._transaction_revision == revision

    def refresh_enabled_extensions(self) -> tuple[int, ...]:
        """Reassert enabled children; retry unavailable child integrations at startup."""
        config = self._load_config()
        if self._preferences is None:
            raise BackendFailure("extension management is unavailable")
        try:
            users = self._accounts.list_users()
        except Exception as error:
            raise BackendFailure("managed accounts are unavailable") from error

        refreshed = []
        for user in users:
            if not self._eligible(config, user) or not self._requires_child_extension(user.uid):
                continue
            with operation():
                try:
                    preferences = self._preferences.load(user.uid)
                    if preferences["parent_control_enabled"]:
                        if self._extensions is None:
                            raise BackendFailure("extension management is unavailable")
                        LOG.info("core.extension-startup", outcome="started")
                        try:
                            self._extensions.set_enabled(user.uid, True, recover_global_switch=True)
                        except (ChildExtensionUnavailable, ChildExtensionFailed) as error:
                            if isinstance(error, ChildExtensionFailed):
                                emit_failure_once("broker", "operation", error)
                            LOG.warning("core.extension-startup", outcome="child-unavailable")
                            LOG.error("core.001", error_type=error_code(error.__cause__ or error))
                            record_exception(error)
                            continue
                        refreshed.append(user.uid)
                        LOG.info("core.extension-startup", outcome="accepted")
                    else:
                        LOG.info("core.extension-startup", outcome="saved-off")
                except Exception as error:
                    LOG.error("core.extension-startup", outcome="failed")
                    LOG.error("core.001", error_type=error_code(error))
                    failure = BackendFailure("could not refresh the child extension")
                    emit_backend_failure(failure, original=error)
                    raise failure from error
        return tuple(refreshed)

    def extension_watch_uids(self) -> tuple[int, ...]:
        """Discover child sessions; this snapshot never authorizes a later write."""
        config = self._load_config()
        return tuple(user.uid for user in self._accounts.list_users()
                     if self._eligible(config, user) and self._requires_child_extension(user.uid))

    def extension_policy_enabled(self, uid: int) -> bool:
        """Read the saved toggle as a scheduling hint for the live GNOME monitor."""
        return self._load_request_preferences(uid)["parent_control_enabled"]

    def reconcile_child_extension(self, target_uid, action, *, expected_enabled=True, expected_revision=None):
        """Revalidate a session hint under the same lock as parent policy writes."""
        if not self._acquire_request_lock("extension-monitor"):
            raise Busy("another request is already in progress")
        try:
            # This acquisition advances the revision once. Any other advance
            # since the unlocked observation makes its state stale.
            if (expected_revision is not None and
                    self._transaction_revision != expected_revision + 1):
                raise Busy("child extension observation is stale")
            config = self._load_config()
            target = self._accounts.get_user(target_uid)
            if not self._eligible(config, target):
                return False
            if (self.extension_policy_enabled(target.uid) != expected_enabled or
                    not self._requires_child_extension(target.uid)):
                return False
            action()
            return True
        finally:
            self._release_request_lock()

    def extension_reconciliation_revision(self):
        """Read before checking busy, then validate after the unlocked probe."""
        return self._transaction_revision

    def extension_reconciliation_busy(self):
        """A scheduling hint only; reconciliation still acquires/revalidates."""
        return self._request_lock.locked()

    def calculate_remaining_time(
            self, caller_uid: int, target_uid: int,
            daily_allowance_remaining_seconds: int,
            one_time_grant_remaining_seconds: int,
            additional_one_time_grant_seconds: int) -> int:
        config = self._load_config()
        target = self._target(config, target_uid)
        if caller_uid != target.uid and not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller cannot calculate time for this account")
        return calculate_active_extension_seconds(
            daily_allowance_remaining_seconds,
            one_time_grant_remaining_seconds,
            additional_one_time_grant_seconds,
        )

    def calculate_own_remaining_time(
            self, caller_uid: int,
            daily_allowance_remaining_seconds: int) -> int:
        """Combine a child's timer estimate with its broker-owned live grant."""
        config = self._load_config()
        target = self._target(config, caller_uid)
        try:
            grant_time, grant_duration = self._accounts.get_extension(target.uid)
        except Exception as error:
            raise BackendFailure("remaining-time grant is unavailable") from error
        try:
            grant_remaining = self._usable_extension_seconds(
                (grant_time, grant_duration), int(self._now().timestamp()),
            )
        except ValueError as error:
            raise BackendFailure("remaining-time grant is invalid") from error
        return calculate_active_extension_seconds(
            daily_allowance_remaining_seconds, grant_remaining, 0,
        )

    def calculate_own_deadline(self, caller_uid: int,
                               native_deadline_realtime_usec: int,
                               timer_deadline_realtime_usec: int) -> int:
        """Select the native/fallback endpoint and live grant; never renew time.

        Inputs are absolute CLOCK_REALTIME microseconds (zero means absent),
        output is absolute CLOCK_MONOTONIC microseconds. Observations retain the
        same child-supplied trust as CalculateOwnRemainingTime.
        """
        target = self._target(self._load_config(), caller_uid)
        endpoints = (native_deadline_realtime_usec, timer_deadline_realtime_usec)
        if any(type(value) is not int or not 0 <= value <= MAX_SAFE_DEADLINE_USEC
               for value in endpoints):
            raise InvalidRequest("deadline values must be safe unsigned microseconds")

        before = self._deadline_clock_sample("before-grant")
        try:
            issued, duration = self._accounts.get_extension(target.uid)
        except Exception as error:
            raise BackendFailure("remaining-time grant is unavailable") from error
        if (type(issued) is not int or type(duration) is not int or
                issued < 0 or not 0 <= duration <= UINT32_MAX):
            raise BackendFailure("remaining-time grant is invalid")
        after = self._deadline_clock_sample("after-grant")
        # Each real-time reading is bracketed by monotonic readings. The two
        # offset intervals must overlap within 1ms of clock/sample granularity.
        # A clock jump or suspend across the read needs a fresh calculation.
        lower = max(before[0] - before[1], after[0] - after[1])
        upper = min(before[2] - before[1], after[2] - after[1])
        if after[0] < before[2] or lower > upper + CLOCK_SAMPLE_TOLERANCE_USEC:
            LOG.warning("core.deadline-clock", stage="mapping", outcome="changed")
            raise BackendFailure("deadline clock mapping changed", expected=True)
        if any(value - after[1] > UINT32_MAX * 1_000_000 for value in endpoints):
            raise InvalidRequest("deadline is outside the remaining-time range")

        # A positive native endpoint remains binding even after it expires.
        allowance = native_deadline_realtime_usec or timer_deadline_realtime_usec
        grant = 0
        if duration:
            grant_start = issued * 1_000_000
            if grant_start - after[1] > UINT32_MAX * 1_000_000:
                raise BackendFailure("remaining-time grant is invalid")
            # A timer counts only if it has started or the allowance lasts until it starts.
            if grant_start <= max(allowance, after[1]):
                grant = grant_start + duration * 1_000_000
        # Use the earlier proven offset, consuming sampling and transport time.
        offset = min(before[0] - before[1], after[0] - after[1])
        deadline = max(0, max(allowance, grant) + offset)
        if deadline > MAX_SAFE_DEADLINE_USEC:
            raise BackendFailure("calculated deadline is invalid")
        return deadline

    def _deadline_clock_sample(self, stage: str) -> tuple[int, int, int]:
        for attempt in range(CLOCK_SAMPLE_ATTEMPTS):
            try:
                start = self._monotonic()
                # Absolute endpoints need only the realtime clock. Reading the
                # local timezone inside the bracket can take longer than 1 ms.
                realtime = self._realtime()
                end = self._monotonic()
            except OSError as error:
                LOG.warning("core.deadline-clock", stage=stage, outcome="unavailable")
                raise BackendFailure("deadline clocks are unavailable") from error
            if (not all(math.isfinite(value) and value >= 0
                        for value in (start, realtime, end)) or end < start):
                LOG.warning("core.deadline-clock", stage=stage, outcome="unavailable")
                raise BackendFailure("deadline clocks are unavailable")
            if (end - start) * 1_000_000 <= CLOCK_SAMPLE_TOLERANCE_USEC:
                if attempt:
                    LOG.info("core.deadline-clock", stage=stage, outcome="recovered")
                return (math.floor(start * 1_000_000), round(realtime * 1_000_000),
                        math.floor(end * 1_000_000))
        LOG.warning("core.deadline-clock", stage=stage, outcome="uncertain")
        raise BackendFailure("deadline clock sample is uncertain", expected=True)

    def prepare_own_session(self, caller_uid: int) -> bool:
        """Repeat session-entry reconciliation after the child extension starts or unlocks.

        EnterDesktop runs it first. This second pass retries and reports app
        enforcement failures for the caller's own account.
        """
        if not self._acquire_request_lock("session-prepare"):
            if (not self._wait_for_active_pause(caller_uid) or
                    not self._acquire_request_lock("session-prepare")):
                raise Busy("another request is already in progress")
        try:
            return self._reconcile_session_entry_locked(
                self._grant_mutation_target(self._load_config(), caller_uid))
        finally:
            self._release_request_lock()

    def _reconcile_session_entry_locked(self, target: UserAccount, *, consume_retry=True,
                                        check_handoff: Callable[[], None] | None = None,
                                        pass_record: GrantRecord | None = None,
                                        expected_grant: GrantTuple | None = None,
                                        pass_entry: _ObservedEntry | None = None) -> bool:
        """Restore app policy when a child enters after soft-app time ended.

        That is a passed soft-app end time on the running grant, or a paused or
        expired grant. A parent may renew access while the child is at the lock
        screen. Re-read ActiveExtension under the transaction lock so current
        soft-app time, or a current grant that never had any, always wins and
        its applications remain untouched. Return whether apps were closed.
        """
        # Background app repair must leave any time transfer to its owner.
        record = pass_record if pass_record is not None else self._recover_grant_record_locked(target)
        live = self._read_live_grant(target.uid)
        if record is not None:
            record = self._discard_replaced_entry_retry(record, live)
        if expected_grant is not None and expected_grant != live:
            raise Stale("the live grant changed before session application reconciliation")
        now = int(self._now().timestamp())
        entered_at = pass_entry.observed_at if pass_entry is not None else now
        state = self._soft_app_entry_state(record, live, entered_at)
        retry = record is not None and record.entry_app_retry == live
        if pass_record is not None:
            known = self._soft_app_ends.get(target.uid)
            tracked = self._tracked_soft_app_end(record) or (None if known is None else known[:2])
            end_due = tracked is not None and tracked[0] == live and tracked[1] <= now
            earlier_retry = retry and record.entry_app_retry_policy != "strict"
            replaces_retry = pass_entry is not None and self._entry_replaces_app_retry(record, pass_entry)
            if earlier_retry and (end_due or (pass_entry is not None and state == "ended")):
                record = self._set_entry_app_retry(record, None)
                retry = False
                if pass_entry is None:
                    return False
                if replaces_retry:
                    pass_entry.reported_failure = record, live
            if end_due:
                end_applied = known is not None and known[:2] == tracked and known[2]
                if ((pass_entry is not None and entered_at < tracked[1]) or
                        (earlier_retry and not end_applied and not replaces_retry)):
                    return False  # The ordinary deadline still owns the lock.
        if retry and pass_record is None and record.entry_app_retry_session is not None:
            try:
                sessions = self._sessions.for_user(target.uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            except Exception as error:
                record_exception(error)
                retry = False  # Leave the retry for a pass with a verified desktop.
            else:
                retry = any(_live_desktop_pairing(session) is not None and
                            (session.session_id, session.started_monotonic) == record.entry_app_retry_session
                            for session in sessions)
                if not retry:
                    record = self._set_entry_app_retry(record, None)
        preferences = self._load_request_preferences(target.uid)
        app_limits_only = (
            (retry or pass_record is not None) and
            not self._screen_time_limits_enabled(target.uid, preferences["parent_control_enabled"])
        )
        if app_limits_only and retry and record.entry_app_retry_policy != "snap":
            record = self._set_entry_app_retry(record, None)
            retry = False
        snap_only = (app_limits_only or (state != "ended" and not retry) or
                     (retry and record.entry_app_retry_policy == "snap" and
                      (state != "ended" or pass_record is not None)))
        if snap_only:
            try:
                self._check_entry_snap_policy(target, preferences, check_handoff)
            except _EntryAppFailure as error:
                self._report_entry_app_failure(error, record, live, policy="snap", continuing=retry, entry=pass_entry)
                raise
            if retry and consume_retry:
                self._set_entry_app_retry(record, None)
            if state == "none":
                LOG.info("core.002")
            else:
                LOG.info("core.003")
            return False
        allow_soft = state == "current" and record is not None and now < self._soft_app_end(
            record, live, running_mode(record, live, remaining_seconds(live, now)),
        )
        desired_filter = (False, blocked_targets(preferences, allow_soft))
        termination_patterns = () if allow_soft else blocked_patterns(preferences, False)
        terminate_blocked_apps = not allow_soft and bool(desired_filter[1] or termination_patterns)

        def check_account():
            if record is not None:
                self._check_current_grant_record(record)
            else:
                self._check_grant_account(self._load_config(), target)

        failure = None

        def check_entry(expected_filter, *, check_attempt=None):
            nonlocal failure
            try:
                self._check_entry_app_policy(target.uid, preferences, expected_filter)
            except _EntryAppFailure as error:
                failure = failure or error
            check_account()
            self._check_entry_timer(target.uid, live, check_attempt=check_attempt, record=record)

        termination_started = False
        try:
            with self._accounts.bind_grant_mutations(target.uid, target.username):
                check_account()
                if check_handoff is not None:
                    check_handoff()
                LOG.info("core.004", blocked_target_count=len(desired_filter[1]))
                failure = self._restore_entry_filter(target.uid, desired_filter, check_attempt=check_handoff)
                expected_filter = None if failure is not None else desired_filter
                snap_failure = None
                try:
                    if allow_soft:
                        self._check_entry_snap_policy(target, preferences, check_handoff)
                    else:
                        if check_handoff is not None and self._has_snap_policy:
                            check_handoff()
                        snap_failure = self._restore_strict_snap(target.uid, preferences)
                except _EntryAppFailure as error:
                    snap_failure = error
                failure = failure or snap_failure
                if expected_filter is not None:
                    confirmation_failure = self._confirm_blocked(target.uid, desired_filter[1], termination_patterns)
                    failure = failure or confirmation_failure
                # Closure follows the current saved policy even when restoring
                # or confirming the live filter failed.
                if terminate_blocked_apps:
                    close_targets = self._closure_targets(desired_filter[1], failure)
                    with _entry_app_operation("blocked applications could not be stopped"):
                        self._preflight_blocked_apps(target.uid, close_targets, termination_patterns)
                    check_entry(expected_filter, check_attempt=check_handoff)
                    termination_started = True
                    with (_entry_app_operation("blocked applications could not be stopped"), entry_effect(check_handoff)):
                        terminated = self._stop_blocked_apps(target.uid, close_targets, termination_patterns)
                    LOG.info("core.005", count=terminated)
                check_entry(expected_filter)
                if not allow_soft:
                    self._mark_entry_soft_app_end(target.uid, record, live, now)
                if failure is not None:
                    raise failure
            if retry and consume_retry:
                self._set_entry_app_retry(record, None)
            if pass_record is None and not allow_soft:
                self._entry_checks[target.uid] = live, self._entry_retry_session(target.uid)
            LOG.info("core.006")
            return not allow_soft
        except _EntryDesktopClosed:
            # A closed desktop cancels closure and any retry write. Preserve
            # a genuine policy failure already observed before the handoff.
            if failure is not None:
                self._diagnose_entry_app_failure(failure, record, live, retry, pass_entry)
            raise
        except Exception as error:
            public_error = error if isinstance(error, BrokerError) else BackendFailure(
                "session application policy could not be prepared")
            if isinstance(error, _EntryAppFailure):
                error.strict_policy_checked = not allow_soft
                if not allow_soft:
                    self._mark_entry_soft_app_end(target.uid, record, live, now)
                self._report_entry_app_failure(error, record, live, policy="hard" if allow_soft else "strict",
                                               continuing=retry, entry=pass_entry)
            elif pass_record is None:
                emit_backend_failure(public_error, original=error)
                record_exception(error)
            if pass_record is None or (isinstance(error, _EntryAppFailure) and not error.expected):
                LOG.warning(
                    "core.008",
                    error_type=error_code(error.__cause__ if isinstance(error, _EntryAppFailure) else error),
                    strict_filter=termination_started,
                )
            if public_error is error:
                raise
            raise public_error from error

    def _mark_entry_soft_app_end(self, uid: int, record: GrantRecord | None, live: GrantTuple, now: int) -> None:
        tracked = self._soft_app_ends.get(uid)
        if record is not None:
            tracked = self._tracked_soft_app_end(record) or tracked
        if tracked is not None and tracked[0] == live and tracked[1] <= now:
            self._soft_app_ends[uid] = (*tracked[:2], True)

    @staticmethod
    def _diagnose_entry_app_failure(error, record, live, continuing, entry):
        if continuing or (entry is not None and entry.reported_failure == (record, live)):
            error.expected = True
        else:
            emit_backend_failure(error, original=error.__cause__)
            record_exception(error)

    def _report_entry_app_failure(self, error, record, live, *, policy: EntryAppPolicy = "strict",
                                  continuing=False, entry: _ObservedEntry | None = None) -> None:
        self._diagnose_entry_app_failure(error, record, live, continuing, entry)
        session = entry.session if entry is not None else None
        if record is not None and (not continuing or record.entry_app_retry_policy != policy or
                                   (session is not None and record.entry_app_retry_session !=
                                    (session.session_id, session.started_monotonic))):
            if entry is not None:
                entry.reported_failure = record, live
            try:
                self._set_entry_app_retry(record, live, session=session, policy=policy)
            except (RecoveryPending, BackendFailure) as storage_error:
                if entry is not None:
                    raise  # Keep the observed entry due until the retry can be recorded.
                record_exception(storage_error)

    def _check_entry_snap_policy(self, target, preferences, check_handoff) -> None:
        if not self._has_snap_policy:
            return
        with self._accounts.bind_grant_mutations(target.uid, target.username):
            with _entry_app_operation("session application blocks could not be confirmed"):
                self._reconcile_account_snap_policy(
                    target, preferences, required=True, check_attempt=check_handoff,
                )

    def _check_entry_timer(self, uid: int, expected: GrantTuple, *,
                           check_attempt: Callable[[], None] | None = None,
                           record: GrantRecord | None = None, redeem: _RedeemAttempt | None = None) -> None:
        if check_attempt is not None:
            check_attempt()
        current = self._read_live_grant(uid)
        if current != expected:
            if redeem is not None and redeem.intent.awaiting_handoff and expected == redeem.intent.destination:
                redeem.external = current
            if record is not None:
                self._discard_replaced_entry_retry(record, current)
            raise Stale("the live grant changed during session entry")
        # The native timer read can finish after the entry attempt became invalid.
        if check_attempt is not None:
            check_attempt()

    def _check_entry_app_policy(self, uid: int, preferences: dict,
                                desired_filter: tuple[bool, tuple[str, ...]] | None) -> None:
        if self._load_request_preferences(uid) != preferences:
            raise Stale("application policy changed during session entry")
        if desired_filter is not None:
            with _entry_app_operation("app-filter verification failed"):
                if self._accounts.get_filter(uid) != desired_filter:
                    raise Stale("application policy changed during session entry")

    def _restore_entry_filter(self, uid, desired_filter, *, expected=None, check_attempt=None) -> _EntryAppFailure | None:
        try:
            with _entry_app_operation("session application policy could not be restored"):
                if not self._set_verified_filter(uid, desired_filter, expected=expected, check_attempt=check_attempt):
                    raise Stale("application policy changed during session entry")
        except _EntryAppFailure as error:
            return error
        return None

    def _restore_strict_snap(self, uid, preferences) -> _EntryAppFailure | None:
        """Defer a Snap failure until independent filters and closure have run."""
        try:
            with _entry_app_operation("Snap application blocks could not be restored"):
                self._sync_snap_policy(uid, preferences)
        except _EntryAppFailure as error:
            return error
        return None

    def _confirm_blocked(self, uid: int, targets: tuple[str, ...], patterns: tuple[str, ...]) -> _EntryAppFailure | None:
        """Wait until the restored blocks refuse the child, then let closure run."""
        try:
            with _entry_app_operation("session application blocks could not be confirmed"):
                self._accounts.confirm_blocked(uid, targets, patterns)
        except _EntryAppFailure as error:
            return error
        return None

    def apply_soft_app_ends(self) -> float | None:
        """Apply due grant effects and return seconds until the next deadline.

        The broker's periodic pass calls this at startup, at each end time and
        every 30 seconds. Each end seen on a record is remembered with its grant,
        so an end that falls on the grant's own end, as for Rest of the day,
        still applies after expiry retires the grant's tracking. A failed end is
        tried again on the next pass.
        """
        if self._grant_store is None:
            return None
        records = {}
        for uid in self._grant_store.record_uids():
            try:
                records[uid] = self._grant_store.load_record(uid)
            except GrantStoreError as error:
                record_exception(error)
        locked_desktops = self._observe_session_entries(records)
        upcoming = None
        for uid, record in records.items():
            seen = None if record is None else self._tracked_soft_app_end(record)
            known = self._soft_app_ends.get(uid)
            now = self._now().timestamp()
            if record is not None and record.entry_time_restore is not None:
                deadline = record.deadline
                activate = self._entry_mode_waits_for_timer(record)
                activation_due = activate and deadline is not None and deadline[0] <= now < sum(deadline)
                retry_activation = False
                if deadline is None or now >= sum(deadline) or activation_due:
                    recovered = self.recover_grant(uid)
                    retry_activation = activation_due and (
                        recovered is None or self._entry_mode_waits_for_timer(recovered)
                    )
                if deadline is not None:
                    boundary = deadline[0] if activate and now < deadline[0] else sum(deadline)
                    wait = boundary - now
                    if retry_activation:
                        wait = min(wait, ENTRY_TIMER_RETRY_SECONDS)
                    if wait > 0:
                        upcoming = wait if upcoming is None else min(upcoming, wait)
            elif record is not None and (
                    (record.bridge_repair is not None and record.bridge_repair.time_state.owned is not None) or
                    (isinstance(record.intent, RedeemIntent) and record.intent.awaiting_handoff and
                     record.intent.time_state is not None)):
                self.recover_grant(uid)
            if seen is not None and (known is None or known[:2] != seen):
                # A grant reissued with the same end, as after a daily-limit
                # edit, keeps whether that end was applied.
                applied = known is not None and known[1] == seen[1] and known[2]
                known = self._soft_app_ends[uid] = (*seen, applied)
            elif seen is None and known is not None and sum(known[0]) > now:
                # Only expiry drops an end that is still due. An earlier change replaced it.
                del self._soft_app_ends[uid]
                continue
            if known is None or known[2]:
                continue
            wait = known[1] - now
            if wait > 0:
                upcoming = wait if upcoming is None else min(upcoming, wait)
                continue
            sample = self._pending_session_entries.get(uid)
            if sample is not None and (entry := sample[1]) is not None:
                if (entry.observed_at >= known[1] and
                        (record is None or record.entry_app_retry != known[0] or
                         record.entry_app_retry_policy == "strict" or
                         self._entry_replaces_app_retry(record, entry))):
                    continue  # Entry itself applies this end without locking the desktop again.
                # Entry before the deadline cannot take the place of a due lock.
                self._observed_entries.pop(uid, None)
                self._pending_session_entries[uid] = (sample[0], None)
            self._apply_soft_app_end(uid, *known[:2], locked_desktops=locked_desktops)
        return upcoming

    def note_session_unavailable(self, path: str) -> None:
        """Retain a trusted lock or switch-away edge until logind is sampled again."""
        with self._entry_desktop_lock:
            self._left_desktops.add(path)
            if self._open_entry_desktops is not None and (previous := self._open_entry_desktops.get(path)) is not None:
                self._unavailable_entry_desktops[path] = previous

    def _observe_session_entries(self, records: dict[int, GrantRecord | None]) -> dict[str, SessionState]:
        """Queue observed entries and return the locked desktops sampled in this pass."""
        self._pending_session_entries = {}
        if self._sessions is None:
            return {}
        try:
            observed_at = int(self._now().timestamp())
            sessions = self._sessions.for_user(None, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            record_exception(error)
            return {}
        desktops = {}
        for session in sessions:
            if _live_desktop_pairing(session) is not None:
                desktops.setdefault(session.uid, []).append(session)
        opened = {session.path: session for group in desktops.values() for session in group
                  if session.active and not session.locked}
        with self._entry_desktop_lock:
            previous = self._open_entry_desktops
            unavailable = self._unavailable_entry_desktops
            self._open_entry_desktops = opened
            self._unavailable_entry_desktops = {}
        entered = {} if previous is None else {
            session.uid: session for path, session in opened.items()
            if path not in previous or not _same_session(session, previous[path]) or
            (path in unavailable and _same_session(session, unavailable[path]))
        }
        self._observed_entries = {
            uid: entry for uid, entry in self._observed_entries.items()
            if entry.session.path in opened and _same_session(entry.session, opened[entry.session.path])
        }
        if entered:
            self._observed_entries.update({
                uid: _ObservedEntry(
                    session, observed_at if session.observed_at_epoch is None else int(session.observed_at_epoch),
                )
                for uid, session in entered.items()
            })
        pending = set(self._observed_entries) | self._entry_checks.copy().keys() | {
            uid for uid, record in records.items() if record is not None and record.entry_app_retry is not None
        }
        self._pending_session_entries = {
            uid: (desktops.get(uid, []), self._observed_entries.get(uid)) for uid in sorted(pending)
        }
        if previous is None:
            return {}  # The startup sample establishes the baseline for entry detection.
        return {session.path: session for group in desktops.values() for session in group if session.locked}

    def retry_session_entries(self) -> None:
        """After time deadlines are handled, repair app policy on observed open desktops."""
        pending = self._pending_session_entries
        self._pending_session_entries = {}
        for uid, (desktops, entered) in pending.items():
            if self._retry_session_entry(uid, desktops, entered):
                self._observed_entries.pop(uid, None)

    def _retry_session_entry(self, uid: int, desktops: Iterable[SessionState],
                             entered: _ObservedEntry | None) -> bool:
        if not self._acquire_request_lock("session-prepare"):
            return False
        try:
            target = self._target(self._load_config(), uid, on_invalid=lambda: self._invalidate_grant(uid),
                                  unavailable_is_backend_failure=True)
            try:
                record = self._load_saved_time_record(target)
            except Stale:
                self._invalidate_grant(uid)
                self._entry_checks.pop(uid, None)
                return True
            if record.intent is not None or record.bridge_repair is not None or record.daily_credit_edit is not None:
                return False
            entry_session = entered.session if entered is not None else None
            selected = entry_session
            if record.entry_app_retry is not None and not (
                    entered is not None and self._entry_replaces_app_retry(record, entered)):
                if record.entry_app_retry_session is not None:
                    selected = next((session for session in desktops
                                     if (session.session_id, session.started_monotonic)
                                     == record.entry_app_retry_session), None)
                    if selected is None:
                        self._set_entry_app_retry(record, None)
                        selected = entry_session  # A different desktop has its own entry.
                        record = self._load_saved_time_record(target)
                else:
                    selected = selected or next((session for session in desktops if session.active), None)
                    selected = selected or next(iter(desktops), None)
                    if selected is not None:
                        record = self._set_entry_app_retry(record, record.entry_app_retry, session=selected,
                                                           policy=record.entry_app_retry_policy)
            elif selected is None and (checked := self._entry_checks.get(uid)) is not None:
                desktop = next((session for session in desktops
                                if checked[1] in (None, (session.session_id, session.started_monotonic))), None)
                if ((desktop is None and checked[1] is not None) or
                        (desktop is not None and desktop.active and not desktop.locked)):
                    self._entry_checks.pop(uid, None)
            if selected is None or not selected.active or selected.locked:
                return True

            def check_open():
                current = self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                if not any(_same_session(selected, session) and session.active and not session.locked and
                           _live_desktop_pairing(session) is not None for session in current):
                    raise _EntryDesktopClosed("desktop closed during session application reconciliation")

            live = self._read_live_grant(uid)
            if record.entry_app_retry is not None:
                record = self._discard_replaced_entry_retry(record, live)
                if record.entry_app_retry is None and entered is None:
                    return True
            checked = self._entry_checks.pop(uid, None)
            if record.entry_app_retry is None and checked in (
                    (live, None), (live, (selected.session_id, selected.started_monotonic))):
                return True
            self._reconcile_session_entry_locked(
                target, pass_record=record, expected_grant=live, check_handoff=check_open,
                pass_entry=entered if entry_session is not None and _same_session(entry_session, selected) else None,
            )
        except _EntryDesktopClosed:
            LOG.info("core.session-entry-desktop-closed")
            return False
        except (AccessDenied, InvalidRequest, _EntryAppFailure) as error:
            if (isinstance(error, InvalidRequest) and error.__cause__ is not None and
                    not isinstance(error.__cause__, AccountMissing)):
                record_exception(error)
                return False
            self._entry_checks.pop(uid, None)
            return True
        except (BrokerError, GrantStoreError) as error:
            record_exception(error)
            return False
        finally:
            self._release_request_lock()
        return True

    def _entry_replaces_app_retry(self, record: GrantRecord, entry: _ObservedEntry) -> bool:
        """Strict entry takes precedence over a retry bound to a different desktop."""
        identity = entry.session.session_id, entry.session.started_monotonic
        return (record.entry_app_retry is not None and record.entry_app_retry_session not in (None, identity) and
                self._soft_app_entry_state(record, record.entry_app_retry, entry.observed_at) == "ended")

    @staticmethod
    def _tracked_soft_app_end(record: GrantRecord) -> tuple[GrantTuple, int] | None:
        """Return the recorded grant and its soft-app end time, without a live read."""
        if record.fixed is not None and not record.fixed.ended_by_pause and record.fixed.soft_app_end:
            return record.fixed.grant, record.fixed.soft_app_end
        if record.deadline is not None and record.deadline_soft_app_end:
            return record.deadline, record.deadline_soft_app_end
        return None

    def _apply_soft_app_end(self, uid: int, grant: GrantTuple, end: int, *,
                            locked_desktops: dict[str, SessionState]) -> None:
        """End soft-app time unless a new approval, a pause or a revocation replaced its grant.

        Desktop entry after the end may also have applied it while the pass waited.
        """
        if not self._acquire_request_lock("soft-app-end", timeout=TRANSACTION_WAIT_SECONDS):
            return  # The next pass tries again.
        outcome = "failed"
        try:
            try:
                target = self._target(self._load_config(), uid, on_invalid=lambda: self._invalidate_grant(uid),
                                      unavailable_is_backend_failure=True)
            except (AccessDenied, InvalidRequest):
                outcome = "superseded"  # No longer an eligible child.
            else:
                preferences = self._load_request_preferences(uid)
                record = self._recover_grant_record_locked(target)
                current = self._tracked_soft_app_end(record)
                if current is not None and current != (grant, end):
                    outcome = "superseded"
                    return  # Not applied: the next pass takes the record's own end.
                # Expiry retires the end with its grant. Before that, a dropped end was replaced.
                replaced = current is None and sum(grant) > self._now().timestamp()
                if (replaced or self._read_live_grant(uid) != grant or
                        (record.entry_app_retry == grant and record.entry_app_retry_policy == "strict") or
                        self._soft_app_ends.get(uid) == (grant, end, True)):
                    outcome = "superseded"
                else:
                    enabled = preferences["parent_control_enabled"]
                    if not enabled and self._plasma_policy is not None and self._screen_time_limits_enabled(uid, False):
                        # Fresh Plasma entry installs the rule before logind
                        # registers the new desktop.
                        enabled = self._has_logind_protected_desktop(uid) or uid in self._logind_policy_owners()
                    if enabled:
                        with self._accounts.bind_grant_mutations(uid, target.username):
                            outcome = self._end_soft_app_time_locked(target, preferences, end, locked_desktops)
                    else:
                        outcome = "superseded"
            self._soft_app_ends[uid] = (grant, end, True)
        except Exception as error:
            emit_backend_failure(error if isinstance(error, BrokerError) else
                                 BackendFailure("soft-app time could not be ended"), original=error)
            record_exception(error)
        finally:
            self._release_request_lock()
            LOG.info("core.soft-app-end", outcome=outcome)

    def _end_soft_app_time_locked(self, target: UserAccount, preferences: dict, end: int,
                                  locked_desktops: dict[str, SessionState]) -> str:
        """Restore the saved blocks, then lock the child's unlocked desktops.

        Open soft-blocked apps stay open behind a confirmed lock. Without one they close at once.
        """
        desired_filter = (False, blocked_targets(preferences, False))
        snap_failure = self._restore_strict_snap(target.uid, preferences)
        if snap_failure is not None:
            self._check_grant_account(self._load_config(), target)
        self._set_verified_filter(target.uid, desired_filter)
        late_entries = {}
        read_started = int(self._now().timestamp()) if locked_desktops else 0

        def should_lock(session):
            before = locked_desktops.get(session.path)
            if (before is None or not _same_session(before, session) or
                    not session.active or _live_desktop_pairing(session) is None):
                return True
            observed_at = read_started if session.observed_at_epoch is None else int(session.observed_at_epoch)
            if observed_at < end:
                return True
            late_entries[session.path] = _ObservedEntry(session, observed_at)
            return False

        try:
            self._lock_child_desktops(SavedTimeContext(0, "", "soft-app-end", target, preferences, None),
                                      operation="soft-app-end", select_session=should_lock)
            with self._entry_desktop_lock:
                if self._open_entry_desktops is not None:
                    self._open_entry_desktops = {path: session for path, session in self._open_entry_desktops.items()
                                                 if session.uid != target.uid}
                    self._open_entry_desktops.update({path: entry.session for path, entry in late_entries.items()})
            self._entry_checks.pop(target.uid, None)
            if late_entries:
                # Recheck the newly unlocked desktop in the app-only part of the pass.
                entry = next(iter(late_entries.values()))
                desktops, _ = self._pending_session_entries.get(target.uid, ([], None))
                desktops = [session for session in desktops if session.path not in late_entries]
                desktops.extend(item.session for item in late_entries.values())
                self._observed_entries[target.uid] = entry
                self._pending_session_entries[target.uid] = (desktops, entry)
            outcome = "superseded" if late_entries else "locked"
        except BrokerError as error:
            record_exception(error)
            if self._running_apps is None:
                raise BackendFailure("blocked application termination is unavailable")
            try:
                self._stop_blocked_apps(target.uid, self._closure_targets(desired_filter[1], snap_failure),
                                        blocked_patterns(preferences, False))
            except Exception as error:
                raise BackendFailure("blocked applications could not be stopped") from error
            outcome = "closed"
        if snap_failure is not None:
            # The periodic Snap pass retries the restriction independently.
            # Do not replay a successful lock after the child unlocks.
            emit_backend_failure(snap_failure, original=snap_failure.__cause__)
            record_exception(snap_failure)
        return outcome

    def _soft_apps_behind_lock(self, uid: int, preferences: dict) -> bool:
        """Check for a matching child-owned app and a locked graphical session."""
        targets, patterns = self._soft_app_policy(preferences)
        if not (targets or patterns):
            return False
        try:
            locked = any(session.locked for session in
                         self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                         if session.kind in GRAPHICAL_SESSION_TYPES and session.state != "closing")
            return locked and self._running_apps.has_running(uid, targets, patterns)
        except Exception as error:
            record_exception(error)
            return False

    @staticmethod
    def _soft_app_policy(preferences: dict) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Return the launch targets and patterns of the saved soft-blocked apps."""
        soft = {"apps": {app_id: entry for app_id, entry in preferences["apps"].items()
                         if entry["state"] == "conditional"}}
        return blocked_targets(soft, False), blocked_patterns(soft, False)

    def _logind_policy_sessions(self, uid=None) -> tuple[SessionState, ...]:
        try:
            return self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            raise BackendFailure("desktop sessions could not be verified for logind policy") from error

    def _has_logind_protected_desktop(self, uid: int) -> bool:
        return any(_protects_logind(session) for session in self._logind_policy_sessions(uid))

    def _logind_policy_owners(self) -> set[int]:
        try:
            return self._plasma_policy.owned_uids()
        except Exception as error:
            raise BackendFailure("desktop system-bus policy ownership is unavailable") from error

    def _set_logind_policy(self, uid: int, enabled: bool) -> None:
        try:
            self._plasma_policy.set_enabled(uid, enabled)
        except Exception as error:
            raise BackendFailure("desktop system-bus policy could not be applied") from error

    def _screen_time_limits_enabled(self, uid: int, configured: bool) -> bool:
        if configured:
            return True
        # Approval at the station can enable native limits without changing
        # the saved switch.
        try:
            return self._accounts.get_limit_type(uid) != 0
        except Exception as error:
            raise BackendFailure("native limits could not be verified") from error

    def _prepare_entry_logind_policy(self, uid: int, *, protects_logind: bool, limited: bool) -> None:
        if self._plasma_policy is None:
            return
        if protects_logind:
            if limited:
                self._set_logind_policy(uid, True)
            return
        # The normal GNOME recorder must retain access to its idle hint. A
        # retained Plasma desktop still needs protection across user switches.
        try:
            if uid in self._logind_policy_owners() and not self._has_logind_protected_desktop(uid):
                self._set_logind_policy(uid, False)
        except BackendFailure as error:
            emit_backend_failure(error, original=error.__cause__)
            record_exception(error)

    def reconcile_plasma_policy(self, *, required: bool = False) -> None:
        """Read live pairings and reconcile only owned or currently needed rules."""
        if self._plasma_policy is None or not self._acquire_request_lock("plasma-policy"):
            return
        try:
            owned = self._logind_policy_owners()
            sessions = self._logind_policy_sessions()
            protected = {session.uid for session in sessions if _protects_logind(session)}
            other = {session.uid for session in sessions if _live_desktop_pairing(session) is not None
                     and session.uid not in protected}
            config = self._load_config()
            for uid in sorted(owned | protected):
                try:
                    try:
                        self._target(config, uid, unavailable_is_backend_failure=True)
                    except (AccessDenied, InvalidRequest):
                        enabled = False
                    else:
                        enabled = uid not in other and self._screen_time_limits_enabled(
                            uid, self._load_request_preferences(uid)["parent_control_enabled"])
                    if enabled or uid in owned:
                        self._set_logind_policy(uid, enabled)
                except BackendFailure as error:
                    if required:
                        raise
                    emit_backend_failure(error, original=error.__cause__)
                    record_exception(error)
        finally:
            self._release_request_lock()

    def reconcile_snap_policy(self, *, strict: bool = False) -> None:
        """Refresh Snap revisions against current accounts, preferences and grant state."""
        if not self._has_snap_policy or not self._acquire_request_lock("snap-policy"):
            return
        try:
            config = self._load_config()
            users = self._accounts.list_users(strict=True)
            eligible = [user for user in users if self._eligible(config, user)]
            try:
                self._accounts.prune_snap_policy({user.uid for user in eligible})
            except Exception as error:
                record_exception(error)
            for target in eligible:
                uid = target.uid
                try:
                    with self._accounts.bind_grant_mutations(uid, target.username):
                        preferences = self._load_request_preferences(uid)
                        self._reconcile_account_snap_policy(target, preferences, strict=strict)
                except Exception as error:
                    record_exception(error)
        finally:
            self._release_request_lock()

    def _reconcile_account_snap_policy(self, target, preferences, *, strict=False, required=False,
                                       check_attempt=None) -> None:
        uid = target.uid
        self._check_grant_account(self._load_config(), target)
        if check_attempt is not None:
            check_attempt()
        if not any(map(is_snap_target, blocked_targets(preferences, False))):
            self._sync_snap_policy(uid, preferences, required=required)
            return
        installed = self._accounts.owns_snap_policy(uid)
        try:
            live_filter = self._accounts.get_filter(uid)
            installed = installed or (not live_filter[0] and any(map(is_snap_target, live_filter[1])))
            live = self._read_live_grant(uid)
        except GrantAccountChanged:
            raise
        except Exception:
            if installed:
                self._sync_snap_policy(uid, preferences, required=required)
            raise
        now = int(self._now().timestamp())
        current = live[0] <= now < sum(live)
        if not (current or installed):
            # Reinstall preserves choices while clearing owned policy and the live blocklist.
            return
        desired_filter = (False, blocked_targets(preferences, True))
        soft_end = 0
        record = None
        if (not strict and current and live_filter == desired_filter and self._grant_store is not None):
            try:
                record = self._grant_store.load_record(uid)
            except GrantStoreError:
                self._sync_snap_policy(uid, preferences, required=required)
                raise
            if (record is not None and record.username == target.username and not self._grant_is_fenced(record)
                    and not (record.intent or record.bridge_repair or record.daily_credit_edit)):
                mode = running_mode(record, live, sum(live) - now)
                soft_end = min(sum(live), self._soft_app_end(record, live, mode))

        def verify(check):
            self._check_grant_account(self._load_config(), target)
            _check_entry_effect(check)
            if self._grant_is_fenced(record) or self._grant_store.load_record(uid) != record:
                raise Stale("grant record changed while applying application policy")
            self._verify_snap_grant(uid, preferences, desired_filter, live)

        self._sync_snap_policy(uid, preferences, soft_end=soft_end, verify=verify, required=required,
                               check_attempt=check_attempt)

    def _sync_snap_policy(self, uid, preferences, *, soft_end=0, verify=None, required=True, check_attempt=None) -> None:
        if not self._has_snap_policy:
            return
        strict = tuple(target for target in blocked_targets(preferences, False) if is_snap_target(target))
        if not self._recovering_startup and soft_end > self._now().timestamp():
            active = tuple(target for target in blocked_targets(preferences, True) if is_snap_target(target))
            if active != strict:
                refused_before_dispatch = False

                def check_before_dispatch():
                    nonlocal refused_before_dispatch
                    try:
                        check_attempt()
                    except Exception:
                        refused_before_dispatch = True
                        raise

                guard = check_before_dispatch if check_attempt is not None else None
                try:
                    verify(guard)
                    _check_entry_effect(guard)
                    with entry_effect(guard):
                        self._accounts.sync_snap_policy(uid, strict, active, soft_end, required=required)
                    verify(check_attempt)
                    _check_entry_effect(check_attempt)
                except Exception as error:
                    if refused_before_dispatch:
                        raise  # This attempt has published no permission to withdraw.
                    # A change in policy or a possible publication requires strict recovery.
                    try:
                        self._accounts.sync_snap_policy(uid, strict, strict, 0, required=False)
                    except Exception as restore_error:
                        if check_attempt is None or not isinstance(error, (AccessDenied, Stale, _EntryEffectUnavailable)):
                            raise
                        record_exception(restore_error)
                    raise
                return
        self._accounts.sync_snap_policy(uid, strict, strict, 0, required=required)

    def _verify_snap_grant(self, uid, preferences, desired_filter, expected_grant) -> None:
        if (self._load_request_preferences(uid) != {key: value for key, value in preferences.items() if key != "personal"}
                or self._accounts.get_filter(uid) != desired_filter
                or self._read_live_grant(uid) != expected_grant):
            raise Stale("application policy or grant changed during reconciliation")

    def apply_usable_time(self, *, balance: Callable[[int], int | None] | None = None,
                          watched: dict[str, SessionState] | None = None,
                          retrying_lock: bool = False) -> float | None:
        """Record use and apply expiry independently for each desktop pairing.

        The periodic pass calls this beside the soft-app ends. Logind also wakes
        it when a desktop locks, unlocks or switches, a session starts or ends,
        or the computer prepares to sleep or shut down. Each pass reads
        sessions, use and grants afresh, so a restarted broker carries on where
        the last stopped. Return seconds until the next deadline or lock retry.
        A handoff with pinned logind may carry only the initially
        watched desktops. Remove them from that watch as they settle.
        Desktops left locked at zero are kept for zero_time_locks_hold().
        GNOME ends usable time itself. There the pass only remembers each
        locked desktop, and locks again one that opens with no usable time
        or with time that cannot be read.
        """
        # A pass that fails leaves nothing to check until the next one succeeds.
        held, self._zero_time_locks = self._zero_time_locks, {}
        if self._sessions is None:
            self._expiry_lock_retries.clear()
            self._delay_sleep(False)
            if watched is not None:
                watched.clear()
            return None
        pass_started = self._monotonic()

        def read_balance(uid: int, grant_only: bool, *, reopening: bool = False) -> int | None:
            if balance is not None:
                return balance(uid)
            return self._usable_seconds(uid, grant_only=grant_only, reopening=reopening)

        def reopened_balance(uid: int, grant_only: bool) -> int | None:
            return read_balance(uid, grant_only, reopening=True)

        def selected(session: SessionState) -> bool:
            return watched is None or (
                (original := watched.get(session.path)) is not None and _same_session(session, original))

        left: set[str] = set()
        try:
            if watched is None:
                # Taken before the read, so the sessions it returns are newer.
                with self._entry_desktop_lock:
                    left, self._left_desktops = self._left_desktops, left
                sessions = self._sessions.for_user(None, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            else:
                try:
                    self._sessions.verify_owner(timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                except SessionOwnerChanged:
                    watched.clear()
                    self._expiry_lock_retries.clear()
                    self._delay_sleep(False)
                    return None
                sessions = tuple(current for path in watched
                                 if (current := self._sessions.find(
                                     path, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)) is not None
                                 and selected(current))
            stopping = self._sessions.preparing_for_sleep_or_shutdown(
                timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            with self._entry_desktop_lock:
                self._left_desktops |= left
            raise SessionReadFailure("desktop sessions are unavailable") from error
        # A closing desktop has signed out, so its stretch ends as if it were gone.
        pairings = [(session, pairing) for session in sessions
                    if (pairing := _live_desktop_pairing(session)) is not None]
        counted = tuple(session for session, pairing in pairings if pairing.broker_records_use)
        expiring = tuple(session for session, pairing in pairings if pairing.broker_enforces_expiry)
        # A desktop that ends usable time itself asks the child's password to
        # unlock. That step refuses at zero and when the time cannot be read.
        # The child's own processes can still end the lock. So a desktop that
        # was locked or left and is open again gets the same check as soon as
        # it is in use. It stays remembered until a check finds no limits or
        # time left.
        reopened = {}
        seen_locked = {}
        retries = self._expiry_lock_retries
        if watched is None:
            seen_locked, self._locked_desktops = self._locked_desktops, {}
            for session, pairing in pairings:
                if pairing.broker_enforces_expiry:
                    continue
                known = seen_locked.get(session.path)
                if known is not None and not _same_session(known[0], session):
                    known = None
                departed = session.locked or not session.active or session.path in left
                if departed:
                    # End the previous retry before any shared reads can fail.
                    retries.pop(session.path, None)
                elif known is None:
                    continue
                recorded_by = None
                if session.active and not session.locked and not stopping:
                    recorded_by = known[1] if known is not None and not departed else None
                    if recorded_by is None:
                        recorded_by = self._monotonic() + USAGE_RECORD_SECONDS
                    reopened[session.path] = (session, recorded_by)
                self._locked_desktops[session.path] = (session, recorded_by)

        def check_reopenings() -> float | None:
            upcoming = None
            for path in seen_locked.keys() - reopened.keys():
                retry = retries.get(path)
                if retry is not None and _same_session(retry[0], seen_locked[path][0]):
                    del retries[path]
            for path, (session, recorded_by) in reopened.items():
                retry = retries.get(path)
                if retry is not None and not _same_session(retry[0], session):
                    del retries[path]
                    retry = None
                cutoff = retry[1] if retry is not None else None
                bounded = cutoff if cutoff is not None and (pass_started < cutoff or retrying_lock) else None
                usable, status = self._end_usable_time(session, reopened_balance, check_native_limits=True,
                                                       retry_until=bounded, on_locked=None, reopened=True)
                if status == "busy":
                    next_check = self._monotonic() + EXPIRY_LOCK_RETRY_SECONDS
                    upcoming = next_check if upcoming is None else min(upcoming, next_check)
                if status != "checked":
                    continue
                retries.pop(path, None)
                if usable == 0:
                    self._locked_desktops[path] = (session, None)  # A new lock starts a new watch.
                    continue
                # The usage record may arrive after a balance read has started.
                # Only a read started after the record is due can verify time left.
                if usable is None or pass_started >= recorded_by:
                    del self._locked_desktops[path]
                else:
                    upcoming = recorded_by if upcoming is None else min(upcoming, recorded_by)
            return upcoming

        limits = {}  # Each child's screen-time switch; other accounts are left alone.
        daily_limits = set()
        expiry_limits = set()
        unavailable_limits = set()
        check_native_limits = watched is not None or self._plasma_policy is not None
        managed_uids = {session.uid for session in (*counted, *expiring)}
        if managed_uids:
            config = self._load_config()
            for uid in managed_uids:
                try:
                    self._target(config, uid, unavailable_is_backend_failure=True)
                    preferences = self._load_request_preferences(uid)
                    limits[uid] = preferences["parent_control_enabled"]
                    if limits[uid] and preferences["daily_time_limit_minutes"]:
                        daily_limits.add(uid)
                    if limits[uid] or (check_native_limits and self._screen_time_limits_enabled(uid, False)):
                        expiry_limits.add(uid)
                except (AccessDenied, InvalidRequest):
                    if watched is not None:
                        # The live account no longer qualifies. Drop its in-memory
                        # watch without recording against the changed account.
                        for session in sessions:
                            if session.uid == uid:
                                self._counted_stretches.pop(session.path, None)
                except BrokerError as error:
                    # The child's desktops stay as they are until the next pass.
                    unavailable_limits.add(uid)
                    self._report_counted_use("limits", error)
        if watched is not None:
            tracked_uids = {uid for uid, _, _ in self._counted_stretches.values()}
            limits = {uid: configured for uid, configured in limits.items()
                      if uid in expiry_limits or (uid in tracked_uids and uid not in unavailable_limits)}
        # A desktop is in use while it is active and unlocked, even with nobody at it.
        in_use = {session.path for session in counted
                  if limits.get(session.uid) and session.active and not session.locked and not stopping}
        if self._timer_usage is not None:
            try:
                self._count_desktop_use(counted, limits, in_use)
            except Exception as error:
                # A failure in broker-owned accounting must still let GNOME relock.
                reopened_deadline = check_reopenings()
                if reopened_deadline is None:
                    raise
                self._report_counted_use("other", error)
                delay = max(0, reopened_deadline - self._monotonic())
                retry = self.expiry_lock_retry_delay()
                return delay if retry is None else min(delay, retry)

        def close_on_lock(session: SessionState, configured: bool) -> None:
            pairing = _live_desktop_pairing(session)
            if self._timer_usage is not None and pairing is not None and pairing.broker_records_use:
                now = self._now().timestamp()
                if not self._update_desktop_use(session, configured, False, int(now), now - self._monotonic()):
                    return
            del watched[session.path]

        if watched is not None:
            pending = {session.path for session in expiring
                       if (session.uid in unavailable_limits or
                           (session.uid in expiry_limits and (not session.locked or session.idle is False)))}
            # A completed stretch whose write failed stays with the pass for retry.
            for path in watched.keys() - pending - self._counted_stretches.keys():
                del watched[path]

        # A deadline runs only while the child's desktop is in use. Switching
        # back to a desktop wakes the pass, which locks it if the time ran out.
        active = {session.path: session for session in expiring
                  if session.active and not session.locked and not stopping}
        may_have_limits = expiry_limits | unavailable_limits
        for path, (original, _) in tuple(retries.items()):
            if path not in reopened and (path not in active or not _same_session(active[path], original) or
                                         original.uid not in may_have_limits):
                del retries[path]

        upcoming = None
        for path, session in active.items():
            uid = session.uid
            if uid not in expiry_limits:
                continue
            grant_only = uid not in daily_limits
            previous_deadline = self._project_usable_deadline(uid, grant_only=None)
            usable = read_balance(uid, grant_only)
            if usable == 0:
                retry = retries.get(path)
                if retry is None:
                    checked_at = self._monotonic()
                    lost = held.get(path)
                    if lost is not None and _same_session(lost, session):
                        # The retry window starts when we observe the loss.
                        LOG.warning("core.zero-time-unlock")
                        expired_at = checked_at
                    else:
                        current_deadline = self._project_usable_deadline(uid, grant_only=grant_only)
                        # A parent can end usable time before the previous deadline.
                        # Anchor that transition to the first observed zero.
                        verified = max((end for end in (previous_deadline, current_deadline) if end is not None),
                                       default=checked_at)
                        expired_at = min(checked_at, verified)
                    retry_until = expired_at + EXPIRY_LOCK_WINDOW_SECONDS
                    short_pass = checked_at < retry_until
                else:
                    _, retry_until = retry
                    # A retry keeps its cutoff even if a read takes too long.
                    # Later regular passes still enforce expiry.
                    short_pass = pass_started < retry_until or retrying_lock
                bounded = retry_until if short_pass else None
                usable, status = self._end_usable_time(
                    session, read_balance, check_native_limits=check_native_limits, retry_until=bounded,
                    on_locked=close_on_lock if watched is not None else None)
                if status != "checked":
                    retries[path] = (session, retry_until)
                    continue
                if usable in (None, 0):
                    retries.pop(path, None)
                    continue
            if usable is not None:
                retries.pop(path, None)
            # An unavailable read can keep a wake-up pending at the last
            # verified deadline without supplying positive usable time.
            if balance is None:
                # A positive recheck cached both components for the mode it
                # just observed. An unavailable read must use the current mode.
                deadline = self._project_usable_deadline(uid, grant_only=grant_only if usable is None else None)
            else:
                deadline = None if usable is None else self._monotonic() + usable
            if deadline is not None:
                upcoming = deadline if upcoming is None else min(upcoming, deadline)
        reopened_deadline = check_reopenings()
        if reopened_deadline is not None:
            upcoming = reopened_deadline if upcoming is None else min(upcoming, reopened_deadline)
        if watched is None and not stopping:
            # Keep each desktop that stays locked at zero, also across a
            # failed read. A switch, a sign-out or restored time drops it.
            for session in expiring:
                uid = session.uid
                if not (session.active and session.locked) or uid not in may_have_limits:
                    continue
                usable = read_balance(uid, uid not in daily_limits) if uid in expiry_limits else None
                previous = held.get(session.path)
                if usable == 0 or (usable is None and previous is not None and _same_session(previous, session)):
                    self._zero_time_locks[session.path] = session
        deadline_delay = None if upcoming is None else max(0, upcoming - self._monotonic())
        return min((delay for delay in (deadline_delay, self.expiry_lock_retry_delay()) if delay is not None),
                   default=None)

    def expiry_lock_retry_delay(self) -> float | None:
        """Keep a near-term wake for unresolved locks with time left to retry."""
        next_retry = self._monotonic() + EXPIRY_LOCK_RETRY_SECONDS
        if any(next_retry < cutoff for _, cutoff in self._expiry_lock_retries.values()):
            return EXPIRY_LOCK_RETRY_SECONDS
        return None

    def zero_time_locks_hold(self) -> bool | None:
        """Check the native lock of each desktop left locked at zero; None without one.

        The child's own processes can end the Plasma lock without the broker's
        approval and withhold logind's signal. The periodic pass therefore
        asks every ZERO_TIME_LOCK_CHECK_SECONDS while it waits and runs at once
        on False. It alone rechecks the time and locks the desktop again.
        A GNOME desktop the broker locked again is asked only until the next pass.
        """
        if not self._zero_time_locks:
            return None
        try:
            for session in self._zero_time_locks.values():
                current = self._sessions.get(session.path, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                if not (_same_session(current, session) and current.active and current.locked
                        and _live_desktop_pairing(current) is not None):
                    return False
        except Exception:
            return False  # Signed out or unreadable: the pass reads every session afresh.
        return True

    def _count_desktop_use(self, sessions: tuple[SessionState, ...], limits: dict[int, bool],
                           in_use: set[str]) -> None:
        """Open a stretch while a limited child's desktop is in use, and record it when it ends.

        Clearing the idle hint shows the open stretch to the daily arithmetic.
        Locking, switching away, signing out, sleep and shutdown end it: the
        stretch is recorded through Malcontent as the child, then the hint is
        set. A failure in between leaves the arithmetic counting from the
        record's end, so nothing is charged twice, and the next pass tries
        again. Sleep and shutdown wait while a desktop is in use, so its
        stretch is recorded first. A child without limits keeps the hint set,
        so enabling them starts a fresh stretch.
        """
        if not sessions and not self._counted_stretches:
            self._delay_sleep(False)
            return
        if in_use:
            self._delay_sleep(True)
        now = int(self._now().timestamp())
        present = {session.path for session in sessions}
        for path, (uid, start, end) in tuple(self._counted_stretches.items()):
            if path not in present:
                # Signed out: the session is closing or gone. The end stays
                # where the sign-out was seen, so a retry charges nothing after
                # it, and the stretch counts until Malcontent has it.
                end = now if end is None else end
                self._counted_stretches[path] = (uid, start, end)
                if self._record_stretch(uid, start, end):
                    del self._counted_stretches[path]
        offset = self._now().timestamp() - self._monotonic()
        for session in sessions:
            if session.uid not in limits:
                continue
            self._update_desktop_use(session, limits[session.uid], session.path in in_use, now, offset)
        if not in_use:
            self._delay_sleep(False)

    def _update_desktop_use(self, session: SessionState, configured: bool, in_use: bool,
                            now: int, offset: float) -> bool:
        tracked = self._counted_stretches.get(session.path)
        if session.idle is not False and tracked is not None:
            # Another program set the hint: record the stretch it hid first.
            if not self._record_stretch(session.uid, tracked[1], now):
                return False
            del self._counted_stretches[session.path]
        start = max(0, int((session.idle_since_monotonic or session.started_monotonic) / 1_000_000 + offset))
        if in_use:
            if session.idle is not False:
                if not self._set_idle_hint(session, False):
                    return False
                start = now
                LOG.info("core.counted-use", stage="open", outcome="done", seconds=0)
            self._counted_stretches[session.path] = (session.uid, start, None)
        elif session.idle is False:
            record = configured or tracked is not None
            if (record and not self._record_stretch(session.uid, start, now)) or not self._set_idle_hint(session, True):
                return False
            self._counted_stretches.pop(session.path, None)
        return True

    def _record_stretch(self, uid: int, start: int, end: int) -> bool:
        try:
            # Malcontent refuses a stretch that starts and ends in the same second.
            if start < end:
                self._timer_usage.record_usage(uid, start, end)
        except Exception as error:
            self._report_counted_use("record", error)
            return False
        LOG.info("core.counted-use", stage="record", outcome="done", seconds=min(UINT32_MAX, max(0, end - start)))
        return True

    def _set_idle_hint(self, session: SessionState, idle: bool) -> bool:
        try:
            self._sessions.set_idle_hint(session.path, idle, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            self._report_counted_use("close" if idle else "open", error)
            return False
        return True

    def _delay_sleep(self, delay: bool) -> None:
        """Hold logind's sleep and shutdown delay while a desktop is in use; release it after."""
        if delay == (self._sleep_delay is not None):
            return
        if not delay:
            self._sleep_delay.close()
            self._sleep_delay = None
            return
        try:
            self._sleep_delay = self._sessions.delay_sleep_and_shutdown(
                timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            self._report_counted_use("sleep-delay", error)

    @staticmethod
    def _report_counted_use(stage: str, error: Exception) -> None:
        LOG.warning("core.counted-use", stage=stage, outcome="failed", seconds=0)
        emit_backend_failure(BackendFailure("desktop use could not be counted"), original=error)
        record_exception(error)

    def _project_usable_deadline(self, uid: int, *, grant_only: bool | None) -> float | None:
        cached = self._usable_deadlines.get(uid)
        if cached is None:
            return None
        monotonic = self._monotonic()
        grant_deadline = (monotonic + (cached.grant_epoch - self._now().timestamp())
                          if cached.grant_epoch is not None else None)
        if grant_only or (grant_only is None and cached.daily_monotonic is None):
            return grant_deadline
        if cached.daily_monotonic is not None:
            return cached.daily_monotonic if grant_deadline is None else max(cached.daily_monotonic, grant_deadline)
        # A grant-only observation proved nothing about daily time if limits
        # were since enabled. A still-running grant can justify a future wake.
        return grant_deadline if grant_deadline is not None and grant_deadline > monotonic else None

    def _usable_seconds(self, uid: int, *, grant_only: bool = False, reopening: bool = False) -> int | None:
        """Read the child's usable time, the larger of daily time and the running grant.

        Broker-owned expiry keeps the last verified deadline after a failed read.
        Reopening takes one sample and relies on the current balance. Return
        None while the time is unknown.
        """
        try:
            if grant_only:
                live = self._read_live_grant(uid)
                now = int(self._now().timestamp())
                running = self._usable_extension_seconds(live, now)
                deadline = _UsableDeadline(None, sum(live) if live[1] and live[0] <= now else None)
                daily = 0
            else:
                daily, running, deadline = self._read_time_balance(uid, allow_unavailable_usage=True,
                                                                   wait_for_record=not reopening)
        except (BrokerError, ValueError) as error:
            record_exception(error)
        else:
            if not reopening:
                previous = self._usable_deadlines.get(uid)
                if daily is None and previous is not None:
                    deadline = replace(deadline, daily_monotonic=previous.daily_monotonic)
                self._usable_deadlines[uid] = deadline
            if daily is not None or running:
                return max(daily or 0, running)
        if reopening:
            return None
        expires_at = self._project_usable_deadline(uid, grant_only=grant_only)
        if expires_at is not None and self._monotonic() >= expires_at:
            return 0
        if expires_at is None and grant_only and uid in self._usable_deadlines:
            return 0  # The last verified grant was absent.
        return None

    def _end_usable_time(self, session: SessionState, balance: Callable[[int, bool], int | None], *,
                         check_native_limits: bool, retry_until: float | None,
                         on_locked: Callable[[SessionState, bool], None] | None,
                         reopened: bool = False) -> tuple[int | None, Literal["checked", "busy", "failed"]]:
        """Check current time and lock an exhausted desktop, including after it reopens.

        The recheck runs under the transaction lock, so an approval, a renewed
        allowance or turning limits off wins. The native lock is the only
        action: the desktop and its apps keep running, and other accounts'
        sessions are untouched. Return the checked balance and whether the
        check and any lock succeeded. A reopened desktop requires verified
        time just as it does at unlock.
        """
        if not self._acquire_request_lock("usable-time-end"):
            return None, "busy"
        uid = session.uid
        outcome = "failed"
        try:
            self._target(self._load_config(), uid, unavailable_is_backend_failure=True)
            preferences = self._load_request_preferences(uid)
            configured = preferences["parent_control_enabled"]
            enabled = configured or (check_native_limits and self._screen_time_limits_enabled(uid, False))
            grant_only = not configured or not preferences["daily_time_limit_minutes"]
            usable = balance(uid, grant_only) if enabled else None
            if enabled and reopened and usable is None:
                usable = 0
            if usable != 0:
                outcome = None if reopened else "superseded"
                return usable, "failed" if enabled and usable is None else "checked"
            checked_at = self._monotonic()
            if reopened and session.path not in self._expiry_lock_retries:
                # Give the first lock its budget after the balance read completes.
                LOG.warning("core.zero-time-unlock")
                self._expiry_lock_retries[session.path] = (session, checked_at + EXPIRY_LOCK_WINDOW_SECONDS)
            deadline = checked_at + SESSION_LOCK_TIMEOUT_SECONDS
            if retry_until is not None:
                if checked_at >= retry_until:
                    return None, "failed"
                deadline = min(deadline, retry_until)
            if on_locked is not None:
                self._sessions.verify_owner(timeout_seconds=self._lock_time_remaining(deadline))
            locked = self._lock_desktop(session, deadline, operation="usable-time-end", surface="other",
                                       verify_expiry=True)
            if locked is not None:
                self._zero_time_locks[locked.path] = locked
                if on_locked is not None:
                    on_locked(locked, configured)
            outcome = "locked" if locked is not None else "superseded"
            return 0, "checked"
        except (AccessDenied, InvalidRequest):
            outcome = None if reopened else "superseded"  # No longer an eligible child.
            return None, "checked"
        except Exception as error:
            emit_backend_failure(error if isinstance(error, BrokerError) else
                                 BackendFailure("usable time could not be ended"), original=error)
            record_exception(error)
            return None, "failed"
        finally:
            self._release_request_lock()
            if outcome is not None:
                LOG.info("core.usable-time-end", outcome=outcome)

    def _wait_for_active_pause(self, caller_uid: int) -> bool:
        # Keep one session-entry worker for the same child across pause
        # recovery, including unlocks that exhaust the client's Busy retries.
        pause = self._active_pause
        if pause is None or pause.uid != caller_uid or not pause.waiter.acquire(blocking=False):
            return False
        try:
            return pause.released.wait(PAUSE_SESSION_ENTRY_TIMEOUT_SECONDS)
        finally:
            pause.waiter.release()

    def recover_child_grants(self, caller_uid: int, target_uid: int) -> bool:
        """Settle unfinished grant operations before the sign-in time check."""
        if caller_uid != 0:
            raise AccessDenied("only the sign-in check can recover child grants")
        return self._recover_child(caller_uid, target_uid, recover_extension=False)

    def recover_child_extension(self, caller_uid: int, target_uid: int, *,
                                on_recovered: Callable[[int], None] | None = None) -> bool:
        """Reassert saved enforcement for PAM and administrator management."""
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        return self._recover_child(caller_uid, target_uid, recover_extension=True, on_recovered=on_recovered)

    def _recover_child(self, caller_uid: int, target_uid: int, *, recover_extension: bool,
                       on_recovered: Callable[[int], None] | None = None) -> bool:
        # This runs in a D-Bus worker, so wait for the current transaction
        # instead of rejecting a valid login when background monitoring wins
        # the lock. Reload target and policy once the lock is held.
        operation = "extension-recovery" if recover_extension else "grant-recovery"
        with self._transaction(operation):
            for retry in (False, True):
                if recover_extension and not self._is_admin(caller_uid):
                    raise AccessDenied("administrator access is required")
                target = self._target(self._load_config(), target_uid)
                preferences = self._load_request_preferences(target.uid)
                if not preferences["parent_control_enabled"]:
                    return False
                if caller_uid == 0:
                    # Root uses the route-specific PAM entry points even
                    # when the child's desktop has not registered yet.
                    self._recover_grant_record_locked(target, requires_child_extension=recover_extension)
                if not recover_extension or (caller_uid != 0 and not self._requires_child_extension(target.uid)):
                    return True
                if self._extensions is None:
                    raise BackendFailure("extension management is unavailable")
                try:
                    self._extensions.set_enabled(target.uid, True, recover_global_switch=True)
                except Exception as error:
                    session_lost = isinstance(error, ChildExtensionSessionLost)
                    # Fresh login can overlap logout. After session loss, activation
                    # has made no writes or verified their rollback, so retry once.
                    if session_lost and not retry:
                        continue
                    failure = BackendFailure("could not recover the child extension", expected=session_lost)
                    emit_backend_failure(failure, original=error)
                    raise failure from error
                if on_recovered is not None:
                    on_recovered(target.uid)
                return True

    def get_time_status(self, caller_uid: int, target_uid: int,
                        additional_seconds: int = 0, *, schedule_recovery=lambda _uid: None) -> TimeStatus:
        config = self._load_config()
        target = self._target(config, target_uid)
        if caller_uid != target.uid and not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller cannot inspect time for this account")
        if additional_seconds and self._grant_store is not None:
            status = self._get_grant_status(caller_uid, target_uid, additional_seconds,
                                            schedule_recovery=schedule_recovery)
            return TimeStatus(status.daily_remaining_seconds, status.running_remaining_seconds,
                              additional_seconds, status.estimate_seconds)
        return self._time_status(target.uid, additional_seconds)

    def _check_time_status_transaction(self, revision: int) -> None:
        if self._request_lock.locked():
            raise self._time_status_lock_busy()
        current_revision, other_revision, kind = self._last_transaction
        if current_revision != revision:
            kind_is_known = current_revision == revision + 1 or other_revision <= revision
            raise Busy("another request is already in progress", reason="transaction-revision",
                       transaction=kind if kind_is_known else "other")

    def _time_status_lock_busy(self) -> Busy:
        owner = self._request_lock_diagnostic  # Advisory, since the lock holder can change.
        return Busy("another request is already in progress", reason="transaction-in-progress",
                    transaction=owner[0] if owner is not None else "other")

    def _read_time_status(self, query, read):
        try:
            try:
                return read()
            except Busy as error:
                if (error.reason != "transaction-revision" or
                        error.transaction not in TIME_STATUS_RETRY_TRANSACTIONS or self._request_lock.locked()):
                    raise
                # Completed policy passes can overlap the read. Take one fresh
                # snapshot with the same guards, without waiting on the lock.
                return read()
        except Busy as error:
            LOG.info("core.time-status-busy", query=query, reason=error.reason, transaction=error.transaction)
            raise

    def get_grant_status(
            self, caller_uid: int, target_uid: int, requested_seconds: int = 0, *,
            schedule_recovery: Callable[[int], None],
    ) -> GrantStatus:
        return self._read_time_status("grant-status", lambda: self._get_grant_status(
            caller_uid, target_uid, requested_seconds, schedule_recovery=schedule_recovery,
        ))

    def _get_grant_status(
            self, caller_uid: int, target_uid: int, requested_seconds: int, *,
            schedule_recovery: Callable[[int], None],
    ) -> GrantStatus:
        config = self._load_config()
        if not (caller_uid == target_uid or caller_uid == config.kiosk_uid or
                self._is_admin(caller_uid, unavailable_is_backend_failure=True)):
            raise AccessDenied("caller cannot inspect time for this account")
        self._validate_approval_values(requested_seconds, False)
        transaction_revision = self._transaction_revision

        target, record = self._read_grant_record_for_status(
            config, target_uid, schedule_recovery=schedule_recovery,
        )
        self._check_time_status_transaction(transaction_revision)
        if self._preferences is None or self._timer_usage is None:
            raise BackendFailure("remaining-time status is unavailable")
        try:
            preferences = self._preferences.load(target.uid)
            use = self._read_daily_use(target.uid)
            record, live, transaction_revision = self._sample_grant_for_status(
                record, transaction_revision, schedule_recovery,
            )
            now = self._now()
        except BrokerError:
            raise
        except Exception as error:
            raise BackendFailure("remaining-time status is unavailable") from error
        self._check_time_status_transaction(transaction_revision)
        try:
            evaluated_at = int(now.timestamp())
            if not 0 <= evaluated_at <= UINT64_MAX:
                raise ValueError("evaluation time is outside the supported range")
            daily = self._daily_remaining(preferences, use, now, report_uid=target.uid)
            remaining = remaining_seconds(live, evaluated_at) if live[1] else 0
            mode = running_mode(record, live, remaining)
            reason = self._grant_reconciliation_reason(record, live, remaining, mode)
            # Recovery would only retire this naturally elapsed timer's tracking.
            retire_expired = reason == "expired-timer" and not remaining
            if reason is not None and not retire_expired:
                LOG.info("core.grant-status-recovery", reason=reason)
                schedule_recovery(target_uid)
                raise RecoveryPending("approved time is awaiting recovery")
            running = self._usable_extension_seconds(live, evaluated_at, remaining=remaining)
            mode = running_mode(record, live, running)
            running_end = sum(live) if mode != "none" else 0
            if mode == "none":
                running = 0
            beyond_daily = self._running_credit(record, mode, daily, running)
            saved = record.saved.seconds if record.saved else 0
            soft_app_seconds = self._soft_app_seconds(record, live, mode, evaluated_at)
            grant_remaining = saved + beyond_daily_seconds(daily, running)
            total = daily + grant_remaining
            if total > UINT32_MAX or running_end > UINT64_MAX:
                raise ValueError("grant status is outside the supported range")
            # A game left open behind the lock closes when the child enters with
            # time left: soft-app time has ended, or a saved grant without any
            # starts. Only then are the lock and running apps read.
            soft_app_open = (total > 0 and not soft_app_seconds and preferences["parent_control_enabled"]
                             and (record.saved is not None
                                  or self._soft_app_entry_state(record, live, evaluated_at) == "ended")
                             and self._soft_apps_behind_lock(target.uid, preferences))
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as error:
            raise BackendFailure("remaining-time status is invalid") from error

        estimate = 0
        if requested_seconds and fixed_credit_fits(beyond_daily + saved, requested_seconds):
            estimate = daily + beyond_daily + saved + requested_seconds
        if retire_expired:
            record, _, _ = self._sample_grant_for_status(
                record, transaction_revision, schedule_recovery, expiring=live,
            )
            LOG.info("core.grant-expiry-settled")
        else:
            if record.entry_app_retry is None:
                current_target, current_record = self._read_grant_record_for_status(
                    config, target_uid, schedule_recovery=schedule_recovery,
                    expected_revision=record.revision,
                )
                if current_target.username != target.username:
                    raise Busy("selected account changed during the status read", reason="account-changed")
                if current_record != record:
                    raise Busy("grant record changed during the status read", reason="grant-record-changed")
            _, current_live, transaction_revision = self._sample_grant_for_status(
                record, transaction_revision, schedule_recovery,
            )
            if current_live != live:
                schedule_recovery(target_uid)
                raise Busy("the native grant changed during the status read", reason="native-grant-changed")
            self._check_time_status_transaction(transaction_revision)
        return GrantStatus(
            record.revision, evaluated_at, daily, grant_remaining, total, running,
            beyond_daily, saved, mode, running_end, estimate, use.open_since is not None,
            soft_app_seconds, soft_app_open,
        )

    @staticmethod
    def _soft_app_end(record: GrantRecord, live: GrantTuple, mode: str) -> int:
        """Return the running grant's soft-app end time, or 0 when it has none.

        Soft apps are allowed only while it is later than now: the one test for
        the launch filter, the settings guard and session entry.
        """
        if mode == "fixed":
            return record.fixed.soft_app_end
        if mode == "deadline" and record.deadline == live:
            return record.deadline_soft_app_end
        return 0

    @classmethod
    def _soft_app_entry_state(cls, record: GrantRecord | None, grant: GrantTuple, now: int) -> str:
        """Return what entering the desktop does with soft-blocked apps.

        "ended": restore the saved blocks and close matching apps, because the
        running grant's soft-app end time has passed or the grant is paused or
        expired. "current": keep them for a running grant with soft-app time
        left or one that never had any. "none": there is no grant.
        """
        grant_time, grant_duration = grant
        retired = record is not None and record.fixed is not None and record.fixed.ended_by_pause
        if grant_duration == 0 and not retired:
            return "none"
        paused = retired and record.fixed.grant == grant
        if grant_time + grant_duration > now and not paused:
            soft_app_end = 0 if record is None else cls._soft_app_end(
                record, grant, running_mode(record, grant, remaining_seconds(grant, now)))
            if not 0 < soft_app_end <= now:
                return "current"
        return "ended"

    @classmethod
    def _soft_app_seconds(cls, record: GrantRecord, live: GrantTuple, mode: str, now: int) -> int:
        """Return soft-app time left on the running grant, otherwise saved with the paused one."""
        if mode != "none":
            return max(0, cls._soft_app_end(record, live, mode) - now)
        return record.saved.soft_app_seconds if record.saved else 0

    @classmethod
    def _approval_soft_app_seconds(cls, record: GrantRecord | None, live: GrantTuple, mode: str, now: int) -> int:
        if record is None:
            return 0
        if record.saved is not None:
            return record.saved.soft_app_seconds
        return cls._soft_app_seconds(record, live, mode, now)

    def _refuse_settings_while_soft_apps_run(self, record: GrantRecord | None, uid: int) -> None:
        """Keep running soft-app time matching the installed filter.

        Saving settings reinstalls the complete filter, so it waits until
        soft-app time ends or the grant is paused or revoked. A saved grant
        applies current settings when it starts.
        """
        if record is None:
            return
        live = self._read_live_grant(uid)
        now = int(self._now().timestamp())
        mode = running_mode(record, live, remaining_seconds(live, now))
        if self._soft_app_end(record, live, mode) > now:
            error = SoftAppsDeadlineRunning if mode == "deadline" else SoftAppsGrantRunning
            raise error("soft-app time is running")

    def _sample_grant_for_status(
            self, record: GrantRecord, transaction_revision: int,
            schedule_recovery: Callable[[int], None], *, expiring: GrantTuple | None = None,
    ) -> tuple[GrantRecord, GrantTuple, int]:
        if record.entry_app_retry is None and expiring is None:
            return record, self._read_live_grant(record.uid), transaction_revision
        # A timer replacing an app retry must be sampled and settled together.
        # A later read could see the old timer tuple again.
        if not self._acquire_request_lock("grant-recovery"):
            raise self._time_status_lock_busy()
        recovery_requested = False

        def request_recovery(_uid):
            nonlocal recovery_requested
            recovery_requested = True

        try:
            if self._transaction_revision != transaction_revision + 1:
                raise Busy("another request is already in progress", reason="transaction-revision")
            _, current = self._read_grant_record_for_status(
                self._load_config(), record.uid, schedule_recovery=request_recovery,
                expected_revision=record.revision, transaction_locked=True,
            )
            if current != record:
                raise Busy("grant record changed during the status read", reason="grant-record-changed")
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                live = self._read_live_grant(record.uid)
                if expiring is not None and live == expiring and self._now().timestamp() >= sum(live):
                    try:
                        return self._retire_grant_tracking(record), live, self._transaction_revision
                    except RecoveryPending:
                        request_recovery(record.uid)
                        raise
                try:
                    settled = self._discard_replaced_entry_retry(record, live)
                except RecoveryPending:
                    request_recovery(record.uid)
                    raise
                if expiring is not None:
                    if live != expiring:
                        request_recovery(record.uid)
                        raise Busy("the native grant changed during the status read", reason="native-grant-changed")
                    raise Busy("the grant is no longer expired", reason="grant-no-longer-expired")
                return settled, live, self._transaction_revision
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        except GrantStoreError as error:
            LOG.info("core.grant-status-recovery", reason="expiry-retirement-unverified")
            request_recovery(record.uid)
            raise RecoveryPending("expired grant retirement could not be verified") from error
        finally:
            self._release_request_lock()
            if recovery_requested:
                schedule_recovery(record.uid)

    @staticmethod
    def _running_credit(record: GrantRecord, mode: str, daily: int, remaining: int) -> int:
        if mode != "fixed":
            return 0
        credit = record.fixed.credit_seconds
        return min(beyond_daily_seconds(daily, remaining),
                   MAX_SAVED_SECONDS if credit is None else credit)

    @staticmethod
    def _grant_reconciliation_reason(
            record: GrantRecord, live: GrantTuple, remaining: int, mode: str,
    ) -> str | None:
        if record.entry_time_restore is not None and not remaining:
            return "expired-timer" if live[1] else "cleared-timer"
        if record.saved is not None:
            if remaining:
                if record.deadline is None:
                    return "saved-time-conflict"
                return "untracked-deadline" if record.deadline != live else None
            if not remaining and record.legacy_saved:
                return "legacy-saved-time"
        if mode == "none" and (record.deadline is not None or
                               (record.fixed is not None and not record.fixed.ended_by_pause)):
            return "expired-timer" if live[1] else "cleared-timer"
        if mode == "fixed" and record.fixed.credit_seconds is None:
            return "missing-fixed-credit"
        if mode == "deadline" and record.deadline != live:
            return "untracked-deadline"
        return None

    def has_running_soft_blocked_apps(self, caller_uid: int, target_uid: int) -> bool:
        config = self._load_config()
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        target = self._target(config, target_uid)
        targets, patterns = self._soft_app_policy(self._load_request_preferences(target.uid))
        if not (targets or patterns):
            return False
        if self._running_apps is None:
            raise BackendFailure("running application status is unavailable")
        try:
            return self._running_apps.has_running(target.uid, targets, patterns)
        except Exception as error:
            raise BackendFailure("running application status is unavailable") from error

    def list_running_soft_blocked_apps(self, caller_uid: int, target_uid: int) -> tuple[str, ...]:
        """Return saved policy IDs for running soft apps, without changing state."""
        config = self._load_config()
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        target = self._target(config, target_uid)
        preferences = self._load_request_preferences(target.uid)
        policies = {}
        for app_id, entry in preferences["apps"].items():
            if entry["state"] != "conditional":
                continue
            policy = {"apps": {app_id: entry}}
            targets = blocked_targets(policy, False)
            patterns = blocked_patterns(policy, False)
            if targets or patterns:
                policies[app_id] = targets, patterns
        if not policies:
            return ()
        if self._running_apps is None:
            raise BackendFailure("running application status is unavailable")
        try:
            return self._running_apps.list_running(target.uid, policies)
        except Exception as error:
            raise BackendFailure("running application status is unavailable") from error

    def _time_status(self, target_uid: int, additional_seconds: int) -> TimeStatus:
        daily, running, _deadline = self._read_time_balance(target_uid)
        assert daily is not None  # The public balance requires a complete read.
        return TimeStatus(daily, running, additional_seconds,
                          calculate_active_extension_seconds(daily, running, additional_seconds))

    def _read_time_balance(self, target_uid: int, *, allow_unavailable_usage: bool = False,
                           wait_for_record: bool = True) -> tuple[int | None, int, _UsableDeadline]:
        if self._preferences is None or self._timer_usage is None:
            raise BackendFailure("remaining-time status is unavailable")
        stage = "preferences"
        try:
            preferences = self._preferences.load(target_uid)
            stage = "usage"
            try:
                use = self._read_daily_use(target_uid, wait_for_record=wait_for_record)
            except Exception as error:
                if not allow_unavailable_usage:
                    raise
                record_exception(error)
                use = None
            stage = "grant"
            grant = self._accounts.get_extension(target_uid)
        except Exception as error:
            LOG.warning("core.009", stage=stage, error_type=error_code(error))
            raise BackendFailure("remaining-time status is unavailable") from error

        now = self._now()
        observed_at = self._monotonic()
        epoch = now.timestamp()
        epoch_second = int(epoch)
        daily, exhausted_at = (None, None) if use is None else self._daily_balance(preferences, use, now)
        try:
            running = self._usable_extension_seconds(grant, epoch_second)
        except ValueError as error:
            raise InvalidRequest("remaining-time values must be unsigned 32-bit integers") from error
        daily_deadline = None
        if daily is not None:
            daily_end = epoch_second + daily if exhausted_at is None else exhausted_at
            daily_deadline = observed_at + (daily_end - epoch)
        grant_end = sum(grant) if grant[1] and grant[0] <= epoch_second else None
        return daily, running, _UsableDeadline(daily_deadline, grant_end)

    def _read_daily_use(self, uid: int, *, query: Callable[[], UsageIntervals] | None = None,
                        wait_for_record: bool = True) -> DailyUse:
        """Read GNOME's counting state and Malcontent's record of completed use.

        The sessions come first: a stretch that ends between the two reads is
        then in the record, and its end bounds the part still counted as open.
        Stretches the broker has not recorded yet after a sign-out count too.
        They are read before the record, which has any that are gone by then.
        On reopening, return one sample and let the expiry pass recheck later.
        """
        while True:
            try:
                open_since, ended_at, counted_by_broker = self._current_stretch(uid)
            except Exception as error:
                raise BackendFailure("the child's activity is unavailable") from error
            unrecorded = tuple((start, end) for owner, start, end in tuple(self._counted_stretches.values())
                               if owner == uid and end is not None)
            recorded = self._completed_usage(uid, query)
            settled = ended_at is None or any(end >= ended_at - 2 for _, end in recorded)
            if (not wait_for_record or open_since is not None or settled or
                    self._now().timestamp() - ended_at >= USAGE_RECORD_SECONDS):
                return DailyUse(recorded + unrecorded, open_since, counted_by_broker)
            self._sleep(ALLOWANCE_CHECK_INTERVAL)

    def _current_stretch(self, uid: int) -> tuple[float | None, float | None, bool]:
        """Return when GNOME began counting, or when it last stopped.

        Logind's idle flag follows GNOME's counting state, or the broker's on a
        desktop that records no use itself. A session that has never been idle
        has counted since it started. The flag tells whether every counting
        session is one the broker counts. The broker records a stretch before
        it sets the flag, so only GNOME's stop can still await its record.
        """
        sessions = tuple(session for session in
                         self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                         if session.kind in GRAPHICAL_SESSION_TYPES and session.state != "closing")
        if any(type(session.idle) is not bool for session in sessions):
            raise RuntimeError("a child session has no idle state")
        # Use elapsed time, so the time asleep or a clock change adds no use. GNOME
        # also marks the session idle for a suspend, unless the screen does not lock.
        offset = self._now().timestamp() - self._monotonic()
        counting = [session for session in sessions if not session.idle]
        if counting:
            return (min(session.idle_since_monotonic or session.started_monotonic for session in counting)
                    / 1_000_000 + offset, None, all(_broker_records(session) for session in counting))
        ended = max((session.idle_since_monotonic for session in sessions if not _broker_records(session)),
                    default=0)
        return None, ended / 1_000_000 + offset if ended else None, False

    def _completed_usage(self, uid: int, query=None, *, timeout: float | None = None) -> UsageIntervals:
        if self._timer_usage is None:
            raise BackendFailure("completed usage is unavailable")
        try:
            usage = tuple(self._timer_usage.query_usage(uid, timeout_seconds=timeout) if query is None else query())
            valid = all(isinstance(entry, tuple) and len(entry) == 2 and
                        _valid_usage_interval(*entry) for entry in usage)
        except Exception as error:
            raise BackendFailure("completed usage is unavailable") from error
        if not valid:
            raise BackendFailure("timer usage returned an invalid interval")
        return usage

    def _start_timer_service(self, uid: int) -> None:
        """Help the next grant or limit change reach GNOME.

        Malcontent announces changes only while its timer service runs, which
        is 30 seconds after a request. Any usage query is such a request.
        """
        try:
            self._completed_usage(uid)
        except BackendFailure:
            pass  # GNOME still catches up when the child comes back.

    def _daily_remaining(self, preferences: dict, use: DailyUse, now: datetime, *,
                         report_uid: int | None = None) -> int:
        return self._daily_balance(preferences, use, now, report_uid=report_uid)[0]

    def _daily_balance(self, preferences: dict, use: DailyUse, now: datetime, *,
                       report_uid: int | None = None) -> tuple[int, int | None]:
        """Return today's remaining allowance and the instant the use exhausted it, if known."""
        limit = preferences["daily_time_limit_minutes"] * 60 if preferences["parent_control_enabled"] else 0
        now_seconds = int(now.timestamp())
        today = int(datetime.combine(now.date(), datetime.min.time(), tzinfo=now.tzinfo).timestamp())
        intervals = list(use.recorded)
        if use.open_since is not None:
            # GNOME records the stretch so far at every limit or grant change.
            # The broker records only finished stretches, so on its desktops a
            # record, even one the child sent itself, never shortens the open part.
            last_record = 0 if use.counted_by_broker else max(
                (end for _, end in use.recorded if end <= now_seconds), default=0)
            intervals.append((max(int(use.open_since), last_record), now_seconds))
        used = 0
        exhausted_at = None
        for start, end in _merge_usage_intervals(
            (max(start, today), min(end, now_seconds)) for start, end in intervals
            if min(end, now_seconds) > max(start, today)
        ):
            if used < limit <= used + end - start:
                exhausted_at = start + limit - used
            used += end - start
        if report_uid is not None:
            # Status polling repeats; log each new exhausted reading once.
            exhausted = (limit, used) if 0 < limit <= used else None
            if self._exhausted_daily_usage.get(report_uid) != exhausted:
                self._exhausted_daily_usage[report_uid] = exhausted
                if exhausted is not None:
                    LOG.info("core.daily-usage-exhausted", allowance_seconds=limit, used_seconds=used)
        return max(0, limit - used), exhausted_at

    @staticmethod
    def _check_caller(config: Configuration, caller_uid: int) -> None:
        if caller_uid != config.kiosk_uid:
            raise AccessDenied("caller is not the configured request station")

    @staticmethod
    def _saved_time_request_kind(config: Configuration, caller_uid: int, target_uid: int) -> str:
        if caller_uid != 0 and caller_uid == config.kiosk_uid:
            return "kiosk"
        if caller_uid >= MIN_MANAGED_UID and caller_uid == target_uid:
            return "child"
        raise AccessDenied("caller cannot manage this account's saved time")

    def _resolve_saved_time_session(
            self, caller_uid: int, sender: str, *, expected: SessionState | None = None,
            after_own_lock: bool = False,
            timeout_seconds: float = SESSION_LOCK_TIMEOUT_SECONDS) -> SessionState:
        if self._sessions is None:
            raise AccessDenied("caller session is unavailable")
        try:
            session = self._sessions.resolve(sender, timeout_seconds=timeout_seconds)
        except Exception as error:
            raise AccessDenied("caller session is unavailable") from error
        if (session is None or session.uid != caller_uid or session.remote or
                session.state == "closing" or
                (not after_own_lock and (not session.active or session.locked)) or
                (expected is not None and not _same_session(session, expected))):
            raise AccessDenied("caller has no eligible local session")
        return session

    def _saved_time_context(self, caller_uid: int, sender: str, target_uid: int) -> SavedTimeContext:
        config = self._load_config()
        request_kind = self._saved_time_request_kind(config, caller_uid, target_uid)
        target, preferences = self._saved_time_target(config, target_uid)
        session = self._resolve_saved_time_session(caller_uid, sender)
        return SavedTimeContext(caller_uid, sender, request_kind, target, preferences, session)

    def _saved_time_target(self, config: Configuration, target_uid: int) -> tuple[UserAccount, dict]:
        target = self._grant_mutation_target(config, target_uid)
        preferences = self._load_request_preferences(target.uid)
        if not preferences["parent_control_enabled"]:
            raise AccessDenied("parent control is not enabled for this account")
        return target, preferences

    def _recheck_saved_time_context(self, context: SavedTimeContext, record: GrantRecord) -> None:
        config = self._load_config()
        if context.request_kind == "recovery":
            self._check_record_account(record, config=config)
            if self._load_request_preferences(record.uid) != context.preferences:
                raise Stale("preferences changed during saved-time recovery")
            self._require_no_unlocked_child_desktops(context)
            return
        self._recheck_saved_time_selection(config, context, record)
        if context.desktops_locked:
            self._require_no_unlocked_child_desktops(context)
        self._resolve_saved_time_session(
            context.caller_uid, context.sender, expected=context.session,
            after_own_lock=context.desktops_locked and context.request_kind == "child",
        )
        if not self._caller_alive(context.sender):
            raise AccessDenied("caller disconnected during request")

    def _recheck_saved_time_selection(self, config: Configuration, context: SavedTimeContext,
                                      record: GrantRecord, *,
                                      approver: UserAccount | None = None) -> None:
        request_kind = self._saved_time_request_kind(config, context.caller_uid, context.target.uid)
        if request_kind != context.request_kind:
            raise AccessDenied("caller role changed during request")
        self._check_record_account(record, config=config)
        if approver is not None and self._approver(config, approver.uid) != approver:
            raise AccessDenied("selected approver changed during authorization")
        if self._load_request_preferences(context.target.uid) != context.preferences:
            raise AccessDenied("preferences changed during request")

    @buffer_saved_time_logs
    def pause_grant(self, caller_uid: int, sender: str, target_uid: int, revision: int) -> None:
        with self._transaction("pause"):
            if type(revision) is not int or not 0 <= revision <= UINT64_MAX:
                raise InvalidRequest("grant record revision is invalid")
            context = self._saved_time_context(caller_uid, sender, target_uid)
            record = self._recover_grant_record_locked(context.target, revision=revision)
            _, in_use = self._daily_allowance(context.target.uid, context.preferences, context.request_kind)
            if in_use:
                raise Stale("pausing the daily allowance signs the child out")
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                try:
                    self._pause_grant_locked(context, record, lock=True)
                except GrantAccountChanged:
                    self._reject_invalid_grant(record)

    def _daily_allowance(self, uid: int, preferences: dict, request_kind: str) -> tuple[int, bool]:
        """Return the daily allowance left and whether it is in use.

        A child in the overlay is at the desktop, even if GNOME is not counting yet.
        """
        use = self._read_daily_use(uid)
        daily = self._daily_remaining(preferences, use, self._now())
        return daily, daily > 0 and (use.open_since is not None or request_kind == "child")

    @buffer_saved_time_logs
    def pause_allowance(self, caller_uid: int, sender: str, target_uid: int) -> bool:
        """Save a running fixed grant, then sign the child out."""
        report = {"surface": "other", "outcome": "failed", "wait": "none", "end": "none"}
        started = self._monotonic()
        try:
            signed_out = self._pause_allowance(caller_uid, sender, target_uid, report)
            report["outcome"] = "signed-out" if signed_out else "not-approved"
            return signed_out
        except Stale:
            report["outcome"] = "stale"
            raise
        except AccessDenied:
            report["outcome"] = "denied"
            raise
        except Busy:
            report["outcome"] = "busy"
            raise
        finally:
            log_saved_time("grant.allowance-pause", **report,
                           elapsed_ms=int(min(2147483647, max(0, self._monotonic() - started) * 1000)))

    def _pause_allowance(self, caller_uid: int, sender: str, target_uid: int, report: dict) -> bool:
        with self._approval_slot(), ExitStack() as scope:
            with self._transaction("pause"):
                config = self._load_config()
                kind = self._saved_time_request_kind(config, caller_uid, target_uid)
                report["surface"] = kind
                target, preferences = self._saved_time_target(config, target_uid)
                self._recover_grant_record_locked(target)
                kiosk = kind == "kiosk"
                approval = scope.enter_context(self._authorizer.watch_deferred(
                    "kiosk-pause" if kiosk else kind, sender, str(uuid.uuid4()), caller_uid,
                ))
                caller = approval.session
                if caller is None or not self._allowance_desktop(caller, kiosk=kiosk):
                    raise AccessDenied("allowance pause requires a local desktop")
                sessions = self._sessions.pin(timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                children = sessions.for_user(target.uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                graphical = self._live_graphical_sessions(children)
                originals = tuple(s for s in graphical if self._allowance_desktop(s)
                                  and (s.desktop or len(graphical) == 1))
                if not originals or (not kiosk and not any(_same_session(caller, s) for s in originals)):
                    raise Stale("the child has no selected local desktop")
                password = kiosk and not self._only_kiosk_child(caller_uid, target.uid)
                if password:
                    self._allowance_pause_record(target, preferences)
                    language = self.get_child_language(caller_uid, target.uid)
                    translations = load_translations(language, (target.desktop_language,))
                    message = translations.gettext("Pause timer")
            if password and approval.authenticate(target.label, str(target.uid), message) != "approved":
                return False

            with self._transaction("pause"):
                def validate_unnamed_desktop():
                    if originals[0].desktop:
                        return
                    current = sessions.for_user(target.uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                    graphical = self._live_graphical_sessions(current)
                    if (len(graphical) != 1 or not _same_session(graphical[0], originals[0])
                            or not self._allowance_desktop(graphical[0])):
                        raise Stale("the selected desktop changed")

                record, running = None, False

                def validate():
                    nonlocal record, running
                    current_config = self._load_config()
                    if (self._saved_time_request_kind(current_config, caller_uid, target_uid) != kind
                            or self._target(current_config, target_uid) != target):
                        raise Stale("selected account changed")
                    if kiosk and not password and not self._only_kiosk_child(caller_uid, target.uid):
                        raise Stale("the station now requires child authentication")
                    sessions.verify_owner(timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                    validate_unnamed_desktop()
                    record, running = self._allowance_pause_record(target, preferences)
                    validate_unnamed_desktop()
                    self._resolve_saved_time_session(caller_uid, sender, expected=caller)

                if not approval.admit(validate=validate, without_authentication=not password):
                    return False
                if running:
                    # The grant's end time would keep running after the sign-out.
                    context = SavedTimeContext(caller_uid, sender, kind, target, preferences, caller)
                    with self._accounts.bind_grant_mutations(record.uid, record.username):
                        try:
                            self._pause_grant_locked(context, record, lock=False)
                        except _NoPausableTime:
                            pass  # The grant adds nothing beyond the daily allowance.
                        except GrantAccountChanged:
                            self._reject_invalid_grant(record)
                self._stop_allowance_desktops(sessions, originals, report=report)

        deadline = self._monotonic() + SESSION_LOCK_TIMEOUT_SECONDS
        while self._monotonic() < deadline:
            if all(self._allowance_desktop_ended(sessions, original, deadline) for original in originals):
                return True
            self._sleep(min(ALLOWANCE_CHECK_INTERVAL, max(0, deadline - self._monotonic())))
        report["outcome"] = "unconfirmed"
        raise BackendFailure("child desktop logout could not be confirmed")

    def _only_kiosk_child(self, caller_uid: int, target_uid: int) -> bool:
        config = self._load_config()
        self._check_caller(config, caller_uid)
        try:
            children = tuple(user.uid for user in self._accounts.list_users(strict=True)
                             if self._eligible(config, user))
        except Exception:
            return False
        return children == (target_uid,)

    @staticmethod
    def _live_graphical_sessions(sessions):
        return tuple(s for s in sessions if s.kind in GRAPHICAL_SESSION_TYPES and s.state in {"active", "online"})

    @staticmethod
    def _allowance_desktop(session: SessionState, *, kiosk=False) -> bool:
        # An unnamed GDM desktop is still bound by the account, its sign-in
        # service and the native allowance checks.
        return not session.remote and paired_session(session.service, session.desktop, session.kind, kiosk=kiosk)

    def _allowance_pause_record(self, target: UserAccount, preferences: dict) -> tuple[GrantRecord, bool]:
        """Check that signing out pauses allowance; return the record and whether a fixed grant runs."""
        if self._load_request_preferences(target.uid) != preferences:
            raise Stale("preferences changed during request")
        record = self._load_saved_time_record(target)
        live = self._read_live_grant(target.uid)
        mode = running_mode(record, live, remaining_seconds(live, int(self._now().timestamp())))
        pending = any((record.intent, record.daily_credit_edit, record.bridge_repair))
        if (pending or mode == "deadline" or
                not self._daily_remaining(preferences, self._read_daily_use(target.uid), self._now())):
            raise Stale("signing out does not pause the current timer")
        return record, mode == "fixed"

    def _original_allowance_desktop(self, sessions, original, deadline):
        current = sessions.find(original.path, timeout_seconds=deadline - self._monotonic())
        return current if current is not None and _same_session(current, original) else None

    def _allowance_desktop_ended(self, sessions, original, deadline):
        try:
            current = self._original_allowance_desktop(sessions, original, deadline)
            return current is None or current.state == "closing"
        except Exception:
            return False

    def _stop_allowance_desktops(self, sessions, originals, *, report):
        deadline = self._monotonic() + SESSION_LOCK_TIMEOUT_SECONDS
        cutoff = self._now().timestamp()
        cutoff_monotonic = self._monotonic()
        for original in originals:
            try:
                current = self._original_allowance_desktop(sessions, original, min(deadline, self._monotonic() + 0.25))
                if current is not None and self._allowance_desktop(current) and not current.locked:
                    sessions.send_session_action(current, "Lock")
            except Exception:
                # A failed lock/usage check never vetoes the authorized logout.
                pass

        while self._monotonic() < deadline:
            sample = min(deadline, self._monotonic() + 0.5)
            if all(self._allowance_desktop_ended(sessions, original, sample) for original in originals):
                report["wait"] = "ended"
                return
            if len(originals) == 1 and self._allowance_cutoff_recorded(
                sessions, originals[0], cutoff, cutoff_monotonic, sample,
            ):
                report["wait"] = "cutoff"
                break
            self._sleep(min(ALLOWANCE_CHECK_INTERVAL, max(0, deadline - self._monotonic())))
        else:
            report["wait"] = "deadline"
        report["end"] = "not-sent"

        dispatch_deadline = self._monotonic() + 0.5
        sessions.verify_owner(timeout_seconds=dispatch_deadline - self._monotonic())

        def terminate(original):
            while self._monotonic() < dispatch_deadline:
                try:
                    current = self._original_allowance_desktop(
                        sessions, original, min(dispatch_deadline, self._monotonic() + 0.25),
                    )
                except Exception:
                    self._sleep(min(0.05, max(0, dispatch_deadline - self._monotonic())))
                    continue
                if current is not None and self._allowance_desktop(current) and current.state != "closing":
                    try:
                        action = login_manager(current.service).end_action
                        sessions.send_session_action(current, action)
                        report["end"] = action.lower()
                    except Exception:
                        # Observe the original session even if sending fails.
                        pass
                return

        if len(originals) == 1:
            terminate(originals[0])
        else:
            # One unavailable path cannot delay another's termination dispatch.
            with ThreadPoolExecutor(max_workers=min(len(originals), 8)) as workers:
                tuple(workers.map(terminate, originals))

    def _allowance_cutoff_recorded(self, sessions, original, cutoff, cutoff_monotonic, deadline):
        if original.idle is not False:
            return False
        try:
            # Usage is per UID. A single fresh interval only proves the cutoff
            # if it covers the whole observed activity of the sole desktop.
            uid = original.uid
            graphical = self._live_graphical_sessions(
                sessions.for_user(uid, timeout_seconds=deadline - self._monotonic()),
            )
            if len(graphical) != 1:
                return False
            current, = graphical
            if not (_same_session(current, original) and current.locked and current.idle):
                return False
            # The user-wide native active interval can precede the desktop's
            # last un-idle hint if another session kept the user active.
            first = original.started_monotonic / 1_000_000
            last = current.idle_since_monotonic / 1_000_000
            if not first <= cutoff_monotonic <= last <= self._monotonic():
                return False
            usage = self._completed_usage(uid, timeout=self._lock_time_remaining(deadline))
            if self._original_allowance_desktop(sessions, original, deadline) != current:
                return False
        except Exception:
            return False
        now = self._now().timestamp()
        if abs(now - cutoff - (self._monotonic() - cutoff_monotonic)) > 1:
            return False
        start = int(cutoff + first - cutoff_monotonic)
        end = int(cutoff + last - cutoff_monotonic)
        return end > start and any(a <= start and end <= b <= int(now) for a, b in _merge_usage_intervals(usage))

    @buffer_saved_time_logs
    def use_saved_time(self, caller_uid: int, sender: str, target_uid: int, revision: int) -> None:
        with self._transaction("redemption"):
            if type(revision) is not int or not 0 <= revision <= UINT64_MAX:
                raise InvalidRequest("grant record revision is invalid")
            context = self._saved_time_context(caller_uid, sender, target_uid)
            record = self._recover_grant_record_locked(context.target, revision=revision)
            if record.saved is None:
                raise Stale("no saved time remains")
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                try:
                    with self._log_redemption(context.request_kind, record):
                        self._redeem_saved_time_locked(context, record)
                except GrantAccountChanged:
                    self._reject_invalid_grant(record)

    @contextmanager
    def _log_redemption(self, surface: str, record: GrantRecord):
        outcome, seconds = "failed", 0
        try:
            yield
        except (RecoveryPending, RollbackFailure):
            outcome = "pending"
            raise
        else:
            outcome, seconds = "committed", record.saved.seconds
        finally:
            log_saved_time("grant.redemption", surface=surface, outcome=outcome, redeemed_seconds=seconds)

    @buffer_saved_time_logs
    def enter_desktop(self, caller_uid: int, target_uid: int, service: str | None = None,
                      session_id: str = "", started_monotonic: int = 0, *,
                      locked_peer_pid: int | None = None,
                      check_attempt: Callable[[], None] | None = None) -> bool:
        """Let the child in once the sign-in check has bound the desktop it enters.

        The check holds input until this returns. Start a saved grant, then run
        session-entry reconciliation. App enforcement errors are reported and
        retried by the broker. Admission still requires verified
        usable time at handoff. An unstarted saved grant counts for nothing.

        The original PAM call omits the service and uses GNOME activation.
        The service-bound call also carries the selected retained session's
        identity, or an empty ID and zero start time for a fresh session.
        """
        if caller_uid != 0:
            raise AccessDenied("only the sign-in check can enter a desktop")
        if bool(session_id) != bool(started_monotonic) or (session_id and service is None):
            raise InvalidRequest("retained session identity is incomplete")
        if locked_peer_pid is not None and (not session_id or type(locked_peer_pid) is not int
                                            or not 1 <= locked_peer_pid <= UINT32_MAX):
            raise InvalidRequest("locker session identity is incomplete")
        if not self._acquire_request_lock("session-entry", timeout=TRANSACTION_WAIT_SECONDS):
            raise Busy("another request is already in progress")
        try:
            requires_child_extension = True
            protects_logind = False
            manager = None
            if service is not None:
                manager = login_manager(service)
                if manager is None:
                    raise AccessDenied("the sign-in service has no supported desktop pairing")
                requires_child_extension = manager.requires_child_extension
                protects_logind = manager.protects_logind
            if locked_peer_pid is not None and not protects_logind:
                raise AccessDenied("the desktop pairing does not support the native locker")
            sessions = self._sessions
            if protects_logind:
                try:
                    sessions = sessions.pin(timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                except Exception as error:
                    raise BackendFailure("desktop session manager could not be verified") from error

            limited_entry = False

            def check_handoff():
                if locked_peer_pid is not None:
                    self._check_locked_entry(sessions, target_uid, service, session_id,
                                             started_monotonic, locked_peer_pid)
                elif session_id or protects_logind:
                    self._check_greeter_entry(sessions, target_uid, service, session_id, started_monotonic)
                if protects_logind:
                    try:
                        sessions.verify_owner(timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
                    except SessionOwnerChanged as error:
                        raise AccessDenied("desktop session manager changed before entry") from error
                    except Exception as error:
                        raise BackendFailure("desktop session manager could not be verified") from error
                    if not manager.active:
                        raise AccessDenied("the sign-in service no longer has its desktop hooks")
                if check_attempt is not None:
                    check_attempt()
                if (limited_entry and manager is not None and manager.supports_admission_suspension
                        and not manager.admits_limited_desktop()):
                    raise AccessDenied("desktop admission is no longer available")

            check_handoff()
            try:
                target = self._grant_mutation_target(self._load_config(), target_uid)
            except AccessDenied:
                if service is not None:
                    raise
                return True  # An adult's own limits are Malcontent's alone.
            preferences = self._load_request_preferences(target.uid)
            configured = preferences["parent_control_enabled"]
            if service is None:
                # GDM saved the chosen desktop before this step. A grant at
                # the station can enable native limits with the switch off.
                self._reset_gated_saved_session(target.uid, configured=configured)
            if not configured:
                if service is None:
                    self._prepare_entry_logind_policy(target.uid, protects_logind=False, limited=False)
                    if not self._has_snap_policy:
                        return True
                if service is None or not self._screen_time_limits_enabled(target.uid, False):
                    try:
                        self._check_entry_snap_policy(target, preferences, check_handoff)
                    except _EntryAppFailure as error:
                        live = (0, 0)
                        record = None
                        if self._grant_store is not None:
                            try:
                                live = self._read_live_grant(target.uid)
                                record = self._load_saved_time_record(target)
                            except (BackendFailure, Stale) as sample_error:
                                record_exception(sample_error)
                        self._report_entry_app_failure(error, record, live, policy="snap",
                                                       continuing=record is not None and record.entry_app_retry == live)
                    self._check_grant_account(self._load_config(), target)
                    check_handoff()
                    return True
            if manager is not None and not manager.admits_limited_desktop():
                raise AccessDenied("the running distribution does not support this desktop pairing")
            limited_entry = True
            if self._plasma_policy is not None:
                self._prepare_entry_logind_policy(target.uid, protects_logind=protects_logind, limited=True)
                self._check_grant_account(self._load_config(), target)
                check_handoff()
            record = self._recover_grant_record_locked(target, requires_child_extension=requires_child_extension)
            use = self._read_daily_use(target.uid) if configured else None
            now = self._now()
            daily = self._daily_remaining(preferences, use, now) if use is not None else 0
            saved_app_failure = None
            close_against = None
            apps_checked = False
            if daily and record is not None and record.saved is not None and record.deadline is None:
                try:
                    with (self._accounts.bind_grant_mutations(record.uid, record.username),
                          self._log_redemption("entry", record)):
                        started = self._start_saved_grant(
                            target, record, preferences, daily, int(now.timestamp()),
                            lambda: self._check_record_account(record),
                            activate_child_extension=requires_child_extension, entry=True,
                            check_handoff=check_handoff if service is not None else None,
                        )
                        if service is not None and started:
                            return True  # Verified immediately before committing saved time.
                except GrantAccountChanged:
                    self._reject_invalid_grant(record)
                except _EntryDailyExhausted:
                    check_handoff()
                    return False
                except _EntrySavedGrantNotStarted as error:
                    apps_checked = error.strict_policy_checked
                    close_against = error.close_against
                except _EntryAppFailure as error:
                    emit_backend_failure(error, original=error.__cause__)
                    saved_app_failure = error
                    apps_checked = error.strict_policy_checked
                    close_against = error.close_against
            elif not (daily or self._usable_extension_seconds(self._read_live_grant(target.uid), int(now.timestamp()))):
                if not configured:
                    self._require_native_entry_limits(target.uid)
                check_handoff()
                return False
            if close_against is not None:
                self._set_entry_app_retry(*close_against)
            if not apps_checked:
                apps_checked = self._check_entry_apps(target, check_handoff,
                                                      consume_retry=close_against is None and saved_app_failure is None)
            if close_against is None and saved_app_failure is not None and saved_app_failure.retry is not None:
                self._set_entry_app_retry(*saved_app_failure.retry)
            allowed, apps_due = self._verify_desktop_handoff(target, check_app_expiry=not apps_checked,
                                                             check_handoff=check_handoff,
                                                             require_native_limits=service is not None,
                                                             grant_only=not configured)
            if allowed and apps_due:
                # The final time check can cross the soft-app deadline after
                # the first pass found an active grant. Reconcile once more.
                self._check_entry_apps(target, check_handoff)
                allowed, _ = self._verify_desktop_handoff(target, check_app_expiry=False, check_handoff=check_handoff,
                                                           require_native_limits=service is not None,
                                                           grant_only=not configured)
            return allowed
        finally:
            self._release_request_lock()

    @staticmethod
    def _check_greeter_entry(sessions: Sessions, uid: int, service: str, session_id: str,
                             started_monotonic: int) -> None:
        try:
            live = sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            raise BackendFailure("desktop sessions could not be verified") from error
        # Plasma managers cannot return to a closing session.
        candidates = tuple(session for session in live
                           if session.service == service and session.state != "closing")
        if not session_id:
            if candidates:
                raise AccessDenied("a competing session appeared before desktop entry")
            return
        if len(candidates) != 1:
            raise AccessDenied("retained session changed before desktop entry")
        session, = candidates
        if ((session.uid, session.session_id, session.started_monotonic) != (uid, session_id, started_monotonic)
                or session.remote or session.state != "online"
                or not paired_session(service, session.desktop, session.kind)):
            raise AccessDenied("retained session changed before desktop entry")

    @staticmethod
    def _check_locked_entry(sessions: Sessions, uid: int, service: str, session_id: str,
                            started_monotonic: int, peer_pid: int) -> None:
        try:
            session = sessions.locker_session(uid, peer_pid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            raise BackendFailure("locked session could not be verified") from error
        if (not session.active or not session.locked or session.remote or session.state != "active"
                or (session.uid, session.service, session.session_id, session.started_monotonic)
                != (uid, service, session_id, started_monotonic)
                or not paired_session(service, session.desktop, session.kind)):
            raise AccessDenied("locked session changed before desktop entry")

    def _check_entry_apps(self, target: UserAccount, check_handoff: Callable[[], None], *, consume_retry=True) -> bool:
        """Return whether entry attempted the full app blocks and closure."""
        try:
            return self._reconcile_session_entry_locked(target, consume_retry=consume_retry, check_handoff=check_handoff)
        except _EntryAppFailure as error:
            return error.strict_policy_checked  # Reconciliation reported the failure.

    def _verify_desktop_handoff(self, target: UserAccount, *, check_app_expiry: bool,
                                check_handoff: Callable[[], None], require_native_limits: bool,
                                grant_only: bool) -> tuple[bool, bool]:
        use = None if grant_only else self._read_daily_use(target.uid)
        preferences = self._load_request_preferences(target.uid)
        record = self._load_saved_time_record(target) if self._grant_store is not None else None
        live = self._read_live_grant(target.uid)
        self._check_grant_account(self._load_config(), target)
        if record is not None:
            record = self._discard_replaced_entry_retry(record, live)
        if require_native_limits:
            self._require_native_entry_limits(target.uid)
        check_handoff()
        now = self._now()
        epoch = int(now.timestamp())
        daily = self._daily_remaining(preferences, use, now) if use is not None else 0
        allowed = bool(daily or self._usable_extension_seconds(live, epoch))
        return allowed, check_app_expiry and self._soft_app_entry_state(record, live, epoch) == "ended"

    def _require_native_entry_limits(self, uid: int) -> None:
        try:
            limit_type = self._accounts.get_limit_type(uid)
        except GrantAccountChanged:
            raise
        except Exception as error:
            raise BackendFailure("native limits could not be verified during session entry") from error
        if not limit_type:
            raise AccessDenied("native limits were disabled during session entry")

    def _redeem_saved_time_locked(self, context: SavedTimeContext, record: GrantRecord) -> None:
        self._recheck_saved_time_context(context, record)
        use = self._read_daily_use(context.target.uid)
        now = self._now()
        daily = self._daily_remaining(context.preferences, use, now)
        if daily and use.open_since is not None:
            raise Stale("the daily allowance is running")

        self._start_saved_grant(context.target, record, context.preferences, daily, int(now.timestamp()),
                                lambda: self._recheck_saved_time_context(context, record),
                                activate_child_extension=(context.request_kind == "kiosk" and
                                                          self._requires_child_extension(context.target.uid)))

    def _start_saved_grant(self, target, record, preferences, daily, issued_at, recheck, *,
                           activate_child_extension, entry=False, check_handoff=None):
        """Start the whole saved grant beyond ``daily``, and its soft-app time with it."""
        def admit():
            recheck()
            if check_handoff is not None:
                check_handoff()
            if self._load_saved_time_record(target) != record:
                raise Stale("grant record changed while preparing the redemption")
            return True

        if not 0 < issued_at <= UINT64_MAX:
            raise BackendFailure("redemption issuance is outside the supported range")
        soft = record.saved.soft_app_seconds
        desired_filter, patterns = self._approval_app_policy(record.uid, preferences, bool(soft), entry=entry)
        source = self._read_live_grant(record.uid)
        if remaining_seconds(source, issued_at):
            raise RecoveryPending("a native grant conflicts with saved time")
        # An interrupted entry rolls back until it has verified the app
        # policy and, for a service-bound entry, confirmed handoff.
        phase = "handoff" if check_handoff is not None else "pending" if entry else None
        intent = RedeemIntent(source, self._activation_tuple(source, issued_at, daily + record.saved.seconds),
                              issued_at + soft if soft else 0, True,
                              activate_child_extension=activate_child_extension,
                              fixed_credit_seconds=record.saved.seconds,
                              restore_source=entry, desktop_entry=phase)
        return self._start_grant(record, intent, preferences, desired_filter, patterns, str(uuid.uuid4()), admit,
                                 check_handoff=check_handoff)

    def _start_grant(self, record, intent, preferences, desired_filter, patterns, correlation_id, admit, *,
                     check_handoff=None):
        attempt = _RedeemAttempt(record, intent, check_handoff=check_handoff)
        try:
            if not self._apply(record.uid, preferences, desired_filter, intent.destination, correlation_id,
                               patterns, admit=admit, activate_child_extension=intent.activate_child_extension,
                               redeem=attempt):
                return False
            if check_handoff is not None:
                self._commit_entry_redemption(attempt, preferences, desired_filter, correlation_id)
                return True
        except (_GrantAccountInvalidated, _GrantRecordSuperseded, _EntryReceiptPending):
            raise
        except BrokerError as error:
            if attempt.record.intent is None:
                raise
            if not attempt.publication_uncertain and not attempt.intent.restore_source:
                self._record_definite_nonpublication(attempt)
            if isinstance(error, RecoveryPending) and attempt.publication_uncertain and not attempt.intent.restore_source:
                raise
            try:
                resolved, committed = self._resolve_redeem_intent(attempt, correlation_id)
            except RecoveryPending as recovery_error:
                if isinstance(error, RollbackFailure):
                    raise error from recovery_error
                raise
            if not committed:
                if check_handoff is not None and isinstance(error, (AccessDenied, _EntryEffectUnavailable)):
                    raise
                failure = attempt.entry_restore_failure
                if failure is not None:
                    failure.retry = (resolved, intent.source)
                elif isinstance(error, _EntryAppFailure):
                    error.retry = (resolved, intent.source)
                    failure = error
                elif (intent.desktop_entry and isinstance(error, (NativeGrantRefused, _UnpublishedGrantExpired)) and
                      not attempt.publication_uncertain and resolved.saved is not None):
                    failure = _EntrySavedGrantNotStarted("saved time could not be started at entry")
                if failure is not None:
                    failure.strict_policy_checked = attempt.entry_closure_attempted and attempt.entry_restore_failure is None
                    if (resolved.saved is not None and not attempt.publication_uncertain and
                            not failure.strict_policy_checked and
                            (not intent.soft_app_end or isinstance(error, _UnpublishedGrantExpired))):
                        failure.close_against = (resolved, intent.source)
                    if failure is attempt.entry_restore_failure:
                        raise failure
                    if failure is not error:
                        raise failure from error
                raise error
        else:
            # Publication is already accounted for by the live tuple and
            # durable intent. A changed policy now blocks handoff, leaving
            # recovery to recheck it without overwriting the external edit.
            if intent.desktop_entry and self._redeem_current(intent):
                try:
                    self._check_redeem_entry(attempt, preferences, desired_filter, intent.destination)
                except _EntryAppFailure as error:
                    # The grant was verified before this app-only read failure.
                    resolved = self._finish_redeem_intent(attempt.record, committed=True,
                                                          entry_app_retry=intent.destination)
                    error.retry = (resolved, intent.destination)
                    error.strict_policy_checked = attempt.entry_closure_attempted
                    record_exception(error)
                    raise
            self._finish_redeem_intent(attempt.record, committed=True)
        return True

    def _commit_entry_redemption(self, attempt, preferences, desired_filter, correlation_id):
        force_close = False
        while True:
            failure, soft_end_applied, validate_commit = self._verify_entry_redemption(
                attempt, preferences, desired_filter, correlation_id, force_close=force_close)
            intent = attempt.intent
            retry = intent.destination if failure is not None else None
            try:
                # The replacement decides admission. Earlier recovery always
                # restores credit from the provisional record.
                self._finish_redeem_intent(attempt.record, committed=True, entry_app_retry=retry,
                                           before_replace=validate_commit)
            except _EntrySoftTimeEnded:
                # Preparing the decision took until the end of soft-app time.
                # Try once more with strict rules and app closure.
                force_close = True
                continue
            if soft_end_applied:
                self._soft_app_ends[attempt.record.uid] = (intent.destination, intent.soft_app_end, True)
            if failure is not None:
                emit_backend_failure(failure, original=failure.__cause__)
                record_exception(failure)
            elif soft_end_applied or not intent.soft_app_end:
                self._entry_checks[attempt.record.uid] = intent.destination, self._entry_retry_session(attempt.record.uid)
            return

    def _verify_entry_redemption(self, attempt, preferences, desired_filter, correlation_id, *, force_close):
        """Check time and the entry attempt while the new grant can still be restored."""
        failure = None
        intent = attempt.intent
        target = self._check_record_account(attempt.record)
        uid = target.uid

        def check_usable():
            now = self._now()
            epoch = int(now.timestamp())
            if not (self._daily_remaining(current_preferences, use, now) or
                    self._usable_extension_seconds(intent.destination, epoch)):
                raise _EntryDailyExhausted("usable time ended during session entry")
            return 0 < intent.soft_app_end <= epoch

        try:
            if not force_close and self._redeem_current(intent):
                self._check_redeem_entry(attempt, preferences, desired_filter, intent.destination)
        except _EntryAppFailure as error:
            failure = error
        use = self._read_daily_use(uid)
        current_preferences = self._redeem_preferences(attempt.record)
        self._require_redeem_live(attempt, intent.destination)
        attempt.check_handoff()
        close_apps = check_usable() or force_close
        soft_end_applied = False
        if close_apps:
            try:
                self._close_apps_at_handoff(attempt, correlation_id)
                failure = None
                soft_end_applied = True
            except _EntryAppFailure as error:
                failure = error
                soft_end_applied = error.closure_completed
            use = self._read_daily_use(uid)
            current_preferences = self._redeem_preferences(attempt.record)

        def validate_commit():
            # The store holds the record revision while validating. The live
            # reads here must not enter the store again.
            self._check_grant_account(self._load_config(), target)
            live = self._read_live_grant(uid)
            if live != intent.destination:
                attempt.external = live
                raise BackendFailure("live grant changed during session entry")
            self._require_native_entry_limits(uid)
            attempt.check_handoff()
            if check_usable() and not close_apps:
                raise _EntrySoftTimeEnded("soft-app time ended during session entry")

        return failure, soft_end_applied, validate_commit

    def _load_saved_time_record(self, target: UserAccount) -> GrantRecord:
        if self._grant_store is None:
            raise BackendFailure("saved-time store is unavailable")
        try:
            record = self._grant_store.load(target.uid, target.username)
        except GrantAccountError as error:
            if error.record is not None:
                self._fence_grant(error.record)
            raise Stale("saved time belonged to a previous account") from error
        except GrantStoreError as error:
            raise BackendFailure("saved-time record is unavailable") from error
        if self._grant_is_fenced(record, discard_stale=True):
            raise Stale("saved time belonged to a previous account")
        return record

    def _grant_is_fenced(self, record: GrantRecord, *, discard_stale: bool = False) -> bool:
        with self._grant_fence_lock:
            revisions = self._grant_fences.get(record.uid)
            if revisions is None:
                return False
            first, last = revisions
            if discard_stale and last < record.revision:
                del self._grant_fences[record.uid]
            return first <= record.revision <= last

    def _fence_grant(self, record: GrantRecord, *, through_revision: int | None = None) -> None:
        if record.revision:
            with self._grant_fence_lock:
                last = through_revision if through_revision is not None else record.revision
                self._fence_grant_revisions_locked(record.uid, record.revision, last)

    def _fence_grant_revisions_locked(self, uid: int, first: int, last: int) -> None:
        current = self._grant_fences.get(uid)
        if current is None or first > current[1]:
            self._grant_fences[uid] = (first, last)
        elif last >= current[0]:
            self._grant_fences[uid] = (min(first, current[0]), max(last, current[1]))

    def _note_grant_publication(self, previous: GrantRecord, revision: int, *, uncertain: bool = False) -> bool:
        """Advance observations of state carried by this write and check its fence."""
        with self._grant_fence_lock:
            self._grant_publications += 1
            for observation in self._grant_observations.get(previous.uid, ()):
                if not observation.first_revision <= previous.revision <= observation.last_revision:
                    continue
                if observation.first_revision < previous.revision and not previous.has_state:
                    # An ambiguous predecessor cannot attach to a later
                    # approval through an empty, independently cleared row.
                    observation.last_revision = previous.revision - 1
                elif uncertain:
                    observation.last_revision = max(observation.last_revision, revision)
                else:
                    observation.first_revision = observation.last_revision = revision
            fence = self._grant_fences.get(previous.uid)
            return fence is not None and fence[0] <= revision and previous.revision <= fence[1]

    def _write_grant_record(self, previous: GrantRecord, replacement: GrantRecord, *,
                            before_replace: Callable[[], None] | None = None,
                            acknowledge_replacement: bool = False,
                            preserve_entry_app_retry: bool = False) -> GrantRecord:
        """Carry forward a generation only if it survived concurrent identity observation."""
        if self._grant_is_fenced(previous):
            self._reject_invalid_grant(previous)
        try:
            options = {"before_replace": before_replace} if before_replace is not None else {}
            if acknowledge_replacement:
                options["acknowledge_replacement"] = True
            if preserve_entry_app_retry:
                options["preserve_entry_app_retry"] = True
            written = self._grant_store.write(replacement, **options)
        except GrantStoreError as error:
            successor = replace(replacement, revision=previous.revision + 1)
            if not preserve_entry_app_retry and successor.entry_app_retry == previous.entry_app_retry:
                successor = successor.without_entry_app_retry()
            if self._note_grant_publication(previous, successor.revision, uncertain=True):
                # An unsuccessful directory sync can leave our successor
                # visible. Block both possible revisions until we can read it.
                self._fence_grant(previous, through_revision=successor.revision)
                try:
                    observed = self._grant_store.load_record(previous.uid)
                except GrantStoreError:
                    raise _GrantAccountInvalidated("saved-time account changed") from error
                if observed in (previous, successor):
                    self._reject_invalid_grant(observed)
                raise _GrantAccountInvalidated("saved-time account changed") from error
            raise
        if self._note_grant_publication(previous, written.revision):
            self._reject_invalid_grant(written)
        self._entry_receipts.pop(written.uid, None)
        self._entry_retry_invalidations.pop(written.uid, None)
        self._entry_checks.pop(written.uid, None)
        end = self._tracked_soft_app_end(written)
        entry_deadline_changed = (written.entry_time_restore is not None and written.deadline is not None and
                                  (previous.entry_time_restore is None or written.deadline != previous.deadline))
        if entry_deadline_changed or end is not None and end != self._tracked_soft_app_end(previous):
            try:
                self._on_soft_app_end()
            except Exception as error:
                if not acknowledge_replacement:
                    raise
                record_exception(error)
        return written

    def _set_entry_app_retry(self, record: GrantRecord, live: GrantTuple | None, *,
                             session: SessionState | None = None, policy: EntryAppPolicy | None = None) -> GrantRecord:
        same_retry = live is not None and live == record.entry_app_retry
        if live is None:
            replacement = record.without_entry_app_retry()
        else:
            previous = record.entry_app_retry_session if same_retry and session is None else None
            identity = previous or self._entry_retry_session(record.uid, session)
            retry_policy = policy or (record.entry_app_retry_policy if same_retry else "strict")
            replacement = replace(record, entry_app_retry=live, entry_app_retry_session=identity,
                                  entry_app_retry_policy=retry_policy, entry_app_retry_awaiting_desktop=identity is None)
        if replacement == record:
            return record
        self._check_current_grant_record(record)
        if live is not None and self._read_live_grant(record.uid) != live:
            return record  # The retry cannot attach to a replacement timer.
        try:
            return self._write_grant_record(record, replacement, preserve_entry_app_retry=same_retry)
        except GrantStoreError as error:
            raise RecoveryPending("session app retry could not be stored") from error

    def _entry_retry_session(self, uid: int, session: SessionState | None = None) -> tuple[str, int] | None:
        if session is None and self._sessions is not None:
            try:
                desktops = [desktop for desktop in self._sessions.for_user(
                    uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS) if _live_desktop_pairing(desktop) is not None]
            except Exception as error:
                record_exception(error)
            else:
                # Before a fresh desktop opens there may be no session to bind.
                active = next((desktop for desktop in desktops if desktop.active), None)
                session = active or (desktops[0] if len(desktops) == 1 else None)
        if session is None or not session.started_monotonic:
            return None
        return session.session_id, session.started_monotonic

    def _discard_replaced_entry_retry(self, record: GrantRecord, live: GrantTuple) -> GrantRecord:
        invalidated = self._entry_retry_invalidations.get(record.uid) == record
        if record.entry_app_retry is not None and (invalidated or record.entry_app_retry != live):
            self._entry_retry_invalidations[record.uid] = record
            return self._set_entry_app_retry(record, None)
        # A different record can be a visible successor of the failed write
        # or an independent replacement. Neither inherits the invalidation.
        self._entry_retry_invalidations.pop(record.uid, None)
        return record

    def _read_grant_record_for_status(
            self, config: Configuration, target_uid: int, *, schedule_recovery: Callable[[int], None],
            expected_revision: int | None = None, transaction_locked: bool = False,
    ) -> tuple[UserAccount, GrantRecord]:
        """Read and validate a status record after caller authorization."""
        if not transaction_locked and self._request_lock.locked():
            raise self._time_status_lock_busy()
        if type(target_uid) is not int or not 0 <= target_uid <= UINT32_MAX:
            raise InvalidRequest("target UID is invalid")
        if self._grant_store is None:
            raise BackendFailure("saved-time store is unavailable")
        # Pair the disk snapshot with registration without making a writer
        # hold the observation lock across disk I/O.
        with self._grant_fence_lock:
            publications = self._grant_publications
        try:
            stored_record = self._grant_store.load_record(target_uid)
        except GrantStoreError as error:
            raise BackendFailure("saved-time record is unavailable") from error
        observation = None
        with self._grant_fence_lock:
            revision = stored_record.revision if stored_record is not None else 0
            if publications != self._grant_publications:
                raise Busy("another request is already in progress", reason="grant-publication")
            if expected_revision is not None and revision != expected_revision:
                raise Busy("another request is already in progress", reason="grant-record-changed")
            if stored_record is not None:
                observation = _GrantObservation(stored_record.revision, stored_record.revision)
                self._grant_observations.setdefault(target_uid, set()).add(observation)

        def invalidate():
            if observation is None:
                return
            with self._grant_fence_lock:
                self._fence_grant_revisions_locked(
                    target_uid, observation.first_revision, observation.last_revision,
                )
            LOG.info("core.grant-status-recovery", reason="account-invalidation")
            schedule_recovery(target_uid)

        try:
            target = self._target(
                config, target_uid, on_invalid=invalidate, unavailable_is_backend_failure=True,
            )
            record = stored_record or GrantRecord(target_uid, target.username)
            if record.username != target.username or self._grant_is_fenced(record):
                invalidate()
                raise RecoveryPending("a previous account's saved time is awaiting invalidation")
            if not transaction_locked and self._request_lock.locked():
                raise self._time_status_lock_busy()
            if record.intent is not None:
                reason = "pause-intent" if isinstance(record.intent, PauseIntent) else "redemption-intent"
            elif record.bridge_repair is not None:
                reason = "time-settings-repair"
            elif record.daily_credit_edit is not None:
                reason = "daily-credit-edit"
            else:
                return target, record
            LOG.info("core.grant-status-recovery", reason=reason)
            schedule_recovery(target_uid)
            raise RecoveryPending("a saved-time transfer is awaiting recovery")
        finally:
            if observation is not None:
                with self._grant_fence_lock:
                    observations = self._grant_observations[target_uid]
                    observations.remove(observation)
                    if not observations:
                        del self._grant_observations[target_uid]

    def _grant_mutation_target(self, config: Configuration, target_uid: int) -> UserAccount:
        return self._target(config, target_uid, on_invalid=lambda: self._invalidate_grant(target_uid))

    def _invalidate_grant(self, uid: int, *, expected: GrantRecord | None = None) -> None:
        if self._grant_store is None:
            return
        try:
            record = self._grant_store.load_record(uid)
        except GrantStoreError as error:
            raise BackendFailure("saved-time record could not be cleared") from error
        if (record is not None and (expected is None or record == expected) and
                (record.has_state or self._grant_is_fenced(record))):
            self._fence_grant(record)
            self._clear_saved_time(uid, record.username)

    def _reject_invalid_grant(self, record: GrantRecord) -> None:
        self._fence_grant(record)
        try:
            self._invalidate_grant(record.uid, expected=record)
        except BackendFailure as error:
            raise _GrantAccountInvalidated("saved-time account changed") from error
        raise _GrantAccountInvalidated("saved-time account changed")

    def _recover_grant_record_locked(
            self, target: UserAccount, *, revision: int | None = None, requires_child_extension: bool | None = None,
    ) -> GrantRecord | None:
        if self._grant_store is None and revision is None:
            return None
        try:
            record = self._load_saved_time_record(target)
        except Stale:
            record = self._clear_saved_time(target.uid, target.username)
            self._check_grant_account(self._load_config(), target)
            changed = True
        else:
            receipt = self._entry_receipts.get(target.uid)
            if receipt is not None and receipt != record:
                self._entry_receipts.pop(target.uid, None)
            if revision is not None and record.revision != revision:
                raise Stale("grant record changed since it was read")
            changed = any((record.intent, record.bridge_repair, record.daily_credit_edit))
            if record.bridge_repair is not None:
                record = self._repair_grant_bridge(record)
            if isinstance(record.intent, PauseIntent):
                self._active_pause = _ActivePause(target.uid)
                with self._accounts.bind_grant_mutations(record.uid, record.username):
                    record = self._recover_pause_intent(record)
            elif isinstance(record.intent, RedeemIntent):
                record = self._recover_redeem_intent(record, requires_child_extension=requires_child_extension)
            if record.daily_credit_edit is not None:
                record = self._settle_daily_credit_edit(record)
            record = self._reconcile_grant_locked(target, record)
        if revision is not None and (changed or record.revision != revision):
            raise Stale("grant record changed since it was read")
        return record

    def _reconcile_grant_locked(self, target: UserAccount, record: GrantRecord) -> GrantRecord:
        live = self._read_live_grant(target.uid)
        record = self._discard_replaced_entry_retry(record, live)
        now = self._now()
        evaluated = int(now.timestamp())
        remaining = remaining_seconds(live, evaluated) if live[1] else 0
        mode = running_mode(record, live, remaining)
        reason = self._grant_reconciliation_reason(record, live, remaining, mode)
        state = record.entry_time_restore
        timer = self._entry_timer_state(live)
        reconcile_bridge = (state is not None and timer != "inactive" and
                            (timer == "future" or self._entry_mode_waits_for_timer(record)) and
                            self._load_request_preferences(record.uid)["parent_control_enabled"])
        if reason is None and not reconcile_bridge:
            return record
        try:
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                self._check_record_account(record)
                if reconcile_bridge:
                    record = self._restore_owned_time_settings(record, state, timer=timer,
                                                               update=self._write_deferred_entry_time_state)
                if reason is None:
                    return record
                if mode == "none" and remaining == 0:
                    return self._retire_grant_tracking(record)
                if reason == "untracked-deadline":
                    if self._read_live_grant(record.uid) != live:
                        raise RecoveryPending("the native grant changed during recovery")
                    return self._write_grant_record(record, replace(record, fixed=None, deadline=live,
                                                                   deadline_soft_app_end=0))
                if record.saved is not None:
                    if record.legacy_saved and mode != "none":
                        if mode == "deadline":
                            raise RecoveryPending("a previous deadline is still running")
                        preferences = self._load_request_preferences(record.uid)
                        context = SavedTimeContext(record.uid, "", "recovery", target, preferences, None)
                        # The merged grant keeps the soft-app time left, running and saved.
                        return self._transfer_pause_locked(context, record, lock=True, source=live,
                                                           added=record.saved.seconds,
                                                           added_soft=record.saved.soft_app_seconds)
                    # A new native timer cannot run alongside a paused product grant.
                    if self._read_live_grant(record.uid) != live:
                        raise RecoveryPending("the native grant changed during recovery")
                    self._check_current_grant_record(record)
                    self._write_extension(record.uid, (0, 0))
                    if record.legacy_saved:
                        return self._write_grant_record(record, replace(record, legacy_saved=False))
                    return record
                preferences = self._load_request_preferences(record.uid)
                use = self._read_daily_use(record.uid)
                now = self._now()
                credit = self._running_credit(record, mode, self._daily_remaining(preferences, use, now),
                                              remaining_seconds(live, int(now.timestamp())))
                if self._read_live_grant(record.uid) != live:
                    raise RecoveryPending("the native grant changed during recovery")
                return self._write_grant_record(record, replace(record, fixed=replace(record.fixed,
                                                                                      credit_seconds=credit)))
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        except (RecoveryPending, _GrantAccountInvalidated):
            raise
        except (BrokerError, GrantStoreError) as error:
            raise RecoveryPending("approved time could not be reconciled") from error

    @staticmethod
    def _without_expired_timer(record: GrantRecord) -> GrantRecord:
        fixed = record.fixed if record.fixed is not None and record.fixed.ended_by_pause else None
        if record.entry_app_retry_session is None and not record.entry_app_retry_awaiting_desktop:
            record = record.without_entry_app_retry()
        return replace(record, fixed=fixed, deadline=None, deadline_soft_app_end=0, legacy_saved=False,
                       entry_time_restore=None)

    def _retire_grant_tracking(self, record: GrantRecord) -> GrantRecord:
        state = record.entry_time_restore
        if state is None or not self._load_request_preferences(record.uid)["parent_control_enabled"]:
            settled = self._without_expired_timer(record)
            return self._write_grant_record(record, settled, preserve_entry_app_retry=settled.entry_app_retry is not None)
        uid = record.uid

        def require_inactive_timer():
            if self._entry_timer_unexpired(self._read_live_grant(uid)):
                raise RecoveryPending("the native timer changed while restoring session settings")

        require_inactive_timer()
        record = self._restore_owned_time_settings(record, state, timer="inactive",
                                                   update=self._write_deferred_entry_time_state,
                                                   before_cap=require_inactive_timer)
        settled = self._without_expired_timer(record)
        return self._write_grant_record(record, settled,
                                        before_replace=require_inactive_timer,
                                        preserve_entry_app_retry=settled.entry_app_retry is not None)

    def _write_deferred_entry_time_state(self, record: GrantRecord, state: RedeemTimeState) -> GrantRecord:
        return self._write_grant_record(record, replace(record, entry_time_restore=state),
                                        preserve_entry_app_retry=(record.entry_app_retry_session is not None or
                                                                  record.entry_app_retry_awaiting_desktop))

    def recover_grant(self, target_uid: int, *, at_startup: bool = False) -> GrantRecord | None:
        """Attempt one freshly read record and return the result if recovery could run."""
        if self._grant_store is None or not self._acquire_request_lock("grant-recovery"):
            return
        try:
            record = self._grant_store.load_record(target_uid) if at_startup else None
            if at_startup and (record is None or not record.has_state):
                return
            if at_startup and (end := self._tracked_soft_app_end(record)) is not None:
                # Recovery can retire an expired grant with its end. The pass applies it still.
                self._soft_app_ends[target_uid] = (*end, False)
            config = self._load_config()
            if record is None:
                target = self._grant_mutation_target(config, target_uid)
            else:
                target = self._target(config, target_uid, on_invalid=lambda: self._reject_invalid_grant(record))
                if target.username != record.username:
                    self._fence_grant(record)
            return self._recover_grant_record_locked(target)
        except Exception as error:
            record_exception(error)
        finally:
            self._release_request_lock()

    def recover_grants_at_startup(self) -> None:
        if self._grant_store is None:
            return
        try:
            uids = self._grant_store.record_uids()
        except GrantStoreError as error:
            record_exception(error)
            return
        self._recovering_startup = True
        try:
            for uid in uids:
                self.recover_grant(uid, at_startup=True)
        finally:
            self._recovering_startup = False

    def _clear_saved_time(self, uid: int, username: str) -> GrantRecord:
        try:
            record = self._grant_store.clear(uid, username)
        except GrantStoreError as error:
            raise BackendFailure("saved-time record could not be cleared") from error
        self._entry_receipts.pop(uid, None)
        self._entry_retry_invalidations.pop(uid, None)
        with self._grant_fence_lock:
            self._grant_publications += 1
            for observation in self._grant_observations.get(uid, ()):
                if observation.first_revision < record.revision <= observation.last_revision:
                    observation.last_revision = record.revision - 1
            revisions = self._grant_fences.get(uid)
            if revisions is not None and revisions[1] <= record.revision:
                del self._grant_fences[uid]
        return record

    def _withdraw_saved_time(self, config: Configuration, target: UserAccount) -> bool:
        """Withdraw saved time, returning whether native time settings still need repair."""
        if self._grant_store is None:
            return False
        try:
            record = self._grant_store.load_record(target.uid)
        except GrantStoreError as error:
            raise BackendFailure("saved-time record is unavailable") from error
        if record is not None and record.username != target.username:
            self._fence_grant(record)
        elif record is not None and not self._grant_is_fenced(record):
            if record.daily_credit_edit is not None:
                record = self._settle_daily_credit_edit(record, withdrawing=True)
            if record.bridge_repair is not None:
                record = self._repair_grant_bridge(record)
                self._check_grant_account(config, target)
                return record.entry_time_restore is not None
            restore = record.entry_time_restore
            if restore is not None and not self._load_request_preferences(target.uid)["parent_control_enabled"]:
                restore = None
            bridge = None
            if isinstance(record.intent, RedeemIntent) and record.intent.time_state is not None:
                bridge = BridgeRepair(record.intent.destination, record.intent.time_state)
            if bridge is not None or restore is not None:
                self._check_record_account(record, config=config)
                try:
                    withdrawn = self._write_grant_record(record, GrantRecord(
                        record.uid, record.username, record.revision, bridge_repair=bridge, entry_time_restore=restore,
                    ))
                except GrantStoreError as error:
                    raise RecoveryPending("saved-time withdrawal durability is uncertain") from error
                if bridge is not None:
                    withdrawn = self._repair_grant_bridge(withdrawn, durable=True)
                self._check_grant_account(config, target)
                return withdrawn.entry_time_restore is not None
        self._clear_saved_time(target.uid, target.username)
        self._check_grant_account(config, target)
        return False

    def _repair_grant_bridge(self, record: GrantRecord, *, durable: bool = False) -> GrantRecord:
        with _report_grant_recovery("time-settings"):
            result = self._restore_grant_bridge(record, durable=durable)
        log_saved_time("grant.recovery", stage="time-settings", outcome="restored")
        return result

    def _restore_grant_bridge(self, record: GrantRecord, *, durable: bool) -> GrantRecord:
        try:
            if not durable:
                self._grant_store.confirm_durable(record)
            self._check_record_account(record)
            preferences = self._load_request_preferences(record.uid)
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                bridge = record.bridge_repair
                state = bridge.time_state
                if bridge.destination == (0, 0):
                    if preferences["parent_control_enabled"]:
                        timer = "inactive" if state.limit_type else self._entry_timer_state(self._read_live_grant(record.uid))

                        def verify_activity():
                            if self._entry_timer_state(self._read_live_grant(record.uid)) != timer:
                                raise RecoveryPending("the native timer changed while recovering withdrawal")

                        record = self._restore_owned_time_settings(
                            record, state, timer=timer, update=self._write_bridge_time_state,
                            live_daily_limit=bridge.live_daily_limit,
                        )
                        state = record.bridge_repair.time_state
                        restored = replace(record, bridge_repair=None,
                                           entry_time_restore=self._deferred_entry_time_restore(state, timer))
                        return self._write_grant_record(
                            record, restored, before_replace=verify_activity if not state.limit_type else None,
                        )
                elif state.owned is not None:
                    try:
                        live = self._read_live_grant(record.uid)
                    except BackendFailure:
                        self._restore_owned_time_settings(record, state, timer="unknown",
                                                          update=self._write_bridge_time_state)
                        raise
                    timer = self._entry_timer_state(live)
                    record = self._restore_owned_time_settings(
                        record, state, timer=timer, update=self._write_bridge_time_state,
                    )
                    state = record.bridge_repair.time_state
                    deferred = self._deferred_entry_time_restore(state, timer)

                    def verify_activity():
                        observed = self._read_live_grant(record.uid)
                        if observed != live or self._entry_timer_state(observed) != timer:
                            raise RecoveryPending("the native timer changed while recovering withdrawal")

                    return self._write_grant_record(record, replace(
                        record, bridge_repair=None, entry_time_restore=deferred or record.entry_time_restore,
                    ), before_replace=verify_activity)
                else:
                    self._reconcile_redeem_time_state(record, preferences, destination=None, bridge_only=True)
            return self._write_grant_record(record, replace(record, bridge_repair=None))
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        except _GrantAccountInvalidated:
            raise
        except Exception as error:
            raise RecoveryPending("redemption time settings could not be restored") from error

    def _read_live_grant(self, uid: int, *, deadline: float | None = None) -> GrantTuple:
        bounds = {} if deadline is None else {"deadline": deadline}
        try:
            if deadline is not None and self._monotonic() >= deadline:
                raise TimeoutError("extension read window elapsed")
            issued, duration = self._accounts.get_extension(uid, **bounds)
            if deadline is not None and self._monotonic() >= deadline:
                raise TimeoutError("extension read window elapsed")
        except GrantAccountChanged:
            raise
        except Exception as error:
            raise BackendFailure("remaining-time grant is unavailable") from error
        if (type(issued) is not int or not 0 <= issued <= UINT64_MAX or
                type(duration) is not int or not 0 <= duration <= UINT32_MAX):
            raise BackendFailure("remaining-time grant is invalid")
        return issued, duration

    def _pause_grant_locked(self, context: SavedTimeContext, record: GrantRecord, *, lock: bool) -> GrantRecord:
        outcome, seconds = "failed", 0
        try:
            result = self._transfer_pause_locked(context, record, lock=lock)
        except _NoPausableTime:
            outcome = "not-pausable"
            raise
        except RecoveryPending:
            outcome = "pending"
            raise
        else:
            outcome = "committed"
            seconds = result.saved.seconds - (record.saved.seconds if record.saved else 0)
            return result
        finally:
            log_saved_time("grant.pause", surface=context.request_kind,
                           outcome=outcome, transferred_seconds=seconds)

    def _save_approved_grant(self, context, record, source, added, allow_soft):
        """Add approved seconds to the saved grant. The timer is stopped, so nothing running merges.

        Saved soft-app time stays, and the approved seconds add to it only
        with soft apps allowed.
        """
        added_soft = added if allow_soft else 0
        remaining = remaining_seconds(source, int(self._now().timestamp()))
        if running_mode(record, source, remaining) != "none":
            # A fixed grant that adds nothing still has a future end time to
            # clear. Its soft-app time left is saved, as a pause saves it.
            return self._transfer_pause_locked(context, record, lock=False, source=source, added=added,
                                               added_soft=added_soft)
        saved = record.saved or SavedBalance(0)
        return self._store_saved_grant(record, SavedBalance(
            merged_saved_seconds(saved.seconds, added), saved.soft_app_seconds + added_soft))

    def _store_saved_grant(self, record, balance):
        try:
            return self._write_grant_record(record, replace(record, saved=balance, deadline=None,
                                                           deadline_soft_app_end=0, legacy_saved=False))
        except GrantStoreError as error:
            raise RecoveryPending("saved grant durability is uncertain") from error

    def _transfer_pause_locked(self, context: SavedTimeContext, record: GrantRecord, *, lock: bool,
                               source: GrantTuple | None = None, added: int = 0,
                               added_soft: int = 0) -> GrantRecord:
        """Move fixed credit and any added seconds at one verified cutover.

        The saved grant keeps the soft-app time left at the cutover plus
        ``added_soft``, never more than its seconds.
        """
        uid = context.target.uid
        if source is None:
            source = self._read_live_grant(uid)
        remaining = remaining_seconds(source, int(self._now().timestamp()))
        mode = running_mode(record, source, remaining)
        if mode != "fixed":
            raise _NoPausableTime("there is no running grant to pause")

        self._active_pause = _ActivePause(uid)
        self._recheck_saved_time_context(context, record)
        anchor = None
        if lock:
            anchor = self._lock_child_desktops(context)
            context = replace(context, desktops_locked=True)
        use = self._read_daily_use(uid)
        anchor_at, anchor_monotonic = anchor or (self._now(), self._monotonic())
        if self._load_saved_time_record(context.target) != record or self._read_live_grant(uid) != source:
            raise Stale("grant changed while capturing completed usage")
        self._recheck_saved_time_context(context, record)

        # Charge work after the anchor to one margin on both clocks. Until the
        # cutover an open stretch spends the daily allowance first.
        anchor_timestamp = anchor_at.timestamp()
        boundary = int(anchor_timestamp) + TRANSFER_MARGIN_SECONDS
        transfer_deadline = anchor_monotonic + (boundary - anchor_timestamp)
        cutover_daily = self._daily_remaining(context.preferences, use,
                                              datetime.fromtimestamp(boundary, anchor_at.tzinfo))
        prior = self._running_credit(record, mode, cutover_daily,
                                     remaining_seconds(source, boundary))
        if not (prior or added):
            raise _NoPausableTime("no approved time beyond the daily allowance remains to save")
        try:
            seconds = merged_saved_seconds(prior, added)
        except ValueError as error:
            raise InvalidRequest("pause would exceed the approved-time limit") from error
        # Saved soft-app time never exceeds the saved grant.
        soft = max(0, record.fixed.soft_app_end - boundary) + added_soft
        balance = SavedBalance(seconds, min(seconds, soft))
        if sum(source) <= boundary:
            self._wait_for_pause_boundary(sum(source), None)
            self._recheck_saved_time_context(context, record)
            if self._read_live_grant(uid) != source:
                raise Stale("grant changed before it expired")
            return self._store_saved_grant(record, balance)

        shortened = (source[0], boundary - source[0])
        if shortened[1] <= 0:
            raise BackendFailure("grant was issued after the pause boundary")
        intent = PauseIntent(source, shortened, balance)
        if self._extension_window_elapsed(transfer_deadline, boundary):
            raise BackendFailure("completed usage is too old for the pause transfer", expected=True)
        try:
            pending = self._write_grant_record(record, replace(record, intent=intent))
        except GrantStoreError as error:
            try:
                observed = self._grant_store.load(uid, context.target.username)
            except GrantStoreError:
                raise RecoveryPending("pause intent durability is uncertain") from error
            if observed == record:
                raise BackendFailure("pause intent could not be stored") from error
            raise RecoveryPending("pause intent durability is uncertain") from error

        try:
            if self._extension_window_elapsed(transfer_deadline, boundary):
                raise TimeoutError("extension write window elapsed")
            # AccountsService has no conditional Set. Recheck after syncing.
            live = self._read_live_grant(uid, deadline=transfer_deadline)
            if live == source:
                self._check_record_account(pending)
                self._write_extension(uid, shortened, deadline=transfer_deadline, wall_deadline=boundary)
                live = shortened
        except GrantAccountChanged:
            self._reject_invalid_grant(pending)
        except _GrantAccountInvalidated:
            raise
        except Exception as error:
            record_exception(error)
            resolved = self._recover_pause_intent(pending, transfer_deadline=transfer_deadline)
            if resolved.fixed is None or resolved.fixed.grant != shortened or not resolved.fixed.ended_by_pause:
                raise BackendFailure("the shortened grant could not be verified") from error
        else:
            if live == shortened:
                self._wait_for_pause_boundary(boundary, transfer_deadline)
                live = self._read_live_grant(uid)
            resolved = self._finish_pause_intent(pending, live)
            if live != shortened:
                raise BackendFailure("the running grant changed before it could be shortened")
        return resolved

    def _wait_for_pause_boundary(self, boundary: int, transfer_deadline: float | None) -> None:
        wall_delay = boundary - self._now().timestamp()
        delay = wall_delay
        if transfer_deadline is not None:
            delay = max(delay, transfer_deadline - self._monotonic())
        if delay > TRANSFER_MARGIN_SECONDS:
            raise RecoveryPending("pause boundary is outside the recovery wait window")
        if delay > 0:
            self._sleep(delay)
        if (self._now().timestamp() < boundary or
                (transfer_deadline is not None and self._monotonic() < transfer_deadline)):
            raise RecoveryPending("pause boundary has not passed")

    def _recover_pause_intent(self, record: GrantRecord, *,
                              transfer_deadline: float | None = None) -> GrantRecord:
        """Resolve a durable pause intent under the transaction lock."""
        with _report_grant_recovery("pause"):
            return self._resolve_pause_intent(record, transfer_deadline=transfer_deadline)

    def _resolve_pause_intent(self, record: GrantRecord, *, transfer_deadline: float | None) -> GrantRecord:
        intent = record.intent
        assert isinstance(intent, PauseIntent)
        boundary = sum(intent.destination)
        try:
            if transfer_deadline is not None:
                self._wait_for_pause_boundary(boundary, transfer_deadline)
            for attempt in range(2):
                # A read begun before B is never evidence that the write
                # failed, even when its reply arrives after B.
                read_started = self._now().timestamp()
                deadline = self._monotonic() + TRANSFER_MARGIN_SECONDS
                live = self._read_live_grant(record.uid, deadline=deadline)
                if live == intent.destination and self._now().timestamp() < boundary:
                    self._wait_for_pause_boundary(boundary, None)
                    continue
                if live != intent.source or (
                        read_started >= boundary and self._now().timestamp() >= boundary):
                    break
                if attempt or transfer_deadline is not None:
                    raise RecoveryPending("pause boundary has not passed")
                self._wait_for_pause_boundary(boundary, None)
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        except BackendFailure as error:
            raise RecoveryPending("pause outcome could not be verified") from error
        result = self._finish_pause_intent(record, live)
        outcome = "committed" if live == intent.destination else (
            "source-retained" if live == intent.source else "superseded")
        log_saved_time("grant.recovery", stage="pause", outcome=outcome)
        return result

    def _finish_pause_intent(self, record: GrantRecord, live: GrantTuple) -> GrantRecord:
        intent = record.intent
        result = replace(record, intent=None)
        if live == intent.destination:
            if self._now().timestamp() < sum(live):
                raise RecoveryPending("pause boundary has not passed")
            result = replace(result, saved=intent.saved, legacy_saved=False, deadline=None,
                             deadline_soft_app_end=0,
                             fixed=FixedGrant(live, ended_by_pause=True, credit_seconds=0) if live[1] else None)
        try:
            self._check_record_account(record)
            if self._has_snap_policy and live != intent.source:
                self._sync_snap_policy(record.uid, self._load_request_preferences(record.uid), required=False)
            return self._write_grant_record(record, result)
        except _GrantAccountInvalidated:
            raise
        except (BrokerError, GrantStoreError) as error:
            # A visible replacement is insufficient to confirm durability.
            # Either version can safely be read or recovered on the next call.
            raise RecoveryPending("pause result durability is uncertain") from error

    def _lock_child_desktops(self, context: SavedTimeContext, *,
                             operation: str = "pause",
                             select_session: Callable[[SessionState], bool] = lambda _session: True,
                             ) -> tuple[datetime, float] | None:
        """Lock the child's local desktops and return when the caller's own lock was requested."""
        others = tuple(session for session in self._unlocked_child_desktops(context) if select_session(session))
        if context.request_kind == "recovery" and others:
            raise RecoveryPending("the child desktop must be locked before merging old grants")
        own = context.session if context.request_kind == "child" else None
        if own is not None and own.kind not in GRAPHICAL_SESSION_TYPES:
            raise AccessDenied("pausing requires the child's local graphical session")
        own_locked_at = None
        for session in (*others, *((own,) if own is not None else ())):
            deadline = self._monotonic() + SESSION_LOCK_TIMEOUT_SECONDS
            requested_at = self._now(), self._monotonic()
            self._lock_desktop(session, deadline, operation=operation, surface=context.request_kind)
            if session is own:
                # The child can unlock while the transfer is still running.
                own_locked_at = requested_at
        return own_locked_at

    def _lock_desktop(self, session: SessionState, deadline: float, *, operation: str, surface: str,
                      verify_expiry: bool = False) -> SessionState | None:
        outcome = "request-failed"
        try:
            if verify_expiry:
                current = self._read_lock_session(session, deadline)
                if not current.active or _live_desktop_pairing(current) is None:
                    outcome = "superseded"
                    return None
                if current.locked:
                    outcome = "locked"
                    return current
            repeat_at = None
            while True:
                # Logind hands a request to the running lock screen only. A
                # compositor that is restarting never hears it, so ask again.
                if repeat_at is None or self._monotonic() >= repeat_at:
                    try:
                        self._sessions.lock(session.session_id, timeout_seconds=self._lock_time_remaining(deadline))
                    except Exception as error:
                        raise BackendFailure("could not lock desktop session") from error
                    outcome = "lock-unconfirmed"
                    repeat_at = self._monotonic() + SESSION_LOCK_REPEAT_SECONDS
                if (current := self._read_lock_session(session, deadline)).locked:
                    break
                self._sleep(min(SESSION_LOCK_POLL_SECONDS, self._lock_time_remaining(deadline)))
            if verify_expiry and _live_desktop_pairing(current) is None:
                raise BackendFailure("desktop pairing changed during locking")
            outcome = "locked"
            return current
        finally:
            log_saved_time("grant.lock", operation=operation, surface=surface, outcome=outcome)

    def _require_no_unlocked_child_desktops(self, context: SavedTimeContext) -> None:
        if self._unlocked_child_desktops(context):
            raise BackendFailure("child desktop is unlocked after usage capture")

    def _unlocked_child_desktops(self, context: SavedTimeContext) -> tuple[SessionState, ...]:
        uid = context.target.uid
        try:
            sessions = self._sessions.for_user(uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
        except Exception as error:
            raise BackendFailure("child sessions are unavailable") from error
        if any(session.uid != uid for session in sessions):
            raise BackendFailure("child session owner changed during request")
        own_session = context.session if context.request_kind == "child" else None
        unlocked = tuple(session for session in sessions
                         if not session.remote and session.kind in GRAPHICAL_SESSION_TYPES
                         and session.state != "closing" and not session.locked
                         and (own_session is None or not _same_session(session, own_session)))
        if context.request_kind == "kiosk" and any(session.active for session in unlocked):
            raise DesktopInUse("child desktop is active and unlocked")
        return unlocked

    def _lock_time_remaining(self, deadline: float) -> float:
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            raise BackendFailure("desktop lock or completed usage timed out")
        return remaining

    def _read_lock_session(self, session: SessionState, deadline: float) -> SessionState:
        timeout = self._lock_time_remaining(deadline)
        try:
            current = self._sessions.get(session.path, timeout_seconds=timeout)
        except Exception as error:
            raise BackendFailure("desktop session is unavailable") from error
        self._lock_time_remaining(deadline)
        if (not _same_session(current, session) or current.remote or current.state == "closing" or
                current.kind != session.kind):
            raise BackendFailure("desktop session changed during locking")
        return current

    @staticmethod
    def _eligible(config: Configuration, user: UserAccount) -> bool:
        return (
            MIN_MANAGED_UID <= user.uid <= UINT32_MAX and
            user.uid != config.kiosk_uid and
            user.is_local and not user.is_system and not user.is_admin
        )

    def _is_admin(self, caller_uid: int, *, unavailable_is_backend_failure: bool = False) -> bool:
        if caller_uid == 0:
            return True
        try:
            user = self._accounts.get_user(caller_uid)
            return user.is_admin and user.is_local
        except AccountMissing:
            return False
        except Exception as error:
            if unavailable_is_backend_failure:
                raise BackendFailure("caller account is unavailable") from error
            return False

    def _can_manage_or_kiosk(self, config: Configuration, caller_uid: int) -> bool:
        return caller_uid == config.kiosk_uid or self._is_admin(caller_uid)

    def list_managed_users(self, caller_uid: int) -> tuple[UserAccount, ...]:
        config = self._load_config()
        if not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller is not an administrator or request station")
        users = (user for user in self._accounts.list_users() if self._eligible(config, user))
        return tuple(sorted(users, key=lambda user: (user.label.casefold(), user.uid)))

    def list_kiosk_users(self, caller_uid: int) -> tuple[UserAccount, ...]:
        """Read-only child discovery, including while upgrade policy is gated."""
        self._check_caller(self._load_config(), caller_uid)
        return self.list_managed_users(caller_uid)

    def clear_live_session_runtime_caps(self) -> tuple[int, ...]:
        """Drop login-time systemd kill timers on live managed child sessions."""
        config = self._load_config()
        cleared = []
        for user in self._accounts.list_users():
            if not self._eligible(config, user):
                continue
            if self._accounts.clear_session_runtime_max(user.uid):
                cleared.append(user.uid)
        return tuple(cleared)

    def get_own_account(self, caller_uid: int) -> UserAccount:
        """Return the managed child identity of the calling session."""
        config = self._load_config()
        try:
            user = self._accounts.get_user(caller_uid)
        except Exception as error:
            raise BackendFailure("caller account is unavailable") from error
        if not self._eligible(config, user):
            raise AccessDenied("caller is not a managed child")
        return user

    @staticmethod
    def _eligible_approver(config: Configuration, user: UserAccount) -> bool:
        return (
            MIN_MANAGED_UID <= user.uid <= UINT32_MAX and
            user.uid != config.kiosk_uid and
            user.is_local and not user.is_system and not user.is_locked and
            user.is_admin and user.is_interactive and
            bool(APPROVER_USERNAME_RE.fullmatch(user.username))
        )

    def list_approvers(self, caller_uid: int) -> tuple[UserAccount, ...]:
        config = self._load_config()
        # A managed child may select the administrator who will be asked to
        # approve its own request.  The Polkit rule still restricts the
        # resulting challenge to that identity; this endpoint never grants
        # authorization or exposes account-management operations.
        caller_is_managed_child = False
        try:
            caller_is_managed_child = self._eligible(
                config, self._accounts.get_user(caller_uid)
            )
        except Exception:
            pass
        if not (self._can_manage_or_kiosk(config, caller_uid) or caller_is_managed_child):
            raise AccessDenied("caller cannot select an approving administrator")
        users = (
            user for user in self._accounts.list_users()
            if self._eligible_approver(config, user)
        )
        return tuple(sorted(users, key=lambda user: (user.label.casefold(), user.uid)))

    def authorize_diagnostic_export(self, caller_uid: int) -> None:
        """All product front ends may review the same bounded diagnostic archive."""
        config = self._load_config()
        if self._can_manage_or_kiosk(config, caller_uid):
            return
        try:
            user = self._accounts.get_user(caller_uid)
        except Exception as error:
            raise AccessDenied("caller cannot export diagnostic logs") from error
        if not self._eligible(config, user):
            raise AccessDenied("caller cannot export diagnostic logs")

    def authorize_log_component(self, caller_uid: int, component: str) -> None:
        """Ensure a front end can write only to its own component log."""
        config = self._load_config()
        if component == "parent" and self._is_admin(caller_uid):
            return
        if component == "kiosk" and caller_uid == config.kiosk_uid:
            return
        if component == "child":
            try:
                user = self._accounts.get_user(caller_uid)
            except Exception as error:
                raise AccessDenied("caller cannot write this component log") from error
            if self._eligible(config, user):
                return
        raise AccessDenied("caller cannot write this component log")

    def diagnostic_user_languages(self, caller_uid: int) -> dict:
        """Project personal selections without exporting identities or raw locales."""
        self.authorize_diagnostic_export(caller_uid)
        deadline = time.monotonic() + 5
        try:
            config = self._load_config()
            status, users = self._accounts.diagnostic_user_roles(
                excluded_uid=config.kiosk_uid, deadline=deadline, limit=MAX_LANGUAGE_USERS)
        except Exception:
            return {"status": "unavailable", "users": []}
        selections = []
        for uid, role in users:
            if len(selections) >= MAX_LANGUAGE_USERS or time.monotonic() >= deadline:
                status = "partial"
                break
            try:
                saved = self._preferences.load(uid)["personal"]["language"]
                # Storage accepts future language syntax; export accepts only
                # reviewed catalogue values, never arbitrary private subtags.
                language = "unset" if saved == "" else saved if saved in LANGUAGE_IDS else "other"
            except Exception:
                language, status = "unavailable", "partial"
            selections.append(("Parent" if role == "administrator" else "Child", language))
        # Labels have no identity mapping, even transiently in the archive.
        # Sort only projected values, never names, UIDs or account discovery order.
        ordinals, rows = {"Parent": 0, "Child": 0}, []
        for role, language in sorted(selections):
            ordinals[role] += 1
            rows.append({"user": f"[{role} {ordinals[role]}]", "language": language})
        return {"status": status, "users": rows}

    def sign_in_roles(self) -> dict[int, str]:
        """Roles for projecting sign-in history; the account IDs are never exported."""
        try:
            _status, users = self._accounts.diagnostic_user_roles(
                excluded_uid=self._load_config().kiosk_uid, deadline=time.monotonic() + 5,
                limit=MAX_LANGUAGE_USERS)
        except Exception:
            return {}
        return {uid: "parent" if role == "administrator" else "child" for uid, role in users}

    def _authorize_own_language(self, caller_uid: int) -> None:
        config = self._load_config()
        if type(caller_uid) is not int or not 0 <= caller_uid <= UINT32_MAX:
            raise AccessDenied("invalid caller identity")
        if self._can_manage_or_kiosk(config, caller_uid):
            return
        try:
            user = self._accounts.get_user(caller_uid)
        except Exception as error:
            raise AccessDenied("caller cannot select a language") from error
        if not self._eligible(config, user):
            raise AccessDenied("caller cannot select a language")

    def _own_whats_new_component(self, caller_uid: int) -> str:
        config = self._load_config()
        if type(caller_uid) is not int or not 0 <= caller_uid <= UINT32_MAX:
            raise AccessDenied("invalid caller identity")
        if caller_uid == config.kiosk_uid:
            raise AccessDenied("kiosk must select a child")
        if self._is_admin(caller_uid):
            return "Parent"
        self._target(config, caller_uid)
        return "Child"

    def get_own_whats_new(self, caller_uid: int) -> dict:
        component = self._own_whats_new_component(caller_uid)
        return self._whats_new(caller_uid, component)

    def get_child_whats_new(self, caller_uid: int, target_uid: int) -> dict:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._whats_new(target_uid, "Child")

    def acknowledge_own_whats_new(self, caller_uid: int, version: object) -> dict:
        component = self._own_whats_new_component(caller_uid)
        return self._whats_new(caller_uid, component, acknowledge=version)

    def acknowledge_child_whats_new(self, caller_uid: int, target_uid: int, version: object) -> dict:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._whats_new(target_uid, "Child", acknowledge=version)

    def _whats_new(self, uid: int, component: str, *, acknowledge=_NO_ACKNOWLEDGEMENT) -> dict:
        if self._preferences is None:
            raise BackendFailure("release acknowledgement store is unavailable")
        try:
            catalog = self._whats_new_loader()
        except (WhatsNewError, OSError) as error:
            raise BackendFailure("release metadata is unavailable") from error
        if acknowledge is not _NO_ACKNOWLEDGEMENT:
            try:
                record_id = catalog.acknowledgement(component, acknowledge)
            except WhatsNewError as error:
                raise InvalidRequest("release is unavailable for this component") from error
        try:
            if acknowledge is _NO_ACKNOWLEDGEMENT:
                seen = self._preferences.load(uid)["personal"].get("whats_new_seen", [])
            else:
                seen = self._preferences.acknowledge_whats_new(uid, record_id, catalog.retained_records)
        except (PreferencesError, OSError) as error:
            raise BackendFailure("release acknowledgements are unavailable") from error
        return catalog.available(component, seen)

    def get_own_language(self, caller_uid: int) -> str:
        self._authorize_own_language(caller_uid)
        if self._preferences is None:
            raise BackendFailure("user language store is unavailable")
        try:
            return self._preferences.load(caller_uid)["personal"]["language"]
        except (PreferencesError, OSError) as error:
            raise BackendFailure("user language is unavailable") from error

    def set_own_language(self, caller_uid: int, language: object) -> str:
        self._authorize_own_language(caller_uid)
        return self._save_language(caller_uid, language)

    def get_own_time_grant_presets(self, caller_uid: int) -> list[int]:
        self._target(self._load_config(), caller_uid)
        return self._load_time_grant_presets(caller_uid)

    def get_child_time_grant_presets(self, caller_uid: int, target_uid: int) -> list[int]:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._load_time_grant_presets(target_uid)

    def _load_time_grant_presets(self, target_uid: int) -> list[int]:
        if self._preferences is None:
            raise BackendFailure("time grant preset store is unavailable")
        try:
            return self._preferences.load(target_uid)["personal"]["time_grant_presets"]
        except (PreferencesError, OSError) as error:
            raise BackendFailure("time grant presets are unavailable") from error

    def set_own_time_grant_presets(self, caller_uid: int, presets: object) -> list[int]:
        self._target(self._load_config(), caller_uid)
        return self._save_time_grant_presets(caller_uid, presets)

    def set_child_time_grant_presets(self, caller_uid: int, target_uid: int, presets: object) -> list[int]:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._save_time_grant_presets(target_uid, presets)

    def _save_time_grant_presets(self, target_uid: int, presets: object) -> list[int]:
        try:
            presets = validate_time_grant_presets(presets)
        except PreferencesError as error:
            raise InvalidRequest("invalid time grant presets") from error
        if self._preferences is None:
            raise BackendFailure("time grant preset store is unavailable")
        try:
            return self._preferences.update_time_grant_presets(target_uid, presets)
        except (PreferencesError, OSError) as error:
            raise BackendFailure("could not save time grant presets") from error

    def get_own_notifications(self, caller_uid: int) -> dict:
        self._target(self._load_config(), caller_uid)
        return self._load_notifications(caller_uid)

    def get_child_notifications(self, caller_uid: int, target_uid: int) -> dict:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._load_notifications(target_uid)

    def _load_notifications(self, target_uid: int) -> dict:
        if self._preferences is None:
            raise BackendFailure("notification store is unavailable")
        try:
            return self._preferences.load(target_uid)["personal"]["notifications"]
        except (PreferencesError, OSError) as error:
            raise BackendFailure("notifications are unavailable") from error

    def get_own_soft_app_lock_end(self, caller_uid: int) -> int:
        """Return the running grant's soft-app end time while it is later than now, otherwise 0.

        The child panel and reminders count it down as the time until lock. It is
        the end time behind the running grant's soft_app_seconds in GetGrantStatus.
        The read takes no transaction lock, so it never refuses a parent's save; a
        real transaction during the read answers Busy. A completed policy
        pass can be retried with a fresh snapshot.
        """
        return self._read_time_status("soft-app-lock", lambda: self._get_own_soft_app_lock_end(caller_uid))

    def _get_own_soft_app_lock_end(self, caller_uid: int) -> int:
        revision = self._transaction_revision
        self._check_time_status_transaction(revision)
        target = self._target(self._load_config(), caller_uid)
        if self._grant_store is None:
            raise BackendFailure("saved-time store is unavailable")
        try:
            record = self._grant_store.load_record(target.uid)
        except GrantStoreError as error:
            raise BackendFailure("saved-time record is unavailable") from error
        self._check_time_status_transaction(revision)
        # A missing, superseded or pending record has no running soft-app time to count down.
        if (record is None or record.username != target.username or self._grant_is_fenced(record)
                or record.intent or record.bridge_repair or record.daily_credit_edit):
            return 0
        live = self._read_live_grant(target.uid)
        now = self._now().timestamp()
        end = self._soft_app_end(record, live, running_mode(record, live, remaining_seconds(live, int(now))))
        self._check_time_status_transaction(revision)
        return end if end > now else 0

    def set_own_notifications(self, caller_uid: int, notifications: object) -> dict:
        self._target(self._load_config(), caller_uid)
        return self._save_notifications(caller_uid, notifications)

    def set_child_notifications(self, caller_uid: int, target_uid: int, notifications: object) -> dict:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._save_notifications(target_uid, notifications)

    def _save_notifications(self, target_uid: int, notifications: object) -> dict:
        try:
            notifications = validate_notifications(notifications)
        except PreferencesError as error:
            raise InvalidRequest("invalid notification preferences") from error
        if self._preferences is None:
            raise BackendFailure("notification store is unavailable")
        try:
            return self._preferences.update_notifications(target_uid, notifications)
        except (PreferencesError, OSError) as error:
            raise BackendFailure("could not save notifications") from error

    def _kiosk_language_target(self, caller_uid: int, target_uid: int) -> int:
        config = self._load_config()
        if type(caller_uid) is not int or caller_uid != config.kiosk_uid:
            raise AccessDenied("kiosk access is required")
        return self._target(config, target_uid).uid

    def get_child_language(self, caller_uid: int, target_uid: int) -> str:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        if self._preferences is None:
            raise BackendFailure("user language store is unavailable")
        try:
            return self._preferences.load(target_uid)["personal"]["language"]
        except (PreferencesError, OSError) as error:
            raise BackendFailure("user language is unavailable") from error

    def get_child_language_context(self, caller_uid: int, target_uid: int) -> tuple[str, str]:
        """Return saved intent and the selected child's desktop fallback."""
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        language = self.get_child_language(caller_uid, target_uid)
        try:
            desktop_language = self._accounts.get_user(target_uid).desktop_language
        except Exception as error:
            raise BackendFailure("child desktop language is unavailable") from error
        return language, desktop_language

    def get_child_monitors_config(self, caller_uid: int, target_uid: int) -> str:
        """Return the selected child's saved desktop monitor layout for the kiosk."""
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        plasma = False
        if needs_logind_protection() and self._sessions is not None:
            # The station's sign-in manager identifies the paired desktop even
            # when the child is signed out. Only read that desktop's file.
            try:
                sessions = self._sessions.for_user(caller_uid, timeout_seconds=SESSION_LOCK_TIMEOUT_SECONDS)
            except Exception as error:
                raise BackendFailure("station sessions are unavailable") from error
            stations = tuple(session for session in self._live_graphical_sessions(sessions)
                             if self._allowance_desktop(session, kiosk=True))
            if len(stations) != 1:
                return ""
            manager = login_manager(stations[0].service)
            plasma = manager is not None and manager.protects_logind
        try:
            if plasma:
                return self._monitors_reader(target_uid, plasma=True)
            return self._monitors_reader(target_uid)
        except (OSError, ValueError, KeyError) as error:
            raise BackendFailure("child monitor configuration is unavailable") from error

    def set_child_language(self, caller_uid: int, target_uid: int, language: object) -> str:
        target_uid = self._kiosk_language_target(caller_uid, target_uid)
        return self._save_language(target_uid, language)

    def _save_language(self, target_uid: int, language: object) -> str:
        try:
            language = validate_language(language)
        except PreferencesError as error:
            raise InvalidRequest("invalid language selection") from error
        if self._preferences is None:
            raise BackendFailure("user language store is unavailable")
        try:
            return self._preferences.update_language(target_uid, language)
        except (PreferencesError, OSError) as error:
            raise BackendFailure("could not save user language") from error

    def _target(self, config: Configuration, target_uid: int, *,
                on_invalid: Callable[[], None] | None = None,
                unavailable_is_backend_failure: bool = False) -> UserAccount:
        if type(target_uid) is not int or not 0 <= target_uid <= UINT32_MAX:
            raise InvalidRequest("target UID is invalid")
        try:
            user = self._accounts.get_user(target_uid)
        except GrantAccountChanged:
            if on_invalid is not None:
                on_invalid()
            raise
        except AccountMissing as error:
            if on_invalid is not None:
                on_invalid()
            raise InvalidRequest("selected account is unavailable") from error
        except Exception as error:
            if unavailable_is_backend_failure:
                raise BackendFailure("selected account is unavailable") from error
            raise InvalidRequest("selected account is unavailable") from error
        if user.uid != target_uid:
            raise AccessDenied("selected account identity changed")
        if not self._eligible(config, user):
            if on_invalid is not None:
                on_invalid()
            raise AccessDenied("selected account is not an eligible standard account")
        return user

    def _approver(self, config: Configuration, approver_uid: int) -> UserAccount:
        if type(approver_uid) is not int or not 0 <= approver_uid <= UINT32_MAX:
            raise InvalidRequest("approver UID is invalid")
        try:
            user = self._accounts.get_user(approver_uid)
        except Exception as error:
            raise InvalidRequest("selected approver is unavailable") from error
        if not self._eligible_approver(config, user):
            raise AccessDenied("selected approver is not an eligible administrator")
        return user

    def get_preferences(self, caller_uid: int, target_uid: int) -> dict:
        config = self._load_config()
        target = self._target(config, target_uid)
        if caller_uid != target.uid and not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller cannot read this account")
        if self._preferences is None:
            raise BackendFailure("preference store is unavailable")
        try:
            return self._preferences.load(target.uid)
        except PreferencesError as error:
            raise BackendFailure("preferences are unavailable") from error

    def list_applications(self, caller_uid: int, target_uid: int) -> tuple[dict, ...]:
        """List the selected child's launchers for the administrator UI."""
        config = self._load_config()
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        target = self._target(config, target_uid)
        if self._application_catalog is None:
            raise BackendFailure("application catalog is unavailable")
        try:
            applications = self._application_catalog(target)
            candidates = desktop_language_candidates(self.get_own_language(caller_uid))
            localized = []
            for application in applications:
                app = dict(application)
                for field, translations in (("name", "localized_names"),
                                            ("description", "localized_descriptions")):
                    values = app.get(translations, {})
                    app[field] = next((values[locale] for locale in candidates
                                       if values.get(locale)), app[field])
                localized.append(app)
            return tuple(sorted(localized, key=lambda app: app["name"].casefold()))
        except Exception as error:
            raise BackendFailure("application catalog is unavailable") from error

    def _refresh_application_targets(self, target: UserAccount,
                                     preferences: dict, previous: dict) -> dict:
        """Replace UI-cached targets with the child's current launcher targets."""
        if self._application_catalog is None:
            return preferences
        try:
            applications = self._application_catalog(target)
            current_targets = {
                application["id"]: list(application["targets"])
                for application in applications
            }
            replacements = replacement_policy_ids(preferences["apps"], applications)
            for desktop_id, previous_id in replacements.items():
                preferences["apps"][desktop_id] = preferences["apps"].pop(previous_id)
            for desktop_id, policy in preferences["apps"].items():
                # An XDG override can shadow a system Snap launcher. A save
                # cannot transfer its existing block to a different program.
                prior = previous["apps"].get(desktop_id)
                if (prior and prior["state"] != "allowed" and policy["state"] != "allowed"
                        and any(map(is_snap_target, prior["targets"]))):
                    policy["targets"] = prior["targets"]
                    continue
                if desktop_id in current_targets:
                    policy["targets"] = current_targets[desktop_id]
            return validate_preferences(preferences)
        except Exception as error:
            raise BackendFailure("application catalog is unavailable") from error

    def _require_admin(self, caller_uid: int) -> None:
        """Refuse a non-administrator before it can wait for the transaction lock."""
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")

    def set_preferences(self, caller_uid: int, target_uid: int, value: object) -> dict:
        self._require_admin(caller_uid)
        with self._transaction("app-policy-save"):
            return self._set_preferences_locked(caller_uid, target_uid, value)

    def _set_preferences_locked(
            self, caller_uid: int, target_uid: int, value: object) -> dict:
        config = self._load_config()
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        target = self._grant_mutation_target(config, target_uid)
        if self._preferences is None:
            raise BackendFailure("preference store is unavailable")
        try:
            current = self._preferences.load(target.uid)
        except PreferencesError as error:
            raise BackendFailure("preferences are unavailable") from error
        try:
            requested = validate_preferences(value)
        except PreferencesError as error:
            raise InvalidRequest(str(error)) from error
        record = self._recover_grant_record_locked(target)
        self._refuse_settings_while_soft_apps_run(record, target.uid)
        # The dedicated toggle operation owns installation state.
        requested["parent_control_enabled"] = current["parent_control_enabled"]
        # Personal choices belong to the child, not the policy editor.
        requested["personal"] = current["personal"]
        # The parent window may have remained open while an application
        # self-updated and replaced its versioned executable. Resolve the
        # selected desktop IDs again at commit time so neither the saved
        # Malcontent target nor the execution rule points at a vanished file.
        requested = self._refresh_application_targets(target, requested, current)
        try:
            old_filter = self._accounts.get_filter(target.uid)
            old_snap_policy = self._has_snap_policy and (
                self._accounts.owns_snap_policy(target.uid) or
                (not old_filter[0] and any(map(is_snap_target, old_filter[1])))
            )
        except Exception as error:
            raise BackendFailure("app filter is unavailable") from error
        desired_filter = (False, blocked_targets(requested, False))
        current_hard_targets = set(blocked_targets(current, True))
        current_blocked_targets = set(blocked_targets(current, False))
        requested_hard_targets = set(blocked_targets(requested, True))
        requested_blocked_targets = set(desired_filter[1])
        termination_targets = tuple(sorted(
            (requested_hard_targets - current_hard_targets) |
            ((requested_blocked_targets - requested_hard_targets) -
             current_blocked_targets)
        ))
        current_hard_patterns = set(blocked_patterns(current, True))
        current_blocked_patterns = set(blocked_patterns(current, False))
        requested_hard_patterns = set(blocked_patterns(requested, True))
        requested_blocked_patterns = set(blocked_patterns(requested, False))
        termination_patterns = tuple(sorted(
            (requested_hard_patterns - current_hard_patterns) |
            ((requested_blocked_patterns - requested_hard_patterns) -
             current_blocked_patterns)
        ))
        terminate_blocked_apps = bool(termination_targets or termination_patterns)
        if terminate_blocked_apps:
            if self._running_apps is None:
                raise BackendFailure("blocked application termination is unavailable")
            try:
                self._running_apps.preflight(
                    target.uid, termination_targets, termination_patterns,
                )
            except Exception as error:
                raise BackendFailure(
                    "blocked applications could not be stopped"
                ) from error
        LOG.info(
            "core.010",
            blocked_target_count=len(desired_filter[1]),
            newly_blocked_target_count=len(termination_targets),
            newly_blocked_pattern_count=len(termination_patterns),
            terminate_blocked_apps=terminate_blocked_apps,
        )
        try:
            capped = self._stage_daily_credit_edit(record, current, requested["daily_time_limit_minutes"])
        except GrantStoreError as error:
            raise BackendFailure("the approved-time credit could not be preserved") from error
        preferences_saved = False
        termination_started = False
        snap_attempted = False
        try:
            # Persist first so AccountsService's synchronous execution-policy
            # reconciliation compiles the matching canonical patterns with the
            # new AppFilter.  If anything below fails, restore both sources.
            saved = self._preferences.save(target.uid, requested)
            preferences_saved = True
            self._accounts.set_filter(target.uid, desired_filter)
            if self._accounts.get_filter(target.uid) != desired_filter:
                raise BackendFailure("app-filter verification failed")
            sync = getattr(self._accounts, "sync_execution_policy", None)
            if sync is not None:
                sync()
            if self._has_snap_policy:
                self._check_grant_account(config, target)
                snap_attempted = True
                self._sync_snap_policy(target.uid, saved)
            if terminate_blocked_apps:
                termination_started = True
                terminated = self._running_apps.terminate(
                    target.uid, termination_targets, termination_patterns,
                )
                if type(terminated) is not int or terminated < 0:
                    raise BackendFailure("blocked application termination failed")
                LOG.info("core.011", count=terminated)
            LOG.info("core.012")
        except Exception as error:
            if isinstance(error, BrokerError):
                public_error = error
            else:
                public_error = BackendFailure("blocked applications could not be stopped"
                                              if termination_started else "app filter could not be applied")
            emit_backend_failure(public_error, original=error)
            # Once termination starts, an exited process cannot be restored.
            # Retain the requested canonical policy so every requested block
            # remains enforced and its patterns remain available to the
            # execution-policy reconciler.
            record_exception(error)
            if termination_started:
                LOG.warning("core.013", error_type=error_code(error))
                if public_error is error:
                    raise
                raise public_error from error
            LOG.warning("core.014", error_type=error_code(error))
            try:
                if preferences_saved:
                    self._preferences.save(target.uid, current)
                self._accounts.set_filter(target.uid, old_filter)
                if self._accounts.get_filter(target.uid) != old_filter:
                    raise RuntimeError("app-filter rollback read-back mismatch")
                if snap_attempted:
                    self._check_grant_account(config, target)
                    self._sync_snap_policy(target.uid, current if old_snap_policy else {"apps": {}})
                if capped is not None and _same_policy(self._preferences.load(target.uid), current):
                    self._settle_daily_credit_edit(capped, committed=False)
            except Exception as rollback_error:
                failure = RollbackFailure("app-filter rollback could not be verified")
                emit_backend_failure(failure, original=rollback_error)
                LOG.critical("core.015", error_type=error_code(rollback_error))
                raise failure from rollback_error
            if public_error is error:
                raise
            raise public_error from error
        if capped is not None:
            self._settle_daily_credit_edit(capped, committed=True)
        return saved

    def update_request_preferences(self, caller_uid: int, target_uid: int,
                                   selected: str, custom: float,
                                   allow_soft: bool,
                                   last_selected_approver_uid: int = 0,
                                   custom_unit: str = "minutes") -> dict:
        config = self._load_config()
        target = self._target(config, target_uid)
        if caller_uid != target.uid and not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller cannot update this account")
        if self._preferences is None:
            raise BackendFailure("preference store is unavailable")
        try:
            return self._preferences.update_request(
                target.uid, selected, custom, allow_soft,
                last_selected_approver_uid, custom_unit,
            )
        except PreferencesError as error:
            if isinstance(error, StoredPreferencesError):
                emit_failure_once("broker", "backend", error)
                record_exception(error)
            raise InvalidRequest(str(error)) from error

    def set_request_muted(self, caller_uid: int, target_uid: int, surface: str,
                          muted: bool) -> dict:
        config = self._load_config()
        target = self._target(config, target_uid)
        if caller_uid != target.uid and not self._can_manage_or_kiosk(config, caller_uid):
            raise AccessDenied("caller cannot update this account")
        if self._preferences is None:
            raise BackendFailure("preference store is unavailable")
        try:
            return self._preferences.update_request_muted(target.uid, surface, muted)
        except PreferencesError as error:
            if isinstance(error, StoredPreferencesError):
                emit_failure_once("broker", "backend", error)
                record_exception(error)
            raise InvalidRequest(str(error)) from error

    def set_parent_control(self, caller_uid: int, target_uid: int, enabled: bool,
                           daily_limit_minutes: int) -> dict:
        self._require_admin(caller_uid)
        with self._transaction("parent-control-save"):
            return self._set_parent_control_locked(
                caller_uid, target_uid, enabled, daily_limit_minutes,
            )

    def _set_parent_control_locked(self, caller_uid: int, target_uid: int, enabled: bool,
                                   daily_limit_minutes: int) -> dict:
        config = self._load_config()
        if not self._is_admin(caller_uid):
            raise AccessDenied("administrator access is required")
        if type(enabled) is not bool:
            raise InvalidRequest("enabled state must be boolean")
        if (type(daily_limit_minutes) is not int or not
                MIN_DAILY_LIMIT_MINUTES <= daily_limit_minutes <= MAX_DAILY_LIMIT_MINUTES):
            raise InvalidRequest(
                "daily time limit must be an integer from 0 to 1440 minutes"
            )
        target = self._grant_mutation_target(config, target_uid)
        LOG.info("core.016", enabled=enabled, daily_limit_minutes=daily_limit_minutes)
        if self._preferences is None:
            raise BackendFailure("extension management is unavailable")
        def entering(value):
            LOG.info("core.parent-control-stage", stage=value, outcome="started")
            return value

        stage = entering("snapshot")
        try:
            current = self._preferences.load(target.uid)
            previous = current["parent_control_enabled"]
            toggle_changed = enabled != previous
            extension_changed = toggle_changed and self._requires_child_extension(target.uid)
            if extension_changed and self._extensions is None:
                raise BackendFailure("extension management is unavailable")
            allowance_changed = (enabled and not toggle_changed and
                                 daily_limit_minutes != current["daily_time_limit_minutes"])
            policy_owned = False
            protect_live_desktop = False
            if toggle_changed and self._plasma_policy is not None:
                if enabled:
                    protect_live_desktop = self._has_logind_protected_desktop(target.uid)
                if protect_live_desktop or not enabled:
                    policy_owned = target.uid in self._logind_policy_owners()
            record = None
            time_repair_pending = False
            if toggle_changed:
                time_repair_pending = self._withdraw_saved_time(config, target)
            else:
                record = self._recover_grant_record_locked(target)
                if enabled:
                    self._refuse_settings_while_soft_apps_run(record, target.uid)
            desired_filter = (False, blocked_targets(current, False))
            # Known rendering failures must not toggle the extension or change
            # native limits before an inevitable failed save.
            # Commit still reconciles again: this is not a filesystem lock.
            self._accounts.validate_filter(target.uid, desired_filter)
            old_limit_type = self._accounts.get_limit_type(target.uid)
            old_daily_limit = self._accounts.get_daily_limit(target.uid)
            old_daily_schedule = self._accounts.get_daily_schedule(target.uid)
            old_filter = self._accounts.get_filter(target.uid)
            old_snap_policy = self._has_snap_policy and (
                self._accounts.owns_snap_policy(target.uid) or
                (not old_filter[0] and any(map(is_snap_target, old_filter[1])))
            )
            old_extension = self._accounts.get_extension(target.uid)
            pending = self._stage_daily_credit_edit(record, current, daily_limit_minutes, live=old_extension,
                                                    previous_native_limit=old_daily_limit,
                                                    previous_native_type=old_limit_type if enabled else None)
            adopts_entry_settings = pending is not None and pending.daily_credit_edit.entry_previous_type is not None
            LOG.info("core.parent-control-state", previous=previous, requested=enabled, changed=toggle_changed)
            if not enabled and not toggle_changed:
                issued, duration = old_extension
                if issued <= int(self._now().timestamp()) < issued + duration:
                    # Kiosk approval can enable native limits while the saved
                    # toggle stays off. Preserve its retained-grant policy,
                    # rather than clearing it or disabling limits underneath it.
                    raise BackendFailure("cannot disable native limits while retaining a current grant",
                                         expected=True)
            undo_switch_recovery = None
            if extension_changed:
                stage = entering("extension")
                undo_switch_recovery = self._extensions.set_enabled(
                    target.uid, enabled, recover_global_switch=True,
                )
            desired_limit_type = DAILY_LIMIT_FLAG if enabled else 0
            desired_daily_limit = daily_limit_minutes * 60 if enabled else 0
            expected_schedule = old_daily_schedule
            expected_extension = (0, 0) if toggle_changed else None
            publication_attempted = False
            preferences_save_started = False
            policy_attempted = False
            snap_attempted = False
            self._start_timer_service(target.uid)
            try:
                with ExitStack() as effects:
                    if protect_live_desktop:
                        policy_attempted = True
                        self._set_logind_policy(target.uid, True)
                    if pending is not None:
                        effects.enter_context(self._accounts.bind_grant_mutations(pending.uid, pending.username))
                        self._check_record_account(pending)
                    if not enabled:
                        stage = entering("time-state")
                        if time_repair_pending:
                            expected_schedule = self._disable_with_entry_repair(
                                target, old_limit_type, old_daily_limit, old_daily_schedule,
                            )
                        else:
                            self._write_time_state(
                                target.uid, desired_limit_type, desired_daily_limit,
                                old_daily_schedule, (0, 0) if toggle_changed else old_extension,
                            )
                    else:
                        stage = entering("daily-limit")
                        self._accounts.set_daily_limit(target.uid, desired_daily_limit)
                        if self._accounts.get_daily_limit(target.uid) != desired_daily_limit:
                            raise BackendFailure("daily-limit verification failed")
                        if toggle_changed:
                            stage = entering("grant")
                            self._write_extension(target.uid, (0, 0))
                        elif pending is not None and not adopts_entry_settings:
                            stage = entering("grant")
                            self._check_daily_credit_source(pending)
                            pending = self._set_daily_credit_publication(pending, True)
                            expected_extension = pending.daily_credit_edit.destination
                            with self._accounts.bind_grant_mutations(
                                pending.uid, pending.username, expected_extension=pending.fixed.grant,
                                require_active_extension=True,
                            ):
                                self._check_daily_credit_source(pending)
                                publication_attempted = True
                                try:
                                    self._write_extension(target.uid, expected_extension)
                                except NativeGrantRefused:
                                    publication_attempted = False
                                    raise
                            if expected_extension == (0, 0):
                                pending = self._set_daily_credit_publication(pending, True, clear_verified=True)
                        stage = entering("limit-type")
                        self._accounts.set_limit_type(target.uid, desired_limit_type)
                        if self._accounts.get_limit_type(target.uid) != desired_limit_type:
                            raise BackendFailure("limit-type verification failed")
                    # Reapply the saved blocklist without terminating apps.
                    stage = entering("app-filter")
                    self._accounts.set_filter(target.uid, desired_filter)
                    if self._has_snap_policy:
                        self._check_grant_account(config, target)
                        snap_attempted = True
                        try:
                            self._sync_snap_policy(target.uid, current)
                        except ExecutionPolicyError as error:
                            raise BackendFailure("app-filter verification failed") from error

                    stage = entering("verify")
                    self._verify_parent_time_settings(
                        target, desired_limit_type, desired_daily_limit, expected_schedule, time_repair_pending,
                    )
                    if self._accounts.get_filter(target.uid) != desired_filter:
                        raise BackendFailure("app-filter verification failed")
                    if pending is not None:
                        self._check_record_account(pending)
                    if (expected_extension is not None and
                            self._accounts.get_extension(target.uid) != expected_extension):
                        raise BackendFailure("parent-control account verification failed")

                    requested = {**current, "parent_control_enabled": enabled,
                                 "daily_time_limit_minutes": daily_limit_minutes}
                    stage = entering("preferences")
                    if adopts_entry_settings:
                        pending = self._set_daily_credit_publication(pending, True)
                    preferences_save_started = True
                    saved = self._preferences.save(target.uid, requested)
                    if not enabled and policy_owned and not self._screen_time_limits_enabled(target.uid, False):
                        policy_attempted = True
                        self._set_logind_policy(target.uid, False)
                LOG.info("core.017", enabled=enabled)
                LOG.info("core.parent-control-stage", stage="commit", outcome="accepted")
            except GrantAccountChanged:
                if pending is not None:
                    self._reject_invalid_grant(pending)
                raise
            except _GrantAccountInvalidated:
                raise
            except Exception as error:
                if isinstance(error, (OSError, RuntimeError, PreferencesError)):
                    if not (isinstance(error, BackendFailure) and error.expected):
                        emit_failure_once("broker", "backend", error)
                else:
                    emit_failure_once("broker", "unexpected", error)
                LOG.warning("core.parent-control-stage", stage=stage, outcome="failed")
                LOG.warning("core.018", error_type=error_code(error))
                record_exception(error)
                if pending is not None and preferences_save_started:
                    try:
                        saved = self._preferences.load_committed_daily_allowance(target.uid, daily_limit_minutes)
                    except Exception as read_error:
                        raise RecoveryPending("the daily allowance commit could not be verified") from read_error
                    if saved is not None:
                        self._settle_daily_credit_edit(pending, committed=True)
                        return saved
                rollback_error = None
                if policy_attempted and policy_owned:
                    try:
                        self._set_logind_policy(target.uid, True)
                    except BackendFailure as caught:
                        record_exception(caught)
                        rollback_error = caught
                try:
                    entering("rollback-account")
                    if allowance_changed or adopts_entry_settings:
                        with self._accounts.bind_grant_mutations(target.uid, target.username):
                            if pending is not None:
                                self._check_record_account(pending)
                            # A daily limit ignored under a disabled snapshot
                            # may be exhausted under the attempted active type.
                            disabled_first = pending is None and old_limit_type == 0
                            policy_limit_type = None if disabled_first or adopts_entry_settings else old_limit_type
                            try:
                                if disabled_first:
                                    try:
                                        self._restore_parent_control_limit_type(target.uid, old_limit_type)
                                    except NativeGrantRefused:
                                        # The guard verified a current timer, so
                                        # its access supports daily rollback.
                                        self._restore_daily_limit(target.uid, old_daily_limit, desired_daily_limit)
                                        raise
                                if pending is None:
                                    self._restore_daily_limit(target.uid, old_daily_limit, desired_daily_limit)
                                else:
                                    pending = self._undo_uncommitted_daily_credit(
                                        pending, publication_attempted=publication_attempted,
                                    )
                            except (GrantAccountChanged, _GrantAccountInvalidated):
                                raise
                            except Exception:
                                self._restore_parent_control_policy(target.uid, policy_limit_type, old_filter)
                                raise
                            else:
                                self._restore_parent_control_policy(target.uid, policy_limit_type, old_filter)
                            if pending is not None:
                                self._write_grant_record(pending, replace(pending, daily_credit_edit=None))
                    elif time_repair_pending:
                        with self._accounts.bind_grant_mutations(target.uid, target.username):
                            self._set_verified_filter(target.uid, old_filter, expected=desired_filter)
                    else:
                        self._restore(
                            target.uid, old_limit_type, old_daily_limit, old_filter,
                            old_extension, old_daily_schedule, None,
                        )
                    if snap_attempted and not old_snap_policy:
                        self._check_grant_account(config, target)
                        self._sync_snap_policy(target.uid, {"apps": {}})
                    LOG.info("core.parent-control-stage", stage="rollback-account", outcome="accepted")
                except GrantAccountChanged:
                    if pending is not None:
                        self._reject_invalid_grant(pending)
                    raise
                except _GrantAccountInvalidated:
                    raise
                except Exception as caught:
                    emit_failure_once("broker", "backend", caught)
                    LOG.error("core.parent-control-stage", stage="rollback-account", outcome="failed")
                    record_exception(caught)
                    rollback_error = rollback_error or caught
                try:
                    if preferences_save_started and pending is None:
                        entering("rollback-preferences")
                        self._preferences.save(target.uid, current)
                        if not _same_policy(self._preferences.load(target.uid), current):
                            raise RuntimeError("preference rollback read-back mismatch")
                        LOG.info("core.parent-control-stage", stage="rollback-preferences", outcome="accepted")
                except Exception as caught:
                    emit_failure_once("broker", "backend", caught)
                    LOG.error("core.parent-control-stage", stage="rollback-preferences", outcome="failed")
                    record_exception(caught)
                    rollback_error = rollback_error or caught
                try:
                    if extension_changed:
                        entering("rollback-extension")
                        if undo_switch_recovery is not None:
                            undo_switch_recovery()
                        else:
                            self._extensions.set_enabled(target.uid, previous)
                        LOG.info("core.parent-control-stage", stage="rollback-extension", outcome="accepted")
                except Exception as caught:
                    emit_failure_once("broker", "backend", caught)
                    LOG.error("core.parent-control-stage", stage="rollback-extension", outcome="failed")
                    record_exception(caught)
                    rollback_error = rollback_error or caught
                if time_repair_pending and rollback_error is None:
                    try:
                        # The withdrawal record owns the interrupted bridge.
                        # Repair it after checking which preference survived.
                        self._recover_grant_record_locked(target)
                    except Exception as caught:
                        rollback_error = caught
                if policy_attempted and not policy_owned and rollback_error is None:
                    try:
                        if not self._screen_time_limits_enabled(target.uid, previous):
                            self._set_logind_policy(target.uid, False)
                    except BackendFailure as caught:
                        record_exception(caught)
                        rollback_error = caught
                if rollback_error is not None:
                    LOG.critical("core.019", error_type=error_code(rollback_error))
                    failure = RollbackFailure("parent-control rollback could not be verified")
                    emit_backend_failure(failure, original=rollback_error)
                    raise failure from rollback_error
                raise
            if pending is not None:
                self._settle_daily_credit_edit(pending, committed=True)
            if time_repair_pending:
                self._recover_grant_record_locked(target)
            if enabled and toggle_changed and configured_login_manager() == "gdm":
                self._reset_gated_saved_session(target.uid)
            return saved
        except SoftAppsGrantRunning:
            raise  # An expected refusal before any write, not a failed stage.
        except ExecutionPolicyError as error:
            failure = BackendFailure(
                "Could not prepare application blocking rules. Review App Limits: "
                "a wildcard folder may contain an unsupported file or folder name "
                "(such as spaces or commas)."
            )
            emit_backend_failure(failure, original=error)
            LOG.warning("core.parent-control-stage", stage=stage, outcome="failed")
            raise failure from error
        except (OSError, RuntimeError, PreferencesError) as error:
            LOG.warning("core.parent-control-stage", stage=stage, outcome="failed")
            if isinstance(error, (RecoveryPending, RollbackFailure, _GrantAccountInvalidated)):
                raise
            expected = (isinstance(error, ChildExtensionSessionLost) or
                        isinstance(error, BackendFailure) and error.expected)
            failure = BackendFailure("could not change parent-control state", expected=expected)
            emit_backend_failure(failure, original=error)
            raise failure from error

    def _verify_parent_time_settings(self, target, limit_type, daily_limit, schedule, time_repair_pending):
        for field, expected in (("limit_type", limit_type), ("daily_limit", daily_limit), ("daily_schedule", schedule)):
            if getattr(self._accounts, f"get_{field}")(target.uid) != expected:
                if time_repair_pending:
                    record = self._load_saved_time_record(target)
                    if record.bridge_repair is not None:
                        self._time_owner(record, record.bridge_repair.time_state, field, (), self._write_bridge_time_state)
                raise BackendFailure("parent-control account verification failed")

    def _reset_gated_saved_session(self, uid: int, *, configured: bool = True) -> None:
        """Let the login screen preselect GNOME for a limited child.

        GDM starts the desktop saved at the last sign-in, and a limited child
        is refused on other desktops and on X11. The station's entry opens
        only for the station account, so it is cleared as well. An empty
        Session selects the default desktop, and GDM then falls back to the
        legacy XSession, so a refused value is cleared from both. The limits
        stay on if this fails: the child then picks GNOME on the login
        screen. Eligible targets exclude the kiosk account.
        """
        try:
            if not self._screen_time_limits_enabled(uid, configured):
                return
            saved = self._accounts.get_saved_session(uid)
            changes = {name: "" for name in ("Session", "XSession")
                       if saved[name] and saved[name] not in GDM.desktops}
            if saved["SessionType"] and saved["SessionType"] != "wayland":
                changes["SessionType"] = "wayland"
            for name, value in changes.items():
                self._accounts.set_saved_session(uid, name, value)
        except Exception as error:
            LOG.warning("core.saved-session-reset-failed", error_type=error_code(error))

    def _stage_daily_credit_edit(self, record, preferences, daily_limit_minutes, *,
                                 live=None, previous_native_limit=None, previous_native_type=None):
        if record is not None and record.entry_time_restore is not None and previous_native_type is not None:
            self._check_current_grant_record(record)
            edit = DailyCreditEdit(daily_limit_minutes, 0, previous_native_limit, entry_previous_type=previous_native_type)
            return self._write_grant_record(record, replace(record, daily_credit_edit=edit))
        old_minutes = preferences["daily_time_limit_minutes"]
        retime = previous_native_limit is not None
        if (record is None or not preferences["parent_control_enabled"] or daily_limit_minutes == old_minutes or
                (not retime and daily_limit_minutes > old_minutes) or
                record.fixed is None or record.fixed.ended_by_pause):
            return None
        if live is None:
            live = self._read_live_grant(record.uid)
        if record.fixed.grant != live:
            return None
        use = self._read_daily_use(record.uid)
        now = self._now()
        evaluated = int(now.timestamp())
        if retime and not live[0] <= evaluated < sum(live):
            return None
        daily = self._daily_remaining(preferences, use, now)
        remaining = remaining_seconds(live, evaluated)
        if not remaining:
            return None
        destination = None
        if retime:
            requested = {**preferences, "daily_time_limit_minutes": daily_limit_minutes}
            delta = self._daily_remaining(requested, use, now) - daily
            if delta == 0:
                return None
            duration = max(0, remaining + delta)
            destination = self._activation_tuple(live, evaluated, duration) if duration else (0, 0)
            credit = min(record.fixed.credit_seconds, remaining, duration)
        else:
            credit = self._running_credit(record, "fixed", daily, remaining)
            if credit == record.fixed.credit_seconds:
                return None
        if self._read_live_grant(record.uid) != live:
            raise Stale("the grant changed while editing the daily allowance")
        self._check_record_account(record)
        edit = DailyCreditEdit(daily_limit_minutes, credit, previous_native_limit, destination)
        return self._write_grant_record(record, replace(record, daily_credit_edit=edit))

    def _check_daily_credit_source(self, record: GrantRecord) -> None:
        source = record.fixed.grant
        self._check_record_account(record)
        if (self._read_live_grant(record.uid) != source or
                not source[0] <= self._now().timestamp() < sum(source)):
            raise Stale("the grant ended or changed while editing the daily allowance")

    def _set_daily_credit_publication(self, record: GrantRecord, started: bool, *,
                                      clear_verified: bool = False) -> GrantRecord:
        return self._update_daily_credit_edit(record, publication_started=started, clear_verified=clear_verified)

    def _update_daily_credit_edit(self, record: GrantRecord, **changes) -> GrantRecord:
        edit = replace(record.daily_credit_edit, **changes)
        return self._write_grant_record(record, replace(record, daily_credit_edit=edit))

    def _read_daily_credit_publication(self, record: GrantRecord, *, clear_verified: bool = False) -> GrantRecord:
        # A failed directory sync can leave the requested phase visible.
        observed = self._grant_store.load(record.uid, record.username)
        marked = replace(record.daily_credit_edit, publication_started=True, clear_verified=clear_verified)
        if observed not in (record, replace(record, revision=record.revision + 1, daily_credit_edit=marked)):
            raise GrantStoreError("daily credit edit changed during rollback")
        return observed

    def _restore_daily_limit(self, uid: int, previous: int, attempted: int) -> None:
        if previous == attempted or not self._accounts.set_daily_limit(uid, previous, expected=attempted):
            return
        observed = self._accounts.get_daily_limit(uid)
        if type(observed) is not int or observed != previous:
            raise BackendFailure("daily-allowance recovery could not be verified")

    def _restore_parent_control_limit_type(self, uid: int, limit_type: int) -> None:
        if self._accounts.get_limit_type(uid) != limit_type:
            self._accounts.set_limit_type(uid, limit_type, require_inactive_extension=limit_type == 0)
            if self._accounts.get_limit_type(uid) != limit_type:
                raise BackendFailure("limit-type rollback could not be verified")

    def _restore_parent_control_policy(self, uid: int, limit_type: int | None, app_filter) -> None:
        def restore_filter():
            self._accounts.set_filter(uid, app_filter)
            if self._accounts.get_filter(uid) != app_filter:
                raise BackendFailure("app-filter rollback could not be verified")

        try:
            if limit_type is not None:
                self._restore_parent_control_limit_type(uid, limit_type)
        except (GrantAccountChanged, _GrantAccountInvalidated):
            raise
        except Exception:
            restore_filter()
            raise
        restore_filter()

    def _undo_daily_credit_limit(self, record: GrantRecord, *, withdrawing: bool) -> GrantRecord:
        edit = record.daily_credit_edit
        previous, attempted = edit.previous_native_limit, edit.daily_limit_minutes * 60
        if previous is None or previous == attempted or edit.daily_undo == "complete":
            return record
        if edit.daily_undo == "started":
            observed = self._accounts.get_daily_limit(record.uid)
            if type(observed) is not int or not 0 <= observed <= UINT32_MAX:
                raise BackendFailure("daily-allowance recovery could not be verified")
            # A matching attempted value could be a newer native policy.
            if observed == attempted and not withdrawing:
                raise RecoveryPending("the daily-allowance rollback result is uncertain")
        else:
            record = self._update_daily_credit_edit(record, daily_undo="started")
            try:
                self._restore_daily_limit(record.uid, previous, attempted)
            except GrantAccountChanged:
                self._reject_invalid_grant(record)
        return self._update_daily_credit_edit(record, daily_undo="complete")

    def _undo_daily_credit_edit(self, record: GrantRecord, *, withdrawing: bool = False) -> GrantRecord:
        record = self._undo_daily_credit_limit(record, withdrawing=withdrawing)
        edit = record.daily_credit_edit
        if edit.entry_previous_type is not None:
            limit_type = edit.entry_previous_type
            if limit_type != DAILY_LIMIT_FLAG:
                self._check_current_grant_record(record)
                state = record.entry_time_restore
                guard = {}
                if limit_type == 0:
                    guard["require_inactive_extension"] = True
                elif limit_type == DAILY_SCHEDULE_FLAG and limit_type in state.owned.limit_type:
                    guard["expected_schedule"] = FULL_DAY_SCHEDULE
                try:
                    changed = self._accounts.set_limit_type(record.uid, limit_type, expected=DAILY_LIMIT_FLAG, **guard)
                except (NativeBridgeScheduleChanged, NativeTimerUnexpired) as error:
                    # Keep daily mode for the timer and let deferred repair
                    # retire it after the allowance edit has settled.
                    owned = replace(state.owned, limit_type=(DAILY_LIMIT_FLAG,))
                    if isinstance(error, NativeBridgeScheduleChanged):
                        owned = replace(owned, daily_schedule=())
                    return self._write_grant_record(record, replace(
                        record, entry_time_restore=replace(state, owned=owned),
                        daily_credit_edit=replace(edit, entry_previous_type=DAILY_LIMIT_FLAG),
                    ))
                if changed is not False and self._accounts.get_limit_type(record.uid) != limit_type:
                    raise BackendFailure("limit-type recovery verification failed")
            return record
        if withdrawing or not edit.publication_started:
            return record
        try:
            self._check_record_account(record)
            if self._read_live_grant(record.uid) != edit.destination:
                return record
            source = record.fixed.grant
            if edit.destination == (0, 0):
                if not edit.clear_verified:
                    # The same zero tuple can come from a different writer.
                    if self._now().timestamp() < sum(source):
                        raise RecoveryPending("the grant clear could not be attributed to the daily allowance edit")
                    return record
                self._grant_store.confirm_durable(record)
                # Consume proof before publishing the source. A later zero
                # might be an independent clear after this restoration.
                record = self._update_daily_credit_edit(record, clear_verified=False)
            with self._accounts.bind_grant_mutations(record.uid, record.username,
                                                   expected_extension=edit.destination):
                self._write_extension(record.uid, source)
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        return record

    def _undo_uncommitted_daily_credit(self, record: GrantRecord, *, publication_attempted: bool) -> GrantRecord:
        edit = record.daily_credit_edit
        try:
            if not publication_attempted:
                if not edit.publication_started:
                    record = self._read_daily_credit_publication(record)
                if record.daily_credit_edit.publication_started:
                    record = self._set_daily_credit_publication(record, False)
            elif edit.destination == (0, 0) and not edit.clear_verified:
                record = self._read_daily_credit_publication(record, clear_verified=True)
        except (GrantAccountChanged, _GrantAccountInvalidated):
            raise
        except Exception:
            self._undo_daily_credit_limit(record, withdrawing=False)
            raise
        record = self._undo_daily_credit_edit(record)
        if publication_attempted:
            record = self._set_daily_credit_publication(record, False)
        return record

    def _settle_daily_credit_edit(self, record, *, committed=None, withdrawing=False):
        edit = record.daily_credit_edit
        try:
            with self._accounts.bind_grant_mutations(record.uid, record.username):
                self._check_record_account(record)
                if committed is None:
                    committed = self._preferences.load_committed_daily_allowance(
                        record.uid, edit.daily_limit_minutes,
                    ) is not None
                if edit.entry_previous_type is not None:
                    if edit.publication_started and committed:
                        state = record.entry_time_restore
                        record, _ = self._restore_owned_time_setting(
                            record, state, "daily_schedule", state.daily_schedule, self._write_deferred_entry_time_state,
                        )
                        return self._write_grant_record(record, replace(
                            record, daily_credit_edit=None, entry_time_restore=None,
                        ))
                    record = self._undo_daily_credit_edit(record, withdrawing=withdrawing)
                    return self._write_grant_record(record, replace(record, daily_credit_edit=None))
                fixed = record.fixed
                if not committed:
                    record = self._undo_daily_credit_edit(record, withdrawing=withdrawing)
                elif edit.destination is None or edit.publication_started:
                    if edit.destination == (0, 0):
                        fixed = None
                    else:
                        # The settings guard let this edit through after soft-app
                        # time ended, so its passed end time stays.
                        grant = edit.destination or fixed.grant
                        fixed = replace(fixed, grant=grant, credit_seconds=edit.credit_seconds,
                                        soft_app_end=min(fixed.soft_app_end, sum(grant)))
                return self._write_grant_record(record, replace(record, fixed=fixed, daily_credit_edit=None))
        except GrantAccountChanged:
            self._reject_invalid_grant(record)
        except _GrantAccountInvalidated:
            raise
        except Exception as error:
            raise RecoveryPending("the daily allowance edit is awaiting recovery") from error

    def revoke_one_time_grant(self, caller_uid: int, target_uid: int) -> None:
        """Remove a live grant and stop the selected child's blocked apps."""
        self._require_admin(caller_uid)
        if not self._acquire_request_lock("revoke", timeout=TRANSACTION_WAIT_SECONDS):
            raise Busy("another request is already in progress")
        try:
            LOG.info("core.020")
            config = self._load_config()
            if not self._is_admin(caller_uid):
                raise AccessDenied("administrator access is required")
            target = self._grant_mutation_target(config, target_uid)
            time_repair_pending = self._withdraw_saved_time(config, target)
            preferences = self._load_request_preferences(target.uid)
            desired_filter = (False, blocked_targets(preferences, False))
            termination_patterns = blocked_patterns(preferences, False)
            terminate_blocked_apps = bool(
                desired_filter[1] or termination_patterns
            )
            if terminate_blocked_apps:
                if self._running_apps is None:
                    raise BackendFailure("blocked application termination is unavailable")
                try:
                    self._running_apps.preflight(
                        target.uid, desired_filter[1], termination_patterns,
                    )
                except Exception as error:
                    raise BackendFailure(
                        "blocked applications could not be stopped"
                    ) from error
            try:
                old_filter = self._accounts.get_filter(target.uid)
                old_extension = self._accounts.get_extension(target.uid)
            except Exception as error:
                LOG.warning("core.021", error_type=error_code(error))
                raise BackendFailure("one-time grant state is unavailable") from error
            termination_may_have_changed_processes = False
            self._start_timer_service(target.uid)
            try:
                if self._has_snap_policy:
                    self._check_grant_account(config, target)
                    self._sync_snap_policy(target.uid, preferences)
                self._accounts.set_filter(target.uid, desired_filter)
                if self._accounts.get_filter(target.uid) != desired_filter:
                    raise BackendFailure("app-filter verification failed")
                if terminate_blocked_apps:
                    termination_may_have_changed_processes = True
                    terminated = self._running_apps.terminate(
                        target.uid, desired_filter[1], termination_patterns,
                    )
                    if type(terminated) is not int or terminated < 0:
                        raise BackendFailure("blocked application termination failed")
                    termination_may_have_changed_processes = terminated > 0
                    LOG.info("core.022", count=terminated)
                self._write_extension(target.uid, (0, 0))
                if self._accounts.get_extension(target.uid) != (0, 0):
                    raise BackendFailure("extension verification failed")
                self._observe_grant(target.uid, 0, 0)
                LOG.info("core.023")
            except Exception as error:
                public_error = error if isinstance(error, BrokerError) else BackendFailure(
                    "one-time grant could not be revoked")
                emit_backend_failure(public_error, original=error)
                LOG.warning("core.024", error_type=error_code(error))
                record_exception(error)
                try:
                    self._write_extension(target.uid, old_extension)
                    rollback_filter = (
                        desired_filter
                        if termination_may_have_changed_processes
                        else old_filter
                    )
                    self._accounts.set_filter(target.uid, rollback_filter)
                    if (self._accounts.get_extension(target.uid) != old_extension or
                            self._accounts.get_filter(target.uid) != rollback_filter):
                        raise RuntimeError("rollback read-back mismatch")
                except Exception as rollback_error:
                    failure = RollbackFailure("one-time grant rollback could not be verified")
                    emit_backend_failure(failure, original=rollback_error)
                    LOG.critical("core.025", error_type=error_code(rollback_error))
                    raise failure from rollback_error
                if public_error is error:
                    raise
                raise public_error from error
            if time_repair_pending:
                self._recover_grant_record_locked(target)
        finally:
            self._release_request_lock()

    def request_access(self, caller_uid: int, sender: str, target_uid: int,
                       approver_uid: int, duration_seconds: int,
                       allow_soft_blocked_apps: bool) -> tuple[str, str]:
        correlation_id, outcome, _granted_duration = self._request_grant(
            "kiosk", caller_uid, sender, target_uid, approver_uid,
            duration_seconds, allow_soft_blocked_apps,
        )
        return correlation_id, outcome

    def request_own_access(self, caller_uid: int, sender: str,
                           approver_uid: int, duration_seconds: int,
                           allow_soft_blocked_apps: bool) -> tuple[str, str, int]:
        return self._request_grant(
            "child", caller_uid, sender, caller_uid, approver_uid,
            duration_seconds, allow_soft_blocked_apps,
        )

    @buffer_saved_time_logs
    def request_deferred_access(self, caller_uid: int, sender: str, target_uid: int,
                                approver_uid: int, duration_seconds: int,
                                allow_soft_blocked_apps: bool, revision: int) -> DeferredApproval:
        if type(revision) is not int or not 0 <= revision <= UINT64_MAX:
            raise InvalidRequest("grant record revision is invalid")
        kind = self._saved_time_request_kind(self._load_config(), caller_uid, target_uid)
        try:
            correlation_id, outcome, seconds = self._request_grant(
                kind, caller_uid, sender, target_uid, approver_uid, duration_seconds,
                allow_soft_blocked_apps, revision=revision,
            )
        except BrokerError:
            log_saved_time("grant.deferred-approval", surface=kind, outcome="failed", saved_seconds=0)
            raise
        log_saved_time("grant.deferred-approval", surface=kind, outcome=outcome, saved_seconds=seconds)
        return DeferredApproval(correlation_id, outcome, saved_seconds=seconds or None)

    @staticmethod
    def _validate_approval_values(duration_seconds, allow_soft_blocked_apps, *, deferred=False):
        if type(duration_seconds) is not int or not (
            MIN_REQUEST_SECONDS <= duration_seconds <= MAX_REQUEST_SECONDS or
            (not deferred and duration_seconds == 0)
        ):
            raise InvalidRequest("duration is outside the supported range")
        if type(allow_soft_blocked_apps) is not bool:
            raise InvalidRequest("allow-soft value must be boolean")

    def _approval_message(self, request_kind, caller_uid, target, duration_seconds,
                          allow_soft_blocked_apps, **terms) -> str:
        language = (self.get_own_language(caller_uid) if request_kind == "child"
                    else self.get_child_language(caller_uid, target.uid))
        translations = (load_translations(language, (target.desktop_language,))
                        if not language and request_kind == "kiosk" else
                        load_translations(language))
        return format_approval_message(duration_seconds, allow_soft_blocked_apps, translations, **terms)

    def _request_grant(self, kind: str, caller_uid: int, sender: str, target_uid: int,
                       approver_uid: int, seconds: int, allow_soft: bool, *,
                       revision: int | None = None) -> tuple[str, str, int]:
        deferred = revision is not None
        correlation_id = str(uuid.uuid4())
        diagnostic = "deferred-approval" if deferred else "approval"
        with self._approval_slot(), ExitStack() as scope:
            with self._transaction(diagnostic):
                config = self._load_config()
                if kind == "kiosk":
                    self._check_caller(config, caller_uid)
                elif kind != "child" or caller_uid != target_uid:
                    raise AccessDenied("a child can request access only for itself")
                self._validate_approval_values(seconds, allow_soft, deferred=deferred)
                if deferred:
                    approval = scope.enter_context(
                        self._authorizer.watch_deferred(kind, sender, correlation_id, caller_uid),
                    )
                    if approval.session is None:
                        raise AccessDenied("caller has no eligible local session")
                target = self._grant_mutation_target(config, target_uid)
                approver = self._approver(config, approver_uid)
                if approver.uid != approver_uid:
                    raise AccessDenied("selected approver identity changed")
                preferences = self._load_request_preferences(target.uid)
                if (deferred or kind == "child") and not preferences["parent_control_enabled"]:
                    raise AccessDenied("parent control is not enabled for this account")
                try:
                    record = self._recover_grant_record_locked(target, revision=revision)
                except RecoveryPending as error:
                    if deferred:
                        raise
                    raise Busy("a saved-time transfer is awaiting recovery") from error

                source = self._read_live_grant(target.uid)
                prompt_at = self._now()
                prompt_epoch = int(prompt_at.timestamp())
                remaining = remaining_seconds(source, prompt_epoch)
                saved = record.saved.seconds if record is not None and record.saved else 0
                tracked_mode = running_mode(record, source, remaining) if record is not None else "none"
                if record is not None and self._grant_reconciliation_reason(record, source, remaining, tracked_mode):
                    raise Stale("the approved-time source changed before authorization")
                if deferred:
                    daily, in_use = self._daily_allowance(target.uid, preferences, kind)
                    # A timer can still add time after its credit ceiling reached zero.
                    if in_use or tracked_mode == "deadline" or (
                            tracked_mode == "fixed" and beyond_daily_seconds(daily, remaining)):
                        raise Stale("the timer must be stopped before time can be saved")
                running = self._usable_extension_seconds(source, prompt_epoch, remaining=remaining)
                mode = running_mode(record, source, running) if record is not None else "none"
                midnight = _local_midnight_epoch(prompt_at) if seconds == 0 else None
                # Completed usage can reduce this upper bound on daily time.
                # Reject before authentication when even the minimum credit cannot fit.
                max_daily = preferences["daily_time_limit_minutes"] * 60
                minimum_credit = self._running_credit(record, mode, max_daily, running)
                if seconds and not fixed_credit_fits(saved + minimum_credit, seconds):
                    raise InvalidRequest("approval would exceed the approved-time limit")

                deadline = None
                if tracked_mode == "deadline":
                    deadline = _approval_deadline_label(sum(source), prompt_at)
                # The soft-app time left, running or saved, stays, and approved
                # minutes with soft apps add to it. Rest of the day ends it by midnight.
                soft_app_left = self._approval_soft_app_seconds(record, source, mode, prompt_epoch)
                if midnight is not None:
                    soft_app_left = min(soft_app_left, midnight - prompt_epoch)
                message = self._approval_message(
                    kind, caller_uid, target, seconds, allow_soft, deferred=deferred,
                    replaced_saved_seconds=saved if midnight is not None else 0,
                    replaced_deadline=deadline, soft_app_seconds_left=soft_app_left,
                )
                LOG.info("core.026", request=correlation_id, duration_seconds=seconds,
                         allow_soft=allow_soft, kind=kind)
                if deferred:
                    try:
                        self._resolve_saved_time_session(caller_uid, sender, expected=approval.session)
                    except AccessDenied:
                        return correlation_id, "cancelled", 0

            if deferred:
                outcome = approval.authenticate(target.label, approver.username, message)
            else:
                approval = scope.enter_context(self._authorizer.check(
                    kind, sender, correlation_id, target.label, approver.username, message,
                ))
                outcome = approval.outcome
            if outcome not in {"approved", "denied", "cancelled"}:
                raise BackendFailure("authorizer returned an invalid outcome")
            if outcome != "approved" or not self._caller_alive(sender):
                outcome = outcome if outcome != "approved" else "cancelled"
                LOG.info("core.027", request=correlation_id, outcome=outcome)
                return correlation_id, outcome, 0

            with self._transaction(diagnostic):
                if (record is not None and remaining and tracked_mode in ("fixed", "deadline") and
                        not remaining_seconds(source, int(self._now().timestamp()))):
                    # A status read can settle a timer that expired during the prompt.
                    settled = replace(self._without_expired_timer(record), revision=record.revision + 1)
                    if self._load_saved_time_record(target) == settled:
                        record = settled

                def validate_selection():
                    current_config = self._load_config()
                    if kind == "kiosk":
                        self._check_caller(current_config, caller_uid)
                    if self._check_grant_account(current_config, target, record=record) != target:
                        raise AccessDenied("selected account changed during authorization")
                    if self._approver(current_config, approver_uid) != approver:
                        raise AccessDenied("selected approver changed during authorization")
                    if self._load_request_preferences(target.uid) != preferences:
                        raise AccessDenied("preferences changed during authorization")
                    if record is not None and self._load_saved_time_record(target) != record:
                        raise Stale("grant record changed during authorization")
                    if self._read_live_grant(target.uid) != source:
                        raise Stale("the approved-time source changed during authorization")
                    if midnight is not None:
                        if _local_midnight_epoch(self._now()) != midnight:
                            raise Stale("the local midnight approved by the parent changed")

                def admit():
                    if not self._caller_alive(sender):
                        return False
                    if deferred:
                        return approval.admit(validate=validate_selection)
                    validate_selection()
                    return approval.admit()

                validate_selection()
                if deferred:
                    try:
                        self._resolve_saved_time_session(caller_uid, sender, expected=approval.session)
                    except AccessDenied:
                        return correlation_id, "cancelled", 0
                    context = SavedTimeContext(caller_uid, sender, kind, target, preferences, approval.session)
                    try:
                        with self._accounts.bind_grant_mutations(target.uid, target.username):
                            if not admit():
                                return correlation_id, "cancelled", 0
                            result = self._save_approved_grant(context, record, source, seconds, allow_soft)
                    except GrantAccountChanged:
                        self._reject_invalid_grant(record)
                    return correlation_id, "saved", result.saved.seconds

                outcome, duration = self._run_approved_grant(
                    target, preferences, approver, kind, source, record, seconds, midnight, allow_soft,
                    correlation_id, admit, validate_selection, sender)
                if outcome == "approved":
                    LOG.info("core.032", request=correlation_id)
                else:
                    LOG.info("core.027", request=correlation_id, outcome=outcome)
                return correlation_id, outcome, duration

    def _run_approved_grant(self, target, preferences, approver, kind, source, record,
                            seconds, midnight, allow_soft, correlation_id, admit, validate, sender):
        activate = (kind == "kiosk" and preferences["parent_control_enabled"] and
                    self._requires_child_extension(target.uid))
        credit = None
        if midnight is None:
            if self._preferences is None or self._timer_usage is None:
                raise BackendFailure("remaining-time status is unavailable")
            LOG.info("core.029", request=correlation_id)
            try:
                use = self._read_daily_use(
                    target.uid, query=lambda: self._timer_usage.query_usage_as(target.uid, approver))
            except Exception as error:
                raise BackendFailure("remaining-time status is unavailable") from error
            LOG.info("core.031", request=correlation_id)
            if not self._caller_alive(sender):
                return "cancelled", 0
            validate()
        now = self._now()
        issued_at = int(now.timestamp())
        remaining = self._usable_extension_seconds(source, issued_at)
        mode = "none" if record is None else running_mode(record, source, remaining)
        if midnight is None:
            daily = self._daily_remaining(preferences, use, now)
            if record is None:
                # Broker embeddings without the persistent store have no saved-time API.
                duration = calculate_active_extension_seconds(daily, remaining, seconds)
            else:
                previous = (record.saved.seconds if record.saved else
                            self._running_credit(record, mode, daily, remaining))
                try:
                    credit = merged_saved_seconds(previous, seconds)
                except ValueError as error:
                    raise InvalidRequest("approval would exceed the approved-time limit") from error
                duration = max(daily, remaining if mode == "fixed" else 0, daily + previous) + seconds
                if mode == "fixed":
                    ceiling = record.fixed.credit_seconds
                    retained = remaining if ceiling is None else min(ceiling, remaining)
                    credit = min(MAX_SAVED_SECONDS, duration, retained + seconds)
            LOG.info("core.grant-calculation", request=correlation_id, daily=daily, grant=remaining,
                     additional=seconds, calculated=duration)
        else:
            duration = midnight - issued_at
            if duration <= 0:
                raise Stale("the local midnight approved by the parent has passed")
            self._start_timer_service(target.uid)
            LOG.info("core.grant-rest-of-day", request=correlation_id, calculated=duration)
        destination = self._activation_tuple(source, issued_at, duration)
        # Soft-app time left, running or saved, plus the minutes approved with
        # soft apps, or the whole grant for Rest of the day. An approval with
        # soft apps blocked keeps what is left and closes apps only without it.
        soft_app_seconds = self._approval_soft_app_seconds(record, source, mode, issued_at)
        if allow_soft:
            soft_app_seconds += seconds or duration
        soft_app_end = min(sum(destination), issued_at + soft_app_seconds) if soft_app_seconds else 0
        desired_filter, patterns = self._approval_app_policy(target.uid, preferences, bool(soft_app_end))
        if record is None:
            applied = self._apply(target.uid, preferences, desired_filter, destination, correlation_id,
                                  patterns, admit=admit, activate_child_extension=activate,
                                  soft_app_end=soft_app_end,
                                  verify_account=lambda: self._check_grant_account(self._load_config(), target))
        else:
            intent = RedeemIntent(source, destination, soft_app_end, credit is not None,
                                  activate_child_extension=activate, fixed_credit_seconds=credit,
                                  approved_request=True)
            try:
                with self._accounts.bind_grant_mutations(target.uid, target.username):
                    applied = self._start_grant(record, intent, preferences, desired_filter,
                                                patterns, correlation_id, admit)
            except GrantAccountChanged:
                self._reject_invalid_grant(record)
        return ("approved", duration) if applied else ("cancelled", 0)

    @staticmethod
    def _activation_tuple(source: GrantTuple, issued_at: int, duration: int) -> GrantTuple:
        if (issued_at, duration) == source:
            # The tuple witnesses publication. Preserve the original end time
            # while distinguishing a replacement in the same clock second.
            issued_at, duration = issued_at - 1, duration + 1
        if not 0 < issued_at <= UINT64_MAX or not 0 < duration <= UINT32_MAX or issued_at + duration > UINT64_MAX:
            raise InvalidRequest("approval would exceed the native grant limit")
        return issued_at, duration

    def _check_grant_account(self, config: Configuration, target: UserAccount, *,
                             record: GrantRecord | None = None) -> UserAccount:
        if record is not None:
            return self._check_record_account(record, config=config)
        current = self._target(config, target.uid)
        if current.username != target.username:
            raise AccessDenied("selected account changed during request")
        return current

    def _load_config(self) -> Configuration:
        try:
            return self._config_loader()
        except ConfigurationError as error:
            LOG.error("core.033", error_type=error_code(error))
            raise BackendFailure("broker configuration is unavailable") from error

    def _load_request_preferences(self, target_uid: int) -> dict:
        if self._preferences is None:
            raise BackendFailure("preferences are unavailable")
        try:
            # Presentation changes cannot invalidate an in-flight approval.
            return {key: value for key, value in self._preferences.load(target_uid).items()
                    if key != "personal"}
        except (OSError, PreferencesError) as error:
            raise BackendFailure("preferences are unavailable") from error

    def _approval_app_policy(self, uid: int, preferences: dict, allow_soft: bool, *, entry=False
                             ) -> tuple[tuple[bool, tuple[str, ...]], tuple[str, ...] | None]:
        desired_filter = (False, blocked_targets(preferences, allow_soft))
        patterns = () if allow_soft else blocked_patterns(preferences, False)
        if allow_soft or not (desired_filter[1] or patterns):
            return desired_filter, None
        if not entry:
            self._preflight_blocked_apps(uid, desired_filter[1], patterns)
        return desired_filter, patterns

    def _closure_targets(self, targets, failure):
        # Only after an app-only failure, where independently verified apps
        # must still close. New grants and saves always preflight every app.
        if failure and self._running_apps is not None and any(map(is_snap_target, targets)):
            return self._running_apps.verified_targets(targets)
        return targets

    def _preflight_blocked_apps(self, uid, targets, patterns):
        if self._running_apps is None:
            raise BackendFailure("blocked application termination is unavailable")
        try:
            self._running_apps.preflight(uid, targets, patterns)
        except GrantAccountChanged:
            raise
        except Exception as error:
            raise BackendFailure("blocked applications could not be stopped") from error

    def _stop_blocked_apps(self, uid, targets, patterns) -> int:
        terminated = self._running_apps.terminate(uid, targets, patterns)
        if type(terminated) is not int or terminated < 0:
            raise BackendFailure("blocked application termination failed")
        return terminated

    def _set_verified_filter(self, uid: int, desired_filter: tuple[bool, tuple[str, ...]], *,
                              expected: tuple[bool, tuple[str, ...]] | None = None, check_attempt=None) -> bool:
        # The adapter reconciles execution rules after setting the account
        # property. Even a matching property needs a retry after a failure.
        guard = {"expected": expected} if expected is not None else {}
        with entry_effect(check_attempt):
            if self._accounts.set_filter(uid, desired_filter, **guard) is False:
                return False
        if self._accounts.get_filter(uid) != desired_filter:
            raise BackendFailure("app-filter verification failed")
        return True

    def _terminate_approval_apps(self, uid: int, targets: tuple[str, ...],
                                 patterns: tuple[str, ...], correlation_id: str,
                                 *, redeem: _RedeemAttempt | None = None,
                                 expected: tuple[GrantTuple, ...] = (),
                                 check_entry: Callable[[], object] | None = None,
                                 close_after_expiry: bool = False) -> int:
        LOG.info("core.036", request=correlation_id)
        if redeem is not None:
            self._require_redeem_live(redeem, *expected)
            if not close_after_expiry and not self._redeem_current(redeem.intent):
                return 0
            self._write_redeem_intent(redeem, replace(redeem.intent, termination_started=True))
            if check_entry is not None:
                check_entry()
            else:
                self._require_redeem_live(redeem, *expected)
            if not close_after_expiry and not self._redeem_current(redeem.intent):
                return 0
            if check_entry is not None:
                expected_grant, = expected
                self._check_entry_timer(uid, expected_grant, check_attempt=redeem.check_handoff, redeem=redeem)
            prior_termination = redeem.termination_may_have_changed_processes
            redeem.termination_may_have_changed_processes = True
            if check_entry is not None:
                redeem.entry_closure_attempted = True
        if check_entry is None:
            terminated = self._stop_blocked_apps(uid, targets, patterns)
        else:
            with (_entry_app_operation("blocked applications could not be stopped"), entry_effect(redeem.check_handoff)):
                terminated = self._stop_blocked_apps(uid, targets, patterns)
        if redeem is not None:
            redeem.termination_may_have_changed_processes = prior_termination or terminated > 0
        LOG.info("core.037", request=correlation_id, count=terminated)
        return terminated

    def _check_record_account(self, record: GrantRecord, *, config: Configuration | None = None) -> UserAccount:
        if self._grant_is_fenced(record):
            self._reject_invalid_grant(record)
        target = self._target(
            config if config is not None else self._load_config(), record.uid,
            on_invalid=lambda: self._reject_invalid_grant(record),
        )
        if target.username != record.username or self._grant_is_fenced(record):
            self._reject_invalid_grant(record)
        return target

    def _check_current_grant_record(self, record: GrantRecord) -> None:
        target = self._check_record_account(record)
        try:
            current = self._load_saved_time_record(target)
        except Stale as error:
            raise _GrantRecordSuperseded("the grant record changed during the transaction") from error
        if current != record:
            raise _GrantRecordSuperseded("the grant record changed during the transaction")

    def _redeem_preferences(self, record: GrantRecord) -> dict:
        self._check_current_grant_record(record)
        preferences = self._load_request_preferences(record.uid)
        if (not preferences["parent_control_enabled"] and
                not (isinstance(record.intent, RedeemIntent) and record.intent.approved_request)):
            raise AccessDenied("parent control is not enabled for this account")
        return preferences

    def _recover_redeem_intent(self, record: GrantRecord, *, requires_child_extension: bool | None = None) -> GrantRecord:
        """Resolve one child's durable redemption under the transaction lock."""
        assert isinstance(record.intent, RedeemIntent)
        # Older intents recorded GNOME activation on every kiosk route. Only
        # the paired desktop (or the default before sign-in) can require it.
        if requires_child_extension is None:
            requires_child_extension = (record.intent.activate_child_extension and
                                        self._requires_child_extension(record.uid))
        attempt = _RedeemAttempt(
            record, record.intent, requires_child_extension=requires_child_extension,
            termination_may_have_changed_processes=record.intent.termination_started,
        )
        with self._accounts.bind_grant_mutations(record.uid, record.username):
            result, _ = self._resolve_redeem_intent(attempt, str(uuid.uuid4()))
        return result

    def _resolve_redeem_intent(self, attempt: _RedeemAttempt,
                               correlation_id: str) -> tuple[GrantRecord, bool]:
        with _report_grant_recovery("redemption"):
            result, committed = self._roll_forward_redeem_intent(attempt, correlation_id)
        log_saved_time("grant.recovery", stage="redemption",
                       outcome="committed" if committed else "superseded")
        return result, committed

    def _roll_forward_redeem_intent(self, attempt: _RedeemAttempt,
                                   correlation_id: str) -> tuple[GrantRecord, bool]:
        uid = attempt.record.uid
        intent = attempt.intent

        try:
            if intent.awaiting_handoff and intent.publication_started and attempt.external is not None:
                self._write_redeem_intent(attempt, replace(intent, publication_started=False), revalidate_account=False)
                intent = attempt.intent
            preferences = self._redeem_preferences(attempt.record)
            if intent.awaiting_handoff:
                return self._restore_unaccepted_entry(attempt, preferences), False

            def read_live():
                try:
                    return self._read_redeem_live(attempt)
                except BackendFailure:
                    # Publication is unknown. Close any temporary bridge and
                    # enforce full app policy until the live grant is readable.
                    repair_filter = True
                    try:
                        self._reconcile_redeem_time_state(
                            attempt.record, preferences, destination=None,
                        )
                    except (GrantAccountChanged, _GrantAccountInvalidated, _GrantRecordSuperseded):
                        repair_filter = False
                        raise
                    finally:
                        if repair_filter and attempt.intent.desktop_entry != "published":
                            self._restore_grant_source_policy(attempt, preferences, keep_strict=True)
                    raise

            if attempt.original_filter is None and self._entry_receipts.get(uid) != attempt.record:
                # An earlier replacement can be visible even when its
                # directory sync failed. Confirm durability before replay.
                try:
                    self._write_redeem_intent(attempt, attempt.intent)
                except RecoveryPending:
                    # An observed full-day bridge still needs to be removed.
                    try:
                        live = self._read_redeem_live(attempt)
                    except BackendFailure:
                        live = None
                    source_unresolved = live == intent.source and self._source_grant_write_unresolved(attempt)
                    self._reconcile_redeem_time_state(
                        attempt.record, preferences,
                        destination=None if live is None or source_unresolved else live == intent.destination,
                        bridge_only=True,
                    )
                    raise
            live = read_live()
            intent = attempt.intent
            if intent.restore_source and attempt.external is None:
                return self._restore_grant_source(attempt, preferences, live), False
            if (live == intent.source and intent.desktop_entry != "published" and
                    not (intent.desktop_entry and not self._redeem_current(intent))):
                if (not attempt.publication_uncertain and
                        (intent.approved_request or not self._redeem_current(intent))):
                    self._write_redeem_intent(attempt, replace(intent, restore_source=True))
                    return self._restore_grant_source(attempt, preferences, live), False
                # An interrupted attempt may have left the full-day bridge
                # active. Restore bounded time before app preflight can fail.
                destination = None if self._source_grant_write_unresolved(attempt) else False
                self._reconcile_redeem_time_state(attempt.record, preferences, destination=destination)
                if attempt.original_filter is None and not intent.desktop_entry:
                    # After a restart the current filter may be the one the
                    # interrupted attempt installed before writing the grant.
                    self._set_redeem_strict_filter(attempt.record, preferences)
                desired_filter, patterns = self._redeem_app_policy(attempt, preferences)
                if intent.desktop_entry:
                    self._entry_policy_for_recovery(attempt, preferences, desired_filter)

                def recheck():
                    if self._redeem_preferences(attempt.record) != preferences:
                        raise AccessDenied("preferences changed during redemption recovery")
                    return True

                try:
                    self._apply(uid, preferences, desired_filter, intent.destination,
                                correlation_id, patterns, admit=recheck, redeem=attempt,
                                activate_child_extension=intent.activate_child_extension and
                                attempt.requires_child_extension)
                except (_GrantAccountInvalidated, _GrantRecordSuperseded):
                    raise
                except BrokerError:
                    live = read_live()
                    intent = attempt.intent
                    if intent.restore_source and attempt.external is None:
                        return self._restore_grant_source(attempt, preferences, live), False
                    if live == intent.source and intent.desktop_entry != "published":
                        raise
                else:
                    if intent.desktop_entry and self._redeem_current(intent):
                        self._check_redeem_entry(attempt, preferences, desired_filter, intent.destination)
                    return self._finish_redeem_intent(attempt.record, committed=True), True

            if live == intent.destination and attempt.external is None:
                try:
                    self._repair_redeem_destination(attempt, correlation_id)
                except GrantAccountChanged:
                    self._reject_invalid_grant(attempt.record)
                except (_GrantAccountInvalidated, _GrantRecordSuperseded):
                    raise
                except Exception:
                    live = read_live()
                    if self._guarded_approval_replacement(attempt.record, attempt.intent):
                        self._set_redeem_strict_filter(attempt.record, preferences)
                    if attempt.intent.restore_source and attempt.external is None:
                        return self._restore_grant_source(attempt, preferences, live), False
                    if live in (intent.source, intent.destination):
                        if live == intent.destination or attempt.intent.desktop_entry != "published":
                            if not intent.desktop_entry and not self._redeem_current(intent):
                                self._set_redeem_strict_filter(
                                    attempt.record, self._redeem_preferences(attempt.record),
                                )
                            raise
                else:
                    return self._finish_redeem_intent(attempt.record, committed=True), True

            preferences = self._redeem_preferences(attempt.record)
            source_retained = not attempt.publication_uncertain
            keep_approval_limits = not source_retained and self._guarded_approval_replacement(attempt.record, intent)
            try:
                self._reconcile_redeem_time_state(attempt.record, preferences, destination=keep_approval_limits,
                                                  bridge_only=bool(intent.desktop_entry))
                if keep_approval_limits and self._replacing_entry_timer(attempt):
                    # Publication consumed the saved balance. Retire the old
                    # bridge even when another writer has replaced the new timer.
                    self._adopt_entry_time_settings(attempt, preferences, live)
            except (GrantAccountChanged, _GrantAccountInvalidated, _GrantRecordSuperseded):
                raise
            except Exception:
                if keep_approval_limits:
                    self._set_redeem_strict_filter(attempt.record, preferences)
                raise
            if source_retained:
                self._restore_grant_source_policy(attempt, preferences)
            elif not intent.desktop_entry:
                self._set_redeem_strict_filter(attempt.record, preferences)
            time_restore = self._deferred_approval_limit_restore(attempt, preferences) if source_retained else None
            record = self._finish_redeem_intent(attempt.record, committed=False, source_retained=source_retained,
                                               entry_time_restore=time_restore)
            if source_retained and record.saved is not None:
                record = self._reconcile_grant_locked(self._check_record_account(record), record)
            return record, False
        except GrantAccountChanged:
            self._reject_invalid_grant(attempt.record)
        except (RecoveryPending, RollbackFailure, _GrantAccountInvalidated, _GrantRecordSuperseded):
            raise
        except Exception as error:
            raise RecoveryPending("saved-time redemption could not be resolved") from error

    def _finish_redeem_intent(self, record: GrantRecord, *, committed: bool,
                              source_retained: bool = False, entry_app_retry: GrantTuple | None = None,
                              before_replace: Callable[[], None] | None = None,
                              replacement_timer: GrantTuple | None = None,
                              entry_time_restore: RedeemTimeState | None = None) -> GrantRecord:
        intent = record.intent
        assert isinstance(intent, RedeemIntent)
        fixed = None
        deadline = None
        if committed and intent.record_fixed:
            fixed = FixedGrant(intent.destination, intent.soft_app_end,
                               credit_seconds=intent.fixed_credit_seconds)
        elif committed:
            deadline = intent.destination
        if not committed:
            try:
                self._redeem_preferences(record)
            except (_GrantAccountInvalidated, _GrantRecordSuperseded):
                raise
            except BrokerError as error:
                raise RecoveryPending("redemption account could not be revalidated") from error
        try:
            saved = record.saved
            if source_retained and intent.rollback_cutover is not None:
                # Both clocks ran from the start until the rollback stopped them.
                used = intent.rollback_cutover - intent.destination[0]
                seconds = max(0, saved.seconds - used)
                saved = SavedBalance(seconds, max(0, saved.soft_app_seconds - used)) if seconds else None
            result = (replace(record, intent=None, saved=saved, legacy_saved=record.legacy_saved and saved is not None,
                              entry_time_restore=entry_time_restore or record.entry_time_restore)
                      if source_retained else
                      replace(record, fixed=fixed, saved=None, intent=None, deadline=deadline,
                              deadline_soft_app_end=intent.soft_app_end if deadline is not None else 0,
                              legacy_saved=False, entry_time_restore=None))
            if replacement_timer is not None:
                # Track the observed external deadline alongside the saved
                # credit so later recovery leaves it alone too.
                result = replace(result, deadline=replacement_timer, deadline_soft_app_end=0,
                                 entry_time_restore=entry_time_restore)
            options = {} if before_replace is None else {
                "before_replace": before_replace,
                "acknowledge_replacement": committed,
            }
            session = self._entry_retry_session(record.uid) if entry_app_retry is not None else None
            retry_policy = ("hard" if entry_app_retry is not None and committed and
                            self._now().timestamp() < intent.soft_app_end else "strict")
            return self._write_grant_record(record, replace(result, entry_app_retry=entry_app_retry,
                                                           entry_app_retry_session=session,
                                                           entry_app_retry_policy=retry_policy,
                                                           entry_app_retry_awaiting_desktop=(entry_app_retry is not None
                                                                                             and session is None)),
                                            **options)
        except GrantStoreError as error:
            raise RecoveryPending("redemption result durability is uncertain") from error

    def _read_redeem_live(self, attempt: _RedeemAttempt, *, expect_destination: bool = False) -> GrantTuple:
        self._check_record_account(attempt.record)
        if self._entry_receipts.get(attempt.record.uid) == attempt.record:
            self._store_entry_receipt(attempt)
        if attempt.external is not None and not attempt.intent.awaiting_handoff:
            return attempt.external
        try:
            live = self._read_live_grant(attempt.record.uid)
        except GrantAccountChanged:
            self._reject_invalid_grant(attempt.record)
        if ((live not in (attempt.intent.source, attempt.intent.destination) and
             not self._matches_redeem_stop(attempt, live)) or
                (live == attempt.intent.destination and not attempt.publication_uncertain) or
                (attempt.intent.awaiting_handoff and expect_destination and live != attempt.intent.destination)):
            if attempt.external is None:
                attempt.external = live
        elif live == attempt.intent.destination and attempt.intent.desktop_entry == "pending":
            # Remember the acknowledgement before rechecking the account or
            # attempting the durable write. Either operation can fail.
            self._entry_receipts[attempt.record.uid] = attempt.record
            self._store_entry_receipt(attempt)
        return live

    @staticmethod
    def _approval_replaces_saved_deadline(attempt: _RedeemAttempt) -> bool:
        return (attempt.intent.approved_request and attempt.record.saved is not None and
                attempt.record.deadline == attempt.intent.source)

    @staticmethod
    def _guarded_approval_replacement(record: GrantRecord, intent: RedeemIntent) -> bool:
        return intent.approved_request and (record.entry_time_restore is not None or
                                            (record.saved is not None and record.deadline == intent.source))

    def _matches_redeem_stop(self, attempt: _RedeemAttempt, live: GrantTuple) -> bool:
        intent = attempt.intent
        return (intent.matches_rollback(live) and
                (not self._approval_replaces_saved_deadline(attempt) or sum(live) == intent.rollback_cutover))

    def _require_redeem_live(self, attempt: _RedeemAttempt, *expected: GrantTuple) -> None:
        if (self._read_redeem_live(attempt, expect_destination=expected == (attempt.intent.destination,)) not in expected or
                attempt.external is not None):
            raise BackendFailure("the live grant changed during redemption")
        self._check_current_grant_record(attempt.record)

    def _redeem_current(self, intent: RedeemIntent) -> bool:
        return self._now().timestamp() < sum(intent.destination)

    def _redeem_app_policy(self, attempt: _RedeemAttempt, preferences: dict
                           ) -> tuple[tuple[bool, tuple[str, ...]], tuple[str, ...] | None]:
        if self._redeem_current(attempt.intent):
            return self._approval_app_policy(
                attempt.record.uid, preferences, self._now().timestamp() < attempt.intent.soft_app_end,
                entry=bool(attempt.intent.desktop_entry),
            )
        return (False, blocked_targets(preferences, False)), None

    def _write_redeem_intent(self, attempt: _RedeemAttempt, intent: RedeemIntent, *,
                             revalidate_account: bool = True) -> None:
        record = attempt.record
        if revalidate_account:
            self._check_record_account(record)
        try:
            attempt.record = self._write_grant_record(record, replace(record, intent=intent))
        except GrantStoreError as error:
            try:
                observed = self._grant_store.load(record.uid, record.username)
            except GrantStoreError:
                raise RecoveryPending("redemption intent durability is uncertain") from error
            if record.intent is None and observed == record:
                raise BackendFailure("redemption intent could not be stored") from error
            if record.intent is not None and observed == replace(record, revision=record.revision + 1,
                                                                 intent=intent):
                # A failed sync can leave a new revision visible. A later
                # source retry must still publish it durably before effects.
                attempt.record = observed
                attempt.intent = intent
            raise RecoveryPending("redemption intent durability is uncertain") from error
        attempt.intent = intent

    def _write_redeem_extension(
            self, attempt: _RedeemAttempt, *,
            check_entry_time: Callable[[DailyUse | None], tuple[DailyUse, int | None]] | None = None,
    ) -> None:
        live = self._read_redeem_live(attempt)
        intent = attempt.intent
        if live == intent.source and intent.desktop_entry == "published":
            raise BackendFailure("the live grant changed after publication")
        if live == intent.source:
            self._check_unpublished_deadline(attempt)
            entry_use, entry_deadline = check_entry_time(None) if check_entry_time is not None else (None, None)
            if not intent.publication_started:
                # Keep service-bound entry reversible until its handoff is confirmed.
                self._write_redeem_intent(attempt, replace(
                    intent, publication_started=True, restore_source=intent.awaiting_handoff,
                ))
                self._require_redeem_live(attempt, intent.source)
            if check_entry_time is not None:
                try:
                    # Open counting stretches consume time while writing the
                    # intent too. Reuse the fresh sample at the dispatch clock.
                    _, entry_deadline = check_entry_time(entry_use)
                except (GrantAccountChanged, _GrantAccountInvalidated, _GrantRecordSuperseded):
                    raise
                except Exception:
                    if not attempt.publication_uncertain:
                        self._record_definite_nonpublication(attempt)
                    raise
            else:
                self._check_current_grant_record(attempt.record)
            self._check_unpublished_deadline(attempt)
            if attempt.check_handoff is not None:
                try:
                    attempt.check_handoff()
                    self._require_native_entry_limits(attempt.record.uid)
                except GrantAccountChanged:
                    self._reject_invalid_grant(attempt.record)
                except BrokerError:
                    self._record_definite_nonpublication(attempt)
                    raise
            previous_uncertainty = attempt.publication_uncertain
            attempt.publication_uncertain = True
            publication_refused = False

            def check_publication():
                nonlocal publication_refused
                try:
                    attempt.check_handoff()
                except Exception:
                    publication_refused = True
                    raise

            publication_deadline = None if previous_uncertainty else sum(intent.destination)
            if entry_deadline is not None:
                publication_deadline = min(entry_deadline, sum(intent.destination))
            try:
                bound_timer = self._guarded_approval_replacement(attempt.record, intent)
                expected = ({"expected_extension": intent.source}
                            if check_entry_time is not None or bound_timer else {})
                if intent.awaiting_handoff or bound_timer:
                    expected["require_enabled_limits"] = True
                with self._accounts.bind_grant_mutations(
                    attempt.record.uid, attempt.record.username,
                    publication_deadline=publication_deadline,
                    **expected,
                ):
                    self._write_extension(attempt.record.uid, intent.destination,
                                          readback=lambda: self._read_redeem_live(attempt),
                                          check_attempt=check_publication if attempt.check_handoff is not None else None)
            except GrantAccountChanged:
                self._reject_invalid_grant(attempt.record)
            except (_GrantAccountInvalidated, RecoveryPending):
                raise
            except NativeGrantRefused as error:
                if not previous_uncertainty:
                    attempt.publication_uncertain = False
                    self._record_definite_nonpublication(attempt)
                    if entry_deadline is not None and self._now().timestamp() >= entry_deadline:
                        raise _EntryDailyExhausted("the daily allowance ended during session entry") from error
                raise
            except Exception as error:
                if publication_refused:
                    if not previous_uncertainty:
                        attempt.publication_uncertain = False
                        self._record_definite_nonpublication(attempt)
                    raise
                # A dispatched write can land even when Set or read-back fails.
                # Preserve the destination if observed and finish the other effects.
                if self._read_redeem_live(attempt) != intent.destination:
                    if intent.approved_request and attempt.external is None:
                        raise RecoveryPending("native grant publication could not be verified") from error
                    raise
        elif live != intent.destination or attempt.external is not None:
            raise BackendFailure("the live grant changed during redemption")

    def _check_unpublished_deadline(self, attempt):
        if not attempt.publication_uncertain and not self._redeem_current(attempt.intent):
            self._record_definite_nonpublication(attempt)
            raise _UnpublishedGrantExpired("the destination expired before the timer could start", expected=True)

    def _record_definite_nonpublication(self, attempt):
        # This only journals the outcome against the bound record revision.
        # The store fence still applies, and restoration rechecks the account.
        restored = replace(attempt.intent, publication_started=False, restore_source=True)
        self._write_redeem_intent(attempt, restored, revalidate_account=False)

    def _reconcile_redeem_time_state(self, record: GrantRecord, preferences: dict, *,
                                    destination: bool | None, bridge_only: bool = False) -> None:
        transfer = record.bridge_repair or record.intent
        state = transfer.time_state
        if state is None:
            return
        uid = record.uid
        bridge_only = bridge_only or destination is None

        # An unacknowledged Set can still publish the grant. Keep configured
        # daily enforcement when the bridge started with disabled limits.
        limit_type = state.limit_type or DAILY_LIMIT_FLAG
        configured_daily = preferences["daily_time_limit_minutes"] * 60
        restoring_source = (destination is False and isinstance(transfer, RedeemIntent) and
                            (transfer.approved_request or transfer.restore_source))
        entry_bridge = isinstance(transfer, RedeemIntent) and self._guarded_approval_replacement(record, transfer)
        if restoring_source and entry_bridge and not state.limit_type:
            # Keep this bridge enabled until rollback has handed ownership to
            # the durable deferred record, even if the old timer already expired.
            restoring_source = False
        if restoring_source:
            limit_type = state.limit_type

        def restore_setting(field, current, value):
            self._check_current_grant_record(record)
            guards = {"expected": current} if entry_bridge else {}
            changed = getattr(self._accounts, f"set_{field}")(uid, value, **guards)
            if changed is not False and getattr(self._accounts, f"get_{field}")(uid) != value:
                raise BackendFailure(f"{field.replace('_', '-')} recovery verification failed")

        # Recovery leaves ActiveExtension alone. Close the temporary schedule
        # first and retain any daily enforcement while repairing the cap.
        schedule = self._accounts.get_daily_schedule(uid)
        if schedule != state.daily_schedule and (schedule == FULL_DAY_SCHEDULE or not (bridge_only or entry_bridge)):
            restore_setting("daily_schedule", schedule, state.daily_schedule)
        current_type = self._accounts.get_limit_type(uid)
        if entry_bridge:
            repair_type = current_type in (DAILY_SCHEDULE_FLAG, state.limit_type or DAILY_LIMIT_FLAG)
        else:
            repair_type = not bridge_only or current_type == DAILY_SCHEDULE_FLAG
        if current_type != limit_type and repair_type:
            if (not current_type and self._plasma_policy is not None and
                    isinstance(transfer, RedeemIntent) and transfer.approved_request and
                    not preferences["parent_control_enabled"] and self._has_logind_protected_desktop(uid)):
                # Recovery can encounter a published approval whose native
                # limits have not settled. Protect the live desktop first.
                self._set_logind_policy(uid, True)
            restore_setting("limit_type", current_type, limit_type)
        # With native limits still off, the bridge never changed the cap.
        if (bridge_only or entry_bridge) and current_type == 0:
            return
        # With a preexisting limit, an unknown publication can leave two
        # plausible caps. When the bridge enabled limits, both paths use the
        # configured daily cap.
        if (destination is None and record.bridge_repair is None and state.limit_type and
                state.daily_limit != configured_daily):
            return
        current_daily = self._accounts.get_daily_limit(uid)
        # Either recorded cap can survive partial cleanup. Leave unrelated
        # native edits alone during bridge-only repair.
        if (bridge_only or entry_bridge) and current_daily not in (state.daily_limit, configured_daily):
            return
        if destination is None and state.limit_type and state.daily_limit != configured_daily:
            destination = self._read_live_grant(uid) == transfer.destination
        daily_limit = (state.daily_limit if restoring_source or
                       (not destination and state.limit_type) else configured_daily)
        if current_daily != daily_limit:
            restore_setting("daily_limit", current_daily, daily_limit)

    def _set_redeem_strict_filter(self, record: GrantRecord, preferences: dict) -> None:
        self._check_current_grant_record(record)
        failure = self._restore_strict_snap(record.uid, preferences)
        self._set_verified_filter(record.uid, (False, blocked_targets(preferences, False)))
        if failure is not None:
            raise failure

    def _restore_grant_source_policy(self, attempt, preferences, *, keep_strict=False):
        if self._has_snap_policy:
            self._check_current_grant_record(attempt.record)
            self._sync_snap_policy(attempt.record.uid, preferences, required=False)
        previous_filter = attempt.original_filter or attempt.intent.original_filter
        intent = attempt.intent
        if attempt.keep_entry_filter and (not intent.soft_app_end or previous_filter is None):
            return  # Entry attempted only the full saved blocklist. Retry it in the child's session.
        if intent.desktop_entry and previous_filter is not None:
            # Entry can wait with its policy installed before publication.
            # Preserve an external edit, including during restart recovery.
            strict_filter = False, blocked_targets(preferences, False)
            attempted_filter = False, blocked_targets(preferences, bool(intent.soft_app_end))
            try:
                with _entry_app_operation("app-filter verification failed"):
                    current_filter = self._accounts.get_filter(attempt.record.uid)
            except _EntryAppFailure as error:
                if not attempt.keep_entry_filter:
                    raise
                record_exception(error)
                return
            if current_filter not in (previous_filter, attempted_filter, strict_filter):
                return
            if current_filter == strict_filter and attempt.entry_closure_attempted:
                return  # Entry already applied and confirmed these rules before the grant write.
        if attempt.keep_entry_filter:
            # A failed start must not retain the unissued grant's soft-app
            # permission. Attempt the full saved blocklist without making
            # restored time accounting depend on a second app write.
            self._check_current_grant_record(attempt.record)
            failure = self._restore_entry_filter(attempt.record.uid, strict_filter)
            if failure is not None:
                record_exception(failure)
            return
        # A completed entry closure needs verified launch blocks even when no
        # running app matched or the saved grant could not start.
        if (keep_strict or previous_filter is None or attempt.termination_may_have_changed_processes
                or attempt.entry_closure_attempted):
            restored_filter = False, blocked_targets(preferences, False)
        else:
            restored_filter = previous_filter
        self._check_current_grant_record(attempt.record)
        if intent.desktop_entry:
            with _entry_app_operation("session application policy could not be restored"):
                self._set_verified_filter(attempt.record.uid, restored_filter)
        else:
            self._set_verified_filter(attempt.record.uid, restored_filter)

    def _restore_unaccepted_entry(self, attempt: _RedeemAttempt, preferences: dict) -> GrantRecord:
        record, intent = attempt.record, attempt.intent
        uid = record.uid
        if self._has_snap_policy:
            self._check_current_grant_record(record)
            self._sync_snap_policy(uid, preferences, required=False)
        try:
            live = self._read_redeem_live(attempt)
            if live == intent.destination and intent.publication_started and attempt.external is None:
                try:
                    with self._accounts.bind_grant_mutations(uid, record.username, expected_extension=live):
                        self._write_extension(uid, intent.source, readback=lambda: self._read_redeem_live(attempt))
                except BackendFailure:
                    observed = self._read_redeem_live(attempt)
                    if observed == live and attempt.external is None:
                        raise
                    live = observed
                else:
                    # Successful readback already proved the source. Persist
                    # relinquishment before making another native read.
                    live = intent.source
        except BackendFailure:
            self._restore_unaccepted_entry_time(attempt, timer="unknown")
            raise
        if intent.publication_started:
            # The attempt no longer owns the timer. If an independent writer
            # later reuses the destination tuple, recovery must leave it alone.
            self._write_redeem_intent(attempt, replace(intent, publication_started=False), revalidate_account=False)
        timer = self._entry_timer_state(live)
        self._restore_unaccepted_entry_time(attempt, timer=timer)
        record, intent = attempt.record, attempt.intent

        original, applied = intent.original_filter, intent.entry_filter
        strict = False, blocked_targets(preferences, False)
        relaxed = intent.soft_app_end and applied != strict
        retry = None
        if (original is not None and applied is not None and original != applied and
                (relaxed or not intent.termination_started)):
            self._check_current_grant_record(record)
            try:
                with _entry_app_operation("session application policy could not be restored"):
                    current = self._accounts.get_filter(uid)
                    if current == applied:
                        self._set_verified_filter(uid, original, expected=current)
                    elif relaxed and current == strict:
                        # The property write can succeed while native rule
                        # activation fails. Reconcile the existing blocklist.
                        self._set_verified_filter(uid, strict, expected=current)
            except _EntryAppFailure as error:
                if attempt.publication_uncertain or live != intent.source:
                    raise
                self._require_redeem_live(attempt, intent.source)
                attempt.entry_restore_failure = error
                retry = intent.source
                emit_backend_failure(error, original=error.__cause__)
                record_exception(error)
        live = self._read_redeem_live(attempt)
        current_timer = self._entry_timer_state(live)
        if current_timer != timer:
            timer = current_timer
            self._restore_unaccepted_entry_time(attempt, timer=timer)
        record, intent = attempt.record, attempt.intent
        replacement_timer = live if timer != "inactive" else None

        def validate_restore():
            # Keep the pending record if native time changed while the
            # settlement file was flushing. Recovery can then observe it.
            observed = self._read_live_grant(uid)
            if observed != live or self._entry_timer_state(observed) != timer:
                raise RecoveryPending("the native grant changed during session entry rollback")

        return self._finish_redeem_intent(record, committed=False, source_retained=True,
                                          entry_app_retry=retry, before_replace=validate_restore,
                                          replacement_timer=replacement_timer,
                                          entry_time_restore=self._deferred_entry_time_restore(intent.time_state, timer))

    def _entry_timer_state(self, live: GrantTuple) -> Literal["active", "future", "inactive"]:
        now = self._now().timestamp()
        if not live[1] or now >= sum(live):
            return "inactive"
        return "future" if now < live[0] else "active"

    @staticmethod
    def _usable_extension_seconds(live: GrantTuple, now: int, *, remaining: int | None = None) -> int:
        if remaining is None:
            remaining = remaining_seconds(live, now)
        return remaining if live[0] <= now else 0

    @staticmethod
    def _entry_mode_waits_for_timer(record: GrantRecord) -> bool:
        state = record.entry_time_restore
        return state is not None and any(mode in (0, DAILY_SCHEDULE_FLAG) for mode in state.owned.limit_type)

    def _entry_timer_unexpired(self, live: GrantTuple) -> bool:
        return self._entry_timer_state(live) != "inactive"

    @staticmethod
    def _deferred_entry_time_restore(state: RedeemTimeState | None, timer: str) -> RedeemTimeState | None:
        if (timer in ("active", "future") and state is not None and state.owned is not None and not state.limit_type and
                (state.owned.limit_type or state.owned.daily_limit or state.owned.daily_schedule)):
            return state
        return None

    def _restore_unaccepted_entry_time(self, attempt: _RedeemAttempt, *, timer: str) -> None:
        state = attempt.intent.time_state
        if state is not None:
            self._restore_owned_time_settings(attempt.record, state, timer=timer,
                                              update=self._entry_time_writer(attempt))

    def _restore_owned_time_settings(self, record, state, *, timer, update, before_cap=None,
                                     live_daily_limit=None) -> GrantRecord:
        if timer == "future" and not state.limit_type:
            return self._hold_scheduled_entry_timer(record, state, update, live_daily_limit)
        # An unreadable timer still needs conservative bridge cleanup, but
        # provides no positive observation that the timer is currently active.
        keep_native_limits = timer != "inactive"
        cap_first = bool(state.limit_type) or (keep_native_limits and live_daily_limit is not None)
        if cap_first:
            # The full-day bridge keeps the old cap from exhausting time
            # while we restore it, before daily enforcement resumes.
            cap = state.daily_limit if state.limit_type else live_daily_limit
            record, state = self._restore_owned_time_setting(record, state, "daily_limit", cap, update)
        restore_type = state.limit_type or (DAILY_LIMIT_FLAG if keep_native_limits else 0)
        record, state = self._restore_owned_time_setting(record, state, "limit_type", restore_type, update,
                                                        require_active_extension=not state.limit_type and timer == "active",
                                                        retain_target=not restore_type)
        record, state = self._restore_owned_time_setting(record, state, "daily_schedule", state.daily_schedule, update)
        if not cap_first:
            if before_cap is not None:
                before_cap()
            record, _ = self._restore_owned_time_setting(
                record, state, "daily_limit", state.daily_limit, update, keep=keep_native_limits,
            )
        return record

    def _hold_scheduled_entry_timer(self, record, state, update, live_daily_limit) -> GrantRecord:
        uid = record.uid
        self._check_current_grant_record(record)
        if self._accounts.get_limit_type(uid) in state.owned.limit_type:
            # A scheduled timer cannot support a daily cap yet. Install the
            # safe schedule only while the observed native settings permit it.
            current = self._accounts.get_daily_schedule(uid)
            if current != FULL_DAY_SCHEDULE and current == state.daily_schedule:
                record, state = self._write_owned_time_setting(
                    record, state, "daily_schedule", FULL_DAY_SCHEDULE, expected=current, update=update,
                )
                current = self._accounts.get_daily_schedule(uid)
            if current == FULL_DAY_SCHEDULE:
                record, state = self._restore_owned_time_setting(
                    record, state, "limit_type", DAILY_SCHEDULE_FLAG, update, expected_schedule=FULL_DAY_SCHEDULE,
                )
            else:
                record, state = self._time_owner(record, state, "daily_schedule", (), update)
        else:
            record, state = self._time_owner(record, state, "limit_type", (), update)
        if DAILY_SCHEDULE_FLAG not in state.owned.limit_type:
            record, state = self._restore_owned_time_setting(record, state, "daily_schedule", state.daily_schedule, update)
        value = state.daily_limit if live_daily_limit is None else live_daily_limit
        record, _ = self._restore_owned_time_setting(record, state, "daily_limit", value, update,
                                                      keep=live_daily_limit is None)
        return record

    def _restore_grant_source(self, attempt, preferences, live):
        intent = attempt.intent
        if intent.publication_started and attempt.record.saved is not None:
            if self._approval_replaces_saved_deadline(attempt):
                try:
                    self._restore_saved_approval_timer(attempt, live)
                except (GrantAccountChanged, _GrantAccountInvalidated, _GrantRecordSuperseded):
                    raise
                except Exception:
                    self._set_redeem_strict_filter(attempt.record, preferences)
                    raise
            else:
                self._stop_failed_activation(attempt, live)
        else:
            self._require_redeem_live(attempt, intent.source, intent.destination)
            if live == intent.destination:
                self._write_extension(attempt.record.uid, intent.source,
                                      readback=lambda: self._read_redeem_live(attempt))
            self._require_redeem_live(attempt, intent.source)
        record = attempt.record
        self._reconcile_redeem_time_state(record, preferences, destination=False)
        retry = None
        try:
            self._restore_grant_source_policy(attempt, preferences)
        except _EntryAppFailure as error:
            if not (intent.desktop_entry == "pending" and not intent.publication_started and
                    not attempt.publication_uncertain and live == intent.source):
                raise
            # Source accounting is complete. Check it again independently of
            # the app fault before recording the retry alongside the balance.
            self._require_redeem_live(attempt, intent.source)
            attempt.entry_restore_failure = error
            retry = intent.source
            emit_backend_failure(error, original=error.__cause__)
            record_exception(error)
        time_restore = self._deferred_approval_limit_restore(attempt, preferences)
        result = self._finish_redeem_intent(record, committed=False, source_retained=True,
                                           entry_app_retry=retry, entry_time_restore=time_restore)
        if self._approval_replaces_saved_deadline(attempt) and result.entry_time_restore is not None:
            # The restored deadline may have started or expired during approval.
            result = self._reconcile_grant_locked(self._check_record_account(result), result)
        return result

    def _deferred_approval_limit_restore(self, attempt, preferences) -> RedeemTimeState | None:
        record, intent = attempt.record, attempt.intent
        snapshot = intent.time_state
        if not self._guarded_approval_replacement(record, intent) or snapshot is None or snapshot.limit_type:
            return None
        deferred = record.entry_time_restore or replace(snapshot, owned=TimeSettingOwnership())
        previous_cap = snapshot.daily_limit
        original_cap = deferred.daily_limit if previous_cap in deferred.owned.daily_limit else previous_cap
        current_type = self._accounts.get_limit_type(record.uid)
        current_cap = self._accounts.get_daily_limit(record.uid)
        configured_cap = preferences["daily_time_limit_minutes"] * 60
        # A different writer can replace the mode or the cap independently.
        owned = replace(deferred.owned, limit_type=(DAILY_LIMIT_FLAG,) if current_type == DAILY_LIMIT_FLAG else (),
                        daily_limit=(current_cap,) if current_cap == configured_cap != original_cap else ())
        return replace(deferred, daily_limit=original_cap, owned=owned)

    def _restore_saved_approval_timer(self, attempt, live):
        source = attempt.intent.source
        stopped = self._stop_failed_activation(attempt, live, previous_deadline=True)
        if stopped == source or not self._entry_timer_unexpired(source):
            return
        # The original deadline kept elapsing while it was replaced.
        try:
            with self._accounts.bind_grant_mutations(
                attempt.record.uid, attempt.record.username,
                expected_extension=stopped, publication_deadline=sum(source), require_enabled_limits=True,
            ):
                self._require_redeem_live(attempt, stopped)
                self._write_extension(attempt.record.uid, source, readback=lambda: self._read_redeem_live(attempt))
        except NativeGrantRefused:
            if self._entry_timer_unexpired(source):
                raise
            self._require_redeem_live(attempt, stopped)

    def _stop_failed_activation(self, attempt, live, *, previous_deadline=False):
        intent = attempt.intent
        if previous_deadline and live == intent.source and intent.rollback_cutover is not None:
            return live  # Recovery already restored the original tuple.
        issued_at, duration = intent.destination
        destination_end = issued_at + duration
        now = self._now().timestamp()
        cutover = intent.rollback_cutover
        if cutover is None or (live == intent.destination and cutover < destination_end and now >= cutover):
            margin = TRANSFER_MARGIN_SECONDS if live == intent.destination else 0
            cutover = min(destination_end, max(issued_at, int(now) + margin))
            self._write_redeem_intent(attempt, replace(intent, rollback_cutover=cutover))
            intent = attempt.intent
        live = self._read_redeem_live(attempt)
        if live == intent.destination and cutover < destination_end:
            remaining = cutover - self._now().timestamp()
            if remaining <= 0 or cutover <= issued_at:
                raise RecoveryPending("activation rollback cutover is no longer current")
            deadline = self._monotonic() + remaining
            stopped = (issued_at, cutover - issued_at)
            self._check_current_grant_record(attempt.record)
            with self._accounts.bind_grant_mutations(attempt.record.uid, attempt.record.username,
                                                      expected_extension=live, require_enabled_limits=previous_deadline):
                self._write_extension(attempt.record.uid, stopped, deadline=deadline, wall_deadline=cutover,
                                      readback=lambda: self._read_redeem_live(attempt))
            self._wait_for_pause_boundary(cutover, deadline)
        elif self._matches_redeem_stop(attempt, live):
            self._wait_for_pause_boundary(sum(live), None)
        live = self._read_redeem_live(attempt)
        if previous_deadline and live == intent.source and attempt.external is None:
            return live
        if (attempt.external is not None or (live != intent.source and not self._matches_redeem_stop(attempt, live)) or
                remaining_seconds(live, int(self._now().timestamp()))):
            raise RecoveryPending("activation rollback is awaiting a verified stop")
        return live

    @staticmethod
    def _replacing_entry_timer(attempt: _RedeemAttempt) -> bool:
        return attempt.intent.approved_request and attempt.record.entry_time_restore is not None

    def _adopt_entry_time_settings(self, attempt: _RedeemAttempt, preferences: dict, timer: GrantTuple) -> None:
        # The approval commits the configured cap and ends the temporary
        # schedule. Keep the old ownership record until all effects are verified
        # so a restart can finish these same guarded writes.
        state = attempt.record.entry_time_restore
        uid = attempt.record.uid

        def validate():
            self._check_current_grant_record(attempt.record)
            if self._read_live_grant(uid) != timer:
                raise RecoveryPending("native timer changed while retiring the temporary schedule")
            if self._accounts.get_limit_type(uid) == 0:
                raise RecoveryPending("native limits were disabled while retiring the temporary schedule")

        cap = preferences["daily_time_limit_minutes"] * 60
        current_cap = self._accounts.get_daily_limit(uid)
        if current_cap != cap:
            validate()
            if (not self._accounts.set_daily_limit(uid, cap, expected=current_cap) or
                    self._accounts.get_daily_limit(uid) != cap):
                raise BackendFailure("daily-limit verification failed")

        schedule = self._accounts.get_daily_schedule(uid)
        limit_type = self._accounts.get_limit_type(uid)
        if limit_type == DAILY_SCHEDULE_FLAG and limit_type in state.owned.limit_type:
            validate()
            if (not self._accounts.set_limit_type(uid, DAILY_LIMIT_FLAG, expected=limit_type,
                                                 expected_schedule=schedule) or
                    self._accounts.get_limit_type(uid) != DAILY_LIMIT_FLAG):
                raise BackendFailure("limit-type verification failed")
        if schedule in state.owned.daily_schedule:
            validate()
            if (self._accounts.set_daily_schedule(uid, state.daily_schedule, expected=schedule) and
                    self._accounts.get_daily_schedule(uid) != state.daily_schedule):
                raise BackendFailure("daily-schedule verification failed")
        validate()

    @staticmethod
    def _source_grant_write_unresolved(attempt):
        intent = attempt.intent
        return (intent.approved_request and attempt.publication_uncertain and not intent.restore_source and
                intent.time_state is not None and not intent.time_state.limit_type)

    def _repair_redeem_destination(self, attempt: _RedeemAttempt, correlation_id: str) -> None:
        self._require_redeem_live(attempt, attempt.intent.destination)
        intent, record = attempt.intent, attempt.record
        preferences = self._redeem_preferences(record)
        self._reconcile_redeem_time_state(record, preferences, destination=True)
        if (self._guarded_approval_replacement(record, intent) and self._accounts.get_limit_type(record.uid) == 0):
            raise RecoveryPending("native limits were disabled during approval recovery")
        if intent.desktop_entry and not self._redeem_current(intent):
            return  # Account for the published grant without changing policy after expiry.
        desired_filter, patterns = self._redeem_app_policy(attempt, preferences)
        if self._redeem_preferences(record) != preferences:
            raise AccessDenied("preferences changed during redemption recovery")
        self._require_redeem_live(attempt, intent.destination)
        applied_filter = None
        if self._redeem_current(intent):
            snap_failure = None
            if intent.desktop_entry and patterns is not None:
                # Recover a published entry whose soft-app time has ended.
                # Restore independent blocks even if one Snap is unavailable.
                snap_failure = self._restore_strict_snap(record.uid, preferences)
            else:
                self._sync_snap_policy(record.uid, preferences)
            if not intent.desktop_entry:
                self._set_verified_filter(record.uid, desired_filter)
            else:
                expected = self._entry_policy_for_recovery(attempt, preferences, desired_filter)
                if expected is not None and not self._set_verified_filter(record.uid, desired_filter, expected=expected):
                    raise Stale("application policy changed during session entry")
            applied_filter = desired_filter
            if patterns is not None:
                if intent.desktop_entry:
                    def check_entry():
                        self._check_redeem_entry(attempt, preferences, desired_filter, intent.destination)

                    self._terminate_redeem_entry_apps(attempt, desired_filter[1], patterns,
                                                      correlation_id, intent.destination, check_entry,
                                                      snap_failure=snap_failure)
                else:
                    self._terminate_approval_apps(record.uid, desired_filter[1], patterns, correlation_id,
                                                  redeem=attempt, expected=(intent.destination,))
        self._complete_redeem_effects(attempt, applied_filter)
        if intent.desktop_entry and self._redeem_current(intent):
            self._check_redeem_entry(attempt, preferences, desired_filter, intent.destination)

    def _close_apps_at_handoff(self, attempt: _RedeemAttempt, correlation_id: str) -> None:
        record, intent = attempt.record, attempt.intent
        self._require_redeem_live(attempt, intent.destination)
        preferences = self._redeem_preferences(record)
        desired_filter, patterns = self._approval_app_policy(record.uid, preferences, False, entry=True)
        attempt.check_handoff()
        snap_failure = self._restore_strict_snap(record.uid, preferences)
        failure = None
        try:
            with _entry_app_operation("session application policy could not be restored"):
                expected = self._entry_policy_for_recovery(attempt, preferences, desired_filter)
        except _EntryAppFailure as error:
            failure = error
        else:
            if expected is not None:
                attempt.check_handoff()
                failure = self._restore_entry_filter(record.uid, desired_filter, expected=expected,
                                                     check_attempt=attempt.check_handoff)

        def check_entry():
            expected_filter = desired_filter if failure is None else None
            self._check_redeem_entry(attempt, preferences, expected_filter, intent.destination)

        if patterns is not None:
            self._terminate_redeem_entry_apps(attempt, desired_filter[1], patterns, correlation_id,
                                              intent.destination, check_entry, filter_failure=failure,
                                              snap_failure=snap_failure, close_after_expiry=True)
        if failure is not None:
            raise failure
        if snap_failure is not None:
            raise snap_failure
        check_entry()

    def _entry_policy_for_recovery(self, attempt, preferences, desired_filter) -> tuple[bool, tuple[str, ...]] | None:
        """Allow recovery to tighten an installed soft-app policy it still owns."""
        current = self._accounts.get_filter(attempt.record.uid)
        if current == desired_filter:
            return None
        original = attempt.intent.entry_filter or (False, blocked_targets(preferences, bool(attempt.intent.soft_app_end)))
        if current != original:
            raise Stale("application policy changed during session entry")
        return current

    def _check_redeem_entry(self, attempt, preferences, desired_filter, expected_grant) -> None:
        failure = None
        try:
            self._check_entry_app_policy(attempt.record.uid, preferences, desired_filter)
        except _EntryAppFailure as error:
            failure = error
        self._require_redeem_live(attempt, expected_grant)
        if failure is not None:
            raise failure

    def _store_entry_receipt(self, attempt: _RedeemAttempt) -> None:
        uid = attempt.record.uid
        published = replace(attempt.intent, desktop_entry="published", restore_source=False)
        try:
            try:
                self._write_redeem_intent(attempt, published)
            except RecoveryPending:
                # Retain the positive acknowledgement across a transient
                # journal failure without sampling or reissuing the timer.
                self._write_redeem_intent(attempt, published)
        except Exception as error:
            # The verified grant can already be running. Remove the owned
            # time bridge without changing the timer or app policy.
            record = attempt.record
            try:
                self._check_current_grant_record(record)
                preferences = self._load_request_preferences(uid)
                self._reconcile_redeem_time_state(record, preferences, destination=True, bridge_only=True)
            except GrantAccountChanged:
                self._entry_receipts.pop(uid, None)
                self._reject_invalid_grant(record)
            except Exception as cleanup_error:
                if isinstance(cleanup_error, (_GrantAccountInvalidated, _GrantRecordSuperseded)):
                    self._entry_receipts.pop(uid, None)
                record_exception(cleanup_error)
            if isinstance(error, RecoveryPending):
                raise _EntryReceiptPending("desktop entry receipt could not be stored") from error
            raise
        finally:
            # A failed sync may leave the exact successor visible. Keep its
            # revision, unless a durable write or account invalidation cleared it.
            if uid in self._entry_receipts:
                self._entry_receipts[uid] = attempt.record

    def _terminate_redeem_entry_apps(self, attempt, targets, patterns, correlation_id, expected_grant, check_entry,
                                    *, filter_failure=None, snap_failure=None, close_after_expiry=False):
        failure = filter_failure
        if failure is None:
            failure = self._confirm_blocked(attempt.record.uid, targets, patterns)
        failure = failure or snap_failure
        targets = self._closure_targets(targets, failure)
        with _entry_app_operation("blocked applications could not be stopped"):
            self._preflight_blocked_apps(attempt.record.uid, targets, patterns)

        def verify_entry():
            nonlocal failure
            try:
                check_entry()
            except _EntryAppFailure as error:
                failure = failure or error

        self._terminate_approval_apps(attempt.record.uid, targets, patterns, correlation_id,
                                      redeem=attempt, expected=(expected_grant,), check_entry=verify_entry,
                                      close_after_expiry=close_after_expiry)
        if failure is not None:
            failure.closure_completed = filter_failure is None and snap_failure is not None
            raise failure

    def _complete_redeem_effects(
            self, attempt: _RedeemAttempt,
            applied_filter: tuple[bool, tuple[str, ...]] | None,
    ) -> None:
        self._require_redeem_live(attempt, attempt.intent.destination)
        intent = attempt.intent
        if (intent.activate_child_extension and attempt.requires_child_extension and
                self._redeem_current(intent)):
            if self._extensions is None:
                raise BackendFailure("extension management is unavailable")
            try:
                self._extensions.set_enabled(attempt.record.uid, True, recover_global_switch=True)
            except Exception:
                if intent.approved_request:
                    self._write_redeem_intent(attempt, replace(intent, restore_source=True))
                raise
            self._require_redeem_live(attempt, intent.destination)
            if self._replacing_entry_timer(attempt):
                # Once activation succeeds, recovery can finish retiring the
                # old bridge even after writing only some of its settings.
                self._write_redeem_intent(attempt, replace(intent, activate_child_extension=False))
        preferences = self._redeem_preferences(attempt.record)
        if self._replacing_entry_timer(attempt):
            self._adopt_entry_time_settings(attempt, preferences, intent.destination)
        if not self._redeem_current(intent) and not intent.awaiting_handoff:
            strict_filter = False, blocked_targets(preferences, False)
            if applied_filter != strict_filter:
                if not intent.desktop_entry or self._accounts.get_filter(attempt.record.uid) == applied_filter:
                    self._set_redeem_strict_filter(attempt.record, preferences)
        if (self._guarded_approval_replacement(attempt.record, intent) and
                self._accounts.get_limit_type(attempt.record.uid) == 0):
            raise RecoveryPending("native limits were disabled during approval")
        # Validate eligibility before the final live read. A replacement
        # during that validation must still enter tuple recovery.
        if self._read_redeem_live(attempt) != intent.destination:
            raise BackendFailure("the live grant changed before redemption committed")
        if applied_filter is not None and intent.soft_app_end and self._has_snap_policy:
            def verify(_check):
                self._require_redeem_live(attempt, intent.destination)
                self._verify_snap_grant(attempt.record.uid, preferences, applied_filter, intent.destination)

            try:
                with _entry_app_operation("session application policy could not be restored"):
                    self._sync_snap_policy(attempt.record.uid, preferences, soft_end=intent.soft_app_end, verify=verify,
                                           check_attempt=attempt.check_handoff)
            except Exception:
                if intent.approved_request:
                    self._write_redeem_intent(attempt, replace(attempt.intent, restore_source=True))
                raise

    def _restore_redeem_attempt(self, attempt: _RedeemAttempt) -> None:
        preferences = self._redeem_preferences(attempt.record)
        try:
            live = self._read_redeem_live(attempt)
        except BackendFailure:
            # A time read failure leaves publication uncertain. Remove the
            # bridge and keep full app policy until recovery verifies the tuple.
            live = None
        record = attempt.record
        intent = attempt.intent
        unknown = live is None or (live == intent.source and self._source_grant_write_unresolved(attempt))
        destination = None if unknown else live == intent.destination
        repair_filter = True
        try:
            self._reconcile_redeem_time_state(record, preferences, destination=destination,
                                              bridge_only=intent.desktop_entry == "published" and not destination)
        except (GrantAccountChanged, _GrantAccountInvalidated, _GrantRecordSuperseded):
            repair_filter = False
            raise
        finally:
            current = self._redeem_current(intent)
            if repair_filter and intent.desktop_entry != "published":
                if destination and self._guarded_approval_replacement(record, intent):
                    self._set_redeem_strict_filter(record, preferences)
                elif not current or not destination:
                    self._restore_grant_source_policy(
                        attempt, preferences, keep_strict=live != intent.source or not current or unknown,
                    )

    def _apply(self, target_uid: int,
               preferences: dict, desired_filter: tuple[bool, tuple[str, ...]],
               extension: tuple[int, int], correlation_id: str,
               termination_patterns: tuple[str, ...] | None = None,
               *, admit: Callable[[], bool],
               activate_child_extension: bool = False,
               redeem: _RedeemAttempt | None = None,
               soft_app_end: int = 0,
               verify_account: Callable[[], object] = lambda: None) -> bool:
        old_limit_type = old_daily_limit = old_daily_schedule = old_filter = old_extension = None
        snapshot_complete = False
        added_logind_policy = False
        termination_may_have_changed_processes = False
        gated_entry = redeem is not None and redeem.intent.desktop_entry
        entry_filter_failure = None

        def check_account():
            if redeem is not None:
                self._check_current_grant_record(redeem.record)
            elif self._has_snap_policy:
                verify_account()

        def check_entry():
            expected_filter = None if entry_filter_failure is not None else desired_filter
            self._check_redeem_entry(redeem, preferences, expected_filter, redeem.intent.source)

        def check_entry_time(use: DailyUse | None = None) -> tuple[DailyUse, int | None]:
            if use is None:
                use = self._read_daily_use(target_uid)
            failure = None
            try:
                check_entry()
            except _EntryAppFailure as error:
                failure = error
            now = self._now()
            remaining = self._daily_remaining(preferences, use, now)
            if not remaining:
                raise _EntryDailyExhausted("the daily allowance ended during session entry")
            if redeem.intent.awaiting_handoff and old_limit_type:
                self._require_native_entry_limits(target_uid)
            if failure is not None:
                raise failure
            deadline = int(now.timestamp()) + remaining if use.open_since is not None else None
            return use, deadline

        def prepare_time():
            LOG.info("core.034", request=correlation_id)
            if redeem is not None and redeem.intent.awaiting_handoff:
                self._prepare_entry_time_state(redeem, RedeemTimeState(
                    old_limit_type, old_daily_limit, old_daily_schedule, TimeSettingOwnership(),
                ), desired_daily_limit)
                return
            self._prepare_time_state(
                target_uid, old_limit_type or DAILY_LIMIT_FLAG, desired_daily_limit,
                check_account=check_account,
            )

        try:
            if (activate_child_extension and self._extensions is None and
                    (redeem is None or self._redeem_current(redeem.intent))):
                raise BackendFailure("extension management is unavailable")
            # Capture every reversible value before the first write. A read
            # failure here has made no state change, so it needs public error
            # translation but must not attempt a partial rollback.
            old_limit_type = self._accounts.get_limit_type(target_uid)
            old_daily_limit = self._accounts.get_daily_limit(target_uid)
            old_daily_schedule = self._accounts.get_daily_schedule(target_uid)
            if gated_entry:
                try:
                    with _entry_app_operation("app-filter verification failed"):
                        old_filter = self._accounts.get_filter(target_uid)
                except _EntryAppFailure as error:
                    entry_filter_failure = error
            else:
                old_filter = self._accounts.get_filter(target_uid)
            if redeem is None:
                old_extension = self._accounts.get_extension(target_uid)
            elif self._read_redeem_live(redeem) != redeem.intent.source:
                raise Stale("grant changed while preparing the redemption")
            desired_daily_limit = preferences["daily_time_limit_minutes"] * 60
            # Cancellation or validation failure before admission made no
            # changes. In particular, it must not trigger rollback writes.
            if not admit():
                return False
            if (old_limit_type == 0 and self._plasma_policy is not None and
                    not preferences["parent_control_enabled"] and self._has_logind_protected_desktop(target_uid)):
                # The station can enable native limits with the saved switch
                # off. Install protection before the approval enables them.
                added_logind_policy = target_uid not in self._logind_policy_owners()
                self._set_logind_policy(target_uid, True)
            initialize_time = old_limit_type == 0 or old_daily_limit != desired_daily_limit
            if redeem is not None:
                if self._read_redeem_live(redeem) != redeem.intent.source:
                    raise Stale("grant changed while preparing the redemption")
                if redeem.record.intent is None:
                    redeem.original_filter = old_filter
                time_state = redeem.intent.time_state
                if old_limit_type and self._replacing_entry_timer(redeem):
                    # Existing limits can carry the replacement. Set the cap
                    # and retire the old bridge after activation succeeds.
                    initialize_time = False
                if time_state is None and initialize_time and not redeem.intent.awaiting_handoff:
                    time_state = RedeemTimeState(old_limit_type, old_daily_limit, old_daily_schedule)
                if time_state is not None:
                    initialize_time = True
                    old_limit_type = time_state.limit_type
                    old_daily_schedule = time_state.daily_schedule
                # Rewrite even an existing intent before new effects. An
                # earlier failure may have published it without syncing it.
                original_filter = (redeem.original_filter if redeem.record.intent is None
                                   else redeem.intent.original_filter)
                entry_filter = desired_filter if redeem.intent.awaiting_handoff and entry_filter_failure is None else None
                self._write_redeem_intent(redeem, replace(redeem.intent, time_state=time_state,
                                                          original_filter=original_filter, entry_filter=entry_filter))
                self._require_redeem_live(redeem, redeem.intent.source)
            snapshot_complete = True
            if self._has_snap_policy and not gated_entry:
                check_account()
                self._sync_snap_policy(target_uid, preferences)
            if initialize_time and not gated_entry:
                prepare_time()
            if redeem is not None:
                self._require_redeem_live(redeem, redeem.intent.source, extension)
                if not self._redeem_current(redeem.intent):
                    desired_filter = False, blocked_targets(preferences, False)
                    termination_patterns = None
            LOG.info("core.035", request=correlation_id)
            snap_failure = None
            if gated_entry:
                if redeem.check_handoff is not None:
                    redeem.check_handoff()
                snap_failure = self._restore_strict_snap(target_uid, preferences)
                if entry_filter_failure is None:
                    if redeem.check_handoff is not None and self._has_snap_policy:
                        redeem.check_handoff()
                    if redeem.intent.awaiting_handoff:
                        try:
                            entry_filter_failure = self._restore_entry_filter(
                                target_uid, desired_filter, expected=redeem.intent.original_filter,
                                check_attempt=redeem.check_handoff,
                            )
                        except Stale:
                            # The guarded write was refused before dispatch.
                            self._write_redeem_intent(redeem, replace(redeem.intent, entry_filter=None))
                            raise
                    else:
                        entry_filter_failure = self._restore_entry_filter(target_uid, desired_filter)
            else:
                self._set_verified_filter(target_uid, desired_filter)
            if termination_patterns is not None:
                if gated_entry:
                    self._terminate_redeem_entry_apps(redeem, desired_filter[1], termination_patterns,
                                                      correlation_id, redeem.intent.source, check_entry_time,
                                                      filter_failure=entry_filter_failure, snap_failure=snap_failure)
                else:
                    termination_may_have_changed_processes = True
                    terminated = self._terminate_approval_apps(
                        target_uid, desired_filter[1], termination_patterns, correlation_id, redeem=redeem,
                        expected=() if redeem is None else (redeem.intent.source, extension),
                    )
                    termination_may_have_changed_processes = terminated > 0
            if entry_filter_failure is not None:
                raise entry_filter_failure
            if snap_failure is not None:
                raise snap_failure
            LOG.info("core.038", request=correlation_id)
            if redeem is not None:
                if gated_entry:
                    check_entry()
                    # Keep the temporary time settings out of the enforcement
                    # wait and app closure. They are needed only for publication.
                    if initialize_time:
                        prepare_time()
                self._write_redeem_extension(redeem, check_entry_time=check_entry_time if gated_entry else None)
                self._require_redeem_live(redeem, extension)
                if initialize_time:
                    if self._guarded_approval_replacement(redeem.record, redeem.intent):
                        self._reconcile_redeem_time_state(redeem.record, preferences, destination=True)
                    else:
                        self._finalize_time_state(
                            target_uid, old_limit_type or DAILY_LIMIT_FLAG, old_daily_schedule,
                            check_account=check_account,
                            handoff=redeem if redeem.intent.awaiting_handoff else None,
                        )
                self._complete_redeem_effects(redeem, desired_filter)
            else:
                if initialize_time:
                    self._finish_time_state(
                        target_uid, old_limit_type or DAILY_LIMIT_FLAG, old_daily_schedule, extension,
                    )
                else:
                    self._write_extension(target_uid, extension)
                if self._accounts.get_extension(target_uid) != extension:
                    raise BackendFailure("extension verification failed")
                # Activation follows the verified grant so it cannot enforce
                # the old exhausted balance.
                if activate_child_extension:
                    self._extensions.set_enabled(target_uid, True, recover_global_switch=True)
                if soft_app_end and self._has_snap_policy:
                    def verify(_check):
                        check_account()
                        self._verify_snap_grant(target_uid, preferences, desired_filter, extension)

                    self._sync_snap_policy(target_uid, preferences, soft_end=soft_app_end, verify=verify)
            self._observe_grant(target_uid, *extension)
            return True
        except Exception as error:
            if isinstance(error, GrantAccountChanged) and redeem is not None:
                self._reject_invalid_grant(redeem.record)
            if isinstance(error, (_GrantAccountInvalidated, _GrantRecordSuperseded, _EntryReceiptPending)):
                raise
            public_error = error if isinstance(error, BrokerError) else BackendFailure(
                "account update failed", expected=isinstance(error, ChildExtensionSessionLost))
            emit_backend_failure(public_error, original=error)
            # Preserve the primary failure even if rollback raises a different
            # error with an explicit cause that hides the original context.
            record_exception(error)
            if not snapshot_complete:
                LOG.warning("core.039", request=correlation_id, error_type=error_code(error))
            elif redeem is not None and not redeem.intent.awaiting_handoff:
                if gated_entry and isinstance(error, _EntryAppFailure) and not redeem.intent.publication_started:
                    redeem.keep_entry_filter = True
                # Definite nonpublication already has a durable source repair
                # intent. Its caller settles that intent once, including apps.
                if not (gated_entry and redeem.intent.restore_source and not redeem.intent.publication_started and
                        not redeem.publication_uncertain and isinstance(error, (NativeGrantRefused, _UnpublishedGrantExpired))):
                    try:
                        self._restore_redeem_attempt(redeem)
                    except GrantAccountChanged:
                        self._reject_invalid_grant(redeem.record)
                    except (_GrantAccountInvalidated, _GrantRecordSuperseded, RecoveryPending):
                        raise
                    except Exception as rollback_error:
                        failure = RollbackFailure("redemption rollback could not be verified")
                        emit_backend_failure(failure, original=rollback_error)
                        LOG.critical("core.041", request=correlation_id)
                        raise failure from rollback_error
            elif redeem is None and termination_may_have_changed_processes:
                # A killed process cannot be restored. Keep the canonical
                # hard+soft block filter active and restore the time state.
                self._restore_after_termination(
                    target_uid, old_limit_type, old_daily_limit, desired_filter,
                    old_extension, old_daily_schedule, correlation_id,
                )
            elif redeem is None:
                self._restore(
                    target_uid, old_limit_type, old_daily_limit, old_filter,
                    old_extension, old_daily_schedule, correlation_id,
                )
            if added_logind_policy:
                try:
                    # A reply may have been lost after policy activation.
                    # Restore its prior state only after confirming no limits.
                    if not self._screen_time_limits_enabled(target_uid, False):
                        self._set_logind_policy(target_uid, False)
                except BackendFailure as rollback_error:
                    failure = RollbackFailure("desktop system-bus policy rollback could not be verified")
                    emit_backend_failure(failure, original=rollback_error)
                    raise failure from rollback_error
            if public_error is error:
                raise
            raise public_error from error

    def _restore_after_termination(
            self, target_uid: int, old_limit_type: int, old_daily_limit: int,
            desired_filter, old_extension, old_daily_schedule, correlation_id: str) -> None:
        try:
            LOG.warning("core.040", request=correlation_id)
            self._write_time_state(
                target_uid, old_limit_type, old_daily_limit, old_daily_schedule, old_extension,
            )
            self._accounts.set_filter(target_uid, desired_filter)
            if (self._accounts.get_extension(target_uid) != old_extension or
                    self._accounts.get_filter(target_uid) != desired_filter or
                    self._accounts.get_limit_type(target_uid) != old_limit_type or
                    self._accounts.get_daily_limit(target_uid) != old_daily_limit or
                    self._accounts.get_daily_schedule(target_uid) != old_daily_schedule):
                raise RuntimeError("post-termination rollback read-back mismatch")
        except Exception as error:
            failure = RollbackFailure("account rollback after app termination could not be verified")
            emit_backend_failure(failure, original=error)
            LOG.critical("core.041", request=correlation_id)
            raise failure from error

    def _restore(self, target_uid: int, old_limit_type: int, old_daily_limit: int,
                 old_filter, old_extension, old_daily_schedule,
                 correlation_id: str | None) -> None:
        try:
            if correlation_id is None:
                LOG.warning("core.parent-control-rollback")
            else:
                LOG.warning("core.042", request=correlation_id)
            self._write_time_state(
                target_uid, old_limit_type, old_daily_limit, old_daily_schedule, old_extension,
            )
            self._accounts.set_filter(target_uid, old_filter)
            if (self._accounts.get_extension(target_uid) != old_extension or
                    self._accounts.get_filter(target_uid) != old_filter or
                    self._accounts.get_limit_type(target_uid) != old_limit_type or
                    self._accounts.get_daily_limit(target_uid) != old_daily_limit or
                    self._accounts.get_daily_schedule(target_uid) != old_daily_schedule):
                raise RuntimeError("rollback read-back mismatch")
        except Exception as error:
            failure = RollbackFailure("account rollback could not be verified")
            emit_backend_failure(failure, original=error)
            if correlation_id is None:
                LOG.critical("core.parent-control-rollback-failed")
            else:
                LOG.critical("core.041", request=correlation_id)
            raise failure from error
