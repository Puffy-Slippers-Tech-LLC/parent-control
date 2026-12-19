"""Provision and prepare a desktop VM, or create a powered-off blank VM."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import fcntl
import base64
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import uuid
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
# Ctrl+C received while an atomic remote step finished; honor it afterwards.
INTERRUPTED = threading.Event()
HELPER = ('/usr/bin/pkexec', '--disable-internal-agent', '--keep-cwd', '/usr/local/libexec/onpc-test-runner')
sys.path.insert(0, str(ROOT / 'tests/integration'))
import vm_config
from host_dispatch import tool_host


def confirm(message):
    try:
        answer = input(f'\033[31m{message} [y/N] \033[0m')
    except EOFError:
        answer = ''
    if answer.strip().lower() not in ('y', 'yes'):
        raise ValueError('Cancelled; registry and VM resources unchanged')


def disk_identity(info):
    return [info.st_dev, info.st_ino, info.st_ctime_ns]


def existing_disk(path, *, dir_fd=None):
    try:
        return disk_identity(os.stat(path, dir_fd=dir_fd, follow_symlinks=False))
    except FileNotFoundError:
        return None


def read_virsh(*args):
    result = subprocess.run(['virsh', '--readonly', '-c', 'qemu:///system', *args],
                            text=True, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError(f'virsh failed: {result.stderr.strip() or result.stdout.strip()}')
    return result.stdout


def existing_resources(targets):
    """Record the domains and disks that the confirmation will cover."""
    present = set(read_virsh('list', '--all', '--name').splitlines())
    return {name: dict(uuid=read_virsh('domuuid', name).strip() if name in present else None,
                       disk=existing_disk(disk)) for name, disk in targets}


def orphaned_resources(request):
    """Find test VMs, disks and installation files without a registry entry on this host."""
    from newvm_install import orphaned_staging

    directory = Path(request['directory'])
    found = {*read_virsh('list', '--all', '--name').splitlines(),
             *(path.stem for path in directory.glob('*.qcow2'))}
    names = sorted(name for name in found.difference(request['registered'])
                   if re.fullmatch(request['names'], name))
    targets = {name: str(directory / f'{name}.qcow2') for name in names}
    resources = existing_resources(targets.items())
    saved = json.loads(orphaned_state())
    handled = {*resources, *request['registered']}  # Deleted with their VM, or kept.
    state = set(saved['state']) - handled
    logs = {name for name in saved['logs'] if re.fullmatch(request['names'], name)} - handled
    return dict(vms={name: dict(state, path=targets[name]) for name, state in resources.items()},
                staging=orphaned_staging(directory, read_virsh('list', '--all', '--uuid').split()),
                state=sorted(state), logs=sorted(logs - state), profiles=saved['profiles'])


def orphaned_state(*entries):
    """List, or delete, root-owned files of deleted VMs through the privileged helper."""
    result = subprocess.run([*HELPER, 'pool-retire', '--orphans', *entries], cwd=ROOT,
                            text=True, capture_output=True, timeout=120)
    if result.returncode:
        raise ValueError(f'files of deleted VMs: {result.stderr.strip() or result.returncode}; if the VM-host '
                         'helpers are outdated, refresh them with ./setup.sh --test-tools-only')
    return result.stdout


def finish_remote_change():
    """Ignore Ctrl+C on an SSH host from here on, so the client records the result first."""
    if vm_config.remote_origin() is not None:
        signal.signal(signal.SIGINT, signal.SIG_IGN)


def remove_leftovers(request):
    """Delete confirmed installation files, saved state, logs and profiles of deleted VMs."""
    from newvm_install import orphaned_staging, remove_staging

    finish_remote_change()
    present = orphaned_staging(request['directory'], read_virsh('list', '--all', '--uuid').split())
    for identifier in set(present).intersection(request['staging']):
        remove_staging(request['directory'], identifier)
    if request['entries']:
        orphaned_state(*request['entries'])
    return {}


def worker(request):
    """Run one request on the host that owns the VM resources."""
    if 'probe' in request:
        return existing_resources(request['probe'])
    if 'orphans' in request:
        return orphaned_resources(request['orphans'])
    if 'leftovers' in request:
        return remove_leftovers(request['leftovers'])
    return provision(request)


def prepared_domain(request):
    import fnmatch

    root = Path(request['root'])
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f'VM directory must already exist and not be a symlink: {root}')
    iso_dir = root / 'ISO'
    matches = sorted(p for p in iso_dir.iterdir()
                     if fnmatch.fnmatchcase(p.name, request['iso']))
    if len(matches) != 1:
        raise ValueError(f'Expected exactly one ISO matching {iso_dir / request["iso"]}; '
                         f'found {len(matches)}: {", ".join(p.name for p in matches) or "none"}')
    iso = matches[0]
    if not iso.is_file() or iso.is_symlink():
        raise ValueError(f'ISO must be a regular file, not a symlink: {iso}')
    domain = ET.fromstring(request['xml'])
    if install := request.get('install'):
        from newvm_install import boot_options, check_host, check_media_layout
        check_host()
        boot_options(iso, *install)
        check_media_layout(domain)
    domain.find('./devices/disk[@device="disk"]/source').set('file', request['disk'])
    domain.find('./devices/disk[@device="cdrom"]/source').set('file', str(iso))
    return iso, ET.tostring(domain, encoding='unicode')


def provision(request):
    # Local and SSH workers use the invoking checkout's implementation.
    from test_storage import scratch_descriptors
    from newvm_install import remove_staging
    from vm_snapshots import replacement_snapshots, undefine_for_replacement

    def run(args, **kwargs):
        kwargs['pass_fds'] = tuple(dict.fromkeys((*kwargs.get('pass_fds', ()),
                                                *scratch_descriptors())))
        result = subprocess.run(args, text=True, capture_output=True, timeout=120, **kwargs)
        if result.returncode:
            raise ValueError(f'{args[0]} failed: {result.stderr.strip() or result.stdout.strip()}')
        return result.stdout

    def virsh(*args, **kwargs):
        return run(['virsh', '-c', 'qemu:///system', *args], **kwargs)

    helper = HELPER
    checkout = request['checkout']
    name = request['name']
    overwrite_uuid = request.get('overwrite_uuid')
    overwrite_disk = request.get('overwrite_disk')
    removal = request.get('remove')
    if removal not in (None, 'check', 'delete'):
        raise ValueError('Invalid VM removal action')
    for command in ('virsh', 'qemu-img'):
        if shutil.which(command) is None:
            raise ValueError(f'Missing prerequisite on VM host: {command}')
    # Check the finite retirement route before creating or erasing any resources.
    run([*helper, 'pool-retire', '--help'], cwd=checkout)
    disk = Path(request['disk'])
    if not disk.parent.is_dir() or disk.parent.is_symlink():
        raise ValueError(f'Disk directory must already exist and not be a symlink: {disk.parent}')
    if removal is None:
        iso, xml = prepared_domain(request)

    def check_references(*, ignore_current=False):
        files = set()
        destination = disk.resolve()
        for other in filter(None, virsh('list', '--all', '--name').splitlines()):
            if ignore_current and other == name:
                continue
            definitions = [virsh('dumpxml', other), virsh('dumpxml', other, '--inactive')]
            if overwrite_disk is not None:
                for snapshot in filter(None, virsh('snapshot-list', other, '--name').splitlines()):
                    definitions.append(virsh('snapshot-dumpxml', '--domain', other, '--snapshotname', snapshot))
            for definition in definitions:
                domain = ET.fromstring(definition)
                for source in domain.findall('.//disk//source'):
                    path = source.get('file')
                    if path and Path(path).resolve() == destination:
                        raise ValueError(f'Disk destination is referenced by existing VM {other}: {disk}')
                if overwrite_disk is not None:
                    for source in (domain.findall('.//disk[@device="disk"]/source') +
                                   domain.findall('./disks/disk/source')):
                        path = source.get('file')
                        if path and path not in files:
                            files.add(path)
                            chain = json.loads(run(['qemu-img', 'info', '--output=json',
                                                    '--backing-chain', '--force-share', path]))
                            if any(Path(image['filename']).resolve() == destination for image in chain):
                                raise ValueError(f'Disk is in the backing chain of VM {other}: {disk}')

    with ExitStack() as held:
        directory = os.open(disk.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        held.callback(os.close, directory)
        # Serialize provisioning from different checkouts even when there is no VM UUID to reserve.
        # Ctrl+C stops a queued worker here; nothing has changed yet.
        fcntl.flock(directory, fcntl.LOCK_EX)
        finish_remote_change()

        def check_disk_path(expected=overwrite_disk):
            parent = os.stat(disk.parent, follow_symlinks=False)
            if (not os.path.samestat(os.fstat(directory), parent) or
                    existing_disk(disk.name, dir_fd=directory) != expected):
                raise ValueError(f'Disk path changed after confirmation; retry: {disk}')

        def check_domain_absent():
            if (name in virsh('list', '--all', '--name').splitlines() or
                    (overwrite_uuid is not None and
                     overwrite_uuid in virsh('list', '--all', '--uuid').splitlines())):
                raise ValueError(f'Libvirt VM {name} changed after confirmation; disk preserved: {disk}')

        check_disk_path()
        if overwrite_uuid is None:
            check_domain_absent()
        else:
            existing = ET.fromstring(virsh('dumpxml', name, '--inactive'))
            if existing.findtext('uuid') != overwrite_uuid:
                raise ValueError(f'Existing VM {name} changed after confirmation; retry')
            if name in virsh('list', '--name').splitlines():
                raise ValueError(f'Existing VM {name} must be powered off before overwrite')
            disks = existing.findall('./devices/disk[@device="disk"]')
            if (len(disks) != 1 or disks[0].get('type') != 'file' or disks[0].find('source') is None or
                    disks[0].find('source').get('file') != str(disk) or
                    disks[0].find('backingStore/source') is not None or
                    disks[0].find('target') is None or not disks[0].find('target').get('dev') or
                    disks[0].find('driver') is None or disks[0].find('driver').get('type') != 'qcow2' or
                    existing.find('./os/nvram') is not None):
                raise ValueError('Overwrite requires one standalone QCOW2 disk at the requested destination and no NVRAM')
            target = disks[0].find('target').get('dev')
            snapshots = replacement_snapshots(virsh, overwrite_uuid, disk, target)
            keeper = subprocess.Popen(
                [*helper, 'pool-provision', name, overwrite_uuid],
                cwd=checkout, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
            held.callback(keeper.wait)
            held.callback(keeper.stdout.close)
            held.callback(keeper.stdin.close)
            receipt = keeper.stdout.readline(1024)
            if not receipt:
                raise ValueError(f'VM checkout failed (status {keeper.wait()}); '
                                 'refresh VM-host helpers with ./setup.sh --test-tools-only')
            token = json.loads(receipt)['checkout']
            if token.split(':', 1)[0] != overwrite_uuid:
                raise ValueError('VM checkout returned a different identity')
            # Queueing is not ownership: revalidate the exact domain definition.
            if ET.tostring(ET.fromstring(virsh('dumpxml', name, '--inactive'))) != ET.tostring(existing):
                raise ValueError('VM definition changed while waiting for checkout; retry')
            if name in virsh('list', '--name').splitlines():
                raise ValueError('Existing VM is active; overwrite refused')

        def erase_state():
            lease = ['--vm-checkout=' + token] if overwrite_uuid is not None else []
            run([*helper, *lease, 'pool-retire', name], cwd=checkout)

        if removal is not None and overwrite_uuid is None and overwrite_disk is None:
            if removal == 'delete':
                erase_state()
            return {}
        if not os.access('.', os.W_OK | os.X_OK, dir_fd=directory):
            raise ValueError(f'Disk directory is not writable: {disk.parent}')
        check_references(ignore_current=overwrite_uuid is not None)
        if overwrite_disk is not None:
            # QEMU may own the old file after shutdown. Validate it read-only before unlinking.
            old = os.open(disk.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            held.callback(os.close, old)
            info = os.fstat(old)
            if disk_identity(info) != overwrite_disk:
                raise ValueError(f'Disk changed after confirmation; retry: {disk}')
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('Overwrite requires a regular disk file with one hard link')
            image = json.loads(run(['qemu-img', 'info', '--output=json', '-f', 'qcow2',
                                    f'/proc/self/fd/{old}'], pass_fds=(old,)))
            specific = image.get('format-specific', {}).get('data', {})
            if (image.get('backing-filename') or image.get('encrypted') or
                    any(specific.get(key) for key in ('data-file', 'encrypt', 'corrupt'))):
                raise ValueError('Overwrite requires a standalone QCOW2 disk without external data')
        check_disk_path()
        if (overwrite_uuid is not None and
                replacement_snapshots(virsh, overwrite_uuid, disk, target) != snapshots):
            raise ValueError('Existing VM snapshots changed while waiting; overwrite refused')
        if removal == 'check':
            return {}
        if overwrite_uuid is not None:
            if removal is None:
                run([*helper, '--vm-checkout=' + token, 'pool-retire', name, overwrite_uuid], cwd=checkout)
            undefine_for_replacement(virsh, overwrite_uuid, disk, target, snapshots)
            remove_staging(disk.parent, overwrite_uuid)
            check_references()
        check_domain_absent()
        if overwrite_disk is not None:
            check_disk_path()
            os.unlink(disk.name, dir_fd=directory)
            os.fsync(directory)
        if removal is not None:
            erase_state()
            return {'removed': name}
        # Never adopt an unconfirmed existing file or dangling symlink.
        check_disk_path(None)
        descriptor = os.open(disk.name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=directory)
        held.callback(os.close, descriptor)
        try:
            run(['qemu-img', 'create', '-f', 'qcow2', f'/proc/self/fd/{descriptor}',
                 request['size'] + 'G'], pass_fds=(descriptor,))
            virsh('define', '/dev/stdin', '--validate', input=xml)
            actual = ET.fromstring(virsh('dumpxml', name, '--inactive'))
            if actual.findtext('uuid') != request['uuid']:
                raise ValueError('Created domain UUID does not match')
            # Retire any stale completed provenance under the new name and clear installed pins.
            run([*helper, 'pool-retire', name, request['uuid']], cwd=checkout)
            run([str(Path(checkout) / 'setup.sh'), '--test-tools-only'], cwd=checkout)
        except BaseException:
            print(f'newvm: creation interrupted/failed; inspect disk {disk} and domain {name} '
                  'before retrying', file=sys.stderr)
            raise
    return {'disk': str(disk), 'iso': str(iso), 'uuid': request['uuid']}


def format_environment(document):
    """Keep registry rows and agent presets on one line, as in the source config."""
    def render(value, path=()):
        if isinstance(value, dict):
            compact = (path in (('agents', 'tools'), ('vm_configs',)) or path[-1:] == ('defaults',))
            if path[-1:] == ('capacity_fallbacks',) and value:
                return '{ ' + json.dumps(value)[1:-1] + ' }'
            rows = []
            for key, item in value.items():
                encoded = ('{ ' + json.dumps(item)[1:-1] + ' }'
                           if compact and isinstance(item, dict) else render(item, path + (key,)))
                rows.append('  ' * (len(path) + 1) + json.dumps(key) + ': ' + encoded)
            return '{\n' + ',\n'.join(rows) + '\n' + '  ' * len(path) + '}' if rows else '{}'
        if isinstance(value, list):
            rows = [('  ' * (len(path) + 1) +
                     ('{ ' + json.dumps(item)[1:-1] + ' }'
                      if path[-1:] in (('branches',), ('launchers',), ('vms',))
                      and isinstance(item, dict) else render(item, path + (index,))))
                    for index, item in enumerate(value)]
            return '[\n' + ',\n'.join(rows) + '\n' + '  ' * len(path) + ']' if rows else '[]'
        return json.dumps(value)

    return render(document) + '\n'


def run_remote(root, host, args, *, output=None, wait=False, stdin_file=None):
    """Run a newvm worker on an SSH host; Ctrl+C interrupts it.

    With wait, a worker past finish_remote_change() completes instead, and its
    Ctrl+C is honored once its result is recorded.
    """
    from remote_sources import RemoteVM
    from regression_process import Control
    import test_launcher

    with Control().installed() as control:
        status = RemoteVM(root, host=host).run(control,
            ['/usr/bin/python3', '-IBu', str(root / 'tools/newvm'), *args],
            env=test_launcher.environment(root), output=output, stdin_file=stdin_file,
            stderr_output=lambda data: (sys.stderr.buffer.write(data), sys.stderr.buffer.flush()),
            preserve_exit=wait)
    if control.stopped.is_set():
        INTERRUPTED.set()
        if status:
            raise KeyboardInterrupt
    if status:
        raise ValueError(f'newvm: operation failed on {host.name} (status {status})')


def remote_json(root, host, request, *, wait=False):
    """Run one provisioning worker request on an SSH host and return its JSON result."""
    output = bytearray()
    def collect(data):
        if len(output) + len(data) > 65536:
            raise ValueError('newvm: oversized provisioning response')
        output.extend(data)
    encoded = base64.b64encode(json.dumps(request).encode()).decode('ascii')
    run_remote(root, host, ['--provision-worker', encoded], output=collect, wait=wait)
    return json.loads(output)


def install_and_prepare(root, vm, identifier):
    from dev_privileges import check
    from host_disk import operation
    import newvm_install
    import test_activity
    import test_source
    from test_storage import scratch_descriptors
    from vm_pool import arguments, Busy
    from vm_queue import try_checkout

    if vm_config.select(vm.name) != vm:
        raise ValueError('VM registry entry changed before unattended installation')
    check(newvm_install.SETUP)
    with ExitStack() as held:
        announced = False
        while True:
            try:
                receipt = held.enter_context(try_checkout(vm, bind=True))
                break
            except Busy as error:
                if not announced:  # Wait for host compute or the VM instead of failing.
                    print(f'newvm: queued for {vm.name} ({error})', flush=True)
                    announced = True
                time.sleep(15)
        held.enter_context(test_activity.activity(root, named_vm=True))
        if receipt.split(':', 1)[0] != identifier:
            raise ValueError('VM UUID changed before unattended installation')
        with operation('Installing and updating the guest OS'):
            newvm_install.install(vm, identifier)
        _, _, desktop = newvm_install.install_target(vm)
        preparation = ['--baseline-only'] if desktop == 'plasma' else ['--installapps']
        print(f'newvm: preparing the baseline for {vm.name}', flush=True)
        with test_source.reader(root), subprocess.Popen(
                ['/usr/bin/pkexec', '--disable-internal-agent', '--keep-cwd', newvm_install.SETUP,
                 *arguments(), 'prepare-vm', '--mode', 'manual', *preparation, '--y', '--vm', vm.name],
                cwd=root, pass_fds=scratch_descriptors(),
                env={'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C.UTF-8'}) as helper:
            interrupted = False
            while helper.returncode is None:
                try:
                    helper.wait()
                except KeyboardInterrupt:
                    # This unprivileged launcher cannot signal the root helper.
                    # Terminal Ctrl+C reaches it directly; keep the VM checkout
                    # until it has exited.
                    interrupted = True
            if interrupted:
                raise KeyboardInterrupt
            if helper.returncode:
                raise ValueError(f'Manual preparation failed (status {helper.returncode})')
    with test_source.reader(root):
        result = subprocess.run([str(root / 'setup.sh'), '--test-tools-only'], cwd=root,
                                pass_fds=scratch_descriptors(), check=False)
        if result.returncode:
            raise ValueError(f'Test tool refresh failed (status {result.returncode})')


def profile_family(document, profile_name):
    profiles = document['vm_configs']
    if profile_name not in profiles:
        raise ValueError(f'Unknown VM profile: {profile_name}')
    # The registry validator has already checked the inheritance chain for cycles.
    ancestor = profile_name
    while ancestor is not None:
        families = [family for family in document['families'] if family['parent_config'] == ancestor]
        if len(families) == 1:
            return families[0]
        if families:
            names = ', '.join(family['family'] for family in families)
            raise ValueError(f'VM profile {profile_name} matches multiple families: {names}')
        ancestor = profiles[ancestor].get('parent_config')
    raise ValueError(f'VM profile {profile_name} does not match a configured family')


def registered_row(document, vm_id):
    profiles = vm_config.vm_profiles(document)
    for family in document['families']:
        for row in family['vms']:
            if str(vm_config.resolve_vm_entry(row, family, profiles)['id']) == vm_id:
                return family, row
    raise ValueError(f'VM ID is not registered: {vm_id}')


def plan(document, vm_id, host_name, profile_name):
    """Resolve one requested VM and its registry row without changing anything.

    Without a profile, the registered VM keeps its row: profile, host and overrides.
    """
    if len(vm_id) > vm_config.MAX_NAME_LENGTH or not re.fullmatch(r'[1-9][0-9]*', vm_id):
        raise ValueError(f'VM ID must be a positive decimal integer of at most '
                         f'{vm_config.MAX_NAME_LENGTH} digits')
    if 'hosts' not in document:
        raise ValueError('configure provisioning hosts in config/environment.json')
    hosts = vm_config.host_registry(document)
    registered = vm_config.parse_configuration(document)[1]
    profiles = vm_config.vm_profiles(document)
    if profile_name is None:
        family, entry = registered_row(document, vm_id)
    else:
        family, entry = profile_family(document, profile_name), dict(id=int(vm_id))
        if profile_name != family['parent_config']:
            entry['parent_config'] = profile_name
    if host_name is not None:
        entry['host'] = vm_config.validate_name(host_name)
    effective = vm_config.resolve_vm_entry(entry, family, profiles)
    if 'host' in entry:
        inherited = {key: value for key, value in entry.items() if key != 'host'}
        try:
            if vm_config.resolve_vm_entry(inherited, family, profiles) == effective:
                entry = inherited
        except ValueError:
            pass  # The explicit host can satisfy another property's template.
    if 'name' not in effective:
        raise ValueError('The selected VM profile must supply a name')
    vm = vm_config.validate_entry(effective, family, hosts)
    if any(other.name.casefold() == vm.name.casefold() and other.id != vm_id
           for other in registered.values()):
        raise ValueError(f'VM name already registered with a different ID: {vm.name}')
    existing = next((other for other in registered.values() if other.id == vm_id), None)
    if existing is not None:
        vm_config.require_branch(existing, vm_config.current_branch())
    host = next(h for h in document['hosts'] if h['name'] == vm.host.name)
    if 'virt-manager' not in host:
        raise ValueError('Host requires virt-manager configuration')
    if vm.owning_branch:
        vm_config.require_branch(vm, vm_config.current_branch())
    return SimpleNamespace(vm=vm, entry=entry, family=family, existing=existing, host=host)


def vm_location(vm):
    """Pin a registry entry or provisioning destination across confirmation."""
    if vm is None:
        return None
    return dict(name=vm.name, host=vm.host.name, family=vm.family, disk=str(vm.disk_anchor))


def displaced_vm(vm, existing):
    if existing is not None and (existing.host.name, existing.name) != (vm.host.name, vm.name):
        return existing
    return None


def host_resources(root, document, vms):
    """Record the current domains and disks of these VMs, by host and name."""
    owner = tool_host(root, document)
    hosts = vm_config.host_registry(document)
    targets = {}
    for vm in vms:
        targets.setdefault(vm.host.name, set()).add((vm.name, str(vm.disk_anchor)))
    return {name: on_host(root, owner, hosts[name], {'probe': sorted(values)})
            for name, values in targets.items()}


def survey(ids, host_name, profile_name, root=ROOT, *, yes=False):
    """Find every VM the request would overwrite and confirm them all at once, unless yes."""
    document = vm_config.read_document(root / 'config/environment.json', validate_agent=False)
    plans = [plan(document, vm_id, host_name, profile_name) for vm_id in ids]
    resources = host_resources(root, document, (
        vm for item in plans for vm in (item.vm, displaced_vm(item.vm, item.existing)) if vm is not None))
    rows = []
    selected = []
    for item in plans:
        vm, existing = item.vm, item.existing
        target = resources[vm.host.name][vm.name]
        if existing is not None:
            rows.append(f'  ID {vm.id}: replace registry entry {existing.name} '
                        f'({existing.host.name}, {existing.family}) with {vm.name} '
                        f'({vm.host.name}, {vm.family})')
        previous = displaced_vm(vm, existing)
        previous_resources = resources[previous.host.name][previous.name] if previous else None
        for candidate, state, action in ((vm, target, 'recreate'), (previous, previous_resources, 'DELETE')):
            if state is None:
                continue
            if state['uuid'] is not None:
                rows.append(f'  {candidate.name}: {action} the libvirt VM on {candidate.host.name}')
            if state['disk'] is not None:
                rows.append(f'  {candidate.name}: ERASE ALL DATA AND SNAPSHOTS on '
                            f'{candidate.host.name}:{candidate.disk_anchor}')
        selected.append((vm, dict(registry=vm_location(existing), target=vm_location(vm),
                                  resources=target, previous=previous_resources)))
    if rows and not yes:
        if profile_name is not None:
            first = plans[0]
            rows.append(f'New entries use host {first.vm.host.name}, family {first.family["family"]}, '
                        f'enabled={"true" if first.vm.enabled else "false"}.')
        confirm('Overwrite these existing VMs?\n' + '\n'.join(rows))
    return selected


def on_host(root, owner, host, request, *, wait=False):
    return worker(request) if host.name == owner.name else remote_json(root, host, request, wait=wait)


def on_vm_host(root, document, owner, host, request):
    """Use the guarded provisioning worker on the host that owns the resources."""
    checkout = str(root) if host.name == owner.name else next(
        (branch['repo_root'] for branch in document.get('branches', []) if branch['host'] == host.name), '')
    if not checkout:
        raise ValueError(f'VM host {host.name} requires a configured branch checkout and refreshed VM-host helpers')
    return on_host(root, owner, host, dict(request, checkout=checkout), wait=True)


@contextmanager
def registry_writer(root, config):
    import test_source

    # The directory lock survives atomic replacement of the registry file.
    descriptor = os.open(config.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        with test_source.writer(root):
            yield
    finally:
        os.close(descriptor)


def updated_registry(document, item):
    profiles = vm_config.vm_profiles(document)
    if item.existing is not None:
        group, row = registered_row(document, item.vm.id)
        group['vms'].remove(row)
    item.family['vms'].append(item.entry)
    for group in document['families']:
        group['vms'].sort(key=lambda row: vm_config.resolve_vm_entry(row, group, profiles)['id'])
    vm_config.parse_configuration(document)
    return format_environment(document).encode()


@contextmanager
def registry_stage(config, updated):
    fd, staging = tempfile.mkstemp(prefix='.environment-', suffix='.json', dir=config.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(updated)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(staging, config.stat().st_mode & 0o777)
        yield staging
    finally:
        if os.path.exists(staging):
            os.unlink(staging)


def replace_registry(config, original, updated):
    with registry_stage(config, updated) as staging:
        if config.read_bytes() != original:
            raise ValueError('Registry changed during publication; registry unchanged')
        os.replace(staging, config)


def unregister(root, vm):
    """Remove one deleted VM's row from the client's latest registry."""
    config = root / 'config/environment.json'
    with registry_writer(root, config):
        original = config.read_bytes()
        document = vm_config.read_document(config, validate_agent=False)
        if vm_config.parse_configuration(document)[1].get(vm.name) != vm:
            raise ValueError(f'Registry entry changed; remove it manually: {vm.name}')
        family, row = registered_row(document, vm.id)
        family['vms'].remove(row)
        vm_config.parse_configuration(document)
        replace_registry(config, original, format_environment(document).encode())


def publish_registration(root, config, expected, host_name, profile_name):
    """Merge the confirmed row into the client's latest registry after VM-host work."""
    with registry_writer(root, config):
        original = config.read_bytes()
        document = vm_config.read_document(config, validate_agent=False)
        current = plan(document, expected.vm.id, host_name, profile_name)
        if (current.vm, current.existing, current.entry) != (expected.vm, expected.existing, expected.entry):
            raise ValueError('Registry entry changed during provisioning; VM and disk preserved')
        updated = updated_registry(document, current)
        if updated != original:
            replace_registry(config, original, updated)


def create(vm_id, host_name, profile_name, *, overwrite, blank=False, root=ROOT):
    """Create one VM; overwrite holds what survey() confirmed may be replaced."""
    config = root / 'config/environment.json'
    document = vm_config.read_document(config, validate_agent=False)
    item = plan(document, vm_id, host_name, profile_name)
    owner = tool_host(root, document)
    # The remote worker can install with the confirmed registry in its source
    # copy. Local work and moves still need the guarded registry transaction.
    defer_registration = item.vm.host.name != owner.name and displaced_vm(item.vm, item.existing) is None
    with ExitStack() as locks:
        if defer_registration:
            original = format_environment(document).encode()
        else:
            locks.enter_context(registry_writer(root, config))
            original = config.read_bytes()
            document = vm_config.read_document(config, validate_agent=False)
            item = plan(document, vm_id, host_name, profile_name)
            owner = tool_host(root, document)
        vm, existing, host = item.vm, item.existing, item.host
        if overwrite['registry'] != vm_location(existing) or overwrite['target'] != vm_location(vm):
            raise ValueError(f'VM ID {vm_id} or its destination changed after confirmation; retry')
        previous = displaced_vm(vm, existing)
        if previous is not None and previous.host.name == vm.host.name and previous.disk_anchor == vm.disk_anchor:
            raise ValueError('A replacement with a different VM name requires a separate disk path on the same host')
        name, destination = vm.name, vm.host.name
        enabled = 'true' if vm.enabled else 'false'
        iso = vm.iso if blank else vm.install_iso or vm.iso
        if iso is None or vm.vm_config_xml is None:
            raise ValueError('VM profile needs an ISO pattern and vm_config_xml')
        target = None
        if not blank:
            from newvm_install import install_target
            from vm_pool import binding

            if binding() is not None:
                raise ValueError('Check in the existing VM reservation before provisioning')
            vm_config.require_online(vm)
            target = install_target(vm)
            if vm.compute_unit > vm.host.max_compute_unit:
                raise ValueError('VM compute cost exceeds the selected host capacity')
        template = (root / vm.vm_config_xml).resolve()
        if not template.is_relative_to(root.resolve()):
            raise ValueError('VM XML template must be inside the checkout')
        domain = ET.fromstring(template.read_text())
        if (domain.find('./cpu/numa/cell') is not None or
                domain.find('maxMemory') is not None or
                domain.find('./devices/memory') is not None):
            raise ValueError('VM RAM sizing from compute_unit requires a template without '
                             'guest NUMA cells or memory hotplug settings')
        capacity = domain.find('./metadata/{urn:onpc:newvm}disk')
        size = capacity.get('size-gib', '') if capacity is not None else ''
        if not size.isdecimal() or not 1 <= int(size) <= 65536:
            raise ValueError('Template disk size-gib must be between 1 and 65536')
        if (domain.find('uuid') is not None or domain.find('name') is None or
                len(domain.findall('./devices/disk[@device="disk"]')) != 1 or
                len(domain.findall('./devices/disk[@device="cdrom"]')) != 1 or
                domain.find('./devices/disk[@device="disk"]/source') is None or
                domain.find('./devices/disk[@device="cdrom"]/source') is None or
                domain.find('./os/loader') is not None or domain.find('./os/nvram') is not None):
            raise ValueError('Template requires name, one disk and one CD-ROM with sources, '
                             'and BIOS; omit UUID')
        identifier = str(uuid.uuid4())
        domain.find('name').text = name
        ET.SubElement(domain, 'uuid').text = identifier
        memory_kib = vm.compute_unit * 1024 ** 2
        # Libvirt's XML parser caps RAM below 2**63 bytes.
        if not 1 <= memory_kib < 2 ** 53:
            raise ValueError('VM compute_unit yields a RAM size outside libvirt XML limits')
        memory_value = str(round(memory_kib))
        for tag in ('memory', 'currentMemory'):
            memory = domain.find(tag)
            if memory is None:
                memory = ET.SubElement(domain, tag)
            memory.set('unit', 'KiB')
            memory.text = memory_value
        for interface in domain.findall('./devices/interface'):
            for mac in interface.findall('mac'):
                interface.remove(mac)  # libvirt allocates a fresh address
        request = dict(name=name, root=host['virt-manager'], iso=iso, disk=str(vm.disk_anchor),
                       xml=ET.tostring(domain, encoding='unicode'), uuid=identifier, size=size)
        if target is not None:
            request['install'] = target
        request.update(overwrite_uuid=overwrite['resources']['uuid'],
                       overwrite_disk=overwrite['resources']['disk'])
        updated = updated_registry(document, item)
        # Reserve local registry staging before any external mutation.
        staging = None if defer_registration else locks.enter_context(registry_stage(config, updated))
        if previous is not None:
            removal = dict(name=previous.name, disk=str(previous.disk_anchor),
                           overwrite_uuid=overwrite['previous']['uuid'],
                           overwrite_disk=overwrite['previous']['disk'], remove='check')
            on_vm_host(root, document, owner, previous.host, removal)
            removal['remove'] = 'delete'
            if INTERRUPTED.is_set():
                raise KeyboardInterrupt
        print(f'newvm: creating {name} on {destination} (registry enabled={enabled})', flush=True)
        result = on_vm_host(root, document, owner, vm.host, request)
        if previous is not None:
            print(f'newvm: created {name} ({identifier}) on {destination}; checking old VM '
                  f'{previous.name} on {previous.host.name} for removal', flush=True)
            if INTERRUPTED.is_set():
                raise KeyboardInterrupt
            if config.read_bytes() != original:
                raise ValueError('Registry changed during creation; VM/disk preserved; register manually')
            removed = on_vm_host(root, document, owner, previous.host, removal)
            if 'removed' in removed:
                print(f'newvm: removed {previous.name} and disk {previous.disk_anchor}', flush=True)
        print(f'Created {name}: disk={result["disk"]}, ISO={result["iso"]}, '
              f'UUID={result["uuid"]}; enabled={enabled}', flush=True)
        if staging is not None:
            if config.read_bytes() != original:
                raise ValueError('Registry changed during creation; VM/disk preserved; register manually')
            os.replace(staging, config)

    try:
        if INTERRUPTED.is_set():
            raise KeyboardInterrupt
        if not blank:
            if destination == owner.name:
                install_and_prepare(root, vm, identifier)
            elif defer_registration:
                with io.BytesIO(updated) as registry:
                    run_remote(root, vm.host, ['--install-worker', vm.name, identifier, '--staged-registry'],
                               stdin_file=registry)
            else:
                run_remote(root, vm.host, ['--install-worker', vm.name, identifier])
    except BaseException:
        if not blank:
            print(f'newvm: provisioning incomplete for {name} ({identifier}) on {destination}; '
                  'the VM and disk were preserved', file=sys.stderr, flush=True)
        raise
    finally:
        if defer_registration and updated != original:
            print(f'newvm: publishing the client registry entry for {name}', flush=True)
            publish_registration(root, config, item, host_name, profile_name)
    return result


MAX_BATCH = 32


def vm_ids(value):
    """Parse 401, 401-409 or 401,402,403 (ranges and IDs may be mixed)."""
    ids = []
    for item in value.split(','):
        first, dash, last = item.partition('-')
        if not first.isdecimal() or dash and not last.isdecimal():
            raise argparse.ArgumentTypeError(f'invalid VM ID or range: {item!r}')
        if last and int(last) < int(first):
            raise argparse.ArgumentTypeError(f'VM ID range ends before it starts: {item}')
        if len(ids) + int(last or first) - int(first) >= MAX_BATCH:
            raise argparse.ArgumentTypeError(f'a batch can create at most {MAX_BATCH} VMs')
        ids.extend(str(number) for number in range(int(first), int(last or first) + 1))
    if len(set(ids)) != len(ids):
        raise argparse.ArgumentTypeError('VM IDs repeat')
    return ids


def batch(args, selected, action, root=ROOT):
    """Create the confirmed VMs concurrently, one live row and log per VM.

    Workers stay in this terminal's process group, so Ctrl+C reaches each worker
    and its helpers exactly as in single-VM mode; this coordinator then waits for
    their cleanup so the rows and logs stay complete.
    """
    from preparation_report import preparation_report

    def run(vm, overwrite):
        command = ['/usr/bin/python3', '-IBu', str(root / 'tools/newvm'), '--id', vm.id,
                   '--confirmed-overwrite', json.dumps(overwrite)]
        if args.vmconfig is not None:
            command += ['--vmconfig', args.vmconfig]
        if args.vmhost is not None:
            command += [vm_config.VMHOST_OPTION, args.vmhost]
        if args.blank:
            command.append('--blank')
        output, finish = report.worker_output(vm.name)
        try:
            with subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as child:
                for data in iter(lambda: child.stdout.read1(65536), b''):
                    output(data)
            status = child.returncode if child.returncode >= 0 else 128 - child.returncode
        except OSError as error:
            report.note(vm.name, f'newvm worker failed: {error}')
            status = 2
        finally:
            finish()
        report.update(vm.name, status)
        return status

    ready = f'VM {action}; powered off'
    interrupted = False
    with preparation_report(root, 'newvm', [vm for vm, _ in selected], ready=ready) as report, \
            ThreadPoolExecutor(max_workers=len(selected)) as pool:
        futures = [pool.submit(run, *item) for item in selected]
        while True:
            try:
                statuses = [future.result() for future in futures]
                break
            except KeyboardInterrupt:
                interrupted = True  # Every worker received the same Ctrl+C.
    return 130 if interrupted else next((status for status in statuses if status), 0)


def main():
    try:
        return dispatch()
    except KeyboardInterrupt:
        print('newvm: interrupted', file=sys.stderr)
        return 130
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f'newvm: {error}', file=sys.stderr)
        return 1


def dispatch():
    if len(sys.argv) == 3 and sys.argv[1] == '--provision-worker':
        if vm_config.remote_origin() is None:
            raise ValueError('newvm: transferred source worker only')
        request = json.loads(base64.b64decode(sys.argv[2], validate=True))
        request['checkout'] = str(ROOT)
        print(json.dumps(worker(request)), flush=True)
        return 0
    if (sys.argv[1:2] == ['--install-worker']
            and (len(sys.argv) == 4 or sys.argv[4:] == ['--staged-registry'])):
        from vm_pool import identity

        if vm_config.remote_origin() is None:
            raise ValueError('newvm: transferred source worker only')
        if len(sys.argv) == 5:
            # This config belongs to the disposable SSH source copy. The client
            # publishes the same confirmed row to its own registry separately.
            (ROOT / 'config/environment.json').write_bytes(sys.stdin.buffer.read())
        vm = vm_config.load(sys.argv[2])
        if vm.host.name != tool_host(ROOT).name:
            raise ValueError('newvm: selected VM belongs to another host')
        install_and_prepare(ROOT, vm, identity(sys.argv[3]))
        return 0
    from vm_selection import SELECTOR_HELP

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--vm', metavar='SELECTOR',
                        help='Recreate registered VMs as a batch, each with its registered profile and '
                             'host (no --vmconfig): ' + SELECTOR_HELP.replace(' (default)', ''))
    target.add_argument('--id', metavar='IDS', type=vm_ids,
                        help='Positive decimal VM ID used to resolve the VM name from its profile; '
                             'a range such as 401-409 or a list such as 401,402,403 creates a batch '
                             'that runs concurrently and shows one live line per VM')
    parser.add_argument(vm_config.VMHOST_OPTION, metavar='HOST',
                        help='With --id, the one host to create the VMs on, overriding the VM profile. '
                             'With --vm, ' + vm_config.host_help())
    parser.add_argument('--vmconfig', metavar='PROFILE',
                        help='VM profile in config/environment.json that determines the VM family; '
                             'required with --id')
    parser.add_argument('--blank', action='store_true',
                        help='Create a powered-off blank VM with the configured ISO inserted')
    parser.add_argument('--y', action='store_true',
                        help='Overwrite existing VMs without y/n confirmation; '
                             'use for authorized launcher/session work')
    # A batch worker receives the overwrites its parent already confirmed.
    parser.add_argument('--confirmed-overwrite', type=json.loads, help=argparse.SUPPRESS)
    argv = sys.argv[1:]
    if vm_config.extract_selector(argv)[1] is not None:
        # With --vm, --vmhost is the shared selection filter, consumed here.
        # With --id, argparse keeps it as the one host to create the VMs on.
        argv = vm_config.host_arguments(argv, use_defaults=True)
    args = parser.parse_args(argv)
    if args.vm is not None:
        if args.vmconfig is not None:
            parser.error('--vm uses the registered profile of each VM; omit --vmconfig')
        _, vms = vm_config.execution(args.vm)
        args.id = [vm.id for vm in vms]
    elif args.vmconfig is None and args.confirmed_overwrite is None:
        parser.error('--id requires --vmconfig')
    if args.confirmed_overwrite is not None:
        if len(args.id) != 1:
            parser.error('a batch worker creates exactly one VM')
        create(args.id[0], args.vmhost, args.vmconfig, overwrite=args.confirmed_overwrite,
               blank=args.blank)
        return 0
    selected = survey(args.id, args.vmhost, args.vmconfig, yes=args.y)
    action = 'created' if args.blank else 'installed and prepared'
    if args.vm is not None or len(selected) > 1:
        return batch(args, selected, action)
    create(args.id[0], args.vmhost, args.vmconfig, overwrite=selected[0][1], blank=args.blank)
    print(f'\033[32mnewvm: SUCCESS: VM {args.id[0]} {action}; powered off\033[0m', flush=True)
    return 0
