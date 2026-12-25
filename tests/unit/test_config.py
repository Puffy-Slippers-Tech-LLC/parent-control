import json
import os
import stat
import tempfile
import unittest
from unittest import mock
from types import SimpleNamespace

import pytest

from oh_no_parent_control.config import ConfigurationError, load, validate, validate_target


from tests.support.configuration import valid_config


class ConfigTests(unittest.TestCase):
    def test_valid(self):
        config = validate(valid_config())
        self.assertEqual(config.kiosk_uid, 991)

    def test_unknown_keys_rejected_at_each_level(self):
        for mutate in (
            lambda c: c.update(extra=True),
            lambda c: c.update(minimum_request_interval_seconds=5),
        ):
            value = valid_config()
            mutate(value)
            with self.assertRaises(ConfigurationError):
                validate(value)

    def test_uid_rules(self):
        for kiosk in (0, -1, 1 << 32):
            value = valid_config()
            value["kiosk_uid"] = kiosk
            with self.assertRaises(ConfigurationError):
                validate(value)

    def test_malformed_choices(self):
        mutations = (
            lambda c: c.update(version=2),
            lambda c: c.update(version=5),
            lambda c: c.update(version=True),
            lambda c: c.update(version=3),
        )
        for mutate in mutations:
            value = valid_config()
            mutate(value)
            with self.assertRaises(ConfigurationError):
                validate(value)

    def test_target_forms(self):
        self.assertEqual(validate_target("org.example.App"), "org.example.App")
        self.assertEqual(
            validate_target("app/org.example.App/x86_64/stable"),
            "app/org.example.App/x86_64/stable",
        )
        self.assertEqual(validate_target("/usr/bin/example"), "/usr/bin/example")
        for value in ("example", "../bin/x", "relative/path", "/", "/a/../b", ""):
            with self.assertRaises(ConfigurationError):
                validate_target(value)

    def test_duplicate_json_key(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as stream:
            stream.write('{"version":1,"version":1}')
            path = stream.name
        try:
            with self.assertRaisesRegex(ConfigurationError, "duplicate key"):
                load(path, require_secure_file=False)
        finally:
            os.unlink(path)

    def test_secure_file_checks_owner_and_mode(self):
        with tempfile.NamedTemporaryFile("w", delete=False) as stream:
            json.dump(valid_config(), stream)
            path = stream.name
        try:
            parent = SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0)
            file_info = SimpleNamespace(st_mode=stat.S_IFREG | 0o622, st_uid=0)
            with mock.patch("pathlib.Path.stat", return_value=parent), \
                    mock.patch("os.fstat", return_value=file_info):
                with self.assertRaises(ConfigurationError):
                    load(path)
        finally:
            os.unlink(path)


def test_upgrade_replaces_machine_configuration_before_broker_reads_it(tmp_path, monkeypatch):
    from tests.support.paths import ROOT
    from tools import provision

    installed = tmp_path / "usr/share/oh-no-parent-control"
    installed.mkdir(parents=True)
    (installed / "config.example.json").write_bytes((ROOT / "config/config.example.json").read_bytes())
    (installed / "com.puffyslippers.OhNoParentControl1.conf.in").write_text("@KIOSK_USER@\n")
    config = tmp_path / "etc/oh-no-parent-control/config.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({
        "version": 3, "kiosk_uid": 1006, "minimum_request_interval_seconds": 5,
    }))
    monkeypatch.setattr(provision.os, "chown", lambda *_args: None)
    monkeypatch.setattr(provision.os, "fchown", lambda *_args: None)

    user = SimpleNamespace(pw_uid=1006, pw_name="oh-no-parent-control")
    for _ in range(2):  # Upgrade and subsequent package reconfiguration.
        provision.provision_configuration(tmp_path, user)
        assert json.loads(config.read_text()) == {"version": 4, "kiosk_uid": 1006}
        assert load(config, require_secure_file=False).kiosk_uid == 1006
        assert stat.S_IMODE(config.stat().st_mode) == 0o600


@pytest.mark.parametrize("interfaces, missing", [
    ('''<interface name="org.freedesktop.Accounts.User"/>
        <interface name="com.endlessm.ParentalControls.SessionLimits"/>''', "no"),
    ('''<interface name="org.freedesktop.Accounts.User"/>
        <node name="child"><interface name="com.endlessm.ParentalControls.SessionLimits"/></node>''', "yes"),
    ('<interface name="com.endlessm.ParentalControls.SessionLimits"/>', None),
], ids=["present", "missing-on-user", "invalid-user-object"])
def test_session_limits_probe_reads_only_the_owned_user(monkeypatch, capsys, interfaces, missing):
    from tools import provision

    user = SimpleNamespace(pw_uid=1006)
    path = "/org/freedesktop/Accounts/User1006"
    bus = mock.Mock(side_effect=["ao 0", f'o "{path}"', f"<node>{interfaces}</node>"])
    configure = mock.Mock()
    monkeypatch.setattr(provision.os, "geteuid", lambda: 0)
    monkeypatch.setattr(provision, "kiosk_account", mock.Mock(return_value=user))
    monkeypatch.setattr(provision, "provision_configuration", configure)
    monkeypatch.setattr(provision, "busctl", bus)

    arguments = ["--kiosk-user", provision.KIOSK_USER, "--session-limits-missing"]
    if missing is None:
        with pytest.raises(SystemExit, match="invalid introspection"):
            provision.main(arguments)
        assert capsys.readouterr().out == ""
    else:
        assert provision.main(arguments) == 0
        assert capsys.readouterr().out == f"{missing}\n"

    provision.kiosk_account.assert_called_once()
    configure.assert_not_called()
    assert bus.call_args_list == [
        mock.call("call", provision.BUS, provision.MANAGER, provision.BUS, "ListCachedUsers"),
        mock.call("call", provision.BUS, provision.MANAGER, provision.BUS, "FindUserById", "x", "1006"),
        mock.call("--xml-interface", "introspect", provision.BUS, path),
    ]


if __name__ == "__main__":
    unittest.main()
