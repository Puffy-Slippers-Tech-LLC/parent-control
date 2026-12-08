"""Product-version gates, submission and independent monitoring for each release target.

Every configured target (each Ubuntu release and Fedora chroot) is its own
release. A local or pre-submission failure stops all of them; once submitted,
a service-side result for one target never changes another's.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import time
from urllib.error import HTTPError, URLError
from xml.etree.ElementTree import ParseError

from tools import build_targets
from . import copr


DEB_ATTEMPT_PHASES = {'upload-started', 'published', 'complete'}


def targets():
    return {target.name: target for target in build_targets.configured(Path(__file__).resolve().parents[2])}


def deb_status(product, record, p, target):
    entries = [item for item in p.sources() if item['distro_series_link'] == p.UBUNTU + target.series
               and re.fullmatch(re.escape(product) + r'\+ppa[1-9][0-9]*~ubuntu' + re.escape(target.version) + r'\.1',
                                item['source_package_version'])]
    if entries:
        versions = sorted({item['source_package_version'] for item in entries},
                          key=p.publication_version_key, reverse=True)
        observations = {}
        # An indexed product remains published even if a later rebuild failed.
        for version in versions:
            progress = {}
            try:
                binary = p.published_binary(version, progress=progress)
            except ValueError as error:
                observations[version] = error
            else:
                if binary:
                    record['published_version'] = version
                    record.setdefault('version', version)
                    return 'published', 'source, build, binary, index and checksum verified'
                observations[version] = progress['detail']
        attempted = record.get('phase') in DEB_ATTEMPT_PHASES
        version = record['version'] if attempted else versions[0]
        if version not in observations:
            return 'uncertain', 'recorded DEB revision is not listed; monitoring without resubmitting'
        record.update(version=version, phase='upload-started')
        detail = observations[version]
        if isinstance(detail, ValueError):
            raise detail
        return 'pending', detail
    if record.get('phase') in DEB_ATTEMPT_PHASES:
        return 'uncertain', 'recorded upload is not listed; monitoring without resubmitting'
    return 'absent', 'no submission for this product version'


def check(name, product, record, p, *, retry_rejected=False):
    try:
        target = build_targets.get(name)
        return (deb_status(product, record, p, target) if target.package_format == 'deb'
                else copr.status(product, record, target, retry_rejected=retry_rejected))
    except (URLError, TimeoutError, ConnectionError) as error:
        # Unknown status is never permission to submit. Do not echo remote
        # response bodies, URLs containing credentials, or private exceptions.
        reason = f'HTTP {error.code}' if isinstance(error, HTTPError) else type(error).__name__
        if isinstance(error, HTTPError):
            error.close()
            if error.code not in (408, 429, 500, 502, 503, 504):
                return 'failed', f'status unavailable ({reason}); inspect the service configuration'
        return 'uncertain', f'status unavailable ({reason}); submission blocked'
    except (ValueError, KeyError, TypeError, ParseError) as error:
        if isinstance(error, ValueError):
            return 'failed', str(error)
        return 'failed', 'invalid service response; submission blocked'


def pin_source(root, directory, product, p):
    """Authenticate the shared product tag independently of DEB upload state."""
    tag = 'v' + product
    refs = p.command('git', 'ls-remote', p.PUBLIC_GIT, 'refs/tags/' + tag + '^{}', cwd=root)
    lines = refs.splitlines()
    if len(lines) != 1 or not re.fullmatch(r'[0-9a-f]{40}\s+refs/tags/' + re.escape(tag) + r'\^\{\}', lines[0]):
        raise ValueError('RPM publication requires the public signed product tag; resume source publication first')
    revision = lines[0].split()[0]
    checkout = directory / ('rpm-source-v' + product)
    if not checkout.exists():
        checkout.mkdir(mode=0o700)
        p.command('git', 'init', '--bare', str(checkout), cwd=root)
    p.command('git', 'fetch', p.PUBLIC_GIT, 'refs/tags/' + tag + ':refs/tags/' + tag, cwd=checkout)
    signature = p.command('git', '-c', 'gpg.program=/usr/bin/gpg', 'verify-tag', '--raw', tag, cwd=checkout)
    signatures = [line.split() for line in signature.splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
    if not signatures or any(p.release.KEY not in (line[2], line[-1]) for line in signatures):
        raise ValueError('COPR source tag is not signed by the configured publisher')
    if p.command('git', 'rev-parse', tag + '^{}', cwd=checkout) != revision:
        raise ValueError('COPR source tag changed during verification')
    metadata = json.loads(p.command('git', 'show', revision + ':data/app.json', cwd=checkout))
    if metadata['version'] != product:
        raise ValueError('COPR source tag has a different product version')
    recipe = p.command('git', 'show', revision + ':.copr/Makefile', cwd=checkout)
    if '--release 1' not in recipe:
        raise ValueError('signed source lacks the official COPR release recipe; do not publish a development RPM')
    return revision


def merge_deb_journal(path, state, p, product):
    """Copy each Ubuntu release's version and local upload intent into its record."""
    journal = p.load_journal(path)
    if journal and journal.get('product') == product:
        for name, package in journal.get('packages', {}).items():
            record = state.setdefault(name, {})
            record['version'] = package['version']
            if package.get('uploaded') and record.get('phase') not in DEB_ATTEMPT_PHASES:
                record['phase'] = 'upload-started'
    return journal


def announce(product, name, state, detail, p):
    destination = 'COPR' if build_targets.get(name).package_format == 'rpm' else 'Launchpad PPA'
    if state == 'published':
        p.say(f'v{product} {name} is already published to {destination}', success=True)
    else:
        p.say(f'v{product} {name} / {destination}: {detail}', error=state == 'failed')


def monitor(product, records, p, *, persist=None):
    """Poll each target independently until every one is terminal."""
    deadline = time.monotonic() + p.WAIT_SECONDS
    finished, failures = set(), {}
    previous = {}
    while True:
        for channel, record in records.items():
            if channel in finished:
                continue
            state, detail = check(channel, product, record, p)
            if state == 'absent':
                state, detail = 'failed', 'this version has not been submitted'
            if previous.get(channel) != (state, detail):
                announce(product, channel, state, detail, p)
                previous[channel] = state, detail
            if state in ('published', 'failed'):
                finished.add(channel)
                if state == 'failed':
                    failures[channel] = detail
                else:
                    record['phase'] = 'published'
            if persist:
                persist()
        if len(finished) == len(records):
            break
        if time.monotonic() >= deadline:
            raise ValueError('channel publication not confirmed within 24 hours; rerun to monitor without resubmitting')
        time.sleep(p.POLL_SECONDS)
    if failures:
        raise ValueError('publication failed for ' + ', '.join(failures) + '; the other targets are unaffected')


def records(state):
    """Records by target, also reading journals that grouped them as deb/rpm."""
    result = {name: state[name] for name in targets() if name in state}
    if 'deb' in state:
        result.setdefault('ubuntu26.04', state['deb'])
    if 'rpm' in state:
        for name, target in targets().items():
            if target.package_format == 'rpm':
                result.setdefault(name, dict(state['rpm']))
    return result


def monitor_status(root, p):
    directory = p.journal_directory(root)
    branch = p.command('git', 'branch', '--show-current', cwd=root)
    release = p.RELEASE_BRANCH.fullmatch(branch)
    if release:
        product = release[1]
        release_directory = p.release_directory(directory, product)
        state = p.load_journal(release_directory / 'channels.json') or {'product': product}
        merge_deb_journal(release_directory / 'state.json', state, p, product)
    else:
        reference = p.load_journal(directory / 'channels-monitor.json')
        if reference:
            state = p.load_journal(Path(reference['journal']))
            if state is None or state.get('product') != reference['product']:
                state = reference
        else:
            state = p.load_journal(p.latest_journal(directory, 'channels.json'))
    if state is None:
        raise ValueError('no recorded release to monitor')
    p.parse_product_version(state['product'])
    monitor(state['product'], {name: dict(record) for name, record in records(state).items()}, p)


def submit_rpm(root, directory, product, name, record, authorization, p, persist, *,
               expected_revision=None, retry_rejected=False):
    revision = pin_source(root, directory, product, p)
    if expected_revision is not None and revision != expected_revision:
        raise ValueError('COPR must use the same signed source commit as the recorded release')
    # Reconcile immediately before submission, after source verification.
    outcome, detail = check(name, product, record, p, retry_rejected=retry_rejected)
    if outcome in ('failed', 'uncertain'):
        persist()
        action = 'retry' if retry_rejected else 'all submissions'
        raise ValueError(f'COPR {name} pre-check blocked {action}: {detail}')
    if outcome != 'absent':
        announce(product, name, outcome, detail, p)
        return
    record.update(phase='upload-started', revision=revision)
    persist()  # A lost response must never trigger a second POST.
    try:
        result = copr.submit(revision, authorization, build_targets.get(name))
        if (not isinstance(result, dict) or type(result.get('id')) is not int or result['id'] <= 0
                or (result.get('ownername'), result.get('projectname')) != (copr.OWNER, copr.PROJECT)):
            raise ValueError('COPR returned an invalid submission identity')
        record.update(phase='submitted', build_id=result['id'])
        persist()
    except HTTPError as error:
        error.close()
        if error.code in (400, 401, 403, 404, 422):
            record.update(phase='rejected', http_status=error.code)
            persist()
            p.say(f'COPR rejected the {name} submission (HTTP {error.code}); no retry attempted', error=True)
        else:
            p.say(f'COPR {name} submission result uncertain; monitoring without resubmitting', error=True)
    except (ValueError, OSError):
        p.say(f'COPR {name} submission result uncertain; monitoring without resubmitting', error=True)


def retry_rpm(root, directory, product, state, p, persist):
    rejected = {name: state[name] for name, target in targets().items()
                if target.package_format == 'rpm' and state[name].get('phase') == 'rejected'}
    authorization = None
    for name, record in rejected.items():
        revision = record.get('revision', '')
        if (record.get('http_status') != 400 or record.get('build_id')
                or not re.fullmatch(r'[0-9a-f]{40}', revision)):
            raise ValueError(f'COPR {name} retry requires a recorded HTTP 400 rejection without a build ID')
    if not rejected:
        raise ValueError('COPR retry requires a recorded HTTP 400 rejection without a build ID')
    for name, record in rejected.items():
        outcome, detail = check(name, product, record, p, retry_rejected=True)
        if outcome in ('failed', 'uncertain'):
            persist()
            raise ValueError(f'COPR {name} retry blocked: {detail}')
        if outcome == 'absent':
            authorization = authorization or copr.authorized_builder()
            submit_rpm(root, directory, product, name, record, authorization, p, persist,
                       expected_revision=record['revision'], retry_rejected=True)
    monitor(product, rejected, p, persist=persist)


def run(root, p, *, status=False, retry_rejected=False):
    if status or (not retry_rejected and p.command('git', 'branch', '--show-current', cwd=root) == 'main'):
        return monitor_status(root, p)
    branch = p.publishing_branch(root)
    product = branch.removeprefix('releases/v')
    with p.locked(root, attach=not retry_rejected, name='channels.lock', product=product) as deb_path:
        if deb_path is None:
            return monitor_status(root, p)
        history_product, _ = p.history_notes((root / p.HISTORY).read_text())
        if p.publishing_branch(root, history_product) != branch:
            raise ValueError('publishing branch changed during startup')
        path = deb_path.with_name('channels.json')
        state = p.load_journal(path) or {'product': product, 'branch': branch}
        if state.get('branch') != branch or state.get('product') != product:
            raise ValueError('channel publication belongs to a different release branch')
        selected = targets()
        for name in selected:
            state.setdefault(name, {})

        def persist():
            p.save(path, state)

        if retry_rejected:
            return retry_rpm(root, path.parent, product, state, p, persist)

        journal = merge_deb_journal(deb_path, state, p, product)
        # Only local submission intent can carry the shared gate across an
        # interruption. Observing a remote attempt does not authorize another target.
        uploaded = journal.get('packages', {}) if journal and journal.get('product') == product else {}
        attempted = {name for name, target in selected.items()
                     if (uploaded.get(name, {}).get('uploaded') if target.package_format == 'deb' else
                         state[name].get('revision') and state[name].get('phase') in copr.ATTEMPT_PHASES)}
        # All gates run before any commit, signing, build, push or upload.
        gates = {name: check(name, product, state[name], p) for name in selected}
        for name, (outcome, detail) in gates.items():
            announce(product, name, outcome, detail, p)
        persist()
        absent = {name for name, (outcome, _) in gates.items() if outcome == 'absent'}
        if absent:
            failed = [f'{name}: {detail}' for name, (outcome, detail) in gates.items()
                      if name not in attempted and outcome in ('failed', 'uncertain')]
            if failed:
                raise ValueError('release pre-checks blocked all submissions: ' + ', '.join(failed))
        recovery_errors = {}
        rpm_delivery = None
        rpm_absent = [name for name in selected if name in absent and selected[name].package_format == 'rpm']
        if rpm_absent:
            try:
                authorization = copr.authorized_builder()
            except (ValueError, OSError) as error:
                detail = str(error) if isinstance(error, ValueError) else 'COPR credentials could not be read'
                raise ValueError(f'COPR pre-check blocked all submissions: {detail}') from None

            def rpm_delivery(expected_revision=None):
                for name in rpm_absent:
                    submit_rpm(root, path.parent, product, name, state[name], authorization, p, persist,
                               expected_revision=expected_revision)

        # Launchpad owns source preparation. Once every upload is ready,
        # submit each COPR chroot, then each Ubuntu release, separately.
        deb_absent = any(selected[name].package_format == 'deb' for name in absent)
        if deb_absent:
            delivery_error = None
            try:
                p.publish(root, before_upload=rpm_delivery)
            except (ValueError, OSError) as error:
                delivery_error = error
            finally:
                journal = merge_deb_journal(deb_path, state, p, product)
                persist()
            if delivery_error is not None:
                if (str(delivery_error) == 'publication cancelled before updating main' or not journal
                        or journal.get('phase') not in ('upload-started', 'complete')):
                    raise delivery_error
                recovery_errors['release'] = str(delivery_error)
                p.say(str(delivery_error), error=True)
        # Public status never depends on archived .changes/.dsc/tar files or
        # auto-commits local edits. Only an unfinished Git handoff is resumed.
        journal = p.load_journal(deb_path)
        if (not recovery_errors and journal and journal.get('product') == product
                and journal.get('phase') == 'upload-started'):
            try:
                with p.locked(root):
                    p.resume_delivery(root, journal, deb_path)
            except (ValueError, OSError) as error:
                if str(error) == 'publication cancelled before updating main':
                    raise
                recovery_errors['release'] = str(error)
                p.say(f'local release recovery incomplete: {error}', error=True)
        if not deb_absent and rpm_delivery is not None:
            if recovery_errors:
                raise ValueError('release pre-check blocked COPR: resolve the recorded release handoff first')
            rpm_delivery()
        persist()
        # Hand main the channel reference even when only some targets needed
        # a submission. Preserve a newer release's monitoring selection.
        journal = p.load_journal(deb_path)
        if journal and journal.get('product') == product and journal.get('main_update', {}).get('phase') == 'complete':
            try:
                p.reconcile_main_monitor(journal, deb_path)
            except (ValueError, OSError) as error:
                recovery_errors['monitor'] = str(error)
                p.say(f'local monitoring handoff incomplete: {error}', error=True)
        # A service-side failure of one target never stops monitoring the others.
        monitor(product, {name: state[name] for name in selected}, p, persist=persist)
        if recovery_errors:
            raise ValueError('publication confirmed; local release recovery incomplete; see errors above')
