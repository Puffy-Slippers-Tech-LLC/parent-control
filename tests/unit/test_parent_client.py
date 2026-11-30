import unittest
from unittest import mock

from gi.repository import Gio, GLib

from parent.oh_no_parent_control_parent.client import (
    BUS_NAME,
    INTERFACE,
    OBJECT_PATH,
    BrokerClient,
    broker_unavailable,
    management_access_denied,
    broker_reboot_required,
)


class FakeConnection:
    """An administrator without retained AccountsService authorization."""

    def __init__(self, status=(1800, 600, 300, 2100), error=None,
                 grant_status=(2**40, 1234, 30, 60, 90, 40, 0, "fixed", 1324, 390),
                 grant_error=None, allowance_status=("paused", 0), allowance_error=None):
        self.status = status
        self.error = error
        self.grant_status = grant_status
        self.grant_error = grant_error
        self.allowance_status = allowance_status
        self.allowance_error = allowance_error
        self.calls = []
        self.timeouts = []

    def call_sync(self, name, path, interface, method, parameters,
                  reply_type, flags, timeout, _cancellable):
        unpacked = None if parameters is None else parameters.unpack()
        self.calls.append((name, path, interface, method, unpacked,
                           reply_type.dup_string(), flags))
        self.timeouts.append(timeout)
        if name == "org.freedesktop.Accounts":
            raise Gio.DBusError.new_for_dbus_error(
                "org.freedesktop.Accounts.Error.PermissionDenied",
                "Authentication is required",
            )
        if name == "org.freedesktop.MalcontentTimer1" and method == "QueryUsage":
            return GLib.Variant("(a(tt))", ([],))
        if name == BUS_NAME and method == "GetPreferences":
            return GLib.Variant("(s)", (
                '{"parent_control_enabled": true, "daily_time_limit_minutes": 30}',
            ))
        if name == BUS_NAME and method == "RecoverChildExtension":
            return GLib.Variant("(b)", (True,))
        if name == BUS_NAME and method == "GetPolicyWarnings":
            return GLib.Variant("(as)", (["game.desktop"],))
        if name == BUS_NAME and method == "GetOwnLanguage":
            return GLib.Variant("(s)", ("",))
        if name == BUS_NAME and method == "SetOwnLanguage":
            return GLib.Variant("(s)", unpacked)
        if name == BUS_NAME and method in ('GetOwnWhatsNew', 'AcknowledgeOwnWhatsNew'):
            return GLib.Variant('(s)', ('{"product_version":"1.4","records":[]}',))
        if name == BUS_NAME and method == "GetTimeStatus":
            if self.error is not None:
                raise self.error
            return GLib.Variant("(uuuu)", self.status)
        if name == BUS_NAME and method == "GetGrantStatus":
            if self.grant_error is not None:
                raise self.grant_error
            return GLib.Variant("(ttuuuuustu)", self.grant_status)
        if name == BUS_NAME and method == "GetAllowanceStatus":
            if self.allowance_error is not None:
                raise self.allowance_error
            return GLib.Variant("(st)", self.allowance_status)
        if name == BUS_NAME and method == "HasRunningSoftBlockedApps":
            return GLib.Variant("(b)", (True,))
        if name == BUS_NAME and method == "ListRunningSoftBlockedApps":
            return GLib.Variant("(as)", (["soft.desktop"],))
        raise AssertionError(f"unexpected call: {name} {method}")


class ParentClientTests(unittest.TestCase):
    def test_recovery_targets_selected_child_through_broker(self):
        connection = FakeConnection()
        self.assertTrue(BrokerClient(connection).recover_child_extension(1001))
        self.assertEqual(connection.calls[0][3:6],
                         ("RecoverChildExtension", (1001,), "(b)"))

    def test_release_notes_use_caller_scoped_json_api(self):
        connection = FakeConnection()
        client = BrokerClient(connection)
        expected = {'product_version': '1.4', 'records': []}
        self.assertEqual(client.get_own_whats_new(), expected)
        self.assertEqual(client.acknowledge_own_whats_new('1.4'), expected)
        self.assertEqual([call[3:6] for call in connection.calls], [
            ('GetOwnWhatsNew', None, '(s)'),
            ('AcknowledgeOwnWhatsNew', ('1.4',), '(s)'),
        ])
    def test_running_soft_app_list_reads_only_selected_child_ids(self):
        connection = FakeConnection()
        self.assertEqual(BrokerClient(connection).list_running_soft_blocked_apps(1001), ["soft.desktop"])
        self.assertEqual(connection.calls[0][3:6], ("ListRunningSoftBlockedApps", (1001,), "(as)"))

    def test_reboot_required_requires_exact_broker_error_identity(self):
        for name in (f'{BUS_NAME}.Error.RebootRequired', f'{BUS_NAME}.Error.Failed',
                     'org.freedesktop.DBus.Error.RebootRequired'):
            error = Gio.DBusError.new_for_dbus_error(name, 'private-account-detail')
            self.assertEqual(broker_reboot_required(error),
                             name == f'{BUS_NAME}.Error.RebootRequired')
        self.assertFalse(broker_reboot_required(RuntimeError('RebootRequired')))

    def test_personal_language_uses_caller_scoped_api_without_child_uid(self):
        connection = FakeConnection()
        client = BrokerClient(connection)
        self.assertEqual(client.get_own_language(), "")
        self.assertEqual(client.set_own_language("pt-BR"), "pt-BR")
        self.assertEqual([call[3:6] for call in connection.calls], [
            ("GetOwnLanguage", None, "(s)"),
            ("SetOwnLanguage", ("pt-BR",), "(s)"),
        ])

    def test_policy_warnings_use_the_authorized_target_method(self):
        connection = FakeConnection()
        self.assertEqual(BrokerClient(connection).get_policy_warnings(1001), ["game.desktop"])
        self.assertEqual(connection.calls[0][3:6], ("GetPolicyWarnings", (1001,), "(as)"))
    def test_management_denial_requires_exact_broker_error_identity(self):
        for name in (f"{BUS_NAME}.Error.AccessDenied", f"{BUS_NAME}.Error.Failed",
                     "org.freedesktop.DBus.Error.ServiceUnknown",
                     "org.freedesktop.DBus.Error.AccessDenied"):
            with self.subTest(name=name):
                error = Gio.DBusError.new_for_dbus_error(name, "private-account-detail")
                self.assertEqual(management_access_denied(error),
                                 name == f"{BUS_NAME}.Error.AccessDenied")
        self.assertFalse(management_access_denied(RuntimeError("AccessDenied")))

    def test_broker_outage_excludes_authorization_and_product_errors(self):
        unavailable = ("org.freedesktop.DBus.Error.NameHasNoOwner",
                       "org.freedesktop.DBus.Error.ServiceUnknown",
                       "org.freedesktop.DBus.Error.NoReply")
        for name in (*unavailable, "org.freedesktop.DBus.Error.AccessDenied",
                     f"{BUS_NAME}.Error.AccessDenied", f"{BUS_NAME}.Error.Failed"):
            with self.subTest(name=name):
                error = Gio.DBusError.new_for_dbus_error(name, "private-detail")
                self.assertEqual(broker_unavailable(error), name in unavailable)
        self.assertFalse(broker_unavailable(RuntimeError("NameHasNoOwner")))

    def test_time_status_works_without_accountsservice_authorization(self):
        connection = FakeConnection()

        status = BrokerClient(connection).get_time_status(1001, 300)

        self.assertEqual(status, {
            "daily_allowance_remaining_seconds": 1800,
            "one_time_grant_remaining_seconds": 600,
            "additional_one_time_grant_seconds": 300,
            "calculated_active_extension_seconds": 2100,
        })
        self.assertEqual(connection.calls, [(
            BUS_NAME, OBJECT_PATH, INTERFACE, "GetTimeStatus", (1001, 300),
            "(uuuu)", Gio.DBusCallFlags.NONE,
        )])

    def test_periodic_refresh_uses_current_broker_status_without_adding_time(self):
        connection = FakeConnection(status=(0, 60, 0, 60))
        client = BrokerClient(connection)

        self.assertEqual(client.get_time_status(1001)["calculated_active_extension_seconds"], 60)
        connection.status = (0, 0, 0, 0)
        status = client.get_time_status(1001)
        self.assertEqual(status["calculated_active_extension_seconds"], 0)
        self.assertTrue(status["has_running_soft_blocked_apps"])
        connection.status = (0, 300, 0, 300)
        self.assertEqual(client.get_time_status(1002)["calculated_active_extension_seconds"], 300)

        self.assertEqual([call[3:5] for call in connection.calls], [
            ("GetTimeStatus", (1001, 0)),
            ("GetTimeStatus", (1001, 0)),
            ("HasRunningSoftBlockedApps", (1001,)),
            ("GetTimeStatus", (1002, 0)),
        ])

    def test_grant_status_distinguishes_displayed_contribution_from_pausable_credit(self):
        connection = FakeConnection()

        status = BrokerClient(connection).get_grant_status(1001, 300)

        self.assertEqual(status.revision, 2**40)
        self.assertEqual(status.grant_remaining_seconds, 60)
        self.assertEqual(status.running_beyond_daily_seconds, 40)
        self.assertEqual(status.total_seconds, 90)
        self.assertEqual(status.estimate_seconds, 390)
        self.assertEqual(connection.calls[0][3:6],
                         ("GetGrantStatus", (1001, 300), "(ttuuuuustu)"))
        self.assertEqual(connection.timeouts, [30_000])

    def test_older_broker_projects_only_the_grant_contribution_without_state(self):
        connection = FakeConnection(
            status=(1800, 2100, 0, 2100), grant_error=Gio.DBusError.new_for_dbus_error(
                "org.freedesktop.DBus.Error.UnknownMethod", "unknown method"),
        )
        client = BrokerClient(connection)

        with mock.patch("parent.oh_no_parent_control_parent.client.time.time", return_value=1000):
            status = client.get_screen_time_status(1001)
        self.assertEqual(status, {
            "evaluated_at_epoch_seconds": 1000,
            "daily_remaining_seconds": 1800, "grant_remaining_seconds": 300, "total_seconds": 2100,
            "running_mode": "none", "running_end_epoch_seconds": 3100,
            "saved_seconds": 0,
        })
        self.assertEqual([call[3:5] for call in connection.calls], [
            ("GetAllowanceStatus", (1001,)), ("GetGrantStatus", (1001, 0)), ("GetTimeStatus", (1001, 0)),
        ])

    def test_screen_time_status_includes_saved_time_and_checks_apps_at_zero_total(self):
        connection = FakeConnection(
            grant_status=(1, 1234, 0, 600, 600, 0, 600, "none", 0, 0),
        )
        client = BrokerClient(connection)

        status = client.get_screen_time_status(1001)
        self.assertEqual(status["evaluated_at_epoch_seconds"], 1234)
        self.assertEqual(status["total_seconds"], 600)
        self.assertEqual(status["grant_remaining_seconds"], 600)
        self.assertEqual(status["saved_seconds"], 600)
        self.assertEqual([call[3:5] for call in connection.calls], [
            ("GetAllowanceStatus", (1001,)),
            ("GetGrantStatus", (1001, 0)),
        ])

        connection.grant_status = (2, 1240, 0, 0, 0, 0, 0, "none", 0, 0)
        status = client.get_screen_time_status(1001)
        self.assertEqual(status["saved_seconds"], 0)
        self.assertTrue(status["has_running_soft_blocked_apps"])
        self.assertEqual([call[3:5] for call in connection.calls[2:]], [
            ("GetAllowanceStatus", (1001,)),
            ("GetGrantStatus", (1001, 0)),
            ("HasRunningSoftBlockedApps", (1001,)),
        ])

    def test_screen_time_status_reads_the_selected_childs_native_allowance_deadline(self):
        connection = FakeConnection(
            grant_status=(1, 1234, 900, 0, 900, 0, 0, "none", 0, 0),
            allowance_status=("running", 255_000_000),
        )
        client = BrokerClient(connection)
        with mock.patch.object(GLib, "get_monotonic_time", return_value=100_000_000) as clock:
            status = client.get_screen_time_status(1001)
            self.assertEqual(status["allowance_deadline_us"], 255_000_000)
            self.assertNotIn("has_running_soft_blocked_apps", status)
            self.assertEqual([call[3:6] for call in connection.calls], [
                ("GetAllowanceStatus", (1001,), "(st)"),
                ("GetGrantStatus", (1001, 0), "(ttuuuuustu)"),
            ])

            clock.return_value = 255_000_000
            self.assertTrue(client.get_screen_time_status(1001)["has_running_soft_blocked_apps"])
            self.assertEqual(connection.calls[-1][3:5], ("HasRunningSoftBlockedApps", (1001,)))

    def test_screen_time_status_does_not_restart_an_inconsistent_native_countdown(self):
        connection = FakeConnection(grant_status=(1, 1234, 60, 0, 60, 0, 0, "none", 0, 0),
                                    allowance_status=("running", 255_000_000))
        client = BrokerClient(connection)
        with mock.patch.object(GLib, "get_monotonic_time", side_effect=(100_000_000, 160_000_000)):
            for _ in range(2):
                status = client.get_screen_time_status(1001)
                self.assertEqual(status["allowance_deadline_us"], 0)
                self.assertEqual(status["daily_remaining_seconds"], 60)

    def test_screen_time_status_keeps_recorded_daily_balance_without_a_native_deadline(self):
        connection = FakeConnection(grant_status=(1, 1234, 900, 0, 900, 0, 0, "none", 0, 0))
        client = BrokerClient(connection)
        for name in (None, "org.freedesktop.DBus.Error.UnknownMethod",
                     f"{BUS_NAME}.Error.AccessDenied", f"{BUS_NAME}.Error.BackendFailure"):
            with self.subTest(error=name):
                connection.allowance_error = (Gio.DBusError.new_for_dbus_error(name, "unavailable")
                                              if name else None)
                status = client.get_screen_time_status(1001)
                self.assertEqual(status["allowance_deadline_us"], 0)
                self.assertEqual(status["daily_remaining_seconds"], 900)

    def test_screen_time_status_cannot_use_an_active_grants_deadline_as_daily_time(self):
        connection = FakeConnection(grant_status=(1, 1234, 900, 60, 960, 60, 0, "fixed", 2194, 0),
                                    allowance_status=("running", 255_000_000))
        with mock.patch("parent.oh_no_parent_control_parent.client.time.time", return_value=1234):
            status = BrokerClient(connection).get_screen_time_status(1001)
        self.assertEqual(status["allowance_deadline_us"], 0)
        self.assertEqual([call[3] for call in connection.calls], ["GetAllowanceStatus", "GetGrantStatus"])
        connection.allowance_status = ("effective", 105_000_000)
        # A grant can settle between the two reads. Its native combined
        # endpoint must still be excluded from the Parent allowance row.
        connection.grant_status = (2, 1234, 900, 0, 900, 0, 0, "none", 0, 0)
        with mock.patch.object(GLib, "get_monotonic_time", return_value=100_000_000):
            status = BrokerClient(connection).get_screen_time_status(1001)
        self.assertEqual(status["allowance_deadline_us"], 0)

    def test_screen_time_status_propagates_native_read_invalidation(self):
        for name in ("Busy", "RebootRequired"):
            with self.subTest(error=name):
                error = Gio.DBusError.new_for_dbus_error(f"{BUS_NAME}.Error.{name}", "retry")
                connection = FakeConnection(allowance_error=error)
                with self.assertRaises(GLib.Error) as caught:
                    BrokerClient(connection).get_screen_time_status(1001)
                self.assertIs(caught.exception, error)
                self.assertEqual([call[3] for call in connection.calls], ["GetAllowanceStatus"])

    def test_grant_status_preserves_broker_failure(self):
        error = Gio.DBusError.new_for_dbus_error(
            f"{BUS_NAME}.Error.RecoveryPending", "try again",
        )
        connection = FakeConnection(grant_error=error)
        client = BrokerClient(connection)

        with self.assertRaises(GLib.Error) as caught:
            client.get_screen_time_status(1001)

        self.assertIs(caught.exception, error)
        self.assertEqual([call[3] for call in connection.calls], ["GetAllowanceStatus", "GetGrantStatus"])

    def test_broker_failures_reach_ui_without_fabricating_time_or_logging_pii(self):
        for name in ("AccessDenied", "BackendFailure"):
            with self.subTest(error=name):
                error = Gio.DBusError.new_for_dbus_error(
                    f"{BUS_NAME}.Error.{name}", "private-account-detail",
                )
                connection = FakeConnection(error=error)
                with self.assertLogs(
                        "onpc.parent-client", level="WARNING") as logs:
                    with self.assertRaises(GLib.Error) as caught:
                        BrokerClient(connection).get_time_status(1001)

                self.assertIs(caught.exception, error)
                self.assertEqual(len(connection.calls), 1)
                self.assertTrue(any("time-status stage=broker outcome=failed" in line
                                    for line in logs.output))
                self.assertTrue(any("Broker call failed method=GetTimeStatus" in line
                                    for line in logs.output))
                self.assertTrue(any(f"category={'access-denied' if name == 'AccessDenied' else 'backend-failure'}"
                                    in line for line in logs.output))
                self.assertNotIn("private-account-detail", "\n".join(logs.output))
                self.assertNotIn("1001", "\n".join(logs.output))


if __name__ == "__main__":
    unittest.main()
