"""Delete powered-off test VMs with their disks, snapshots, saved state, logs and registry entries."""
import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import newvm
from host_dispatch import tool_host
from vm_selection import SELECTOR_HELP, vm_config

ROOT = newvm.ROOT


def delete(root, document, host, name, disk, state):
    """Remove one confirmed VM through newvm's guarded removal on its own host."""
    newvm.on_vm_host(root, document, tool_host(root, document), host, dict(
        name=name, disk=str(disk), overwrite_uuid=state['uuid'], overwrite_disk=state['disk'],
        remove='delete'))


def registered(root, document, vms, *, yes):
    """Plan the deletion of registered VMs; parts already deleted by hand are fine."""
    resources = newvm.host_resources(root, document, vms)
    rows, work = [], []
    for vm in vms:
        state = resources[vm.host.name][vm.name]
        found = [label for label, key in (('VM', 'uuid'), (f'disk {vm.disk_anchor} and its snapshots', 'disk'))
                 if state[key] is not None]
        rows.append(f'  {vm.name} on {vm.host.name}: ' + ', '.join([*found, 'registry entry']))

        def remove(vm=vm, state=state):
            delete(root, document, vm.host, vm.name, vm.disk_anchor, state)
            print(f'deletevm: removing the registry entry of {vm.name}', flush=True)
            newvm.unregister(root, vm)
        work.append((vm.name, remove))
    if not yes:
        newvm.confirm('Permanently delete these VMs?\n' + '\n'.join(rows))
    return work


def orphans(root, document, vms):
    """Plan the deletion of test VM files that this checkout's registry does not list."""
    owner = tool_host(root, document)
    configured = vm_config.parse_configuration(document)[1].values()
    names = '|'.join(re.escape(profile['name']).replace(re.escape('{id}'), '[1-9][0-9]*')
                     for profile in document['vm_configs'].values() if '{id}' in profile.get('name', ''))
    directories = {host['name']: host.get('virt-manager') for host in document['hosts']}
    rows, work = [], []
    for host in {vm.host.name: vm.host for vm in vms}.values():
        directory = directories[host.name]
        if directory is None:
            raise ValueError(f'Host requires virt-manager configuration: {host.name}')
        found = newvm.on_host(root, owner, host, {'orphans': dict(
            directory=directory, names=names,
            registered=[vm.name for vm in configured if vm.host.name == host.name])})
        for name, state in found['vms'].items():
            parts = [label for label, key in (('VM', 'uuid'), (f'disk {state["path"]}', 'disk'))
                     if state[key] is not None]
            rows.append(f'  {name} on {host.name}: ' + ', '.join(parts))
            work.append((name, lambda host=host, name=name, state=state: delete(
                root, document, host, name, state['path'], state)))
        entries = [*found['state'], *found['logs'], *found['profiles']]
        if found['staging'] or entries:
            names = [name for name in found['state'] if not name.startswith('.')]
            rows += [f'  {name} on {host.name}: saved state and logs' for name in names]
            rows += [f'  {name} on {host.name}: logs' for name in found['logs']]
            rows += [f'  {count} {label} on {host.name}' for count, label in (
                (len(found['state']) - len(names), 'old saved states of replaced or deleted VMs'),
                (len(found['staging']), 'sets of installation files of deleted VMs'),
                (len(found['profiles']), 'AppArmor profiles of deleted VMs')) if count]
            leftovers = dict(directory=directory, staging=found['staging'], entries=entries)
            work.append((f'leftover files on {host.name}', lambda host=host, leftovers=leftovers: newvm.on_host(
                root, owner, host, {'leftovers': leftovers}, wait=True)))
    if rows:
        # Another checkout may still register these names, so a person always reviews them.
        newvm.confirm("Permanently delete these files? They are not in this checkout's registry.\n" +
                      '\n'.join(rows))
    else:
        print('deletevm: no orphaned VM files found', flush=True)
    return work


def run(argv=None):
    parser = argparse.ArgumentParser(prog='deletevm', description=__doc__, allow_abbrev=False)
    parser.add_argument('--vm', metavar='SELECTOR',
                        help='Registered VMs to delete: ' + SELECTOR_HELP.replace(' (default)', ''))
    parser.add_argument('--orphans', action='store_true',
                        help="List test VM files missing from this checkout's registry, then ask whether to "
                             'delete them; use --vmhost to choose the hosts')
    parser.add_argument('--y', action='store_true',
                        help='With --vm, delete without y/n confirmation; use for authorized launcher/session work')
    argv = sys.argv[1:] if argv is None else argv
    args = vm_config.parse_vm_arguments(parser, argv)
    # The shared host filter fills in --vm, so check what the caller typed.
    if (vm_config.extract_selector(argv)[1] is not None) == args.orphans:
        parser.error('choose either --vm or --orphans')
    if args.orphans and args.y:
        parser.error('--orphans always asks for confirmation')
    _, vms = vm_config.execution(args.vm)
    document = vm_config.read_document(ROOT / 'config/environment.json', validate_agent=False)
    work = orphans(ROOT, document, vms) if args.orphans else registered(ROOT, document, vms, yes=args.y)
    failed = False
    for name, remove in work:
        if newvm.INTERRUPTED.is_set():
            raise KeyboardInterrupt
        print(f'deletevm: deleting {name}', flush=True)
        try:
            remove()
        except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
            failed = True
            print(f'\033[31mdeletevm: FAILED: {name}: {error}\033[0m', file=sys.stderr, flush=True)
        else:
            print(f'\033[32mdeletevm: deleted {name}\033[0m', flush=True)
    return int(failed)


def main():
    try:
        return run()
    except KeyboardInterrupt:
        print('deletevm: interrupted', file=sys.stderr)
        return 130
    except (OSError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f'deletevm: {error}', file=sys.stderr)
        return 1
