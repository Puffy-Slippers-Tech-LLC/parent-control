import configparser
import shlex
import subprocess
import unittest


from tests.support.paths import ROOT
BROKER_UNIT = ROOT / "data/systemd/oh-no-parent-control-broker.service"
FAPOLICYD_DROP_IN = (
    ROOT / "data/systemd/fapolicyd.service.d/oh-no-parent-control-readiness.conf"
)
DISPLAY_MANAGER_DROP_IN = (
    ROOT / "data/systemd/display-manager.service.d/oh-no-parent-control.conf"
)
FAPOLICYD_FALLBACK = ROOT / "data/fapolicyd/99-oh-no-parent-control-allow.rules"


def test_fapolicyd_recovers_exit_code_failures_with_a_bounded_start_budget():
    unit = configparser.ConfigParser(interpolation=None)
    unit.read(ROOT / 'data/systemd/fapolicyd.service.d/oh-no-parent-control-recovery.conf')
    assert dict(unit['Unit']) == {'startlimitintervalsec': '300s', 'startlimitburst': '5'}
    assert dict(unit['Service']) == {'restart': 'on-failure', 'restartsec': '5s'}
    # The same policy works with Ubuntu's startup checks and Fedora's separate
    # readiness unit, without adding a process to its SELinux runtime setup.
    assert set(unit.sections()) == {'Unit', 'Service'}


def test_wellbeing_recovery_is_unprivileged_restartable_and_available_without_extension():
    unit = configparser.ConfigParser(interpolation=None)
    unit.read(ROOT / 'data/systemd/user/oh-no-parent-control-wellbeing.service')
    service = unit['Service']
    assert service['Type'] == 'dbus'
    assert service['BusName'] == 'com.puffyslippers.OhNoParentControl.Wellbeing'
    assert service['Restart'] == 'on-failure'
    assert service['NoNewPrivileges'] == 'yes'
    assert 'User' not in service
    assert 'broker' not in service['ExecStart']
    assert unit['Install']['WantedBy'] == 'default.target'
    activation = configparser.ConfigParser(interpolation=None)
    activation.read(ROOT / 'data/dbus-1/services/com.puffyslippers.OhNoParentControl.Wellbeing.service')
    assert activation['D-BUS Service']['Name'] == service['BusName']
    assert activation['D-BUS Service']['Exec'] == service['ExecStart']
    assert activation['D-BUS Service']['SystemdService'] == 'oh-no-parent-control-wellbeing.service'
    makefile = (ROOT / 'Makefile').read_text()
    assert 'default.target.wants/oh-no-parent-control-wellbeing.service' in makefile


def test_kiosk_notification_script_loads_without_a_package_context(tmp_path):
    unit = configparser.ConfigParser(interpolation=None)
    unit.read(ROOT / 'data/systemd/user/oh-no-parent-control-notifications.service')
    command = shlex.split(unit['Service']['ExecStart'])
    assert command == [
        '/usr/bin/python3', '-I', '/usr/bin/gnome-service-client',
        '--tag=gnome-kiosk-notification', '--', '/usr/bin/python3', '-I',
        '/usr/lib/oh-no-parent-control/kiosk/oh_no_parent_control_kiosk/notifications.py',
    ]
    interpreter = '/usr/bin/python3'
    script = ROOT / 'kiosk/oh_no_parent_control_kiosk/notifications.py'
    # Match direct-file execution's empty package context without opening a
    # window or bus. Disable Apport in this owned child so a regression cannot
    # generate a host crash report. Real imports catch launch-only failures
    # which the preview's package import does not exercise.
    # Use a GType-safe module name; runpy's default '<run_path>' is invalid.
    result = subprocess.run(
        [interpreter, '-I', '-B', '-c',
         'import runpy, sys; sys.excepthook = sys.__excepthook__; '
         'runpy.run_path(sys.argv[1], run_name="onpc_kiosk_notifications_startup")', str(script)],
        cwd=tmp_path,
        env={'PATH': '/usr/bin:/bin', 'HOME': str(tmp_path),
             'XDG_CACHE_HOME': str(tmp_path / 'cache'), 'LC_ALL': 'C.UTF-8'},
        capture_output=True, text=True, timeout=30, check=False,
    )
    assert result.returncode == 0, result.stderr


def test_kiosk_excludes_systemd_crash_notifier_with_stop_ordering():
    source = (ROOT / 'data/systemd/user/gnome-session@oh-no-parent-control.target.d/session.conf').read_text()
    settings = {}
    for line in source.splitlines():
        key, separator, value = line.partition('=')
        if separator:
            settings.setdefault(key, set()).update(value.split())
    notifier = {'update-notifier-crash.path', 'update-notifier-crash.service'}
    assert notifier <= settings['Conflicts']
    assert notifier <= settings['After']
    # Suppression must leave the request form and its notification provider
    # in the kiosk transaction, rather than disabling notifications globally.
    assert 'oh-no-parent-control-app.service' in settings['Requires']
    assert 'oh-no-parent-control-notifications.service' in settings['Wants']


class BrokerServiceUnitTests(unittest.TestCase):
    def test_kiosk_agent_locale_is_limited_to_its_own_service(self):
        agent = (ROOT / 'data/systemd/user/oh-no-parent-control-polkit-agent.service').read_text()
        self.assertIn('EnvironmentFile=-%t/oh-no-parent-control/polkit-agent.env', agent)
    def test_offline_session_bus_can_monitor_selinux_without_internet_sockets(self):
        unit = configparser.ConfigParser(strict=False, interpolation=None)
        unit.read(BROKER_UNIT, encoding="utf-8")
        service = unit["Service"]
        self.assertEqual(
            set(service["RestrictAddressFamilies"].split()),
            {"AF_UNIX", "AF_NETLINK"},
        )
        for key, value in {
            "NoNewPrivileges": "yes", "PrivateDevices": "yes",
            "PrivateTmp": "yes", "ProtectSystem": "strict",
            "ProtectKernelTunables": "yes", "ProtectKernelModules": "yes",
            "ProtectControlGroups": "yes", "RestrictNamespaces": "yes",
            "LockPersonality": "yes", "MemoryDenyWriteExecute": "yes",
            "SystemCallArchitectures": "native",
        }.items():
            with self.subTest(key=key):
                self.assertEqual(service[key], value)

    def test_child_identity_capabilities_survive_broker_exec(self):
        settings = {}
        for raw_line in BROKER_UNIT.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith(("#", "[")) and "=" in line:
                key, value = line.split("=", 1)
                settings[key] = value.split()

        bounded = set(settings["CapabilityBoundingSet"])
        ambient = set(settings["AmbientCapabilities"])

        self.assertEqual(ambient, {"CAP_SETGID", "CAP_SETUID"})
        self.assertTrue(ambient <= bounded)
        self.assertTrue(
            {
                "CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_KILL",
                "CAP_SYS_PTRACE",
            } <= bounded
        )
        self.assertNotIn("CAP_SYS_PTRACE", ambient)

    def test_broker_starts_with_and_can_reload_execution_policy(self):
        source = BROKER_UNIT.read_text(encoding="utf-8")

        self.assertIn("Wants=fapolicyd.service", source)
        self.assertNotIn("Requires=fapolicyd.service", source)
        self.assertIn("After=fapolicyd.service", source)
        self.assertIn("ReadWritePaths=/etc/fapolicyd", source)
        self.assertIn("ReadWritePaths=-/var/lib/fapolicyd/lock.mdb", source)
        self.assertNotIn("ReadWritePaths=/var/lib/fapolicyd\n", source)

    def test_broker_stops_before_its_system_services(self):
        # AccountsService asks polkit before returning child parental-control
        # properties, so an orderly system stop must keep all three available.
        for path in (BROKER_UNIT, ROOT / "data/systemd/oh-no-parent-control-plasma-expiry.service"):
            unit = configparser.ConfigParser(strict=False, interpolation=None)
            unit.read(path, encoding="utf-8")
            with self.subTest(unit=path.name):
                self.assertLessEqual({"accounts-daemon.service", "polkit.service", "systemd-logind.service"},
                                     set(unit["Unit"]["After"].split()))

    def test_display_manager_waits_for_real_execution_enforcement(self):
        fapolicyd = FAPOLICYD_DROP_IN.read_text(encoding="utf-8")
        display_manager = DISPLAY_MANAGER_DROP_IN.read_text(encoding="utf-8")
        fallback = FAPOLICYD_FALLBACK.read_text(encoding="utf-8")

        self.assertIn(
            "ExecStartPost=/usr/libexec/oh-no-parent-control-execution-policy-ready",
            fapolicyd,
        )
        self.assertIn("Requires=fapolicyd.service", display_manager)
        self.assertIn("After=fapolicyd.service", display_manager)
        canary = (
            "deny perm=execute uid=0 : "
            "path=/usr/libexec/oh-no-parent-control-execution-policy-probe"
        )
        self.assertIn(canary, fallback)
        self.assertLess(
            fallback.index(canary), fallback.index("allow perm=any all : all")
        )

    def test_boot_checks_child_trust_before_admitting_graphical_logins(self):
        source = FAPOLICYD_DROP_IN.read_text()
        checks = [line.partition('=')[2] for line in source.splitlines()
                  if line.startswith('ExecStartPost=')]
        self.assertEqual(checks, [
            '/usr/libexec/oh-no-parent-control-execution-policy-ready',
            '/usr/libexec/oh-no-parent-control-package-activation wait-child-trust',
        ])
        self.assertIn('TimeoutStartSec=180', source)
        # Trust gates policy in the launcher/service, while diagnostics must
        # remain activatable to explain the pending reboot to support.
        self.assertNotIn('ConditionPathExists=!/run/oh-no-parent-control-child-trust-reboot',
                         BROKER_UNIT.read_text())
        self.assertIn('ConditionPathExists=!/var/lib/oh-no-parent-control/migration-in-progress',
                      BROKER_UNIT.read_text())

    def test_broker_start_budget_allows_the_child_trust_deadline(self):
        unit = configparser.ConfigParser(strict=False, interpolation=None)
        unit.read(BROKER_UNIT, encoding='utf-8')
        # The launcher can spend 125 seconds awaiting the helper before it
        # constructs the broker and acquires its D-Bus name.
        self.assertGreater(int(unit['Service']['TimeoutStartSec']), 125)


if __name__ == "__main__":
    unittest.main()
