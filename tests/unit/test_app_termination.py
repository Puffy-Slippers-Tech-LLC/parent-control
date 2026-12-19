import os
import select
import signal
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from oh_no_parent_control.app_termination import (
    AppTerminationError, RunningAppTerminator, _NativeProcess, _ProcessMatch, _native_targets,
    _snap_security_labels,
)
from oh_no_parent_control.core import AccessDenied, entry_effect
from oh_no_parent_control.snap_identity import SnapApp, SnapError


class RunningAppTerminatorTests(unittest.TestCase):
    def test_no_child_processes_skip_desktop_discovery(self):
        with tempfile.TemporaryDirectory() as directory:
            catalog = mock.Mock()
            terminator = RunningAppTerminator(proc_root=Path(directory), application_catalog=catalog)
            with mock.patch.object(terminator, "_identity"):
                self.assertFalse(terminator.has_running(1001, ("/usr/bin/game",), ()))
            catalog.assert_not_called()

    def test_exit_wait_handles_high_pidfds_and_rejects_invalid_descriptors(self):
        terminator = RunningAppTerminator()
        with mock.patch("oh_no_parent_control.app_termination.select.poll") as poll:
            poll.return_value.poll.side_effect = (
                [(1024, select.POLLIN)], [(2048, select.POLLHUP)], [(1024, select.POLLNVAL)],
            )
            terminator._wait_for_exit([1024, 2048])
            poll.return_value.register.assert_any_call(2048, select.POLLIN)
            with self.assertRaises(AppTerminationError):
                terminator._wait_for_exit([1024])

    def test_running_query_reuses_uid_matching_closes_descriptors_and_never_signals(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            self._process(proc_root, 101, uid, "/usr/bin/game")
            self._process(proc_root, 102, uid + 1, "/usr/bin/game")
            terminator = RunningAppTerminator(proc_root=proc_root)
            opened = []
            writers = []

            def pidfd_open(_pid, _flags):
                reader, writer = os.pipe()
                opened.append(reader)
                writers.append(writer)
                return reader

            terminator._pidfd_open = pidfd_open
            terminator._pidfd_send_signal = mock.Mock()
            try:
                with mock.patch.object(terminator, "_identity"):
                    self.assertTrue(terminator.has_running(uid, ("/usr/bin/game",), ()))
                    # A later call reads current process identities again.
                    (proc_root / "101" / "exe").unlink()
                    (proc_root / "101" / "exe").symlink_to("/usr/bin/other")
                    self.assertFalse(terminator.has_running(uid, ("/usr/bin/game",), ()))
                terminator._pidfd_send_signal.assert_not_called()
                for descriptor in opened:
                    with self.assertRaises(OSError):
                        os.fstat(descriptor)
            finally:
                for writer in writers:
                    os.close(writer)

    def test_running_query_flatpak_refs_and_empty_policy_do_not_scan_native_processes(self):
        terminator = RunningAppTerminator()
        with (mock.patch.object(terminator, "_identity") as identity,
              mock.patch.object(terminator, "_flatpak_instance_root") as root,
              mock.patch.object(terminator, "_flatpak_instances") as instances,
              mock.patch.object(terminator, "_native_processes") as native):
            root.return_value.is_dir.return_value = True
            instances.return_value = (("123", "app/org.example.Game/x86_64/stable"),)
            self.assertTrue(terminator.has_running(1001, ("org.example.Game",), ()))
            self.assertFalse(terminator.has_running(1001, ("org.example.Other",), ()))
            instances.assert_called_with(identity.return_value)
            self.assertFalse(terminator.has_running(1001, (), ()))
            instances.reset_mock()
            self.assertEqual(terminator.list_running(1001, {
                "beta.desktop": (("app/org.example.Game/x86_64/beta",), ()),
                "full-ref.desktop": (("app/org.example.Game/x86_64/stable",), ()),
                "application.desktop": (("org.example.Game",), ()),
            }), ("application.desktop", "full-ref.desktop"))
            instances.assert_called_once_with(identity.return_value)
            native.assert_not_called()

    def test_running_app_list_reuses_discovery_and_preserves_policy_ids(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            self._process(proc_root, 101, uid, "/usr/bin/sh",
                          cgroup=self._scope(uid, "app-gnome-game-101.scope"))
            self._process(proc_root, 102, uid, "/opt/runtime/game", parent=101)
            self._process(proc_root, 103, uid + 1, "/usr/bin/other")
            self._process(proc_root, 104, uid, "/usr/bin/sh", "snap.viewer.viewer")
            self._process(proc_root, 105, uid, "/tmp/.mount_game/runtime")
            (proc_root / "105/environ").write_bytes(
                b"APPIMAGE=/apps/Game-2.AppImage\0APPDIR=/tmp/.mount_game\0",
            )
            (proc_root / "105/mountinfo").write_text(
                "42 1 0:99 / /tmp/.mount_game ro - "
                f"fuse.AppImage image ro,user_id={uid}\n",
            )
            catalog = mock.Mock(return_value=(
                {"id": "game.desktop", "targets": ("/usr/bin/launcher",)},
                {"id": "other.desktop", "targets": ("/usr/bin/other",)},
            ))
            snap = SnapApp("viewer", "viewer", "/snap/bin/viewer", supports_closure=True)
            terminator = RunningAppTerminator(proc_root=proc_root, application_catalog=catalog)
            terminator._pidfd_send_signal = mock.Mock()
            readers, writers = [], []

            def pin(pid, _flags):
                reader, writer = os.pipe()
                readers.append(reader)
                if pid == 101:
                    # The child is still running when the scope's launcher exits.
                    os.close(writer)
                else:
                    writers.append(writer)
                return reader

            terminator._pidfd_open = mock.Mock(side_effect=pin)
            try:
                with mock.patch.object(terminator, "_identity") as identity, mock.patch(
                        "oh_no_parent_control.app_termination.resolve_snap", return_value=snap,
                ) as resolve:
                    self.assertEqual(terminator.list_running(uid, {
                        "viewer.desktop": ((snap.command,), ()),
                        "other.desktop": (("/usr/bin/other",), ()),
                        "old-game.desktop": (("/usr/bin/launcher",), ()),
                        "game-alias.desktop": ((), ("/usr/bin/launch*",)),
                        "appimage.desktop": (("/apps/Game-1.AppImage",), ("/apps/Game-*.AppImage",)),
                        "unrelated-appimage.desktop": (("/apps/Other.AppImage",), ()),
                        "viewer-alias.desktop": ((snap.command,), ()),
                    }), ("appimage.desktop", "game-alias.desktop", "old-game.desktop",
                         "viewer-alias.desktop", "viewer.desktop"))
                identity.assert_called_once_with(uid)
                catalog.assert_called_once_with(uid)
                resolve.assert_called_once_with(snap.command)
                self.assertCountEqual(terminator._pidfd_open.call_args_list, [
                    mock.call(pid, 0) for pid in (101, 102, 103, 104, 105)
                ])
                terminator._pidfd_send_signal.assert_not_called()
            finally:
                for writer in writers:
                    os.close(writer)
            for descriptor in readers:
                with self.assertRaises(OSError):
                    os.fstat(descriptor)

    @staticmethod
    def _scope(uid, unit):
        return (f"0::/user.slice/user-{uid}.slice/user@{uid}.service/"
                f"app.slice/{unit}\n")

    @staticmethod
    def _process(proc_root: Path, pid: int, uid: int, executable: str,
                 security_label: str | None = None, *, parent: int = 1,
                 started: int = 100, cgroup: str = "", mode="enforce"):
        directory = proc_root / str(pid)
        directory.mkdir()
        (directory / "status").write_text(
            f"Name:\tapp\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n",
            encoding="ascii",
        )
        (directory / "exe").symlink_to(executable)
        (directory / "stat").write_text(
            f"{pid} (app) S {parent} " + "0 " * 17 + f"{started}\n",
            encoding="ascii",
        )
        (directory / "cgroup").write_text(cgroup, encoding="utf-8")
        (directory / "environ").write_bytes(b"")
        (directory / "mountinfo").write_text("", encoding="utf-8")
        if security_label is not None:
            (directory / "attr/apparmor").mkdir(parents=True)
            (directory / "attr/apparmor/current").write_text(
                f"{security_label} ({mode})\n", encoding="ascii",
            )

    def test_native_matching_is_limited_to_the_approved_child_uid(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            self._process(proc_root, 101, os.getuid(), "/usr/bin/game")
            self._process(proc_root, 202, os.getuid() + 1, "/usr/bin/game")
            self._process(proc_root, 303, os.getuid(), "/usr/bin/game-v2")
            self._process(proc_root, 404, os.getuid(), "/usr/bin/game-dir/other")
            # A process which exits after pidfd_open may lose its proc files.
            # That race is not an ownership-verification failure.
            (proc_root / "505").mkdir()
            terminator = RunningAppTerminator(proc_root=proc_root)
            opened = []

            def pidfd_open(pid, _flags):
                descriptor = os.open("/dev/null", os.O_RDONLY)
                opened.append((pid, descriptor))
                return descriptor

            terminator._pidfd_open = pidfd_open
            matches = terminator._matching_native_processes(
                os.getuid(), ("/usr/bin/game",), ("/usr/bin/game-*",),
            )
            try:
                self.assertEqual(sorted(match.pid for match in matches), [101, 303])
            finally:
                for match in matches:
                    os.close(match.descriptor)
                matched_fds = {match.descriptor for match in matches}
                for _pid, descriptor in opened:
                    if descriptor not in matched_fds:
                        # Nonmatching process descriptors are closed by the adapter.
                        with self.assertRaises(OSError):
                            os.fstat(descriptor)

    def test_snap_matching_uses_kernel_label_and_selected_child_uid(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            child_uid = os.getuid()
            label = "snap.thunderbird.thunderbird"
            scope = self._scope(child_uid, "app-gnome-game-101.scope")
            self._process(
                proc_root, 101, child_uid,
                "/snap/thunderbird/812/usr/lib/thunderbird/thunderbird", label,
            )
            self._process(
                proc_root, 202, child_uid + 1,
                "/snap/thunderbird/812/usr/lib/thunderbird/thunderbird",
                label,
            )
            self._process(
                proc_root, 303, child_uid,
                "/snap/firefox/999/usr/lib/firefox/firefox",
                "snap.firefox.firefox", cgroup=scope, parent=309,
            )
            self._process(proc_root, 304, child_uid, "/usr/bin/bash", parent=101)
            self._process(proc_root, 305, child_uid, "/usr/bin/bash", label, mode="complain")
            self._process(proc_root, 306, child_uid, "/usr/bin/bash", label + "//lookalike")
            self._process(proc_root, 307, child_uid, "/usr/bin/bash", label)
            (proc_root / "307/status").write_text(
                f"Uid: {child_uid} {child_uid} {child_uid} {child_uid + 1}\n",
            )
            self._process(proc_root, 308, child_uid, "/usr/bin/bash")
            (proc_root / "308/attr").mkdir()
            (proc_root / "308/attr/current").write_text(f"{label} (enforce)\n")
            self._process(proc_root, 309, child_uid, "/usr/bin/game")
            terminator = RunningAppTerminator(proc_root=proc_root)
            opened = []

            def pidfd_open(pid, _flags):
                descriptor = os.open("/dev/null", os.O_RDONLY)
                opened.append(descriptor)
                return descriptor

            terminator._pidfd_open = pidfd_open
            matches = terminator._matching_native_processes(
                child_uid, ("/usr/bin/game",), (),
                {label: SnapApp("thunderbird", "thunderbird", "/snap/bin/thunderbird")}, ("game",),
            )
            try:
                self.assertEqual({match.pid for match in matches}, {101, 309})
            finally:
                for match in matches:
                    os.close(match.descriptor)
                matched_fds = {match.descriptor for match in matches}
                for descriptor in opened:
                    if descriptor not in matched_fds:
                        with self.assertRaises(OSError):
                            os.fstat(descriptor)

    def test_snap_running_queries_use_the_resolved_app_or_report_unsupported(self):
        self.assertEqual(_native_targets(("/snap/bin/thunderbird",)), ())
        with mock.patch("oh_no_parent_control.app_termination.resolve_snap") as resolve:
            resolve.side_effect = (
                SnapApp("example_app", "viewer", "/snap/bin/example_app.viewer",
                        supports_closure=True),
                None,
                SnapApp("example_app", "viewer", "/snap/bin/example_app.viewer"),
            )
            self.assertEqual(
                tuple(_snap_security_labels(("/snap/bin/example_app.viewer", "/snap/bin/removed"))),
                ("snap.example_app.viewer",),
            )
            with self.assertRaisesRegex(AppTerminationError, "unsupported"):
                _snap_security_labels(("/snap/bin/example_app.viewer",))

    def test_failed_snap_verification_preserves_independent_termination_targets(self):
        unavailable = "/snap/bin/unavailable"
        unsupported = "/snap/bin/unsupported"
        supported = "/snap/bin/supported"
        missing = "/snap/bin/missing"
        native = "/usr/bin/game"
        flatpak = "app/org.example.Game/x86_64/stable"
        targets = (native, unavailable, unsupported, supported, flatpak, missing)
        terminator = RunningAppTerminator()
        with mock.patch("oh_no_parent_control.app_termination.resolve_snap") as resolve:
            resolve.side_effect = (
                SnapError(), SnapApp("unsupported", "unsupported", unsupported),
                SnapApp("supported", "supported", supported, supports_closure=True),
                None,
            )
            self.assertEqual(terminator.verified_targets(targets), (native, supported, flatpak, missing))

    def test_snap_termination_rechecks_label_and_uid_before_signaling(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            label = "snap.thunderbird.thunderbird"
            for pid in (101, 102, 103):
                self._process(proc_root, pid, uid, "/usr/bin/bash", label)
            descriptors = {}
            signaled = []

            def pin(pid, _flags):
                descriptor = os.open("/dev/null", os.O_RDONLY)
                descriptors[descriptor] = pid
                return descriptor

            def signal_process(descriptor, _signal, _info, _flags):
                pid = descriptors[descriptor]
                signaled.append(pid)
                (proc_root / str(pid) / "status").unlink()

            terminator = RunningAppTerminator(proc_root=proc_root)
            terminator._pidfd_open = pin
            terminator._pidfd_send_signal = signal_process
            recheck = terminator._recheck_snap_process

            def change_identity(target_uid, match):
                if match.pid == 102:
                    (proc_root / "102/attr/apparmor/current").write_text("unconfined\n")
                if match.pid == 103:
                    (proc_root / "103/status").write_text(f"Uid: {uid} {uid} {uid} {uid + 1}\n")
                return recheck(target_uid, match)

            with mock.patch.object(terminator, "_wait_for_exit"), mock.patch.object(
                    terminator, "_recheck_snap_process", side_effect=change_identity):
                app = SnapApp("thunderbird", "thunderbird", "/snap/bin/thunderbird")
                count = terminator._terminate_native(uid, (), (), {label: app})
            self.assertEqual(count, 1)
            self.assertEqual(signaled, [101])

    def test_snap_in_flight_direct_image_without_label_cannot_confirm_closure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            uid = os.getuid()
            image = "/snap/firefox/93/usr/lib/firefox/firefox"
            app = SnapApp("firefox", "firefox", "/snap/bin/firefox", (image,), True)
            terminator = RunningAppTerminator(proc_root=root)
            terminator._pidfd_open = lambda *_args: os.open("/dev/null", os.O_RDONLY)
            terminator._pidfd_send_signal = mock.Mock()
            with mock.patch("oh_no_parent_control.app_termination.time.sleep",
                            side_effect=lambda _: self._process(root, 101, uid, image)):
                with self.assertRaisesRegex(AppTerminationError, "closure"):
                    terminator._terminate_native(uid, (), (), {app.label: app})
            terminator._pidfd_send_signal.assert_not_called()

    def test_desktop_scope_matches_steam_runtime_and_game_after_launcher_exec(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            steam_scope = self._scope(uid, "app-gnome-steam-101.scope")
            self._process(proc_root, 101, uid, "/usr/bin/bash", cgroup=steam_scope)
            self._process(proc_root, 102, uid, "/home/child/Steam/ubuntu12_32/steam",
                          parent=101, cgroup=steam_scope)
            # A game reparented inside the same application scope still belongs
            # to Steam, even though its executable and immediate parent differ.
            self._process(proc_root, 103, uid, "/opt/proton/wine64",
                          cgroup=steam_scope)
            self._process(proc_root, 104, uid + 1, "/opt/proton/wine64",
                          cgroup=steam_scope)
            self._process(proc_root, 105, uid, "/usr/bin/bash",
                          cgroup=self._scope(uid, "app-gnome-terminal-105.scope"))
            terminator = RunningAppTerminator(proc_root=proc_root)
            terminator._pidfd_open = lambda _pid, _flags: os.open("/dev/null", os.O_RDONLY)
            matches = terminator._matching_native_processes(
                uid, ("/usr/lib/steam/bin_steam.sh",), (), (), ("steam",),
            )
            try:
                self.assertEqual({match.pid for match in matches}, {101, 102, 103})
            finally:
                for match in matches:
                    os.close(match.descriptor)

    def test_appimage_descendants_follow_launcher_across_runtime_scope_change(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            app_id = "appimagekit_123-Lunar_Client"
            launcher_scope = self._scope(
                uid, r"app-gnome-appimagekit_123\x2dLunar_Client-101.scope",
            )
            self._process(proc_root, 101, uid, "/opt/appimagelauncher/binfmt-bypass",
                          started=100, cgroup=launcher_scope)
            self._process(proc_root, 102, uid, "/tmp/.mount_Lunar/client",
                          parent=101, started=101,
                          cgroup=self._scope(uid, "app-org.chromium.Chromium-102.scope"))
            self._process(proc_root, 103, uid, "/opt/java/bin/java",
                          parent=102, started=102)
            # Unrelated Electron application and another account's process.
            self._process(proc_root, 104, uid, "/tmp/.mount_Other/client")
            self._process(proc_root, 105, uid + 1, "/opt/java/bin/java", parent=102)
            # A stale PPid must not attach a process to a reused parent PID.
            self._process(proc_root, 106, uid, "/usr/bin/other", parent=101, started=99)
            terminator = RunningAppTerminator(proc_root=proc_root)
            terminator._pidfd_open = lambda _pid, _flags: os.open("/dev/null", os.O_RDONLY)
            with self.assertLogs("onpc.app-termination", level="INFO") as logs:
                matches = terminator._matching_native_processes(
                    uid, ("/home/child/Applications/Lunar.AppImage",), (), (), (app_id,),
                )
            try:
                self.assertEqual([match.pid for match in matches], [103, 102, 101])
                self.assertIn("direct_match_count=1 descendant_match_count=2", logs.output[0])
                self.assertNotIn("Lunar", str(logs.output))
                self.assertNotIn("/home/", str(logs.output))
            finally:
                for match in matches:
                    os.close(match.descriptor)

    def test_updated_appimage_matches_mounted_payload_and_game_without_old_scope(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            uid = os.getuid()
            mount = "/tmp/.mount_Lunar new"
            source = "/home/child/Applications/Lunar Client-3.7.17-ow_new.AppImage"
            old = "/home/child/Applications/Lunar Client-3.7.13-ow_old.AppImage"
            pattern = "/home/child/Applications/Lunar Client-*-ow_*.AppImage"
            environment = f"APPIMAGE={source}\0APPDIR={mount}\0SECRET=private\0".encode()
            mountinfo = (
                "42 1 0:99 / /tmp/.mount_Lunar\\040new ro - "
                f"fuse.AppImage image ro,user_id={uid},group_id={uid}\n"
            )
            for pid, executable, owner, parent in (
                (101, mount + "/lunarclient", uid, 1),
                (102, "/opt/java/bin/java", uid, 101),
                # Inherited variables must not select unrelated executables.
                (103, "/usr/bin/editor", uid, 1),
                (104, mount + "/lunarclient", uid + 1, 1),
                (105, mount + "-other/lunarclient", uid, 1),
                (106, mount + "/other", uid, 1),
            ):
                self._process(root, pid, owner, executable, parent=parent,
                              cgroup=self._scope(owner, f"app-org.chromium.Chromium-{pid}.scope"))
                (root / str(pid) / "environ").write_bytes(environment)
                (root / str(pid) / "mountinfo").write_text(mountinfo)
            # A matching path in a mount owned by another user is insufficient.
            (root / "106/mountinfo").write_text(mountinfo.replace(f"user_id={uid}", f"user_id={uid + 1}"))
            terminator = RunningAppTerminator(proc_root=root)
            terminator._pidfd_open = lambda _pid, _flags: os.open("/dev/null", os.O_RDONLY)
            with self.assertLogs("onpc.app-termination", level="INFO") as logs:
                matches = terminator._matching_native_processes(
                    uid, (old,), (pattern,), (), ("new-desktop-id",),
                )
            try:
                self.assertEqual([match.pid for match in matches], [102, 101])
                self.assertIn("appimage_match_count=1", logs.output[0])
                self.assertNotIn(source, str(logs.output))
                self.assertNotIn("SECRET", str(logs.output))
            finally:
                for match in matches:
                    os.close(match.descriptor)

    def test_appimage_requires_exact_policy_and_verified_mount(self):
        with tempfile.TemporaryDirectory() as directory:
            entry = Path(directory)
            terminator = RunningAppTerminator()
            source = "/apps/Game.AppImage"
            valid = f"APPIMAGE={source}\0APPDIR=/tmp/game\0".encode()
            (entry / "mountinfo").write_text(
                "42 1 0:99 / /tmp/game ro - fuse.AppImage image ro,user_id=1001\n",
            )

            def matches(target, executable):
                process = _NativeProcess(entry, -1, 1001, 0, 0, executable, "", "")
                return terminator._matches_appimage(process, (target,), ())

            for environment, target, executable, expected in (
                (valid, source, "/tmp/game/bin/game", True),
                (valid, "/other/Game.AppImage", "/tmp/game/bin/game", False),
                (valid, source, "/tmp/game-other/bin/game", False),
                (valid.replace(b"/tmp/game", b"/"), source, "/usr/bin/game", False),
                (valid + b"APPIMAGE=/apps/Other.AppImage\0", source, "/tmp/game/bin/game", False),
            ):
                with self.subTest(environment=environment, target=target, executable=executable):
                    (entry / "environ").write_bytes(environment)
                    self.assertEqual(matches(target, executable), expected)
            (entry / "environ").write_bytes(valid)
            (entry / "mountinfo").write_text("")
            self.assertFalse(matches(source, "/tmp/game/bin/game"))

    def test_application_scope_requires_exact_identity_and_child_manager(self):
        matching = RunningAppTerminator._matches_application_scope
        for unit in ("app-gnome-steam-123.scope", "app-steam-abc.scope",
                     "app-steam.service", "app-gnome-steam@abc.service"):
            with self.subTest(unit=unit):
                self.assertTrue(matching(self._scope(1001, unit), 1001, ("steam",)))
        for scope in (
            self._scope(1002, "app-gnome-steam-123.scope"),
            self._scope(1001, "app-gnome-steam-other-123.scope"),
            self._scope(1001, "app-gnome-steamcmd-123.scope"),
            self._scope(1001, "app-gnome-steam.scope"),
            "0::/user.slice/user-1001.slice/session-1.scope\n",
        ):
            with self.subTest(scope=scope):
                self.assertFalse(matching(scope, 1001, ("steam",)))

    def test_catalog_maps_only_blocked_native_targets_and_patterns(self):
        catalog = mock.Mock(return_value=(
            {"id": "steam.desktop", "targets": ("/usr/lib/steam/bin_steam.sh",)},
            {"id": "lunar.desktop", "targets": ("/apps/Lunar-2.AppImage",)},
            {"id": "other.desktop", "targets": ("/apps/Other.AppImage",)},
            {"id": "flatpak.desktop", "targets": ("app/org.example.Game/x86_64/stable",)},
        ))
        terminator = RunningAppTerminator(application_catalog=catalog)
        self.assertEqual(terminator._application_ids(
            1001, ("/usr/lib/steam/bin_steam.sh", "app/org.example.Game/x86_64/stable"),
            ("/apps/Lunar-*.AppImage",),
        ), ("lunar", "steam"))
        catalog.assert_called_once_with(1001)

    def test_catalog_failure_is_redacted_and_prevents_signaling(self):
        terminator = RunningAppTerminator(
            application_catalog=mock.Mock(side_effect=RuntimeError("private account data")),
        )
        terminator._pidfd_send_signal = mock.Mock()
        with mock.patch.object(terminator, "_identity"), \
                self.assertRaisesRegex(AppTerminationError, "^application identity discovery failed$"):
            terminator.terminate(1001, ("/usr/bin/game",), ())
        terminator._pidfd_send_signal.assert_not_called()

    def test_termination_discovers_scope_and_descendants_before_signaling(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            # Same kernel clock tick: ordering must follow ancestry rather
            # than assuming each child has a strictly later start time.
            self._process(proc_root, 101, uid, "/usr/bin/bash",
                          cgroup=self._scope(uid, "app-gnome-game-101.scope"))
            self._process(proc_root, 102, uid, "/opt/runtime/game", parent=101)
            self._process(proc_root, 103, uid, "/usr/bin/allowed")
            terminator = RunningAppTerminator(
                proc_root=proc_root,
                application_catalog=lambda _uid: (
                    {"id": "game.desktop", "targets": ("/opt/launcher.sh",)},
                ),
            )
            descriptors = {}
            signaled = []

            def pin(pid, _flags):
                descriptor = os.open("/dev/null", os.O_RDONLY)
                descriptors[descriptor] = pid
                return descriptor

            def send(descriptor, sig, _info, _flags):
                self.assertEqual(sig, signal.SIGKILL)
                pid = descriptors[descriptor]
                signaled.append(pid)
                # Simulate only these explicitly constructed fake processes
                # exiting. No real process is ever signaled by this regression.
                (proc_root / str(pid) / "status").unlink()

            terminator._pidfd_open = pin
            terminator._pidfd_send_signal = send
            with mock.patch.object(terminator, "_identity"), \
                    mock.patch.object(terminator, "_wait_for_exit"):
                count = terminator.terminate(uid, ("/opt/launcher.sh",), ())
            self.assertEqual(count, 2)
            self.assertEqual(signaled, [102, 101])
            self.assertTrue((proc_root / "103" / "status").exists())

    def test_invalid_scope_closes_all_pinned_descriptors(self):
        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            uid = os.getuid()
            self._process(proc_root, 101, uid, "/usr/bin/game")
            self._process(proc_root, 102, uid, "/usr/bin/other")
            (proc_root / "102" / "cgroup").write_bytes(b"\xff")
            terminator = RunningAppTerminator(proc_root=proc_root)
            descriptors = []

            def pin(_pid, _flags):
                descriptor = os.open("/dev/null", os.O_RDONLY)
                descriptors.append(descriptor)
                return descriptor

            terminator._pidfd_open = pin
            with self.assertRaisesRegex(AppTerminationError, "scope is unavailable"):
                terminator._matching_native_processes(
                    uid, ("/usr/bin/game",), (), (), ("game",),
                )
            for descriptor in descriptors:
                with self.assertRaises(OSError):
                    os.fstat(descriptor)

    def test_stat_lineage_handles_spaces_and_parentheses_in_process_name(self):
        with tempfile.TemporaryDirectory() as directory:
            stat = Path(directory) / "stat"
            stat.write_text("123 (an app) (name)) S 99 " + "0 " * 17 + "456\n")
            self.assertEqual(RunningAppTerminator._process_lineage(stat), (99, 456))

    def test_native_termination_uses_pidfd_sigkill_and_verifies_exit(self):
        descriptor = os.open("/dev/null", os.O_RDONLY)
        terminator = RunningAppTerminator()
        terminator._pidfd_send_signal = mock.Mock()
        with mock.patch.object(
                terminator, "_matching_native_processes",
                side_effect=[[_ProcessMatch(101, descriptor)], []],
        ):
            count = terminator._terminate_native(
                os.getuid(), ("/usr/bin/game",), (),
            )

        self.assertEqual(count, 1)
        terminator._pidfd_send_signal.assert_called_once_with(
            descriptor, signal.SIGKILL, None, 0,
        )
        with self.assertRaises(OSError):
            os.fstat(descriptor)

    def test_entry_invalidation_during_native_discovery_prevents_signaling(self):
        uid = os.getuid()
        denied = AccessDenied("desktop entry attempt is no longer active")
        descriptors = []

        def pin(_pid, _flags):
            descriptor = os.open("/dev/null", os.O_RDONLY)
            descriptors.append(descriptor)
            return descriptor

        def check_entry():
            # Model cancellation while the process scan opens a pidfd.
            if descriptors:
                raise denied

        with tempfile.TemporaryDirectory() as directory:
            proc_root = Path(directory)
            self._process(proc_root, 101, uid, "/usr/bin/game")
            terminator = RunningAppTerminator(proc_root=proc_root)
            terminator._pidfd_open = pin
            terminator._pidfd_send_signal = mock.Mock()
            with mock.patch.object(terminator, "_identity"), entry_effect(check_entry), \
                    self.assertRaises(AccessDenied) as refused:
                terminator.terminate(uid, ("/usr/bin/game",), ())

        self.assertIs(refused.exception, denied)
        terminator._pidfd_send_signal.assert_not_called()
        self.assertEqual(len(descriptors), 1)
        with self.assertRaises(OSError):
            os.fstat(descriptors[0])

    def test_preflight_rejects_missing_pidfd_support_for_native_apps(self):
        identity = SimpleNamespace(pw_uid=1001, pw_gid=1001, pw_dir="/home/child")
        terminator = RunningAppTerminator()
        terminator._pidfd_open = None
        with mock.patch(
                "oh_no_parent_control.app_termination.pwd.getpwuid",
                return_value=identity,
        ), self.assertRaisesRegex(AppTerminationError, "pidfd"):
            terminator.preflight(1001, ("/usr/bin/game",), ())

    def test_flatpak_kill_is_instance_scoped_and_runs_as_approved_child(self):
        identity = SimpleNamespace(pw_uid=1001, pw_gid=1101, pw_dir="/home/child")
        listings = iter((
            "Instance Application Arch Branch\n"
            "111 org.example.Game x86_64 stable\n"
            "222 org.example.Other x86_64 stable\n",
            "222 org.example.Other x86_64 stable\n",
        ))

        def run(command, **kwargs):
            if command[1] == "ps":
                kwargs["stdout"].write(next(listings).encode("utf-8"))
            return SimpleNamespace(returncode=0)

        with tempfile.TemporaryDirectory() as runtime_directory, \
                mock.patch(
                    "oh_no_parent_control.app_termination.subprocess.run",
                    side_effect=run,
                ) as subprocess_run:
            (Path(runtime_directory) / "1001" / ".flatpak").mkdir(parents=True)
            terminator = RunningAppTerminator(runtime_root=Path(runtime_directory))
            count = terminator._terminate_flatpaks(
                identity, ("app/org.example.Game/x86_64/stable",),
            )

        self.assertEqual(count, 1)
        commands = [call.args[0] for call in subprocess_run.call_args_list]
        self.assertEqual(commands, [
            [
                "/usr/bin/flatpak", "ps",
                "--columns=instance:full,application:full,arch:full,branch:full",
            ],
            ["/usr/bin/flatpak", "kill", "111"],
            [
                "/usr/bin/flatpak", "ps",
                "--columns=instance:full,application:full,arch:full,branch:full",
            ],
        ])
        for call in subprocess_run.call_args_list:
            self.assertEqual(call.kwargs["user"], 1001)
            self.assertEqual(call.kwargs["group"], 1101)
            self.assertEqual(call.kwargs["extra_groups"], ())
            self.assertEqual(
                call.kwargs["env"]["XDG_RUNTIME_DIR"],
                str(Path(runtime_directory) / "1001"),
            )
            self.assertFalse(call.kwargs["shell"])

    def test_flatpak_listing_failure_does_not_attempt_a_kill(self):
        identity = SimpleNamespace(pw_uid=1001, pw_gid=1101, pw_dir="/home/child")

        def run(_command, **_kwargs):
            return SimpleNamespace(returncode=1)

        with tempfile.TemporaryDirectory() as runtime_directory, \
                mock.patch(
                    "oh_no_parent_control.app_termination.subprocess.run",
                    side_effect=run,
                ) as subprocess_run, \
                self.assertRaisesRegex(AppTerminationError, "discovery"):
            (Path(runtime_directory) / "1001" / ".flatpak").mkdir(parents=True)
            terminator = RunningAppTerminator(runtime_root=Path(runtime_directory))
            terminator._terminate_flatpaks(identity, ("org.example.Game",))

        self.assertEqual(len(subprocess_run.call_args_list), 1)

    def test_entry_invalidation_during_flatpak_discovery_prevents_kill(self):
        identity = SimpleNamespace(pw_uid=1001, pw_gid=1101, pw_dir="/home/child")
        denied = AccessDenied("desktop entry attempt is no longer active")
        listed = False

        def run(command, **kwargs):
            nonlocal listed
            self.assertEqual(command[1], "ps")
            kwargs["stdout"].write(b"111 org.example.Game x86_64 stable\n")
            listed = True
            return SimpleNamespace(returncode=0)

        def check_entry():
            if listed:
                raise denied

        with tempfile.TemporaryDirectory() as runtime_directory, mock.patch(
                "oh_no_parent_control.app_termination.subprocess.run", side_effect=run,
        ) as subprocess_run:
            runtime_root = Path(runtime_directory)
            (runtime_root / "1001" / ".flatpak").mkdir(parents=True)
            flatpak = runtime_root / "flatpak"
            flatpak.touch(mode=0o700)
            terminator = RunningAppTerminator(runtime_root=runtime_root, flatpak=str(flatpak))
            with mock.patch.object(terminator, "_identity", return_value=identity), entry_effect(check_entry), \
                    self.assertRaises(AccessDenied) as refused:
                terminator.terminate(1001, ("org.example.Game",), ())

        self.assertIs(refused.exception, denied)
        subprocess_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
