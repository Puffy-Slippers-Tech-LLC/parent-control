"""Shared, resumable propagation of pushed launcher commits to configured branches.

Destination edits live in an identity-recorded stash throughout the merge. Conflict
resolution runs unattended in the destination, never in the task's checkout.
"""

import fcntl
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shlex
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))

import detached_launcher as launcher
from agent_adapter import AgentSelection, resolve_profile, resolve_selection
from launcher_git import _operation_selection, fetch_branch_head, git_for_run, git_output, worktree_fingerprint


_held = threading.local()


class RestorationRequired(ValueError):
    """Saved active work still needs the existing restoration resolver."""


class MergeBlocked(ValueError):
    """Git cannot finish this merge alone; every checkout is still unchanged by it."""


class _PushAdvanced(Exception):
    """A checked-out destination has a saved refetch/remerge retry."""


def _synchronization_command(root, run, git):
    """Use the owning public invocation for shared repair attempts too."""
    try:
        record = json.loads((run.parent / 'current.json').read_text())
        if (record.get('run') != run.name or not isinstance(record.get('launcher'), str)
                or not isinstance(record.get('argv'), list)
                or not all(isinstance(arg, str) for arg in record['argv'])):
            return ''
        branch = git(root, 'symbolic-ref', '--quiet', '--short', 'HEAD', check=False)
        selection = ['--branch', branch.stdout.strip()] if not branch.returncode else []
        command = shlex.join(['tools/' + record['launcher'], *selection, *record['argv']])
        return ''.join(char if char.isprintable() else repr(char)[1:-1] for char in command)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ''


@contextmanager
def transaction_lock(root, run, *, git=git_output):
    """One reentrant source-closeout/propagation owner across all worktrees."""
    common = Path(_run(git, root, 'rev-parse', '--path-format=absolute', '--git-common-dir'))
    held = getattr(_held, 'paths', set())
    if str(common) in held:
        yield
        return
    with launcher.lock(common / 'onpc-worktree-propagation.lock') as lock:
        waiting = None
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                try:
                    command = json.loads(os.pread(lock, 128 * 1024, 0)).get('command', '')
                    if not isinstance(command, str):
                        command = ''
                except (ValueError, AttributeError):
                    command = ''
                if waiting != command:
                    label = f' \033[1;94m`{command}`\033[0m' if command else ''
                    print(f'Git: waiting for another launcher{label} '
                          'to finish repository synchronization.', flush=True)
                    waiting = command
                if (run / 'cancel').exists():
                    raise launcher.Stopped()
                time.sleep(0.1)
        try:
            owner = json.dumps({'command': _synchronization_command(root, run, git)}).encode()
            os.pwrite(lock, owner, 0)
            os.ftruncate(lock, len(owner))
            print('Git: repository synchronization lock acquired.', flush=True)
            _held.paths = held | {str(common)}
            yield
        finally:
            _held.paths = held
            os.ftruncate(lock, 0)
    print('Git: repository synchronization lock released.', flush=True)


def configured_targets(root, *, git=git_output, remote_only=False):
    path = root / 'config/environment.json'
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise ValueError('worktree configuration must be a regular file')
    from vm_selection import vm_config
    configured = vm_config.branch_registry(vm_config.read_document(path, validate_agent=False))
    current = _run(git, root, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    source = configured.get(current)
    if not configured:
        return []
    if source is None or Path(source['repo_root']).resolve() != root.resolve():
        raise ValueError('current branch/checkout must match config/environment.json branches')
    records = git(root, 'worktree', 'list', '--porcelain', '-z').stdout.split('\0\0')
    branches = {}
    for record in records:
        fields = dict(field.split(' ', 1) for field in record.split('\0') if ' ' in field)
        if 'branch' in fields and 'worktree' in fields:
            branches[fields['branch'].removeprefix('refs/heads/')] = Path(fields['worktree']).resolve()
    targets = []
    for name, entry in configured.items():
        if git(root, 'check-ref-format', 'refs/heads/' + name, check=False).returncode:
            raise ValueError(f'invalid configured worktree branch: {name}')
        if name == current:
            continue
        if remote_only or entry['host'] != source['host']:
            targets.append(dict(branch=name, remote_target=True))
        elif name not in branches or branches[name] != Path(entry['repo_root']).resolve():
            raise ValueError(f'configured same-host branch needs its registered worktree: {name}')
        else:
            targets.append(dict(path=str(branches[name]), branch=name))
    return targets


def commit_skill_targets(root, *, git=git_output, publishing=False):
    """Freeze source and destination remote identities for skill verification."""
    destinations = configured_targets(root, git=git, remote_only=publishing)
    source = _run(git, root, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    if publishing:
        if source != 'main' or _branch_upstream(git, root, source) != ['origin', 'refs/heads/main']:
            raise ValueError('publishing propagation requires main to track origin/main')
        names = [source, *(target['branch'] for target in destinations)]
        if any(name.startswith('releases/') for name in names):
            raise ValueError('publishing propagation only accepts configured development branches')
        return [dict(branch=name, remote='origin', ref='refs/heads/' + name) for name in names]
    result = []
    for target in [dict(branch=source), *destinations]:
        if (target.get('path') or target['branch'] == source) and not _branch_upstream(
                git, root, target['branch']):
            raise ValueError('checked-out branch needs a configured upstream: ' + target['branch'])
        remote, ref = _remote_destination(git, root, target['branch'])
        result.append(dict(branch=target['branch'], remote=remote, ref=ref,
                           **({'path': target['path']} if 'path' in target else {})))
    return result


def _configured(root, target, git):
    if target.get('pull_only'):
        # The registry itself may be conflicted during a resumed self-pull.
        # Placement was checked before starting; retain checkout/branch identity.
        return (target.get('path') == str(root.resolve())
                and target['branch'] == _run(git, root, 'symbolic-ref', '--short', 'HEAD'))
    for item in configured_targets(root, git=git):
        if item['branch'] == target['branch']:
            return (item.get('remote_target') == target.get('remote_target')
                    and (item.get('remote_target') or item['path'] == target['path']))
    return False


def pull_targets(root, *, git=git_output):
    targets = []
    # configured_targets authenticates the current branch and configured path.
    configured_targets(root, git=git)
    if (root / 'config/environment.json').exists():
        from vm_selection import vm_config
        if vm_config.branch_registry(vm_config.read_document(
                root / 'config/environment.json', validate_agent=False)):
            targets.insert(0, dict(path=str(root.resolve()),
                                  branch=_run(git, root, 'symbolic-ref', '--short', 'HEAD')))
    return [dict(item, pull_only=True) for item in targets]


def pull_at_boundary(root, run, state, *, git=git_output, checkpoint='checkpoint.json', selection=None):
    """Refresh this controller's checkout before new work, never mid-closeout.

    Retain the transaction inside the workflow checkpoint for ordinary recovery.
    The same stash/merge/restore resolver owns both kinds of synchronization.
    """
    git = git_for_run(git, run)
    if not state.get('upstream_pull') and not (root / 'config/environment.json').exists():
        return
    intent = state.get('commit_intent', {})
    if state.get('upstream_pull') and intent.get('commit'):
        # The accepted completion was already committed. Resume its exact
        # close-out before callers parse metadata that its merge may conflict.
        from launcher_git import commit_push_propagate
        commit_push_propagate(root, run, state, intent['paths'], intent['message'], git=git,
                              selection=selection)
        return
    if (state.get('commit_intent') or state.get('pull_intent')
            or state.get('pending_completion') or state.get('pending')
            or state.get('worktree_propagation')):
        return
    _sync_current(root, run, state, git=git, checkpoint=checkpoint, selection=selection)


def _sync_current(root, run, state, *, git, checkpoint='checkpoint.json', selection=None):
    pending = state.setdefault('upstream_pull', {})
    def save():
        launcher.atomic(run / checkpoint, state)
    # Publish the intent before lock acquisition so observers also see waits.
    save()
    print(f'Git: synchronizing checkout {root.name} with its upstream.', flush=True)
    with transaction_lock(root, run, git=git):
        before = _head(git, root)
        commit = pending.get('worktree_propagation', {}).get('commit') or _head(git, root)
        targets = None if pending.get('worktree_propagation') else pull_targets(root, git=git)
        propagate(root, run, pending, commit, git=git, targets=targets,
                  checkpoint=checkpoint, save_state=save, pull=True, selection=selection)
        state.pop('upstream_pull', None)
        save()
        if _head(git, root) != before:
            from launcher_reload import request
            request(run)
    print(f'Git: upstream synchronization complete for {root.name}.', flush=True)


def _remote_destination(git, root, branch):
    """Prefer a local branch's upstream, otherwise require one remote match."""
    upstream = _branch_upstream(git, root, branch)
    if upstream:
        remote, merge = upstream
        if remote == '.' or not merge.startswith('refs/heads/'):
            raise ValueError(f'configured branch needs a remote upstream: {branch}')
        return remote, merge
    matches = []
    for remote in _run(git, root, 'remote').splitlines():
        ref = 'refs/heads/' + branch
        result = git(root, 'ls-remote', '--exit-code', '--heads', remote, ref, check=False)
        if result.returncode == 0:
            matches.append((remote, ref))
        elif result.returncode != 2:
            raise ValueError('could not discover propagation remote: ' + result.stderr.strip())
    if len(matches) != 1:
        raise ValueError(f'configured branch needs one unambiguous remote destination: {branch}')
    return matches[0]


def _branch_upstream(git, root, branch):
    refs = _run(git, root, 'for-each-ref',
                '--format=%(refname)%00%(upstream:remotename)%00%(upstream:remoteref)',
                'refs/heads/' + branch)
    for line in refs.splitlines():
        ref, remote, merge = line.split('\0')
        if ref == 'refs/heads/' + branch and remote:
            return [remote, merge]
    return None


def _prepare_remote(git, root, run, target, commit, save):
    """Retain a detached checkout without creating or moving a local branch."""
    if 'phase' not in target:
        remote, ref = ((target['remote'], target['remote_ref']) if 'remote' in target
                       else _remote_destination(git, root, target['branch']))
        target.update(path=str((run / ('remote-worktree-' + uuid.uuid4().hex)).resolve()),
                      remote=remote, remote_ref=ref,
                      configured_upstream=_branch_upstream(git, root, target['branch']),
                      remote_url=_run(git, root, 'remote', 'get-url', remote),
                      push_url=_run(git, root, 'remote', 'get-url', '--push', remote),
                      phase='remote-fetch')
        save()
    _remote_identity(git, root, target)
    if target['phase'] == 'remote-fetch':
        upstream = fetch_branch_head(git, root, target['remote'], target['remote_ref'])
        contains = git(root, 'merge-base', '--is-ancestor', commit, upstream, check=False)
        if contains.returncode not in (0, 1):
            raise ValueError('could not verify fetched destination ancestry: ' + contains.stderr.strip())
        target.update(upstream_commit=upstream, phase='remote-checkout' if contains.returncode else 'done')
        save()
        if target['phase'] == 'done':
            return
    if not os.path.lexists(target['path']) and target['phase'] != 'remote-remove':
        if target['phase'] != 'remote-checkout':
            # Restart copies the checkpoint, not the old run's bulk output.
            # Only a finished merge with no saved active work is reproducible.
            if (target['phase'] not in ('push', 'drop') or target.get('stash')
                    or target.get('active') or target.get('restored_active')
                    or not target.get('merged_head')):
                raise ValueError('remote propagation checkout is missing during '
                                 + target['phase'] + '; preserve the retained transaction '
                                 'and recover its unfinished work before retrying')
            target.update(resume_phase=target['phase'], checkout_commit=target['merged_head'],
                          phase='remote-checkout')
            target.pop('checkout_identity', None)
        # Never recreate an expired allocation or adopt a replacement checkout.
        target['path'] = str((run / ('remote-worktree-' + uuid.uuid4().hex)).resolve())
        save()
    if target['phase'] == 'remote-checkout':
        destination = Path(target['path'])
        checkout_commit = target.get('checkout_commit', target['upstream_commit'])
        if not os.path.lexists(destination):
            # A successful push may be the only remaining reference to this
            # exact merge after old worktrees expire and Git collects objects.
            if git(root, 'cat-file', '-e', checkout_commit + '^{commit}', check=False).returncode:
                fetch_branch_head(git, root, target['remote'], target['remote_ref'])
            _run(git, root, 'worktree', 'add', '--detach', str(destination), checkout_commit)
        # Also authenticate an add that finished just before interruption.
        _identity(git, destination, target)
        _idle(git, destination)
        _expect_head(git, destination, checkout_commit, 'remote checkout', exact=True)
        if git(destination, 'status', '--porcelain', '--untracked-files=all').stdout:
            raise ValueError('remote propagation checkout contains unexpected active work')
        info = destination.stat()
        if 'resume_phase' in target:
            target['phase'] = target.pop('resume_phase')
            target.pop('checkout_commit')
        else:
            target.update(phase='merge', head=target['upstream_commit'], stash=None, active={},
                          upstream=target['remote'] + '/' + target['remote_ref'].removeprefix('refs/heads/'))
        target['checkout_identity'] = [info.st_dev, info.st_ino]
        save()


def _remote_identity(git, root, target):
    if (_branch_upstream(git, root, target['branch']) != target['configured_upstream']
            or _run(git, root, 'remote', 'get-url', target['remote']) != target['remote_url']
            or _run(git, root, 'remote', 'get-url', '--push', target['remote']) != target['push_url']):
        raise ValueError('worktree propagation remote changed; retained transaction is preserved')


def _refresh_remote(git, destination, target, save, resolve):
    """Resume a rejected remote push without losing either side's commits."""
    _identity(git, destination, target)
    _expect_head(git, destination, target['merged_head'], 'remote push recovery')
    if target['phase'] == 'remote-refetch':
        _idle(git, destination)
        target.update(upstream_commit=fetch_branch_head(git, destination, target['remote'], target['remote_ref']),
                      phase='remote-remerge')
        save()
    _merge(git, destination, target, target['upstream_commit'], resolve)
    target.update(merged_head=_head(git, destination), phase='push')
    save()


def _push_remote(git, destination, target, save, resolve):
    for attempt in range(5):
        _identity(git, destination, target)
        _idle(git, destination)
        _expect_head(git, destination, target['merged_head'], 'remote push')
        head = _head(git, destination)
        result = git(destination, 'push', '--porcelain', target['remote'],
                     head + ':' + target['remote_ref'], check=False)
        if not result.returncode:
            target['pushed_head'] = head
            return
        if not _push_advanced(result):
            raise ValueError(f'worktree propagation {destination}: git push failed: '
                             + (result.stderr or result.stdout).strip())
        target['phase'] = 'remote-refetch'
        save()
        if attempt == 4:
            raise ValueError('remote branch kept advancing during propagation; retained transaction preserved')
        _refresh_remote(git, destination, target, save, resolve)


def _push_advanced(result):
    return any(line.startswith('!\t') and line.endswith(
        ('[rejected] (non-fast-forward)', '[rejected] (fetch first)'))
        for line in result.stdout.splitlines())


def _push_local(git, destination, target, save):
    result = git(destination, 'push', '--porcelain', check=False)
    if not result.returncode:
        return
    if not _push_advanced(result):
        raise ValueError('worktree propagation push failed: ' + (result.stderr or result.stdout).strip())
    _identity(git, destination, target)
    _idle(git, destination)
    _verify_restored(git, destination, target)
    # Active edits were restored before push. Save them again through the same
    # transaction before merging the newly advanced remote. Keep earlier backup
    # identities until this new restoration succeeds, including across restart.
    backups = list(target.get('retired_stashes', []))
    if target.get('stash'):
        backups.append(dict(stash=target['stash'], marker=target['marker'],
                            preserve=bool(target.get('preserve_stash') or target.get('reconciliation'))))
    retry = dict(path=target['path'], branch=target['branch'], upstream=target['upstream'],
                 head=_head(git, destination), phase='stash',
                 marker='onpc-propagation-' + uuid.uuid4().hex,
                 active=_active_snapshot(git, destination), retired_stashes=backups)
    for flag in ('pull_only', 'push_after_pull'):
        if target.get(flag):
            retry[flag] = True
    target.clear()
    target.update(retry)
    save()
    raise _PushAdvanced()


def _run(git, root, *args):
    result = git(root, *args, check=False)
    if result.returncode:
        raise ValueError(f'worktree propagation {root}: git {args[0]} failed: '
                         + (result.stderr or result.stdout).strip())
    return result.stdout.strip()


def _head(git, root):
    return _run(git, root, 'rev-parse', '--verify', 'HEAD')


def _stashes(git, root):
    result = git(root, 'stash', 'list', '--format=%H%x00%gs').stdout
    return [line.split('\0', 1) for line in result.splitlines() if '\0' in line]


def _idle(git, root):
    for name in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply'):
        path = Path(_run(git, root, 'rev-parse', '--git-path', name))
        if (path if path.is_absolute() else root / path).exists():
            raise ValueError(f'worktree propagation found an existing Git operation in {root}: {name}')


def _identity(git, root, target):
    if target.get('remote_target'):
        _remote_identity(git, root, target)
        records = _run(git, root, 'worktree', 'list', '--porcelain', '-z').split('\0\0')
        if (root.is_symlink() or not any('worktree ' + str(root) in record.split('\0')
                                        and 'detached' in record.split('\0') for record in records)):
            raise ValueError('remote propagation checkout identity changed')
        info = root.stat()
        if target.get('checkout_identity', [info.st_dev, info.st_ino]) != [info.st_dev, info.st_ino]:
            raise ValueError('remote propagation checkout identity changed')
        return
    branch = _run(git, root, 'symbolic-ref', '--quiet', '--short', 'HEAD')
    upstream = _run(git, root, 'rev-parse', '--abbrev-ref', '--symbolic-full-name', '@{upstream}')
    if branch != target['branch'] or upstream != target['upstream']:
        raise ValueError('worktree propagation branch/upstream changed; retained stash is preserved')


def _expect_head(git, root, expected, phase, *, exact=False):
    actual = _head(git, root)
    if actual != expected:
        if not exact and git(root, 'merge-base', '--is-ancestor', expected, actual, check=False).returncode == 0:
            print(f'Destination advanced during {phase}; continuing with descendant {actual[:12]}.', flush=True)
            return actual
        raise ValueError(f'destination HEAD changed during {phase}: expected {expected}, found {actual}; '
                         'reconcile the retained transaction before continuing; stash is preserved')
    return actual


def reconcile_destination(root, run, state, head, *, git=git_output, check=False):
    """Explicitly acknowledge reviewed restoration after an external commit.

    The original stash stays available even after close-out. This operation
    changes no Git content and does not infer that a descendant preserved edits.
    The caller holds the inactive launcher's owner lock and retains a backup.
    """
    if (not isinstance(head, str) or len(head) != 40
            or any(character not in '0123456789abcdef' for character in head)):
        raise ValueError('propagation reconciliation needs the full reviewed destination HEAD')
    transaction = state.get('worktree_propagation', {})
    pending = [target for target in transaction.get('targets', []) if target.get('phase') != 'done']
    if len(pending) != 1 or pending[0].get('phase') not in ('restoring', 'push', 'drop'):
        raise ValueError('propagation reconciliation needs one destination awaiting restoration/push')
    target = pending[0]
    destination = Path(target['path'])
    with transaction_lock(root, run, git=git):
        if not _configured(root, target, git):
            raise ValueError('configured destination changed during worktree propagation')
        _identity(git, destination, target)
        _idle(git, destination)
        _expect_head(git, destination, head, 'reviewed propagation reconciliation', exact=True)
        for checkout, ancestor in ((root, transaction['commit']),
                                   (destination, transaction['commit']),
                                   (destination, target['merged_head'])):
            if git(checkout, 'merge-base', '--is-ancestor', ancestor,
                   'HEAD', check=False).returncode:
                raise ValueError('reviewed propagation HEAD must retain the source and destination commits')
        if target.get('stash') and not any(oid == target['stash'] and subject.endswith(target['marker'])
                                         for oid, subject in _stashes(git, destination)):
            raise ValueError('original propagation stash is missing; preserve the transaction')
        if git(destination, 'diff', '--name-only', '--diff-filter=U', '-z').stdout:
            raise ValueError('finish the reviewed stash restoration before reconciliation')
        if target.get('reconciliation', {}).get('reviewed_head', head) != head:
            raise ValueError('reviewed propagation HEAD differs from the retained reconciliation')
        result = dict(destination=str(destination), head=head, stash=target.get('stash'),
                      checked=check, reconciled=not check)
        if not check:
            _identity(git, destination, target)
            _expect_head(git, destination, head, 'reviewed propagation reconciliation', exact=True)
            target.setdefault('reconciliation', dict(previous_head=target['merged_head'],
                previous_phase=target['phase'], reviewed_head=head, stash_preserved=True))
            target.update(merged_head=head, phase='push')
        return result


def _active_snapshot(git, root, paths=None):
    if paths is None:
        paths = set(filter(None, git(root, 'diff', '--no-renames', '--name-only', '-z', 'HEAD').stdout.split('\0')))
        paths.update(filter(None, git(root, 'diff', '--cached', '--no-renames', '--name-only', '-z',
                                      'HEAD').stdout.split('\0')))
        paths.update(filter(None, git(root, 'ls-files', '--others', '--exclude-standard', '-z').stdout.split('\0')))
    paths = sorted(paths)
    if not paths:
        return {}
    entries = git(root, '--literal-pathspecs', 'ls-files', '--stage', '-z', '--', *paths).stdout
    index = {}
    for entry in filter(None, entries.split('\0')):
        metadata, path = entry.split('\t', 1)
        index.setdefault(path, []).append(metadata)
    result = {}
    for path in paths:
        file = root / path
        result[path] = dict(content=worktree_fingerprint(file), index=index.get(path, []),
                           mode=stat.S_IMODE(file.lstat().st_mode) if os.path.lexists(file) else None)
    return result


def _verify_restored(git, root, target, *, reviewed=False):
    """Verify unaffected active work; a retained stash alone is not restoration."""
    if git(root, 'diff', '--name-only', '--diff-filter=U', '-z').stdout:
        raise RestorationRequired('Destination still has unresolved restoration conflicts; preserving its stash')
    head = _expect_head(git, root, target['merged_head'], 'active-work verification')
    if head != target['merged_head']:
        target['preserve_stash'] = True
    changed = set(filter(None, git(root, 'diff', '--no-renames', '--name-only', '-z',
                                  target['head'], head).stdout.split('\0')))
    if reviewed:
        # Older checkpoints can capture an already conflicted index. Resolution
        # cannot reproduce its stages 1/2/3 and also leave a clean index. Treat
        # these paths like overlapping incoming changes only after resolver review;
        # the verified result is pinned below in restored_active for later checks.
        conflicts = {path for path, value in target.get('active', {}).items()
                     if any(entry.rsplit(' ', 1)[-1] in ('1', '2', '3')
                            for entry in value['index'])}
        if conflicts:
            changed.update(conflicts)
            target['preserve_stash'] = True
    expected = {path: value for path, value in target.get('active', {}).items() if path not in changed}
    if not reviewed and head == target.get('restored_head'):
        # Include conflict resolutions too: after their verified checkpoint,
        # an unchanged HEAD cannot explain lost or changed restored work.
        expected.update(target.get('restored_active', {}))
    # Git retains executable bits, but a stash checkout can replace an owner's
    # private 0600 file with the checkout's default 0644 permissions.
    for path, value in expected.items():
        file = root / path
        if (value['content'].startswith('file:') and os.path.lexists(file)
                and stat.S_ISREG(file.lstat().st_mode)
                and worktree_fingerprint(file) == value['content']):
            file.chmod(value['mode'])
    actual = _active_snapshot(git, root, expected)
    mismatches = []
    for path, value in expected.items():
        fields = [field for field in ('content', 'index', 'mode')
                  if actual[path][field] != value[field]]
        if fields:
            mismatches.append(f'{path!r} ({", ".join(fields)})')
    if mismatches:
        target['preserve_stash'] = True
        raise RestorationRequired('Destination active work or staging was not restored: '
                                  + '; '.join(mismatches) + '; preserving current edits and the original stash')


def _merge(git, root, target, incoming, resolve):
    merge = git(root, 'rev-parse', '--verify', 'MERGE_HEAD', check=False)
    if merge.returncode == 0 and merge.stdout.strip() != incoming:
        raise ValueError('worktree propagation encountered an unrelated pending merge')
    if merge.returncode:
        if git(root, 'merge-base', '--is-ancestor', incoming, 'HEAD', check=False).returncode == 0:
            return
        if git(root, 'status', '--porcelain', '--untracked-files=all').stdout:
            raise ValueError('destination changed while its active work was stashed; preserving it')
        result = git(root, 'merge', '--no-edit', '--no-autostash', incoming, check=False)
        if result.returncode and not git(root, 'diff', '--name-only', '--diff-filter=U', '-z').stdout:
            raise ValueError('worktree propagation merge failed: ' + result.stderr.strip())
    if git(root, 'diff', '--name-only', '--diff-filter=U', '-z').stdout:
        before = _head(git, root)
        resolve(root, 'merge', dict(target, incoming=incoming))
        if _head(git, root) != before:
            _expect_head(git, root, before, 'merge conflict resolution')
            target['preserve_stash'] = True
    if git(root, 'diff', '--name-only', '--diff-filter=U', '-z').stdout:
        raise ValueError('automatic worktree resolution left unresolved merge conflicts')
    if git(root, 'rev-parse', '--verify', 'MERGE_HEAD', check=False).returncode == 0:
        _run(git, root, 'commit', '--no-edit')
    if git(root, 'merge-base', '--is-ancestor', incoming, 'HEAD', check=False).returncode:
        raise ValueError('destination does not contain the propagated commit')
    if git(root, 'status', '--porcelain', '--untracked-files=all').stdout:
        raise ValueError('merge left uncommitted changes before stash restoration')


def _merged_tree(git, root, ours, incoming):
    """Merge in the object database, so conflicts never reach a checkout."""
    result = git(root, 'merge-tree', '--write-tree', '--name-only', '--no-messages',
                 ours, incoming, check=False)
    tree, *conflicts = result.stdout.splitlines() or ['']
    if result.returncode == 1:
        raise MergeBlocked(f'merging {incoming} conflicts in: ' + ', '.join(conflicts))
    if result.returncode:
        raise ValueError('git merge-tree failed: ' + result.stderr.strip())
    return tree


def _contains(git, root, commit, head):
    result = git(root, 'merge-base', '--is-ancestor', commit, head, check=False)
    if result.returncode not in (0, 1):
        raise ValueError('could not verify commit ancestry: ' + result.stderr.strip())
    return result.returncode == 0


def merge_and_push(git, root, branch, commit, path=None):
    """Push commit into one branch without stashing, journaling or an agent.

    A checked-out branch merges beside its active edits; Git refuses when they
    overlap. Other branches need no checkout. Repeating this after any failure
    is safe. Raise MergeBlocked for work that needs a resolver.
    """
    remote, ref = _remote_destination(git, root, branch)
    checkout = Path(path) if path else root
    for _ in range(5):
        upstream = fetch_branch_head(git, checkout, remote, ref)
        if path:
            _idle(git, checkout)
            if _run(git, checkout, 'symbolic-ref', '--quiet', '--short', 'HEAD') != branch:
                raise ValueError(f'{checkout} is no longer on branch {branch}')
            for incoming in (upstream, commit):
                if _contains(git, checkout, incoming, 'HEAD'):
                    continue
                _merged_tree(git, checkout, 'HEAD', incoming)
                merged = git(checkout, 'merge', '--no-edit', '--no-autostash', incoming, check=False)
                if merged.returncode:
                    raise MergeBlocked(f'git merge {incoming} refused: '
                                       + (merged.stderr or merged.stdout).strip())
        # Leave unpublished local commits alone once the remote has this commit.
        if _contains(git, checkout, commit, upstream):
            return upstream
        if path:
            head = _head(git, checkout)
        elif _contains(git, root, upstream, commit):
            head = commit
        else:
            tree = _merged_tree(git, root, upstream, commit)
            head = _run(git, root, 'commit-tree', tree, '-p', upstream, '-p', commit,
                        '-m', f"Merge commit '{commit}' into {branch}")
        result = git(checkout, 'push', '--porcelain', remote, head + ':' + ref, check=False)
        if not result.returncode:
            return head
        if not _push_advanced(result):
            raise ValueError('git push failed: ' + (result.stderr or result.stdout).strip())
    raise ValueError(f'{remote} {ref} kept advancing; retry')


def propagate(root, run, state, commit, *, git=git_output, resolve=None,
              targets=None, checkpoint='checkpoint.json', save_state=None, pull=False,
              selection=None):
    """Retry advancing checked-out destinations through the retained transaction."""
    selection = _operation_selection(root, selection)
    for attempt in range(5):
        try:
            return _propagate_once(root, run, state, commit, git=git, resolve=resolve,
                targets=targets, checkpoint=checkpoint, save_state=save_state, pull=pull,
                selection=selection)
        except _PushAdvanced:
            if attempt == 4:
                raise ValueError('remote branch kept advancing during propagation; retained transaction preserved')


def _propagate_once(root, run, state, commit, *, git=git_output, resolve=None,
                    targets=None, checkpoint='checkpoint.json', save_state=None, pull=False,
                    selection=None):
    """Finish every destination before caller grants completion; save each write intent."""
    root, run = Path(root), Path(run)
    transaction = state.get('worktree_propagation')
    if transaction is None:
        targets = configured_targets(root, git=git) if targets is None else targets
        if not targets:
            return
        intent = state.get('commit_intent', {})
        if (not commit or (_head(git, root) != commit
                           and commit not in (intent.get('commit'), intent.get('pushed_head')))):
            raise ValueError('worktree propagation requires the exact pushed completion commit')
        transaction = state['worktree_propagation'] = dict(commit=commit, targets=targets)
        if save_state is not None:
            save_state()
        else:
            launcher.atomic(run / checkpoint, state)
    if (transaction['commit'] != commit
            or git(root, 'merge-base', '--is-ancestor', commit, 'HEAD', check=False).returncode):
        raise ValueError('worktree propagation source commit changed')
    resolve = resolve or (lambda target, phase, details: resolve_conflicts(
        target, run, phase, dict(details, source_root=str(root.resolve()), checkpoint=checkpoint,
                                pull=pull), git=git, selection=selection))
    with transaction_lock(root, run, git=git):
        def save():
            if save_state is not None:
                save_state()
            else:
                launcher.atomic(run / checkpoint, state)
        for target in transaction['targets']:
            if target.get('phase') == 'done':
                continue
            if not _configured(root, target, git):
                raise ValueError('configured destination changed during worktree propagation')
            if 'phase' not in target and not target.get('pull_only'):
                try:
                    merge_and_push(git, root, target['branch'], commit, target.get('path'))
                except MergeBlocked as error:
                    print(f"Propagation to {target['branch']} needs the saved-work transaction: {error}",
                          flush=True)
                else:
                    target['phase'] = 'done'
                    save()
                    print(f"Propagated {commit[:12]} to {target['branch']} and pushed.", flush=True)
                    continue
            if target.get('remote_target'):
                _prepare_remote(git, root, run, target, commit, save)
                if target['phase'] == 'done':
                    continue
            destination = Path(target['path'])
            if target.get('phase') == 'remote-remove':
                _remove_remote(git, root, target)
                target['phase'] = 'done'
                save()
                continue
            if 'phase' not in target:
                _idle(git, destination)
                target.update(phase='stash', head=_head(git, destination),
                    upstream=_run(git, destination, 'rev-parse', '--abbrev-ref',
                                  '--symbolic-full-name', '@{upstream}'),
                    marker='onpc-propagation-' + uuid.uuid4().hex,
                    active=_active_snapshot(git, destination))
                save()
            _identity(git, destination, target)
            if target['phase'] in ('remote-refetch', 'remote-remerge'):
                _refresh_remote(git, destination, target, save, resolve)
            if target['phase'] in ('fetch', 'upstream', 'merge'):
                _expect_head(git, destination, target['head'], 'propagation merge')
            if target['phase'] == 'stash':
                found = [oid for oid, subject in _stashes(git, destination) if subject.endswith(target['marker'])]
                head = _expect_head(git, destination, target['head'], 'propagation stash', exact=bool(found))
                if head != target['head']:
                    # No stash was written, so this transaction has not moved
                    # active work. Resume from the descendant and today's edits.
                    # An existing stash instead retains its exact original base.
                    _idle(git, destination)
                    target.update(head=head, active=_active_snapshot(git, destination))
                    save()
                if not found and git(destination, 'status', '--porcelain', '--untracked-files=all').stdout:
                    _run(git, destination, 'stash', 'push', '-u', '-m', target['marker'])
                    found = [oid for oid, subject in _stashes(git, destination) if subject.endswith(target['marker'])]
                    if len(found) != 1:
                        raise ValueError('could not identify destination active-work stash')
                target.update(stash=found[0] if found else None, phase='fetch')
                save()
            if target['phase'] == 'fetch':
                _run(git, destination, 'fetch')
                target.update(upstream_commit=_run(git, destination, 'rev-parse', '--verify', '@{upstream}'),
                              phase='upstream')
                save()
            if target['phase'] == 'upstream':
                _merge(git, destination, target, target['upstream_commit'], resolve)
                target['phase'] = 'merge'
                save()
            if target['phase'] == 'merge':
                if not target.get('pull_only'):
                    _merge(git, destination, target, commit, resolve)
                target.update(phase='restore', merged_head=_head(git, destination))
                save()
            head = _expect_head(git, destination, target['merged_head'], 'propagation restoration/push')
            advanced = head != target['merged_head']
            if advanced:
                target['preserve_stash'] = True
                save()
            if target['phase'] != 'drop' and target.get('stash') and not any(
                    oid == target['stash'] and subject.endswith(target['marker'])
                    for oid, subject in _stashes(git, destination)):
                raise ValueError('original propagation stash is missing; preserve the transaction')
            _idle(git, destination)
            restoring = target['phase'] in ('restore', 'restoring')
            review = bool(target.get('stash')) and (target['phase'] == 'restoring'
                or advanced and target.get('restored_head') != head)
            if restoring and target.get('stash') and not review:
                target['phase'] = 'restoring'
                save()  # Never blindly reapply a stash after an interrupted write.
                review = bool(git(destination, 'stash', 'apply', '--index', target['stash'], check=False).returncode)
            if review:
                target['phase'] = 'restoring'
                save()  # Descendants and interrupted applications need preservation review.
                resolve(destination, 'restore', target)
                _identity(git, destination, target)
            # A saved phase proves an earlier restoration, not today's files.
            # Recheck even when HEAD is unchanged before pushing or retiring the
            # only recovery copy of active work.
            try:
                _verify_restored(git, destination, target, reviewed=restoring or review)
            except RestorationRequired as error:
                if not target.get('stash') or not any(
                        oid == target['stash'] and subject.endswith(target['marker'])
                        for oid, subject in _stashes(git, destination)):
                    raise
                target['phase'] = 'restoring'
                save()
                resolve(destination, 'restore', dict(target, previous_resolution=str(error)))
                _identity(git, destination, target)
                _verify_restored(git, destination, target, reviewed=True)
                review = True
            if restoring or review:
                target.update(phase='push', restored_head=_head(git, destination),
                              restored_active=_active_snapshot(git, destination, target.get('active', {})))
                save()  # Keep the stash until verified restoration and push are recorded.
            if target['phase'] == 'push':
                _idle(git, destination)
                if target.get('remote_target'):
                    _push_remote(git, destination, target, save, resolve)
                else:
                    if not target.get('pull_only') or target.get('push_after_pull'):
                        _push_local(git, destination, target, save)
                target['phase'] = 'drop'
                save()
            if target['phase'] == 'drop':
                _identity(git, destination, target)
                _verify_restored(git, destination, target)
                head = _expect_head(git, destination, target['merged_head'], 'stash retirement')
                if head != target['merged_head']:
                    target['preserve_stash'] = True
                    save()
                if target.get('preserve_stash') and target.get('stash') and not any(
                        oid == target['stash'] and subject.endswith(target['marker'])
                        for oid, subject in _stashes(git, destination)):
                    raise ValueError('original propagation stash is missing; preserve the transaction')
                for index, (oid, subject) in enumerate(_stashes(git, destination)):
                    if (not target.get('reconciliation') and not target.get('preserve_stash') and oid == target['stash']
                            and subject.endswith(target['marker'])):
                        _run(git, destination, 'stash', 'drop', f'stash@{{{index}}}')
                        break
                for backup in target.get('retired_stashes', []):
                    if backup['preserve']:
                        continue
                    for index, (oid, subject) in enumerate(_stashes(git, destination)):
                        if oid == backup['stash'] and subject.endswith(backup['marker']):
                            _run(git, destination, 'stash', 'drop', f'stash@{{{index}}}')
                            break
                if target.get('remote_target'):
                    target['phase'] = 'remote-remove'
                    save()
                    _remove_remote(git, root, target)
                target['phase'] = 'done'
                save()
            if not target.get('pull_only'):
                print(f"Propagated {commit[:12]} to {target['branch']} and pushed.", flush=True)


def _remove_remote(git, root, target):
    destination = Path(target['path'])
    if os.path.lexists(destination):
        _identity(git, destination, target)
        _idle(git, destination)
        _expect_head(git, destination, target['pushed_head'], 'remote checkout removal', exact=True)
        _run(git, root, 'worktree', 'remove', str(destination))
    elif 'worktree ' + str(destination) in _run(git, root, 'worktree', 'list', '--porcelain').splitlines():
        raise ValueError('remote propagation checkout disappeared before removal')


def resolve_conflicts(root, run, phase, details, *, git=git_output, selection=None):
    """Continue bounded unattended turns instead of asking a developer to merge."""
    details = dict(details)
    selection = _operation_selection(Path(details['source_root']), selection)
    expected = details['merged_head'] if phase == 'restore' else _head(git, root)
    for attempt in range(1, 6):
        _identity(git, root, details)
        if phase == 'restore':
            _idle(git, root)
        _expect_head(git, root, expected, f'{phase} conflict resolution')
        print(f'Automatically resolving {phase} conflicts in {root} (turn {attempt}/5).', flush=True)
        result = _resolve_once(root, run, phase, details, selection=selection)
        # Another owner may have advanced the destination during this turn.
        # Keep descendants; refuse a rewrite before starting another turn.
        _identity(git, root, details)
        if phase == 'restore':
            _idle(git, root)
        _expect_head(git, root, expected, f'{phase} conflict resolution')
        if result.get('status') == 'resolved' and result.get('cleanup_complete') is True:
            if phase == 'restore':
                try:
                    _verify_restored(git, root, details, reviewed=True)
                except RestorationRequired as error:
                    details['previous_resolution'] = str(error)
                    continue
            return
        details['previous_resolution'] = result.get('summary', 'Resolution incomplete.')
    raise ValueError('automatic worktree resolution exhausted its turns; retained stash and transaction preserved')


def _resolve_once(root, run, phase, details, *, selection=None):
    """Use the maintained supervised agent route without a developer question."""
    session = launcher.private_directory(run / 'worktree-resolution')
    # Inspect the previous owned test inventory before reusing this child on
    # another turn or destination. Keep its authenticated checkout for cleanup.
    previous = session / 'propagation-owner.json'
    if previous.exists():
        recorded = launcher._start_record(previous)
        saved = json.loads((run / details.get('checkpoint', 'checkpoint.json')).read_text())
        targets = saved.get('worktree_propagation', {}).get('targets', [])
        targets += saved.get('upstream_pull', {}).get('worktree_propagation', {}).get('targets', [])
        retired = (session / 'nested-closed').exists() and any(
            item.get('remote_target') and item.get('phase') == 'done'
            and item.get('path') == recorded['destination'] for item in targets)
        if not retired:
            launcher.finish_nested(Path(recorded['destination']), session)
    source_info = run.stat()
    owner_info = (run.parent / 'owner').stat()
    owner_record = dict(root=details['source_root'], run=str(run),
        destination=str(root.resolve()), identity=[source_info.st_dev, source_info.st_ino],
        checkpoint=details.get('checkpoint', 'checkpoint.json'),
        pull=details.get('pull', False),
        owner_identity=[owner_info.st_dev, owner_info.st_ino])
    schema = dict(type='object', additionalProperties=False,
        properties=dict(status=dict(type='string', enum=['resolved', 'continue']),
                        summary=dict(type='string'), cleanup_complete=dict(type='boolean')),
        required=['status', 'summary', 'cleanup_complete'])
    (session / 'response.schema.json').write_text(json.dumps(schema))
    (session / 'prompt.txt').write_text(f"""Resolve only this worktree propagation {phase} conflict unattended.
Read destination AGENTS.md and the shared propagation contract in
{details['source_root']}/docs/Execution-Plans.md (the source checkout).
Destination: {root}
Transaction: {json.dumps(details)}
No developer questions or approval waits. Inspect all three Git stages and the
stash's HEAD, index and untracked parents as applicable. Combine the incoming
committed change with the destination's own work, preserving both intentions.
HEAD may have advanced to a descendant since the checkpoint. Preserve those
commits and current edits. Work already included in a later commit is restored;
do not replay it or turn it back into uncommitted changes. Restore unaffected
saved active work and its staging exactly. A recovery stash alone does not prove
restoration; preserve concurrent additions while repairing any reported mismatch.
Never choose ours/theirs wholesale, discard active work, reset/clean, force-push,
change configuration, commit or push. The controller owns merge commits/pushes.
For a merge: edit and stage only conflicted paths, leaving no unmerged entries.
For restore: inspect whether stash apply --index partially ran or completed;
finish restoration exactly once, applying without --index if necessary, resolve
conflicts, and restore the stash's original staged/unstaged distinction, including
partially staged files and untracked files, for work that remains uncommitted.
If the saved checkpoint itself contains unmerged index stages, review and resolve
those paths rather than recreating conflicts. The controller retains the original
stash and pins the reviewed conflict-free contents and staging for later checks.
Never include destination active work in a merge commit or undo another owner's
later commit. Do not drop the recorded stash.
Preserve unrelated files and all other stashes. Check affected combined behavior
with the lowest effective maintained validation. Finish owned cleanup. Return
resolved only after the conflict and restoration work is complete; otherwise
return continue with exact remaining work. No other task or launcher execution.
""")
    (session / 'agent-result.json').unlink(missing_ok=True)
    launcher.atomic(session / 'nested.json', [])
    (session / 'nested-closed').unlink(missing_ok=True)
    with launcher.lock(session / 'owner') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX)
        selected = _operation_selection(Path(details['source_root']), selection).get()
        launcher.durable_json(previous, dict(owner_record, agent_selection=selected.record()))
        command = ['/usr/bin/python3', '-IBu', str(Path(__file__).resolve()),
                   '--resolve', str(root), str(session), str(owner)]
        from test_source import descriptors as source_descriptors
        with subprocess.Popen(command, cwd=root, env=launcher.environment(), stdin=subprocess.PIPE,
                pass_fds=(owner, *launcher.scratch_descriptors(), *source_descriptors()),
                start_new_session=True) as child:
            signalled = False
            while True:
                try:
                    status = child.wait(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    if (run / 'cancel').exists() and not signalled:
                        child.send_signal(signal.SIGTERM)
                        signalled = True
        launcher.finish_nested(root, session)
        if (run / 'cancel').exists():
            raise launcher.Stopped()
        if status:
            raise ValueError('automatic worktree conflict resolver failed; retained stash and transaction preserved')
    return json.loads((session / 'agent-result.json').read_text())


if __name__ == '__main__':
    _, root, session, owner = sys.argv[1:]
    root, session, owner = Path(root), Path(session), int(owner)
    owner_record = launcher._start_record(session / 'propagation-owner.json')
    source_root = Path(owner_record['root'])
    selection = (AgentSelection.from_record(owner_record['agent_selection'], root=source_root)
                 if 'agent_selection' in owner_record else resolve_selection(source_root))
    model, effort = resolve_profile('conflict_resolver', selection=selection)
    command = launcher.agent_command(root, model, effort, session,
        schema=session / 'response.schema.json', selection=selection, logical_tier='conflict_resolver',
        shell_environment=(('ONPC_WORKFLOW_DIRECTORY', str(session)),))
    command.preflight()
    sys.exit(launcher.supervise(root, session, owner, 'agent', command, nested=True))
