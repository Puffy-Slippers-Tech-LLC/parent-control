"""Saved time across one guarded, real package update; engineering fixture only.

The runner calls prepare after the previous package's boot, verify_updated after
the native update and verify_reboot after the candidate's boot, in one attempt.
The previous package selects the history. An explicit feature-bearing pair
checks saved records and a pending transition; the newest earlier release
checks a grant that predates the record store. Public customer cases stay
separate.
"""

from dataclasses import replace
import json
import os
from pathlib import Path
import pwd
import time

import system_guest as guest
from system_assertions import accepted, account_property, call
from system_caller import FixturePassword, PersistentCaller, TextAgent
from system_graphical_expiry import password_session, wait_for
from system_previous_upgrade import binding, boot, load_state, save_state
from system_removal import GRANTS, LIMITS, grant_record, installed_grant_store
from system_session_expiry import grant, identities

FEATURE_MODULE = Path('/usr/lib/oh-no-parent-control/broker/oh_no_parent_control/grant_store.py')
MIGRATION_MARKER = Path('/var/lib/oh-no-parent-control/migration-in-progress')
DAILY_MINUTES = 30
SAVED_SECONDS = 611
FIXED_SECONDS = 14400  # Outlasts the update and reboot, so the tuple stays live.
RELEASE_GRANT_SECONDS = 43200
REPLACEMENT_SECONDS = 900
SCHEMA1_COMMIT = '0be15fa5433d4375ee9ad522f1ced5254f1683f9'
ACCOUNTS_USER = 'org.freedesktop.Accounts.User'
RECOVERY_PENDING = guest.BUS + '.Error.RecoveryPending'
BUSY = guest.BUS + '.Error.Busy'


def prepare(record, request_entry):
    marker = guest.guard()
    guest.wait_for_boot()
    previous = guest.PAYLOAD / ('previous-package' + guest.package_path().suffix)
    installed = json.loads((guest.PAYLOAD / 'results/previous-install.json').read_text())
    guest.require(boot() != installed['boot'] and guest.reboot_cleared() and
                  guest.sha(previous) == installed['previous_package_sha256'],
                  'saved-grant-update:previous-package-not-booted')
    old = guest.package_identity(previous, installed=True)
    source = json.loads((guest.PAYLOAD / 'previous-inputs.json').read_text())['source']
    release = source.get('release_name')
    feature = release is None
    guest.require((source.get('revision') == SCHEMA1_COMMIT if feature else release == 'v2.0') and
                  FEATURE_MODULE.is_file() is feature and guest.sha(previous) != marker['package_sha256'],
                  'saved-grant-update:previous-package-history')
    record('onpc.saved-grant-update.packages', json.dumps({
        'history': 'schema-1' if feature else 'pre-store',
        'previous_release': release, 'previous_version': old,
        'candidate_version': guest.package_identity(guest.package_path()),
        'previous_sha256': guest.sha(previous), 'candidate_sha256': marker['package_sha256'],
    }, sort_keys=True))
    accounts = identities()
    state = {'schema': 1, 'binding': binding(marker), 'boot': boot(), 'old_version': old,
             'feature': feature, 'accounts': accounts}
    state.update(prepare_feature(accounts, record, request_entry) if feature else
                 prepare_release(accounts, record))
    save_state(state)


def prepare_feature(accounts, record, request_entry):
    parent, child, other = accounts['parent'], accounts['child'], accounts['other']
    for uid in (child, other):
        accepted(call(parent, 'SetParentControl', '(ubu)', (uid, True, DAILY_MINUTES)))
    module = installed_grant_store()
    guest.require(module.FORMAT_VERSION == 1, 'saved-grant-update:previous-store-not-schema-1')
    store = module.GrantStore(GRANTS)
    current = store.load(child, pwd.getpwuid(child).pw_name)
    guest.require(not current.has_state, 'saved-grant-update:saved-fixture-not-fresh')
    # A nondefault app choice makes its preservation observable.
    written = store.write(replace(current, saved=module.SavedBalance(SAVED_SECONDS, True)))
    saved, saved_digest = grant_record(child)
    guest.require(saved == written.document(), 'saved-grant-update:saved-fixture-readback')
    guest.activate_broker()
    verify_saved(accounts, saved, previous_digest=saved_digest)
    record('onpc.saved-grant-update.broker-restart', 'exact-saved-seconds-and-app-choice')
    require_fresh_desktop(other)
    grant(other, FIXED_SECONDS)
    guest.prepare_activation_greeter()
    session = enter_fresh_desktop(other, request_entry)
    # Match the package's exclusion boundary. Recent desktop clients can queue
    # activation and cancel the stop job even though the marker blocks startup.
    # Mask only during the stop and leave the marker in place for migration.
    guest.require(not os.path.lexists(MIGRATION_MARKER), 'saved-grant-update:marker-present')
    MIGRATION_MARKER.touch(mode=0o644, exist_ok=False)
    mask = guest.runtime_service_mask(guest.BROKER, category='saved-grant-update')
    try:
        guest.run(['systemctl', 'stop', guest.BROKER], timeout=60)
    finally:
        guest.remove_runtime_service_mask(guest.BROKER, mask, category='saved-grant-update')
    guest.require(guest.run(['systemctl', 'show', '--property=ActiveState', '--value', guest.BROKER])
                  in ('inactive', 'failed'), 'saved-grant-update:broker-not-stopped')
    current = store.load(other, pwd.getpwuid(other).pw_name)
    running = tuple(account_property(other, LIMITS, 'ActiveExtension'))
    guest.require(not current.has_state and running[0] + 1 <= time.time() < sum(running),
                  'saved-grant-update:running-fixture-not-fresh')
    # Schema 1 allowed this saved balance and fixed timer to coexist. The old
    # intent was durable but its native write never happened. Its unrealized
    # destination is deliberately distinct from both legitimate balances.
    prior = module.SavedBalance(SAVED_SECONDS, True)
    abandoned = module.SavedBalance(prior.seconds + running[1] - 1, True)
    intent = module.PauseIntent(running, (running[0], 1), abandoned)
    written = store.write(replace(current, saved=prior, fixed=module.FixedGrant(running, False),
                                  intent=intent))
    pending, _ = grant_record(other)
    guest.require(pending == written.document(), 'saved-grant-update:pending-fixture-readback')
    record('onpc.saved-grant-update.prepared',
           'saved-record-survived-restart; second-child-active-with-legacy-grants-and-pending-pause')
    return {'saved': saved, 'pending': pending, 'running': list(running), 'desktop': session}


def prepare_release(accounts, record):
    child = accounts['child']
    guest.require(not os.path.lexists(GRANTS), 'saved-grant-update:grant-store-before-feature')
    accepted(call(accounts['parent'], 'SetParentControl', '(ubu)', (child, True, DAILY_MINUTES)))
    approve_fixed(accounts, RELEASE_GRANT_SECONDS, allow_soft=True)
    running = account_property(child, LIMITS, 'ActiveExtension')
    guest.require(len(running) == 2 and running[1] >= RELEASE_GRANT_SECONDS and
                  running[0] <= time.time() < sum(running), 'saved-grant-update:grant-not-running')
    record('onpc.saved-grant-update.prepared', 'earlier-release-immediate-grant; no-grant-store')
    return {'running': running}


def approve_fixed(accounts, seconds, *, allow_soft):
    parent, child = accounts['parent'], accounts['child']
    password = FixturePassword()
    password.install(parent)
    other_parent = pwd.getpwnam('onpc-parent-casey').pw_uid
    kiosk = json.loads(Path('/etc/oh-no-parent-control/config.json').read_text())['kiosk_uid']
    with PersistentCaller(kiosk) as caller, TextAgent(caller) as agent:
        caller.send({'kind': 'call', 'method': 'RequestAccess', 'signature': '(uuub)',
                     'args': (child, parent, seconds, allow_soft)})
        agent.prompt(parent, other_parent)
        agent.authenticate(password)
        guest.require(accepted(caller.receive())[1] == 'approved',
                      'saved-grant-update:request-not-approved')


def status_reply(accounts, child):
    return call(accounts['parent'], 'GetGrantStatus', '(uu)', (child, 0))


def settled_status(accounts, child, *, previous=False):
    def read():
        reply = status_reply(accounts, child)
        if reply.get('error') in (BUSY, RECOVERY_PENDING):
            return None
        result = accepted(reply, category='saved-grant-update:grant-status-unavailable')
        guest.require(previous or len(result) == 13, 'saved-grant-update:grant-status-shape')
        return result

    return wait_for(read, 'saved-grant-update:grant-status-did-not-settle')


def verify_saved(accounts, saved, *, previous_digest=None):
    child = accounts['child']
    previous = previous_digest is not None
    status = settled_status(accounts, child, previous=previous)
    expected = saved if previous else migrated(saved, legacy_saved=False, revision=saved['revision'] + 1)
    observed, digest = grant_record(child)
    # The previous package replies with an earlier, unreleased field order.
    reported = (SAVED_SECONDS in status and 'none' in status if previous else
                status[3] == status[6] == SAVED_SECONDS and status[5] == 0 and status[7:9] == ['none', 0])
    guest.require(status[0] == expected['revision'] and reported and observed == expected and
                  (not previous or digest == previous_digest),
                  'saved-grant-update:saved-seconds-or-app-choice-changed')


def require_fresh_desktop(child):
    guest.require(password_session(child) is None and
                  account_property(child, ACCOUNTS_USER, 'AutomaticLogin') is False,
                  'saved-grant-update:desktop-fixture-not-fresh')


def enter_fresh_desktop(child, request_entry):
    require_fresh_desktop(child)
    request_entry()
    return wait_for(lambda: active_unlocked_session(child),
                    'saved-grant-update:child-desktop-not-ready', timeout=240)


def active_unlocked_session(child):
    current = password_session(child)
    if (current is not None and current[1]['LockedHint'] == 'no' and guest.run([
            'loginctl', 'show-session', current[0], '--property=Active', '--value']) == 'yes'):
        return current[0]
    return None


def require_active_unlocked(child, session):
    guest.require(active_unlocked_session(child) == session,
                  'saved-grant-update:original-desktop-not-active-and-unlocked')


def migrated(record, **changes):
    """Expect schema 2 for a schema 1 record: a soft-app yes covers the whole amount."""
    def saved(balance):
        return balance and {'seconds': balance['seconds'],
                            'soft_app_seconds': balance['seconds'] if balance['allow_soft_blocked_apps'] else 0}

    result = dict(record, version=2, saved=saved(record['saved']))
    fixed = record['fixed']
    if fixed is not None:
        end = fixed['issued_at'] + fixed['duration']
        result['fixed'] = {'issued_at': fixed['issued_at'], 'duration': fixed['duration'],
                           'ended_by_pause': fixed['ended_by_pause'], 'credit_seconds': None,
                           'soft_app_end': end if fixed['allow_soft_blocked_apps'] else 0}
    if record['intent'] is not None:  # These fixtures hold only pause intents.
        result['intent'] = dict(record['intent'], saved=saved(record['intent']['saved']))
    return dict(result, **changes)


def migrated_pending(pending):
    return migrated(pending, legacy_saved=True)


def verify_fallback(state, record):
    accounts, session = state['accounts'], state['desktop']
    child = accounts['other']

    def recovering():
        reply = status_reply(accounts, child)
        if reply.get('error') == BUSY:
            return None
        guest.require(reply.get('error') == RECOVERY_PENDING and 'result' not in reply,
                      'saved-grant-update:legacy-grants-exposed-before-desktop-lock')
        return True

    wait_for(recovering, 'saved-grant-update:recovery-status-unavailable')
    pending = state['pending']
    expected = dict(migrated_pending(pending), intent=None, revision=pending['revision'] + 1)
    guest.require(grant_record(child)[0] == expected and
                  account_property(child, LIMITS, 'ActiveExtension') == state['running'],
                  'saved-grant-update:abandoned-pause-changed-legacy-entitlements')
    require_active_unlocked(child, session)
    record('onpc.saved-grant-update.fallback', 'old-pause-abandoned-once; active-desktop-unlocked; recovery-pending')
    # Model an ordinary lock outside the updater. A real Shell lock must reach
    # logind before this history can accept the broker's deferred merge.
    guest.run(['loginctl', 'lock-session', session], timeout=15)

    def locked():
        current = password_session(child)
        return current is not None and current[0] == session and current[1]['LockedHint'] == 'yes'

    wait_for(locked, 'saved-grant-update:normal-desktop-lock-missing')
    verify_merged(state, record)


def verify_merged(state, record):
    accounts = state['accounts']
    child = accounts['other']
    status = settled_status(accounts, child)
    observed, _ = grant_record(child)
    source = state['running']
    live = account_property(child, LIMITS, 'ActiveExtension')
    guest.require(live[0] == source[0] and 1 < live[1] < source[1] and sum(live) <= time.time(),
                  'saved-grant-update:legacy-timer-did-not-stop-at-one-cutover')
    saved = observed['saved']
    earned = max(0, source[1] - live[1])
    guest.require(isinstance(saved, dict) and
                  SAVED_SECONDS + max(0, earned - DAILY_MINUTES * 60) <= saved['seconds'] <= SAVED_SECONDS + earned,
                  'saved-grant-update:merged-balance-outside-cutover-bounds')
    # The prior saved balance carries app time. The old timer adds only desktop time.
    expected = dict(migrated_pending(state['pending']), legacy_saved=False, intent=None,
                    revision=state['pending']['revision'] + 3,
                    fixed={'issued_at': live[0], 'duration': live[1], 'credit_seconds': 0,
                           'ended_by_pause': True, 'soft_app_end': 0},
                    saved={'seconds': saved['seconds'], 'soft_app_seconds': SAVED_SECONDS})
    merged = (observed == expected and status[0] == expected['revision']
              and status[3] == status[6] == saved['seconds']
              and status[5] == 0 and status[7:9] == ['none', 0])
    if not merged:
        record('onpc.saved-grant-update.merge-mismatch', json.dumps({
            'record_fields': sorted(key for key in observed.keys() | expected.keys()
                                    if observed.get(key) != expected.get(key)),
            'expected_revision': expected['revision'],
            'recorded_revision': observed['revision'],
            'status_revision': status[0],
            'expected_saved_seconds': saved['seconds'],
            'expected_soft_app_seconds': SAVED_SECONDS,
            'saved_soft_app_seconds': saved.get('soft_app_seconds'),
            'available_saved_seconds': status[3],
            'stored_saved_seconds': status[6],
            'running_seconds': status[5],
            'running_mode': status[7],
            'running_deadline': status[8],
        }, sort_keys=True))
    guest.require(merged,
                  'saved-grant-update:merged-saved-grant-not-observed')


def verify_entered(state, request_entry):
    """Password sign-in starts the whole merged grant, whichever boot merged it."""
    child = state['accounts']['other']
    enter_fresh_desktop(child, request_entry)
    status = settled_status(state['accounts'], child)
    observed, _ = grant_record(child)
    source = state['running']
    live = account_property(child, LIMITS, 'ActiveExtension')
    # The merge keeps the old timer's time left at its stop, before this entry.
    guest.require(live[0] > source[0] and
                  SAVED_SECONDS + sum(source) - live[0] <= live[1] < SAVED_SECONDS + source[1],
                  'saved-grant-update:entry-did-not-start-the-whole-merged-grant')
    credit = observed['fixed']['credit_seconds']
    expected = dict(migrated_pending(state['pending']), legacy_saved=False, intent=None, saved=None,
                    revision=observed['revision'],
                    fixed={'issued_at': live[0], 'duration': live[1], 'credit_seconds': credit,
                           'ended_by_pause': False, 'soft_app_end': live[0] + SAVED_SECONDS})
    guest.require(observed == expected and 0 < live[1] - credit <= DAILY_MINUTES * 60 and
                  status[0] == observed['revision'] and status[4] > 0 and 0 < status[5] <= credit and
                  status[6] == 0 and status[7:9] == ['fixed', sum(live)],
                  'saved-grant-update:merged-running-grant-not-observed')


def verify_deadline(state):
    """Keep the old tuple and its deadline until a genuine fixed approval."""
    accounts = state['accounts']
    child = accounts['child']
    status = settled_status(accounts, child)
    guest.require(account_property(child, LIMITS, 'ActiveExtension') == state['running'] and
                  status[4] > 0 and status[5:7] == [0, 0] and
                  status[7:9] == ['deadline', sum(state['running'])],
                  'saved-grant-update:pre-store-deadline-changed')


def verify_before_activation(state):
    """Package migration may change the schema, but it cannot settle native work."""
    accounts = state['accounts']
    if state['feature']:
        require_active_unlocked(accounts['other'], state['desktop'])
        guest.require(grant_record(accounts['child'])[0] == migrated(state['saved'], legacy_saved=True)
                      and grant_record(accounts['other'])[0] == migrated_pending(state['pending'])
                      and account_property(accounts['other'], LIMITS, 'ActiveExtension') == state['running'],
                      'saved-grant-update:migration-changed-entitlements-before-activation')
    else:
        child = accounts['child']
        guest.require(not os.path.lexists(GRANTS / f'{child}.json') and
                      account_property(child, LIMITS, 'ActiveExtension') == state['running'],
                      'saved-grant-update:pre-store-grant-changed-before-activation')


def verify_updated(record):
    marker = guest.guard()
    state = load_state(marker)
    guest.require(boot() == state['boot'], 'saved-grant-update:update-boot-boundary')
    activation = json.loads((guest.PAYLOAD / 'results/update-activation.json').read_text())
    requested = activation['update_requested_reboot']
    guest.require(activation['package_sha256'] == marker['package_sha256'] and type(requested) is bool and
                  activation['same_version_reinstall'] is False,
                  'saved-grant-update:activation-evidence')
    guest.verify_package_files()
    guest.require(guest.package_identity(guest.package_path(), installed=True) != state['old_version'],
                  'saved-grant-update:package-version-unchanged')
    if requested:
        guest.require(guest.reboot_requested(), 'saved-grant-update:update-reboot-marker-lost')
        verify_before_activation(state)
        guest.verify_reboot_gate()
    else:
        guest.require(guest.reboot_cleared(), 'saved-grant-update:update-reboot-marker-unexpected')
        guest.activate_broker(restart=False)
        if state['feature']:
            verify_saved(state['accounts'], state['saved'])
            verify_fallback(state, record)
        else:
            verify_deadline(state)
    record('onpc.saved-grant-update.updated',
           'native-state-intact-until-reboot' if requested else 'broker-verified-after-activation')


def replace_deadline(state, record):
    accounts = state['accounts']
    child = accounts['child']
    began = int(time.time())
    approve_fixed(accounts, REPLACEMENT_SECONDS, allow_soft=False)
    finished = int(time.time())
    status = settled_status(accounts, child)
    observed, _ = grant_record(child)
    running = account_property(child, LIMITS, 'ActiveExtension')
    guest.require(began <= running[0] <= finished and
                  REPLACEMENT_SECONDS <= running[1] <= REPLACEMENT_SECONDS + DAILY_MINUTES * 60 and
                  sum(running) < sum(state['running']) and status[4] > 0 and
                  0 < status[5] <= REPLACEMENT_SECONDS and status[6] == 0 and
                  status[7:9] == ['fixed', sum(running)] and
                  observed['fixed'] == {'issued_at': running[0], 'duration': running[1],
                                        'credit_seconds': REPLACEMENT_SECONDS, 'ended_by_pause': False,
                                        'soft_app_end': 0} and
                  observed['saved'] is None and observed['intent'] is None and 'deadline' not in observed,
                  'saved-grant-update:fixed-approval-did-not-replace-old-deadline')
    record('onpc.saved-grant-update.replacement', 'new-fixed-approval-replaced-old-deadline')


def verify_reboot(record, request_entry):
    marker = guest.guard()
    state = load_state(marker)
    guest.require(boot() != state['boot'] and guest.reboot_cleared(),
                  'saved-grant-update:candidate-reboot-not-observed')
    guest.installed()
    if state['feature']:
        verify_saved(state['accounts'], state['saved'])
        verify_entered(state, request_entry)
    else:
        verify_deadline(state)
        replace_deadline(state, record)
    record('onpc.saved-grant-update.rebooted',
           'saved-only-grant-kept; password-sign-in-started-the-merged-grant-once' if state['feature'] else
           'deadline-kept-through-reboot-then-replaced-by-new-fixed-approval')
