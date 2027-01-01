"""Stage and boot guest preparation under the host capture's exclusive lease."""

from contextlib import contextmanager
from pathlib import Path
import os
import hashlib
import json
import re
import stat
import tempfile
import time
import xml.etree.ElementTree as ET

import prepare_vm
from guest_updates import PROVISIONING_USER
from qualification_storage import allocate, recovery_session
from test_account_password import matches
from tools.vm_source_snapshot import source_path
from watch_activity import observed, operation

STAGE = '/var/lib/onpc-baseline-preparation'
UNIT = '/etc/systemd/system/onpc-baseline-preparation.service'
LINK = '/etc/systemd/system/multi-user.target.wants/onpc-baseline-preparation.service'
SOURCE_RETIREMENT = STAGE + '/source-retirement.json'
SOURCE_STAGING = STAGE + '/source-staging.json'
RETIRED_KDE_LOGIN = 'onpc-test-kde-login'
RETIRED_KDE_LOGIN_SOURCE = STAGE + '/checkout/tests/integration/baseline_kde_login.py'
RETIRED_KDE_LOGIN_SHA256 = 'bb7b29467a039db3c3e943178d31aa214f757b8520ab2721a1817ebdf8aaf74f'
REPO_TAG = 'parent-control'
REPO_MOUNT = f'/home/{PROVISIONING_USER}/parent-control'
STAGED_MOVABLE_SOURCES = (*prepare_vm.SNAPSHOT_SOURCE_SYMBOLS,
                         'common/oh_no_parent_control_ui/gtk_automation.py',
                         'tests/fixtures/gui_runtime.py', 'tests/fixtures/gui_application.py',
                         'tests/fixtures/snap_assets.py', 'tests/integration/baseline_snaps.py',
                         'tests/fixtures/flatpak_assets.py', 'tests/integration/baseline_flatpaks.py',
                         'tests/fixtures/onpc_test_application.c')
PRIOR_FLATPAK_STAGED_SOURCES = set(STAGED_MOVABLE_SOURCES) - {
    'tests/fixtures/flatpak_assets.py', 'tests/integration/baseline_flatpaks.py',
    'tests/fixtures/onpc_test_application.c'}
PRIOR_SNAP_STAGED_SOURCES = PRIOR_FLATPAK_STAGED_SOURCES - {
    'tests/fixtures/snap_assets.py', 'tests/integration/baseline_snaps.py'}
PRIOR_STAGED_SOURCES = PRIOR_SNAP_STAGED_SOURCES - {
    'tests/fixtures/build_test_applications.py', 'tests/fixtures/gui_runtime.py',
    'tests/fixtures/gui_application.py'}
SERVICE = f'''[Unit]
Description=Prepare the ONPC test baseline
Wants=network-online.target accounts-daemon.service
After=network-online.target accounts-daemon.service
Before=display-manager.service apt-daily.service apt-daily-upgrade.service
ConditionPathExists={STAGE}/password
SuccessAction=poweroff
FailureAction=poweroff

[Service]
Type=oneshot
UMask=0077
WorkingDirectory={STAGE}/checkout
ExecStart=/usr/bin/python3 -B {STAGE}/checkout/tests/integration/baseline_guest_entry.py
TimeoutStartSec=7200
StandardOutput=append:{STAGE}/preparation.log
StandardError=append:{STAGE}/preparation.log
'''


def require(condition, code):
    if not condition:
        from prepare_baseline import CaptureError
        raise CaptureError(code)


@contextmanager
def mounted(guestfs, capture):
    capture.revalidate(off=True)
    g = guestfs.GuestFS(python_return_dict=True)
    try:
        g.set_trace(False)
        g.set_verbose(False)
        g.set_backend('direct')
        g.set_network(False)
        g.add_drive_opts(capture.state['source']['layout']['disk'], format='qcow2')
        g.launch()
        roots = g.inspect_os()
        require(len(roots) == 1, 'guest:release')
        mounts = g.inspect_get_mountpoints(roots[0])
        require('/' in mounts, 'guest:mounts')
        for point in sorted(mounts, key=lambda value: (len(value), value)):
            g.mount(mounts[point], point)
        yield g
        g.sync()
    finally:
        g.close()
    capture.revalidate(off=True)


def directory(g, path):
    if not g.exists(path) and not g.is_symlink(path):
        directory(g, str(Path(path).parent))
        g.mkdir(path)
        g.chmod(0o700, path)
    info = g.lstatns(path)
    require(g.realpath(path) == path and stat.S_ISDIR(info['st_mode'])
            and info['st_uid'] == 0 and not info['st_mode'] & 0o022,
            'guest:preparation-directory')


def write(g, path, content):
    directory(g, str(Path(path).parent))
    if g.exists(path) or g.is_symlink(path):
        info = g.lstatns(path)
        require(g.realpath(path) == path and stat.S_ISREG(info['st_mode'])
                and info['st_uid'] == 0 and info['st_nlink'] == 1,
                'guest:preparation-file')
    g.write(path, content)
    g.chmod(0o600, path)


def label_preparation(g, paths=None):
    release = prepare_vm.parse_os_release(g.read_file('/etc/os-release').decode('utf-8'))
    os_id, _ = prepare_vm.release_identity(release)
    if os_id == 'fedora':
        policy = prepare_vm.selinux_policy(g.read_file('/etc/selinux/config').decode('utf-8'))
        paths = [STAGE, UNIT, LINK] if paths is None else paths
        # Python API presence does not imply appliance support: Ubuntu's
        # appliance omits setfiles. Use Fedora's tool and libraries through the
        # mounted-guest command API when the appliance lacks that feature.
        # -m keeps mounted guest filesystems eligible for relabelling.
        if not g.feature_available(['selinuxrelabel']):
            require(g.is_file('/usr/sbin/setfiles'),
                    'guest:selinux-setfiles-missing; install policycoreutils in the Fedora guest')
            try:
                g.command(['/usr/sbin/setfiles', '-m', policy, *paths])
            except RuntimeError:
                require(False, 'guest:selinux-relabel-failed')
        elif hasattr(g, 'setfiles'):
            g.setfiles(policy, paths)
        else:
            for path in paths:
                g.selinux_relabel(policy, path)


def preparation_failure(g, *, attempt=None):
    """Keep a bounded private log while exposing only diagnostic categories."""
    path = STAGE + '/preparation.log'
    diagnostics = 'no-log'
    evidence = '; inspect guest preparation.log'
    tail = None
    size = None
    try:
        if g.exists(path) or g.is_symlink(path):
            info = g.lstatns(path)
            if (g.is_symlink(path) or g.realpath(path) != path
                    or not stat.S_ISREG(info['st_mode']) or info['st_uid'] != 0
                    or info['st_nlink'] != 1):
                diagnostics = 'unsafe-log'
            else:
                size = g.filesize(path)
                if size < 0:
                    diagnostics = 'unsafe-log'
                else:
                    tail = g.pread(path, min(size, 16384), max(0, size - 16384))[-16384:]
    except Exception:
        diagnostics = 'log-read-failed'
    if tail is not None:
        text = tail.decode('utf-8', 'replace')
        tokens = re.findall(r'(?:prepare-vm|baseline): \[([a-z][a-z0-9:-]*)\]', text)
        exceptions = re.findall(r'^([A-Za-z]+Error):', text, re.MULTILINE)
        diagnostics = ','.join((tokens + exceptions)[-12:]) or 'no-stage'
    try:
        with recovery_session(check='baseline_guest.preparation_failure', live=True,
                              inputs=dict(source=path, tail_limit=16384, original_attempt=attempt)):
            directory = Path(allocate(tempfile.mkdtemp, prefix='onpc-baseline-preparation-failure-'))
            status = dict(purpose='diagnostic-only', availability=diagnostics if tail is None else 'tail',
                          tail_limit=16384, original_bytes=size, captured_bytes=0 if tail is None else len(tail),
                          may_be_truncated=tail is not None and size > len(tail))
            status_path = directory / 'native-log-result.json'
            status_path.write_text(json.dumps(status) + '\n')
            status_path.chmod(0o600)
            if tail is not None:
                artifact = directory / 'preparation.log'
                descriptor = os.open(artifact, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, 'wb') as stream:
                    stream.write(tail)
        if tail is not None:
            evidence = '; artifact:' + str(artifact)
    except Exception:
        evidence += '; retention:failed'
    return diagnostics + evidence


def recover_source_staging(g):
    """Retire only exact completed or privately pending preparation copies."""
    from baseline_fixtures import regular
    if not (g.exists(SOURCE_STAGING) or g.is_symlink(SOURCE_STAGING)):
        return
    regular(g, SOURCE_STAGING, 0, 0, 0o600)
    record = json.loads(g.read_file(SOURCE_STAGING))
    require(type(record) is dict and set(record) == {'purpose', 'files', 'pending'}
            and record['purpose'] == 'onpc-preparation-source-staging-v1'
            and type(record['files']) is dict
            and set(record['files']) in (set(STAGED_MOVABLE_SOURCES), PRIOR_FLATPAK_STAGED_SOURCES,
                PRIOR_SNAP_STAGED_SOURCES,
                PRIOR_STAGED_SOURCES,
                PRIOR_STAGED_SOURCES - {'tests/fixtures/native_assets.py'})
            and record['pending'] in (None, *record['files']),
            'guest:source-staging-record')
    for relative, digest in record['files'].items():
        require(type(digest) is str and re.fullmatch('[0-9a-f]{64}', digest) is not None,
                'guest:source-staging-record')
        path = STAGE + '/checkout/' + relative
        if g.exists(path) or g.is_symlink(path):
            directory(g, str(Path(path).parent))
            regular(g, path, 0, 0, 0o600)
            require(relative == record['pending'] or g.checksum('sha256', path) == digest,
                    'guest:source-staging-substituted')
    removed = False
    for relative in record['files']:
        path = STAGE + '/checkout/' + relative
        if g.exists(path):
            g.rm(path)
            removed = True
    # The durable receipt accepts any subset already absent after interruption.
    # Persist the completed retirement once, after the full ownership audit.
    if removed:
        g.sync()


def developer_checkout():
    """Return the VM host's configured guestvm_mounted_branch checkout, if any."""
    config = prepare_vm.vm_config
    document = config.read_document(source_path(config.CONFIG), validate_agent=False)
    name = config.host_registry(document)[prepare_vm.VM.host.name].guestvm_mounted_branch
    if name is None:
        print('prepare-vm: The VM host has no guestvm_mounted_branch; skipping the developer share',
              flush=True)
        return None
    # The registry guarantees that the mounted branch is checked out on this host.
    checkout = Path(config.branch_registry(document)[name]['repo_root'])
    require(checkout.resolve() == checkout, 'guest:developer-share-repo-link')
    if not checkout.exists():
        print(f'prepare-vm: The {name} repo_root is absent on the VM host; '
              'skipping the developer share', flush=True)
        return None
    require(checkout.is_dir() and (checkout / '.git').exists()
            and (checkout / 'config/environment.json').is_file(), 'guest:developer-share-repo')
    return checkout


def matches_developer_share(share, tag, *, readonly, directory=None):
    source = share.find('source')
    return (share.get('type') == 'mount' and share.find("driver[@type='virtiofs']") is not None
            and share.find(f"target[@dir='{tag}']") is not None
            and source is not None and set(source.attrib) == {'dir'}
            and (directory is None or source.get('dir') == directory)
            and (share.find('readonly') is not None) == readonly)


def remove_developer_share(root):
    """Detach the managed legacy or current share before a preparation boot."""
    devices = root.find('devices')
    require(root.find('{http://libvirt.org/schemas/domain/qemu/1.0}commandline') is None,
            'guard:qemu-override')
    require(devices.find("channel/source[@channel='org.spice-space.webdav.0']") is None
            and devices.find("channel/target[@name='org.spice-space.webdav.0']") is None,
            'guest:developer-share-webdav')
    shares = devices.findall('filesystem')
    if not shares:
        return
    require(len(shares) == 1, 'guest:developer-share-unexpected-filesystems')
    share = shares[0]
    require(matches_developer_share(share, 'data', directory='/Data', readonly=False)
            or matches_developer_share(share, REPO_TAG, readonly=True),
            'guest:developer-share-unexpected-filesystem')
    devices.remove(share)


def publish_developer_share(capture, checkout):
    capture.revalidate(off=True)
    source = capture.source
    inactive = source.api.VIR_DOMAIN_XML_INACTIVE
    root = ET.fromstring(source.domain.XMLDesc(inactive))
    require(not root.findall('devices/filesystem'), 'guest:developer-share-unexpected-filesystems')
    share = ET.SubElement(root.find('devices'), 'filesystem', type='mount', accessmode='passthrough')
    ET.SubElement(share, 'driver', type='virtiofs')
    ET.SubElement(share, 'source', dir=str(checkout))
    ET.SubElement(share, 'target', dir=REPO_TAG)
    ET.SubElement(share, 'readonly')
    source.connection.defineXML(ET.tostring(root, encoding='unicode'))
    capture.revalidate(off=True)
    shares = ET.fromstring(source.domain.XMLDesc(inactive)).findall('devices/filesystem')
    require(len(shares) == 1 and matches_developer_share(
        shares[0], REPO_TAG, directory=str(checkout), readonly=True),
        'guest:developer-share-mapping-readback')


def fstab_fields(line):
    return [re.sub(rb'\\([0-3][0-7]{2})', lambda match: bytes([int(match[1], 8)]), field)
            for field in line.split(b'#', 1)[0].split()]


def configure_developer_mount(g, checkout):
    """Retire the old /Data entry and mount the dedicated read-only export."""
    accounts = []
    if checkout is not None:
        accounts = [line.split(b':') for line in g.read_file('/etc/passwd').splitlines()
                    if line.startswith(PROVISIONING_USER.encode() + b':')]
    if accounts:
        home = str(Path(REPO_MOUNT).parent)
        require(len(accounts) == 1 and len(accounts[0]) == 7
                and accounts[0][5] == home.encode() and accounts[0][2].isdigit()
                and accounts[0][3].isdigit(), 'guest:developer-share-account')
        uid, gid = map(int, accounts[0][2:4])
        info = g.lstatns(home)
        require(uid > 0 and g.realpath(home) == home and stat.S_ISDIR(info['st_mode'])
                and (info['st_uid'], info['st_gid']) == (uid, gid)
                and not info['st_mode'] & 0o7022, 'guest:developer-share-home')
        for base in ('/etc/systemd/system', '/usr/lib/systemd/system'):
            for suffix in ('.mount', '.automount'):
                unit = f'{base}/home-{PROVISIONING_USER}-parent\\x2dcontrol{suffix}'
                require(not g.exists(unit) and not g.is_symlink(unit),
                        'guest:developer-share-unit-conflict')
    path = '/etc/fstab'
    require(g.realpath(path) == path, 'guest:developer-share-fstab-path')
    info = g.lstatns(path)
    require(stat.S_ISREG(info['st_mode']) and info['st_uid'] == info['st_gid'] == 0
            and info['st_nlink'] == 1 and not info['st_mode'] & 0o7022,
            'guest:developer-share-fstab-file')
    require(g.filesize(path) <= 65536, 'guest:developer-share-fstab-size')
    original = g.read_file(path)
    require(b'\x00' not in original, 'guest:developer-share-fstab-content')
    legacy = b'data /Data virtiofs defaults,nofail 0 0'.split()
    tag, mountpoint = REPO_TAG.encode(), REPO_MOUNT.encode()
    entry = b'%s %s virtiofs ro,nofail 0 0' % (tag, mountpoint)
    lines = []
    matching = False
    for line in original.splitlines(keepends=True):
        fields = fstab_fields(line)
        if fields and fields[0] == b'data':
            require(fields == legacy, 'guest:developer-share-fstab-conflict; check /Data')
            continue
        target = os.path.normpath(fields[1]) if len(fields) > 1 else b''
        if fields[:1] == [tag] or accounts and (target == mountpoint
                                                or target.startswith(mountpoint + b'/')):
            require(not matching and fields == entry.split(),
                    'guest:developer-share-fstab-conflict; check ~/parent-control')
            matching = True
            if not accounts:
                continue
        lines.append(line)
    if accounts:
        if g.exists(REPO_MOUNT) or g.is_symlink(REPO_MOUNT):
            info = g.lstatns(REPO_MOUNT)
            require(g.realpath(REPO_MOUNT) == REPO_MOUNT and stat.S_ISDIR(info['st_mode'])
                    and info['st_uid'] == info['st_gid'] == 0 and not info['st_mode'] & 0o7022
                    and info['st_mode'] & 0o555 == 0o555, 'guest:developer-share-directory')
            require(not g.ls(REPO_MOUNT), 'guest:developer-share-directory-not-empty')
        else:
            g.mkdir(REPO_MOUNT)
            g.chmod(0o755, REPO_MOUNT)
    desired = b''.join(lines)
    if accounts and not matching:
        desired += (b'\n' if desired and not desired.endswith(b'\n') else b'') + entry + b'\n'
    if desired != original:
        g.write(path, desired)
    require(g.read_file(path) == desired, 'guest:developer-share-fstab-readback')
    # Only these local paths are labelled, never the host share's contents.
    if accounts:
        label_preparation(g, [path, REPO_MOUNT])
    elif desired != original:
        label_preparation(g, [path])
    return bool(accounts)


def prepare_source_retirement(g, legacy_marker):
    """Prove old copied sources by their original marker-bound digest."""
    from baseline_fixtures import regular, write_record
    recover_source_staging(g)
    paths = tuple(prepare_vm.FIXTURE_SOURCE_FILES)
    if g.exists(SOURCE_RETIREMENT) or g.is_symlink(SOURCE_RETIREMENT):
        regular(g, SOURCE_RETIREMENT, 0, 0, 0o600)
        plan = json.loads(g.read_file(SOURCE_RETIREMENT))
        require(type(plan) is dict and set(plan) == {'purpose', 'files'}
                and plan['purpose'] == 'onpc-preparation-source-retirement-v1'
                and type(plan['files']) is dict and set(plan['files']) == set(paths),
                'guest:source-retirement-record')
    else:
        present = [path for path in paths if g.exists(STAGE + '/checkout/' + path)
                   or g.is_symlink(STAGE + '/checkout/' + path)]
        if not present:
            return
        require(legacy_marker is not None, 'guest:source-retirement-marker')
        # Fedora's schema-3 sources also had a later environment declaration.
        # Select only these two known complete legacy shapes; the original
        # marker digest still proves every retained byte before any deletion.
        sources = prepare_vm.LEGACY_SCRIPT_FILES
        environment = 'tests/fixtures/baseline_environment.py'
        if legacy_marker['schema_version'] == 3 and (g.exists(STAGE + '/checkout/' + environment)
                                                    or g.is_symlink(STAGE + '/checkout/' + environment)):
            sources = (*sources, environment)
        for relative in sources:
            path = STAGE + '/checkout/' + relative
            directory(g, str(Path(path).parent))
            regular(g, path, 0, 0, 0o600)
        actual = prepare_vm.preparation_source_digest(
            lambda relative: g.read_file(STAGE + '/checkout/' + relative),
            sources)
        require(actual == legacy_marker['preparation_script_sha256'], 'guest:source-retirement-digest')
        plan = {'purpose': 'onpc-preparation-source-retirement-v1',
                'files': {relative: g.checksum('sha256', STAGE + '/checkout/' + relative)
                          for relative in paths}}
        write_record(g, plan, SOURCE_RETIREMENT)
    for relative, digest in plan['files'].items():
        require(type(digest) is str and re.fullmatch('[0-9a-f]{64}', digest) is not None,
                'guest:source-retirement-record')
        path = STAGE + '/checkout/' + relative
        if g.exists(path) or g.is_symlink(path):
            directory(g, str(Path(path).parent))
            regular(g, path, 0, 0, 0o600)
            require(g.checksum('sha256', path) == digest, 'guest:source-retirement-substituted')
    removed = False
    for relative in plan['files']:
        path = STAGE + '/checkout/' + relative
        if g.exists(path):
            g.rm(path)
            removed = True
    if removed:
        g.sync()


def reject_retired_kde_login(g):
    """Refuse old active exceptions before a guest boot or current capture."""
    paths = ('/etc/' + RETIRED_KDE_LOGIN, '/usr/share/pam-configs/' + RETIRED_KDE_LOGIN,
             '/etc/sddm.conf.d/90-' + RETIRED_KDE_LOGIN + '.conf')
    recovery = ('guest:retired-kde-login; restore a baseline without the fixture or '
                'reprovision this VM from stock Kubuntu through tools/newvm')
    require(not any(g.exists(path) or g.is_symlink(path) for path in paths), recovery)
    for path in ('/etc/pam.d/common-account', '/etc/pam.d/common-session'):
        if g.exists(path):
            require(all(RETIRED_KDE_LOGIN.encode() not in line.partition(b'#')[0]
                        for line in g.read_file(path).splitlines()), recovery)


def retire_staged_kde_login_source(g):
    """Remove only the verified inert source left by earlier preparation."""
    path = RETIRED_KDE_LOGIN_SOURCE
    if g.exists(path) or g.is_symlink(path):
        from baseline_fixtures import regular
        regular(g, path, 0, 0, 0o600)
        require(g.checksum('sha256', path) == RETIRED_KDE_LOGIN_SHA256,
                'guest:retired-kde-login-source-changed; restore a clean baseline or reprovision this VM')
        g.rm(path)


def verify_clean_sources(g):
    """No movable source bytes survive capture; avatar and recovery data stay."""
    paths = (*prepare_vm.FIXTURE_SOURCE_FILES, 'tests/fixtures/gui_runtime.py',
             'tests/fixtures/snap_assets.py', 'tests/integration/baseline_snaps.py',
             'tests/fixtures/flatpak_assets.py', 'tests/integration/baseline_flatpaks.py',
             'common/oh_no_parent_control_ui/gtk_automation.py')
    require(not any(g.exists(STAGE + '/checkout/' + relative)
                    or g.is_symlink(STAGE + '/checkout/' + relative) for relative in paths),
            'guest:fixture-source-retained')
    # Previous app preparations archive their input tree by a fixed rename.
    # Those trees have no per-member deletion ownership receipt. Audit them,
    # preserving and refusing any legacy source leak rather than sweeping them.
    roots = g.glob_expand('/var/tmp/onpc-system-input*')
    require(type(roots) is list and len(roots) <= 1024, 'guest:fixture-input-inventory')
    for root in roots:
        require(type(root) is str and re.fullmatch(
            r'/var/tmp/onpc-system-input(?:-snapshot-[0-9a-f]{32}-[0-9a-f]{32})?', root),
            'guest:fixture-input-inventory')
        info = g.lstatns(root)
        require(g.realpath(root) == root and stat.S_ISDIR(info['st_mode'])
                and info['st_uid'] == info['st_gid'] == 0 and not info['st_mode'] & 0o022,
                'guest:fixture-input-ownership')
        names = g.find(root)
        require(type(names) is list and len(names) <= 65536, 'guest:fixture-input-inventory')
        for name in names:
            require(type(name) is str and '\x00' not in name
                    and all(part not in ('', '.', '..') for part in name.removeprefix('/').split('/')),
                    'guest:fixture-input-inventory')
            relative = name.removeprefix('/')
            require(not any(relative == path or relative.endswith('/' + path)
                            for path in paths), 'guest:fixture-input-source-retained')
    # A product-free baseline has no installation attempt to retain. Even a
    # recognized archive may conceal packed fixture bytes; without a member
    # ownership receipt it must be preserved and refused before capture.
    require(not roots, 'guest:fixture-input-retained')


@observed('Preparing and validating the baseline VM')
def prepare(capture, guestfs, password, *, mode='manual', restored_marker_sha256=None,
            fixtures_only=False):
    from prepare_vm_host import built_artifacts
    import pwd
    caller = pwd.getpwuid(int(os.environ['PKEXEC_UID']))
    print('prepare-vm: Preparing baseline artifacts; VM is powered off', flush=True)
    package_format = 'fixtures' if fixtures_only else prepare_vm.vm_config.selected().require_package_format()
    with operation('Preparing baseline artifacts; VM is powered off'), built_artifacts(package_format, caller) as artifacts:
        from tests.fixtures import snap_assets, flatpak_assets
        if fixtures_only:
            from tests.fixtures.build_test_applications import verify
            verify(artifacts)
            fixture_root = artifacts
        else:
            from build_test_artifacts import verify
            manifest = verify(artifacts)
            fixture_root = artifacts / manifest['artifacts']['fixtures']['path']
        hashes = json.loads((fixture_root / 'SHA256SUMS.json').read_bytes())['files']
        payload = ({name: (fixture_root / name).read_bytes() for name in snap_assets.packages()}
                   if prepare_vm.snap_enabled() else {})
        require(all(hashlib.sha256(data).hexdigest() == hashes[name]
                    for name, data in payload.items()), 'guest:snap-input-digest')
        flatpak_payload = {name: (fixture_root / name).read_bytes()
                          for name in (*flatpak_assets.declarations().values(), flatpak_assets.MANIFEST)}
        require(hashlib.sha256(flatpak_payload[flatpak_assets.MANIFEST]).hexdigest()
                == hashes[flatpak_assets.MANIFEST], 'guest:flatpak-input-digest')
        with operation('Preparing and validating the baseline VM'):
            return prepare_with_snaps(capture, guestfs, password, mode=mode, snap_payload=payload,
                                      flatpak_payload=flatpak_payload,
                                      restored_marker_sha256=restored_marker_sha256)


def prepare_with_snaps(capture, guestfs, password, *, mode, snap_payload, flatpak_payload,
                       restored_marker_sha256=None):
    """Operate only on the off, journal-bound source selected by the controller."""
    require(mode in ('auto', 'manual'), 'guest:preparation-mode')
    capture.revalidate(off=True)
    print('prepare-vm: Staging baseline setup on disk; VM is powered off', flush=True)
    with operation('Staging baseline setup on disk; VM is powered off'), mounted(guestfs, capture) as g:
        from baseline_console import reconcile as reconcile_console
        from baseline_fixtures import (
            RECORD, PURPOSE, reconcile_clean, _retirement_plan, refresh_clean_compiled, regular)
        os_id, _ = prepare_vm.inspected_release(g)
        reject_retired_kde_login(g)
        retire_staged_kde_login_source(g)
        marker_path = str(prepare_vm.MARKER)
        marker = None
        legacy = False
        if g.exists(marker_path) or g.is_symlink(marker_path):
            regular(g, marker_path, 0, 0, 0o600)
            raw = g.read_file(marker_path)
            marker = json.loads(raw)
            # A restored baseline may still carry the previous VM name. Only
            # the exact marker from the verified snapshot can use that name.
            hostname = None
            if mode == 'auto' and hashlib.sha256(raw).hexdigest() == restored_marker_sha256:
                hostname = g.read_file('/etc/hostname').decode().strip()
            legacy = prepare_vm.fixture_boundary(marker, hostname=hostname) == 'legacy'
        reconcile_console(g)
        directory(g, STAGE)
        require(g.lstatns(STAGE)['st_mode'] & 0o077 == 0, 'guest:preparation-private')
        if legacy:
            # Compiler outputs can archive fixture admissions. Refuse ambiguous
            # policy before retiring even the copied preparation sources.
            require(g.exists(RECORD), 'guest:retirement-fixture-record')
            if json.loads(g.read_file(RECORD)).get('purpose') == PURPOSE:
                _retirement_plan(g, marker['preparation_script_sha256'], publish=False)
            else:
                # A prior interrupted pass may already have committed the clean
                # record while the guest still retains its old marker.
                refresh_clean_compiled(g)
        elif marker:
            refresh_clean_compiled(g)
        prepare_source_retirement(g, marker if legacy else None)
        # Legacy retirement must precede new writers. A fresh guest has no
        # fixed accounts/native tools yet; its environment is reconciled
        # only after the guest setup below establishes those dependencies.
        if legacy:
            reconcile_clean(g, marker['preparation_script_sha256'])
        files = set(prepare_vm.preparation_files(os_id)) | set(prepare_vm.REQUIRED_CHECKOUT_ENTRIES)
        files.update({'tests/integration/baseline_guest_entry.py',
                      'tests/integration/test_account_password.py'})
        files.update(str(Path(account.icon_file).relative_to(prepare_vm.CHECKOUT))
                     for account in prepare_vm.IDENTITIES)
        checkout = source_path(prepare_vm.CHECKOUT)
        from baseline_fixtures import write_record
        stage = {'purpose': 'onpc-preparation-source-staging-v1', 'pending': None,
                 'files': {relative: hashlib.sha256(
                     (checkout / relative).read_bytes()).hexdigest()
                           for relative in STAGED_MOVABLE_SOURCES}}
        write_record(g, stage, SOURCE_STAGING)
        for relative in sorted(files):
            if relative in stage['files']:
                stage['pending'] = relative
                write_record(g, stage, SOURCE_STAGING)
            write(g, STAGE + '/checkout/' + relative, (checkout / relative).read_bytes())
            if relative in stage['files']:
                require(g.checksum('sha256', STAGE + '/checkout/' + relative) == stage['files'][relative],
                        'guest:preparation-source-changed')
                stage['pending'] = None
                write_record(g, stage, SOURCE_STAGING)
        for name in ('success', 'reboot-required'):
            if g.exists(STAGE + '/' + name) or g.is_symlink(STAGE + '/' + name):
                write(g, STAGE + '/' + name, b'')
        write(g, STAGE + '/password', password.encode('ascii'))
        write(g, STAGE + '/mode', mode.encode('ascii'))
        service = SERVICE.replace('baseline_guest_entry.py\n',
            'baseline_guest_entry.py --vm ' + prepare_vm.vm_config.selected().name + '\n')
        write(g, UNIT, service.encode('ascii'))
        directory(g, str(Path(LINK).parent))
        if g.exists(LINK) or g.is_symlink(LINK):
            require(g.is_symlink(LINK) and g.readlink(LINK) == UNIT,
                    'guest:preparation-unit')
        else:
            g.ln_s(UNIT, LINK)
        label_preparation(g)
        from tests.fixtures import snap_assets
        expected_snaps = set(snap_assets.packages()) if prepare_vm.snap_enabled() else set()
        require(set(snap_payload) == expected_snaps, 'guest:snap-input-manifest')
        for name, data in snap_payload.items():
            write(g, STAGE + '/snap-inputs/' + name, data)
        write(g, STAGE + '/snap-inputs/SHA256SUMS.json', json.dumps({
            name: hashlib.sha256(data).hexdigest() for name, data in snap_payload.items()},
            sort_keys=True).encode())
        from tests.fixtures import flatpak_assets
        require(set(flatpak_payload) == {*flatpak_assets.declarations().values(), flatpak_assets.MANIFEST},
                'guest:flatpak-input-manifest')
        for name, data in flatpak_payload.items():
            write(g, STAGE + '/flatpak-inputs/' + name, data)
        write(g, STAGE + '/flatpak-inputs/SHA256SUMS.json', json.dumps({
            name: hashlib.sha256(data).hexdigest() for name, data in flatpak_payload.items()
            if name != flatpak_assets.MANIFEST}, sort_keys=True).encode())
        label_preparation(g)
    with operation('Preparing prerequisites and updating guest packages and apps' if mode == 'auto'
                   else 'Running no-app prerequisite setup'):
        print('prepare-vm: Starting the VM; waiting for guest setup and shutdown', flush=True)
        boot_and_wait(capture)
    with mounted(guestfs, capture) as g:
        reboot = g.exists(STAGE + '/reboot-required') and bool(g.read_file(STAGE + '/reboot-required'))
        if reboot:
            require(mode == 'auto', 'guest:unexpected-reboot')
            # A full power cycle provides a fresh kernel and boot identity. The
            # second one-shot validates that identity before powering off again.
            reboot_service = service.replace('/password', '/reboot-required').replace(
                '\nTimeoutStartSec=', ' --verify-reboot\nTimeoutStartSec=')
            write(g, UNIT, reboot_service.encode('ascii'))
            label_preparation(g)
    if reboot:
        with operation('Rebooting the updated guest and verifying the new boot'):
            print('prepare-vm: Rebooting the updated guest and verifying the new boot', flush=True)
            boot_and_wait(capture)
    with mounted(guestfs, capture) as g:
        success = g.exists(STAGE + '/success') and g.read_file(STAGE + '/success') == b'success\n'
        if not success:
            # Emit only fixed diagnostic tokens, never package output or secrets.
            require(False, 'guest:preparation-failed; diagnostics:' + preparation_failure(
                g, attempt=capture.state.get('operation')))
        require(not g.exists(STAGE + '/password'), 'guest:preparation-secret-retained')
        from baseline_fixtures import verify_snaps, verify_flatpaks, regular
        if prepare_vm.snap_enabled():
            verify_snaps(g)
        verify_flatpaks(g)
        for name, data in snap_payload.items():
            path = STAGE + '/snap-inputs/' + name
            from baseline_fixtures import regular
            regular(g, path, 0, 0, 0o600)
            require(g.checksum('sha256', path) == hashlib.sha256(data).hexdigest(),
                    'guest:snap-input-changed')
            g.rm(path)
        manifest_path = STAGE + '/snap-inputs/SHA256SUMS.json'
        regular(g, manifest_path, 0, 0, 0o600)
        require(json.loads(g.read_file(manifest_path)) == {
            name: hashlib.sha256(data).hexdigest() for name, data in snap_payload.items()},
            'guest:snap-input-manifest')
        g.rm(manifest_path)
        for name, data in flatpak_payload.items():
            path = STAGE + '/flatpak-inputs/' + name
            regular(g, path, 0, 0, 0o600)
            require(g.checksum('sha256', path) == hashlib.sha256(data).hexdigest(),
                    'guest:flatpak-input-changed')
            g.rm(path)
        manifest_path = STAGE + '/flatpak-inputs/SHA256SUMS.json'
        regular(g, manifest_path, 0, 0, 0o600)
        require(json.loads(g.read_file(manifest_path)) == {
            name: hashlib.sha256(data).hexdigest() for name, data in flatpak_payload.items()
            if name != flatpak_assets.MANIFEST}, 'guest:flatpak-input-manifest')
        g.rm(manifest_path)
        hashes = [line.split(':') for line in g.read_file('/etc/shadow').decode('ascii').splitlines()]
        for account in prepare_vm.IDENTITIES:
            rows = [row for row in hashes if row[0] == account.username]
            require(len(rows) == 1 and len(rows[0]) == 9
                    and matches(password, rows[0][1]), 'guest:prepared-password-mismatch')
        require(g.is_symlink(LINK) and g.readlink(LINK) == UNIT, 'guest:preparation-unit')
        g.rm(LINK)
        g.rm(UNIT)
        if os_id == 'linuxmint':
            # Maintenance uses stock Mint without the native policy test backend.
            reconcile_clean(g)
            recover_source_staging(g)
            verify_clean_sources(g)
    if os_id in ('ubuntu', 'fedora'):
        with mounted(guestfs, capture) as g:
            from baseline_fixtures import (
                verify_clean, reconcile_clean, reconcile_native_rules, verify_native_rules)
            declared = reconcile_clean(g)
            if os_id == 'ubuntu':
                reconcile_native_rules(g)
            else:
                refresh_clean_compiled(g)
                from baseline_fixtures import RECORD, BACKEND_RECORD, BACKEND_CONFIG, RETIRE_RECORD
                paths = sorted(set(declared) | {str(Path(path).parent) for path in declared})
                records = [path for path in (RECORD, BACKEND_RECORD, BACKEND_CONFIG, RETIRE_RECORD)
                           if g.exists(path)]
                label_preparation(g, [*records, *paths])
            recover_source_staging(g)
            verify_clean_sources(g)
            verify_clean(g, compiled=False)
            # The final native configuration is reconciled offline, after all
            # package work. A fresh boot lets the packaged daemon initialize
            # and load its own database before any snapshot can be accepted.
            write(g, STAGE + '/success', b'')
            native_service = service.replace('/password', '/mode').replace(
                '\nTimeoutStartSec=', ' --prepare-native\nTimeoutStartSec=')
            write(g, UNIT, native_service.encode('ascii'))
            g.ln_s(UNIT, LINK)
            label_preparation(g)
        with operation('Preparing and verifying the native service and trust database'):
            boot_and_wait(capture)
        with mounted(guestfs, capture) as g:
            if not (g.exists(STAGE + '/success') and
                    g.read_file(STAGE + '/success') == b'success\n'):
                require(False, 'guest:native-preparation-failed; diagnostics:' + preparation_failure(
                    g, attempt=capture.state.get('operation')))
            require(g.is_symlink(LINK) and g.readlink(LINK) == UNIT, 'guest:preparation-unit')
            g.rm(LINK)
            g.rm(UNIT)
            verify_clean_sources(g)
            verify_clean(g)
            if os_id == 'ubuntu':
                verify_native_rules(g)
    # Publish the developer share only after all preparation boots have finished.
    # Test leases continue to detach host shares; nofail permits those boots.
    with operation('Configuring the permanent developer share'):
        checkout = developer_checkout()
        with mounted(guestfs, capture) as g:
            configured = configure_developer_mount(g, checkout)
        if configured:
            publish_developer_share(capture, checkout)


def configure_clipboard(root):
    """Use the same clipboard-capable SPICE console for baseline and attempts."""
    devices = root.find('devices')
    for graphics in devices.findall("graphics[@type='spice']"):
        devices.remove(graphics)
    graphics = ET.Element('graphics', type='spice', autoport='yes')
    devices.insert(0, graphics)
    # virt-manager's SSH tunnel connects to this host-loopback endpoint.
    ET.SubElement(graphics, 'listen', type='address', address='127.0.0.1')
    ET.SubElement(graphics, 'clipboard', copypaste='yes')
    ET.SubElement(graphics, 'filetransfer', enable='no')
    for channel in devices.findall('channel'):
        target = channel.find('target')
        if target is not None and target.get('name') == 'com.redhat.spice.0':
            devices.remove(channel)
    channel = ET.SubElement(devices, 'channel', type='spicevmc')
    ET.SubElement(channel, 'target', type='virtio', name='com.redhat.spice.0')


def configure_cpu(root):
    """Accept memory-snapshot-compatible CPU settings during baseline setup."""
    cpu = root.find('cpu')
    if cpu is not None:
        if cpu.get('mode') == 'host-passthrough':
            cpu.set('migratable', 'on')
        for feature in cpu.findall("feature[@name='invtsc']"):
            cpu.remove(feature)
        ET.SubElement(cpu, 'feature', policy='disable', name='invtsc')


def configure_snapshot_memory(root):
    """Let virtio discard unused guest pages instead of saving stale RAM bytes."""
    balloon = root.find('devices/memballoon')
    if balloon is not None and balloon.get('model') in (
            'virtio', 'virtio-transitional', 'virtio-non-transitional'):
        balloon.set('freePageReporting', 'on')


def configure_suspend(root):
    """Enable ACPI S3 and make the virtual watchdog and display safe for it."""
    power = root.find('pm')
    if power is None:
        power = ET.SubElement(root, 'pm')
    memory = power.find('suspend-to-mem')
    if memory is None:
        memory = ET.SubElement(power, 'suspend-to-mem')
    memory.set('enabled', 'yes')
    # Q35 always has the chipset watchdog, and Fedora loads its driver. It
    # fired after an S3 wake, and the default action reset the guest about
    # 30 seconds later.
    for watchdog in root.findall('devices/watchdog'):
        watchdog.set('action', 'none')
    # The software virtio GPU can strand Shell in an uninterruptible queue
    # wait after S3 resume. Use QEMU's standard VGA device for this baseline;
    # its DRM path avoids that queue while retaining the same public desktop.
    video = root.find('devices/video/model')
    if video is not None and video.get('type') == 'virtio':
        acceleration = video.find('acceleration')
        require(acceleration is None or acceleration.get('accel3d', 'no') == 'no',
                'baseline:suspend-accelerated-video')
        video.set('type', 'vga')
        video.set('vram', '16384')
        for attribute in ('blob', 'device'):
            video.attrib.pop(attribute, None)
        if acceleration is not None:
            video.remove(acceleration)
    if video is not None and video.get('type') == 'vga':
        resolution = video.find('resolution')
        if resolution is None:
            resolution = ET.SubElement(video, 'resolution')
        resolution.attrib.update(x='1920', y='1080')


def boot_and_wait(capture):
    capture.revalidate(off=True)
    source = capture.source
    # Baseline preparation explicitly maintains this guest's configuration.
    # Install the same output-only endpoint used by all later isolated leases;
    # it has no host listener and becomes part of the accepted baseline.
    from e2e_watch import DisplayAdapter, attach_display, configuration_digest, display_endpoint
    inactive = source.api.VIR_DOMAIN_XML_INACTIVE
    root = ET.fromstring(source.domain.XMLDesc(inactive))
    remove_developer_share(root)
    configure_cpu(root)
    configure_snapshot_memory(root)
    configure_clipboard(root)
    display_endpoint(root)
    configure_suspend(root)
    source.connection.defineXML(ET.tostring(root, encoding='unicode'))
    capture.revalidate(off=True)
    configured = ET.fromstring(source.domain.XMLDesc(inactive))
    require(not configured.findall('devices/filesystem'), 'guest:preparation-filesystems')
    # Also covers a chipset watchdog that libvirt adds by default.
    require(all(watchdog.get('action') == 'none' for watchdog in configured.findall('devices/watchdog')),
            'guest:preparation-watchdog')
    resolution_path = "devices/video/model[@type='vga']/resolution"
    requested_resolution = root.find(resolution_path)
    if requested_resolution is not None:
        actual_resolution = configured.find(resolution_path)
        require(actual_resolution is not None and actual_resolution.attrib == requested_resolution.attrib,
                'guest:preparation-video-resolution')
    source.domain.create()
    instance = source.domain.ID()
    require(instance >= 0, 'guest:preparation-start')
    try:
        xml_digest = configuration_digest(source.domain.XMLDesc(0))
        def guard_display():
            capture.revalidate()
            require(source.domain.ID() == instance
                    and configuration_digest(source.domain.XMLDesc(0)) == xml_digest,
                    'guest:preparation-display-changed')
        attach_display(capture, DisplayAdapter(source, instance, guard_display,
                                              capture.state['operation']))
        deadline = time.monotonic() + 7500
        while not source.snapshot()[1]:
            require(source.domain.ID() == instance, 'guest:preparation-instance-changed')
            require(time.monotonic() < deadline, 'guest:preparation-timeout')
            time.sleep(2)
    except BaseException:
        # This initial setup may not have SSH yet. Its guest service owns
        # SuccessAction/FailureAction=poweroff; preserve the recorded instance
        # for recovery rather than injecting a power key on a host-side error.
        raise
    capture.revalidate(off=True)
