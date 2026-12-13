import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from oh_no_parent_control.preferences import PreferenceStore

from oh_no_parent_control.uninstall import (
    UninstallCleaner, UninstallCleanupError, managed_uids,
)


class Accounts:
    def __init__(self, uids):
        self.values = {
            uid: {
                "limit_type": 1,
                "daily_limit": 3600,
                "extension": (100, 200),
                "filter": (False, ("/usr/bin/game",)),
            }
            for uid in uids
        }
        self.events = []
        self.fail_uid = None
        self.sync_count = 0

    def _set(self, uid, key, value):
        self.events.append(("set", key, uid, value))
        if uid == self.fail_uid and key == "daily_limit":
            raise RuntimeError("fixture failure")
        self.values[uid][key] = value
        # Model Malcontent's assertion after *every* property notification,
        # rather than only checking the final state after uninstall/rollback.
        if (self.values[uid]["limit_type"] == 0 and
                any(self.values[uid]["extension"])):
            raise AssertionError("active grant without time limits")

    def set_limit_type(self, uid, value):
        self._set(uid, "limit_type", value)

    def set_daily_limit(self, uid, value):
        self._set(uid, "daily_limit", value)

    def set_extension(self, uid, value):
        self._set(uid, "extension", value)

    def set_filter(self, uid, value):
        self._set(uid, "filter", value)

    def get_limit_type(self, uid):
        return self.values[uid]["limit_type"]

    def get_daily_limit(self, uid):
        return self.values[uid]["daily_limit"]

    def get_extension(self, uid):
        return self.values[uid]["extension"]

    def get_filter(self, uid):
        return self.values[uid]["filter"]

    def sync_execution_policy(self):
        self.sync_count += 1


class Extensions:
    def __init__(self):
        self.events = []

    def removal_state(self, uid):
        return (True, False, True)

    def restore_removal_state(self, uid, state):
        self.events.append((uid, state))

    def set_enabled(self, uid, enabled):
        self.events.append((uid, enabled))

    def remove(self, uid):
        self.events.append((uid, "removed"))


class Policy:
    def __init__(self):
        self.remove_count = 0

    def remove(self):
        self.remove_count += 1


class Preferences:
    def __init__(self, enabled=True):
        self.enabled = enabled

    def load(self, _uid):
        return {"parent_control_enabled": self.enabled}


class UninstallTests(unittest.TestCase):
    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_abort_remove_restores_only_previously_owned_snap_denials_before_grants(self, _geteuid):
        accounts = Accounts((1001, 1002))
        target = "/snap/bin/firefox"
        prefs = mock.Mock()
        prefs.load.return_value = {"apps": {"browser": {"state": "permanent", "targets": [target]}}}
        snap = mock.Mock()
        snap.owns.side_effect = lambda uid: uid == 1001
        snap.sync.side_effect = lambda uid, *_: self.assertEqual(accounts.values[uid]["extension"], (0, 0))
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "uninstall-enforcement.json"
            cleaner = UninstallCleaner(accounts, None, Policy(), prefs, snapshot,
                                       snapshot_owner=os.getuid(), snap_policy=snap)
            cleaner.remove((1001, 1002))
            snap.remove.assert_called_once_with()
            cleaner.restore()
            snap.sync.assert_called_once_with(1001, (target,), (target,))
            self.assertEqual(accounts.values[1001]["extension"], (100, 200))
            self.assertFalse(snapshot.exists())

    def test_aborted_remove_restores_validated_early_wildcard_mode(self):
        from oh_no_parent_control import uninstall, execution_policy
        for action in ('remove', 'restore'):
            with (self.subTest(action=action),
                    mock.patch('sys.argv', ['uninstall', '--' + action]),
                    mock.patch.object(uninstall.os, 'geteuid', return_value=0),
                    mock.patch.object(uninstall, 'configure_console'),
                    mock.patch.object(uninstall, 'managed_uids', return_value=()),
                    mock.patch.object(uninstall, 'UninstallCleaner') as cleaner,
                    mock.patch('gi.repository.Gio.bus_get_sync'),
                    mock.patch('oh_no_parent_control.adapters.AccountsService'),
                    mock.patch.object(uninstall, '_extension_cleanup'),
                    mock.patch('oh_no_parent_control.preferences.PreferenceStore'),
                    mock.patch.object(execution_policy, 'originally_permissive_policy', return_value=True) as mode,
                    mock.patch.object(execution_policy, 'FapolicydPolicy') as policy):
                self.assertEqual(uninstall.main(), 0)
                policy.assert_called_once_with(early_pattern_guards=action == 'restore')
                if action == 'restore':
                    mode.assert_called_once_with()
                    cleaner.return_value.restore.assert_called_once_with()
                else:
                    mode.assert_not_called()
                    cleaner.return_value.remove.assert_called_once_with(())

    def test_extension_cleanup_is_omitted_only_without_shell_or_schema(self):
        from oh_no_parent_control import uninstall
        from oh_no_parent_control.extension_manager import SCHEMA

        for shell, schema, expected in (
                (False, False, False),  # Plasma without GNOME Shell.
                (False, True, True),    # Persistent GNOME settings remain available.
                (True, False, True)):   # An incomplete GNOME install must still verify cleanup.
            with (self.subTest(shell=shell, schema=schema),
                    mock.patch.object(uninstall, "GNOME_SHELL") as executable,
                    mock.patch("oh_no_parent_control.extension_manager.ExtensionManager") as manager):
                executable.lstat.side_effect = None if shell else FileNotFoundError
                source = mock.Mock()
                source.lookup.return_value = object() if schema else None
                gio = SimpleNamespace(SettingsSchemaSource=mock.Mock())
                gio.SettingsSchemaSource.get_default.return_value = source

                self.assertIs(uninstall._extension_cleanup(gio), manager.return_value if expected else None)
                if not shell:
                    source.lookup.assert_called_once_with(SCHEMA, True)

    def test_personal_only_accounts_are_not_enforcement_cleanup_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            store = PreferenceStore(directory)
            for uid in (0, 991, 1001, 1003):
                store.update_language(uid, "fr")
            # A real policy save claims policy ownership even with defaults.
            store.save(1001, store.load(1001))
            before = {path.name: path.read_bytes() for path in directory.iterdir()}
            lookup = mock.Mock(side_effect=lambda uid: SimpleNamespace(pw_uid=uid))
            self.assertEqual(managed_uids(directory, required_owner=os.getuid(),
                                          account_lookup=lookup), (1001,))
            lookup.assert_called_once_with(1001)
            self.assertEqual({path.name: path.read_bytes() for path in directory.iterdir()}, before)

    def test_discovers_only_secure_extant_uid_records(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "1002.json").write_text("{}", encoding="utf-8")
            (directory / "1001.json").write_text("{}", encoding="utf-8")
            (directory / "deleted-1003.json").write_text("{}", encoding="utf-8")
            (directory / "1002.json").chmod(0o600)
            (directory / "1001.json").chmod(0o600)
            lookup = mock.Mock(side_effect=lambda uid: (
                SimpleNamespace(pw_uid=uid) if uid == 1002 else (_ for _ in ()).throw(KeyError(uid))
            ))

            result = managed_uids(
                directory, required_owner=os.getuid(), account_lookup=lookup,
            )

        self.assertEqual(result, (1002,))

    def test_rejects_an_unsafe_preference_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            record = directory / "1001.json"
            record.write_text("{}", encoding="utf-8")
            record.chmod(0o666)

            with self.assertRaisesRegex(UninstallCleanupError, "ownership is unsafe"):
                managed_uids(
                    directory, required_owner=os.getuid(),
                    account_lookup=lambda uid: SimpleNamespace(pw_uid=uid),
                )

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_clears_and_verifies_every_derived_state(self, _geteuid):
        accounts = Accounts((1001, 1002))
        extensions = Extensions()
        policy = Policy()

        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "uninstall-enforcement.json"
            UninstallCleaner(
                accounts, extensions, policy, Preferences(), snapshot,
                snapshot_owner=os.getuid(),
            ).remove((1001, 1002))

            self.assertTrue(snapshot.exists())

        for values in accounts.values.values():
            self.assertEqual(values, {
                "limit_type": 0,
                "daily_limit": 0,
                "extension": (0, 0),
                "filter": (False, ()),
            })
        self.assertEqual(
            extensions.events, [(1001, "removed"), (1002, "removed")],
        )
        self.assertEqual(policy.remove_count, 1)

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_attempts_all_accounts_and_policy_before_reporting_failure(self, _geteuid):
        accounts = Accounts((1001, 1002))
        accounts.fail_uid = 1001
        extensions = Extensions()
        policy = Policy()

        with tempfile.TemporaryDirectory() as temporary, self.assertRaisesRegex(
                UninstallCleanupError, "could not be verified"):
            UninstallCleaner(
                accounts, extensions, policy, Preferences(),
                Path(temporary) / "uninstall-enforcement.json",
                snapshot_owner=os.getuid(),
            ).remove((1001, 1002))

        self.assertIn(("set", "filter", 1002, (False, ())), accounts.events)
        self.assertEqual(policy.remove_count, 1)

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_abort_remove_restores_the_exact_snapshot(self, _geteuid):
        for has_shell in (True, False):
            with self.subTest(has_shell=has_shell), tempfile.TemporaryDirectory() as temporary:
                accounts = Accounts((1001,))
                extensions = Extensions() if has_shell else None
                policy = Policy()
                snapshot = Path(temporary) / "uninstall-enforcement.json"
                cleaner = UninstallCleaner(
                    accounts, extensions, policy, Preferences(), snapshot,
                    snapshot_owner=os.getuid(),
                )
                cleaner.remove((1001,))
                self.assertEqual(accounts.values[1001], {
                    "limit_type": 0,
                    "daily_limit": 0,
                    "extension": (0, 0),
                    "filter": (False, ()),
                })
                self.assertEqual(policy.remove_count, 1)
                cleaner.restore()

                self.assertFalse(snapshot.exists())
                self.assertEqual(accounts.values[1001], {
                    "limit_type": 1,
                    "daily_limit": 3600,
                    "extension": (100, 200),
                    "filter": (False, ("/usr/bin/game",)),
                })
                if extensions is not None:
                    self.assertEqual(extensions.events, [(1001, "removed"), (1001, (True, False, True))])
                self.assertEqual(accounts.sync_count, 1)

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_abort_remove_preserves_absent_extension_for_plasma_child_with_controls_on(self, _geteuid):
        from oh_no_parent_control.extension_manager import (
            DISABLED_KEY, DISABLE_ALL_KEY, ENABLED_KEY, ExtensionManager,
        )

        accounts = Accounts((1001,))
        extension_manager = ExtensionManager()
        user = SimpleNamespace(pw_uid=1001)
        settings = {
            ENABLED_KEY: ["another-enabled-extension"],
            DISABLED_KEY: ["another-disabled-extension"],
            DISABLE_ALL_KEY: True,
        }
        before = settings.copy()
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "snapshot"
            cleaner = UninstallCleaner(
                accounts, extension_manager, Policy(), Preferences(enabled=True), snapshot,
                snapshot_owner=os.getuid(),
            )
            with (
                mock.patch.object(extension_manager, "_account_with_verified_home", return_value=user),
                mock.patch.object(extension_manager, "_shell_owner", return_value=None),
                mock.patch.object(extension_manager, "_list", side_effect=lambda _user, key: settings[key]),
                mock.patch.object(extension_manager, "_set_list") as write_list,
                mock.patch.object(extension_manager, "_set_boolean") as write_switch,
            ):
                cleaner.remove((1001,))
                state = json.loads(snapshot.read_text())["accounts"][0]
                self.assertEqual(state["extension_state"], [False, False, False])
                cleaner.restore()
                write_list.assert_not_called()
                write_switch.assert_not_called()
            self.assertFalse(snapshot.exists())
        self.assertEqual(settings, before)
        self.assertEqual(accounts.get_limit_type(1001), 1)
        self.assertEqual(accounts.get_extension(1001), (100, 200))

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_abort_remove_still_restores_a_version_one_snapshot(self, _geteuid):
        accounts = Accounts((1001,))
        extensions = Extensions()
        with tempfile.TemporaryDirectory() as temporary:
            snapshot = Path(temporary) / "snapshot"
            snapshot.write_text(json.dumps({"version": 1, "accounts": [{
                "uid": 1001, "extension_enabled": True, "limit_type": 1, "daily_limit": 3600,
                "active_extension": [100, 200], "app_filter": [False, ["/usr/bin/game"]],
            }]}))
            snapshot.chmod(0o600)
            UninstallCleaner(
                accounts, extensions, Policy(), Preferences(), snapshot,
                snapshot_owner=os.getuid(),
            ).restore()
            self.assertFalse(snapshot.exists())
        self.assertEqual(extensions.events, [(1001, True)])

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_failed_grant_clear_does_not_disable_limits(self, _geteuid):
        accounts = Accounts((1001,))
        accounts.set_extension = mock.Mock(side_effect=RuntimeError("write failed"))
        with tempfile.TemporaryDirectory() as temporary:
            cleaner = UninstallCleaner(
                accounts, Extensions(), Policy(), Preferences(),
                Path(temporary) / "snapshot", snapshot_owner=os.getuid(),
            )
            with self.assertRaises(UninstallCleanupError):
                cleaner.remove((1001,))
        self.assertEqual(accounts.get_limit_type(1001), 1)
        self.assertEqual(accounts.get_filter(1001), (False, ()))

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_unverified_grant_clear_does_not_disable_limits(self, _geteuid):
        accounts = Accounts((1001,))
        accounts.set_extension = mock.Mock()  # Simulate an ignored write.
        with tempfile.TemporaryDirectory() as temporary:
            cleaner = UninstallCleaner(
                accounts, Extensions(), Policy(), Preferences(),
                Path(temporary) / "snapshot", snapshot_owner=os.getuid(),
            )
            with self.assertRaises(UninstallCleanupError):
                cleaner.remove((1001,))
        self.assertEqual(accounts.get_limit_type(1001), 1)

    @mock.patch("oh_no_parent_control.uninstall.os.geteuid", return_value=0)
    def test_failed_limit_restore_never_reintroduces_grant(self, _geteuid):
        accounts = Accounts((1001,))
        with tempfile.TemporaryDirectory() as temporary:
            cleaner = UninstallCleaner(
                accounts, Extensions(), Policy(), Preferences(),
                Path(temporary) / "snapshot", snapshot_owner=os.getuid(),
            )
            cleaner.remove((1001,))
            accounts.set_limit_type = mock.Mock(side_effect=RuntimeError("write failed"))
            with self.assertRaises(UninstallCleanupError):
                cleaner.restore()
        self.assertEqual(accounts.get_extension(1001), (0, 0))


if __name__ == "__main__":
    unittest.main()
