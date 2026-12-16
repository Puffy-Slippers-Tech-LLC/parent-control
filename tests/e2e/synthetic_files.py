"""FILE05/FIX04 shared finite commands and task-local qualification."""
import json
import hashlib
import re
import sys
from pathlib import Path

from accessible_ui import work_saved_texts
from download_destination import EXPORT_FILENAME
from private_artifacts import EvidenceError, require
from watch_activity import operation

NATIVE_PROFILES = ('native-space', 'native-comma', 'native-version-next', 'native-version-nonmatch')
DESKTOP_PROFILES = {'native-desktop': 'onpc-child-jordan',
                    'native-desktop-hard': 'onpc-child-jordan',
                    'native-desktop-soft': 'onpc-child-jordan',
                    'native-desktop-riley': 'onpc-child-riley'}
WORK_PROFILES = {'work-jordan': 'onpc-child-jordan', 'work-riley': 'onpc-child-riley'}


class SyntheticFiles:
    def __init__(self, transport, profile='standard', *, expected=None, administrative=False):
        require(type(administrative) is bool and (not administrative or profile in (
            'native-version-next', 'native-version-nonmatch')), 'files:administrative-profile')
        require(profile in ('standard', 'single', 'count', 'sixth', 'maximum', 'oversized', 'total', 'overflow',
                            'name180', 'name181', 'hidden', 'mixed', 'zip', 'save', *DESKTOP_PROFILES, *NATIVE_PROFILES, *WORK_PROFILES),
                'files:profile')
        require((profile in NATIVE_PROFILES and type(expected) is dict
                 and set(expected) == {'source', 'nonmatching'}
                 and all(type(value) is str and len(value) == 64
                         and all(c in '0123456789abcdef' for c in value)
                         for value in expected.values())
                 and expected['source'] != expected['nonmatching'])
                or profile in DESKTOP_PROFILES and type(expected) is dict
                and set(expected) == {'source'} and type(expected['source']) is str
                and len(expected['source']) == 64
                and all(c in '0123456789abcdef' for c in expected['source'])
                or profile not in (*NATIVE_PROFILES, *DESKTOP_PROFILES) and expected is None, 'files:expected')
        self.transport = transport
        self.profile = profile
        self.expected = dict(expected) if expected is not None else None
        self.administrative = administrative
        self.previous = None
        self.failed = False
        self.attempted = set()

    def call(self, name, *, text=None):
        require(text is None or name == 'saved' and self.profile in WORK_PROFILES
                and text in work_saved_texts(self.profile.removeprefix('work-')),
                'files:work-text')
        key = name if text is None else (name, text)
        require(not self.failed and key not in self.attempted, 'files:replay')
        require(name in ('stage', 'read', 'copy', 'rename', 'cleanup', 'change-source')
                or (name == 'saved' and self.profile in WORK_PROFILES)
                or (name in ('saved', 'read-refused', 'read-denied') and self.profile == 'save'), 'files:operation')
        self.attempted.add(key)
        self.failed = True  # Includes interrupted or uncertain transport results.
        with operation('Synthetic fixtures: ' + name):
            value = self._command('read' if name in ('read-refused', 'read-denied') else name,
                                  self.previous if text is None else {'previous': self.previous, 'text': text})
            require(value != {'refused': True}, 'files:guest-refusal')
            if name == 'cleanup':
                require(value == {'absent': True}, 'files:cleanup-result')
                require(self._command('absent', value) == value, 'files:cleanup-readback')
            else:
                # A separate process independently lists, opens and reads bytes.
                readback = self._command('read', value)
                require(readback == value, 'files:independent-readback')
            self.previous = value
        self.failed = False
        return value

    def copy_executable(self, *, source, destination):
        """Stage and compare one finite native copy under this receipt owner."""
        require(self.profile in NATIVE_PROFILES, 'files:profile')
        before = self.call('stage')
        copied = self.call('copy')
        target = Path(destination).name
        require(set(copied['files']) == {source, target}
                and copied['directory'] == before['directory']
                and copied['files'][source] == before['files'][source]
                and copied['files'][source]['sha256'] == copied['files'][target]['sha256']
                and copied['files'][source]['identity'] != copied['files'][target]['identity']
                and copied['destination'] == destination,
                'files:executable-copy-result')
        return copied

    def _command(self, name, previous):
        program = Path(__file__).with_name('synthetic_files_guest.py').read_bytes()
        source = Path(__file__).with_name('download_destination.py').read_text()
        files_source = Path(__file__).with_name('guest_files.py').read_text()
        native_source = (Path(__file__).resolve().parents[1] / 'fixtures/native_assets.py').read_text()
        modules = ('import sys, types\n'
                   'download_destination = types.ModuleType("download_destination")\n'
                   'sys.modules["download_destination"] = download_destination\n'
                   f'exec(compile({source!r}, "download_destination.py", "exec"), '
                   'download_destination.__dict__)\n'
                   'guest_files = types.ModuleType("guest_files")\n'
                   'sys.modules["guest_files"] = guest_files\n'
                   f'exec({files_source!r}, guest_files.__dict__)\n'
                   'native_assets = types.ModuleType("native_assets")\n'
                   'sys.modules["native_assets"] = native_assets\n'
                   f'exec({native_source!r}, native_assets.__dict__)\n')
        program = modules.encode() + program
        if self.profile in WORK_PROFILES:
            work = Path(__file__).resolve().parents[1] / 'fixtures/work_document.py'
            module = ('work_document = types.ModuleType("work_document")\n'
                      'sys.modules["work_document"] = work_document\n'
                      f'exec({work.read_text()!r}, work_document.__dict__)\n')
            program = modules.encode() + module.encode() + Path(__file__).with_name('synthetic_files_guest.py').read_bytes()
        if self.profile in (*NATIVE_PROFILES, *DESKTOP_PROFILES):
            previous = {'expected': self.expected, 'previous': previous}
        raw = self.transport.call([
            *([] if self.administrative else ['/usr/sbin/runuser', '--user',
                WORK_PROFILES[self.profile] if self.profile in WORK_PROFILES else
                DESKTOP_PROFILES[self.profile] if self.profile in DESKTOP_PROFILES else
                'onpc-child-jordan' if self.profile in NATIVE_PROFILES else 'onpc-parent-jamie', '--']),
            '/usr/bin/python3', '-I', '-', name,
            json.dumps(previous, sort_keys=True),
            *([] if self.profile == 'standard' else [self.profile]),
            *(['administrative'] if self.administrative else [])], input=program, timeout=30)
        require(type(raw) is bytes and 0 < len(raw) <= 4096, 'files:output-bound')
        value = json.loads(raw)
        require(type(value) is dict and raw == (json.dumps(value, sort_keys=True) + '\n').encode(),
                'files:output-schema')
        return value


def work_document_actions(*, saves=None):
    """Bind separately declared saves to the same owned receipt controller."""
    saves = saves if saves is not None else {
        'work-' + who + '-saved': (who, None) for who in ('jordan', 'riley')}
    require(type(saves) is dict and all(who in ('jordan', 'riley')
        and (text is None or text in work_saved_texts(who)) for who, text in saves.values()),
        'work:save-bindings')
    def prepare(journey, guard):
        guard()
        require(not hasattr(journey, 'work_files'), 'work:replay')
        journey.work_files = {}
        for who in ('jordan', 'riley'):
            guard()
            files = SyntheticFiles(journey.transport, 'work-' + who)
            journey.work_files[who] = files
            files.call('stage')
        return {'both_documents_prepared': True}

    def saved(who, text):
        def read_saved(journey, guard):
            guard()
            files = journey.work_files[who]
            require(not files.failed, 'work:uncertain-files')
            files.call('saved', text=text)
            peer = journey.work_files['riley' if who == 'jordan' else 'jordan']
            require(peer._command('read', peer.previous) == peer.previous, 'work:peer-changed')
            return {'saved_bytes_matched': True, 'peer_unchanged': True}
        return read_saved

    def cleanup(journey, guard):
        for files in journey.work_files.values():
            guard()
            require(files._command('read', files.previous) == files.previous, 'work:final-content')
            files.call('cleanup')
        return {'owned_documents_removed': True}
    return {'work-prepare': prepare, 'work-cleanup': cleanup,
            **{name: saved(who, text) for name, (who, text) in saves.items()}}


def desktop_entry_actions(*, child='other-child', role='A'):
    """Finite FILE05 desktop-entry binding shared by cases and qualifications."""
    require(child in ('other-child', 'child') and (role == 'A'
            or role in ('H', 'S') and child == 'other-child'), 'files:desktop-child')
    def place(journey, guard):
        guard()
        require(not hasattr(journey, 'desktop_entry_files'), 'files:desktop-replay')
        source = 'fixtures/native-launchers/com.puffyslippers.ONPCTest.' + role + '.desktop'
        controller = SyntheticFiles(journey.transport,
            'native-desktop-hard' if role == 'H' else 'native-desktop-soft' if role == 'S' else
            'native-desktop' if child == 'other-child' else 'native-desktop-riley', expected={
            'source': journey.native_fixtures.receipt['files'][source]['sha256']})
        journey.desktop_entry_files = controller
        before = controller.call('stage')
        copied = controller.call('copy')
        require(copied['source'] == before['source']
                and copied['directory'] == before['directory']
                and copied['sha256'] == before['sha256']
                and copied['file'] is not None and before['file'] is None
                and copied['file'] != copied['source'], 'files:desktop-copy')
        return copied

    def cleanup(journey, guard):
        guard()
        result = journey.desktop_entry_files.call('cleanup')
        del journey.desktop_entry_files
        return result

    return {'desktop-place': place, 'desktop-cleanup': cleanup}


def read_declared_text(transport, receipt, *, attempt, user='onpc-parent-jamie',
                       artifact='synthetic-note'):
    """Inspect the fixed synthetic text through a fresh guarded SSH command."""
    require(type(attempt) is str and attempt and type(transport.config) is dict
            and transport.config.get('run') == attempt, 'text:attempt')
    require(user == 'onpc-parent-jamie' and artifact == 'synthetic-note', 'text:declaration')
    require(type(receipt) is dict and set(receipt) == {'directory', 'files'}
            and type(receipt['files']) is dict and 'Synthetic note.txt' in receipt['files'],
            'text:receipt')
    files = SyntheticFiles(transport)
    with operation('Reading declared synthetic text artifact'):
        result = files._command('open-text', {'receipt': receipt, 'artifact': artifact})
    expected = b'ONPC synthetic attachment\n'
    require(result == {'artifact': artifact, 'matched': True, 'size': len(expected),
                       'sha256': hashlib.sha256(expected).hexdigest()}, 'text:comparison')
    return result


def save_destination_actions():
    """Owned writable/unwritable preparation and independent FILE05 readback."""
    def prepare(journey, guard):
        require(not hasattr(journey, 'save_files'), 'files:save-replay')
        guard()
        journey.save_files = SyntheticFiles(journey.transport, 'save')
        journey.save_files.attempt = journey.transport.config['run']
        return journey.save_files.call('stage')

    def saved(journey, guard):
        guard()
        require(hasattr(journey, 'save_files'), 'files:save-entry')
        result = journey.save_files.call('saved')
        require(set(result['files']) == {EXPORT_FILENAME}, 'files:save-result')
        return result

    def cleanup(journey, guard):
        guard()
        require(hasattr(journey, 'save_files'), 'files:save-entry')
        result = journey.save_files.call('cleanup')
        del journey.save_files
        return result

    return {'save-prepare': prepare, 'save-read': saved, 'save-cleanup': cleanup}


def fixture_actions(profiles, *, stage='chooser-fixtures', cleanup='chooser-cleanup'):
    """Bind declared file sets to one journey, retaining controllers on failure.

    Allocate no paths here: SyntheticFiles owns the finite guest commands and
    identity receipts. Each action guards every set and never retries uncertain
    input; the attempt envelope owns recovery after a failed action.
    """
    require(type(profiles) is tuple and profiles and len(set(profiles)) == len(profiles)
            and all(profile in ('standard', 'single', 'count', 'sixth', 'maximum', 'oversized',
                                'total', 'overflow', 'name180', 'name181', 'hidden', 'mixed')
                    for profile in profiles), 'files:profiles')
    require(stage != cleanup, 'files:action-names')

    def prepare(journey, guard):
        require(not hasattr(journey, 'attachment_files'), 'files:fixture-replay')
        journey.attachment_files = []
        receipts = {}
        for profile in profiles:
            guard()
            files = SyntheticFiles(journey.transport, profile)
            journey.attachment_files.append(files)
            receipts[profile] = files.call('stage')
        return receipts

    def release(journey, guard):
        require(hasattr(journey, 'attachment_files')
                and tuple(files.profile for files in journey.attachment_files) == profiles,
                'files:fixture-entry')
        for files in journey.attachment_files:
            guard()
            require(files.call('cleanup') == {'absent': True}, 'files:cleanup-result')
        return {'owned_cleanup': True}

    return {stage: prepare, cleanup: release}


def change_attachment_source(journey, guard, *, profile='standard'):
    """Mutate the declared source using its existing chooser lifetime owner."""
    require(profile in ('standard', 'single'), 'files:source-profile')
    fixtures = getattr(journey, 'attachment_files', ())
    matches = [files for files in fixtures if files.profile == profile]
    require(len(matches) == 1, 'files:source-entry')
    guard()
    before = matches[0].previous
    changed = matches[0].call('change-source')
    expected = b'ONPC changed synthetic attachment\n'
    source = changed['files']['Synthetic note.txt']
    require(source['size'] == len(expected)
            and source['sha256'] == hashlib.sha256(expected).hexdigest(), 'files:source-content')
    require(changed['directory'] == before['directory']
            and set(changed['files']) == set(before['files'])
            and all(value == before['files'][name] for name, value in changed['files'].items()
                    if name != 'Synthetic note.txt'), 'files:source-unrelated')
    return changed


def qualify_source_change(journey, guard):
    for profile in ('standard', 'single'):
        actions = fixture_actions((profile,))
        actions['chooser-fixtures'](journey, guard)
        files = journey.attachment_files[0]
        receipt = files.previous
        with operation('Checking synthetic source refusal boundaries'):
            require(files._command('probe-source', receipt) == {
                'refused': ['path', 'owner', 'symlink', 'replaced', 'different', 'hardlink'],
                'owned_cleanup': True}, 'files:source-refusals')
            require(files._command('read', receipt) == receipt, 'files:source-preserved')
        changed = change_attachment_source(journey, guard, profile=profile)
        with operation('Checking source replay refusal'):
            require(files._command('change-source', changed) == {'refused': True},
                    'files:source-replay')
            require(files._command('read', changed) == changed, 'files:source-replay-preserved')
        actions['chooser-cleanup'](journey, guard)
        del journey.attachment_files
        guard()
    return {'independent_entries': 2, 'profiles': ['standard', 'single'],
            'exact_changed_content': True, 'wrong_entry_refused': True, 'owned_cleanup': True}


def guest_epoch_ms(transport):
    """The guest's UTC clock, which also stamps its journal, in milliseconds."""
    raw = transport.call(['/usr/bin/date', '-u', '+%s%3N'], timeout=20)
    require(type(raw) is bytes and re.fullmatch(rb'[1-9][0-9]{12}\n', raw), 'zip:sign-in-clock')
    return int(raw)


def match_sign_in_results(rows, attempts):
    """Each submitted attempt's exported record, inside its guest-clock window.

    Rows are the guest's `[service, role, step, outcome, epoch_ms]` projection
    of `sign-in.journal` records within the requested windows; no names.
    """
    require(type(rows) is list and len(rows) <= 24 and all(
        type(row) is list and len(row) == 5 and all(type(value) is str for value in row[:4])
        and type(row[4]) is int and any(start <= row[4] <= end for _result, (start, end) in attempts)
        for row in rows), 'zip:sign-in-rows')
    for result, (start, end) in attempts:
        require(any(tuple(row[:4]) == result and start <= row[4] <= end for row in rows),
                'zip:sign-in-result')
    return {'sign_in_matched': len(attempts)}


def read_declared_zip(transport, receipt, *, attempt, user='onpc-parent-jamie',
                      artifact='synthetic-archive', owner=None, sign_in=()):
    """Read the declared ZIP; return only exact names, sizes and digests.

    A diagnostic export also matches each `sign_in` attempt, given as
    `(service, role, step, outcome)` and a guest `(start, end)` epoch-ms window.
    """
    require(type(sign_in) is tuple and len(sign_in) <= 16 and all(
        type(item) is tuple and len(item) == 2 and type(item[0]) is tuple and len(item[0]) == 4
        and type(item[1]) is tuple and len(item[1]) == 2
        and all(type(value) is int for value in item[1]) and 0 < item[1][0] <= item[1][1]
        for item in sign_in) and (not sign_in or artifact == 'diagnostic-export'), 'zip:sign-in-declaration')
    require(type(attempt) is str and attempt and type(transport.config) is dict
            and transport.config.get('run') == attempt, 'zip:attempt')
    require(user == 'onpc-parent-jamie' and artifact in ('synthetic-archive', 'diagnostic-export'),
            'zip:declaration')
    if artifact == 'diagnostic-export':
        # Bounded diagnostics for a retained Save receipt rejected by FILE08.
        # Emit comparisons only: never receipt contents, paths or identities.
        owner_valid = isinstance(owner, SyntheticFiles)
        print('diagnostic-zip:entry ' + json.dumps({
            'owner_type': owner_valid,
            'transport_matches': owner_valid and owner.transport is transport,
            'save_profile': owner_valid and owner.profile == 'save',
            'owner_ready': owner_valid and not owner.failed,
            'attempt_matches': owner_valid and getattr(owner, 'attempt', None) == attempt,
            'receipt_matches': owner_valid and owner.previous == receipt,
            'saved': owner_valid and 'saved' in owner.attempted,
            'cleanup_absent': owner_valid and 'cleanup' not in owner.attempted,
            'inspect_absent': owner_valid and 'inspect' not in owner.attempted,
            'receipt_fields': type(receipt) is dict and set(receipt) == {
                'directory', 'unwritable', 'baseline', 'created', 'files'},
            'saved_file_set': type(receipt) is dict
                and type(receipt.get('files')) is dict
                and set(receipt['files']) == {EXPORT_FILENAME},
        }, sort_keys=True), file=sys.stderr, flush=True)
        require(isinstance(owner, SyntheticFiles) and owner.transport is transport
                and owner.profile == 'save' and not owner.failed
                and owner.attempt == attempt and owner.previous == receipt
                and 'saved' in owner.attempted and 'cleanup' not in owner.attempted
                and 'inspect' not in owner.attempted,
                'zip:save-owner')
        require(type(receipt) is dict and set(receipt) == {
            'directory', 'unwritable', 'baseline', 'created', 'files'}
            and set(receipt['files']) == {EXPORT_FILENAME}, 'zip:receipt')
        with operation('Inspecting the newly saved diagnostic ZIP'):
            owner.attempted.add('inspect')
            owner.failed = True
            result = owner._command('open-zip', {'receipt': receipt, 'artifact': artifact,
                                                 'windows': [list(window) for _result, window in sign_in]})
        print('diagnostic-zip:decoder-returned', file=sys.stderr, flush=True)
        require(type(result) is dict and set(result) == {'artifact', 'matched', 'members', 'checks'}
                and result['artifact'] == artifact and result['matched'] is True, 'zip:comparison')
        members, checks = result['members'], result['checks']
        require(type(members) is dict and 5 <= len(members) <= 17
                and {'system-info.json', 'broker/', 'child/', 'kiosk/', 'parent/'} <= set(members),
                'zip:comparison')
        from datetime import date
        for name, value in members.items():
            if name not in ('system-info.json', 'broker/', 'child/', 'kiosk/', 'parent/'):
                require(re.fullmatch(r'(broker|child|kiosk|parent)/\d{4}-\d{2}-\d{2}\.log', name),
                        'zip:comparison')
                require(date.fromisoformat(name.split('/')[1][:10]).isoformat()
                        == name.split('/')[1][:10], 'zip:comparison')
            require(type(value) is dict and set(value) == {'size', 'sha256'}
                    and type(value['size']) is int and 0 <= value['size'] <= 16 * 1024 * 1024
                    and type(value['sha256']) is str
                    and re.fullmatch('[0-9a-f]{64}', value['sha256']), 'zip:comparison')
            if name.endswith('/'):
                require(value == {'size': 0, 'sha256': hashlib.sha256(b'').hexdigest()},
                        'zip:comparison')
        require(sum(value['size'] for value in members.values()) <= 16 * 1024 * 1024
                and type(checks) is dict and set(checks) == {
                    'inventory', 'headers', 'system', 'contents', 'records', 'sign_in'}
                and all(checks[key] is True for key in ('inventory', 'headers', 'system', 'contents'))
                and type(checks['records']) is int and 0 <= checks['records'] <= 12000,
                'zip:comparison')
        result = {**result, **match_sign_in_results(checks['sign_in'], sign_in)}
        owner.failed = False
        print('diagnostic-zip:validated', file=sys.stderr, flush=True)
        return result
    require(type(receipt) is dict and set(receipt) == {'directory', 'files'}
            and type(receipt['files']) is dict
            and set(receipt['files']) == {'Synthetic archive.zip'}, 'zip:receipt')
    with operation('Reading declared synthetic ZIP entries and contents'):
        result = SyntheticFiles(transport, 'zip')._command(
            'open-zip', {'receipt': receipt, 'artifact': artifact})
    # Independent consumer expectations, not the producer's byte constants.
    contents = {'empty/': b'', 'note.txt': b'Independent synthetic archive note\n',
                'metadata.json': b'{"kind":"synthetic","version":1}\n'}
    expected = {'artifact': artifact, 'matched': True, 'members': {
        name: {'size': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
        for name, value in contents.items()}}
    require(result == expected, 'zip:comparison')
    return result


def diagnostic_export_actions():
    """Bind FILE08 to the original Save owner, with read-only refusal checks."""
    def inspect(journey, guard):
        guard()
        owner = getattr(journey, 'save_files', None)
        require(isinstance(owner, SyntheticFiles), 'zip:save-owner')
        attempt = journey.transport.config['run']
        for overrides in ({'attempt': attempt + '-wrong'}, {'user': 'onpc-child-alex'},
                          {'artifact': 'unrelated'}, {'owner': None}):
            options = dict(attempt=attempt, artifact='diagnostic-export', owner=owner)
            options.update(overrides)
            try:
                read_declared_zip(journey.transport, owner.previous, **options)
            except EvidenceError:
                pass
            else:
                require(False, 'zip:wrong-entry-accepted')
        require(owner._command('open-zip', {'receipt': owner.previous, 'artifact': 'unrelated',
                                            'windows': []}) == {'refused': True}, 'zip:guest-wrong-entry')
        # Every declared sign-in attempt completed before this export.
        require(not journey.sign_in_started
                and len(journey.sign_in_attempts) == len(journey.sign_in_results), 'zip:sign-in-attempts')
        guard()
        return read_declared_zip(journey.transport, owner.previous, attempt=attempt,
                                 artifact='diagnostic-export', owner=owner,
                                 sign_in=tuple((item['result'], item['window'])
                                               for item in journey.sign_in_attempts))
    def checkpoint(name):
        def preserved(journey, guard):
            guard()
            owner = getattr(journey, 'save_files', None)
            require(isinstance(owner, SyntheticFiles) and owner.previous['files'] == {},
                    'files:preservation-entry')
            previous = owner.previous
            require(owner.call(name) == previous, 'files:export-destination-changed')
            return {'output_absent': True, 'destination_unchanged': True}
        return preserved

    return {**save_destination_actions(), 'diagnostic-inspect': inspect,
            'save-refused-preserved': checkpoint('read-refused'),
            'save-denied-preserved': checkpoint('read-denied')}


def qualify_zip(journey, guard):
    attempt = journey.transport.config['run']
    for _ in range(2):
        guard()
        fixtures = SyntheticFiles(journey.transport, 'zip')
        receipt = fixtures.call('stage')
        read_declared_zip(journey.transport, receipt, attempt=attempt)
        with operation('Checking declared ZIP refusal boundaries'):
            for options in ({'attempt': attempt + '-wrong'},
                            {'attempt': attempt, 'user': 'onpc-child-alex'},
                            {'attempt': attempt, 'artifact': '../synthetic-archive'}):
                try:
                    read_declared_zip(journey.transport, receipt, **options)
                except EvidenceError:
                    pass
                else:
                    require(False, 'zip:controller-wrong-entry')
            for artifact in ('../synthetic-archive', '/synthetic-archive', 'unrelated'):
                require(fixtures._command('open-zip', {'receipt': receipt, 'artifact': artifact})
                        == {'refused': True}, 'zip:wrong-entry')
            require(fixtures._command('probe-zip', receipt) == {
                'refused': ['missing', 'symlink', 'replaced', 'owner', 'malformed', 'duplicate',
                            'unsafe', 'wrong-entry', 'different', 'archive-limit', 'member-limit',
                            'expanded-limit', 'count-limit'],
                'owned_cleanup': True}, 'zip:fault-refusal')
            require(fixtures._command('read', receipt) == receipt, 'zip:fixture-preserved')
        fixtures.call('cleanup')
        guard()
    return {'artifact': 'synthetic-archive', 'exact_entries_and_contents': True,
            'independent_entries': 2, 'wrong_entry_refused': True,
            'fault_matrix_refused': True, 'owned_cleanup': True}


def _qualify_entry(journey, guard):
    guard()
    files = SyntheticFiles(journey.transport)
    staged = files.call('stage')
    require(set(staged['files']) == {'Synthetic note.txt', 'Second note.txt'}, 'files:stage-result')
    files.call('read')
    with operation('Checking synthetic fixture refusal before mutation'):
        for invalid in ('../copy', 'unregistered', 'stage', 'rename'):
            require(files._command(invalid, staged) == {'refused': True}, 'files:refusal')
            require(files._command('read', staged) == staged, 'files:refusal-mutated')
    copied = files.call('copy')
    require(set(copied['files']) == {*staged['files'], 'Synthetic copy.txt'}, 'files:copy-result')
    with operation('Checking duplicate synthetic destination refusal'):
        require(files._command('copy', copied) == {'refused': True}, 'files:duplicate')
        require(files._command('read', copied) == copied, 'files:duplicate-mutated')
    renamed = files.call('rename')
    require(set(renamed['files']) == {*staged['files'], 'Renamed synthetic note.txt'},
            'files:rename-result')
    files.call('cleanup')
    guard()
    return {'profile': 'synthetic-text', 'exact_content_readback': True,
            'invalid_operations_unchanged': True, 'owned_cleanup': True}


def qualify(journey, guard):
    first = _qualify_entry(journey, guard)
    second = _qualify_entry(journey, guard)
    require(first == second, 'files:independent-entry')
    return {**second, 'independent_entries': 2}


def qualify_text(journey, guard):
    """Two independent prepared entries through the same shared reader."""
    attempt = journey.transport.config['run']
    expected = {'artifact': 'synthetic-note', 'matched': True,
                'size': len(b'ONPC synthetic attachment\n'),
                'sha256': hashlib.sha256(b'ONPC synthetic attachment\n').hexdigest()}
    for _ in range(2):
        guard()
        fixtures = SyntheticFiles(journey.transport)
        receipt = fixtures.call('stage')
        require(read_declared_text(journey.transport, receipt, attempt=attempt) == expected,
                'text:valid-entry')
        with operation('Checking declared text refusal boundaries'):
            for options in ({'attempt': attempt + '-wrong'},
                            {'attempt': attempt, 'user': 'onpc-child-alex'},
                            {'attempt': attempt, 'artifact': '../synthetic-note'}):
                try:
                    read_declared_text(journey.transport, receipt, **options)
                except EvidenceError:
                    pass
                else:
                    require(False, 'text:controller-wrong-entry')
            for bad in (
                    {'receipt': receipt, 'artifact': '../synthetic-note'},
                    {'receipt': receipt, 'artifact': '/synthetic-note'},
                    {'receipt': {'directory': [0], 'files': receipt['files']},
                     'artifact': 'synthetic-note'},
                    {'receipt': receipt, 'artifact': 'unrelated'}):
                require(fixtures._command('open-text', bad) == {'refused': True},
                        'text:wrong-entry')
            require(fixtures._command('probe-text', receipt) ==
                    {'refused': ['missing', 'symlink', 'replaced', 'empty', 'different', 'oversized'],
                     'owned_cleanup': True}, 'text:fault-refusal')
            require(fixtures._command('read', receipt) == receipt, 'text:fixture-preserved')
        fixtures.call('cleanup')
        guard()
    return {'artifact': 'synthetic-note', 'exact_content': True,
            'independent_entries': 2, 'wrong_entry_refused': True,
            'fault_matrix_refused': True, 'owned_cleanup': True}
