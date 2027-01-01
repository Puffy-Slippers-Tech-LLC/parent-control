"""Fixed setup controller: baseline, tagged apps, current app snapshot, then off baseline.

The authenticated setup caller builds packages without privilege in a separate
process. Its host activity/retention session stays alive until consumption ends.
All VM stages execute in this process beneath one exclusive controller lease.
"""
from contextlib import contextmanager
import argparse
import json
import os
from pathlib import Path
import pwd
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests/integration'))

import vm_config
from watch_activity import operation

APPS_STAGE = '/var/lib/onpc-installapps'
APPS_UNIT = '/etc/systemd/system/onpc-installapps.service'
APPS_LINK = '/etc/systemd/system/multi-user.target.wants/onpc-installapps.service'
APPS_SERVICE = '''[Unit]
Description=Install the ONPC test VM apps
Wants=network-online.target
After=network-online.target
Before=display-manager.service apt-daily.service apt-daily-upgrade.service
SuccessAction=poweroff
FailureAction=poweroff

[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I {stage}/vm_apps.py {arguments}
TimeoutStartSec=7200
StandardOutput=append:{stage}/install.log
StandardError=append:{stage}/install.log
'''


def build_worker(package_format, result_fd):
    """Private unprivileged worker; the pipe carries one allocated path only."""
    import test_activity
    import test_launcher
    import test_retention
    from regression_process import Control
    from prepare_appsnapshot import build_artifacts
    if os.geteuid() == 0:
        raise ValueError('build:unprivileged-caller-required')
    # The public preparation owner already holds checkout-local activity and
    # the host-wide reservation. Reacquiring its lock here would deadlock the
    # parent waiting for this package while retaining the VM controller lease.
    store = test_retention.Store(test_activity.retention_path(ROOT))
    with store.execution_session(), Control().installed() as control:
        environment = test_launcher.environment(ROOT)
        if package_format == 'fixtures':
            path = test_retention.allocate(tempfile.mkdtemp, prefix='onpc-baseline-fixtures-')
            status = control.run(['/usr/bin/python3', '-I', '-S', '-B',
                                  str(ROOT / 'tests/fixtures/build_test_applications.py'),
                                  '--output', path], cwd=ROOT, env=environment)
        else:
            path, status = build_artifacts(ROOT, package_format, control, environment, label='prepare-vm')
        if status:
            return status
        with os.fdopen(result_fd, 'w') as result:
            result.write(path + '\n')
        # Keep ownership/retention through privileged snapshot consumption.
        sys.stdin.buffer.read(1)
    return 0


@contextmanager
def built_artifacts(package_format, caller):
    import prepare_baseline as baseline
    import test_source
    from test_storage import scratch_descriptors
    reader, writer = os.pipe()
    process = None
    try:
        environment = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8',
                       'HOME': caller.pw_dir, 'PYTHONDONTWRITEBYTECODE': '1',
                       vm_config.VARIABLE: vm_config.selected().name}
        environment.update(test_source.environment())
        process = subprocess.Popen(['/usr/bin/python3', '-IB', str(Path(__file__).resolve()),
            '--build-package-format', package_format, '--result-fd', str(writer)],
            cwd=ROOT, env=environment, stdin=subprocess.PIPE, pass_fds=(writer, *scratch_descriptors()),
            user=caller.pw_uid, group=caller.pw_gid,
            extra_groups=os.getgrouplist(caller.pw_name, caller.pw_gid))
        os.close(writer)
        writer = None
        with os.fdopen(reader) as result:
            reader = None
            path = result.readline(8192).rstrip('\n')
        baseline.require(path and len(path) < 8191, 'build:artifacts-unavailable')
        sys.path.insert(0, str(ROOT / 'tests/e2e'))
        from runner import validate_artifact_path
        validate_artifact_path(Path(path))
        yield Path(path)
    finally:
        if reader is not None:
            os.close(reader)
        if writer is not None:
            os.close(writer)
        if process is not None:
            process.stdin.close()
            status = process.wait()
            baseline.require(status == 0, 'build:failed')


def verified_capture(baseline, source, commands):
    capture = baseline.Capture(source, commands, None)
    capture.directory_identity = capture.private_directory()
    capture.state = capture.read_state()
    capture.revalidate(off=True)
    capture.verify_snapshot()
    return capture


def install_apps(vm, source, capture, *, keep_running):
    """Install the missing apps for the VM's tags on its restored baseline.

    One boot-time guest service installs them, then powers the guest off.
    Return the newly installed apps. The VM ends running when requested,
    otherwise at the restored baseline unless apps were added.
    """
    import guestfs
    import prepare_baseline as baseline
    from baseline_guest import directory, label_preparation, mounted, write
    from common.oh_no_parent_control_ui.test_identities import TEST_IDENTITIES
    from session_control import ACCOUNTS
    from tools.vm_source_snapshot import source_path
    import vm_apps
    apps = vm_apps.for_tags(vm.vm_tags)
    if not apps:
        print('installapps: no apps for the VM tags; nothing to install', flush=True)
        return ()
    # Per-user apps go to every child; Lunar login autostart only to FIX05's child.
    children = ','.join(identity.username for identity in TEST_IDENTITIES if identity.role == 'standard')
    layout = capture.state['source']['layout']
    baseline.log('stage:restoring-baseline')
    source.restore_baseline(layout, source.baseline())
    with mounted(guestfs, capture) as g:
        write(g, APPS_STAGE + '/vm_apps.py', (source_path(ROOT) / 'tools/vm_apps.py').read_bytes())
        write(g, APPS_UNIT, APPS_SERVICE.format(
            stage=APPS_STAGE, arguments=' '.join((children, ACCOUNTS['standard'], *apps))).encode())
        directory(g, str(Path(APPS_LINK).parent))
        g.ln_s(APPS_UNIT, APPS_LINK)
        label_preparation(g, [APPS_STAGE, APPS_UNIT, APPS_LINK])
    print('installapps: [stage:installing-apps]', flush=True)
    print('installapps: starting the VM to install ' + ', '.join(apps), flush=True)
    source.domain.create()
    deadline = time.monotonic() + 7500
    while not source.snapshot()[1]:
        baseline.require(time.monotonic() < deadline, 'apps:installation-timeout')
        time.sleep(5)
    with mounted(guestfs, capture) as g:
        result = APPS_STAGE + '/result.json'
        result = json.loads(g.read_file(result)) if g.exists(result) else None
        log = APPS_STAGE + '/install.log'
        log = g.read_file(log) if g.exists(log) else b''
        g.rm(APPS_LINK)
        g.rm(APPS_UNIT)
        g.rm_rf(APPS_STAGE)
    if result is None:
        sys.stderr.write(log[-8000:].decode(errors='replace'))
        raise baseline.CaptureError('apps:installation-failed')
    installed = tuple(result['installed'])
    print(f"installapps: installed: {', '.join(installed) or 'none'}; "
          f"already installed: {', '.join(result['present']) or 'none'}", flush=True)
    if keep_running:
        source.domain.create()
        print('installapps: the VM is running', flush=True)
    elif not installed:
        baseline.log('stage:restoring-baseline')
        source.restore_baseline(layout, source.baseline())
    return installed


def prepare(mode, assume_yes, vm, caller, *, installapps=False, keep_running=False, baseline_only=False):
    if vm.mint_cinnamon and not baseline_only:
        raise ValueError('Mint 27 supports maintenance preparation only; use --baseline-only')
    import libvirt
    import prepare_baseline as baseline
    import test_retention
    from test_storage import privileged_state
    from vm_backup import lease, idle, read_json, verify_bootstrap
    commands = baseline.Commands()
    baseline.start_event_dispatch(libvirt)
    title = ('Installing apps on the baseline' if keep_running
             else 'Preparing baseline, app snapshot and final powered-off VM')
    with operation(title):
        with lease(vm, commands):
            if mode is not None:
                options = ['--mode', mode, *(['--y'] if assume_yes else []), '--vm', vm.name]
                # Snapshot-free disaster archives contain the already prepared guest.
                # Reconcile it through the maintained manual implementation before
                # auto mode restores/updates its newly accepted baseline.
                journal = vm.baseline_directory / 'restore-vms.json'
                if mode == 'auto' and not os.path.lexists(vm.baseline_directory / 'phase.json') and os.path.lexists(journal):
                    restored = read_json(journal)
                    baseline.require(restored.get('phase') == 'complete', 'state:interrupted-vm-restore')
                    source = baseline.LibvirtSource(libvirt)
                    try:
                        verify_bootstrap(source, libvirt, vm, commands, restored)
                    finally:
                        source.close()
                    status = baseline.main(['--mode', 'manual', *(['--y'] if assume_yes else []),
                                            '--vm', vm.name], fixtures_only=baseline_only)
                    if status:
                        return status
                if mode == 'auto':
                    baseline.log('stage:restoring-baseline')
                status = baseline.main(options, fixtures_only=baseline_only)
                if status or baseline_only:
                    return status
            sys.path.insert(0, str(ROOT / 'tests/e2e'))
            import system_runner
            import prepare_snapshot
            source = baseline.LibvirtSource(libvirt)
            try:
                capture = verified_capture(baseline, source, commands)
                if installapps:
                    idle(vm)
                    installed = install_apps(vm, source, capture, keep_running=keep_running)
                    # Unchanged apps keep an existing app snapshot; a new baseline needs one.
                    if keep_running or not (installed or mode):
                        return 0
                    if installed:
                        # Accept the app-installed guest through the maintained preparation.
                        status = baseline.main(['--mode', 'manual', '--y', '--vm', vm.name])
                        if status:
                            return status
                        capture = verified_capture(baseline, source, commands)
                package_format = system_runner.package_target(capture.state['guest']).package_format
                for attempt in range(3):
                    try:
                        with built_artifacts(package_format, caller) as artifacts:
                            with test_retention.Store(privileged_state(caller.pw_uid)).session(
                                    guard=lambda: idle(vm)):
                                # A preview/version update can advance the checkout
                                # after the worker freezes its package inputs. The
                                # shared preflight refuses before acquiring a guest;
                                # rebuild rather than abandon this prepared baseline.
                                status = prepare_snapshot.prepare(artifacts, source.uuid,
                                                                  overwrite=True)
                                if status:
                                    return status
                        break
                    except baseline.CaptureError as error:
                        if str(error) != 'suite:package-version-changed':
                            raise
                        if attempt == 2:
                            raise baseline.CaptureError('build:checkout-version-keeps-changing') from error
                        print('prepare-vm: checkout version changed during package preparation; '
                              'rebuilding the current app package.', flush=True)
                idle(vm)
                capture.revalidate(off=True)
                capture.verify_snapshot()
                baseline.log('stage:restoring-baseline')
                source.restore_baseline(capture.state['source']['layout'], source.baseline())
                capture.revalidate(off=True)
                capture.verify_snapshot(boundary='restoration')
                return 0
            finally:
                source.close()


def main(argv=None):
    from tools.vm_source_snapshot import capture

    argv, vm = vm_config.extract(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    vm_config.add_host_argument(parser)
    parser.add_argument('--mode', choices=('auto', 'manual'))
    parser.add_argument('--installapps', action='store_true')
    parser.add_argument('--baseline-only', action='store_true')
    parser.add_argument('--overwrite-baseline', action='store_true')
    parser.add_argument('--y', action='store_true')
    args = parser.parse_args(argv)
    if not (args.mode or args.installapps) or args.overwrite_baseline and (
            args.mode or not args.installapps):
        parser.error('use --mode [--installapps] or --installapps [--overwrite-baseline]')
    if args.baseline_only and (not args.mode or args.installapps):
        parser.error('--baseline-only requires --mode without --installapps')
    try:
        uid = int(os.environ.get('PKEXEC_UID', '0'))
        if not (os.geteuid() == os.getegid() == 0 and uid > 0):
            raise ValueError('guard:root; use tools/prepare-vm')
        vm_config.require_online(vm)
        with capture(ROOT):
            from prepare_baseline import CaptureError

            try:
                return prepare(args.mode, args.y, vm, pwd.getpwuid(uid), installapps=args.installapps,
                               keep_running=not (args.mode or args.overwrite_baseline),
                               baseline_only=args.baseline_only)
            except CaptureError as error:
                raise ValueError(str(error)) from error
    except (Exception, KeyboardInterrupt) as error:
        category = str(error) if isinstance(error, ValueError) else type(error).__name__
        print('prepare-vm: ' + category + '; preserve controller state and retry.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    if sys.argv[1:2] == ['--build-package-format']:
        parser = argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument('--build-package-format', required=True, choices=('deb', 'rpm', 'fixtures'))
        parser.add_argument('--result-fd', required=True, type=int)
        args = parser.parse_args()
        sys.exit(build_worker(args.build_package_format, args.result_fd))
    def interrupted(_signal, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGINT, interrupted)
    sys.exit(main())
