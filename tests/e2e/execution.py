"""Public selected attempts using the existing VM lease and evidence gate.

Scenario modules are trusted checkout code, loaded only after independent input
capture. Cases restore their declared snapshot under one suite lease.
"""

import copy
from functools import cache
import importlib
import json
import os
from pathlib import Path
import sys
import time
import tempfile
import threading
import uuid

from fixture_credentials import FixtureCredentials, preflight as credential_preflight
from leased_recording import LeasedScenario
from private_artifacts import EvidenceError, PrivateCollector, require
from provenance import VerifiedInputs, preflight_source
from recording import ScenarioRecorder
from tools.e2e_progress import Progress
from tools.regression_events import write_event
from tools.test_results import OBSERVATION_BLOCKED_STATUS

ROOT = Path(__file__).resolve().parents[2]
SUITE_INPUT_FIELDS = ('inventory_sha256', 'package_sha256',
                      'environment_id', 'baseline_sha256')
sys.path.insert(0, str(ROOT / 'tests/integration'))
import graphical_backend
from owned_commands import Commands, cancellable, cancellation_requested
from product_failure_observation import FailureObservation
import system_runner as system
sys.path.pop(0)

OBSERVATION_BLOCKED = 'observation-blocked'


class CaseFailureObservation:
    """Keep one verdict across the owned setup, boot and snapshot boundaries."""

    def __init__(self, *, require_current):
        self.observers = []
        self.boundaries = []
        self.require_current = require_current

    def start(self, transport, boundary, *, at_boot=False):
        if boundary == 'restored-current-snapshot' and boundary in self.boundaries:
            self.observers[-1].attach(transport)
            return
        observer = transport.product_failures or FailureObservation(transport)
        if observer not in self.observers:
            self.observers.append(observer)
        self.boundaries.append(boundary)
        observer.start(at_boot=at_boot)

    def result(self):
        evaluations = [observer.finish() for observer in self.observers]
        diagnostics = [diagnostic for result in evaluations for diagnostic in result.diagnostics]
        reached_case = any(boundary in ('product-free-start', 'current-build-startup',
                                       'restored-current-snapshot') for boundary in self.boundaries)
        if not reached_case:
            diagnostics.append('Product fault observation did not reach guest readiness')
        current = not self.require_current or 'verified-current-build' in self.boundaries
        if not current:
            diagnostics.append('Product fault observation did not reach verified current-build execution')
        return {'boundaries': self.boundaries, 'diagnostics': diagnostics,
                'complete': reached_case and current and all(result.complete for result in evaluations),
                'observed_spans': sum(observer.observed_spans for observer in self.observers),
                'unexpected': sum(len(result.unexpected) for result in evaluations)}


def attempt_failure(error):
    """Retain reviewed provenance refusals even before a recorder exists.

    Do not serialize arbitrary exception text, including code-shaped account
    names or secrets. Unknown failures keep the generic infrastructure code.
    """
    if isinstance(error, KeyboardInterrupt):
        return 'execution:interrupted'
    codes = {
        'provenance:source-changed', 'provenance:assets-changed',
        'provenance:baseline-changed', 'provenance:package-source-mismatch',
        'provenance:baseline-state-changed', 'provenance:baseline-proof-changed',
        'provenance:baseline-identity-changed', 'provenance:file-changed',
        'provenance:file-replaced', 'provenance:tree-changed',
        'provenance:source-preflight-failed', 'provenance:capture-failed',
        'provenance:recheck-failed',
        'execution:installed-snapshot-suite-required',
    }
    if isinstance(error, EvidenceError) and len(error.args) == 1:
        code = error.args[0]
        if type(code) is str and code in codes:
            return code
    if (isinstance(error, system.Error) and len(error.args) == 1
            and type(error.args[0]) is str
            and error.args[0] == 'baseline:preparation-outdated'):
        return error.args[0]
    return 'execution:attempt-failed'


def failure_location(error):
    """Static checkout locations only: no exception text, source, or locals."""
    locations = []
    frame = error.__traceback__
    while frame is not None:
        path = Path(frame.tb_frame.f_code.co_filename)
        if (path.is_absolute() and path.is_relative_to(ROOT)
                and path.suffix == '.py' and path.is_file() and path.resolve() == path):
            relative = path.relative_to(ROOT)
            if relative.parts[0] in ('tests', 'tools'):
                locations.append({'path': relative.as_posix(), 'line': frame.tb_lineno})
        frame = frame.tb_next
    return locations[-8:]


@cache
def event_api():
    """One public libvirt event loop per controller process, across cases."""
    api = importlib.import_module('libvirt')
    api.virEventRegisterDefaultImpl()
    def events():
        while True:
            api.virEventRunDefaultImpl()
    threading.Thread(target=events, daemon=True, name='libvirt-events').start()
    return api


def open_source():
    """Each independent attempt owns and closes its separate connection."""
    guestfs = importlib.import_module('guestfs')
    api = event_api()
    return system.baseline.LibvirtSource(api), guestfs


def load_callback(case, verified):
    """Execute the selected trusted checkout callback using its current bytes."""
    relative = case['executable']['path']
    path = verified.root / relative
    require(path.suffix == '.py' and path.resolve() == path and path.is_file(),
            'execution:unsafe-callback')
    verified.recheck()
    data = path.read_bytes()
    namespace = {'__file__': str(path), '__name__': 'onpc_e2e_scenario'}
    exec(compile(data, str(path), 'exec'), namespace)
    callbacks = namespace.get('E2E_CASES')
    require(type(callbacks) is dict, 'execution:callback-registry-required')
    callback = callbacks.get(case['executable']['test_id'])
    require(callable(callback), 'execution:callback-missing')
    verified.recheck()
    return callback


class ScenarioContext:
    """Prepared inputs for trusted callbacks; the lease remains the only owner.

    Use run_worker once to retain its actual cleanup proof. Provisioning helpers
    use credentials/guestfs within declared setup steps, before worker startup.
    No arbitrary guest command, checkpoint or alternate VM selector is exposed.
    """

    def __init__(self, recorder, verified, directory, commands, guestfs, host_key, credentials):
        self.recorder, self.verified = recorder, verified
        self.directory, self.commands = directory, commands
        self.guestfs, self.host_key, self.credentials = guestfs, host_key, credentials
        self.lease = verified.lease
        self.worker = None
        self._worker_started = False
        self.failure_observation = None
        self.resumed_snapshot = False

    def run_worker(self, *, observe, validate, authenticate=False, serial=False, timeout=600,
                   guarded_observe=None):
        require(not self._worker_started, 'execution:worker-already-attempted')
        self._worker_started = True
        try:
            self.worker = self.recorder.run_worker(
                self.verified, self.directory, self.lease, self.lease.ledger,
                observe=observe, validate=validate, timeout=timeout,
                credentials=self.credentials if authenticate else None, serial=serial,
                **({'guarded_observe': guarded_observe} if guarded_observe is not None else {}))
        except BaseException as error:
            retained = getattr(error, 'onpc_worker_result', None)
            if isinstance(retained, dict):
                self.worker = copy.deepcopy(retained)
            raise
        return copy.deepcopy(self.worker)


def attempt(plan, case, *, root=ROOT, expected_inputs=None, progress=None, suite=None):
    """Retain preparation failures even when no ScenarioRecorder can exist yet."""
    run_id = 'scenario-' + uuid.uuid4().hex
    ledger = system.RunLedger()
    source = lease = collector = context = host_before = bridge = None
    commands = suite.commands if suite is not None else Commands()
    lifecycle_upgrade = 'digest-verified-activation-packages' in case['preconditions']
    failure_observation = CaseFailureObservation(require_current=lifecycle_upgrade)
    report = {'schema_version': 1, 'run_id': run_id, 'case_id': case['case_id'],
              'outcome': 'failed', 'acceptance_candidate': None, 'inputs': None,
              'first_failure': None, 'lease_phase': None,
              'scope': 'independent-scenario-attempt'}
    desktop_session = plan.get('desktop_session')
    if desktop_session:
        report['requested_desktop_session'] = desktop_session
    if suite is not None:
        report['verification_scope'] = 'suite-boundaries'
    sequence = 0
    progress = progress if progress is not None else Progress(plan['cases'])
    progress.prepare(case['case_id'])

    def fail(category, code):
        ledger.fail_outcome(category, code)
        report['outcome'] = 'failed'
        if report['first_failure'] is None:
            report['first_failure'] = {'category': category, 'code': code}

    def checkpoint(event):
        nonlocal sequence
        sequence += 1
        try:
            collector.save_report(f'invocation-{sequence:06d}', {
                **report, **ledger.data(), 'event': event})
        except BaseException:
            fail('collection', 'execution:report-failed')
            raise

    try:
        credentials = FixtureCredentials()
        collector = PrivateCollector(run_id=run_id,
                                     secrets=credentials.variables.registered_secrets)
        import vm_config
        report['evidence_directory'] = str(collector.path)
        checkpoint('preparation-started')
        with ledger.measure('preparation', operation='prerequisites'):
            # Keep retained worker PNGs inside the existing guarded export
            # scope, including when the caller has configured another TMPDIR.
            from tools.test_retention import allocate
            directory = Path(allocate(tempfile.mkdtemp, prefix='onpc-graphical-smoke-', dir='/tmp'))
            directory.chmod(0o700)
            report['raw_directory'] = str(directory)
            private = directory / 'private'
            private.mkdir(mode=0o700)
            commands.directory = private
            if suite is None or not suite.backend_checked:
                graphical_backend.check(commands)
                if suite is not None:
                    suite.backend_checked = True
            if ('fixture-credentials-via-secret-api' in case['preconditions'] and
                    (suite is None or not suite.credentials_checked)):
                credential_preflight(commands)
                if suite is not None:
                    suite.credentials_checked = True
        with ledger.measure('preparation', operation='asset-staging'):
            staged = directory / 'assets'
            from suite_lease import needs_installed
            installed_consumer = needs_installed(case)
            product_free_consumer = 'declared-package-lifecycle-fixture' in case['preconditions']
            notes_upgrade = 'installed-release-notes-upgrade' in case['preconditions']
            upgrade_consumer = lifecycle_upgrade or notes_upgrade
            require(not lifecycle_upgrade or product_free_consumer,
                    'execution:upgrade-product-free-required')
            require(not notes_upgrade or installed_consumer,
                    'execution:upgrade-installed-snapshot-required')
            fixture_selection = plan.get('fixture_selection')
            from serial_harness import recorded_serial_case, validate_fixture_input
            recorded_serial_consumer = recorded_serial_case(case)
            if recorded_serial_consumer:
                targets = vm_config.fixture_targets()
                target = targets.get(vm_config.selected().name)
                require(target is not None,
                        'fixtures:recorded-serial-target-not-qualified')
                fixture_selection = validate_fixture_input(fixture_selection, target=target)
            package_only = (installed_consumer or product_free_consumer or recorded_serial_consumer
                            ) and fixture_selection is not None
            asset_source = system.artifact_source(Path(plan['artifacts']))
            stage_assets = system.stage_upgrade_assets if upgrade_consumer else system.stage_assets
            stage_assets(asset_source, staged, commands,
                         **({'package_only': True} if package_only else {}),
                         **({'catalogue_update': True}
                            if case['scenario_id'] == 'E2E-020' else {}))
            staged.chmod(0o700)
            source_check = preflight_source(staged, root=root, upgrade=upgrade_consumer,
                **({'package_only': True} if package_only else {}))
        with ledger.measure('preparation', operation='helper-staging'):
            # bootstrap binds the guest's observation marker to this exact
            # selected input document. Stage it before acquiring the VM; a
            # ready callback cannot substitute for this preparation input.
            bootstrap_inputs = {'schema_version': 1, 'scope': 'e2e-observation',
                'source_sha256': source_check['source_sha256'],
                'inventory_sha256': plan['inventory_sha256'], 'case': case}
            input_directory = directory / 'input'
            require(not installed_consumer or suite is not None,
                    'execution:installed-snapshot-suite-required')
            if installed_consumer or product_free_consumer:
                from installed_setup import stage
                stage(directory, staged, bootstrap_inputs,
                      upgrade=upgrade_consumer,
                      **({'bundle': suite.input_bundle(root)} if suite is not None else {}),
                      **({'package_only': True} if package_only else {}))
                staged = input_directory
            else:
                input_directory.mkdir(mode=0o700)
                with (input_directory / 'selected-inputs.json').open('xb') as stream:
                    os.fchmod(stream.fileno(), 0o600)
                    stream.write(system.baseline.encode(bootstrap_inputs))
                    stream.flush()
                    os.fsync(stream.fileno())
            print('e2e:bootstrap-inputs-staged', file=sys.stderr, flush=True)
        with ledger.measure('preparation', operation='lease-acquisition'):
            if suite is None:
                host_before = system.host_fingerprint(commands)
                source, guestfs = open_source()
                lease = system.Lease(source, commands,
                    lambda disk, digest: system.baseline.inspect_guest(guestfs, disk, digest),
                    ledger=ledger, graphics_type='vnc')
            else:
                source, guestfs, lease = suite.acquire(ledger)
        with lease, lease.repair_failure(case['case_id']):
            try:
                with ledger.measure('preparation', operation='snapshot-readiness'):
                    if suite is None:
                        lease.prepare()
                    else:
                        if lease.__dict__.get('_fixture_provision_state') is not None:
                            from tools.fixture_provision import reset_after_restore
                            reset_after_restore(lease)
                        if product_free_consumer:
                            # This boundary consumes the clean baseline directly;
                            # it must not create/install an app snapshot first.
                            if lease._fast:
                                lease.restore_installed = False
                                lease.stop()
                            lease.prepare()
                            lease.restore_installed = (lease.installed_name is not None
                                                       and needs_installed(suite.next_case))
                        else:
                            suite.prepare_case(case, directory, staged, bootstrap_inputs, root=root,
                                               observe_failures=failure_observation.start)
                with ledger.measure('bootstrap', operation='bootstrap-payload'):
                    host_key = system.bootstrap(commands, lease, directory, guestfs,
                        observation_only=not installed_consumer,
                        **({'e2e_installed': True} if package_only and installed_consumer else {}),
                        **({'e2e_product_free': True} if product_free_consumer or recorded_serial_consumer else {}))
                    lease.guard(off=True)
                    lease.save('isolated')
                with ledger.measure('preparation', operation='provenance'):
                    verified = VerifiedInputs(lease=lease, assets=staged, root=root,
                                              upgrade=upgrade_consumer,
                                              plan={**plan, 'cases': [case]},
                                              **({'package_only': True} if package_only else {}))
                    if suite is not None:
                        suite.verified = verified
                    report['inputs'] = verified.inputs
                    require(verified.inputs['inventory_sha256'] == plan['inventory_sha256'],
                            'execution:selection-inputs-changed')
                    # Source may change between cases. Each staged asset tree is
                    # independently verified and includes case-specific helpers
                    # and selection inputs, so its digest is also per attempt.
                    require(expected_inputs is None or all(
                            verified.inputs[key] == expected_inputs[key]
                            for key in SUITE_INPUT_FIELDS),
                            'execution:invocation-inputs-changed')
                    contract = verified.contract(run_id=run_id, selector=case['case_id'])
                    require(contract.plan['cases'] == [case], 'execution:selection-changed')
                    recorder = ScenarioRecorder(contract, collector, progress=progress)
                    lease.watch_progress = recorder.progress
                    context = ScenarioContext(recorder, verified, directory, commands,
                                              guestfs, host_key, credentials)
                    context.failure_observation = failure_observation
                    context.resumed_snapshot = getattr(lease, 'online_pending', False)
                    if context.resumed_snapshot:
                        lease.observe_restored_failures = failure_observation.start
                    context.installed_snapshot = (lease.installed_name
                        if suite is not None and installed_consumer else None)
                    context.fixture_selection = fixture_selection
                    context.desktop_session = desktop_session

                    def cleanup(_recorder, held):
                        if suite is None:
                            require(system.host_fingerprint(commands) == host_before,
                                    'execution:host-changed')
                        worker = context.worker or {}
                        return {'lease_phase': held.state['phase'], 'vm_off': True,
                                'baseline_restored': held.state['phase'] == 'complete',
                                'host_preserved': True, 'source_preserved': True,
                                'owned_processes_stopped': not context._worker_started or (
                                    worker.get('worker_stopped') is True
                                    and worker.get('callback_closed') is True)}

                    bridge = LeasedScenario(recorder, verified, cleanup=cleanup)
                    checkpoint('preparation-complete')
                with ledger.measure('test'):
                    bridge.execute(lambda r: load_callback(case, verified)(r, context))
                    if desktop_session:
                        observed_session = getattr(context, 'observed_desktop_session', None)
                        require(observed_session == desktop_session, 'execution:desktop-session-unverified')
                        report['desktop_session'] = observed_session
                    progress.prepare_next()
            except BaseException as error:
                # Persist before Lease.__exit__ starts restoration, including
                # preparation failures before a recorder or finalizer exists.
                report.setdefault('failure_location', failure_location(error))
                if context is not None and context.recorder.records:
                    failures = context.recorder.records[-1]['failures']
                    for failure in failures:
                        fail(failure['category'], failure['code'])
                if report['first_failure'] is None:
                    fail('infrastructure', attempt_failure(error))
                try:
                    checkpoint('before-lease-cleanup')
                except BaseException:
                    pass
                raise
        report['acceptance_candidate'] = bridge.result()
        for category in ledger.outcomes:
            if category != 'product':
                ledger.pass_outcome(category)
        report['outcome'] = 'passed'
    except BaseException as error:
        # Lease restoration/finalization/release may have failed after the
        # callback returned. Keep those domains instead of blaming the product.
        report['interrupted'] = isinstance(error, KeyboardInterrupt)
        report.setdefault('failure_location', failure_location(error))
        if context is not None and context.recorder.records:
            for failure in context.recorder.records[-1]['failures']:
                fail(failure['category'], failure['code'])
        if report['first_failure'] is None and ledger.first_failure_category is not None:
            for category, value in ledger.outcomes.items():
                if value['category'] == ledger.first_failure_category:
                    report['first_failure'] = {'category': category, 'code': value['category']}
                    break
        if report['first_failure'] is None:
            fail('infrastructure', attempt_failure(error))
    finally:
        with ledger.measure('cleanup'):
            if host_before is not None:
                try:
                    require(system.host_fingerprint(commands) == host_before,
                            'execution:host-changed')
                except BaseException:
                    fail('cleanup', 'execution:host-preservation-failed')
            if source is not None and suite is None:
                try:
                    source.close()
                except BaseException:
                    fail('cleanup', 'execution:connection-close-failed')
        report['lease_phase'] = lease.state['phase'] if lease and lease.state else None
        if lease is not None:
            report['baseline_verification'] = dict(lease.capture.verification_totals)
        if any(v['outcome'] == 'failed' for v in ledger.outcomes.values()):
            report['outcome'] = 'failed'
        observation = report['product_failure_observation'] = failure_observation.result()
        if observation['unexpected']:
            fail('product', 'execution:unexpected-product-fault')
        elif report['outcome'] == 'passed':
            if observation['complete']:
                ledger.pass_outcome('product')
            else:
                report['outcome'] = OBSERVATION_BLOCKED
        if collector is not None:
            try:
                checkpoint('attempt-terminal-candidate')
                collector.verify([artifact for record in context.recorder.records
                                  for artifact in record['artifacts']] if context else [])
            except BaseException:
                fail('collection', 'execution:final-report-failed')
            finally:
                try:
                    collector.close()
                except BaseException:
                    fail('collection', 'execution:collector-close-failed')
        report.update(ledger.data())
    return report


def emit_progress(kind, **fields):
    # Dashboard telemetry only; the post-close report and exit status remain
    # authoritative, including failures after the last scenario completes.
    if kind in ('started', 'finished'):
        fields['monotonic_ns'] = time.monotonic_ns()
    write_event(sys.stdout, kind, **fields)


@cancellable
def main(plan):
    require(os.geteuid() == os.getegid() == 0, 'execution:root-required')
    from suite_lease import needs_installed
    from serial_harness import recorded_serial_case, validate_fixture_input
    if any(recorded_serial_case(case) for case in plan['cases']):
        import vm_config
        targets = vm_config.fixture_targets()
        target = targets.get(vm_config.selected().name)
        require(target is not None,
                'fixtures:recorded-serial-target-not-qualified')
        plan = {**plan, 'fixture_selection': validate_fixture_input(
            plan.get('fixture_selection'), target=target)}
    if any(needs_installed(case) for case in plan['cases']):
        from e2e_fixture_preparation import validate_input
        plan = {**plan, 'fixture_selection': validate_input(plan.get('fixture_selection'))}
    if any('declared-package-lifecycle-fixture' in case['preconditions'] for case in plan['cases']):
        from e2e_fixture_preparation import validate_input
        plan = {**plan, 'fixture_selection': validate_input(plan.get('fixture_selection'), product_free=True)}
    # Read configuration before artifacts, progress threads or a VM lease.
    from test_account_password import read_password
    password = read_password()
    from watch_activity import secret
    secret(password)
    require(Path.cwd() == ROOT == system.baseline.guest_contract.CHECKOUT,
            'execution:checkout')
    os.umask(0o077)
    interrupted = False
    blocked = None
    report = {'schema_version': 1, 'scope': plan['scope'], 'outcome': 'failed',
              'inventory_sha256': plan['inventory_sha256'],
              'ready_only': plan.get('ready_only', False),
              'excluded_pending_cases': plan.get('excluded_pending_cases', []),
              'expected_cases': [c['case_id'] for c in plan['cases']], 'attempts': []}
    if 'desktop_session' in plan:
        report['requested_desktop_session'] = plan['desktop_session']
    collector = None
    progress = Progress(plan['cases'])
    progress.suite_preparation('Checking prerequisites')
    from e2e_watch import ProgressPublication
    from installed_setup import timed_stage
    from suite_lease import Suite
    publication = ProgressPublication(progress)
    suite = Suite(open_source)
    previous_progress = system.watch_progress
    system.watch_progress = progress
    try:
        # This final report owns the invocation outcome. Per-case acceptance
        # files are candidates until release, close and report validation pass.
        collector = PrivateCollector(run_id='invocation-' + uuid.uuid4().hex, secrets=[password])
        try:
            report['evidence_directory'] = str(collector.path)
            collector.save_report('invocation-started', report)
            emit_progress('collection', total=len(report['expected_cases']),
                          nodeids=report['expected_cases'])
            expected_inputs = None
            try:
                for index, case in enumerate(plan['cases']):
                    suite.next_case = (plan['cases'][index + 1]
                        if index + 1 < len(plan['cases']) else None)
                    emit_progress('started', nodeid=case['case_id'])
                    result = attempt(plan, case, expected_inputs=expected_inputs, progress=progress,
                                     **({'suite': suite} if suite is not None else {}))
                    report['attempts'].append(result)
                    collector.save_report(f'attempt-{len(report["attempts"]):06d}', result)
                    interrupted = (result.get('interrupted', False)
                                   and not result.get('non_cancellation_failure', False))
                    if interrupted:
                        break
                    if result['outcome'] == OBSERVATION_BLOCKED:
                        blocked = result
                        break
                    if result['outcome'] != 'passed':
                        for diagnostic in result['product_failure_observation']['diagnostics']:
                            print(f'{case["case_id"]}: {diagnostic}', file=sys.stderr, flush=True)
                        emit_progress('failure', nodeid=case['case_id'], when='call',
                                      detail='E2E scenario failed; see retained attempt evidence.')
                    emit_progress('finished', nodeid=case['case_id'])
                    if result['outcome'] != 'passed':
                        break
                    expected_inputs = result['inputs']
            finally:
                if suite is not None:
                    try:
                        with timed_stage('suite-final-audit'):
                            suite.close()
                        report['suite_cleanup'] = {'outcome': 'passed'}
                    except BaseException as error:
                        report['suite_cleanup'] = {
                            'outcome': 'failed',
                            'failure_location': failure_location(error),
                        }
                        raise
                    finally:
                        if suite.lease is not None:
                            report['baseline_verification'] = dict(suite.lease.capture.verification_totals)
            if not interrupted and blocked is None:
                require(report['expected_cases'] and
                        [a['case_id'] for a in report['attempts']] == report['expected_cases'] and
                        all(a['outcome'] == 'passed' for a in report['attempts']),
                        'execution:incomplete-invocation')
            collector.verify([])
            report['outcome'] = ('failed' if interrupted else
                                 OBSERVATION_BLOCKED if blocked is not None else 'passed')
        except BaseException:
            interrupted = False
            report['outcome'] = 'failed'
            report['failure'] = 'execution:invocation-failed'
        finally:
            collector.save_report('invocation-terminal-candidate', report)
            collector.verify([])
    except BaseException:
        interrupted = False
        report['outcome'] = 'failed'
        report['failure'] = 'execution:invocation-report-failed'
    finally:
        system.watch_progress = previous_progress
        try:
            publication.close()
        except BaseException:
            interrupted = False
            report['outcome'] = 'failed'
            report['failure'] = 'execution:invocation-progress-close-failed'
        if collector is not None:
            try:
                collector.close()
            except BaseException:
                interrupted = False
                report['outcome'] = 'failed'
                report['failure'] = 'execution:invocation-close-failed'
    if blocked is not None:
        nodeid = blocked['case_id']
        diagnostics = blocked['product_failure_observation']['diagnostics']
        for diagnostic in diagnostics:
            print(f'{nodeid}: {diagnostic}', file=sys.stderr, flush=True)
        if report['outcome'] == 'failed':
            emit_progress('failure', nodeid=nodeid, when='call',
                          detail='E2E invocation failed after the scenario; see retained evidence.')
            emit_progress('finished', nodeid=nodeid)
        else:
            emit_progress('product-failure-observation', nodeid=nodeid, outcome='blocked',
                          diagnostics=diagnostics)
    emit_progress('vm-cleanup', interrupted=interrupted or (
                      report['outcome'] == 'passed' and cancellation_requested()),
                  passed=report.get('suite_cleanup', {}).get('outcome') == 'passed'
                  and all(attempt.get('outcomes', {}).get('cleanup', {}).get('outcome') == 'passed'
                          for attempt in report['attempts']))
    # Caller exit status and this post-close result are the terminal authority.
    print(json.dumps(report, sort_keys=True))
    if report['outcome'] == OBSERVATION_BLOCKED:
        return OBSERVATION_BLOCKED_STATUS
    return 0 if report['outcome'] == 'passed' else 1
