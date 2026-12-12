import json
import os
import stat
from dataclasses import replace
from unittest import mock

import pytest

from oh_no_parent_control.data_migration import MigrationError, migrate_all_state, migrate_grant_v1_to_v2
from oh_no_parent_control.grant_store import (
    FORMAT_VERSION, MAX_CREDIT_SECONDS, UINT64_MAX, DailyCreditEdit, FixedGrant, GrantAccountError,
    GrantRecord, GrantStore, GrantStoreError, PauseIntent, RedeemIntent, SavedBalance,
    beyond_daily_seconds, merged_saved_seconds, parse_grant_record, remaining_seconds, running_mode,
)
from oh_no_parent_control.config import UINT32_MAX
from oh_no_parent_control.core import InvalidRequest, calculate_active_extension_seconds
from oh_no_parent_control.preferences import MAX_DAILY_LIMIT_MINUTES


UID = 1001
USERNAME = "riley-account"


@pytest.fixture
def directory(tmp_path):
    tmp_path.chmod(0o700)
    return tmp_path / "grants"


def paused_record(store):
    record = store.load(UID, USERNAME)
    return replace(
        record,
        fixed=FixedGrant((1_700_000_000, 1200), 1_700_000_600, credit_seconds=500),
        saved=SavedBalance(600, 240),
        intent=PauseIntent((1_700_000_000, 1200), (1_700_000_000, 900), SavedBalance(900, 300)),
    )


def write_raw(directory, document, uid=UID, mode=0o600):
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / f"{uid}.json"
    path.write_text(document if isinstance(document, str) else json.dumps(document),
                    encoding="utf-8")
    path.chmod(mode)
    return path


def test_absent_record_reads_as_revision_zero_without_creating_storage(directory):
    record = GrantStore(directory).load(UID, USERNAME)

    assert record == GrantRecord(UID, USERNAME)
    assert (record.revision, record.saved, record.fixed, record.intent) == (0, None, None, None)
    assert not directory.exists()


def test_daily_credit_edit_accepts_legacy_and_retimed_records_and_rejects_invalid_destinations(directory):
    store = GrantStore(directory)
    source = (1_700_000_000, 1200)
    fixed = FixedGrant(source, sum(source), credit_seconds=600)
    record = replace(store.load(UID, USERNAME), fixed=fixed)
    cap_only = store.write(replace(record, daily_credit_edit=DailyCreditEdit(10, 300, 1800)))
    assert "destination" not in cap_only.document()["daily_credit_edit"]
    assert "publication_started" not in cap_only.document()["daily_credit_edit"]
    assert "clear_verified" not in cap_only.document()["daily_credit_edit"]
    assert "daily_undo" not in cap_only.document()["daily_credit_edit"]
    assert store.load(UID, USERNAME) == cap_only

    issued_at = source[0] + 900
    edit = DailyCreditEdit(10, 300, 1800, (issued_at, 420))
    pending = store.write(replace(cap_only, daily_credit_edit=edit))
    assert store.load(UID, USERNAME) == pending
    assert pending.daily_credit_edit.publication_started is False
    pending = store.write(replace(pending, daily_credit_edit=replace(edit, publication_started=True)))
    assert store.load(UID, USERNAME) == pending
    assert pending.daily_credit_edit.publication_started is True
    assert "clear_verified" not in pending.document()["daily_credit_edit"]
    for invalid in (
        replace(edit, destination=(0, 1)),
        replace(edit, destination=(issued_at, 0)),
        replace(edit, destination=(UINT64_MAX, 1)),
        replace(edit, destination=source),
        replace(edit, destination=(source[0] - 1, 420)),
        replace(edit, previous_native_limit=None),
        replace(edit, credit_seconds=301),
        replace(edit, destination=(0, 0)),
        replace(edit, publication_started=1),
        replace(edit, destination=None, publication_started=True),
        replace(edit, publication_started=True, clear_verified=True),
        replace(edit, destination=(0, 0), credit_seconds=0, clear_verified=True),
        replace(edit, destination=(0, 0), credit_seconds=0, publication_started=True, clear_verified=1),
        replace(edit, destination=None, previous_native_limit=None, daily_undo="complete"),
        replace(edit, daily_undo=True),
    ):
        with pytest.raises(GrantStoreError):
            store.write(replace(pending, daily_credit_edit=invalid))
    with pytest.raises(GrantStoreError):
        store.write(replace(pending, saved=SavedBalance(60)))
    assert store.load(UID, USERNAME) == pending

    cleared = store.write(replace(pending, daily_credit_edit=replace(edit, destination=(0, 0), credit_seconds=0)))
    assert store.load(UID, USERNAME) == cleared
    assert not cleared.daily_credit_edit.clear_verified
    verified_edit = replace(cleared.daily_credit_edit, publication_started=True, clear_verified=True)
    verified = store.write(replace(cleared, daily_credit_edit=verified_edit))
    assert verified.daily_credit_edit == verified_edit
    assert store.load(UID, USERNAME) == verified
    for phase in ("started", "complete"):
        verified = store.write(replace(verified, daily_credit_edit=replace(verified_edit, daily_undo=phase)))
        assert store.load(UID, USERNAME).daily_credit_edit.daily_undo == phase


def test_records_round_trip_atomically_with_private_modes_and_new_revisions(directory):
    store = GrantStore(directory)
    written = store.write(paused_record(store))

    assert written.revision == 1
    assert GrantStore(directory).load(UID, USERNAME) == written
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / f"{UID}.json").stat().st_mode) == 0o600
    assert [path.name for path in directory.iterdir()] == [f"{UID}.json"]

    redeem = RedeemIntent((1_700_000_000, 900), (1_700_000_100, 4200), 1_700_000_340, True)
    committed = store.write(replace(written, intent=redeem))
    assert committed.revision == 2
    assert store.load(UID, USERNAME).intent == redeem

    deadline = store.write(GrantRecord(UID, USERNAME, revision=2, deadline=(1_700_000_200, 3600),
                                       deadline_soft_app_end=1_700_000_500))
    assert deadline.has_state
    assert deadline.document()["deadline"] == {
        "issued_at": 1_700_000_200, "duration": 3600, "soft_app_end": 1_700_000_500}
    assert GrantStore(directory).load(UID, USERNAME) == deadline

    # A clear is a valid empty record, distinct from an absent one.
    cleared = store.clear(UID, USERNAME)
    assert cleared == GrantRecord(UID, USERNAME, revision=4)
    assert store.load(UID, USERNAME) == cleared
    assert store.clear(UID, USERNAME).revision == 5


def test_approved_replacement_keeps_prior_saved_choice_and_effect_phase(directory):
    pending = GrantRecord(
        UID, USERNAME, 1, saved=SavedBalance(30, 20),
        intent=RedeemIntent((0, 0), (40, 50), 0, True, termination_started=True,
                            fixed_credit_seconds=50, approved_request=True),
    )
    store = GrantStore(directory)
    write_raw(directory, pending.document())
    assert store.load(UID, USERNAME) == pending


def test_saved_desktop_entry_keeps_its_publication_phase(directory):
    store = GrantStore(directory)
    saved = SavedBalance(30)
    intent = RedeemIntent((0, 0), (40, 50), 0, True, activate_child_extension=True,
                          desktop_entry="pending", restore_source=True)
    pending = store.write(GrantRecord(UID, USERNAME, saved=saved, intent=intent))
    assert GrantStore(directory).load(UID, USERNAME) == pending
    published = store.write(replace(pending, intent=replace(intent, desktop_entry="published",
                                                          restore_source=False, publication_started=True)))
    assert GrantStore(directory).load(UID, USERNAME) == published
    with pytest.raises(GrantStoreError, match="desktop entry phase"):
        store.write(replace(published, intent=replace(published.intent, publication_started=False)))


def test_session_app_retry_round_trips_only_for_its_settled_revision(directory):
    store = GrantStore(directory)
    previous = GrantRecord(UID, USERNAME, 1, saved=SavedBalance(30))
    write_raw(directory, previous.document())
    assert store.load(UID, USERNAME).entry_app_retry is None

    waiting = store.write(replace(previous, entry_app_retry=(0, 0)))
    assert GrantStore(directory).load(UID, USERNAME) == waiting
    assert waiting.document()["entry_app_retry"] == {"issued_at": 0, "duration": 0}
    replacement = store.write(replace(waiting, saved=SavedBalance(40)))
    assert replacement.entry_app_retry is None
    assert "entry_app_retry" not in replacement.document()

    with pytest.raises(GrantStoreError, match="session app retry"):
        store.write(replace(replacement, saved=None, entry_app_retry=(0, 0)))


def test_stale_revision_is_refused_without_changing_the_record(directory):
    store = GrantStore(directory)
    first = store.write(paused_record(store))
    path = directory / f"{UID}.json"
    before = path.read_bytes()

    with pytest.raises(GrantStoreError, match="changed since"):
        store.write(replace(first, revision=0, saved=SavedBalance(1, 1)))
    assert path.read_bytes() == before

    # A clear cannot be undone by a writer holding the revision before it.
    store.clear(UID, USERNAME)
    with pytest.raises(GrantStoreError, match="changed since"):
        store.write(replace(first, saved=SavedBalance(1, 1)))
    assert store.load(UID, USERNAME) == GrantRecord(UID, USERNAME, revision=2)


def test_account_change_is_detected_at_read_and_cleared_with_a_new_revision(directory):
    store = GrantStore(directory)
    old = store.write(paused_record(store))

    with pytest.raises(GrantAccountError) as raised:
        store.load(UID, "replacement-account")
    with pytest.raises(GrantAccountError):
        store.write(replace(old, username="replacement-account"))
    assert USERNAME not in str(raised.value) and str(UID) not in str(raised.value)

    cleared = store.clear(UID, "replacement-account")
    assert cleared.revision == old.revision + 1
    assert store.load(UID, "replacement-account") == cleared
    with pytest.raises(GrantAccountError):
        store.load(UID, USERNAME)


def test_children_have_independent_records_and_revisions(directory):
    store = GrantStore(directory)
    store.write(paused_record(store))
    store.write(replace(store.load(UID, USERNAME), saved=SavedBalance(5, 5)))
    other = store.write(replace(store.load(1002, "other-child"), saved=SavedBalance(60)))

    assert other.revision == 1
    assert store.load(UID, USERNAME).revision == 2
    store.clear(1002, "other-child")
    assert store.load(UID, USERNAME).saved == SavedBalance(5, 5)


@pytest.mark.parametrize("make", ["symlink", "directory", "fifo"])
def test_symlinks_and_non_regular_records_are_refused(directory, tmp_path, make):
    directory.mkdir(mode=0o700)
    path = directory / f"{UID}.json"
    if make == "symlink":
        target = tmp_path / "elsewhere.json"
        target.write_text(json.dumps(GrantRecord(UID, USERNAME, 1).document()))
        target.chmod(0o600)
        path.symlink_to(target)
    elif make == "directory":
        path.mkdir()
    else:
        os.mkfifo(path, 0o600)

    store = GrantStore(directory)
    with pytest.raises(GrantStoreError):
        store.load(UID, USERNAME)
    with pytest.raises(GrantStoreError):
        store.clear(UID, USERNAME)
    assert path.is_symlink() or not path.is_file()


def test_unsafe_directory_and_record_modes_and_ownership_are_refused(directory, tmp_path):
    path = write_raw(directory, GrantRecord(UID, USERNAME, 1).document(), mode=0o640)
    with pytest.raises(GrantStoreError):
        GrantStore(directory).load(UID, USERNAME)

    path.chmod(0o600)
    directory.chmod(0o750)
    with pytest.raises(GrantStoreError, match="unsafe"):
        GrantStore(directory).load(UID, USERNAME)

    directory.chmod(0o700)
    with mock.patch("os.geteuid", return_value=os.geteuid() + 1):
        with pytest.raises(GrantStoreError, match="unsafe"):
            GrantStore(directory).load(UID, USERNAME)

    link = tmp_path / "linked-grants"
    link.symlink_to(directory, target_is_directory=True)
    with pytest.raises(GrantStoreError, match="unsafe"):
        GrantStore(link).write(GrantRecord(UID, USERNAME))


def valid_document():
    return GrantRecord(
        UID, USERNAME, 7, FixedGrant((10, 20), 0, True, credit_seconds=0), SavedBalance(30, 20),
        RedeemIntent((0, 0), (40, 50), 60, False)).document()


def mutate(path, value):
    def apply(document):
        target = document
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
        return document
    return apply


@pytest.mark.parametrize("change", [
    mutate(("version",), FORMAT_VERSION + 1),
    mutate(("version",), 0),
    mutate(("version",), True),
    mutate(("revision",), 0),
    mutate(("revision",), UINT64_MAX + 1),
    mutate(("uid",), 1002),
    mutate(("legacy_saved",), 1),
    mutate(("username",), ""),
    mutate(("username",), "x" * 257),
    mutate(("saved", "seconds"), 0),
    mutate(("saved", "seconds"), UINT32_MAX + 1),
    mutate(("saved", "soft_app_seconds"), 31),
    mutate(("saved", "soft_app_seconds"), True),
    mutate(("saved", "soft_app_seconds"), 0),
    mutate(("fixed", "issued_at"), UINT64_MAX + 1),
    mutate(("fixed", "issued_at"), UINT64_MAX),
    mutate(("fixed", "duration"), 0),
    mutate(("fixed", "duration"), -1),
    mutate(("fixed", "duration"), 1.5),
    mutate(("fixed", "credit_seconds"), 21),
    mutate(("fixed", "credit_seconds"), True),
    mutate(("fixed", "soft_app_end"), 31),
    mutate(("deadline",), {"issued_at": UINT64_MAX, "duration": 1, "soft_app_end": 0}),
    mutate(("deadline",), {"issued_at": 40, "duration": 0, "soft_app_end": 0}),
    mutate(("deadline",), {"issued_at": 40, "duration": 50}),
    mutate(("deadline",), {"issued_at": 40, "duration": 50, "soft_app_end": 91}),
    mutate(("intent", "kind"), "resume"),
    mutate(("intent", "destination", "duration"), 0),
    mutate(("intent", "destination", "duration"), UINT32_MAX + 1),
    mutate(("intent", "soft_app_end"), 91),
    mutate(("intent", "soft_app_end"), 0),
    mutate(("intent", "time_state"), {"limit_type": 2, "daily_limit": 0, "daily_schedule": [0]}),
    mutate(("intent", "record_fixed"), None),
    mutate(("intent", "fixed_credit_seconds"), 1),
    mutate(("intent", "extra"), 1),
    mutate(("future_field",), 1),
])
def test_malformed_future_and_out_of_bounds_records_are_refused_and_preserved(directory, change):
    path = write_raw(directory, change(valid_document()))
    before = path.read_bytes()
    store = GrantStore(directory)

    with pytest.raises(GrantStoreError) as raised:
        store.load(UID, USERNAME)
    # Unsupported data is never replaced: callers cannot learn its revision.
    with pytest.raises(GrantStoreError):
        store.clear(UID, USERNAME)
    assert path.read_bytes() == before
    assert USERNAME not in str(raised.value) and str(UID) not in str(raised.value)


def test_pause_intent_must_shorten_its_own_tuple_or_clear_it(directory):
    document = valid_document()
    document["intent"] = {"kind": "pause", "source": {"issued_at": 10, "duration": 20},
                          "destination": {"issued_at": 11, "duration": 15},
                          "saved": {"seconds": 5, "soft_app_seconds": 5}}
    write_raw(directory, document)
    with pytest.raises(GrantStoreError, match="pause destination"):
        GrantStore(directory).load(UID, USERNAME)

    # A record from an earlier version can end an untracked native deadline with a clear.
    store = GrantStore(directory)
    document["intent"]["destination"] = {"issued_at": 0, "duration": 0}
    document["fixed"] = None
    document["saved"] = None
    write_raw(directory, document)
    record = store.load(UID, USERNAME)
    assert record.fixed is None
    assert record.saved is None
    assert record.intent == PauseIntent((10, 20), (0, 0), SavedBalance(5, 5))


def test_schema_1_soft_app_choice_becomes_soft_app_time_for_the_whole_amount():
    legacy = {
        "version": 1, "uid": UID, "username": USERNAME, "revision": 3,
        "fixed": {"issued_at": UINT64_MAX - 10, "duration": 20, "allow_soft_blocked_apps": True,
                  "ended_by_pause": False},
        "saved": {"seconds": 30, "allow_soft_blocked_apps": True},
        "intent": {"kind": "redeem", "source": {"issued_at": 0, "duration": 0},
                   "destination": {"issued_at": 40, "duration": 50},
                   "allow_soft_blocked_apps": True, "record_fixed": True},
    }

    assert parse_grant_record(migrate_grant_v1_to_v2(legacy)) == GrantRecord(
        UID, USERNAME, 3,
        # The end time is capped at the largest epoch value the record can hold.
        fixed=FixedGrant((UINT64_MAX - 10, 20), UINT64_MAX),
        saved=SavedBalance(30, 30),
        intent=RedeemIntent((0, 0), (40, 50), 90, True, publication_started=True),
        legacy_saved=True,
    )


@pytest.mark.parametrize("text", [
    '{"version": 1, "version": 1}',
    '{"version": 1',
    '[]',
    '\udcff',
    '{"version": ' + '1' * 5000 + '}',
])
def test_duplicate_keys_and_undecodable_records_are_refused(directory, text):
    path = directory / f"{UID}.json"
    directory.mkdir(mode=0o700)
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    path.chmod(0o600)
    with pytest.raises(GrantStoreError):
        GrantStore(directory).load(UID, USERNAME)


def test_interrupted_replacement_keeps_the_complete_old_record(directory):
    store = GrantStore(directory)
    first = store.write(paused_record(store))
    path = directory / f"{UID}.json"
    before = path.read_bytes()

    with mock.patch("os.replace", side_effect=OSError("interrupted")):
        with pytest.raises(GrantStoreError, match="could not be stored"):
            store.write(replace(first, intent=None))
    assert path.read_bytes() == before
    assert [entry.name for entry in directory.iterdir()] == [path.name]
    # A crash can still leave a temporary file; readers and migration ignore it.
    (directory / f".{UID}.leftover").write_text("{", encoding="utf-8")
    assert store.load(UID, USERNAME) == first
    assert store.write(replace(first, intent=None)).revision == first.revision + 1


def test_state_migration_validates_saved_time_without_rewriting_it(tmp_path):
    tmp_path.chmod(0o700)
    store = GrantStore(tmp_path / "grants")
    store.write(paused_record(store))
    path = tmp_path / "grants" / f"{UID}.json"
    (tmp_path / "grants" / f".{UID}.leftover").write_text("{", encoding="utf-8")
    before = path.read_bytes()

    assert migrate_all_state(tmp_path) == 0
    assert migrate_all_state(tmp_path) == 0
    assert path.read_bytes() == before

    future = valid_document() | {"version": FORMAT_VERSION + 1}
    path.write_text(json.dumps(future), encoding="utf-8")
    with pytest.raises(MigrationError, match="newer than supported"):
        migrate_all_state(tmp_path)
    assert json.loads(path.read_text(encoding="utf-8")) == future

    path.write_text('{"version": 1, "version": 1}', encoding="utf-8")
    with pytest.raises(MigrationError, match="duplicate JSON key"):
        migrate_all_state(tmp_path)


@pytest.mark.parametrize("in_intent", (False, True))
def test_saved_limit_is_enforced_in_writes_reads_and_migration(directory, in_intent):
    store = GrantStore(directory)

    def with_balance(record, seconds):
        saved = SavedBalance(seconds)
        if in_intent:
            return replace(record, intent=replace(record.intent, saved=saved))
        return replace(record, saved=saved)

    before = store.write(with_balance(paused_record(store), MAX_CREDIT_SECONDS))
    assert store.load(UID, USERNAME) == before
    assert migrate_all_state(directory.parent) == 0

    invalid = with_balance(before, MAX_CREDIT_SECONDS + 1)
    with pytest.raises(GrantStoreError, match="saved balance"):
        store.write(invalid)
    assert store.load(UID, USERNAME) == before

    write_raw(directory, invalid.document())
    with pytest.raises(GrantStoreError, match="saved balance"):
        store.load(UID, USERNAME)
    with pytest.raises(MigrationError, match="failed current validation") as failure:
        migrate_all_state(directory.parent)
    assert isinstance(failure.value.__cause__, GrantStoreError)
    assert "saved balance" in str(failure.value.__cause__)


def test_full_saved_balance_can_start_with_full_daily_allowance(directory):
    store = GrantStore(directory)
    saved = SavedBalance(MAX_CREDIT_SECONDS)
    destination = (1_700_000_000, MAX_CREDIT_SECONDS + MAX_DAILY_LIMIT_MINUTES * 60)
    intent = RedeemIntent((0, 0), destination, 0, True, fixed_credit_seconds=saved.seconds)
    pending = store.write(replace(store.load(UID, USERNAME), saved=saved, intent=intent))
    assert store.load(UID, USERNAME) == pending

    fixed = FixedGrant(destination, credit_seconds=intent.fixed_credit_seconds)
    settled = store.write(replace(pending, fixed=fixed, saved=None, intent=None))
    assert store.load(UID, USERNAME) == settled
    with pytest.raises(GrantStoreError, match="fixed credit"):
        store.write(replace(settled, fixed=replace(fixed, credit_seconds=MAX_CREDIT_SECONDS + 1)))
    assert store.load(UID, USERNAME) == settled


NOW = 1_700_000_000
MINUTE = 60


@pytest.mark.parametrize("daily, running, saved, added, beyond, usable, merged", (
    (0, 0, 0, 5 * MINUTE, 0, 0, 5 * MINUTE),
    (30 * MINUTE, 0, 0, 5 * MINUTE, 0, 30 * MINUTE, 5 * MINUTE),
    (10 * MINUTE, 20 * MINUTE, 0, 0, 10 * MINUTE, 20 * MINUTE, 10 * MINUTE),
    (20 * MINUTE, 20 * MINUTE, 7, 0, 0, 20 * MINUTE, 7),
    (30 * MINUTE, 20 * MINUTE, 20 * MINUTE, 0, 0, 30 * MINUTE, 20 * MINUTE),
    (0, 18 * MINUTE, 20 * MINUTE, 0, 18 * MINUTE, 18 * MINUTE, 38 * MINUTE),
))
def test_balance_arithmetic_conserves_daily_running_and_saved_seconds(
        daily, running, saved, added, beyond, usable, merged):
    # X is the running time beyond daily time; saving it keeps D + X == U.
    assert beyond_daily_seconds(daily, running) == beyond
    assert daily + beyond == usable == max(daily, running)
    assert merged_saved_seconds(saved, added + beyond) == merged
    # Immediate approval and redemption share max(D, A) + seconds.
    assert calculate_active_extension_seconds(daily, running, saved) == usable + saved


def test_balance_arithmetic_refuses_values_beyond_the_public_and_saved_limits():
    assert merged_saved_seconds(MAX_CREDIT_SECONDS - 1, 1) == MAX_CREDIT_SECONDS
    for saved, added in ((MAX_CREDIT_SECONDS, 1), (-1, 2), (1.5, 1), (True, 1), (0, UINT32_MAX + 1)):
        with pytest.raises(ValueError):
            merged_saved_seconds(saved, added)
    with pytest.raises(InvalidRequest):
        calculate_active_extension_seconds(0, UINT32_MAX, 1)
    with pytest.raises(ValueError):
        beyond_daily_seconds(-1, 0)

    assert remaining_seconds((NOW - 100, 60), NOW) == 0
    assert remaining_seconds((NOW - 60, 1200), NOW) == 1140
    assert remaining_seconds((UINT64_MAX, 0), UINT64_MAX) == 0
    for grant, now in (((UINT64_MAX + 1, 1), NOW), ((NOW, UINT32_MAX + 1), NOW),
                       ((NOW, 1), -1), ((NOW, 1.0), NOW), ((False, 1), NOW)):
        with pytest.raises(ValueError):
            remaining_seconds(grant, now)


def test_remaining_seconds_excludes_the_wait_before_issuance():
    issued, duration = grant = (NOW + 600, UINT32_MAX - 500)
    assert remaining_seconds(grant, NOW) == duration
    assert remaining_seconds(grant, issued) == duration
    assert remaining_seconds(grant, issued + 10) == duration - 10


def test_running_mode_is_derived_from_the_recorded_fixed_tuple_only():
    live = (NOW - 60, 1200)
    empty = GrantRecord(UID, USERNAME)
    fixed = replace(empty, revision=3, fixed=FixedGrant(live),
                    saved=SavedBalance(600, 600))
    paused = replace(fixed, fixed=FixedGrant(live, ended_by_pause=True))

    assert running_mode(fixed, live, 1140) == "fixed"
    # Pre-feature, external and rest-of-day tuples never match the record.
    assert running_mode(empty, live, 1140) == "deadline"
    assert running_mode(fixed, (NOW - 60, 1201), 1141) == "deadline"
    assert running_mode(fixed, (0, 0), 0) == "none"
    assert running_mode(fixed, live, 0) == "none"
    assert running_mode(paused, live, 1140) == "none"
