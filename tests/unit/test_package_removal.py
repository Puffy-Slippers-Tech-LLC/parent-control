"""Execute maintainer scripts against a temporary filesystem and fake services.

No real account, service, process, or system path is changed by these tests.
"""


import pytest

from tests.support.package_scripts import Machine


@pytest.fixture(params=['ubuntu', 'fedora'])
def machine(tmp_path, request):
    return Machine(tmp_path, request.param)


ubuntu_only = pytest.mark.parametrize('machine', ['ubuntu'], indirect=True)


@pytest.mark.parametrize('fault', ['', 'uid', 'mode', 'link', 'hardlink', 'schema', 'missing-marker'])
def test_configuration_quarantine_record_is_removed_only_with_verified_owned_identity(machine, fault):
    import json
    machine.kiosk()
    record = machine.write('var/lib/oh-no-parent-control/kiosk-configuration-account.json',
        json.dumps({'version': 1, 'uid': 9999 if fault == 'uid' else 1006,
                    'expires': None, 'phase': 'quarantined'}) + '\n')
    record.chmod(0o640 if fault == 'mode' else 0o600)
    foreign = machine.root / 'retained-record'
    if fault == 'link':
        record.rename(foreign)
        record.symlink_to(foreign)
    elif fault == 'hardlink':
        foreign.hardlink_to(record)
    elif fault == 'schema':
        record.write_text('{"foreign": true}\n')
    elif fault == 'missing-marker':
        (record.parent / 'package-created-kiosk-uid').unlink()
    before = record.read_bytes()
    result = machine.run('postrm', 'remove')
    if fault:
        assert result.returncode != 0, result.stderr
        assert record.read_bytes() == before
        assert (machine.root / 'account').exists()
        assert machine.delete_account not in machine.commands
    else:
        assert result.returncode == 0, result.stderr
        assert not record.exists()
        assert not (machine.root / 'account').exists()
        assert not (record.parent / 'package-created-kiosk-uid').exists()


@pytest.mark.parametrize('stop_status', ['0', '1'])
@pytest.mark.parametrize('state', ['inactive', 'failed', 'active', 'activating', 'deactivating'])
def test_unpack_verifies_broker_exit_even_when_stop_job_is_canceled(machine, stop_status, state):
    machine.baseline()
    result = machine.run('preinst', 'upgrade', BROKER_ACTIVE='1',
                         BROKER_STOP_STATUS=stop_status, BROKER_STOP_STATE=state)
    stopped = state in ('inactive', 'failed')
    assert (result.returncode == 0) == stopped, result.stderr
    root = machine.root / 'var/lib/oh-no-parent-control'
    assert (root / 'migration-in-progress').exists()
    assert (root / 'package-activation-pending').exists() == stopped
    stop = machine.commands.index(machine.service_command + ' stop oh-no-parent-control-broker.service')
    assert 'show --property=ActiveState --value oh-no-parent-control-broker.service' in machine.commands[stop:]


def test_upgrade_captures_product_origin_once_before_unpack(machine):
    import json
    machine.baseline()
    product = machine.write('usr/share/oh-no-parent-control/app.json', '{"version":"1.3"}')
    result = machine.run('preinst', 'upgrade')
    assert result.returncode == 0, result.stderr
    previous = machine.root / 'var/lib/oh-no-parent-control/previous-product.json'
    assert json.loads(previous.read_text()) == {"version": "1.3"}
    assert previous.stat().st_mode & 0o777 == 0o600
    product.write_text('{"version":"1.4"}')
    result = machine.run('preinst', 'upgrade')
    assert result.returncode == 0, result.stderr
    assert json.loads(previous.read_text()) == {"version": "1.3"}


def test_fresh_install_has_no_upgrade_origin(machine):
    machine.write('usr/share/oh-no-parent-control/app.json', '{"version":"1.4"}')
    result = machine.run('preinst', 'install')
    assert result.returncode == 0, result.stderr
    assert not (machine.root / 'var/lib/oh-no-parent-control/previous-product.json').exists()
    # The unit does not exist yet; stopping it would print a systemd error.
    assert 'stop oh-no-parent-control-broker.service' not in machine.commands


def test_failed_origin_capture_can_retry_without_preserving_partial_json(machine):
    machine.baseline()
    product = machine.write('usr/share/oh-no-parent-control/app.json', '{"version":"1.3"}')
    state = machine.root / 'var/lib/oh-no-parent-control'
    result = machine.run('preinst', 'upgrade', RELEASE_CAPTURE_FAILURE='1')
    assert result.returncode != 0
    assert not (state / 'previous-product.json').exists()
    assert not list(state.glob('.previous-product.*'))
    result = machine.run('preinst', 'upgrade')
    assert result.returncode == 0, result.stderr
    assert (state / 'previous-product.json').read_bytes() == product.read_bytes()
    assert not list(state.glob('.previous-product.*'))


def test_preinst_refuses_substituted_release_history(machine):
    machine.baseline()
    foreign = machine.write('foreign-release.json', '{"version":"1.3"}')
    path = machine.root / 'var/lib/oh-no-parent-control/previous-product.json'
    path.symlink_to(foreign)
    result = machine.run('preinst', 'upgrade')
    assert result.returncode != 0
    assert path.is_symlink()
    assert foreign.read_text() == '{"version":"1.3"}'


def test_removal_clears_deferred_child_trust_guard(machine):
    guard = machine.write('run/oh-no-parent-control-child-trust-reboot')
    result = machine.run('postrm', 'remove')
    assert result.returncode == 0, result.stderr
    assert not guard.exists()


@pytest.mark.parametrize('changed', [False, True])
@pytest.mark.parametrize('active', [False, True])
def test_removal_restores_only_unchanged_owned_trust_backend(machine, changed, active):
    original = 'trust = debdb\nintegrity = none\n'
    configured = original.replace('debdb', 'debdb,file')
    machine.write('var/lib/oh-no-parent-control/child-trust-backend/before', original)
    machine.write('var/lib/oh-no-parent-control/child-trust-backend/after', configured)
    config = machine.write('etc/fapolicyd/fapolicyd.conf',
                           configured + ('# administrator edit\n' if changed else ''))
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE=str(int(active)))
    if changed:
        assert result.returncode != 0
        assert '# administrator edit' in config.read_text()
        assert (machine.root / 'var/lib/oh-no-parent-control/child-trust-backend').exists()
    else:
        assert result.returncode == 0, result.stderr
        assert config.read_text() == original
        assert not (machine.root / 'var/lib/oh-no-parent-control/child-trust-backend').exists()
        restart = machine.service_command + ' restart fapolicyd.service'
        if active:
            assert machine.commands.index('systemctl daemon-reload') < machine.commands.index(restart)
        else:
            assert restart not in machine.commands


def test_removal_clears_early_denials_before_restoring_policy_baseline(machine):
    early = machine.write('etc/fapolicyd/rules.d/01-oh-no-parent-control-deny.rules',
                          '# Generated by Oh No! Parent Control. Do not edit.\n'
                          'deny_syslog perm=execute uid=1004 : path=/usr/bin/firefox\n')
    machine.baseline(active=True, enabled=True, rules='original policy\n')
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert not early.exists()
    assert (machine.root / 'etc/fapolicyd/compiled.rules').read_text() == 'original policy\n'


def test_child_trust_collision_refuses_before_package_changes(machine):
    trust = machine.write('etc/fapolicyd/trust.d/oh-no-parent-control.trust', 'admin trust\n')
    result = machine.run('preinst', 'install')
    assert result.returncode != 0
    assert trust.read_text() == 'admin trust\n'
    assert not (machine.root / 'var/lib/oh-no-parent-control/migration-in-progress').exists()
    assert 'stop oh-no-parent-control-broker.service' not in machine.commands


@pytest.mark.parametrize(('machine', 'action'), [
    ('ubuntu', 'remove'), ('ubuntu', 'purge'), ('fedora', 'remove'),
], indirect=['machine'])
def test_child_trust_removal_preserves_other_trust_and_refreshes_daemon(machine, action):
    # Purge validates /var even when logs are absent. Model a trusted system
    # ancestor independently of the host umask so this reaches trust removal.
    (machine.root / 'var').chmod(0o755)
    trust = machine.integration('child-extension-trust',
                                'etc/fapolicyd/trust.d/oh-no-parent-control.trust')
    admin = machine.write('etc/fapolicyd/trust.d/administrator.trust', 'keep admin trust\n')
    result = machine.run('postrm', action, SERVICE_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert not trust.exists()
    assert not (machine.root / 'var/lib/oh-no-parent-control/installed-child-extension-trust').exists()
    assert admin.read_text() == 'keep admin trust\n'
    assert 'fapolicyd-cli --update' in machine.commands


@pytest.mark.parametrize('phase', ['prerm', 'postrm'])
def test_changed_child_trust_blocks_removal(machine, phase):
    trust = machine.integration('child-extension-trust',
                                'etc/fapolicyd/trust.d/oh-no-parent-control.trust')
    trust.write_text('admin replacement\n')
    result = machine.run(phase, 'remove')
    assert result.returncode != 0
    assert trust.read_text() == 'admin replacement\n'
    assert (machine.root / 'var/lib/oh-no-parent-control/installed-child-extension-trust').exists()
    assert 'uninstall --remove' not in machine.commands


def test_child_trust_removal_refresh_failure_is_retryable(machine):
    machine.integration('child-extension-trust',
                        'etc/fapolicyd/trust.d/oh-no-parent-control.trust')
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE='1', TRUST_UPDATE_STATUS='7')
    assert result.returncode == 7
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert machine.commands.count('fapolicyd-cli --update') == 2


@ubuntu_only
def test_preinst_registers_dpkg_notice_before_unpack_and_retries_safely(machine):
    notice = machine.root / "etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice"
    assert not notice.exists()
    result = machine.run("preinst", "install")
    assert result.returncode == 0, result.stderr
    content = notice.read_text()
    assert content.startswith("post-invoke=if [ -x ")
    assert "oh-no-parent-control-package-notice --after-dpkg" in content
    assert notice.stat().st_mode & 0o777 == 0o644
    pending = machine.write("run/oh-no-parent-control-package-configuration-complete")
    result = machine.run("preinst", "install")
    assert result.returncode == 0, result.stderr
    assert notice.read_text() == content
    assert not pending.exists()


@pytest.mark.parametrize("action", ["remove", "purge", "abort-install"])
@pytest.mark.parametrize("modified", [False, True])
@ubuntu_only
def test_notice_cleanup_preserves_administrator_replacements(machine, action, modified):
    # Purge checks /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches the notice checks.
    (machine.root / 'var').chmod(0o755)
    assert machine.run("preinst", "install").returncode == 0
    notice = machine.root / "etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice"
    if modified:
        notice.write_text("# administrator replacement\n")
    pending = machine.write("run/oh-no-parent-control-package-configuration-complete")
    result = machine.run("postrm", action)
    assert result.returncode == 0, result.stderr
    assert notice.exists() == modified
    if modified:
        assert notice.read_text() == "# administrator replacement\n"
    assert not pending.exists()


@ubuntu_only
def test_notice_bootstrap_and_cleanup_do_not_follow_substituted_configuration(machine):
    protected = machine.write("administrator-file", "preserved\n")
    notice = machine.root / "etc/dpkg/dpkg.cfg.d/99-oh-no-parent-control-notice"
    notice.parent.mkdir(parents=True)
    notice.symlink_to(protected)
    result = machine.run("preinst", "install")
    assert result.returncode != 0
    assert "refusing substituted package notice configuration" in result.stderr
    result = machine.run("postrm", "abort-install")
    assert result.returncode == 0, result.stderr
    assert notice.is_symlink()
    assert protected.read_text() == "preserved\n"


def test_purge_removes_saved_state_logs_and_empty_policy(machine):
    machine.baseline()
    machine.write("var/lib/oh-no-parent-control/preferences/1001.json", "{}")
    grant = machine.write('var/lib/oh-no-parent-control/grants/1001.json', '{}')
    grant.parent.chmod(0o700)
    machine.write("var/log/oh-no-parent-control/broker/day.log", "redacted fixture")
    # Model trusted system ancestors and the product's 0750 log directories
    # independently of the host umask; purge runs the real directory guards.
    for path, mode in (('var', 0o755), ('var/log', 0o755),
                       ('var/log/oh-no-parent-control', 0o750),
                       ('var/log/oh-no-parent-control/broker', 0o750)):
        (machine.root / path).chmod(mode)
    machine.integration("fapolicyd-fallback", "etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules")
    result = machine.run("postrm", "purge")
    assert result.returncode == 0, result.stderr
    assert not (machine.root / "var/lib/oh-no-parent-control").exists()
    assert not (machine.root / "var/log/oh-no-parent-control").exists()
    assert not (machine.root / "etc/fapolicyd/compiled.rules").exists()
    assert not (machine.root / "etc/fapolicyd/compiled.rules.prev").exists()
    assert machine.service_command + " stop fapolicyd.service" in machine.commands
    assert "systemctl disable fapolicyd.service" in machine.commands
    assert machine.commands.index("systemctl daemon-reload") < machine.commands.index("stop fapolicyd.service")


def test_remove_retains_preferences_until_later_purge(machine):
    from oh_no_parent_control.grant_store import GrantRecord, GrantStore, SavedBalance

    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches saved-state cleanup.
    (machine.root / 'var').chmod(0o755)
    path = machine.write("var/lib/oh-no-parent-control/preferences/1001.json", "{}")
    grants = path.parent.parent / 'grants'
    GrantStore(grants).write(GrantRecord(1001, 'child', saved=SavedBalance(300, 300)))
    grants.chmod(0o1700)
    machine.write('var/lib/oh-no-parent-control/grants/.1001.interrupted-write', '{')
    assert machine.run("postrm", "remove").returncode == 0
    assert path.read_text() == '{}'
    assert not grants.exists()
    assert not (grants.parent / 'grants.removed').exists()
    assert machine.run("postrm", "purge").returncode == 0
    assert not path.exists()
    assert machine.run("postrm", "purge").returncode == 0


@pytest.mark.parametrize('with_grant_store', [True, False], ids=['with-grants', 'snapshot-only'])
def test_remove_retries_interrupted_grant_retirement(machine, with_grant_store):
    snapshot = machine.write('var/lib/oh-no-parent-control/uninstall-enforcement.json', 'rollback\n')
    grant = snapshot.parent / 'grants' / '1001.json'
    retired = snapshot.parent / 'grants.removed'
    if with_grant_store:
        grant.parent.mkdir(mode=0o700)
        grant.write_text('saved grant\n')
        machine.write('test-bin/mv', '''#!/bin/sh
if [ "${REFUSE_GRANT_RENAME:-0}" = 1 ]; then
    test "$1" = -T || exit 99
    exit 8
fi
exec /usr/bin/mv "$@"
''').chmod(0o755)
        result = machine.run('postrm', 'remove', REFUSE_GRANT_RENAME='1')
        assert result.returncode == 8, result.stderr
        assert grant.read_text() == 'saved grant\n'
        assert snapshot.read_text() == 'rollback\n' and not retired.exists()
    machine.write('test-bin/sync', '''#!/bin/sh
if [ "${FAIL_GRANT_SYNC:-0}" = 1 ] && [ "$1" = "$AUDIT_ROOT/var/lib/oh-no-parent-control" ]; then
    exit 7
fi
exec /usr/bin/sync "$@"
''').chmod(0o755)

    result = machine.run('postrm', 'remove', FAIL_GRANT_SYNC='1')
    assert result.returncode == 7, result.stderr
    assert not grant.parent.exists()
    if with_grant_store:
        assert (retired / grant.name).read_text() == 'saved grant\n'
        assert snapshot.read_text() == 'rollback\n'
    else:
        assert not snapshot.exists()

    result = machine.run('postrm', 'remove')
    assert result.returncode == 0, result.stderr
    assert not grant.parent.exists() and not retired.exists() and not snapshot.exists()


@pytest.mark.parametrize(('machine', 'action'), [
    ('ubuntu', 'remove'), ('ubuntu', 'purge'), ('ubuntu', 'abort-install'),
    ('fedora', 'remove'), ('fedora', 'purge'),
], indirect=['machine'])
def test_removal_preserves_unsettled_probe_generations(machine, action):
    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches probe preservation.
    (machine.root / 'var').chmod(0o755)
    witness = machine.write("run/oh-no-parent-control/probes/" + "1" * 32 + "/witness",
                            "retained generation")
    witness.chmod(0o500)
    before = witness.stat()
    result = machine.run("postrm", action)
    assert result.returncode == 0, result.stderr
    assert witness.read_text() == "retained generation"
    after = witness.stat()
    assert (after.st_dev, after.st_ino, after.st_mode) == (
        before.st_dev, before.st_ino, before.st_mode)
    assert "systemctl clean" not in machine.commands


@pytest.mark.parametrize('fault', ['', 'failed', 'skipped', 'inactive'])
def test_restores_preexisting_compiled_policy_and_service(machine, fault):
    machine.baseline(active=True, enabled=True, rules="administrator policy\n")
    result = machine.run("postrm", "remove", SERVICE_ACTIVE='1',
                         POLICY_RESTART_STATUS='7' if fault == 'failed' else '0',
                         POLICY_RESTART_SKIPPED='1' if fault == 'skipped' else '0',
                         POLICY_RESTART_ACTIVE='0' if fault == 'inactive' else '1')
    assert (result.returncode == 0) == (not fault), result.stderr
    assert (machine.root / "etc/fapolicyd/compiled.rules").read_text() == "administrator policy\n"
    restart = machine.service_command + ' restart fapolicyd.service'
    assert restart in machine.commands
    assert machine.commands.index('systemctl daemon-reload') < machine.commands.index(restart)
    assert (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install/complete').exists() == bool(fault)
    assert ('execution-policy cleanup outcome=accepted' in result.stderr) == (not fault)
    assert "stop fapolicyd" not in machine.commands
    assert "disable fapolicyd" not in machine.commands


@pytest.mark.parametrize('restart_failure', [False, True])
def test_preserves_other_rule_sources_added_after_install(machine, restart_failure):
    machine.baseline()
    machine.write("etc/fapolicyd/rules.d/10-admin.rules", "administrator policy\n")
    result = machine.run("postrm", "remove", SERVICE_ACTIVE='1',
                         POLICY_RESTART_STATUS='7' if restart_failure else '0')
    baseline = machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install'
    if restart_failure:
        assert result.returncode == 7
        assert (baseline / 'complete').exists()
        assert (baseline / 'restart-required').is_dir()
        assert 'execution-policy cleanup outcome=accepted' not in result.stderr
        # Restart failure stopped the old daemon. Retry must still restore
        # administrator enforcement before retiring its recovery record.
        result = machine.run('postrm', 'remove', SERVICE_ACTIVE='0')
    assert result.returncode == 0, result.stderr
    assert not baseline.exists()
    assert (machine.root / "etc/fapolicyd/compiled.rules").read_text() == "administrator policy\n"
    assert machine.commands.count(machine.service_command + ' restart fapolicyd.service') == (
        2 if restart_failure else 1)
    assert "stop fapolicyd" not in machine.commands
    assert "disable fapolicyd" not in machine.commands


def test_kiosk_home_is_removed_even_when_deluser_leaves_it(machine):
    machine.kiosk()
    result = machine.run("postrm", "remove")
    assert result.returncode == 0, result.stderr
    assert not (machine.root / "home/oh-no-parent-control").exists()
    assert not (machine.root / "account").exists()
    assert ".slice" not in machine.commands
    assert machine.commands.index("UncacheUser") < machine.commands.index(machine.delete_account)


def test_kiosk_removal_retry_without_passwd_entry(machine):
    machine.kiosk()
    (machine.root / "account").unlink()
    result = machine.run("postrm", "remove")
    assert result.returncode == 0, result.stderr
    assert not (machine.root / "home/oh-no-parent-control").exists()


@pytest.mark.parametrize("script", ["prerm", "postrm"])
def test_active_kiosk_refuses_removal_without_signalling_processes(machine, script):
    machine.kiosk()
    result = machine.run(script, "remove", KIOSK_ACTIVE="1")
    assert result.returncode != 0
    assert "sign out of the kiosk session before removal" in result.stderr
    assert (machine.root / "account").exists()
    assert machine.delete_account not in machine.commands
    assert "terminate" not in machine.commands


@pytest.mark.parametrize(('machine', 'action'), [
    ('ubuntu', 'purge'), ('fedora', 'remove'),
], indirect=['machine'])
def test_reassigned_uid_preserves_home_and_marker(machine, action):
    machine.kiosk()
    (machine.root / "account").unlink()
    result = machine.run("postrm", action, UID_REASSIGNED="1")
    assert result.returncode != 0
    assert (machine.root / "home/oh-no-parent-control/.cache/residue").exists()
    assert (machine.root / "var/lib/oh-no-parent-control/package-created-kiosk-uid").exists()


def test_changed_home_owner_is_preserved(machine):
    machine.kiosk()
    result = machine.run("postrm", "remove", HOME_UID="2000")
    assert result.returncode != 0
    assert (machine.root / "account").exists()


def test_purge_does_not_follow_saved_state_symlink(machine):
    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches saved-state cleanup.
    (machine.root / 'var').chmod(0o755)
    outside = machine.write("unrelated/keep", "keep")
    (machine.root / "var/lib/oh-no-parent-control/linked").symlink_to(outside.parent)
    assert machine.run("postrm", "purge").returncode == 0
    assert outside.read_text() == "keep"


def test_purge_refuses_substituted_log_directory(machine):
    outside = machine.write("unrelated/keep", "keep")
    (machine.root / "var/log").mkdir()
    (machine.root / "var/log/oh-no-parent-control").symlink_to(outside.parent)
    result = machine.run("postrm", "purge")
    assert result.returncode != 0
    assert outside.read_text() == "keep"


def test_removal_clears_only_its_mask_and_failed_unit(machine):
    machine.write("var/lib/oh-no-parent-control/uninstall-broker-mask")
    mask = machine.root / "run/systemd/system/oh-no-parent-control-broker.service"
    mask.symlink_to("/dev/null")
    result = machine.run("postrm", "remove", BROKER_FAILED="1")
    assert result.returncode == 0, result.stderr
    assert not mask.is_symlink()
    assert "reset-failed oh-no-parent-control-broker.service" in machine.commands


def test_administrator_mask_is_preserved(machine):
    mask = machine.root / "run/systemd/system/oh-no-parent-control-broker.service"
    mask.symlink_to("/dev/null")
    result = machine.run("postrm", "remove")
    assert result.returncode == 0, result.stderr
    assert mask.is_symlink()


def test_prerm_masks_before_stopping_and_clearing_enforcement(machine):
    machine.write('usr/lib/systemd/system/oh-no-parent-control-plasma-expiry.service')
    result = machine.run("prerm", "remove")
    assert result.returncode == 0, result.stderr
    commands = machine.commands
    stop = machine.service_command + " stop oh-no-parent-control-broker.service"
    assert commands.index("systemctl mask") < commands.index(stop)
    pam = f"distro-pam --distribution {machine.distribution} "
    assert commands.index(pam + "verify-desktop-removal") < commands.index("session-gate-sync --remove")
    expiry = commands.index("systemctl stop oh-no-parent-control-plasma-expiry.service")
    assert commands.index(stop) < expiry < commands.index("uninstall --remove")
    assert commands.index("prepare-remove") < commands.index(pam + "remove-desktop") < commands.index(pam + "remove\n")
    assert (machine.root / "var/lib/oh-no-parent-control/uninstall-broker-mask").exists()


def test_failed_remove_keeps_guard_until_verified_rollback(machine):
    grant = machine.write('var/lib/oh-no-parent-control/grants/1001.json', 'saved grant\n')
    grant.parent.chmod(0o700)
    result = machine.run("prerm", "remove", UNINSTALL_FAILURE="1")
    assert result.returncode != 0
    mask = machine.root / "run/systemd/system/oh-no-parent-control-broker.service"
    assert mask.is_symlink()
    result = machine.run("postinst", "abort-remove", UNINSTALL_FAILURE="1")
    assert result.returncode != 0
    assert mask.is_symlink()
    assert grant.read_text() == 'saved grant\n'
    result = machine.run("postinst", "abort-remove")
    assert result.returncode == 0, result.stderr
    assert not mask.is_symlink()
    assert grant.read_text() == 'saved grant\n'
    assert machine.commands.index("uninstall --restore") < machine.commands.index("systemctl unmask")
    commands = [line.rstrip() for line in machine.commands.splitlines()]
    pam = f"distro-pam --distribution {machine.distribution} "
    sync = commands.index("session-gate-sync")
    activate = commands.index(pam + "activate-desktop")
    verify = commands.index(pam + "verify")
    assert commands.index(pam + "restore") < sync < activate < verify
    assert verify < commands.index(f"kiosk-lifecycle --distribution {machine.distribution} rollback")


def test_runtime_override_refuses_removal(machine):
    machine.write("run/systemd/system/oh-no-parent-control-broker.service", "admin override")
    result = machine.run("prerm", "remove")
    assert result.returncode != 0
    assert "runtime unit override" in result.stderr
    assert "uninstall --remove" not in machine.commands


def test_first_install_captures_original_policy_once(machine):
    machine.write("etc/fapolicyd/compiled.rules", "original policy")
    machine.write("etc/fapolicyd/compiled.rules.prev", "original backup")
    result = machine.run("preinst", "install", SERVICE_ACTIVE="1", SERVICE_ENABLED="1")
    assert result.returncode == 0, result.stderr
    baseline = machine.root / "var/lib/oh-no-parent-control/fapolicyd-before-install"
    assert (baseline / "compiled.rules").read_text() == "original policy"
    assert (baseline / "compiled.rules.prev").read_text() == "original backup"
    assert (baseline / "active").exists()
    assert (baseline / "enabled").exists()
    machine.write("etc/fapolicyd/compiled.rules", "product policy")
    result = machine.run("preinst", "upgrade")
    assert result.returncode == 0, result.stderr
    assert (baseline / "compiled.rules").read_text() == "original policy"


def test_failed_trust_refresh_keeps_baseline_for_retry(machine):
    machine.baseline(active=True, enabled=True, rules="original policy")
    cli = machine.root / 'usr/sbin/fapolicyd-cli'
    original = cli.read_bytes()
    cli.write_text("#!/bin/sh\nexit 1\n")
    result = machine.run("postrm", "remove", SERVICE_ACTIVE='1')
    assert result.returncode != 0
    assert (machine.root / "var/lib/oh-no-parent-control/fapolicyd-before-install/complete").exists()
    cli.write_bytes(original)
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert not (machine.root / 'var/lib/oh-no-parent-control/fapolicyd-before-install').exists()


def test_purge_refuses_nested_bind_mount_before_deleting_any_content(machine):
    path = machine.write("var/lib/oh-no-parent-control/preferences/1001.json", "{}")
    result = machine.run("postrm", "purge", MOUNTED_PATH=str(path.parent))
    assert result.returncode != 0
    assert "mounted directory" in result.stderr
    assert path.read_text() == "{}"


def test_upgrade_never_claims_product_policy_as_original_baseline(machine):
    machine.write("etc/fapolicyd/compiled.rules", "installed product policy")
    result = machine.run("preinst", "upgrade")
    assert result.returncode != 0
    assert "baseline is missing" in result.stderr
    assert not (machine.root / "var/lib/oh-no-parent-control/fapolicyd-before-install").exists()


@pytest.mark.parametrize("notifier", ["missing", "success", "defer", "fail"])
@ubuntu_only
def test_removal_requests_reboot_without_losing_or_duplicating_requests(machine, notifier):
    if notifier != "missing":
        code = "exit 1" if notifier == "fail" else "exit 0"
        if notifier == "success":
            code = 'printf "%s\\n" "$DPKG_MAINTSCRIPT_PACKAGE" >> "$AUDIT_ROOT/run/reboot-required.pkgs"'
        machine.write("usr/share/update-notifier/notify-reboot-required", "#!/bin/sh\n" + code + "\n").chmod(0o755)
    packages = machine.write("run/reboot-required.pkgs", "linux-base\n")
    for _ in range(2):
        result = machine.run("postrm", "remove")
        assert result.returncode == 0, result.stderr
        assert "REBOOT REQUIRED" not in result.stderr
        assert packages.read_text().splitlines() == ["linux-base", "oh-no-parent-control"]
    assert (machine.root / "run/reboot-required").is_file()
    assert "reboot" not in machine.commands


def test_later_purge_does_not_request_another_reboot(machine):
    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches the reboot checks.
    (machine.root / 'var').chmod(0o755)
    result = machine.run("postrm", "purge")
    assert result.returncode == 0, result.stderr
    assert not (machine.root / "run/reboot-required").exists()
    assert not (machine.root / "run/oh-no-parent-control-reboot-required").exists()


def test_remove_records_reboot_until_boot_and_purge_preserves_request(machine):
    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches the reboot checks.
    (machine.root / 'var').chmod(0o755)
    marker = machine.root / ('run/oh-no-parent-control-reboot-required'
                              if machine.distribution == 'fedora' else 'run/reboot-required')
    other = machine.write('run/reboot-required.pkgs', 'linux-base\n')
    for _ in range(2):
        result = machine.run('postrm', 'remove')
        assert result.returncode == 0, result.stderr
        assert marker.is_file()
    if machine.distribution == 'fedora':
        assert marker.read_text() == 'reboot\n'
        assert other.read_text() == 'linux-base\n'
    else:
        assert other.read_text().splitlines() == ['linux-base', 'oh-no-parent-control']
    result = machine.run('postrm', 'purge')
    assert result.returncode == 0, result.stderr
    assert marker.is_file()
    assert 'reboot' not in machine.commands


def test_owned_integrations_removed_but_later_admin_hook_survives_purge(machine):
    # Purge validates /var even without logs. Model a trusted system ancestor
    # independently of the host umask so this reaches hook preservation.
    (machine.root / 'var').chmod(0o755)
    hook = machine.integration("gdm-presession", machine.gdm_hook)
    fallback = machine.integration("fapolicyd-fallback", "etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules")
    result = machine.run("postrm", "remove")
    assert result.returncode == 0, result.stderr
    assert not hook.exists()
    assert not fallback.exists()
    hook.write_text("administrator's new hook\n")
    result = machine.run("postrm", "purge")
    assert result.returncode == 0, result.stderr
    assert hook.read_text() == "administrator's new hook\n"


@pytest.mark.parametrize("script", ["prerm", "postrm"])
@pytest.mark.parametrize("changed", ["contents", "symlink"])
def test_changed_shared_hook_refuses_removal(machine, script, changed):
    hook = machine.integration("gdm-presession", machine.gdm_hook)
    if changed == "symlink":
        hook.unlink()
        hook.symlink_to(machine.write("unrelated", "keep"))
    else:
        hook.write_text("administrator hook")
    result = machine.run(script, "remove")
    assert result.returncode != 0
    assert hook.exists()
    assert "uninstall --remove" not in machine.commands


@pytest.mark.parametrize("collision", ["account", "fallback"])
def test_install_rejects_unowned_resources_before_mutating_state(machine, collision):
    if collision == "hook":
        path = machine.write(machine.gdm_hook, "admin hook")
    elif collision == "fallback":
        path = machine.write("etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules", "admin rule")
    else:
        path = machine.write("account", "admin account")
    original = path.read_text()
    result = machine.run("preinst", "install")
    assert result.returncode != 0
    assert path.read_text() == original
    assert not (machine.root / "var/lib/oh-no-parent-control/migration-in-progress").exists()
    assert not machine.commands


def test_mounted_kiosk_home_is_rejected_before_account_deletion(machine):
    machine.kiosk()
    result = machine.run("postrm", "remove", MOUNTED_PATH=str(machine.root / "home/oh-no-parent-control/.cache"))
    assert result.returncode != 0
    assert (machine.root / "account").exists()
    assert "UncacheUser" not in machine.commands
    assert machine.delete_account not in machine.commands


@pytest.mark.parametrize("choice,option", [("enabled", "--enable"), ("disabled", "--disable")])
@ubuntu_only
def test_removal_restores_only_original_dependency_pam_choice(machine, choice, option):
    machine.write("var/lib/oh-no-parent-control/malcontent-pam-before-install", choice + "\n")
    result = machine.run("prerm", "remove")
    assert result.returncode == 0, result.stderr
    assert f"{option} malcontent" in machine.commands


@ubuntu_only
def test_local_pam_reference_prevents_removing_its_module(machine):
    path = machine.write("etc/pam.d/common-auth", "auth required pam_oh_no_parent_control.so\n")
    result = machine.run("prerm", "remove")
    assert result.returncode != 0
    assert "PAM references remain" in result.stderr
    assert "pam_oh_no_parent_control.so" in path.read_text()


@ubuntu_only
def test_pam_comments_and_inactive_backups_do_not_block_removal(machine):
    machine.write("etc/pam.d/common-auth", "  # auth required pam_oh_no_parent_control.so\n")
    backup = machine.write("etc/pam.d/common-auth.pam-old", "auth required pam_oh_no_parent_control.so\n")
    result = machine.run("prerm", "remove")
    assert result.returncode == 0, result.stderr
    assert backup.exists()


def test_policy_restore_does_not_follow_compiled_policy_symlink(machine):
    machine.baseline(rules="original policy")
    outside = machine.write("unrelated", "keep")
    target = machine.root / "etc/fapolicyd/compiled.rules"
    target.unlink()
    target.symlink_to(outside)
    result = machine.run("postrm", "remove")
    assert result.returncode != 0
    assert outside.read_text() == "keep"


def test_retry_discards_incomplete_baseline_flags(machine):
    machine.write("var/lib/oh-no-parent-control/fapolicyd-before-install.pending/active")
    machine.write("var/lib/oh-no-parent-control/fapolicyd-before-install.pending/compiled.rules", "stale")
    result = machine.run("preinst", "install")
    assert result.returncode == 0, result.stderr
    baseline = machine.root / "var/lib/oh-no-parent-control/fapolicyd-before-install"
    assert not (baseline / "active").exists()
    assert not (baseline / "compiled.rules").exists()


def test_remove_cleans_transient_state_but_preserves_customer_data(machine):
    machine.write("var/lib/oh-no-parent-control/data-migration.lock")
    machine.write("var/lib/oh-no-parent-control/fapolicyd-before-install.pending/active")
    machine.write("var/lib/oh-no-parent-control/malcontent-pam-before-install", "disabled\n")
    prefs = machine.write("var/lib/oh-no-parent-control/preferences/1001.json", "{}")
    log = machine.write("var/log/oh-no-parent-control/broker/day.log", "fixture")
    result = machine.run("postrm", "remove")
    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in (machine.root / "var/lib/oh-no-parent-control").iterdir()) == ["preferences"]
    assert prefs.exists() and log.exists()


def test_owned_integrations_are_removed_and_later_administrator_hook_is_preserved(machine):
    hook = machine.integration('gdm-presession', machine.gdm_hook)
    fallback = machine.integration('fapolicyd-fallback',
                                   'etc/fapolicyd/rules.d/99-oh-no-parent-control-allow.rules')
    result = machine.run('postrm', 'remove')
    assert result.returncode == 0, result.stderr
    assert not hook.exists() and not fallback.exists()
    hook.write_text('new administrator hook\n')
    result = machine.run('postrm', 'remove')
    assert result.returncode == 0, result.stderr
    assert hook.read_text() == 'new administrator hook\n'


def test_removal_undoes_only_package_service_activation(machine):
    machine.baseline()
    result = machine.run('postrm', 'remove', SERVICE_ACTIVE='1')
    assert result.returncode == 0, result.stderr
    assert not (machine.root / 'etc/fapolicyd/compiled.rules').exists()
    assert not (machine.root / 'etc/fapolicyd/compiled.rules.prev').exists()
    stop = machine.service_command + ' stop fapolicyd.service'
    assert stop in machine.commands
    assert 'systemctl disable fapolicyd.service' in machine.commands
    assert machine.commands.index('systemctl daemon-reload') < machine.commands.index(stop)
    assert not any('gdm.service' in line or 'gdm3.service' in line
                   for line in machine.commands.splitlines())


@ubuntu_only
def test_aborted_first_unpack_cleans_only_attempt_bookkeeping(machine):
    prefs = machine.write("var/lib/oh-no-parent-control/preferences/1001.json", "{}")
    policy = machine.write("etc/fapolicyd/compiled.rules", "original policy")
    assert machine.run("preinst", "install").returncode == 0
    result = machine.run("postrm", "abort-install")
    assert result.returncode == 0, result.stderr
    assert policy.read_text() == "original policy"
    assert prefs.read_text() == "{}"
    assert sorted(p.name for p in (machine.root / "var/lib/oh-no-parent-control").iterdir()) == ["preferences"]
    assert "disable fapolicyd" not in machine.commands
