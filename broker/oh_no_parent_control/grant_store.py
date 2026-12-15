"""Broker-private, per-child saved time and grant-transfer records.

Each managed child has at most one record, ``grants/<uid>.json``. It is bound
to the account's UID and username and carries a revision that changes on every
write, including clears. Callers serialize writers under the broker transaction
lock; the store keeps each replacement atomic and refuses stale revisions.
Errors are typed and never name the account, so callers can log them safely.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
import stat
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal

from common.oh_no_parent_control_ui.diagnostic_events import record_exception

from .config import UINT32_MAX
from .data_migration import (
    GRANTS_DIRECTORY, UID_RECORD_RE, MigrationError, _StateRecordReplaced, _atomic_write, _fsync_directory, _read_record,
)
from .preferences import MAX_DAILY_LIMIT_MINUTES

FORMAT_VERSION = 2
UINT64_MAX = 2 ** 64 - 1
MAX_USERNAME_LENGTH = 256
_V1_MAX_GRANT_SECONDS = 24 * 60 * 60
MAX_CREDIT_SECONDS = 24 * 60 * 60
"""Running and paused credit share a limit that leaves room for a full daily allowance."""
MAX_SAVED_SECONDS = MAX_CREDIT_SECONDS

GrantTuple = tuple[int, int]
"""An ``ActiveExtension`` value: issuance epoch seconds and duration seconds."""
EntryAppPolicy = Literal["strict", "hard", "snap"]


class GrantStoreError(RuntimeError):
    """The record is unsupported, corrupt, unsafe, stale or cannot be stored."""


class GrantAccountError(GrantStoreError):
    """The record no longer belongs to the live account with this UID."""

    def __init__(self, message: str, *, record: GrantRecord | None = None):
        super().__init__(message)
        self.record = record


@dataclass(frozen=True)
class FixedGrant:
    """The last fixed tuple, its soft-app end time and its maximum credit.

    ``soft_app_end`` is epoch seconds, 0 when the grant has no soft-app time.
    ``credit_seconds`` is None before a legacy sample.
    """
    grant: GrantTuple
    soft_app_end: int = 0
    ended_by_pause: bool = False
    credit_seconds: int | None = None


@dataclass(frozen=True)
class SavedBalance:
    """Saved one-time grant seconds and the soft-app seconds kept with them."""
    seconds: int
    soft_app_seconds: int = 0


@dataclass(frozen=True)
class PauseIntent:
    """End ``source`` at ``destination`` before committing ``saved``."""
    source: GrantTuple
    destination: GrantTuple
    saved: SavedBalance


@dataclass(frozen=True)
class TimeSettingOwnership:
    """Native values still owned by a guarded write, including a pending transition."""
    limit_type: tuple[int, ...] = ()
    daily_limit: tuple[int, ...] = ()
    daily_schedule: tuple[tuple[int, int], ...] = ()


@dataclass(frozen=True)
class RedeemTimeState:
    """Original native time settings when redemption needs the time-state bridge."""
    limit_type: int
    daily_limit: int
    daily_schedule: tuple[int, int]
    owned: TimeSettingOwnership | None = None


@dataclass(frozen=True)
class RedeemIntent:
    """Start or replace a running grant with the verified destination and soft-app end time."""
    source: GrantTuple
    destination: GrantTuple
    soft_app_end: int
    record_fixed: bool
    termination_started: bool = False
    activate_child_extension: bool = False
    time_state: RedeemTimeState | None = None
    fixed_credit_seconds: int | None = None
    approved_request: bool = False
    publication_started: bool = False
    restore_source: bool = False
    original_filter: tuple[bool, tuple[str, ...]] | None = None
    rollback_cutover: int | None = None
    desktop_entry: Literal["pending", "published", "handoff"] | None = None
    entry_filter: tuple[bool, tuple[str, ...]] | None = None

    @property
    def awaiting_handoff(self) -> bool:
        return self.desktop_entry == "handoff"

    def matches_rollback(self, live: GrantTuple) -> bool:
        return (self.rollback_cutover is not None and live[0] == self.destination[0] and
                bool(live[1]) and sum(live) <= self.rollback_cutover)


@dataclass(frozen=True)
class BridgeRepair:
    """Native time repair left after a redemption has been withdrawn."""
    destination: GrantTuple
    time_state: RedeemTimeState
    live_daily_limit: int | None = None


@dataclass(frozen=True)
class DailyCreditEdit:
    daily_limit_minutes: int
    credit_seconds: int
    previous_native_limit: int | None = None
    destination: GrantTuple | None = None
    publication_started: bool = False
    clear_verified: bool = False
    daily_undo: str | None = None
    entry_previous_type: int | None = None


@dataclass(frozen=True)
class GrantRecord:
    """Revision 0 means that no record has been written for this UID."""
    uid: int
    username: str
    revision: int = 0
    fixed: FixedGrant | None = None
    saved: SavedBalance | None = None
    intent: PauseIntent | RedeemIntent | None = None
    bridge_repair: BridgeRepair | None = None
    legacy_saved: bool = False
    deadline: GrantTuple | None = None
    deadline_soft_app_end: int = 0
    daily_credit_edit: DailyCreditEdit | None = None
    entry_app_retry: GrantTuple | None = None
    entry_app_retry_session: tuple[str, int] | None = None
    entry_app_retry_policy: EntryAppPolicy = "strict"
    entry_app_retry_awaiting_desktop: bool = False
    entry_time_restore: RedeemTimeState | None = None

    @property
    def has_state(self) -> bool:
        return any((self.fixed, self.saved, self.intent, self.bridge_repair, self.deadline,
                    self.entry_app_retry, self.entry_time_restore))

    def without_entry_app_retry(self) -> GrantRecord:
        return replace(self, entry_app_retry=None, entry_app_retry_session=None, entry_app_retry_policy="strict",
                       entry_app_retry_awaiting_desktop=False)

    def document(self) -> dict:
        document = {
            "version": FORMAT_VERSION, "uid": self.uid, "username": self.username,
            "revision": self.revision,
            "fixed": None if self.fixed is None else {
                **_tuple_document(self.fixed.grant),
                "soft_app_end": self.fixed.soft_app_end,
                "ended_by_pause": self.fixed.ended_by_pause,
                "credit_seconds": self.fixed.credit_seconds,
            },
            "saved": _saved_document(self.saved),
            "intent": _intent_document(self.intent),
            "legacy_saved": self.legacy_saved,
        }
        if self.bridge_repair is not None:
            document["bridge_repair"] = {
                "destination": _tuple_document(self.bridge_repair.destination),
                "time_state": _time_state_document(self.bridge_repair.time_state),
            }
            if self.bridge_repair.live_daily_limit is not None:
                document["bridge_repair"]["live_daily_limit"] = self.bridge_repair.live_daily_limit
        if self.deadline is not None:
            document["deadline"] = {**_tuple_document(self.deadline), "soft_app_end": self.deadline_soft_app_end}
        if self.daily_credit_edit is not None:
            edit = self.daily_credit_edit
            document["daily_credit_edit"] = {
                "daily_limit_minutes": edit.daily_limit_minutes, "credit_seconds": edit.credit_seconds,
                "previous_native_limit": edit.previous_native_limit,
            }
            if edit.destination is not None:
                document["daily_credit_edit"]["destination"] = _tuple_document(edit.destination)
            if edit.destination is not None or edit.publication_started is not False:
                document["daily_credit_edit"]["publication_started"] = edit.publication_started
            if edit.clear_verified is not False:
                document["daily_credit_edit"]["clear_verified"] = edit.clear_verified
            if edit.daily_undo is not None:
                document["daily_credit_edit"]["daily_undo"] = edit.daily_undo
            if edit.entry_previous_type is not None:
                document["daily_credit_edit"]["entry_previous_type"] = edit.entry_previous_type
        if self.entry_app_retry is not None:
            document["entry_app_retry"] = _tuple_document(self.entry_app_retry)
            if self.entry_app_retry_session is not None:
                session_id, started_monotonic = self.entry_app_retry_session
                document["entry_app_retry"]["session"] = {
                    "id": session_id, "started_monotonic": started_monotonic,
                }
            if self.entry_app_retry_policy != "strict":
                document["entry_app_retry"]["policy"] = self.entry_app_retry_policy
            if self.entry_app_retry_awaiting_desktop:
                document["entry_app_retry"]["awaiting_desktop"] = True
        if self.entry_time_restore is not None:
            document["entry_time_restore"] = _time_state_document(self.entry_time_restore)
        return document


def _tuple_document(value: GrantTuple) -> dict:
    return {"issued_at": value[0], "duration": value[1]}


def _saved_document(saved: SavedBalance | None) -> dict | None:
    return None if saved is None else {"seconds": saved.seconds, "soft_app_seconds": saved.soft_app_seconds}


def _time_state_document(state: RedeemTimeState | None) -> dict | None:
    return None if state is None else {
        "limit_type": state.limit_type, "daily_limit": state.daily_limit,
        "daily_schedule": list(state.daily_schedule),
        **({"owned": {"limit_type": list(state.owned.limit_type), "daily_limit": list(state.owned.daily_limit),
                      "daily_schedule": [list(schedule) for schedule in state.owned.daily_schedule]}}
           if state.owned is not None else {}),
    }


def _intent_document(intent: PauseIntent | RedeemIntent | None) -> dict | None:
    if intent is None:
        return None
    common = {"source": _tuple_document(intent.source),
              "destination": _tuple_document(intent.destination)}
    if isinstance(intent, PauseIntent):
        return {"kind": "pause", **common, "saved": _saved_document(intent.saved)}
    return {"kind": "redeem", **common,
            "soft_app_end": intent.soft_app_end,
            "record_fixed": intent.record_fixed,
            "termination_started": intent.termination_started,
            "activate_child_extension": intent.activate_child_extension,
            "time_state": _time_state_document(intent.time_state),
            "fixed_credit_seconds": intent.fixed_credit_seconds,
            "approved_request": intent.approved_request,
            "publication_started": intent.publication_started,
            "restore_source": intent.restore_source,
            "original_filter": None if intent.original_filter is None else
            [intent.original_filter[0], list(intent.original_filter[1])],
            "rollback_cutover": intent.rollback_cutover,
            **({"desktop_entry": intent.desktop_entry} if intent.desktop_entry is not None else {}),
            **({"entry_filter": [intent.entry_filter[0], list(intent.entry_filter[1])]}
               if intent.entry_filter is not None else {})}


def _object(raw: object, keys: set[str], name: str) -> dict:
    if not isinstance(raw, dict) or set(raw) != keys:
        raise GrantStoreError(f"grant record has invalid {name} keys")
    return raw


def _integer(value: object, minimum: int, maximum: int, name: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise GrantStoreError(f"grant record has an invalid {name}")
    return value


def _boolean(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise GrantStoreError(f"grant record has an invalid {name}")
    return value


def _parse_tuple(raw: object, name: str, *, running: bool) -> GrantTuple:
    raw = _object(raw, {"issued_at", "duration"}, name)
    return (_integer(raw["issued_at"], 0, UINT64_MAX, f"{name} issuance"),
            _integer(raw["duration"], int(running), UINT32_MAX, f"{name} duration"))


def _parse_soft_app_end(raw: dict, grant: GrantTuple, name: str, *, legacy: bool) -> int:
    """Read a soft-app end time, which never follows its grant's end.

    Schema 1 recorded a yes/no choice that allowed soft apps for the whole grant.
    """
    end = min(sum(grant), UINT64_MAX)
    if legacy:
        return end if _boolean(raw["allow_soft_blocked_apps"], f"{name} app choice") else 0
    return _integer(raw["soft_app_end"], 0, end, f"{name} soft-app end")


def _parse_saved(raw: object, *, legacy: bool) -> SavedBalance:
    soft_key = "allow_soft_blocked_apps" if legacy else "soft_app_seconds"
    raw = _object(raw, {"seconds", soft_key}, "saved balance")
    seconds = _integer(raw["seconds"], 1, _V1_MAX_GRANT_SECONDS if legacy else MAX_CREDIT_SECONDS,
                       "saved balance")
    if legacy:
        return SavedBalance(seconds, seconds if _boolean(raw[soft_key], "saved app choice") else 0)
    return SavedBalance(seconds, _integer(raw[soft_key], 0, seconds, "saved soft-app time"))


def _parse_credit(raw: object, duration: int) -> int | None:
    if raw is None:
        return None
    return _integer(raw, 0, min(MAX_CREDIT_SECONDS, duration), "fixed credit")


def _parse_redeem_time_state(raw: object, *, live_daily_limit: int | None = None) -> RedeemTimeState | None:
    if raw is None:
        return None
    keys = {"limit_type", "daily_limit", "daily_schedule"}
    if isinstance(raw, dict) and "owned" in raw:
        keys.add("owned")
    raw = _object(raw, keys, "redemption time state")
    def schedule(values):
        if not isinstance(values, list) or len(values) != 2:
            raise GrantStoreError("grant record has an invalid redemption daily schedule")
        start, end = (_integer(value, 0, UINT32_MAX, "redemption schedule boundary") for value in values)
        return start, end

    limit_type = _integer(raw["limit_type"], 0, UINT32_MAX, "redemption limit type")
    daily_limit = _integer(raw["daily_limit"], 0, UINT32_MAX, "redemption daily limit")
    daily_schedule = schedule(raw["daily_schedule"])
    owned = None
    if "owned" in raw:
        values = _object(raw["owned"], {"limit_type", "daily_limit", "daily_schedule"}, "owned native time settings")

        def parse_owned(field, parse, original):
            items = values[field]
            if not isinstance(items, list) or len(items) > 2:
                raise GrantStoreError("grant record has invalid owned native time settings")
            parsed = tuple(parse(item) for item in items)
            hold_original_cap = field == "daily_limit" and live_daily_limit is not None and live_daily_limit != original
            hold_disabled_mode = field == "limit_type" and original == 0
            if (original in parsed and not (hold_original_cap or hold_disabled_mode)) or len(set(parsed)) != len(parsed):
                raise GrantStoreError("grant record has invalid owned native time values")
            return parsed

        owned = TimeSettingOwnership(
            parse_owned("limit_type", lambda value: _integer(value, 0, 2, "owned limit type"), limit_type),
            parse_owned("daily_limit", lambda value: _integer(value, 0, UINT32_MAX, "owned daily limit"), daily_limit),
            parse_owned("daily_schedule", schedule, daily_schedule),
        )
    return RedeemTimeState(limit_type, daily_limit, daily_schedule, owned)


def _parse_filter(raw: object) -> tuple[bool, tuple[str, ...]] | None:
    if raw is None:
        return None
    if (not isinstance(raw, list) or len(raw) != 2 or not isinstance(raw[1], list) or
            any(not isinstance(target, str) for target in raw[1])):
        raise GrantStoreError("grant record has an invalid app filter")
    return _boolean(raw[0], "app filter type"), tuple(raw[1])


def _parse_intent(raw: object, *, legacy: bool) -> PauseIntent | RedeemIntent:
    kind = raw.get("kind") if isinstance(raw, dict) else None
    if kind == "pause":
        raw = _object(raw, {"kind", "source", "destination", "saved"}, "pause intent")
        source = _parse_tuple(raw["source"], "pause source", running=True)
        destination = _parse_tuple(raw["destination"], "pause destination", running=legacy)
        cleared = destination == (0, 0)
        shortened = destination[0] == source[0] and 0 < destination[1] < source[1]
        if not (cleared or shortened):
            raise GrantStoreError("grant record has an invalid pause destination")
        return PauseIntent(source, destination, _parse_saved(raw["saved"], legacy=legacy))
    if kind == "redeem":
        keys = {"kind", "source", "destination", "record_fixed",
                "termination_started", "activate_child_extension", "time_state"}
        if legacy:
            # Early v1 records omitted effect-phase and time-bridge metadata.
            raw = {"termination_started": False, "activate_child_extension": False,
                   "time_state": None, **raw}
            keys.add("allow_soft_blocked_apps")
        else:
            keys.update(("soft_app_end", "fixed_credit_seconds", "approved_request", "publication_started",
                         "restore_source", "original_filter", "rollback_cutover"))
            if "desktop_entry" in raw:
                keys.add("desktop_entry")
            if "entry_filter" in raw:
                keys.add("entry_filter")
        raw = _object(raw, keys, "redemption intent")
        destination = _parse_tuple(raw["destination"], "redemption destination", running=True)
        if not destination[0] or (legacy and destination[1] > _V1_MAX_GRANT_SECONDS):
            raise GrantStoreError("grant record has an invalid redemption destination")
        fixed = _boolean(raw["record_fixed"], "redemption fixed marker")
        credit = _parse_credit(raw.get("fixed_credit_seconds"), destination[1])
        approved_request = _boolean(raw.get("approved_request", False), "approved request marker")
        if (not fixed and credit is not None) or (approved_request and fixed and not credit):
            raise GrantStoreError("grant record has invalid redemption credit")
        if (approved_request or credit is not None) and sum(destination) > UINT64_MAX:
            raise GrantStoreError("grant record has an invalid redemption destination end")
        publication_started = _boolean(raw.get("publication_started", True), "publication phase")
        restore_source = _boolean(raw.get("restore_source", False), "activation rollback phase")
        desktop_entry = raw.get("desktop_entry")
        activate_child_extension = _boolean(raw["activate_child_extension"], "redemption activation flag")
        if "desktop_entry" in raw and (
                desktop_entry not in ("pending", "published", "handoff") or approved_request or not fixed or
                (desktop_entry != "handoff" and not activate_child_extension) or
                (desktop_entry == "handoff" and not restore_source) or
                (desktop_entry == "published" and not publication_started)):
            raise GrantStoreError("grant record has an invalid desktop entry phase")
        if restore_source and publication_started and not approved_request and desktop_entry != "handoff":
            raise GrantStoreError("grant record has an invalid activation rollback phase")
        entry_filter = _parse_filter(raw.get("entry_filter"))
        if "entry_filter" in raw and (desktop_entry != "handoff" or entry_filter is None):
            raise GrantStoreError("grant record has an invalid desktop entry filter")
        time_state = _parse_redeem_time_state(raw["time_state"])
        if time_state is not None and time_state.owned is not None and desktop_entry != "handoff":
            raise GrantStoreError("grant record has an invalid entry time bridge")
        return RedeemIntent(
            _parse_tuple(raw["source"], "redemption source", running=False),
            destination,
            _parse_soft_app_end(raw, destination, "redemption", legacy=legacy),
            fixed,
            _boolean(raw["termination_started"], "redemption termination phase"),
            activate_child_extension,
            time_state,
            credit,
            approved_request, publication_started, restore_source, _parse_filter(raw.get("original_filter")),
            raw.get("rollback_cutover"), desktop_entry, entry_filter)
    raise GrantStoreError("grant record has an invalid intent kind")


def parse_grant_record(raw: object) -> GrantRecord:
    """Validate one decoded current-schema record without account lookups."""
    return _parse_grant_record(raw, version=FORMAT_VERSION)


def parse_legacy_grant_record(raw: object) -> GrantRecord:
    """Validate schema 1 for stored-data migration, retaining its native work."""
    return _parse_grant_record(raw, version=1)


def _parse_grant_record(raw: object, *, version: int) -> GrantRecord:
    legacy = version == 1
    keys = {"version", "uid", "username", "revision", "fixed", "saved", "intent"}
    if isinstance(raw, dict) and "bridge_repair" in raw:
        keys.add("bridge_repair")
    if not legacy:
        keys.add("legacy_saved")
        if isinstance(raw, dict) and "deadline" in raw:
            keys.add("deadline")
        if isinstance(raw, dict) and "daily_credit_edit" in raw:
            keys.add("daily_credit_edit")
        if isinstance(raw, dict) and "entry_app_retry" in raw:
            keys.add("entry_app_retry")
        if isinstance(raw, dict) and "entry_time_restore" in raw:
            keys.add("entry_time_restore")
    raw = _object(raw, keys, "top-level")
    if type(raw["version"]) is not int or raw["version"] != version:
        raise GrantStoreError("grant record has an unsupported schema version")
    username = raw["username"]
    if (not isinstance(username, str) or not 0 < len(username) <= MAX_USERNAME_LENGTH or
            "\x00" in username or "/" in username):
        raise GrantStoreError("grant record has an invalid username")
    fixed = None
    if raw["fixed"] is not None:
        keys = {"issued_at", "duration", "ended_by_pause"}
        keys.update(("allow_soft_blocked_apps",) if legacy else ("soft_app_end", "credit_seconds"))
        entry = _object(raw["fixed"], keys, "fixed grant")
        grant = _parse_tuple({"issued_at": entry["issued_at"], "duration": entry["duration"]},
                             "fixed grant", running=True)
        credit = _parse_credit(entry.get("credit_seconds"), grant[1])
        if credit is not None and sum(grant) > UINT64_MAX:
            raise GrantStoreError("grant record has an invalid fixed grant end")
        fixed = FixedGrant(
            grant,
            _parse_soft_app_end(entry, grant, "fixed grant", legacy=legacy),
            _boolean(entry["ended_by_pause"], "fixed pause marker"),
            credit)
    intent = None if raw["intent"] is None else _parse_intent(raw["intent"], legacy=legacy)
    saved = None if raw["saved"] is None else _parse_saved(raw["saved"], legacy=legacy)
    legacy_saved = _boolean(raw.get("legacy_saved", legacy and saved is not None),
                            "legacy saved marker")
    if legacy_saved and saved is None:
        raise GrantStoreError("grant record has a legacy marker without its saved balance")
    deadline = None
    deadline_soft_app_end = 0
    if "deadline" in raw:
        entry = _object(raw["deadline"], {"issued_at", "duration", "soft_app_end"}, "deadline")
        deadline = _parse_tuple({"issued_at": entry["issued_at"], "duration": entry["duration"]},
                                "deadline", running=True)
        if sum(deadline) > UINT64_MAX:
            raise GrantStoreError("grant record has an invalid deadline end")
        deadline_soft_app_end = _parse_soft_app_end(entry, deadline, "deadline", legacy=False)
    bridge_repair = None
    if "bridge_repair" in raw:
        repair = raw["bridge_repair"]
        keys = {"destination", "time_state"}
        if not legacy and isinstance(repair, dict) and "live_daily_limit" in repair:
            keys.add("live_daily_limit")
        repair = _object(repair, keys, "bridge repair")
        destination = _parse_tuple(repair["destination"], "bridge repair destination", running=False)
        live_daily_limit = None
        if "live_daily_limit" in repair:
            if destination != (0, 0):
                raise GrantStoreError("grant record has invalid temporary limits for a live timer")
            live_daily_limit = _integer(repair["live_daily_limit"], 0, UINT32_MAX, "temporary native daily limit")
        state = _parse_redeem_time_state(repair["time_state"], live_daily_limit=live_daily_limit)
        disabling = not legacy and destination == (0, 0) and state is not None and state.owned is not None
        if live_daily_limit is not None and (not disabling or state.limit_type):
            raise GrantStoreError("grant record has invalid temporary limits for a live timer")
        if (fixed is not None or saved is not None or intent is not None or deadline is not None or
                state is None or (not disabling and not all(destination)) or
                (legacy and destination[1] > _V1_MAX_GRANT_SECONDS)):
            raise GrantStoreError("grant record has an invalid bridge repair")
        bridge_repair = BridgeRepair(destination, state, live_daily_limit)
    if legacy and isinstance(intent, PauseIntent) and (
            fixed is None or fixed.grant != intent.source or fixed.ended_by_pause):
        raise GrantStoreError("grant record has a pause intent without its fixed grant")
    if isinstance(intent, RedeemIntent):
        if not intent.approved_request and (
                saved is None or bool(saved.soft_app_seconds) != bool(intent.soft_app_end) or
                saved.seconds > intent.destination[1] or
                intent.fixed_credit_seconds not in (None, saved.seconds)):
            raise GrantStoreError("grant record has an invalid redemption for its saved balance")
        if intent.rollback_cutover is not None:
            if (saved is None or intent.awaiting_handoff or
                    not (intent.restore_source and intent.publication_started)):
                raise GrantStoreError("grant record has an invalid restored balance")
            _integer(intent.rollback_cutover, intent.destination[0], sum(intent.destination),
                     "activation rollback cutover")
    daily_credit_edit = None
    if "daily_credit_edit" in raw:
        entry = raw["daily_credit_edit"]
        keys = {"daily_limit_minutes", "credit_seconds", "previous_native_limit"}
        if isinstance(entry, dict) and "destination" in entry:
            keys.update(("destination", "publication_started"))
            if "clear_verified" in entry:
                keys.add("clear_verified")
        if isinstance(entry, dict) and "daily_undo" in entry:
            keys.add("daily_undo")
        if isinstance(entry, dict) and "entry_previous_type" in entry:
            keys.add("entry_previous_type")
            if "publication_started" in entry:
                keys.add("publication_started")
        entry = _object(entry, keys, "daily credit edit")
        entry_previous_type = None
        if "entry_previous_type" in entry:
            entry_previous_type = _integer(entry["entry_previous_type"], 0, UINT32_MAX, "previous native limit type")
            if ("entry_time_restore" not in raw or intent is not None or bridge_repair is not None or
                    "destination" in entry or entry["previous_native_limit"] is None):
                raise GrantStoreError("grant record has invalid session-entry settings edit")
        elif (fixed is None or fixed.ended_by_pause or fixed.credit_seconds is None or
              saved is not None or intent is not None or deadline is not None or bridge_repair is not None):
            raise GrantStoreError("grant record has a daily credit edit without its running fixed grant")
        previous_limit = entry["previous_native_limit"]
        if previous_limit is not None:
            previous_limit = _integer(previous_limit, 0, UINT32_MAX, "previous native daily limit")
        daily_undo = entry.get("daily_undo")
        if "daily_undo" in entry and (previous_limit is None or daily_undo not in ("started", "complete")):
            raise GrantStoreError("grant record has invalid daily limit undo progress")
        destination = None
        publication_started = _boolean(entry.get("publication_started", False), "daily edit publication phase")
        maximum_credit = 0 if entry_previous_type is not None else fixed.credit_seconds
        if "destination" in entry:
            destination = _parse_tuple(entry["destination"], "daily edit destination", running=False)
            issued, duration = destination
            if (previous_limit is None or destination == fixed.grant or
                    (destination != (0, 0) and
                     (not issued or not duration or sum(destination) > UINT64_MAX or
                      not fixed.grant[0] <= issued < sum(fixed.grant)))):
                raise GrantStoreError("grant record has an invalid daily edit destination")
            maximum_credit = min(maximum_credit, duration, sum(fixed.grant) - issued)
        clear_verified = _boolean(entry.get("clear_verified", False), "daily edit clear verification")
        if "clear_verified" in entry and (destination != (0, 0) or (clear_verified and not publication_started)):
            raise GrantStoreError("grant record has invalid daily edit clear verification")
        daily_credit_edit = DailyCreditEdit(
            daily_limit_minutes=_integer(entry["daily_limit_minutes"], 0, MAX_DAILY_LIMIT_MINUTES,
                                         "new daily limit"),
            credit_seconds=_integer(entry["credit_seconds"], 0, maximum_credit, "reduced fixed credit"),
            previous_native_limit=previous_limit,
            destination=destination,
            publication_started=publication_started,
            clear_verified=clear_verified,
            daily_undo=daily_undo,
            entry_previous_type=entry_previous_type,
        )
    entry_app_retry = None
    entry_app_retry_session = None
    entry_app_retry_policy = "strict"
    entry_app_retry_awaiting_desktop = False
    if "entry_app_retry" in raw:
        entry = raw["entry_app_retry"]
        optional = {"session", "policy", "awaiting_desktop"}.intersection(entry) if isinstance(entry, dict) else set()
        entry = _object(entry, {"issued_at", "duration"} | optional, "session app retry")
        entry_app_retry = _parse_tuple({key: entry[key] for key in ("issued_at", "duration")},
                                       "session app retry", running=False)
        if "session" in entry:
            session = _object(entry["session"], {"id", "started_monotonic"}, "session app retry desktop")
            if not isinstance(session["id"], str) or re.fullmatch(r"[A-Za-z0-9_-]{1,256}", session["id"]) is None:
                raise GrantStoreError("grant record has an invalid session app retry desktop")
            entry_app_retry_session = session["id"], _integer(
                session["started_monotonic"], 1, UINT64_MAX, "session app retry desktop start")
        entry_app_retry_policy = entry.get("policy", "strict")
        entry_app_retry_awaiting_desktop = entry.get("awaiting_desktop", False)
        if (intent is not None or bridge_repair is not None or
                (daily_credit_edit is not None and daily_credit_edit.entry_previous_type is None) or
                entry_app_retry_policy not in ("strict", "hard", "snap") or
                type(entry_app_retry_awaiting_desktop) is not bool or
                (entry_app_retry_awaiting_desktop and entry_app_retry_session is not None) or
                (not entry_app_retry[1] and saved is None and entry_app_retry_policy != "snap" and
                 (fixed is None or entry_app_retry != fixed.grant)) or
                sum(entry_app_retry) > UINT64_MAX):
            raise GrantStoreError("grant record has an invalid session app retry")
    entry_time_restore = None
    if "entry_time_restore" in raw:
        entry_time_restore = _parse_redeem_time_state(raw["entry_time_restore"])
        if (entry_time_restore is None or entry_time_restore.limit_type or (saved is not None and deadline is None) or
                (fixed is not None and not fixed.ended_by_pause) or
                entry_time_restore.owned is None):
            raise GrantStoreError("grant record has invalid time settings to restore after session entry")
    return GrantRecord(
        uid=_integer(raw["uid"], 0, UINT32_MAX, "UID"),
        username=username,
        revision=_integer(raw["revision"], 1, UINT64_MAX, "revision"),
        fixed=fixed,
        saved=saved,
        intent=intent,
        bridge_repair=bridge_repair,
        legacy_saved=legacy_saved,
        deadline=deadline,
        deadline_soft_app_end=deadline_soft_app_end,
        daily_credit_edit=daily_credit_edit,
        entry_app_retry=entry_app_retry,
        entry_app_retry_session=entry_app_retry_session,
        entry_app_retry_policy=entry_app_retry_policy,
        entry_app_retry_awaiting_desktop=entry_app_retry_awaiting_desktop,
        entry_time_restore=entry_time_restore,
    )


def validate_grant_record(raw: object) -> dict:
    """Current-schema validator for the pure JSON migration pass."""
    return parse_grant_record(raw).document()


# Balance arithmetic in integer seconds at one evaluation time ``now``:
# D daily time remaining, A running-grant remaining, S saved, X = max(0, A - D).

def _seconds(value: object, maximum: int = UINT32_MAX) -> int:
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("time value is outside the supported range")
    return value


def remaining_seconds(grant: GrantTuple, now: int) -> int:
    """Return unspent grant seconds, excluding the wait before issuance."""
    issued, duration = grant
    elapsed = max(0, _seconds(now, UINT64_MAX) - _seconds(issued, UINT64_MAX))
    return max(0, _seconds(duration) - elapsed)


def beyond_daily_seconds(daily: int, running: int) -> int:
    """X: running approved time beyond today's daily time."""
    return max(0, _seconds(running) - _seconds(daily))


def fixed_credit_fits(current: int, additional: int) -> bool:
    return current + additional <= MAX_CREDIT_SECONDS


def merged_saved_seconds(saved: int, added: int) -> int:
    """Combine two fixed amounts within the running and paused credit limit."""
    return _seconds(_seconds(saved) + _seconds(added), MAX_CREDIT_SECONDS)


def running_mode(record: GrantRecord, live: GrantTuple, remaining: int) -> str:
    """Derive ``none``, ``fixed`` or ``deadline``; the mode is never stored.

    Only the recorded fixed tuple is fixed. Its pause-ended form counts as
    ended. Pre-feature, rest-of-day and external tuples are deadline grants.
    """
    fixed = record.fixed if record.fixed is not None and record.fixed.grant == live else None
    if _seconds(remaining) == 0 or (fixed is not None and fixed.ended_by_pause):
        return "none"
    return "deadline" if fixed is None else "fixed"


@dataclass
class GrantStore:
    directory: Path = GRANTS_DIRECTORY
    _lock: threading.Lock = field(default_factory=threading.Lock,
                                  init=False, repr=False, compare=False)

    def record_uids(self) -> tuple[int, ...]:
        """Discover record names independently of AccountsService discovery."""
        with self._lock:
            if not self._directory_exists(create=False):
                return ()
            try:
                uids = []
                for path in self.directory.iterdir():
                    match = UID_RECORD_RE.fullmatch(path.name)
                    if match and (uid := int(match[1])) <= UINT32_MAX:
                        uids.append(uid)
            except OSError as error:
                raise GrantStoreError("grant records cannot be listed") from error
            return tuple(sorted(uids))

    def load_record(self, uid: int) -> GrantRecord | None:
        """Read a stored record before comparing it with the live account."""
        with self._lock:
            return self._read(uid)

    def load(self, uid: int, username: str) -> GrantRecord:
        """Read the record of the live eligible account ``uid``/``username``.

        Absent records read as revision 0 with nothing saved. A record bound to
        another account raises ``GrantAccountError``; callers clear it.
        """
        record = self.load_record(uid)
        if record is None:
            return GrantRecord(uid, username)
        if record.username != username:
            raise GrantAccountError("grant record belongs to a different account", record=record)
        return record

    def write(self, record: GrantRecord, *, before_replace: Callable[[], None] | None = None,
              acknowledge_replacement: bool = False, preserve_entry_app_retry: bool = False) -> GrantRecord:
        """Replace the record read at ``record.revision`` with ``record``.

        A ``GrantStoreError`` after the replacement step can still leave the
        new record published; callers reread instead of assuming no change.
        Run the optional check after flushing the new file. Admission decides
        at replacement and can acknowledge it even if the directory cannot
        be synced. Other writes still report directory sync errors. Updating
        the retry's desktop binding or retiring elapsed grant bookkeeping can
        preserve the retry for the same native timer.
        """
        with self._lock:
            current = self._read(record.uid)
            if (0 if current is None else current.revision) != record.revision:
                raise GrantStoreError("grant record changed since it was read")
            if current is not None and current.username != record.username:
                raise GrantAccountError("grant record belongs to a different account")
            return self._replace(record, current, before_replace=before_replace,
                                 acknowledge_replacement=acknowledge_replacement,
                                 preserve_entry_app_retry=preserve_entry_app_retry)

    def confirm_durable(self, record: GrantRecord) -> None:
        """Confirm the replacement directory entry survived a failed sync."""
        with self._lock:
            if self._read(record.uid) != record:
                raise GrantStoreError("grant record changed since it was read")
            try:
                _fsync_directory(self.directory)
            except OSError as error:
                raise GrantStoreError("grant record durability could not be confirmed") from error

    def clear(self, uid: int, username: str) -> GrantRecord:
        """Invalidate saved time, fixed tracking and intent for this account.

        A clear writes an empty record with a new revision, including over a
        record bound to another account, so old revisions never repeat.
        """
        with self._lock:
            current = self._read(uid)
            return self._replace(GrantRecord(uid, username), current)

    def _path(self, uid: int) -> Path:
        if type(uid) is not int or not 0 <= uid <= UINT32_MAX:
            raise GrantStoreError("invalid grant record UID")
        return self.directory / f"{uid}.json"

    def _directory_exists(self, *, create: bool) -> bool:
        try:
            try:
                info = self.directory.lstat()
            except FileNotFoundError:
                if not create:
                    return False
                # The broker's StateDirectory owns the parent; never create it.
                self.directory.mkdir(mode=0o700)
                os.chmod(self.directory, 0o700)
                _fsync_directory(self.directory.parent)
                info = self.directory.lstat()
        except OSError as error:
            raise GrantStoreError("grant directory is unavailable") from error
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or
                stat.S_IMODE(info.st_mode) & 0o077):
            raise GrantStoreError("grant directory has unsafe type, ownership or permissions")
        return True

    def _read(self, uid: int) -> GrantRecord | None:
        path = self._path(uid)
        if not self._directory_exists(create=False):
            return None
        try:
            path.lstat()
        except FileNotFoundError:
            return None
        except OSError as error:
            raise GrantStoreError("grant record cannot be inspected") from error
        try:
            raw, _file_stat = _read_record(path)
        except MigrationError as error:
            raise GrantStoreError("grant record is unreadable or unsafe") from error
        record = parse_grant_record(raw)
        if record.uid != uid:
            raise GrantStoreError("grant record UID does not match its name")
        return record

    def _replace(self, record: GrantRecord, current: GrantRecord | None, *,
                 before_replace: Callable[[], None] | None = None,
                 acknowledge_replacement: bool = False, preserve_entry_app_retry: bool = False) -> GrantRecord:
        revision = 1 if current is None else current.revision + 1
        if revision > UINT64_MAX:
            raise GrantStoreError("grant record revision is exhausted")
        # A retry authorizes effects for one settled record revision only.
        if (not preserve_entry_app_retry and record.entry_app_retry is not None and current is not None
                and current.entry_app_retry == record.entry_app_retry):
            record = record.without_entry_app_retry()
        # Validate the complete result before anything reaches the disk.
        written = parse_grant_record(replace(record, revision=revision).document())
        path = self._path(record.uid)
        self._directory_exists(create=True)
        try:
            options = {"before_replace": before_replace} if before_replace is not None else {}
            _atomic_write(path, written.document(), self.directory.lstat(), **options)
        except _StateRecordReplaced as error:
            if not acknowledge_replacement:
                raise GrantStoreError("grant record could not be stored") from error
            try:
                _fsync_directory(self.directory)
            except OSError as sync_error:
                # The journal has already recorded acceptance. Refusing now
                # would disagree with recovery of that exact replacement.
                record_exception(sync_error)
        except (MigrationError, OSError) as error:
            raise GrantStoreError("grant record could not be stored") from error
        return written
