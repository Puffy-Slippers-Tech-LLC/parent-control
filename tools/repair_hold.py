"""Observe, release and join a test session holding a failed VM."""

import json
from pathlib import Path
import shlex
import time

FLAG = '--repair-hold'
VARIABLE = 'ONPC_TEST_REPAIR_HOLD'
EVENT = 'VM repair hold: '
RECORD = 'repair-hold.json'
RELEASE = 'repair-release'


def requested(run):
    try:
        request = json.loads((run / 'request.json').read_text())
    except FileNotFoundError:
        return False
    return isinstance(request, dict) and request.get('keep_failed_vm') is True


def read(repair_run):
    from watch_output import read_json
    try:
        record = read_json(repair_run / RECORD, limit=1024 * 1024)
    except FileNotFoundError:
        return None
    if (not isinstance(record, dict) or not isinstance(record.get('session'), str)
            or not isinstance(record.get('failure'), dict)):
        raise ValueError('invalid VM repair hold record')
    return record


def current(session):
    hold = read(session)
    if hold is not None and hold['session'] != str(session):
        raise ValueError('VM hold belongs to a different test session')
    return hold


def ready(session):
    from launcher_reload import unaccepted
    hold = current(session)
    if (hold and hold.get('ready') is True and not (session / RELEASE).exists()
            and not (session / 'cancel').exists() and unaccepted(session) is None):
        return hold


def instructions(session, hold):
    from vm_selection import vm_config
    from watch_output import read_json
    record = read_json(session.parent / 'current.json')
    if record.get('run') != session.name:
        raise ValueError('test session changed, check tools/run-tests --status')
    _, selector = vm_config.extract_selector(record['argv'])
    failure = hold['failure']
    vm = failure['vm']
    probe = shlex.join(['tools/test-vm', '--vm', vm, 'exec', '--', 'journalctl', '-b', '-n', '80', '--no-pager'])
    release = shlex.join(['tools/run-tests', *(['--vm', selector] if selector else []), '--release'])
    case = failure['case'] or 'setup or enclosing operation'
    return (f"FAILED and held live on {vm} ({failure['category']} {case}).\n"
            f"Probe and try the fix on this guest now. Example command\n  {probe}\n"
            f"Then wait for cleanup with\n  {release}\n"
            "Run the original selection cleanly to verify the fix.")


def release(root, hold, *, join=False):
    from detached_launcher import busy, lock, private_directory
    from test_storage import directory

    session = Path(hold['session'])
    base = directory('sessions', root=root)
    if (session.parent != base and not (session.parent.parent == base
            and session.parent.name.startswith('vm-'))):
        raise ValueError('repair hold belongs to another test session')
    if len(session.name) != 32 or any(c not in '0123456789abcdef' for c in session.name):
        raise ValueError('invalid repair hold session')
    if not session.exists():
        return  # A completed session may have been retired.
    private_directory(session)
    with lock(session / 'owner') as owner:
        if busy(owner):
            (session / RELEASE).touch(mode=0o600)
        if join:
            while busy(owner):
                time.sleep(.1)
