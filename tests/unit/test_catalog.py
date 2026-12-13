import fnmatch
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from oh_no_parent_control import snap_identity
from oh_no_parent_control.catalog import _application, list_apps, suggested_patterns
from oh_no_parent_control.core import UserAccount


class CatalogTests(unittest.TestCase):
    def test_catalog_preserves_os_names_and_desktop_entry_translations(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            executable = home / "game"
            executable.touch()
            launcher = home / "game.desktop"
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=OS Game\nName[de]=Spiel\n"
                "Name[pt_BR]=Jogo\nName[zh_TW]=遊戲\nComment=Default\nComment[de]=Beschreibung\n"
                f"Exec={executable}\nIcon=game\n", encoding="utf-8")
            app = _application(launcher, "game.desktop", home)
        self.assertEqual(app["name"], "OS Game")
        self.assertEqual(app["localized_names"], {"de": "Spiel", "pt_br": "Jogo", "zh_tw": "遊戲"})
        self.assertEqual(app["localized_descriptions"], {"de": "Beschreibung"})
        self.assertEqual(app["icon"], "game")

    def test_appimage_desktop_launcher_uses_its_absolute_executable_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            appimage = home / "Applications" / "Lunar Client.AppImage"
            appimage.parent.mkdir()
            appimage.touch()
            launcher = home / "lunarclient.desktop"
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=Lunar Client\n"
                f"Exec='{appimage}' --no-sandbox\nIcon=lunar-client\n",
                encoding="utf-8",
            )

            application = _application(launcher, "lunarclient.desktop", home)

        self.assertEqual(application["targets"], (str(appimage),))
        self.assertEqual(application["name"], "Lunar Client")

    def test_versioned_appimage_gets_an_editable_pattern_suggestion(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            appimage = home / "Applications" / "Lunar Client-3.7.17-abc.AppImage"
            appimage.parent.mkdir()
            appimage.touch()
            launcher = home / "lunarclient.desktop"
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=Lunar Client\n"
                f"Exec='{appimage}'\n", encoding="utf-8",
            )
            application = _application(launcher, "lunarclient.desktop", home)
        self.assertEqual(application["suggested_patterns"], (
            f"{appimage.parent}/Lunar Client-*.AppImage",))

    def test_versioned_appimage_with_guid_gets_a_version_stable_pattern(self):
        target = (
            "/home/adrian/Applications/"
            "Lunar Client-3.7.13-ow_e1eda9a97aab9c00fb9acf48129edd99.AppImage"
        )

        self.assertEqual(suggested_patterns(target), (
            "/home/adrian/Applications/Lunar Client-*.AppImage",
        ))

    def test_version_pattern_survives_removal_of_integration_hash(self):
        directory = "/home/child/Applications"
        old = f"{directory}/Lunar Client-3.7.17-ow_2efff2fd1cdfecc506766be231242432.AppImage"
        updated = f"{directory}/Lunar Client-3.7.20-ow.AppImage"
        pattern, = suggested_patterns(old)
        self.assertTrue(fnmatch.fnmatchcase(updated, pattern))
        self.assertTrue(fnmatch.fnmatchcase(old, pattern))
        self.assertFalse(fnmatch.fnmatchcase(f"{directory}/Other Client-3.7.20.AppImage", pattern))
        self.assertEqual(suggested_patterns(updated), (pattern,))

    def test_hash_only_appimage_keeps_its_application_prefix(self):
        self.assertEqual(suggested_patterns(
            "/home/child/Applications/pCloud_42870ec3026efef69e0bdaa75c9347c4.AppImage"),
            ("/home/child/Applications/pCloud_*.AppImage",))

    def test_hash_before_version_remains_version_independent(self):
        self.assertEqual(suggested_patterns(
            "/apps/Client_42870ec3026efef69e0bdaa75c9347c4-3.7.17.AppImage"),
            ("/apps/Client_*-*.AppImage",))

    def test_catalog_reads_the_managed_users_private_desktop_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            executable = home / "Applications" / "Game.AppImage"
            executable.parent.mkdir()
            executable.touch()
            applications = home / ".local" / "share" / "applications"
            applications.mkdir(parents=True)
            (applications / "game.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Game\n"
                f"Exec='{executable}'\n",
                encoding="utf-8",
            )
            user = UserAccount(1001, "adrian", "Adrian", False, False, True)
            account = SimpleNamespace(pw_uid=1001, pw_dir=str(home))

            with patch("oh_no_parent_control.catalog.pwd.getpwnam", return_value=account), \
                    patch("oh_no_parent_control.catalog.SYSTEM_APPLICATION_DIRS", ()):
                catalog = list_apps(user)

        self.assertEqual(catalog[0]["id"], "game.desktop")
        self.assertEqual(catalog[0]["targets"], (str(executable),))

    def test_catalog_follows_flatpak_exported_desktop_entry_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            deployment = home / ".local/share/flatpak/app/com.mojang.Minecraft/current/active/export/share/applications"
            deployment.mkdir(parents=True)
            launcher = deployment / "com.mojang.Minecraft.desktop"
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=Minecraft\n"
                "X-Flatpak=com.mojang.Minecraft\n"
                "Exec=/usr/bin/flatpak run --arch=x86_64 --branch=stable "
                "com.mojang.Minecraft\n",
                encoding="utf-8",
            )
            exports = home / ".local/share/flatpak/exports/share/applications"
            exports.mkdir(parents=True)
            (exports / launcher.name).symlink_to(launcher)
            user = UserAccount(1001, "adrian", "Adrian", False, False, True)
            account = SimpleNamespace(pw_uid=1001, pw_dir=str(home))

            with patch("oh_no_parent_control.catalog.pwd.getpwnam", return_value=account), \
                    patch("oh_no_parent_control.catalog.SYSTEM_APPLICATION_DIRS", ()):
                catalog = list_apps(user)

        self.assertEqual(catalog[0]["id"], "com.mojang.Minecraft.desktop")
        self.assertEqual(catalog[0]["name"], "Minecraft")
        self.assertEqual(
            catalog[0]["targets"],
            ("app/com.mojang.Minecraft/x86_64/stable",),
        )

    def test_snap_launcher_preserves_its_public_command_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            command_directory = self._snap_tree(root, "firefox_parallel", "firefox")
            launcher = root / "firefox_firefox.desktop"
            alias = command_directory / "browse"
            alias.symlink_to("firefox_parallel")
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=Firefox Browser\n"
                "X-SnapInstanceName=firefox_parallel\nX-SnapAppName=firefox\n"
                f"Exec={alias} %u\n",
                encoding="utf-8",
            )
            with self._snap_inventory(root, command_directory):
                application = _application(
                    launcher, "firefox_firefox.desktop", root,
                )
                resolved = snap_identity.resolve_snap(application["targets"][0])
                with self.assertRaisesRegex(snap_identity.SnapError, "reassigned"):
                    snap_identity.resolve_snap(str(alias))
                wrapper = root / "usr/bin/snap"
                daemon = wrapper.with_name("snapd")
                wrapper.rename(daemon)
                wrapper.symlink_to(daemon)
                self.assertEqual(
                    _application(launcher, "firefox_firefox.desktop", root), application,
                )
        self.assertEqual(application["name"], "Firefox Browser")
        self.assertEqual(application["targets"], (str(command_directory / "firefox_parallel"),))
        self.assertEqual(resolved.label, "snap.firefox_parallel.firefox")
        self.assertTrue(resolved.supports_closure)
        self.assertEqual(set(resolved.files), {
            str(command_directory.parent / "firefox_parallel" / revision / payload)
            for revision in ("72", "73")
            for payload in ("firefox.launcher", "usr/lib/firefox/firefox")
        })
        self.assertEqual([mount for _, _, mount in resolved.file_ids], [72, 72, 73, 73])

    def test_snap_metadata_does_not_bless_an_unrelated_symlink(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            command_directory = self._snap_tree(root, "thunderbird", "thunderbird")
            command = command_directory / "thunderbird"
            command.unlink()
            command.symlink_to("/usr/bin/unrelated")
            launcher = root / "thunderbird_thunderbird.desktop"
            launcher.write_text(
                "[Desktop Entry]\nType=Application\nName=Thunderbird Mail\n"
                "X-SnapInstanceName=thunderbird\nX-SnapAppName=thunderbird\n"
                f"Exec={command} %u\n",
                encoding="utf-8",
            )

            with self._snap_inventory(root, command_directory):
                application = _application(
                    launcher, "thunderbird_thunderbird.desktop", root,
                )

        self.assertIsNone(application)

    def test_snap_shared_or_unverifiable_payload_never_becomes_a_deny_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = self._snap_tree(root, "thunderbird", "viewer")
            command = str(directory / "thunderbird.viewer")
            revision = directory.parent / "thunderbird/73"
            metadata = revision / "meta/snap.yaml"
            with self._snap_inventory(root, directory):
                self.assertEqual(
                    snap_identity.resolve_snap(command).files,
                    tuple(str(revision.parent / number / "bin/viewer") for number in ("72", "73")),
                )
                original = metadata.read_text(encoding="utf-8")
                older = revision.parent / "72/meta/snap.yaml"
                prior = older.read_text(encoding="utf-8")
                older.write_text(prior.replace("  viewer:", "  other:"), encoding="utf-8")
                with self.assertRaisesRegex(snap_identity.SnapError, "across revisions"):
                    snap_identity.resolve_snap(command)
                older.write_text(prior, encoding="utf-8")
                helper = revision / "bin/shared"
                helper.hardlink_to(revision / "bin/viewer")
                metadata.write_text(original + "  other:\n    command: bin/shared --other\n",
                                    encoding="utf-8")
                with self.assertRaisesRegex(snap_identity.SnapError, "share"):
                    snap_identity.resolve_snap(command)
                metadata.write_text(original, encoding="utf-8")
                (revision / "bin/viewer").write_bytes(b"#!/bin/sh\n")
                self.assertIsNotNone(snap_identity.resolve_snap_command(command))
                with self.assertRaisesRegex(snap_identity.SnapError, "unverified"):
                    snap_identity.resolve_snap(command)
                metadata.write_text(original + "apps: {}\n", encoding="utf-8")
                with self.assertRaisesRegex(snap_identity.SnapError, "duplicate"):
                    snap_identity.resolve_snap(command)
                metadata.write_text(original, encoding="utf-8")
                self.assertIsNone(snap_identity.resolve_snap(str(directory / "thunderbird.removed")))
                with (root / "mountinfo").open("a", encoding="ascii") as mounts:
                    mounts.write(f"\n88 12 7:1 / {directory.parent}/other/80 ro "
                                 "- squashfs /dev/loop0 ro\n")
                with self.assertRaisesRegex(snap_identity.SnapError, "share"):
                    snap_identity.resolve_snap(command)
                command_path = Path(command)
                command_path.unlink()
                with self.assertRaises(snap_identity.SnapError):
                    snap_identity.resolve_snap(command)
                self.assertIsNone(snap_identity.resolve_snap(str(directory / "missing")))

    @staticmethod
    def _snap_tree(root, instance, app):
        image_root = root / "snap"
        directory = image_root / "bin"
        directory.mkdir(parents=True)
        base = instance.partition("_")[0]
        name = instance if app == base else f"{instance}.{app}"
        wrapper = root / "usr/bin/snap"
        wrapper.parent.mkdir(parents=True)
        wrapper.touch(mode=0o755)
        (directory / name).symlink_to(wrapper)
        mountinfo = []
        for mount_id in (72, 73):
            revision = image_root / instance / str(mount_id)
            metadata = revision / "meta/snap.yaml"
            metadata.parent.mkdir(parents=True)
            command = "firefox.launcher" if base == "firefox" else "bin/viewer"
            metadata.write_text(
                f"name: {base}\nconfinement: strict\napps:\n  {app}:\n    command: {command}\n"
                + ("  geckodriver:\n    command: usr/lib/firefox/geckodriver\n"
                   if base == "firefox" else ""),
                encoding="utf-8",
            )
            files = (
                ((command, b"#!/bin/sh\n"), ("usr/lib/firefox/firefox", b"\x7fELF"),
                 ("usr/lib/firefox/geckodriver", b"\x7fELF"))
                if base == "firefox" else ((command, b"\x7fELF"),)
            )
            for name, header in files:
                payload = revision / name
                payload.parent.mkdir(parents=True, exist_ok=True)
                payload.write_bytes(header)
                payload.chmod(0o755)
            mountinfo.append(f"{mount_id} 12 7:1 / {revision} ro - squashfs /dev/loop0 ro")
        (image_root / instance / "current").symlink_to("73")
        (root / "mountinfo").write_text("\n".join(mountinfo), encoding="ascii")
        (root / "profiles").write_text(f"snap.{instance}.{app} (enforce)\n", encoding="ascii")
        return directory

    @staticmethod
    def _snap_inventory(root, directory):
        def mount_id(descriptor):
            path = Path(os.readlink(f"/proc/self/fd/{descriptor}"))
            return int(path.relative_to(directory.parent).parts[1])

        return patch.multiple(
            snap_identity, SNAP_COMMAND_DIRS=(directory,),
            SNAP_BINARY=root / "usr/bin/snap",
            APPARMOR_PROFILES=root / "profiles", MOUNTINFO=root / "mountinfo",
            _ROOT_UID=os.getuid(),
            _root_owned=lambda info: info.st_uid == os.getuid() or info.st_uid == 0,
            _mount_id=mount_id,
        )
