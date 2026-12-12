"""Versioned, retry-safe migrations for application-owned persistent data."""

from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from .config import UINT32_MAX
from .preferences import FORMAT_VERSION, validate_preferences


STATE_DIRECTORY = Path("/var/lib/oh-no-parent-control")
PREFERENCES_DIRECTORY = STATE_DIRECTORY / "preferences"
GRANTS_DIRECTORY = STATE_DIRECTORY / "grants"
MIGRATION_MARKER = STATE_DIRECTORY / "migration-in-progress"
MIGRATION_LOCK = STATE_DIRECTORY / "data-migration.lock"
UID_RECORD_RE = re.compile(r"^(0|[1-9][0-9]*)\.json$")

Migration = Callable[[dict[str, Any]], dict[str, Any]]
Validator = Callable[[object], object]

# Once a migration has shipped it is part of the on-disk compatibility
# contract. Never alter or remove an existing entry; append N -> N + 1 here.
def migrate_preferences_v1_to_v2(raw: dict[str, Any]) -> dict[str, Any]:
    """Add the empty wildcard collection without altering prior policy."""
    migrated = dict(raw)
    migrated["version"] = 2
    migrated["apps"] = {
        desktop_id: {**entry, "patterns": []}
        for desktop_id, entry in raw.get("apps", {}).items()
    }
    return migrated


def migrate_preferences_v2_to_v3(raw: dict[str, Any]) -> dict[str, Any]:
    """Record whether an existing saved pattern is a user match-rule override."""
    migrated = dict(raw)
    migrated["version"] = 3
    migrated["apps"] = {
        desktop_id: {
            **entry,
            # A legacy wildcard could only have been typed into the old editor,
            # so retain it as a user choice. Exact legacy entries use defaults.
            "user_saved_match_rule": bool(entry.get("patterns")),
        }
        for desktop_id, entry in raw.get("apps", {}).items()
    }
    return migrated


def migrate_preferences_v3_to_v4(raw: dict[str, Any]) -> dict[str, Any]:
    """Add personal language without changing any policy or request choice."""
    if set(raw) not in (
            {"version", "parent_control_enabled", "apps", "request"},
            {"version", "parent_control_enabled", "daily_time_limit_minutes", "apps", "request"}):
        # A malformed policy record must never turn into a valid personal-only
        # record merely because the current schema admits that new variant.
        raise MigrationError("version-3 record has invalid policy keys")
    return {**raw, "version": 4, "personal": {"language": ""}}


PREFERENCE_MIGRATIONS: dict[int, Migration] = {
    1: migrate_preferences_v1_to_v2,
    2: migrate_preferences_v2_to_v3,
    3: migrate_preferences_v3_to_v4,
}

def migrate_whats_new_v1_to_v2(raw: dict[str, Any]) -> dict[str, Any]:
    """Old history cannot recover the last upgrade; do not guess its origin."""
    if set(raw) != {"version", "first_version", "current_version"}:
        raise MigrationError("version-1 installation history has invalid keys")
    return {**raw, "version": 2, "previous_version": raw["current_version"]}


WHATS_NEW_INSTALLATION_MIGRATIONS: dict[int, Migration] = {
    1: migrate_whats_new_v1_to_v2,
}

def migrate_grant_v1_to_v2(raw: dict[str, Any]) -> dict[str, Any]:
    """Reserve legacy saved time and preserve pending work for broker recovery."""
    from .grant_store import parse_legacy_grant_record

    return parse_legacy_grant_record(raw).document()


GRANT_MIGRATIONS: dict[int, Migration] = {1: migrate_grant_v1_to_v2}


class MigrationError(RuntimeError):
    """Persistent state cannot be migrated without risking data loss."""


def _object_without_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise MigrationError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def migrate_document(raw: object, *, current_version: int,
                     migrations: Mapping[int, Migration],
                     validator: Validator) -> tuple[object, bool]:
    """Migrate one decoded document and validate its current representation."""
    if not isinstance(raw, dict):
        raise MigrationError("state record must be a JSON object")
    version = raw.get("version")
    if type(version) is not int or version < 1:
        raise MigrationError("state record has an invalid schema version")
    if version > current_version:
        raise MigrationError(
            f"state schema {version} is newer than supported schema {current_version}"
        )

    migrated = raw
    changed = False
    while version < current_version:
        migration = migrations.get(version)
        if migration is None:
            raise MigrationError(
                f"no migration is registered from schema {version}"
            )
        try:
            candidate = migration(migrated)
        except MigrationError:
            raise
        except Exception as error:
            raise MigrationError(
                f"migration from schema {version} failed"
            ) from error
        if not isinstance(candidate, dict) or candidate is migrated:
            raise MigrationError(
                f"migration from schema {version} must return a new object"
            )
        next_version = candidate.get("version")
        if type(next_version) is not int or next_version != version + 1:
            raise MigrationError(
                f"migration from schema {version} did not produce schema {version + 1}"
            )
        migrated = candidate
        version = next_version
        changed = True

    try:
        validated = validator(migrated)
    except Exception as error:
        raise MigrationError(
            f"state schema {current_version} failed current validation"
        ) from error
    return validated, changed


def _read_record(path: Path) -> tuple[object, os.stat_result]:
    try:
        file_stat = path.lstat()
    except OSError as error:
        raise MigrationError(f"cannot inspect {path.name}: {error.strerror}") from error
    if not stat.S_ISREG(file_stat.st_mode):
        raise MigrationError(f"state record is not a regular file: {path.name}")
    if file_stat.st_uid != os.geteuid():
        raise MigrationError(f"state record has an unexpected owner: {path.name}")
    if stat.S_IMODE(file_stat.st_mode) != 0o600:
        raise MigrationError(f"state record has unsafe permissions: {path.name}")

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            opened_stat = os.fstat(stream.fileno())
            if (opened_stat.st_dev, opened_stat.st_ino) != (file_stat.st_dev, file_stat.st_ino):
                raise MigrationError(f"state record changed while opening: {path.name}")
            return json.load(stream, object_pairs_hook=_object_without_duplicate_keys), file_stat
    except MigrationError:
        raise
    # ValueError includes JSONDecodeError and the integer-digit limit.
    except (OSError, ValueError, RecursionError) as error:
        raise MigrationError(f"cannot read state record {path.name}") from error


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


class _StateRecordReplaced(MigrationError):
    """The file replacement succeeded, but the directory sync failed."""


def _atomic_write(path: Path, value: object, file_stat: os.stat_result, *,
                  before_replace: Callable[[], None] | None = None) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=f".{path.stem}.", dir=path.parent)
    temporary = Path(temporary_name)
    replaced = False
    try:
        os.fchmod(descriptor, 0o600)
        os.fchown(descriptor, file_stat.st_uid, file_stat.st_gid)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if before_replace is not None:
            before_replace()
        os.replace(temporary, path)
        replaced = True
    except OSError as error:
        raise MigrationError(f"cannot replace state record {path.name}") from error
    finally:
        if not replaced:
            temporary.unlink(missing_ok=True)
    try:
        _fsync_directory(path.parent)
    except OSError as error:
        raise _StateRecordReplaced(f"cannot replace state record {path.name}") from error


def migrate_preferences(directory: Path = PREFERENCES_DIRECTORY, *,
                        current_version: int = FORMAT_VERSION,
                        migrations: Mapping[int, Migration] = PREFERENCE_MIGRATIONS,
                        validator: Validator = validate_preferences) -> int:
    """Migrate all preference records, returning the number rewritten."""
    return _migrate_uid_records(directory, "preference", current_version=current_version,
                                migrations=migrations, validator=validator)


def migrate_grants(directory: Path = GRANTS_DIRECTORY) -> int:
    """Provision private grant storage and validate it before broker startup."""
    from .grant_store import FORMAT_VERSION as GRANT_FORMAT_VERSION, validate_grant_record

    try:
        try:
            directory.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            os.chmod(directory, 0o700)
            _fsync_directory(directory.parent)
        info = directory.lstat()
    except OSError as error:
        raise MigrationError("grant directory is unavailable") from error
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or
            info.st_mode & 0o077):
        raise MigrationError("grant directory has unsafe ownership or permissions")
    return _migrate_uid_records(directory, "grant", current_version=GRANT_FORMAT_VERSION,
                                migrations=GRANT_MIGRATIONS, validator=validate_grant_record)


def _migrate_uid_records(directory: Path, family: str, *, current_version: int,
                         migrations: Mapping[int, Migration], validator: Validator) -> int:
    if not directory.exists():
        return 0
    directory_stat = directory.lstat()
    if not stat.S_ISDIR(directory_stat.st_mode):
        raise MigrationError(f"{family} path is not a directory")
    if directory_stat.st_uid != os.geteuid() or directory_stat.st_mode & 0o022:
        raise MigrationError(f"{family} directory has unsafe ownership or permissions")

    records = []
    for path in directory.iterdir():
        match = UID_RECORD_RE.fullmatch(path.name)
        if match is None:
            if path.name.endswith(".json"):
                raise MigrationError(f"invalid {family} record name: {path.name}")
            continue
        uid = int(match.group(1))
        if uid > UINT32_MAX:
            raise MigrationError(f"{family} UID is out of range: {path.name}")
        records.append((uid, path))

    rewritten = 0
    for _uid, path in sorted(records):
        raw, file_stat = _read_record(path)
        migrated, changed = migrate_document(
            raw,
            current_version=current_version,
            migrations=migrations,
            validator=validator,
        )
        if changed:
            _atomic_write(path, migrated, file_stat)
            rewritten += 1
    return rewritten


def configure_whats_new(state_directory: Path, product_path: Path) -> int:
    """Remember only the latest upgrade range; same-version retries preserve it."""
    from .whats_new import (
        INSTALLATION_FORMAT_VERSION, WhatsNewError, product_version, read_document,
        validate_installation, version_key,
    )
    history_path = state_directory / "whats-new-installation.json"
    previous_path = state_directory / "previous-product.json"
    try:
        product = read_document(product_path)
        if not isinstance(product, dict) or set(product) != {"version"}:
            raise WhatsNewError("invalid product metadata")
        current = product_version(product["version"])
        previous = None
        if previous_path.exists() or previous_path.is_symlink():
            previous, _ = _read_record(previous_path)
            if not isinstance(previous, dict) or set(previous) != {"version"}:
                raise WhatsNewError("invalid previous product metadata")
            previous = product_version(previous["version"])
        if history_path.exists() or history_path.is_symlink():
            raw, file_stat = _read_record(history_path)
            history, _ = migrate_document(
                raw, current_version=INSTALLATION_FORMAT_VERSION,
                migrations=WHATS_NEW_INSTALLATION_MIGRATIONS, validator=validate_installation)
            if version_key(current) < version_key(history["current_version"]):
                raise WhatsNewError("product downgrade is unsupported")
            first = history["first_version"]
            previous = (history["current_version"] if current != history["current_version"]
                        else history["previous_version"])
        else:
            file_stat = state_directory.stat()
            first = previous if previous is not None else current
            previous = first
            raw = None
        result = validate_installation({"version": INSTALLATION_FORMAT_VERSION, "first_version": first,
                                        "previous_version": previous, "current_version": current})
        changed = result != raw
        if changed:
            _atomic_write(history_path, result, file_stat)
        # The origin is now durable. This bootstrap input is no longer needed.
        previous_path.unlink(missing_ok=True)
        return int(changed)
    except (WhatsNewError, OSError) as error:
        raise MigrationError("cannot configure release installation history") from error


def migrate_all_state(state_directory: Path = STATE_DIRECTORY, *,
                      product_path: Path | None = None) -> int:
    """Run every registered data-family migration under one process lock."""
    try:
        state_stat = state_directory.lstat()
    except FileNotFoundError:
        state_directory.mkdir(parents=True, mode=0o700)
        state_stat = state_directory.lstat()
    if (not stat.S_ISDIR(state_stat.st_mode) or
            state_stat.st_uid != os.geteuid() or state_stat.st_mode & 0o022):
        raise MigrationError("state directory has unsafe ownership or permissions")
    os.chmod(state_directory, 0o700)
    lock_path = state_directory / MIGRATION_LOCK.name
    lock_flags = (os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0) |
                  getattr(os, "O_NOFOLLOW", 0))
    try:
        descriptor = os.open(lock_path, lock_flags, 0o600)
    except OSError as error:
        raise MigrationError("cannot open the data-migration lock") from error
    try:
        lock_stat = os.fstat(descriptor)
        if not stat.S_ISREG(lock_stat.st_mode) or lock_stat.st_uid != os.geteuid():
            raise MigrationError("data-migration lock has unsafe ownership")
        os.fchmod(descriptor, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        rewritten = migrate_preferences(state_directory / "preferences")
        rewritten += migrate_grants(state_directory / GRANTS_DIRECTORY.name)
        if product_path is not None:
            rewritten += configure_whats_new(state_directory, product_path)
        return rewritten
    finally:
        os.close(descriptor)


def main() -> int:
    from common.oh_no_parent_control_ui.diagnostic_events import (
        get_logger, error_code, configure_console,
    )
    configure_console()
    LOG = get_logger("migration")
    if os.geteuid() != 0:
        raise SystemExit("onpc.migration: must run as root")
    LOG.info("migration.started")
    try:
        from .whats_new import PRODUCT_PATH
        rewritten = migrate_all_state(product_path=PRODUCT_PATH)
    except MigrationError as error:
        LOG.error("migration.failed", error_type=error_code(error))
        return 1
    LOG.info("migration.completed", rewritten_count=rewritten)
    return 0


if __name__ == "__main__":
    from common.oh_no_parent_control_ui.diagnostic_events import run_cli
    raise SystemExit(run_cli(main))
