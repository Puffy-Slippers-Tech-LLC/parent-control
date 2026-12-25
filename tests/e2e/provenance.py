"""Controller-owned input capture; no worker output can supply these identities.

Capture after the existing Lease.prepare and asset staging, while the lease is
held. Recheck before worker startup and after outer cleanup, before releasing
the lease. This module does not acquire, mutate, boot or restore a VM.
"""

import copy
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time

from evidence import EvidenceContract
from inventory import case_environments
from private_artifacts import EvidenceError, require

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools'))
import build_targets
import build_test_artifacts
sys.path.pop(0)
sys.path.insert(0, str(ROOT / 'tests/fixtures'))
import build_test_applications
sys.path.pop(0)


def refusal_code(error):
    """Export only fixed provenance diagnoses, never paths or exception text."""
    allowed = {
        'provenance:' + condition for condition in (
            'source-changed', 'assets-changed', 'baseline-changed',
            'source-list-failed', 'source-path', 'unsafe-directory', 'unsafe-file',
            'file-replaced', 'file-changed', 'tree-changed', 'lease-required',
            'baseline-state-changed', 'baseline-proof-changed',
            'baseline-identity-changed', 'environment', 'recheck-failed',
            'previous-failure',
        )
    }
    return str(error) if isinstance(error, EvidenceError) and str(error) in allowed else (
        'provenance:recheck-failed')


def encoded(value):
    # Same serialization used by the installed runner's baseline identity.
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def identity(metadata):
    return (metadata.st_dev, metadata.st_ino, metadata.st_mode, metadata.st_nlink,
            metadata.st_size, metadata.st_mtime_ns, metadata.st_ctime_ns)


def directory(path):
    require(path.is_absolute() and path.resolve() == path and path.is_dir(),
            'provenance:unsafe-directory')
    return (path.stat().st_dev, path.stat().st_ino)


@contextmanager
def parent_directory(path):
    """Open each parent without following links, including transient replacements."""
    descriptor = os.open('/', os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in path.parent.parts[1:]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                            | os.O_CLOEXEC, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def source_paths(root):
    try:
        result = subprocess.run(
            # The installed controller runs as root in the pinned, trusted
            # developer-owned checkout. Scope trust to this invocation/path;
            # never change global Git configuration or allow every directory.
            ['git', '-c', 'safe.directory=' + str(root),
             'ls-files', '--cached', '--others', '--exclude-standard', '-z',
             '--', '.'],
            cwd=root, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
        # The artifact builder sorts Path components, not whole path strings.
        # E.g. .codex/rules precedes .codex-staged with Path ordering; reversing
        # those bytes produces an incompatible digest despite unchanged inputs.
        paths = sorted(set(result.stdout.decode('utf-8').rstrip('\0').split('\0')), key=Path)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise EvidenceError('provenance:source-list-failed') from None
    require(paths and all(p and not Path(p).is_absolute() and '..' not in Path(p).parts
                          for p in paths), 'provenance:source-path')
    present = []
    for relative in paths:
        path = root / relative
        try:
            # Keep dangling links and special files visible to safety checks.
            info = path.lstat()
        except FileNotFoundError:
            continue
        # The checked-in Claude skill aliases are outside the VM source transfer.
        # Keep every other link subject to the regular source-file checks.
        if (Path(relative).parent == Path('.claude/skills')
                and stat.S_ISLNK(info.st_mode)
                and os.readlink(path) == '../../.agents/skills/' + path.name):
            continue
        present.append(relative)
    require(present, 'provenance:source-path')
    return present


def snapshot(root, *, source=False):
    """Hash current bytes and modes, rejecting unsafe files and changes mid-read.

    The source aggregate deliberately matches build_test_artifacts' source
    digest format; the per-file map is also usable by stage_distribution.
    Metadata is private comparison state, never exported as provenance.
    """
    root = Path(root)
    root_identity = directory(root)
    paths = source_paths(root) if source else sorted(
        p.relative_to(root).as_posix() for p in root.rglob('*'))
    combined = hashlib.sha256()
    files, metadata = {}, {}
    for relative in paths:
        path = root / relative
        require(path.resolve() == path, 'provenance:unsafe-file')
        before = path.lstat()
        if not source and stat.S_ISDIR(before.st_mode):
            metadata[relative] = (before.st_dev, before.st_ino, before.st_mode)
            continue
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1,
                'provenance:unsafe-file')
        combined.update(relative.encode('utf-8') + b'\0')
        combined.update(f'{before.st_mode & 0o7777:o}'.encode('ascii') + b'\0')
        content = hashlib.sha256()
        with parent_directory(path) as parent:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                         | os.O_CLOEXEC, dir_fd=parent)
            with os.fdopen(fd, 'rb') as stream:
                require(identity(os.fstat(fd)) == identity(before), 'provenance:file-replaced')
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    combined.update(block)
                    content.update(block)
                require(identity(os.fstat(fd)) == identity(before), 'provenance:file-changed')
        require(path.resolve() == path and identity(path.lstat()) == identity(before),
                'provenance:file-replaced')
        files[relative] = content.hexdigest()
        metadata[relative] = identity(before)
    after_paths = source_paths(root) if source else sorted(
        p.relative_to(root).as_posix() for p in root.rglob('*'))
    require(paths == after_paths and directory(root) == root_identity,
            'provenance:tree-changed')
    return {'sha256': combined.hexdigest(), 'files': files, 'metadata': metadata,
            'directory': root_identity}


def package_filename(files):
    names = [name for name in ('package.deb', 'package.rpm') if name in files]
    require(len(names) == 1, 'provenance:package-format')
    return names[0]


def baseline_inputs(lease):
    """Reconcile durable baseline state and proof through the existing held lease."""
    require(lease.fd is not None, 'provenance:lease-required')
    lease.guard()
    state = lease.capture.read_state()
    require(state == lease.capture.state and state['phase'] == 'finalized',
            'provenance:baseline-state-changed')
    require(lease.verify_baseline() == state['proof'], 'provenance:baseline-proof-changed')
    baseline_sha256 = digest(state)
    require(baseline_sha256 == lease.state['baseline_sha256'],
            'provenance:baseline-identity-changed')
    guest = state['guest']
    distribution = guest.get('os_id', 'ubuntu' if 'ubuntu_version' in guest else None)
    version = guest.get('version', guest.get('ubuntu_version'))
    try:
        target = build_targets.get(f'{distribution}{version}')
    except ValueError:
        raise EvidenceError('provenance:environment') from None
    require((distribution, version) == (target.distribution, target.version),
            'provenance:environment')
    fedora_kde = guest.get('fedora_kde', False)
    require(type(fedora_kde) is bool and (not fedora_kde or distribution == 'fedora'),
            'provenance:environment')
    environment = 'fedora-kde' if fedora_kde else distribution
    release = target.name.replace('.', '-') + ('-kde' if fedora_kde else '')
    # A safe content identity of the verified guest preparation, including its
    # account contract. Never export raw baseline/account records.
    return target, environment, {'baseline_sha256': baseline_sha256,
                                 'environment_id': release + '-' + digest(guest)}


def preflight_source(assets, *, root=ROOT, upgrade=False, package_only=False):
    """Record source provenance and verify supplied artifacts before the lease."""
    try:
        captured = snapshot(root, source=True)
        build_test_artifacts.verify(assets, **({'package_only': True} if package_only else {}))
        if upgrade:
            build_test_artifacts.verify_upgrade(assets, staged=True, repository=root,
                **({'package_only': True} if package_only else {}))
    except Exception as error:
        print('e2e:source-preflight-rejected', file=sys.stderr, flush=True)
        code = str(error) if isinstance(error, EvidenceError) else 'provenance:source-preflight-failed'
        raise EvidenceError(code) from None
    print('e2e:source-preflight-verified', file=sys.stderr, flush=True)
    return {'source_sha256': captured['sha256'], 'scope': 'before-lease-diagnostic'}


class VerifiedInputs:
    """Record source inputs and enforce staged artifact and baseline integrity.

    The assets directory must be the private staged output of stage_assets, not
    a worker manifest. Product-free smoke may omit it; EvidenceContract enforces
    that exception against the selected category.
    """

    def __init__(self, *, lease, assets=None, root=ROOT, plan=None, upgrade=False,
                 package_only=False):
        self.root, self.lease = Path(root), lease
        self.assets = Path(assets) if assets is not None else None
        self.package_only = package_only
        self._failure = None
        self._contracts = []
        self._plan = copy.deepcopy(plan)
        self._upgrade = None
        try:
            require(not package_only or assets is not None,
                    'provenance:package-only-scope')
            self._source = snapshot(self.root, source=True)
            self._baseline = baseline_inputs(lease)
            target, self._environment, baseline = self._baseline
            if self._plan is not None:
                environment = self._plan.get('environment', self._environment)
                # Historical Kubuntu baseline records identify their Ubuntu release.
                require({'kubuntu': 'ubuntu'}.get(environment, environment) == self._environment,
                        'provenance:family-environment')
                for case in self._plan['cases']:
                    require(environment in case_environments(case), 'provenance:scenario-environment')
                self._environment = environment
            self._assets = snapshot(self.assets) if self.assets is not None else None
            package_sha256 = None
            if self.assets is not None:
                info = self.assets.stat()
                require(info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == 0o700,
                        'provenance:assets-not-private')
                manifest = build_test_artifacts.verify(self.assets,
                    **({'package_only': True} if package_only else {}))
                if package_only:
                    # The Parent bootstrap consumes package/helpers only. This
                    # separate schema carries no claim about artifact fixtures.
                    require(not any(name.startswith('fixtures/') for name in self._assets['files']),
                            'provenance:package-only-fixtures')
                else:
                    fixtures = self.assets / manifest['artifacts']['fixtures']['path']
                    build_test_applications.verify(fixtures)
                    require((fixtures / 'onpc-test-application.flatpak').is_file(),
                            'provenance:fixture-bundle-missing')
                package_sha256 = manifest['artifacts']['package']['sha256']
                filename = package_filename(self._assets['files'])
                require(Path(manifest['artifacts']['package']['path']).suffix == Path(filename).suffix,
                        'provenance:package-platform')
                require(self._assets['files'][filename] == package_sha256,
                        'provenance:package-alias-mismatch')
                require(filename == 'package.' + target.package_format,
                        'provenance:package-platform')
                inputs = manifest.get('build_inputs', {})
                if 'build_target' in inputs:
                    require((inputs['build_target'], inputs.get('target_architecture')) ==
                            (target.name, target.architecture), 'provenance:package-platform')
                if upgrade:
                    self._upgrade = build_test_artifacts.verify_upgrade(
                        self.assets, staged=True, repository=self.root,
                        **({'package_only': True} if package_only else {}))
                    require(self._assets['files'][filename] == package_sha256
                            and self._assets['files']['previous/' + filename] ==
                            self._upgrade['packages']['previous']['sha256'],
                            'provenance:upgrade-alias-mismatch')
            self._inputs = {
                'source_sha256': self._source['sha256'],
                'inventory_sha256': (self._plan['inventory_sha256'] if self._plan is not None
                                     else self._source['files']['tests/e2e/scenarios.json']),
                'package_sha256': package_sha256,
                'assets_sha256': self._assets['sha256'] if self._assets else digest({}),
                **baseline,
            }
            # Verify staged artifacts and baseline after capture.
            self.recheck()
        except EvidenceError:
            raise
        except Exception:
            raise EvidenceError('provenance:capture-failed') from None
        print('e2e:provenance-captured', file=sys.stderr, flush=True)

    @property
    def inputs(self):
        return copy.deepcopy(self._inputs)

    @property
    def environment(self):
        return self._environment

    @property
    def source_files(self):
        return copy.deepcopy(self._source['files'])

    @property
    def asset_files(self):
        require(self._assets is not None, 'provenance:assets-required')
        return copy.deepcopy(self._assets['files'])

    @property
    def upgrade_inputs(self):
        return copy.deepcopy(self._upgrade)

    def recheck(self):
        require(self._failure is None, self._failure or 'provenance:previous-failure')
        self.recheck_milliseconds = {}
        component = 'assets'
        started = time.monotonic()
        try:
            if self.assets is not None:
                require(snapshot(self.assets) == self._assets, 'provenance:assets-changed')
            self.recheck_milliseconds[component] = round((time.monotonic() - started) * 1000)
            component, started = 'baseline', time.monotonic()
            require(baseline_inputs(self.lease) == self._baseline, 'provenance:baseline-changed')
        except Exception as error:
            self._failure = str(error) if isinstance(error, EvidenceError) else 'provenance:recheck-failed'
            print('e2e:provenance-rejected', file=sys.stderr, flush=True)
            raise EvidenceError(self._failure) from None
        finally:
            # Fixed component names and elapsed durations only, including the
            # failing component. No paths, metadata or exception text escape.
            self.recheck_milliseconds[component] = round((time.monotonic() - started) * 1000)

    def contract(self, *, run_id, selector=None):
        self.recheck()
        contract = EvidenceContract(inventory_path=self.root / 'tests/e2e/scenarios.json',
                                    root=self.root, selector=selector, run_id=run_id, inputs=self.inputs,
                                    resolved_plan=self._plan)
        self._contracts.append(contract)
        return contract

    def recheck_contract(self, contract):
        """Refuse a foreign plan before worker startup as well as at acceptance."""
        require(any(contract is item for item in self._contracts),
                'provenance:foreign-contract')
        self.recheck()

    def validate(self, contract, records, collector):
        """Require preserved inputs as well as real scenario evidence to pass."""
        self.recheck_contract(contract)
        result = contract.validate(records, collector)
        self.recheck()
        return result
