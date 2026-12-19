import errno
import hashlib
import json
import os
import stat
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from oh_no_parent_control.catalog import suggested_patterns
from oh_no_parent_control import execution_refusal_probe as refusal
from oh_no_parent_control import snap_policy
from oh_no_parent_control.core import AccessDenied, entry_effect
from oh_no_parent_control.snap_identity import SnapApp, SnapError
from oh_no_parent_control.execution_policy import (
    ExecutionPolicyError, FapolicydPolicy, originally_permissive_policy,
    _read_policy_mode_file,
)


class ExecutionPolicyTests(unittest.TestCase):
    def test_early_wildcard_mode_requires_committed_provenance_and_owned_fallback(self):
        valid = {'purpose': 'onpc-fedora-original-execution-policy-v1', 'basis': 'absent',
                 'active': False, 'enabled': False, 'permissive': True}
        for basis in ('absent', 'dependency'):
            with self.subTest(basis=basis), mock.patch(
                    'platform.freedesktop_os_release',
                    side_effect=OSError('release identity unavailable')), mock.patch(
                    'oh_no_parent_control.execution_policy._read_policy_mode_file',
                    side_effect=[json.dumps({**valid, 'basis': basis}).encode(), b'policy', b'policy', b'policy']):
                self.assertTrue(originally_permissive_policy())
        for record in (None, {**valid, 'permissive': False},
                       {**valid, 'basis': 'preserve', 'permissive': False, 'active': True}):
            with self.subTest(record=record), mock.patch(
                    'oh_no_parent_control.execution_policy._read_policy_mode_file',
                    return_value=None if record is None else json.dumps(record).encode()) as read:
                self.assertFalse(originally_permissive_policy())
                self.assertEqual(read.call_count, 1)
        for fault in ({**valid, 'active': True}, {**valid, 'enabled': True},
                      {**valid, 'active': True, 'permissive': False},
                      {**valid, 'enabled': True, 'permissive': False},
                      {**valid, 'basis': 'preserve'}, {**valid, 'purpose': 'other'},
                      {**valid, 'permissive': 1}, {**valid, 'extra': 'value'}, []):
            with self.subTest(fault=fault), mock.patch(
                    'oh_no_parent_control.execution_policy._read_policy_mode_file',
                    return_value=json.dumps(fault).encode()):
                with self.assertRaises(ExecutionPolicyError):
                    originally_permissive_policy()
        for fallback, witness, payload in ((None, b'policy', b'policy'),
                                          (b'changed', b'policy', b'policy'),
                                          (b'policy', None, b'policy'),
                                          (b'policy', b'policy', b'changed')):
            with self.subTest(fallback=fallback, witness=witness, payload=payload), mock.patch(
                    'oh_no_parent_control.execution_policy._read_policy_mode_file',
                    side_effect=[json.dumps(valid).encode(), fallback, witness, payload]):
                with self.assertRaisesRegex(ExecutionPolicyError, 'not owned'):
                    originally_permissive_policy()

    def test_original_policy_mode_reader_refuses_insecure_files_and_ancestors(self):
        for fault in ('ancestor', 'owner', 'symlink', 'fifo', 'hardlink', 'mode', 'size', 'growth'):
            with self.subTest(fault=fault):
                ancestor = mock.Mock(lstat=mock.Mock(return_value=SimpleNamespace(
                    st_mode=stat.S_IFDIR | (0o777 if fault == 'ancestor' else 0o755), st_uid=0)))
                path = mock.Mock(parents=[ancestor])
                stream = mock.MagicMock()
                stream.__enter__.return_value = stream
                stream.read.return_value = b'x' * (4097 if fault == 'growth' else 2)
                kind = {'symlink': stat.S_IFLNK, 'fifo': stat.S_IFIFO}.get(fault, stat.S_IFREG)
                info = SimpleNamespace(st_mode=kind |
                                       (0o644 if fault == 'mode' else 0o600),
                                       st_uid=1000 if fault == 'owner' else 0,
                                       st_nlink=2 if fault == 'hardlink' else 1,
                                       st_size=4097 if fault == 'size' else 2)
                with (mock.patch('oh_no_parent_control.execution_policy.os.open', return_value=91) as opened,
                      mock.patch('oh_no_parent_control.execution_policy.os.fdopen', return_value=stream),
                      mock.patch('oh_no_parent_control.execution_policy.os.fstat', return_value=info)):
                    with self.assertRaises(ExecutionPolicyError):
                        _read_policy_mode_file(path, mode=0o600)
                    if fault == 'ancestor':
                        opened.assert_not_called()
                    else:
                        self.assertTrue(opened.call_args.args[1] & os.O_NOFOLLOW)
                        self.assertTrue(opened.call_args.args[1] & os.O_NONBLOCK)

    @staticmethod
    def _decision(rules, uid, permission, path, ftype="application/x-executable"):
        """Evaluate the emitted subset using fapolicyd's first-match semantics.

        These are policy event tests, not a substitute for daemon qualification.
        In particular the caller supplies the observed object type explicitly.
        """
        for line in rules.splitlines():
            if not line or line.startswith("#"):
                continue
            subject, obj = line.split(" : ")
            decision, *fields = subject.split()
            subject = dict(field.split("=", 1) for field in fields)
            obj = dict(field.split("=", 1) for field in obj.split())
            assert set(subject) == {"perm", "uid"}
            assert set(obj) <= {"path", "dir", "sha256hash", "ftype"}
            if int(subject["uid"]) != uid or subject["perm"] not in (permission, "any"):
                continue
            if "path" in obj and str(path) != obj["path"]:
                continue
            if "dir" in obj and not str(path).startswith(obj["dir"]):
                continue
            if "ftype" in obj and ftype not in obj["ftype"].split(","):
                continue
            if "sha256hash" in obj and hashlib.sha256(path.read_bytes()).hexdigest() != obj["sha256hash"]:
                continue
            return decision.split("_", 1)[0]
        # The packaged fallback permits operations outside the product blocks.
        return "allow"

    def test_appimage_read_is_denied_before_launcher_can_copy_runtime(self):
        with tempfile.TemporaryDirectory() as temporary:
            for name in ("Lunar.AppImage", "Lunar Client.AppImage", "Lunar,Client.AppImage"):
                with self.subTest(name=name):
                    target = Path(temporary) / name
                    target.write_bytes(b"\x7fELF appimage runtime and payload")
                    rules = FapolicydPolicy.render({1001: (str(target),)})
                    for permission in ("open", "execute"):
                        self.assertEqual(self._decision(rules, 1001, permission, target), "deny")
                        self.assertEqual(self._decision(rules, 1000, permission, target), "allow")
                    # Approving soft apps removes the target from the live filter.
                    approved = FapolicydPolicy.render({1001: ()})
                    self.assertEqual(self._decision(approved, 1001, "open", target), "allow")

    def test_pattern_denies_future_appimage_reads_and_preserves_other_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            old = directory / "Lunar Client-1.AppImage"
            allowed = directory / "pCloud.AppImage"
            library = directory / "other.so"
            document = directory / "My Notes.txt"
            for path in (allowed, library):
                path.write_bytes(b"\x7fELF same bytes")
            allowed.chmod(0o755)
            document.write_text("ordinary document")
            (directory / ".trash").mkdir()
            rules = FapolicydPolicy.render(
                {1001: (str(old),)}, {1001: (f"{directory}/Lunar Client-*.AppImage",)})
            # Install/update AFTER rendering: there must be no rescan window.
            future = directory / "Lunar Client-2.AppImage"
            future.write_bytes(allowed.read_bytes())
            future.chmod(0o755)
            for ftype in ("application/x-executable", "application/x-sharedlib", "application/x-bad-elf"):
                with self.subTest(ftype=ftype):
                    self.assertEqual(self._decision(rules, 1001, "open", future, ftype), "deny")
                    self.assertEqual(self._decision(rules, 1001, "open", allowed, ftype), "allow")
                    self.assertEqual(self._decision(rules, 1001, "open", library, ftype), "allow")
                    self.assertEqual(self._decision(rules, 1000, "open", future, ftype), "allow")
            for name in ("My Notes.txt", "new notes.txt", "photo.png"):
                for ftype in ("text/plain", "image/png"):
                    self.assertEqual(self._decision(rules, 1001, "open", directory / name, ftype), "allow")
            self.assertEqual(self._decision(rules, 1001, "execute", future), "deny")
            self.assertEqual(self._decision(rules, 1001, "open", directory / ".trash" / future.name), "allow")
            self.assertNotIn("allow perm=open uid=1001 : sha256hash=", rules)

    def test_open_denials_precede_enclosing_directory_exceptions(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            child = parent / "nested"
            child.mkdir()
            target = child / "Other.AppImage"
            target.write_bytes(b"\x7fELF blocked")
            rules = FapolicydPolicy.render(
                {1001: (str(target),)},
                {1001: (f"{parent}/Game-*.AppImage", f"{child}/Lunar-*.AppImage")})
            future = child / "Lunar-2.AppImage"
            self.assertEqual(self._decision(rules, 1001, "open", target), "deny")
            self.assertEqual(self._decision(rules, 1001, "open", future), "deny")

    def test_non_executable_elf_with_unsafe_name_omits_entire_pattern_group(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            library = directory / "Other Library.so"
            library.write_bytes(b"\x7fELF library")
            library.chmod(0o644)
            (directory / "safe-subdirectory").mkdir()
            target = directory / "Lunar.AppImage"
            target.write_bytes(b"\x7fELF blocked")
            pattern = f"{directory}/Lunar*.AppImage"
            with self.assertRaises(ExecutionPolicyError):
                FapolicydPolicy.render({1001: (str(target),)}, {1001: (pattern,)})
            issues = []
            rules = FapolicydPolicy.render(
                {1001: (str(target),)}, {1001: (pattern,)}, issues=issues)
            self.assertEqual(issues, [(1001, "pattern", pattern)])
            self.assertNotIn("dir=", rules)
            self.assertEqual(self._decision(rules, 1001, "open", target), "deny")
            library.rename(directory / "OtherLibrary.so")
            rules = FapolicydPolicy.render({1001: (str(target),)}, {1001: (pattern,)})
            self.assertEqual(self._decision(rules, 1001, "open", directory / "Lunar-new.AppImage"), "deny")

    def test_elf_header_inspection_refuses_symlink_and_special_file_replacements(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            target = directory / "target"
            target.write_bytes(b"\x7fELF")
            link = directory / "link"
            link.symlink_to(target)
            fifo = directory / "fifo"
            os.mkfifo(fifo)
            self.assertTrue(FapolicydPolicy._has_elf_header(str(target)))
            with self.assertRaises(OSError):
                FapolicydPolicy._has_elf_header(str(link))
            with self.assertRaises(ExecutionPolicyError):
                FapolicydPolicy._has_elf_header(str(fifo))

    def test_appimage_open_policy_follows_live_soft_approval_and_restoration(self):
        from oh_no_parent_control.adapters import AccountsService
        from oh_no_parent_control.core import UserAccount

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            soft, hard = root / "soft", root / "hard"
            soft.mkdir()
            hard.mkdir()
            soft_target, hard_target = soft / "Lunar Client-1.AppImage", hard / "Game-1.AppImage"
            for target in (soft_target, hard_target):
                target.write_bytes(b"\x7fELF " + target.name.encode())
            preferences = mock.Mock()
            preferences.load.return_value = {"apps": {
                "lunar.desktop": {"state": "conditional", "targets": [str(soft_target)],
                                  "patterns": [f"{soft}/Lunar Client-*.AppImage"]},
                "hard.desktop": {"state": "permanent", "targets": [str(hard_target)],
                                 "patterns": [f"{hard}/Game-*.AppImage"]},
            }}
            policy = FapolicydPolicy(root / "policy.rules")
            accounts = AccountsService(object(), policy, preferences)
            users = (UserAccount(1001, "child", "Child", False, False, True),)
            live = (False, ())

            def write(_uid, _interface, _prop, value, *, expected):
                nonlocal live
                self.assertIsNone(expected)
                allowlist, targets = value.unpack()
                live = (allowlist, tuple(targets))

            with mock.patch.object(accounts, "_set", side_effect=write), \
                    mock.patch.object(accounts, "list_users", return_value=users), \
                    mock.patch.object(accounts, "get_filter", side_effect=lambda _uid: live), \
                    mock.patch.object(policy, "_reload") as reload:
                for include_soft in (True, False, True):
                    accounts.set_filter(1001, (False, (
                        (str(soft_target), str(hard_target)) if include_soft else (str(hard_target),))))
                    rules = policy._rules_path.read_text()
                    expected = "deny" if include_soft else "allow"
                    self.assertEqual(self._decision(rules, 1001, "open", soft_target), expected)
                    future = soft / "Lunar Client-2.AppImage"
                    future.write_bytes(b"\x7fELF new version")
                    self.assertEqual(self._decision(rules, 1001, "open", future), expected)
                    self.assertEqual(self._decision(rules, 1001, "open", hard_target), "deny")
                    self.assertEqual(self._decision(rules, 1000, "open", soft_target), "allow")
            self.assertEqual(reload.call_count, 3)

    def test_generated_lunar_pattern_guards_update_without_integration_hash(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            old = directory / 'Lunar Client-3.7.17-ow_2efff2fd1cdfecc506766be231242432.AppImage'
            updated = directory / 'Lunar Client-3.7.20-ow.AppImage'
            other = directory / 'pCloud_42870ec3026efef69e0bdaa75c9347c4.AppImage'
            for path in (updated, other):
                path.write_bytes(b'app')
                path.chmod(0o755)
            (directory / '.trash').mkdir()
            issues = []
            rules = FapolicydPolicy.render(
                {1001: (str(old),)}, {1001: suggested_patterns(str(old))}, issues=issues)
            self.assertEqual(issues, [])
            self.assertIn(f'deny_syslog perm=execute uid=1001 : dir={directory}/', rules)
            self.assertIn(f'allow perm=execute uid=1001 : path={other}', rules)
            self.assertIn(f'allow perm=execute uid=1001 : dir={directory}/.trash/', rules)
            self.assertNotIn(f'path={updated}', rules)
            self.assertNotIn('sha256hash=', rules)

    def test_recoverable_pattern_failure_keeps_other_rules_and_retries_saved_pattern(self):
        for name in ("Other Client.AppImage", "Other,Client.AppImage"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                broken, healthy = root / "broken", root / "healthy"
                broken.mkdir()
                healthy.mkdir()
                unrelated = broken / name
                unrelated.write_bytes(b"same bytes can also appear under a blocked name")
                unrelated.chmod(0o755)
                lunar = broken / "Lunar Client-1.AppImage"
                lunar.write_bytes(b"lunar")
                lunar.chmod(0o755)
                filters = {1001: (str(lunar), "/usr/bin/game"), 1002: ("/usr/bin/other",)}
                patterns = {1001: (f"{broken}/Lunar Client-*.AppImage",
                                   f"{healthy}/Game-*.AppImage"),
                            1002: (f"{healthy}/Other-*.AppImage",)}
                policy = FapolicydPolicy(root / "policy.rules", tolerate_rule_errors=True)
                with (mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                                 return_value=SimpleNamespace(returncode=0)),
                      mock.patch("oh_no_parent_control.execution_policy.emit_failure") as fault):
                    with self.assertLogs("onpc.execution-policy", level="ERROR") as logs:
                        policy.reconcile(filters, patterns)
                    fault.assert_called_once_with("broker", "operation")
                    rules = policy._rules_path.read_text()
                    self.assertNotIn(f"dir={broken}/", rules)
                    self.assertIn(f"deny_syslog perm=execute uid=1001 : dir={healthy}/", rules)
                    self.assertIn(f"deny_syslog perm=execute uid=1002 : dir={healthy}/", rules)
                    self.assertIn("deny_syslog perm=execute uid=1001 : sha256hash=", rules)
                    self.assertIn("uid=1001 : path=/usr/bin/game", rules)
                    self.assertIn("uid=1002 : path=/usr/bin/other", rules)
                    self.assertNotIn("allow perm=execute uid=1001 : sha256hash=", rules)
                    self.assertEqual(policy.rule_issues, (
                        (1001, "pattern", patterns[1001][0]),))
                    self.assertNotIn(str(root), "\n".join(logs.output))
                    self.assertNotIn("Lunar", "\n".join(logs.output))
                    with self.assertLogs("onpc.execution-policy", level="ERROR") as repeat:
                        policy.reconcile(filters, patterns)
                    self.assertEqual(repeat.output, logs.output)
                    fault.assert_called_once_with("broker", "operation")
                    # Resolving the folder problem restores the SAME saved glob.
                    recovered = unrelated.rename(broken / "Other.AppImage")
                    policy.reconcile(filters, patterns)
                    self.assertEqual(policy.rule_issues, ())
                    self.assertIn(f"deny_syslog perm=execute uid=1001 : dir={broken}/",
                                  policy._rules_path.read_text())
                    fault.assert_called_once_with("broker", "operation")
                    recovered.rename(unrelated)
                    policy.reconcile(filters, patterns)
                    self.assertEqual(fault.call_args_list, [mock.call("broker", "operation")] * 2)

    def test_lunar_pattern_covers_new_versions_even_after_original_disappears(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            old = directory / "Lunar Client-1.AppImage"
            future = directory / "Lunar Client-2.AppImage"
            allowed = directory / "Other.AppImage"
            for path in (future, allowed):
                path.write_bytes(b"identical bytes")
                path.chmod(0o755)
            issues = []
            rules = FapolicydPolicy.render(
                {1001: (str(old),)}, {1001: (f"{directory}/Lunar Client-*.AppImage",)},
                issues=issues,
            )
            self.assertEqual(issues, [])
            self.assertIn(f"deny_syslog perm=execute uid=1001 : dir={directory}/", rules)
            self.assertIn(f"allow perm=execute uid=1001 : path={allowed}", rules)
            self.assertNotIn(str(future), rules)
            self.assertNotIn("sha256hash=", rules)

    def test_local_file_error_does_not_remove_other_exact_denials(self):
        issues = []
        with mock.patch.object(FapolicydPolicy, "_digest", side_effect=PermissionError("private")):
            rules = FapolicydPolicy.render(
                {1001: ("/apps/Unreadable Client.AppImage", "/usr/bin/game")}, issues=issues)
        self.assertIn("uid=1001 : path=/usr/bin/game", rules)
        self.assertEqual(issues, [(1001, "target", "/apps/Unreadable Client.AppImage")])

    def test_invalid_identity_and_reload_failures_are_not_ignored(self):
        with self.assertRaises(ExecutionPolicyError):
            FapolicydPolicy.render({0: ("/usr/bin/game",)}, issues=[])
        with tempfile.TemporaryDirectory() as temporary:
            policy = FapolicydPolicy(Path(temporary) / "policy.rules", tolerate_rule_errors=True)
            with mock.patch.object(policy, "_reload", side_effect=ExecutionPolicyError("reload")):
                with self.assertRaisesRegex(ExecutionPolicyError, "rollback"):
                    policy.reconcile({1001: ("/usr/bin/game",)})

    def test_validation_does_not_publish_uncommitted_warnings(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            invalid = directory / "Other Client.AppImage"
            invalid.write_bytes(b"app")
            invalid.chmod(0o755)
            policy = FapolicydPolicy(directory / "policy.rules", tolerate_rule_errors=True)
            policy.validate({1001: ()}, {1001: (f"{directory}/Lunar*.AppImage",)})
            self.assertEqual(policy.rule_issues, ())
            self.assertFalse(policy._rules_path.exists())

    def test_nested_guards_and_exact_denials_precede_parent_directory_allowances(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            child = parent / "nested"
            child.mkdir()
            target = child / "Other.AppImage"
            rules = FapolicydPolicy.render(
                {1001: (str(target),)},
                {1001: (f"{parent}/Game-*.AppImage", f"{child}/Lunar-*.AppImage")})
            allowance = rules.index(f"allow perm=execute uid=1001 : dir={child}/")
            self.assertLess(rules.index(f"deny_syslog perm=execute uid=1001 : dir={child}/"), allowance)
            self.assertLess(rules.index(f"path={target}"), allowance)

    def test_native_targets_are_denied_for_only_the_managed_uid(self):
        rules = FapolicydPolicy.render({
            1001: ("/usr/bin/game", "app/org.example.Game/x86_64/stable"),
        })

        self.assertIn(
            "deny_syslog perm=execute uid=1001 : path=/usr/bin/game", rules,
        )
        self.assertNotIn("org.example.Game", rules)

    def test_path_with_spaces_uses_stable_executable_identity(self):
        with tempfile.TemporaryDirectory() as temporary:
            appimage = Path(temporary) / "Lunar Client.AppImage"
            appimage.write_bytes(b"lunar")

            rules = FapolicydPolicy.render({1001: (str(appimage),)})

        self.assertIn(
            "deny_syslog perm=execute uid=1001 : "
            "sha256hash=9738b6bf3ae32f433b04b1c3687ac8fec5bf4383b44086c7fb09c5e2a81991cf",
            rules,
        )
        self.assertNotIn("Lunar Client", rules)

    def test_missing_saved_target_does_not_prevent_policy_activation(self):
        rules = FapolicydPolicy.render({
            1001: ("/home/child/Missing Game.AppImage", "/usr/bin/game"),
        })

        self.assertNotIn("Missing", rules)
        self.assertIn("path=/usr/bin/game", rules)

    def test_explicitly_blocked_nonmatching_filename_does_not_break_reconciliation(self):
        for name in ("Other Client.AppImage", "Other,Client.AppImage"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                unrelated = directory / name
                unrelated.write_bytes(b"unrelated application")
                unrelated.chmod(0o755)
                rules_path = directory / "policy.rules"
                policy = FapolicydPolicy(rules_path)
                with mock.patch(
                        "oh_no_parent_control.execution_policy.subprocess.run",
                        return_value=SimpleNamespace(returncode=0)) as run:
                    policy.reconcile(
                        {1001: (str(unrelated), str(directory / "Game-1.AppImage"))},
                        {1001: (f"{directory}/Game-*.AppImage",)},
                    )

                self.assertTrue(rules_path.is_file())
                rules = rules_path.read_text()
                self.assertIn("deny_syslog perm=execute uid=1001 : sha256hash=", rules)
                self.assertNotIn("allow perm=execute", rules)
                self.assertLess(rules.index("sha256hash="), rules.index(f"dir={directory}/"))
                self.assertEqual([call.args[0] for call in run.call_args_list], [
                    ("/usr/sbin/fagenrules",),
                    ("/usr/sbin/fapolicyd-cli", "--reload-rules"),
                ])

    def test_unrelated_unsupported_filename_preserves_rules_without_hash_allowance(self):
        for name in ("Other Client.AppImage", "Other,Client.AppImage"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                unrelated = directory / name
                unrelated.write_bytes(b"unrelated application")
                unrelated.chmod(0o755)
                rules_path = directory / "policy.rules"
                rules_path.write_text("previous rules\n")
                policy = FapolicydPolicy(rules_path)
                with mock.patch(
                        "oh_no_parent_control.execution_policy.subprocess.run") as run:
                    with self.assertRaisesRegex(ExecutionPolicyError, "nonmatching executable"):
                        policy.reconcile(
                            {1001: (str(directory / "Game-1.AppImage"),)},
                            {1001: (f"{directory}/Game-*.AppImage",)},
                        )
                self.assertEqual(rules_path.read_text(), "previous rules\n")
                run.assert_not_called()

    def test_pattern_guards_future_matching_updates_and_preserves_existing_nonmatches(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            lunar = directory / "Lunar Client-3.7.17.AppImage"
            prism = directory / "PrismLauncher.AppImage"
            lunar.write_bytes(b"lunar")
            prism.write_bytes(b"prism")
            lunar.chmod(0o755)
            prism.chmod(0o755)

            rules = FapolicydPolicy.render(
                {1001: (str(lunar),)}, {1001: (f"{directory}/Lunar Client-*.AppImage",)},
            )

        self.assertIn("sha256hash=", rules)
        self.assertIn(f"allow perm=execute uid=1001 : path={prism}", rules)
        self.assertIn(f"deny_syslog perm=execute uid=1001 : dir={directory}/", rules)
        self.assertLess(rules.index("sha256hash="), rules.index(f"dir={directory}/"))

    def test_reconcile_atomically_writes_and_loads_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            rules_path = Path(temporary) / "89-oh-no-parent-control.rules"
            policy = FapolicydPolicy(rules_path)
            completed = SimpleNamespace(returncode=0, stdout="", stderr="")
            with mock.patch(
                    "oh_no_parent_control.execution_policy.subprocess.run",
                    return_value=completed) as run:
                policy.reconcile({1001: ("/usr/bin/game",)})

            self.assertIn("uid=1001", rules_path.read_text(encoding="utf-8"))
            self.assertIn("uid=1001", policy._early_rules_path.read_text(encoding="utf-8"))
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ("/usr/sbin/fagenrules",),
                ("/usr/sbin/fapolicyd-cli", "--reload-rules"),
            ])

    def test_exact_denials_precede_distribution_trust_without_early_allowances(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            target = directory / 'firefox'
            target.write_bytes(b'packaged browser')
            script = directory / 'untrusted.js'
            script.write_text('print("untrusted")')
            policy = FapolicydPolicy(directory / '89-oh-no-parent-control.rules')
            with mock.patch.object(policy, '_reload'):
                policy.reconcile({1004: (str(target),)},
                                 {1004: (str(directory / 'firefox*'),)})
            early = policy._early_rules_path.read_text()
            late = policy._rules_path.read_text()
            self.assertLess(policy._early_rules_path.name, '20-dracut.rules')
            self.assertLess(policy._early_rules_path.name, '42-trusted-elf.rules')
            self.assertTrue(all(line.startswith(('#', 'deny_syslog '))
                                for line in early.splitlines()))
            for permission in ('open', 'execute'):
                self.assertEqual(self._decision(early, 1004, permission, target), 'deny')
                self.assertEqual(self._decision(early, 1000, permission, target), 'allow')
            self.assertNotIn(str(script), early)
            self.assertIn(f'allow perm=open uid=1004 : path={script}', late)
            # The existing language deny remains before these late exceptions.
            self.assertLess('70-trusted-lang.rules', policy._rules_path.name)
            with mock.patch.object(policy, '_reload'):
                policy.reconcile({1004: ()})
            self.assertNotIn('deny_syslog', policy._early_rules_path.read_text())

    def test_both_rule_layers_roll_back_after_write_or_reload_failure(self):
        for operation in ('reconcile', 'remove', 'write'):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as temporary:
                policy = FapolicydPolicy(Path(temporary) / '89-oh-no-parent-control.rules')
                with mock.patch.object(policy, '_reload'):
                    policy.reconcile({1004: ('/usr/bin/firefox',)})
                previous = policy._read_layers()
                replacement = policy._replace
                failed = False

                def replace(contents, *, path=None):
                    nonlocal failed
                    if path == policy._rules_path and not failed:
                        failed = True
                        raise OSError('injected second-file failure')
                    return replacement(contents, path=path)

                with mock.patch.object(policy, '_reload', side_effect=(
                        [None] if operation == 'write' else [ExecutionPolicyError('reload'), None])):
                    with mock.patch.object(policy, '_replace', side_effect=(
                            replace if operation == 'write' else replacement)):
                        with self.assertRaises(ExecutionPolicyError):
                            if operation == 'remove':
                                policy.remove()
                            else:
                                policy.reconcile({})
                self.assertEqual(policy._read_layers(), previous)
                with mock.patch.object(policy, '_reload') as reload:
                    policy.reconcile({1004: ('/usr/bin/firefox',)})
                    reload.assert_not_called()

    def test_originally_unrestricted_wildcard_blocks_future_trusted_matches_early(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            other = directory / 'Other.AppImage'
            library = directory / 'other.so'
            document = directory / 'notes.txt'
            for path in (other, library):
                path.write_bytes(b'\x7fELF same bytes')
            other.chmod(0o755)
            document.write_text('ordinary notes')
            filters = {1001: (str(directory / 'Game-1.AppImage'),)}
            patterns = {1001: (str(directory / 'Game-*.AppImage'),)}
            early, late = FapolicydPolicy._render_layers(filters, patterns, early_pattern_guards=True)
            future = directory / 'Game-2.AppImage'
            future.write_bytes(other.read_bytes())
            future.chmod(0o755)
            # Distribution trusted allows and the original-permissive02 fallback
            # come after01. Neither may decide before the complete guard group.
            middle = f'allow perm=any uid=1001 : dir={directory}/\n'
            combined = early + middle + late
            for permission in ('execute', 'open'):
                self.assertEqual(self._decision(combined, 1001, permission, future), 'deny')
                self.assertEqual(self._decision(combined, 1001, permission, other), 'allow')
                self.assertEqual(self._decision(combined, 1000, permission, future), 'allow')
            self.assertEqual(self._decision(combined, 1001, 'open', library), 'allow')
            self.assertEqual(self._decision(combined, 1001, 'open', document, 'text/plain'), 'allow')
            # Existing enforced policy retains deny-only01 and late exceptions.
            preserved, late = FapolicydPolicy._render_layers(filters, patterns)
            self.assertNotIn('allow ', preserved)
            administrator = f'deny perm=open uid=1001 : path={library}\n'
            self.assertEqual(self._decision(preserved + administrator + late, 1001, 'open', library), 'deny')

    def test_early_wildcard_nested_order_and_failed_group_isolation(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            child = parent / 'nested'
            child.mkdir()
            unsafe = parent / 'Other Client.AppImage'
            unsafe.write_bytes(b'\x7fELF other')
            unsafe.chmod(0o755)
            patterns = {1001: (f'{parent}/Game-*.AppImage', f'{child}/Lunar-*.AppImage')}
            issues = []
            early, late = FapolicydPolicy._render_layers({}, patterns, issues=issues, early_pattern_guards=True)
            self.assertEqual(issues, [(1001, 'pattern', patterns[1001][0])])
            self.assertNotIn(f'dir={parent}/\n', early)
            self.assertNotIn(f'allow perm=execute uid=1001 : dir={child}/', early)
            self.assertEqual(self._decision(early, 1001, 'open', child / 'Lunar-new.AppImage'), 'deny')
            unsafe.rename(parent / 'Other.AppImage')
            early, late = FapolicydPolicy._render_layers({}, patterns, early_pattern_guards=True)
            self.assertLess(early.index(f'deny_syslog perm=open uid=1001 : dir={child}/'),
                            early.index(f'allow perm=open uid=1001 : dir={child}/'))

    def test_early_wildcard_validation_approval_and_reload_rollback_share_mode(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            policy = FapolicydPolicy(directory / 'policy.rules', early_pattern_guards=True)
            patterns = {1001: (str(directory / 'Game-*.AppImage'),)}
            with mock.patch.object(policy, '_reload'):
                policy.validate({}, patterns)
                self.assertFalse(policy._early_rules_path.exists())
                policy.reconcile({}, patterns)
            previous = policy._read_layers()
            future = directory / 'Game-new.AppImage'
            self.assertEqual(self._decision(previous[0].decode(), 1001, 'open', future), 'deny')
            with mock.patch.object(policy, '_reload', side_effect=[ExecutionPolicyError('notify'), None]):
                with self.assertRaises(ExecutionPolicyError):
                    policy.reconcile({1001: ()})
            self.assertEqual(policy._read_layers(), previous)
            with mock.patch.object(policy, '_reload'):
                policy.reconcile({1001: ()})
            self.assertNotIn('deny_syslog', policy._early_rules_path.read_text())

    def test_early_layer_changes_invalidate_notification_cache_and_remove_cleans_both(self):
        with tempfile.TemporaryDirectory() as temporary:
            policy = FapolicydPolicy(Path(temporary) / '89-oh-no-parent-control.rules')
            with mock.patch.object(policy, '_reload') as reload:
                policy.reconcile({1004: ('/usr/bin/firefox',)})
                policy._early_rules_path.unlink()
                policy.reconcile({1004: ('/usr/bin/firefox',)})
                self.assertEqual(reload.call_count, 2)
                policy.remove()
            self.assertEqual(policy._read_layers(), (None, None))

    def test_early_rule_collision_and_substitution_preserve_existing_files(self):
        for symlink in (False, True):
            with self.subTest(symlink=symlink), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                policy = FapolicydPolicy(directory / '89-oh-no-parent-control.rules')
                sentinel = directory / 'administrator.rules'
                sentinel.write_text('administrator policy\n')
                if symlink:
                    policy._early_rules_path.symlink_to(sentinel)
                else:
                    policy._early_rules_path.write_bytes(sentinel.read_bytes())
                for operation in (lambda: policy.reconcile({}), policy.remove):
                    with mock.patch.object(policy, '_reload') as reload:
                        with self.assertRaises(ExecutionPolicyError):
                            operation()
                        reload.assert_not_called()
                self.assertEqual(sentinel.read_text(), 'administrator policy\n')

    def test_failed_reload_restores_previous_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            rules_path = Path(temporary) / "89-oh-no-parent-control.rules"
            rules_path.write_text("old\n", encoding="utf-8")
            policy = FapolicydPolicy(rules_path)
            outcomes = [
                SimpleNamespace(returncode=1, stdout="", stderr="bad"),
                SimpleNamespace(returncode=0, stdout="", stderr=""),
                SimpleNamespace(returncode=0, stdout="", stderr=""),
            ]
            with mock.patch(
                    "oh_no_parent_control.execution_policy.subprocess.run",
                    side_effect=outcomes), self.assertRaises(ExecutionPolicyError):
                policy.reconcile({1001: ("/usr/bin/game",)})

            self.assertEqual(rules_path.read_text(encoding="utf-8"), "old\n")

    def test_remove_deletes_rules_and_loads_the_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            rules_path = Path(temporary) / "89-oh-no-parent-control.rules"
            rules_path.write_text("old\n", encoding="utf-8")
            policy = FapolicydPolicy(rules_path)
            completed = SimpleNamespace(returncode=0, stdout="", stderr="")
            with mock.patch(
                    "oh_no_parent_control.execution_policy.subprocess.run",
                    return_value=completed) as run:
                policy.remove()

            self.assertFalse(rules_path.exists())
            self.assertEqual([call.args[0] for call in run.call_args_list], [
                ("/usr/sbin/fagenrules",),
                ("/usr/sbin/fapolicyd-cli", "--reload-rules"),
            ])

    def test_failed_remove_reload_restores_previous_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            rules_path = Path(temporary) / "89-oh-no-parent-control.rules"
            rules_path.write_text("old\n", encoding="utf-8")
            policy = FapolicydPolicy(rules_path)
            outcomes = [
                SimpleNamespace(returncode=1, stdout="", stderr="bad"),
                SimpleNamespace(returncode=0, stdout="", stderr=""),
                SimpleNamespace(returncode=0, stdout="", stderr=""),
            ]
            with mock.patch(
                    "oh_no_parent_control.execution_policy.subprocess.run",
                    side_effect=outcomes), self.assertRaises(ExecutionPolicyError):
                policy.remove()

            self.assertEqual(rules_path.read_text(encoding="utf-8"), "old\n")

    def test_notification_failure_recompiles_restored_rules_before_notifying(self):
        for operation in ("reconcile", "remove"):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as temporary:
                rules_path = Path(temporary) / "89-oh-no-parent-control.rules"
                rules_path.write_text("old\n", encoding="utf-8")
                policy = FapolicydPolicy(rules_path)
                seen = []

                def run(command, **kwargs):
                    seen.append((command, rules_path.read_bytes() if rules_path.exists() else None))
                    return SimpleNamespace(returncode=1 if len(seen) == 2 else 0)

                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run", side_effect=run):
                    with self.assertRaisesRegex(ExecutionPolicyError, "could not reload"):
                        if operation == "reconcile":
                            policy.reconcile({1001: ("/usr/bin/game",)})
                        else:
                            policy.remove()
                self.assertEqual(len(seen), 4)
                self.assertEqual(seen[2:], [
                    (("/usr/sbin/fagenrules",), b"old\n"),
                    (("/usr/sbin/fapolicyd-cli", "--reload-rules"), b"old\n"),
                ])

    def test_compile_failure_never_notifies_candidate(self):
        policy = FapolicydPolicy()
        with mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                        return_value=SimpleNamespace(returncode=1)) as run:
            with self.assertRaises(ExecutionPolicyError):
                policy._reload()
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            ("/usr/sbin/fagenrules",),
        ])

    def test_identical_rules_after_failed_rollback_retry_daemon_notification(self):
        for operation in ("reconcile", "remove"):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as temporary:
                rules_path = Path(temporary) / "policy.rules"
                policy = FapolicydPolicy(rules_path)
                original = {1001: ("/usr/bin/game",)}
                compiled = None
                active = None
                fail_notification = False
                notifications = []

                def run(command, **kwargs):
                    nonlocal compiled, active
                    if command == ("/usr/sbin/fagenrules",):
                        compiled = rules_path.read_bytes() if rules_path.exists() else None
                    else:
                        notifications.append(compiled)
                        # A failed command cannot establish whether the daemon
                        # consumed the notification. Model candidate application
                        # followed by rejection of the rollback notification.
                        if not fail_notification or len(notifications) == 2:
                            active = compiled
                        if fail_notification:
                            return SimpleNamespace(returncode=1)
                    return SimpleNamespace(returncode=0)

                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run", side_effect=run):
                    policy.reconcile(original)
                    expected = active
                    fail_notification = True
                    with self.assertRaisesRegex(ExecutionPolicyError, "rollback"):
                        if operation == "reconcile":
                            policy.reconcile({})
                        else:
                            policy.remove()
                    self.assertEqual(rules_path.read_bytes(), expected)
                    self.assertNotEqual(active, expected)
                    # Matching disk state must not conceal another failed retry.
                    with self.assertRaises(ExecutionPolicyError):
                        policy.reconcile(original)
                    fail_notification = False
                    policy.reconcile(original)
                    self.assertEqual(active, expected)
                    count = len(notifications)
                    policy.reconcile(original)
                    self.assertEqual(len(notifications), count)

    def test_new_adapter_reloads_existing_identical_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            rules_path = Path(temporary) / "policy.rules"
            filters = {1001: ("/usr/bin/game",)}
            rules_path.write_text(FapolicydPolicy.render(filters), encoding="utf-8")
            for _ in range(2):
                policy = FapolicydPolicy(rules_path)
                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                                return_value=SimpleNamespace(returncode=0)) as run:
                    policy.reconcile(filters)
                    self.assertEqual(run.call_count, 2)
                    policy.reconcile(filters)
                    self.assertEqual(run.call_count, 2)

    def test_successful_rollback_allows_unchanged_notification_cache(self):
        for operation in ("reconcile", "remove"):
            with self.subTest(operation=operation), tempfile.TemporaryDirectory() as temporary:
                rules_path = Path(temporary) / "policy.rules"
                policy = FapolicydPolicy(rules_path)
                filters = {1001: ("/usr/bin/game",)}
                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                                return_value=SimpleNamespace(returncode=0)):
                    policy.reconcile(filters)
                outcomes = [SimpleNamespace(returncode=0), SimpleNamespace(returncode=1),
                            SimpleNamespace(returncode=0), SimpleNamespace(returncode=0)]
                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                                side_effect=outcomes) as run:
                    with self.assertRaises(ExecutionPolicyError):
                        if operation == "reconcile":
                            policy.reconcile({})
                        else:
                            policy.remove()
                    policy.reconcile(filters)
                    self.assertEqual(run.call_count, 4)

    def test_reload_command_errors_are_bounded_and_do_not_log_output(self):
        for error in (OSError("private-output"), subprocess.TimeoutExpired("private-command", 15)):
            with self.subTest(error=type(error).__name__):
                policy = FapolicydPolicy()
                with mock.patch("oh_no_parent_control.execution_policy.subprocess.run",
                                side_effect=error) as run:
                    with self.assertLogs("onpc.execution-policy", level="ERROR") as logs:
                        with self.assertRaises(ExecutionPolicyError):
                            policy._reload()
                self.assertEqual(run.call_args.kwargs["timeout"], 15)
                self.assertNotIn("private-", " ".join(logs.output))


class SnapPolicyTests(unittest.TestCase):
    firefox = "/snap/bin/firefox"
    browser = SnapApp("firefox", "firefox", firefox, (
        "/snap/firefox/8763/firefox.launcher",
        "/snap/firefox/8763/usr/lib/firefox/firefox",
    ), True)
    game = SnapApp("games", "play", "/var/lib/snapd/snap/bin/games.play",
                   ("/var/lib/snapd/snap/games/99/bin/play",), True)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "snap-policy"
        self.policy = snap_policy.SnapPolicy(self.directory, owner=os.getuid())
        self.account = self.enterContext(mock.patch.object(snap_policy.pwd, "getpwuid"))
        self.account.return_value.pw_name = "child"
        self.inventory = {self.firefox: self.browser, self.game.command: self.game,
                          "/var/lib/snapd/snap/bin/firefox": SnapApp(
                              "firefox", "firefox", "/var/lib/snapd/snap/bin/firefox",
                              self.browser.files, True)}
        self.enterContext(mock.patch.object(snap_policy, "resolve_snap", side_effect=self.inventory.get))
        self.invocations = []

        def loader(path):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            data = path.read_bytes()
            uid, count = snap_policy.HEADER.unpack_from(data)
            rules = {name.rstrip(b"\0").decode(): end for end, name in
                     snap_policy.RULE.iter_unpack(data[snap_policy.HEADER.size:])}
            self.assertEqual(count & ~snap_policy.KEEP_PREVIOUS, len(rules))
            self.invocations.append((uid, rules))
            path.chmod(0o400)

        self.invoke = self.enterContext(mock.patch.object(snap_policy, "_invoke", side_effect=loader))

    def test_separates_native_files_and_keeps_hard_alias_during_soft_time(self):
        strict = (*self.inventory, "/usr/bin/game", "app/org.Game/x86_64/stable")
        early, late = FapolicydPolicy._render_layers({1004: strict})
        for rules in (early, late):
            self.assertIn("path=/usr/bin/game", rules)
            self.assertNotIn("/snap/", rules)
            self.assertNotIn("org.Game", rules)
        with (mock.patch.object(time, "clock_gettime_ns", return_value=40_000_000_000),
              mock.patch.object(time, "time_ns", return_value=100_000_000_000)):
            self.policy.sync(1004, strict, (self.firefox,), 160)
        self.assertEqual(self.invocations, [(1004, {
            **dict.fromkeys(self.browser.files, 0), self.game.files[0]: 100_000_000_000,
        })])
        self.policy.confirm_blocked(1004, (self.firefox, "/var/lib/snapd/snap/bin/firefox"))
        with self.assertRaises(ExecutionPolicyError):
            self.policy.confirm_blocked(1004, (self.game.command,))
        with self.assertRaises(ExecutionPolicyError):
            self.policy.confirm_blocked(1001, (self.firefox,))
        self.policy.sync(1004, strict, (self.firefox,), 1)
        self.assertEqual(set(self.invocations[-1][1].values()), {0})
        self.assertEqual(self.policy._path(1004).read_bytes(), b"")
        restarted = snap_policy.SnapPolicy(self.directory, owner=os.getuid())
        self.assertTrue(restarted.owns(1004))
        restarted.prune({1001})
        self.assertEqual(self.invocations[-1], (1004, {}))
        self.assertFalse(restarted.owns(1004))

    def test_reassigned_uid_does_not_inherit_the_previous_account_policy(self):
        self.policy.sync(1004, (self.firefox,), (self.firefox,))
        self.account.return_value.pw_name = "new-child"
        self.assertFalse(self.policy.owns(1004))
        self.policy.prune({1004})
        self.assertEqual(self.invocations[-1], (1004, {}))
        self.assertFalse(list(self.directory.iterdir()))
        with self.assertRaises(ExecutionPolicyError):
            self.policy.confirm_blocked(1004, (self.firefox,))

    def test_removal_recovers_only_owned_interrupted_staging(self):
        self.directory.mkdir(mode=0o700)
        pending = self.directory / "pending"
        pending.touch(mode=0o600)
        extra = self.directory / "unknown"
        extra.touch()
        with mock.patch.object(snap_policy.subprocess, "run"):
            with self.assertRaises(OSError):
                self.policy.remove()
            self.assertTrue(extra.exists())
            self.assertFalse(pending.exists())
            extra.unlink()
            self.policy.remove()
        self.assertFalse(self.directory.exists())

    def test_uid_change_during_discovery_cannot_bind_a_first_block_to_a_replacement(self):
        def reassign(_target):
            self.account.return_value.pw_name = "replacement"
            return self.browser

        with mock.patch.object(snap_policy, "resolve_snap", side_effect=reassign):
            with self.assertRaises(ExecutionPolicyError):
                self.policy.sync(1004, (self.firefox,), (self.firefox,), expected_username="child")
        self.invoke.assert_not_called()
        self.assertFalse(self.policy.owns(1004))

    def test_greeter_invalidation_during_staging_preserves_the_previous_policy(self):
        targets = (self.firefox,)
        self.policy.sync(1004, targets, targets)
        marker = self.policy._path(1004)
        previous = marker.stat()
        pending = self.directory / "pending"
        self.invoke.reset_mock()
        active = True

        def lookup(_uid):
            nonlocal active
            if pending.exists():  # The last account read follows request staging.
                active = False
            return self.account.return_value

        def check_entry():
            if not active:
                raise AccessDenied("greeter evidence is no longer current")

        self.account.side_effect = lookup
        with (entry_effect(check_entry),
              self.assertRaisesRegex(AccessDenied, "greeter evidence is no longer current")):
            self.policy.sync(1004, targets, (), int(time.time()) + 60)
        self.invoke.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [marker])
        self.assertTrue(os.path.samestat(previous, marker.stat()))
        self.assertEqual(stat.S_IMODE(marker.stat().st_mode), 0o400)
        self.assertEqual(marker.read_bytes(), b"")

    def test_unacknowledged_or_changed_policy_cannot_reuse_a_refusal(self):
        targets = (self.firefox,)
        self.policy.sync(1004, targets, targets)
        self.invoke.side_effect = None
        self.policy.sync(1004, targets, targets, required=False)
        self.assertEqual(self.policy.rule_issues, ((1004, "target", self.firefox),))
        with self.assertRaises(ExecutionPolicyError):
            self.policy.confirm_blocked(1004, targets)
        with self.assertRaises(ExecutionPolicyError):
            self.policy.sync(1004, targets, targets)
        with mock.patch.object(snap_policy, "resolve_snap", side_effect=SnapError()):
            with self.assertRaises(ExecutionPolicyError):
                self.policy.sync(1004, targets, targets)
        self.assertEqual(self.invoke.call_count, 4)
        self.assertTrue(self.policy.owns(1004))

    def test_reassigned_rule_keeps_predecessor_and_independent_hard_denials(self):
        stale = "/snap/bin/reassigned"
        targets = (self.firefox, stale)
        with (mock.patch.object(snap_policy, "resolve_snap",
                                side_effect=[self.browser, SnapError(), self.browser]),
              mock.patch.object(self.policy, "_publish", wraps=self.policy._publish) as publish):
            self.policy.sync(1004, targets, targets, required=False)
            publish.assert_called_once_with(1004, dict.fromkeys(self.browser.files, 0),
                                            self.policy._path(1004), keep_previous=True)
        self.assertEqual(self.policy.rule_issues, ((1004, "target", stale),))
        self.policy.confirm_blocked(1004, (self.firefox,))

    def test_no_backend_needed_for_missing_apps_and_no_relaxation_without_closure(self):
        self.policy.sync(1004, ("/snap/bin/missing",), ())
        self.assertFalse(self.directory.exists())
        unsupported = SnapApp("games", "play", self.game.command, self.game.files, False)
        self.inventory[self.game.command] = unsupported
        with self.assertRaises(ExecutionPolicyError):
            self.policy.sync(1004, (self.game.command,), (), int(time.time()) + 60)
        self.assertEqual(self.invocations, [(1004, {self.game.files[0]: 0})])
        self.assertEqual(self.policy.rule_issues, ((1004, "target", self.game.command),))
        self.policy.sync(1004, (), ())
        self.assertEqual(self.policy.rule_issues, ())


class EnforcementConfirmationTests(unittest.TestCase):
    """Rules compile and reload before fapolicyd enforces them for the child."""

    def confirm(self, results, targets=("/usr/bin/game", "app/org.example.Game/x86_64/stable"),
                patterns=(), policy=None, run_seconds=0):
        clock = [100.0]
        runs = []
        request_paths = []

        def run(command, **options):
            request_argument, = (arg for arg in command if arg.startswith("--property=StandardInput=file:"))
            path = Path(request_argument.removeprefix("--property=StandardInput=file:"))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            request_paths.append(path)
            runs.append((command, options, json.loads(path.read_text(encoding="ascii"))))
            result = results.pop(0) if len(results) > 1 else results[0]
            clock[0] += run_seconds
            if isinstance(result, Exception):
                raise result
            return SimpleNamespace(returncode=result)

        policy = policy or FapolicydPolicy()
        with (tempfile.TemporaryDirectory() as directory,
              mock.patch("oh_no_parent_control.execution_policy.PROBE_RUNTIME_ROOT", directory),
              mock.patch("oh_no_parent_control.execution_policy.subprocess.run", side_effect=run),
              mock.patch("oh_no_parent_control.execution_policy.time.monotonic", lambda: clock[0]),
              mock.patch("oh_no_parent_control.execution_policy.time.sleep",
                         lambda seconds: clock.__setitem__(0, clock[0] + seconds))):
            try:
                policy.confirm_blocked(1001, targets, patterns)
            finally:
                self.elapsed = clock[0] - 100.0
                self.assertEqual(len(request_paths), len(set(request_paths)))
                self.assertTrue(all(not path.exists() for path in request_paths))
        return runs

    def test_waits_until_the_child_cannot_open_a_blocked_file(self):
        runs = self.confirm([refusal.OPENED, 0, refusal.REFUSED], patterns=("/apps/Game*.AppImage",))
        self.assertEqual(len(runs), 3)
        command, options, request = runs[0]
        self.assertEqual(command[0], "/usr/bin/systemd-run")
        for option in ("--wait", "--property=NoNewPrivileges=yes",
                       "--property=TimeoutStartSec=2",
                       "--property=RuntimeMaxSec=2", "--property=TimeoutStopSec=1"):
            self.assertIn(option, command[:command.index("--")])
        self.assertNotIn("--pipe", command)
        unit, = (arg for arg in command if arg.startswith("--unit="))
        self.assertRegex(unit, r"^--unit=onpc-execution-probe-refusal-[0-9a-f]{32}\.service$")
        self.assertFalse(any(arg.startswith("--property=JobTimeoutSec=") for arg in command))
        self.assertEqual(command[-4:-1], ("/usr/bin/python3", "-I", "-S"))
        self.assertNotIn("/usr/bin/game", command)
        self.assertNotIn("input", options)
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(request,
                         [1001, 110.0, ["/usr/bin/game"], ["/apps/Game*.AppImage"], [], []])
        self.assertEqual((options["env"], options["timeout"]), ({"LC_ALL": "C"}, 5))

    def test_unconfirmed_enforcement_fails_within_its_bound(self):
        # Still opened, the service failed, or the service never started.
        for result in (refusal.OPENED, 0, OSError("refused probe start")):
            with self.subTest(result=result), self.assertLogs("onpc.execution-policy", level="ERROR"):
                with self.assertRaises(ExecutionPolicyError):
                    self.confirm([result])
                self.assertEqual(self.elapsed, 10)

    def test_late_positive_result_cannot_confirm_enforcement(self):
        with self.assertRaises(ExecutionPolicyError):
            self.confirm([refusal.OPENED, refusal.REFUSED], run_seconds=5)

    def test_no_native_rule_needs_no_probe(self):
        self.assertEqual(self.confirm([1], targets=("app/org.example.Game/x86_64/stable",
                                                     "/snap/bin/example")), [])

    def test_omissions_are_forwarded_with_native_requests_for_the_selected_child(self):
        policy = FapolicydPolicy()
        policy._rule_issues = ((1001, "target", "/apps/Game.AppImage"),
                               (1001, "pattern", "/apps/Game*.AppImage"),
                               (1002, "target", "/usr/bin/game"))
        (_command, _options, request), = self.confirm([refusal.REFUSED], policy=policy,
                                                      patterns=("/apps/Game*.AppImage",))
        self.assertEqual(request[4:],
                         [["/apps/Game.AppImage"], ["/apps/Game*.AppImage"]])

    def test_real_probe_checks_current_targets_and_live_wildcard_matches(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            match = directory / "Game-2.AppImage"
            match.write_bytes(b"\x7fELF")
            exact = directory / "selected-game"
            exact.symlink_to(match)
            missing = directory / "Game-1.AppImage"
            (directory / "Game-readme").write_text("guide")
            os.mkfifo(directory / "Game-pipe")
            patterns = (str(directory / "Game-*"),)
            real_open = os.open

            def check(*, denial=None, exact_paths=(), omitted_targets=(), omitted_patterns=(),
                      control_denied=False):
                def open_path(path, flags):
                    if control_denied and path == "/usr/bin/python3":
                        raise PermissionError(errno.EPERM, "unavailable control")
                    if path.startswith("/proc/self/fd/") and os.readlink(path) == str(match) and denial:
                        raise OSError(denial, "probe denial")
                    return real_open(path, flags)

                request = (1001, time.monotonic() + 10, exact_paths, patterns,
                           omitted_targets, omitted_patterns)
                with (mock.patch.object(refusal, "_become_child"),
                      mock.patch.object(refusal.os, "open", side_effect=open_path),
                      mock.patch.object(refusal.json, "load", return_value=request)):
                    return refusal.main()

            self.assertEqual(check(exact_paths=(str(missing),)), refusal.OPENED)
            self.assertEqual(check(denial=errno.EPERM, exact_paths=(str(exact),)), refusal.REFUSED)
            self.assertEqual(check(denial=errno.EPERM), refusal.REFUSED)
            self.assertEqual(check(denial=errno.EACCES, exact_paths=(str(exact),)), refusal.FAILED)
            self.assertEqual(check(denial=errno.EPERM, exact_paths=(str(exact),),
                                   omitted_targets=(str(exact),)), refusal.FAILED)
            self.assertEqual(check(denial=errno.EPERM, omitted_patterns=patterns), refusal.FAILED)
            self.assertEqual(check(denial=errno.EPERM, control_denied=True), refusal.FAILED)
            match.unlink()
            self.assertEqual(check(exact_paths=(str(exact), str(missing)),
                                   omitted_targets=(str(missing),),
                                   omitted_patterns=patterns), refusal.REFUSED)
            script = directory / "Game-script"
            script.write_text("#!/bin/sh\nexit 0\n")
            script.chmod(0o700)
            script_access = False

            def effective_execute_access(path, mode, *, effective_ids):
                self.assertEqual(mode, os.X_OK)
                self.assertTrue(effective_ids)
                return os.readlink(path) == str(script) and script_access

            with mock.patch.object(refusal.os, "access", side_effect=effective_execute_access):
                self.assertEqual(check(), refusal.REFUSED)
                script_access = True
                self.assertEqual(check(), refusal.FAILED)
                self.assertEqual(check(omitted_patterns=patterns), refusal.FAILED)


if __name__ == "__main__":
    unittest.main()
