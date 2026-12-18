#!/usr/bin/python3
"""Maintenance of the pinned test VM, serialized with installed/graphical tests.

Start creates a recorded isolated attempt. Stop restores its outer baseline.
Reboot/input never restore state within that attempt. No domain selector/XML/disk input.
"""

import argparse
import fcntl
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import uuid
import xml.etree.ElementTree as ET

import system_runner as runner
from watch_activity import operation


def renamed_xml(xml, old_name, new_name, expected_uuid, *, snapshot=False):
    """Change only names on the attested domain, including saved definitions."""
    runner.require('<!' not in xml, 'vm-control:rename-xml')
    root = ET.fromstring(xml)
    domains = [root] if not snapshot else root.findall('domain') + root.findall('inactiveDomain')
    runner.require(bool(domains), 'vm-control:rename-domain-missing')
    for domain in domains:
        runner.require(len(domain.findall('name')) == len(domain.findall('uuid')) == 1 and
                       domain.findtext('name') == old_name and
                       domain.findtext('uuid') == expected_uuid, 'vm-control:rename-identity')
        domain.find('name').text = new_name
    return ET.tostring(root, encoding='unicode')


def same_xml(left, right):
    return ET.canonicalize(left, strip_text=True) == ET.canonicalize(right, strip_text=True)


def acquire_idle(lease):
    """Acquire the existing maintenance locks and attest an idle, off guest."""
    base = runner.baseline
    lease.capture.directory_identity = lease.capture.private_directory()
    lease.compatibility_fd = base.compatibility_lock(lease.directory)
    lock = lease.capture.lock_path
    lease.fd = base.open_controller_lock(lock, vm_uuid=lease.source.uuid)
    base.guest_contract.vm_config.require_online(base.guest_contract.vm_config.selected())
    base.identity(lock, private=True, mode=0o600)
    base.bind_controller(lease.commands, lease.fd, lease.compatibility_fd)
    lease.capture.state = lease.capture.read_state()
    runner.require(lease.capture.state['phase'] == 'finalized', 'baseline:not-finalized')
    lease.capture.require_idle_attempt()
    lease.capture.revalidate(off=True)
    runner.require(lease.source.domain.ID() == -1 and not lease.source.domain.autostart(),
                   'vm-control:rename-requires-idle-off')
    lease.ownership_run = uuid.uuid4().hex
    lease.capture.begin_vm_ownership(lease)
    lease.capture.verify_snapshot(boundary='acquisition')


def rename(lease, new_name):
    """Rename an idle pinned guest and move its provenance under the same lease.

    The destination is a label, never a VM selector. Disk bytes and snapshot
    contents are untouched. Keep a durable rollback record before the first write.
    Guest preparation remains invalidated by subsequent configuration edits.
    """
    base = runner.baseline
    new_name = base.guest_contract.vm_config.validate_name(new_name)
    old_name = base.DOMAIN
    runner.require(new_name != old_name, 'vm-control:rename-same-name')
    old_directory = lease.directory
    destination = old_directory.parent / new_name
    with operation('VM maintenance: rename'):
        base.canonical(old_directory.parent)
        runner.require(not os.path.lexists(destination), 'vm-control:rename-state-exists')
        acquire_idle(lease)
        original_xml = lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE)
        expected_xml = renamed_xml(original_xml, old_name, new_name, lease.source.uuid)
        snapshots = sorted((item.getName(), item.getXMLDesc(0))
                           for item in lease.source.domain.listAllSnapshots(0))
        for _, xml in snapshots:
            renamed_xml(xml, old_name, new_name, lease.source.uuid, snapshot=True)
        record = {'old_name': old_name, 'new_name': new_name, 'domain_uuid': lease.source.uuid,
                  'original_xml': original_xml, 'snapshots': snapshots, 'phase': 'requested'}
        journal_name = 'rename-' + lease.ownership_run + '.json'

        def save_record():
            runner.require(lease.capture.private_directory() == lease.capture.directory_identity,
                           'guard:directory-changed')
            fd, temporary = tempfile.mkstemp(prefix='.rename-', dir=lease.directory)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(base.encode(record))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, lease.directory / journal_name)
            base.sync_directory(lease.directory)

        save_record()
        moved = False
        try:
            lease.capture.revalidate(off=True)
            runner.require(lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE) == original_xml and
                           sorted((item.getName(), item.getXMLDesc(0))
                                  for item in lease.source.domain.listAllSnapshots(0)) == snapshots,
                           'vm-control:rename-source-changed')
            lease.source.domain.rename(new_name, 0)
            base.DOMAIN = new_name
            # Refresh the handle by pinned UUID, never by the new display name.
            lease.source.domain = lease.source.connection.lookupByUUIDString(lease.source.uuid)
            runner.require(lease.source.domain.name() == new_name and lease.source.domain.ID() == -1 and
                           lease.source.domain.UUIDString() == lease.source.uuid and
                           same_xml(lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE), expected_xml),
                           'vm-control:rename-result')
            # libvirt retains historical names inside snapshots and preserves
            # the current domain name on revert. Attest the unchanged metadata;
            # never delete/recreate snapshots to change those historical names.
            runner.require(sorted((item.getName(), item.getXMLDesc(0))
                                  for item in lease.source.domain.listAllSnapshots(0)) == snapshots,
                           'vm-control:rename-snapshot-changed')
            record['phase'] = 'renamed'
            save_record()
            lease.capture.verify_snapshot()
            runner.require(not os.path.lexists(destination), 'vm-control:rename-state-exists')
            os.rename(old_directory, destination)
            moved = True
            lease.directory = lease.capture.directory = destination
            lease.journal = destination / 'system-run.json'
            base.sync_directory(destination.parent)
            lease.capture.revalidate(off=True)
            record['phase'] = 'complete'
            save_record()
        except BaseException:
            # Roll back only this same, still-off UUID. Retain the requested
            # journal if any rollback check fails; never adopt a replacement.
            domain = lease.source.connection.lookupByUUIDString(lease.source.uuid)
            runner.require(domain.UUIDString() == lease.source.uuid and domain.ID() == -1 and
                           domain.name() in (old_name, new_name), 'vm-control:rename-rollback-identity')
            if domain.name() == new_name:
                domain.rename(old_name, 0)
            base.DOMAIN = old_name
            lease.source.domain = lease.source.connection.lookupByUUIDString(lease.source.uuid)
            if moved:
                runner.require(not os.path.lexists(old_directory), 'vm-control:rename-rollback-state-exists')
                os.rename(destination, old_directory)
                lease.directory = lease.capture.directory = old_directory
                lease.journal = old_directory / 'system-run.json'
                base.sync_directory(old_directory.parent)
            runner.require(same_xml(lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE), original_xml),
                           'vm-control:rename-rollback-result')
            lease.capture.verify_snapshot()
            record['phase'] = 'rolled-back'
            save_record()
            raise


def check_identity(source, expected):
    runner.require(source.connection.getURI() == 'qemu:///system' and
                   source.uuid == expected and source.domain.UUIDString() == expected and
                   source.domain.name() == runner.baseline.DOMAIN, 'vm-control:identity-mismatch')


def guest_address(api, domain):
    """Find the guest's SSH address among its leases, which can include stale ones."""
    runner.require(domain.state()[0] == api.VIR_DOMAIN_RUNNING, 'vm-control:guest-is-not-running; use boot')
    interfaces = domain.interfaceAddresses(api.VIR_DOMAIN_INTERFACE_ADDRESSES_SRC_LEASE, 0)
    for lease in (item for interface in interfaces.values() for item in interface.get('addrs', [])):
        if lease['type'] == api.VIR_IP_ADDR_TYPE_IPV4:
            try:
                socket.create_connection((lease['addr'], 22), timeout=5).close()
                return lease['addr']
            except OSError:
                continue
    raise runner.Error('vm-control:no-ssh-answer; use screenshot and send-key')


def execute_manual(source, configured, timeout, command, input_stream):
    """Run a root command in a guest this helper didn't start, keeping its state.

    Sign in as the prepared administrator with the fixture password. This needs
    no maintenance records, snapshot or checkout, so it also works during a run.
    """
    from test_account_password import read_password
    from vm_probe import forward_output, input_payload
    base = runner.baseline
    host_key = base.parse_json((configured.baseline_directory / 'phase.json').read_bytes())['guest'].get('ssh_host_key')
    runner.require(isinstance(host_key, str), 'vm-control:refresh-this-baseline-with-tools/prepare-vm')
    try:
        password = read_password()
    except ValueError as error:
        raise runner.Error(str(error)) from None
    address = guest_address(source.api, source.domain)
    commands = runner.Commands()
    commands.watch_command = ('SSH: root command in a manually started guest', False)
    with tempfile.TemporaryDirectory(prefix='manual-ssh-') as temp:
        askpass = Path(temp) / 'askpass'
        reader = str(Path(__file__).with_name('test_account_password.py'))
        askpass.write_text('#!/usr/bin/python3 -IB\nfrom runpy import run_path\n'
                           f'print(run_path({reader!r})["read_password"]())\n')
        askpass.chmod(0o700)
        known_hosts = Path(temp) / 'known-hosts'
        known_hosts.write_text(f'{address} {base.ssh_host_public_key(host_key)}\n')
        # Prepared guests require sudo's password. -k makes sudo read it even
        # with a cached credential, so the first line never reaches the command.
        commands.run([
            '/usr/bin/env', 'SSH_ASKPASS=' + str(askpass), 'SSH_ASKPASS_REQUIRE=force',
            '/usr/bin/ssh', '-T', '-F', '/dev/null',
            '-o', 'PreferredAuthentications=password', '-o', 'NumberOfPasswordPrompts=1',
            '-o', 'StrictHostKeyChecking=yes', '-o', 'UpdateHostKeys=no',
            '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'UserKnownHostsFile=' + str(known_hosts),
            '-o', 'ConnectTimeout=5', '-l', base.guest_contract.DIAGNOSTIC_USER, '--', address,
            shlex.join(['/usr/bin/sudo', '-k', '-S', '-p', '', '--', *command])],
            timeout=timeout, check=False, merge_stderr=False, on_output=forward_output,
            input=password.encode('ascii') + b'\n' + (input_payload() if input_stream else b''))
    return commands.last_returncode


def boot(source, configured):
    """Start, resume or wake the guest in its current state, never restoring it."""
    from vm_pool import checkout
    with checkout(source.uuid):
        runner.baseline.Capture(None, None, None,
                                directory=configured.baseline_directory).require_idle_attempt()
        start = {source.api.VIR_DOMAIN_SHUTOFF: source.domain.create,
                 source.api.VIR_DOMAIN_PAUSED: source.domain.resume,
                 source.api.VIR_DOMAIN_PMSUSPENDED: lambda: source.domain.pMWakeup(0)}.get(source.domain.state()[0])
        runner.require(start is not None, 'vm-control:already-running')
        start()


def owns_instance(lease):
    """Whether the active guest carries the run tag of this helper's own attempt."""
    try:
        run, owner = (runner.baseline.parse_json(path.read_bytes()).get('run')
                      for path in (lease.journal, lease.directory / 'vm-control.json'))
    except FileNotFoundError:
        return False
    return (isinstance(run, str) and run == owner and
            ET.fromstring(lease.source.domain.XMLDesc(0)).findtext('description') == runner.TAG + run)


def send_key(source, keys):
    source.domain.sendKey(source.api.VIR_KEYCODE_SET_LINUX, 100, keys, len(keys), 0)


def screenshot(source, verify=lambda: None):
    directory = Path(tempfile.mkdtemp(prefix='onpc-vm-screen-', dir='/tmp'))
    stream = source.connection.newStream(0)
    try:
        mime = source.domain.screenshot(stream, 0, 0)
        runner.require(mime in ('image/png', 'image/x-portable-pixmap'), 'vm-control:image-format')
        path = directory / ('screen.png' if mime == 'image/png' else 'screen.ppm')
        with path.open('xb') as output:
            def receive(_stream, data, _opaque):
                output.write(data)
                return 0
            stream.recvAll(receive, None)
        stream.finish()
        verify()
        # The caller reads it directly, or with scp from another computer.
        for item in (path, directory):
            os.chown(item, int(os.environ['PKEXEC_UID']), -1)
        print(json.dumps({'host': os.uname().nodename, 'screenshot': str(path)}))
    except BaseException:
        stream.abort()
        raise


def save_owner(lease):
    path = lease.directory / 'vm-control.json'
    data = {'run': lease.state['run'], 'domain_uuid': lease.source.uuid,
            'baseline_sha256': lease.state['baseline_sha256'],
            'snapshot_sha256': hashlib.sha256(lease.source.baseline().encode()).hexdigest()}
    # Persist before the first mutation; retain on all failures for diagnosis.
    fd, temporary = tempfile.mkstemp(prefix='.vm-control-', dir=lease.directory)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(runner.baseline.encode(data))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    runner.baseline.sync_directory(lease.directory)


def resume(lease, *, stopping=False, recovery_instance=None, fixture_maintenance=False):
    """Only adopt this helper's exact recorded instance, never another controller."""
    base = runner.baseline
    lease.capture.directory_identity = lease.capture.private_directory()
    lease.compatibility_fd = base.compatibility_lock(lease.directory)
    lock = lease.capture.lock_path
    lease.fd = base.open_controller_lock(lock, vm_uuid=lease.source.uuid,
                                        compute=not (stopping or recovery_instance is not None))
    if not stopping and recovery_instance is None:
        base.guest_contract.vm_config.require_online(base.guest_contract.vm_config.selected())
    base.identity(lock, private=True, mode=0o600)
    base.bind_controller(lease.commands, lease.fd, lease.compatibility_fd)
    lease.capture.state = lease.capture.read_state()
    runner.require(lease.capture.state['phase'] == 'finalized', 'baseline:not-finalized')
    owner_path = lease.directory / 'vm-control.json'
    for path in (owner_path, lease.journal):
        base.identity(path, private=True, mode=0o600)
    owner = base.parse_json(owner_path.read_bytes())
    state = base.parse_json(lease.journal.read_bytes())
    prestart = ('validated', 'shutdown-requested', 'restore-requested', 'isolated',
                'ssh-bootstrap', 'start-requested')
    interrupted_off = (stopping and isinstance(state, dict) and
                       state.get('phase') in (*prestart, 'cleanup-requested') and
                       state.get('domain_id') is None)
    runner.require(isinstance(state, dict) and set(state) == {
        'schema_version', 'run', 'phase', 'domain_uuid', 'domain_id',
        'original_xml', 'baseline_sha256'} and state['schema_version'] == 1 and
        state['phase'] in (('start-requested',) if recovery_instance is not None else
                          ('running', 'cleanup-requested', 'complete', *prestart) if stopping else ('running',)) and isinstance(state['run'], str) and
        re.fullmatch(r'[0-9a-f]{32}', state['run']) and
        ((state['domain_id'] is None) if recovery_instance is not None else
         (interrupted_off or (type(state['domain_id']) is int and state['domain_id'] >= 0))) and
        state['domain_uuid'] == lease.source.uuid and
        state['baseline_sha256'] == base.baseline_sha256(lease.capture.state, lease.directory),
        'vm-control:journal-identity')
    expected = {key: state[key] for key in ('run', 'domain_uuid', 'baseline_sha256')}
    expected['snapshot_sha256'] = hashlib.sha256(lease.source.baseline().encode()).hexdigest()
    runner.require(owner == expected,
                   'vm-control:not-owned')
    current_id = lease.source.domain.ID()
    # Completion can precede retirement of the maintenance records. That
    # bookkeeping recovery never authorizes touching a running instance.
    runner.require(state['phase'] != 'complete' or current_id == -1,
                   'vm-control:completed-instance-running')
    runner.require(not lease.source.domain.autostart() and
                   (current_id == recovery_instance if recovery_instance is not None else
                    current_id == -1 if interrupted_off else
                    current_id == state['domain_id'] or (stopping and current_id == -1)),
                   'vm-control:instance-replaced-or-off')
    lease.original_xml = state['original_xml']
    runner.require(base.domain_layout(lease.original_xml, lease.source.uuid) ==
                   base.recorded_layout(lease.capture.state['source']['layout']), 'vm-control:original-layout')
    runner.isolated_xml(lease.original_xml, lease.source.uuid, state['run'], graphics_type='vnc')
    lease.state = state
    lease.view.run = state['run']
    lease.view.domain_id = state['domain_id']
    lease.snapshot_xml = lease.source.baseline()
    restored_off = False
    if stopping and current_id == -1:
        active = lease.source.domain.XMLDesc(0)
        runner.require(active == lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE),
                       'vm-control:off-configuration-changed')
        runner.require(state['phase'] != 'complete' or active == lease.original_xml,
                       'vm-control:completed-configuration-changed')
        if active == lease.original_xml:
            lease.view.run = None
            lease.view.domain_id = None
            restored_off = True
        elif ET.fromstring(active).findtext('description') != runner.TAG + state['run']:
            # An online memory restore can finish before its fresh run tag is
            # written. Its private saved record and isolation proof still bind
            # the exact off guest; UUID alone never authorizes recovery.
            runner.require(state['phase'] in ('start-requested', 'cleanup-requested'),
                           'vm-control:off-run-identity')
            from online_snapshot import recover_identity
            lease.view.run = recover_identity(lease)
    if recovery_instance is not None:
        # Check the caller's observed instance against the private snapshot
        # proof. UUID alone cannot authorize recovery or normal start/resume.
        from online_snapshot import recover_identity
        run = recover_identity(lease)
        lease.view.run = run
        lease.view.domain_id = recovery_instance
    elif stopping and current_id >= 0 and (
            ET.fromstring(lease.source.domain.XMLDesc(0)).findtext('description') !=
            runner.TAG + state['run']):
        # Startup persisted this exact instance before fresh run metadata.
        # Saved-memory proof is still mandatory; the recorded ID remains fixed.
        from online_snapshot import recover_identity
        lease.view.run = recover_identity(lease)
    lease.guard(off=stopping and current_id == -1)
    runner.require(lease.capture.verify_snapshot() == lease.capture.state['proof'], 'baseline:changed')
    if stopping or recovery_instance is not None:
        from e2e_watch import begin, attach
        begin(lease)
        if current_id >= 0:
            attach(lease)
    lease.mutated = True
    if recovery_instance is not None:
        lease.state['run'] = lease.view.run
        lease.state['domain_id'] = recovery_instance
        save_owner(lease)
        lease.save('running')
    if not stopping and not fixture_maintenance:
        from fixture_maintenance import invalidate
        invalidate(lease)
    return restored_off


def recover_preparation(lease):
    """Use ordinary owned stop, or exact saved-memory interrupted-start proof."""
    base = runner.baseline
    base.identity(lease.journal, private=True, mode=0o600)
    attempt = base.parse_json(lease.journal.read_bytes())
    instance = lease.source.domain.ID()
    if (isinstance(attempt, dict) and attempt.get('phase') == 'start-requested'
            and attempt.get('domain_id') is None and instance >= 0):
        # resume checks this observed ID again under the lease, together with
        # the exact owner, baseline, private snapshot record and isolation.
        operate(lease, 'recover-online', [instance])
    else:
        operate(lease, 'stop', [])


def operate(lease, action, keys, *, fixture_maintenance=False):
    # All maintenance paths use the same intent scope as transport and leases.
    with operation('VM maintenance: ' + action):
        return _operate(lease, action, keys, fixture_maintenance=fixture_maintenance)


def _operate(lease, action, keys, *, fixture_maintenance=False):
    runner.require(not fixture_maintenance or action == 'start', 'vm-control:arguments')
    recorded_recovery = False
    if action == 'recover-online':
        # This is an explicit caller-observed instance, not ordinary startup
        # recovery. Route non-maintenance test attempts to their own controller;
        # it reacquires the shared lease and validates the journal and snapshot.
        owner_path = lease.directory / 'vm-control.json'
        for path in (lease.journal, owner_path):
            if os.path.lexists(path):
                runner.baseline.identity(path, private=True, mode=0o600)
        attempt = runner.baseline.parse_json(lease.journal.read_bytes())
        owner = (runner.baseline.parse_json(owner_path.read_bytes())
                 if os.path.lexists(owner_path) else None)
        stale_owner = (isinstance(owner, dict) and set(owner) == {
            'run', 'domain_uuid', 'baseline_sha256', 'snapshot_sha256'} and
            isinstance(owner['run'], str) and re.fullmatch(r'[0-9a-f]{32}', owner['run']) and
            isinstance(attempt, dict) and owner['run'] != attempt.get('run'))
        if owner is None or stale_owner:
            lease.recover_graphical_cleanup(recovery_instance=keys[0])
            return
        # Explicit recovery may also retire a fully recorded maintenance
        # instance whose SSH credentials are no longer available. Its original
        # run/instance proof remains mandatory; ordinary stop still uses SSH.
        recorded_recovery = (isinstance(attempt, dict) and
                             attempt.get('phase') in ('running', 'cleanup-requested'))
        if recorded_recovery:
            runner.require(attempt.get('domain_id') == keys[0] and
                           lease.source.domain.ID() == keys[0],
                           'vm-control:instance-replaced-or-off')
    if action in ('start', 'reset'):
        lease.__enter__()
        # Don't shut down an existing manually started VM to claim ownership.
        if lease.source.domain.ID() != -1:
            lease.save('complete')  # No mutation occurred; do not strand the journal.
            raise runner.Error('vm-control:already-running')
        save_owner(lease)
        lease.prepare()
        if action == 'start':
            from vm_probe import prepare_maintenance_transport
            prepare_maintenance_transport(lease)
            lease.watch_detached = True
            lease.start()
            if fixture_maintenance:
                from fixture_maintenance import initialize
                initialize(lease)
        else:
            lease.finish()
        return
    restored_off = resume(lease, stopping=action == 'stop' or recorded_recovery,
                          recovery_instance=keys[0] if action == 'recover-online' and
                          not recorded_recovery else None,
                          fixture_maintenance=action == 'screenshot')
    lease.guard(off=restored_off)
    if action == 'recover-online':
        if recorded_recovery:
            runner.require(lease.view.run == lease.state['run'] and
                           lease.source.domain.ID() == keys[0],
                           'vm-control:instance-replaced-or-off')
        lease.stop_by_restore()
        lease.finish()
    elif action == 'stop':
        if restored_off:
            # The recorded instance is gone and its original configuration is
            # already restored. Audit the guest before clearing the journal;
            # no shutdown, snapshot revert or domain definition is authorized.
            runner.require(lease.inspect(Path(lease.capture.state['source']['layout']['disk']),
                lease.capture.state['script_digest']) == lease.capture.state['guest'],
                'recovery:guest-changed')
            lease.guard(off=True)
            runner.require(lease.source.domain.ID() == -1 and
                lease.source.domain.XMLDesc(0) == lease.original_xml and
                lease.source.domain.XMLDesc(lease.source.api.VIR_DOMAIN_XML_INACTIVE) ==
                lease.original_xml, 'vm-control:off-configuration-changed')
            if lease.state['phase'] != 'complete':
                lease.save('complete')
        else:
            if lease.view.run != lease.state['run']:
                lease.stop_by_restore()
            elif not lease.view.snapshot()[1]:
                from vm_probe import connect
                connect(lease)
            lease.finish()
    elif action == 'reboot':
        from vm_probe import connect
        connect(lease).reboot()
    elif action == 'send-key':
        send_key(lease.source, keys)
        lease.guard()
    elif action == 'screenshot':
        screenshot(lease.source, lease.guard)
    else:
        raise runner.Error('vm-control:invalid-operation')
    if action in ('stop', 'recover-online'):
        from fixture_live_refresh_qualification import cleanup_checkpoint
        from fixture_maintenance import cleanup
        cleanup_checkpoint(lease)
        cleanup(lease)


def main(argv=None):
    argv, _ = runner.baseline.guest_contract.vm_config.extract(sys.argv[1:] if argv is None else argv)
    probe = None
    if argv[2:3] == ['exec'] and argv[:1] == ['--expected-uuid']:
        boundary = 2
        # The dispatcher supplies only the fixed UUID prefix before exec.
        probe = runner.baseline.guest_contract.vm_config.guest_command_arguments(argv[boundary + 1:])
        argv = argv[:boundary] + ['exec']
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--vm', help='required configured VM name or ID (validated before parsing)')
    runner.baseline.guest_contract.vm_config.add_host_argument(parser)
    parser.add_argument('--expected-uuid', required=True)
    parser.add_argument('action', choices=('status', 'xml', 'snapshots', 'boot', 'start', 'stop', 'reset',
                                          'reboot', 'send-key', 'screenshot', 'recover-online', 'rename', 'rename-disk', 'exec', 'sync-fixtures',
                                          'reproduce-gdm-denial', 'reproduce-kiosk-entry', 'reproduce-kiosk-refusal', 'reproduce-kiosk-approval', 'probe-kiosk-approval',
                                          'reproduce-kiosk-preferences', 'reproduce-natural-reminder', 'probe-vt6-input', 'probe-vt6-reboot-input', 'probe-vt6-authentication',
                                          'reproduce-station-shortcuts',
                                          'reproduce-baseline-app-effects',
                                          'reproduce-baseline-auth-pause',
                                          'reproduce-baseline-restoration', 'reproduce-remove-selected', 'reproduce-remove-last-child', 'reproduce-ineligible-approver', 'probe-ineligible-approver',
                                          'probe-kiosk-latency', 'probe-kiosk-prompt-latency',
                                          'reproduce-lock-denial',
                                          'reproduce-retained-entry', 'reproduce-second-parent', 'probe-lock-curtain', 'probe-lock-time-denial',
                                          'reproduce-revoke-cancel', 'probe-revoke-balances',
                                          'reproduce-delayed-approval',
                                          'reproduce-countdown-minutes',
                                          'reproduce-pending-overlay-lock', 'probe-pending-overlay-lock',
                                          'reproduce-pending-overlay-switch', 'probe-pending-overlay-switch',
                                          'reproduce-jordan-daily-access', 'probe-lunar-launch-quit', 'reproduce-lunar-access', 'probe-minecraft-close',
                                          'reproduce-natural-expiry', 'reproduce-fullscreen-return', 'probe-fullscreen-return', 'reproduce-fullscreen-request',
                                          'reproduce-rest-of-day',
                                          'reproduce-natural-access',
                                          'reproduce-countdown-grant',
                                          'reproduce-suspend-active-grant',
                                          'reproduce-suspend-expired-grant',
                                          'reproduce-countdown-resume',
                                          'reproduce-panel-language',
                                          'reproduce-retained-unlock',
                                          'reproduce-retained-app-visits',
                                          'probe-retained-app-launch',
                                          'reproduce-transfer-refusal', 'probe-transfer-refusal',
                                          'reproduce-riley-native-grid', 'probe-riley-native-grid',
                                          'reproduce-snap-grid', 'reproduce-flatpak-grid', 'reproduce-flatpak-temporary-access', 'reproduce-native-temporary-access', 'reproduce-native-desktop-access', 'probe-native-temporary-access', 'reproduce-flatpak-command', 'probe-flatpak-command',
                                          'reproduce-update-no-action', 'reproduce-policy-legend',
                                          'reproduce-native-denial', 'reproduce-native-files', 'reproduce-native-desktop', 'reproduce-native-desktop-new-window', 'probe-native-desktop-new-window', 'reproduce-versioned-appimage-assets', 'reproduce-grant-logout', 'reproduce-match-editor',
                                          'reproduce-app-rule-return', 'reproduce-revocation-return', 'reproduce-overlay-lock-case',
                                          'probe-app-rule-return',
                                          'reproduce-overlay-activity', 'probe-overlay-activity',
                                          'reproduce-overlay-return', 'reproduce-panel-request', 'probe-panel-request',
                                          'reproduce-system-graphical-expiry',
                                          'reproduce-app-restart-choices', 'probe-app-restart-choices',
                                          'reproduce-reboot-context', 'reproduce-expired-sign-out', 'reproduce-daily-soft-balance',
                                          'reproduce-remembered-return', 'probe-remembered-return',
                                          'repeat-remembered-return', 'enter-remembered-return'))
    parser.add_argument('keys', nargs='*', type=int)
    parser.add_argument('--new-name')
    parser.add_argument('--fixture-maintenance', action='store_true')
    parser.add_argument('--fixture-selection')
    args = parser.parse_args(argv)
    source = lease = connection = None
    try:
        runner.require(os.geteuid() == os.getegid() == 0 and
                       Path.cwd() == runner.ROOT == runner.baseline.guest_contract.CHECKOUT,
                       'vm-control:root-checkout-required')
        if args.action not in ('stop', 'recover-online'):
            runner.baseline.guest_contract.vm_config.require_online(
                runner.baseline.guest_contract.vm_config.selected())
        runner.require(re.fullmatch(r'[0-9a-f-]{36}', args.expected_uuid) and
                       ((args.action == 'send-key' and 1 <= len(args.keys) <= 16 and
                         all(1 <= key <= 255 for key in args.keys)) or
                        (args.action == 'recover-online' and len(args.keys) == 1 and args.keys[0] > 0) or
                        (args.action in ('probe-kiosk-latency', 'probe-kiosk-prompt-latency') and len(args.keys) <= 2
                         and (not args.keys or 1 <= args.keys[0] <= 10)
                         and (len(args.keys) < 2 or args.keys[1] in (0, 1))) or
                        (args.action not in ('send-key', 'recover-online', 'probe-kiosk-latency', 'probe-kiosk-prompt-latency')
                         and not args.keys)), 'vm-control:arguments')
        runner.require((args.action == 'rename') == (args.new_name is not None), 'vm-control:arguments')
        runner.require(args.action != 'exec' or probe is not None, 'vm-control:arguments')
        runner.require(not args.fixture_maintenance or args.action == 'start', 'vm-control:arguments')
        runner.require((args.action in ('sync-fixtures', 'reproduce-baseline-restoration', 'reproduce-remove-selected', 'reproduce-remove-last-child', 'reproduce-ineligible-approver',
                                       'reproduce-natural-access', 'reproduce-natural-expiry', 'reproduce-natural-reminder', 'reproduce-fullscreen-return', 'reproduce-fullscreen-request', 'reproduce-rest-of-day', 'reproduce-countdown-grant',
                                       'reproduce-suspend-active-grant',
                                       'reproduce-suspend-expired-grant',
                                       'reproduce-overlay-activity', 'reproduce-overlay-return',
                                       'reproduce-system-graphical-expiry', 'reproduce-native-denial', 'reproduce-native-files', 'reproduce-native-desktop', 'reproduce-native-desktop-new-window', 'reproduce-versioned-appimage-assets', 'reproduce-grant-logout',
                                       'reproduce-match-editor', 'reproduce-policy-legend', 'reproduce-app-rule-return', 'reproduce-revocation-return', 'reproduce-overlay-lock-case',
                                       'reproduce-panel-request', 'reproduce-app-restart-choices',
                                       'reproduce-reboot-context', 'reproduce-flatpak-grid', 'reproduce-flatpak-temporary-access', 'reproduce-native-temporary-access', 'reproduce-native-desktop-access',
                                       'reproduce-expired-sign-out', 'reproduce-daily-soft-balance', 'reproduce-lunar-access'))
                       == (args.fixture_selection is not None),
                       'vm-control:arguments')
        if args.new_name is not None:
            runner.baseline.guest_contract.vm_config.validate_name(args.new_name)
        fixture_selection = None
        if args.fixture_selection is not None:
            from tools import fixture_execution, fixture_provision
            fixture_selection = fixture_execution.Selection.from_record(
                json.loads(args.fixture_selection)).record()
            runner.require(fixture_selection['target'] in ('ubuntu', 'fedora'), 'vm-control:fixture-target')
            fixture_provision.authenticated_bundle(fixture_selection)
        os.umask(0o077)
        from watch_activity import event
        event('Maintenance: ' + args.action)
        api = importlib.import_module('libvirt')
        if args.action in ('status', 'xml', 'snapshots'):
            with operation('VM maintenance: ' + args.action):
                connection = api.openReadOnly('qemu:///system')
                domain = connection.lookupByUUIDString(args.expected_uuid)
                runner.require(connection.getURI() == 'qemu:///system' and
                               domain.UUIDString() == args.expected_uuid and
                               domain.name() == runner.baseline.DOMAIN, 'vm-control:identity-mismatch')
                print(json.dumps([{'name': item.getName(), 'xml': item.getXMLDesc(0)}
                                  for item in domain.listAllSnapshots(0)])
                      if args.action == 'snapshots' else domain.XMLDesc(0) if args.action == 'xml' else
                      json.dumps({'state': domain.state()[0], 'id': domain.ID(),
                                  'scope': 'pinned-test-vm'}))
            event('Maintenance: ' + args.action + ' complete')
            return 0
        api.virEventRegisterDefaultImpl()
        def events():
            while True:
                api.virEventRunDefaultImpl()
        threading.Thread(target=events, daemon=True).start()
        guestfs = importlib.import_module('guestfs')
        source = runner.baseline.LibvirtSource(api)
        check_identity(source, args.expected_uuid)
        commands = runner.Commands()
        from tools.test_storage import scratch_directory
        commands.directory = Path(tempfile.mkdtemp(prefix='onpc-vm-control-', dir=scratch_directory()))
        lease = runner.Lease(source, commands,
                             lambda disk, digest: runner.baseline.inspect_guest(guestfs, disk, digest),
                             graphics_type='vnc')
        print('vm-control: validated operation starting', file=sys.stderr, flush=True)
        configured = runner.baseline.guest_contract.vm_config.selected()
        if args.action == 'boot':
            boot(source, configured)
            return 0
        if args.action in ('exec', 'screenshot', 'send-key') and not owns_instance(lease):
            with operation('Controlling the running guest: ' + args.action):
                if args.action == 'exec':
                    from live_vm_probe import execute_held
                    status = execute_held(source.uuid, *probe)
                    if status is None:
                        status = execute_manual(source, configured, *probe)
                else:
                    status = screenshot(source) if args.action == 'screenshot' else send_key(source, args.keys)
            event('Maintenance: ' + args.action + ' complete')
            return status or 0
        if args.action == 'rename':
            rename(lease, args.new_name)
        elif args.action == 'rename-disk':
            from vm_disk_rename import rename_disk
            rename_disk(lease)
        elif args.action in ('reproduce-rest-of-day', 'reproduce-ineligible-approver', 'reproduce-remove-selected', 'reproduce-remove-last-child', 'reproduce-baseline-restoration', 'reproduce-natural-access', 'reproduce-natural-expiry', 'reproduce-natural-reminder',
                             'reproduce-countdown-grant', 'reproduce-suspend-active-grant', 'reproduce-suspend-expired-grant', 'reproduce-overlay-activity', 'reproduce-overlay-return',
                             'reproduce-system-graphical-expiry', 'reproduce-grant-logout',
                             'reproduce-app-rule-return', 'reproduce-revocation-return', 'reproduce-overlay-lock-case', 'reproduce-panel-request',
                             'reproduce-app-restart-choices', 'reproduce-reboot-context',
                             'reproduce-flatpak-grid', 'reproduce-flatpak-temporary-access', 'reproduce-native-temporary-access', 'reproduce-native-desktop-access', 'reproduce-expired-sign-out',
                             'reproduce-daily-soft-balance', 'reproduce-fullscreen-return', 'reproduce-fullscreen-request'):
            from vm_probe import (reproduce_rest_of_day, reproduce_ineligible_approver, reproduce_remove_selected, reproduce_remove_last_child, reproduce_baseline_restoration, reproduce_natural_access, reproduce_natural_expiry, reproduce_natural_reminder,
                                  reproduce_countdown_grant, reproduce_suspend_active_grant, reproduce_suspend_expired_grant, reproduce_overlay_activity, reproduce_overlay_return,
                                  reproduce_system_graphical_expiry, reproduce_grant_logout,
                                  reproduce_app_rule_return, reproduce_revocation_return, reproduce_overlay_lock_case, reproduce_panel_request,
                                  reproduce_app_restart_choices, reproduce_reboot_context,
                                  reproduce_flatpak_grid, reproduce_flatpak_temporary_access, reproduce_native_temporary_access, reproduce_native_desktop_access, reproduce_expired_sign_out,
                                  reproduce_daily_soft_balance, reproduce_fullscreen_return, reproduce_fullscreen_request)
            resume(lease)
            try:
                reproduce = {'reproduce-rest-of-day': reproduce_rest_of_day,
                             'reproduce-ineligible-approver': reproduce_ineligible_approver,
                             'reproduce-remove-selected': reproduce_remove_selected,
                             'reproduce-remove-last-child': reproduce_remove_last_child,
                             'reproduce-natural-access': reproduce_natural_access,
                             'reproduce-natural-expiry': reproduce_natural_expiry,
                             'reproduce-natural-reminder': reproduce_natural_reminder,
                             'reproduce-baseline-restoration': reproduce_baseline_restoration,
                             'reproduce-countdown-grant': reproduce_countdown_grant,
                             'reproduce-suspend-active-grant': reproduce_suspend_active_grant,
                             'reproduce-suspend-expired-grant': reproduce_suspend_expired_grant,
                             'reproduce-overlay-activity': reproduce_overlay_activity,
                             'reproduce-overlay-return': reproduce_overlay_return,
                             'reproduce-system-graphical-expiry': reproduce_system_graphical_expiry,
                             'reproduce-grant-logout': reproduce_grant_logout,
                             'reproduce-app-rule-return': reproduce_app_rule_return,
                             'reproduce-revocation-return': reproduce_revocation_return,
                             'reproduce-overlay-lock-case': reproduce_overlay_lock_case,
                             'reproduce-panel-request': reproduce_panel_request,
                             'reproduce-app-restart-choices': reproduce_app_restart_choices,
                             'reproduce-reboot-context': reproduce_reboot_context,
                             'reproduce-flatpak-grid': reproduce_flatpak_grid,
                             'reproduce-flatpak-temporary-access': reproduce_flatpak_temporary_access,
                             'reproduce-native-temporary-access': reproduce_native_temporary_access,
                             'reproduce-native-desktop-access': reproduce_native_desktop_access,
                             'reproduce-expired-sign-out': reproduce_expired_sign_out,
                             'reproduce-daily-soft-balance': reproduce_daily_soft_balance,
                             'reproduce-fullscreen-return': reproduce_fullscreen_return,
                             'reproduce-fullscreen-request': reproduce_fullscreen_request}[args.action]
                reproduce(lease, fixture_selection)
            except BaseException:
                if getattr(lease, 'maintenance_rebind_pending', False):
                    # A rotated but unpublished key cannot support a later SSH
                    # stop. Restore only this already owned instance; never
                    # retry the uncertain rebind or replace its failure.
                    try:
                        lease.stop_by_restore()
                        lease.finish()
                    except BaseException as cleanup_error:
                        print('vm-control: incomplete rebind cleanup failed (' +
                              type(cleanup_error).__name__ + '); preserve controller state',
                              file=sys.stderr, flush=True)
                raise
        elif args.action == 'reproduce-lunar-access':
            from vm_probe import reproduce_lunar_access
            resume(lease)
            reproduce_lunar_access(lease, fixture_selection)
        elif args.action == 'probe-minecraft-close':
            from vm_probe import probe_minecraft_close
            resume(lease)
            probe_minecraft_close(lease)
        elif args.action == 'probe-lunar-launch-quit':
            from vm_probe import probe_lunar_launch_quit
            resume(lease)
            probe_lunar_launch_quit(lease)
        elif args.action == 'probe-native-desktop-new-window':
            from vm_probe import probe_native_desktop_new_window
            resume(lease)
            probe_native_desktop_new_window(lease)
        elif args.action in ('reproduce-native-denial', 'reproduce-native-files', 'reproduce-native-desktop', 'reproduce-native-desktop-new-window', 'reproduce-match-editor', 'reproduce-policy-legend', 'reproduce-versioned-appimage-assets'):
            from vm_probe import reproduce_native_denial, reproduce_native_files, reproduce_native_desktop, reproduce_native_desktop_new_window, reproduce_match_editor, reproduce_policy_legend, reproduce_versioned_appimage_assets
            resume(lease)
            reproduce = {'reproduce-native-denial': reproduce_native_denial,
                         'reproduce-native-files': reproduce_native_files,
                         'reproduce-native-desktop': reproduce_native_desktop,
                         'reproduce-native-desktop-new-window': reproduce_native_desktop_new_window,
                         'reproduce-match-editor': reproduce_match_editor,
                         'reproduce-policy-legend': reproduce_policy_legend,
                         'reproduce-versioned-appimage-assets': reproduce_versioned_appimage_assets}[args.action]
            reproduce(lease, fixture_selection)
        elif args.action in ('reproduce-gdm-denial', 'reproduce-kiosk-entry', 'reproduce-kiosk-refusal', 'reproduce-kiosk-approval',
                             'reproduce-kiosk-preferences',
                             'reproduce-station-shortcuts',
                             'reproduce-baseline-app-effects',
                             'reproduce-baseline-auth-pause',
                             'reproduce-lock-denial', 'reproduce-retained-entry', 'reproduce-second-parent',
                             'reproduce-revoke-cancel',
                             'reproduce-delayed-approval',
                             'reproduce-countdown-minutes',
                             'reproduce-pending-overlay-lock', 'reproduce-pending-overlay-switch',
                             'reproduce-jordan-daily-access',
                             'reproduce-countdown-resume',
                             'reproduce-panel-language',
                             'reproduce-retained-unlock',
                             'reproduce-retained-app-visits',
                             'reproduce-transfer-refusal', 'reproduce-remembered-return', 'repeat-remembered-return',
                             'enter-remembered-return', 'reproduce-riley-native-grid', 'reproduce-snap-grid',
                             'reproduce-flatpak-command', 'reproduce-update-no-action'):
            from vm_probe import (reproduce_gdm_denial, reproduce_lock_denial,
                                  reproduce_retained_entry, reproduce_second_parent, reproduce_transfer_refusal,
                                  reproduce_remembered_return, repeat_remembered_return,
                                  enter_remembered_return, reproduce_riley_native_grid)
            from vm_probe import reproduce_snap_grid, reproduce_flatpak_command
            from vm_probe import reproduce_update_no_action
            from vm_probe import reproduce_retained_app_visits
            from vm_probe import reproduce_revoke_cancel
            from vm_probe import reproduce_delayed_approval
            from vm_probe import reproduce_countdown_minutes, reproduce_countdown_resume
            from vm_probe import reproduce_pending_overlay_lock, reproduce_pending_overlay_switch
            from vm_probe import reproduce_jordan_daily_access
            from vm_probe import reproduce_panel_language
            from vm_probe import reproduce_retained_unlock
            from vm_probe import reproduce_kiosk_entry, reproduce_kiosk_approval, reproduce_kiosk_preferences
            from vm_probe import reproduce_kiosk_refusal
            from vm_probe import reproduce_station_shortcuts
            from vm_probe import reproduce_baseline_app_effects
            from vm_probe import reproduce_baseline_auth_pause
            resume(lease)
            {'reproduce-gdm-denial': reproduce_gdm_denial,
             'reproduce-kiosk-entry': reproduce_kiosk_entry,
             'reproduce-kiosk-refusal': reproduce_kiosk_refusal,
             'reproduce-kiosk-preferences': reproduce_kiosk_preferences,
             'reproduce-station-shortcuts': reproduce_station_shortcuts,
             'reproduce-kiosk-approval': reproduce_kiosk_approval,
             'reproduce-baseline-app-effects': reproduce_baseline_app_effects,
             'reproduce-baseline-auth-pause': reproduce_baseline_auth_pause,
             'reproduce-lock-denial': reproduce_lock_denial,
             'reproduce-retained-entry': reproduce_retained_entry,
             'reproduce-second-parent': reproduce_second_parent,
             'reproduce-revoke-cancel': reproduce_revoke_cancel,
             'reproduce-delayed-approval': reproduce_delayed_approval,
             'reproduce-countdown-minutes': reproduce_countdown_minutes,
             'reproduce-pending-overlay-lock': reproduce_pending_overlay_lock,
             'reproduce-pending-overlay-switch': reproduce_pending_overlay_switch,
             'reproduce-jordan-daily-access': reproduce_jordan_daily_access,
             'reproduce-countdown-resume': reproduce_countdown_resume,
             'reproduce-panel-language': reproduce_panel_language,
             'reproduce-retained-unlock': reproduce_retained_unlock,
             'reproduce-retained-app-visits': reproduce_retained_app_visits,
             'reproduce-transfer-refusal': reproduce_transfer_refusal,
             'reproduce-riley-native-grid': reproduce_riley_native_grid,
             'reproduce-snap-grid': reproduce_snap_grid,
             'reproduce-flatpak-command': reproduce_flatpak_command,
             'reproduce-update-no-action': reproduce_update_no_action,
             'reproduce-remembered-return': reproduce_remembered_return,
             'repeat-remembered-return': repeat_remembered_return,
             'enter-remembered-return': enter_remembered_return}[args.action](lease)
        elif args.action == 'probe-native-temporary-access':
            from vm_probe import probe_native_temporary_access
            resume(lease)
            probe_native_temporary_access(lease)
        elif args.action == 'probe-flatpak-command':
            from vm_probe import probe_flatpak_command
            resume(lease)
            probe_flatpak_command(lease)
        elif args.action == 'sync-fixtures':
            from fixture_maintenance import synchronize
            resume(lease, fixture_maintenance=True)
            receipt = synchronize(lease, fixture_selection)
            print(json.dumps({'fixture_readiness': receipt.binding}, sort_keys=True))
        elif args.action in ('probe-vt6-input', 'probe-vt6-reboot-input', 'probe-vt6-authentication'):
            from vm_probe import probe_vt6_input
            resume(lease)
            probe_vt6_input(lease, reboot=args.action == 'probe-vt6-reboot-input',
                           authenticate=args.action == 'probe-vt6-authentication')
        elif args.action == 'exec':
            from vm_probe import execute
            with operation('Probing the owned guest as root'):
                resume(lease)
                status = (execute(lease, probe[1], probe[0], input_stream=True)
                          if probe[2] else execute(lease, probe[1], probe[0]))
                event('Maintenance: exec complete')
                return status
        elif args.action == 'probe-panel-request':
            from vm_probe import probe_panel_request
            resume(lease)
            probe_panel_request(lease)
        elif args.action == 'probe-app-restart-choices':
            from vm_probe import probe_app_restart_choices
            resume(lease)
            probe_app_restart_choices(lease)
        elif args.action == 'probe-overlay-activity':
            from vm_probe import probe_overlay_activity
            resume(lease)
            probe_overlay_activity(lease)
        elif args.action == 'probe-app-rule-return':
            from vm_probe import probe_app_rule_return
            resume(lease)
            probe_app_rule_return(lease)
        elif args.action == 'probe-lock-curtain':
            from vm_probe import probe_lock_curtain
            resume(lease)
            probe_lock_curtain(lease)
        elif args.action == 'probe-lock-time-denial':
            from vm_probe import probe_lock_time_denial
            resume(lease)
            probe_lock_time_denial(lease)
        elif args.action == 'probe-kiosk-approval':
            from vm_probe import probe_kiosk_approval
            resume(lease)
            probe_kiosk_approval(lease)
        elif args.action == 'probe-pending-overlay-lock':
            from vm_probe import observe_maintenance
            resume(lease)
            observe_maintenance(lease, check='probe_pending_overlay_lock',
                label='pending-overlay-lock-probe',
                intention='Inspecting the child lock screen after pending approval',
                ui_operation='child-lock-curtain')
        elif args.action == 'probe-pending-overlay-switch':
            from vm_probe import observe_maintenance
            resume(lease)
            observe_maintenance(lease, check='probe_pending_overlay_switch',
                label='pending-overlay-switch-probe',
                intention='Reading the child request after returning from Switch User',
                ui_operation='overlay-valid-fraction-soft-read')
        elif args.action == 'probe-kiosk-latency':
            from vm_probe import probe_kiosk_latency
            resume(lease)
            probe_kiosk_latency(lease, args.keys[0] if args.keys else 10,
                                bool(args.keys[1]) if len(args.keys) == 2 else False)
        elif args.action == 'probe-kiosk-prompt-latency':
            from vm_probe import probe_kiosk_prompt_latency
            resume(lease)
            probe_kiosk_prompt_latency(lease, args.keys[0] if args.keys else 10,
                                       bool(args.keys[1]) if len(args.keys) == 2 else False)
        elif args.action == 'probe-retained-app-launch':
            from vm_probe import probe_retained_app_launch
            resume(lease)
            probe_retained_app_launch(lease)
        elif args.action == 'probe-transfer-refusal':
            from vm_probe import probe_transfer_refusal
            resume(lease)
            probe_transfer_refusal(lease)
        elif args.action == 'probe-ineligible-approver':
            from vm_probe import probe_ineligible_approver
            resume(lease)
            probe_ineligible_approver(lease)
        elif args.action == 'probe-riley-native-grid':
            from vm_probe import probe_riley_native_grid
            resume(lease)
            probe_riley_native_grid(lease)
        elif args.action == 'probe-remembered-return':
            from vm_probe import probe_remembered_return
            resume(lease)
            probe_remembered_return(lease)
        elif args.action == 'probe-fullscreen-return':
            from vm_probe import probe_fullscreen_return
            resume(lease)
            probe_fullscreen_return(lease)
        elif args.action == 'probe-revoke-balances':
            from vm_probe import probe_revoke_balances
            resume(lease)
            probe_revoke_balances(lease)
        else:
            operate(lease, args.action, args.keys, fixture_maintenance=args.fixture_maintenance)
        event('Maintenance: ' + args.action + ' complete')
        print('vm-control: operation complete', file=sys.stderr, flush=True)
        return 0
    except (Exception, KeyboardInterrupt) as error:
        # Category and exception class explain failures without libvirt output,
        # account names, key sequences, domain XML or filesystem paths.
        print(f'vm-control: {runner.error_category(error)} ({type(error).__name__}); '
              'preserve controller state for diagnosis', file=sys.stderr)
        return 2
    finally:
        if lease is not None:
            lease.release()
        if source is not None:
            source.close()
        if connection is not None:
            connection.close()


if __name__ == '__main__':
    sys.exit(main())
