"""Reusable installation snapshot preparation under an existing suite lease."""
import re
import hashlib
from contextlib import nullcontext
import json
import time
import xml.etree.ElementTree as ET

import system_runner as system
import package_content


def mode_mismatch(xml, mode, *, now=None, offline_domain_xml=None):
    """Use libvirt's saved state and host UTC creation time, not guest time."""
    try:
        root = ET.fromstring(xml)
        memory = root.find('memory')
        online = memory is not None and memory.get('snapshot') == 'internal'
        if online != (mode == 'online'):
            return 'snapshot mode changed'
        if online:
            if root.findtext('state') != 'running':
                return 'online snapshot is not running'
            created = int(root.findtext('creationTime', ''))
            age = (time.time() if now is None else now) - created
            if created <= 0 or age < 0:
                return 'invalid online snapshot creation time'
            if age > 24 * 60 * 60:
                return 'online snapshot is more than 24 hours old'
        domain = root.find('domain')
        if domain is None:
            return 'missing snapshot console configuration'
        if not online and offline_domain_xml is not None:
            # The lease validated this exact inactive domain before acquisition.
            # Disk-only restoration replaces its configuration with test_xml
            # before boot; it need not contain the online capture's console.
            if memory is None or memory.get('snapshot') != 'no' or root.findtext('state') != 'shutoff':
                return 'offline snapshot is not shut off'
            expected = ET.fromstring(offline_domain_xml)
            if (expected.tag != 'domain' or
                    ET.canonicalize(ET.tostring(domain, encoding='unicode'), strip_text=True) !=
                    ET.canonicalize(ET.tostring(expected, encoding='unicode'), strip_text=True)):
                return 'offline snapshot domain configuration changed'
            return None
        # Older isolation left host shares attached. Their backend state
        # depends on live host files outside the guest disk/RAM snapshot.
        # Refresh those online snapshots before attempting a memory restore;
        # offline snapshots are isolated again before boot, and recorded
        # owners must remain recoverable through the existing cleanup route.
        if online and domain.findall('devices/filesystem'):
            return 'online snapshot contains host filesystem sharing'
        try:
            system.validate_private_vnc(domain)
            system.validate_host_sharing(domain)
        except system.Error:
            return 'snapshot console configuration changed'
        if domain.find('devices/graphics').get('type') != 'spice':
            return 'snapshot console configuration changed'
        if not domain.findall('devices/channel'):
            return 'snapshot display-agent channel missing'
        if domain.find('devices/graphics/clipboard').get('copypaste') != 'yes':
            return 'snapshot clipboard configuration changed'
        return None
    except (ET.ParseError, ValueError, TypeError):
        return 'missing or invalid snapshot metadata'


def recipe_digest(bundle):
    return hashlib.sha256((bundle.digest('guest_install_recipe.py') +
        bundle.digest('install-source/Makefile')).encode()).hexdigest()


def input_identity(lease, assets, bundle, commands, *, release_notes_upgrade=False):
    """Only installed state invalidates the cache; test payload is replaceable."""
    package = assets / ('package.' + system.package_format(lease.capture.state['guest']))
    identity = {'schema_version': 2,
        'package_sha256': system.baseline.digest(package),
        'package_content_sha256': package_content.digest(package, commands),
        'baseline_sha256': lease.state['baseline_sha256'],
        'recipe_sha256': recipe_digest(bundle)}
    if release_notes_upgrade:
        from build_test_artifacts import PACKAGE_INPUT_NAME, verify_upgrade
        pair = verify_upgrade(assets, staged=True, repository=bundle.root,
                              package_only=(assets / PACKAGE_INPUT_NAME).exists())
        system.require('activation' not in pair, 'suite:genuine-release-upgrade-required')
        identity.update(schema_version=3, preparation='release-notes-upgrade',
                        previous_package_sha256=pair['packages']['previous']['sha256'])
    return json.dumps(identity, sort_keys=True, separators=(',', ':'))


def mismatch(xml, expected):
    """Separate archive integrity from installed equivalence; accept v1 exactly."""
    try:
        previous = json.loads(ET.fromstring(xml).findtext('description'))
        current = json.loads(expected)
        keys = {'schema_version', 'package_sha256', 'baseline_sha256', 'recipe_sha256'}
        if not isinstance(previous, dict) or type(previous.get('schema_version')) is not int:
            return 'missing or invalid snapshot metadata'
        version = previous['schema_version']
        if version in (2, 3):
            keys.add('package_content_sha256')
        if version == 3:
            keys.update(('preparation', 'previous_package_sha256'))
        if (version not in (1, 2, 3) or set(previous) != keys
                or (version == 3 and previous['preparation'] != 'release-notes-upgrade')
                or any(not isinstance(previous[key], str)
                       or re.fullmatch('[0-9a-f]{64}', previous[key]) is None
                       for key in keys - {'schema_version', 'preparation'})):
            return 'missing or invalid snapshot metadata'
        if previous.get('preparation') != current.get('preparation'):
            return 'snapshot preparation changed'
        if version == 3 and any(previous[key] != current.get(key) for key in (
                'previous_package_sha256', 'package_sha256')):
            return 'upgrade package inputs changed'
        for key, reason in (('baseline_sha256', 'baseline changed'),
                            ('recipe_sha256', 'installation recipe changed')):
            if previous[key] != current[key]:
                return reason
        if version == 1:
            if previous['package_sha256'] != current['package_sha256']:
                return 'legacy snapshot has no content fingerprint for this archive'
        elif previous['package_content_sha256'] != current['package_content_sha256']:
            return 'package contents changed'
        return None
    except (ET.ParseError, ValueError, TypeError, KeyError):
        return 'missing or invalid snapshot metadata'


def matches(xml, expected):
    return mismatch(xml, expected) is None


def refresh_hint(xml, expected, *, missing_scope='local'):
    """Classify a proven refusal and bind retries to its exact expected inputs."""
    current = json.loads(expected)
    scope = missing_scope
    if xml is not None:
        reason = mismatch(xml, expected)
        scope = 'local'
        if reason != 'missing or invalid snapshot metadata':
            previous = json.loads(ET.fromstring(xml).findtext('description'))
            key = 'package_content_sha256' if previous['schema_version'] in (2, 3) else 'package_sha256'
            if previous[key] != current[key]:
                scope = 'product'
            elif reason == 'installation recipe changed':
                scope = 'fixtures'
    # Equivalent v2 archives can differ in delivery timestamps. Retry identity
    # follows the same installed-content equivalence as mismatch().
    if current['schema_version'] == 2:
        current.pop('package_sha256')
    identity = json.dumps(current, sort_keys=True, separators=(',', ':')).encode()
    return 'appsnapshot:refresh-required:' + scope + ':' + hashlib.sha256(identity).hexdigest()


def snapshot_name(version):
    system.require(re.fullmatch(r'[0-9][A-Za-z0-9.+:~\-]*', version) is not None,
                   'suite:invalid-package-version')
    release = re.match(r'[0-9]+(?:\.[0-9]+)*', version).group()
    return 'onpc-v' + release


def preparation(message):
    system.log('appsnapshot: ' + message)
    if system.watch_progress is not None:
        system.watch_progress.suite_preparation(message)


def prepare(suite, directory, assets, selection, *, root, overwrite=True, mode='offline',
            release_notes_upgrade=False, observe_failures=None):
    """Ensure a current snapshot; overwrite forces even a matching rebuild."""
    from installed_setup import stage, InstalledSetup, timed_stage
    from provenance import VerifiedInputs
    from build_test_artifacts import MANIFEST_NAME, PACKAGE_INPUT_NAME, verify, verify_package_target
    system.require(type(overwrite) is bool, 'suite:invalid-overwrite')
    system.require(mode in ('online', 'offline', 'either'), 'suite:invalid-snapshot-mode')
    system.require(not release_notes_upgrade or mode == 'online', 'suite:upgrade-online-required')
    lease = suite.lease
    clean = lease.capture.state['guest'].get('fixture_boundary') == 'clean'
    profile = assets / PACKAGE_INPUT_NAME
    package_only = profile.exists() or profile.is_symlink()
    package_manifest = None
    if package_only:
        system.require(clean, 'suite:package-only-clean-snapshot-required')
        # System staging retains finite scenario comparisons alongside its
        # explicit package profile. Authenticate it before any snapshot change;
        # installation itself receives only the clean frozen helper closure.
        package_manifest = verify(assets, package_only=True)
    package = assets / ('package.' + system.package_format(lease.capture.state['guest']))
    system.require(package.is_file(), 'suite:package-platform-mismatch')
    target = system.package_target(lease.capture.state['guest'])
    # Full assets have already been verified by the controller's staging route.
    manifest = package_manifest if package_only else json.loads((assets / MANIFEST_NAME).read_bytes())
    verify_package_target(package, target, build_inputs=manifest.get('build_inputs'))
    version = system.package_version(suite.commands, package)
    name = snapshot_name(version)
    bundle = suite.input_bundle(root)
    with system.operation('Comparing app package contents'):
        expected = input_identity(lease, assets, bundle, suite.commands,
                                  release_notes_upgrade=release_notes_upgrade)
    if name in lease.source.domain.snapshotListNames(0) and not overwrite:
        # The lease is validated but not prepared yet; guard()'s snapshot XML
        # is initialized by prepare(). Revalidate acquisition ownership here.
        lease.capture.vm_ownership.check_owner()
        lease.capture.revalidate()
        xml = lease.source.domain.snapshotLookupByName(name, 0).getXMLDesc(0)
        existing_mode = mode
        if mode == 'either':
            existing_mode = ('offline' if mode_mismatch(
                xml, 'offline', offline_domain_xml=lease.original_xml) is None else 'online')
        mode_reason = (None if mode == 'either' and existing_mode == 'offline'
                       else mode_mismatch(xml, existing_mode))
        reason = mode_reason or mismatch(xml, expected)
        if mode_reason is not None:
            overwrite = True
        if reason is None and existing_mode == 'online':
            from online_snapshot import load
            if load(lease.source, name, xml) is None:
                reason = 'online snapshot credentials missing'
        if reason is None:
            if json.loads(ET.fromstring(xml).findtext('description'))['schema_version'] == 1:
                preparation('Recording content fingerprint for existing snapshot ' + name)
                xml = lease.record_installed_inputs(name, xml, expected)
            lease.installed_name = name
            lease.installed_xml = xml
            preparation('Reusing current snapshot ' + name)
            return False
        preparation('Refreshing snapshot ' + name + ': ' + reason)
    if mode == 'either':
        mode = 'online'
    system.log('stage:suite-installation')
    preparation('Restoring ' + system.baseline.SNAPSHOT)
    lease.prepare()
    lease.installed_name = name
    lease.installed_inputs = expected
    lease.state['e2e_snapshot'] = name
    lease.save('isolated')
    # Restore first so deletion cannot leave the active disk on stale app state.
    if name in lease.source.domain.snapshotListNames(0):
        preparation('Deleting existing snapshot ' + name +
                    (' (overwrite=true)' if overwrite else ' (installed inputs changed)'))
        lease.delete_installed()
    else:
        preparation('No existing snapshot ' + name + '; preparing it')
    preparation('Installing app')
    setup = directory / 'suite-setup'
    setup.mkdir(mode=0o700)
    if clean:
        stage(setup, assets, selection, bundle=bundle, snapshot=True,
              upgrade=release_notes_upgrade, package_only=package_only)
    else:
        system.require(not release_notes_upgrade, 'suite:upgrade-clean-snapshot-required')
        stage(setup, assets, selection, bundle=bundle)
    if package_only:
        system.stage_asset_inventory(setup / 'input', package_manifest, package_only=True)
        system.require(verify(setup / 'input', package_only=True) == package_manifest,
                       'suite:package-input-changed')
    host_key = system.bootstrap(suite.commands, lease, setup, suite.guestfs,
        **({'snapshot_capture': True} if clean else {}))
    lease.save('isolated')
    verified = VerifiedInputs(lease=lease, assets=setup / 'input' if package_only else assets,
                            root=root, **({'package_only': True} if package_only else {}))
    suite.verified = verified
    with timed_stage('snapshot-start-and-connect'):
        transport = suite.start_transport(setup, host_key)
        if observe_failures is not None:
            observe_failures(transport, 'snapshot-preparation-startup', at_boot=True)
    with timed_stage('snapshot-install'):
        InstalledSetup(setup, verified, transport).run(lease.guard, verify=mode == 'online',
                                                     upgrade=release_notes_upgrade,
                                                     observe_failures=observe_failures)
    if mode == 'offline':
        # Online setup already verifies the package and boot after reboot.
        with timed_stage('snapshot-reboot-and-verify'):
            transport.reboot()
            transport.call(system.guest_command(lease.state['run'], 'verify-snapshot'), timeout=660)
    import baseline_kde_login
    if baseline_kde_login.enabled(system.baseline.guest_contract.vm_config.selected()):
        transport.call([str(baseline_kde_login.HELPER), '--verify-installed'], timeout=30)
    lease.guard()
    verified.recheck()
    if mode == 'offline':
        # Consume this boot's live reader before shutdown. Suite cleanup must
        # not try to collect through a transport for a powered-off snapshot.
        lease.collect_product_logs()
    lease.capture.retire_vm_ownership()
    if mode == 'offline':
        lease.source.shutdown(lease.guard, requested=False, request=transport.poweroff)
        lease.guard(off=True)
    preparation('Taking snapshot ' + name)
    from online_snapshot import disconnected_network, publish
    with timed_stage('snapshot-capture'), (
            disconnected_network(lease) if mode == 'online' else nullcontext()):
        lease.create_installed(mode=mode)
        if mode == 'online':
            publish(lease, setup, host_key)
    # A completed snapshot is reusable across runs, including interrupted runs.
    lease.state.pop('e2e_snapshot', None)
    lease.save('running' if mode == 'online' else 'isolated')
    suite.prepared = True
    if system.watch_progress is not None:
        system.watch_progress.suite_prepared()
    return True
