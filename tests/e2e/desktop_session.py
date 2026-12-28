"""DESK03/04 qualification: shared system switching and logout commands."""

import json
from pathlib import Path
from types import SimpleNamespace

from installed_journey import InstalledJourney, JourneyPlan, validate_boundary
from journey_blocks import (desktop_entry, fresh_desktop, lock_challenge, lock_recipient,
                            lock_wrong_attempt, parent_management, native_activity_entry,
                            plasma_locker_unlock, prefixed_stages, rejected_gdm_return, restart_reentry,
                            sddm_challenges, sddm_entries, sddm_sign_in, sddm_station_entry,
                            sddm_station_x11_refusal, station_desktop_choice)
from journey_checks import AllowanceJourney, RetainedSessionJourney
from kubuntu_sddm_sign_in import PARENT_COMMANDS

ENTRY = fresh_desktop('parent')
ENTRY_PHASES = {
    'ready': 'setup', 'setup-detached': 'setup',
    **{stage: 'start' if stage == 'installed-greeter' else 'step-1' for stage in ENTRY},
}


def _plan(prefix, worker_mode, extra, extra_phase):
    screens = {**ENTRY, **extra}
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, screen_tags=screens,
        phases={**ENTRY_PHASES, **{stage: extra_phase for stage in extra}},
        advance_after={'desktop': extra_phase},
    )


LOGOUT_PLAN = _plan(
    'desktop-logout', 'desktop_session_logout',
    {'logout': 'system:parent-logout',
     'gdm-logged-out': 'ui:gdm-returned'},
    'step-2')
SWITCH_PLAN = _plan(
    'desktop-switch', 'desktop_session_switch',
    {'switch-user': 'system:parent-switch-user', 'gdm-switched': 'ui:gdm-returned'},
    'step-2')


def lock_plan(supplied=False):
    return _plan('lock-supplied' if supplied else 'lock-command',
        'lock_surface_supplied' if supplied else 'lock_surface_command',
        {'unlocked-refused': 'ui:parent-lock-unlocked-refused',
         'lock-ready': 'ui:desktop',
         **({} if supplied else {'lock': 'system:parent-lock'}),
         **lock_challenge(),
         'lock-refusals': 'ui:parent-lock-refusals',
         'independent-challenge': 'ui:parent-lock-challenge'}, 'step-2')


LOCK_PLAN = lock_plan()
SUPPLIED_LOCK_PLAN = lock_plan(supplied=True)
LOCK_RECIPIENT_PLAN = _plan('lock-recipient', 'lock_recipient', {
    'unlocked-refused': 'ui:parent-lock-unlocked-refused',
    'lock-ready': 'ui:desktop',
    'lock': 'system:parent-lock',
    **lock_challenge(),
    'lock-recipient-refusals': 'ui:parent-lock-recipient-refusals',
    'independent-challenge': 'ui:parent-lock-challenge',
    **lock_recipient(),
    'final-challenge': 'ui:parent-lock-challenge',
}, 'step-2')


def retained_unlock_plan(retained=False):
    """Two independent entries; exact activity comparisons belong to this slice."""
    screens = {
        **fresh_desktop('parent'), **parent_management(),
        'allowance-configured': 'ui:time-explanation-positive-read',
        'repeat-desktop': 'ui:desktop',
        'switch-user': 'system:parent-switch-user', 'gdm-switched': 'ui:gdm-returned',
        **{'fresh-' + stage: tag for stage, tag in fresh_desktop('child').items()},
        **native_activity_entry('activity', child='child'),
        'unlocked-refused': 'ui:child-lock-unlocked-refused',
        'lock-ready': 'ui:fresh-child-desktop', 'lock': 'system:child-lock',
        **lock_challenge(account='child'),
        'lock-recipient-refusals': 'ui:child-lock-recipient-refusals',
        'independent-challenge': 'ui:child-lock-challenge',
        **({'return-greeter': 'system:child-return-greeter',
            'retained-greeter': 'ui:gdm-returned',
            'retained-list': 'ui:gdm-child-list', 'retained-focused': 'ui:gdm-child-focused',
            'retained-recipient-qualified': 'ui:gdm-child-recipient',
            'retained-recipient-rechecked': 'ui:gdm-child-recipient-rechecked'}
           if retained else {**lock_wrong_attempt(account='child'),
                             **lock_recipient(account='child')}),
        'unlock-desktop': 'ui:fresh-child-desktop',
        'returned-activity': 'ui:overlay-native-activity',
        'resume-opened': 'ui:overlay-native-activity',
        'resume-submit': 'ui:overlay-native-resubmit',
        'resume-submitted': 'ui:overlay-native-submitted',
        'usable-activity': 'ui:overlay-native-activity',
    }
    return JourneyPlan(
        prefix='retained-unlock' if retained else 'child-unlock',
        worker_mode='retained_unlock_success' if retained else 'child_unlock_success',
        screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **{stage: 'step-1' for stage in screens}, 'installed-greeter': 'start'},
        invocations=tuple(stage for stage in screens if stage in fresh_desktop('parent')
                          or stage.startswith('fresh-') or (retained and stage in (
                              'retained-list', 'retained-focused', 'retained-recipient-qualified',
                              'retained-recipient-rechecked', 'unlock-desktop'))),
        challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
            'child-login': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked'),
            **({'retained-login': ('child', 'retained-recipient-qualified',
                                  'retained-recipient-rechecked')} if retained else {})},
        balance_checks={'allowance-configured': 900},
        activity_checks={'returned-activity': ('activity-capture', 'same'),
                         'usable-activity': ('activity-capture', 'same')},
        assertions_after={'allowance-configured': 'positive-daily-time',
                          'returned-activity': 'original-activity-preserved',
                          'usable-activity': 'original-activity-usable'},
    )


CHILD_UNLOCK_PLAN = retained_unlock_plan()
RETAINED_UNLOCK_PLAN = retained_unlock_plan(True)


def retained_denial_plan(retained=False):
    """Configured zero denial on independent GDM and actual lock surfaces."""
    entry = fresh_desktop('parent')
    child_entry = {'fresh-' + stage: tag for stage, tag in fresh_desktop('child').items()}
    parent_entry = {'return-' + stage: tag for stage, tag in entry.items()}
    management = parent_management()
    screens = {
        **entry, **management,
        'allowance-configured': 'ui:time-explanation-positive-read',
        'logout-ready': 'ui:desktop', 'logout': 'system:parent-logout',
        'gdm-logged-out': 'ui:gdm-returned', **child_entry,
        'child-switch-ready': 'ui:fresh-child-desktop',
        'child-switch': 'system:child-switch-user', 'child-greeter': 'ui:gdm-returned',
        'retained-before': 'system:child-retained-locked', **parent_entry,
        **{'return-' + stage: tag for stage, tag in management.items()},
        'zero-configured': 'ui:time-explanation-zero-read',
        'repeat-desktop': 'ui:desktop', 'switch-user': 'system:parent-switch-user',
        'gdm-switched': 'ui:gdm-returned',
        **({'retained-list': 'ui:gdm-child-list', 'retained-focused': 'ui:gdm-child-focused',
            'retained-recipient-qualified': 'ui:gdm-child-recipient',
            'retained-recipient-rechecked': 'ui:gdm-child-recipient-rechecked',
            'time-denied': 'system:gdm-child-time-denied', **rejected_gdm_return()}
           if retained else {
               'enter-locked': 'system:child-enter-locked',
               'curtain': 'ui:child-lock-curtain', 'reveal-ready': 'ui:child-lock-reveal-ready',
               'time-denied': 'ui:child-lock-time-denied',
               'return-greeter': 'system:child-return-greeter', 'denied-returned': 'ui:gdm-returned'}),
        'retained-after': 'system:child-retained-locked',
    }
    invocation = set(entry) | set(child_entry) | set(parent_entry)
    if retained:
        invocation |= {'retained-list', 'retained-focused', 'retained-recipient-qualified',
                       'retained-recipient-rechecked', 'time-denied', *rejected_gdm_return()}
    return JourneyPlan(
        prefix='retained-denial' if retained else 'lock-denial',
        worker_mode='retained_unlock_denied' if retained else 'child_unlock_denied',
        screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **{stage: 'step-1' for stage in screens}, 'installed-greeter': 'start'},
        invocations=tuple(stage for stage in screens if stage in invocation),
        challenges={'parent-login': ('parent', 'recipient-qualified', 'recipient-rechecked'),
            'child-login': ('child', 'fresh-child-recipient-qualified', 'fresh-child-recipient-rechecked'),
            'renewed-login': ('parent', 'return-recipient-qualified', 'return-recipient-rechecked'),
            **({'retained-login': ('child', 'retained-recipient-qualified',
                                  'retained-recipient-rechecked')} if retained else {})},
        balance_checks={'allowance-configured': 900, 'zero-configured': 0},
        assertions_after={'allowance-configured': 'positive-daily-time',
                          'zero-configured': 'zero-daily-and-grant-time',
                          'time-denied': 'specific-time-denial-no-desktop',
                          'denied-returned': 'usable-account-list',
                          'retained-after': 'same-retained-locked-child'},
    )


CHILD_DENIAL_PLAN = retained_denial_plan()
RETAINED_DENIAL_PLAN = retained_denial_plan(True)


class RetainedDenialJourney(RetainedSessionJourney):
    def __init__(self, context, progress, plan=RETAINED_DENIAL_PLAN, *, actions=None):
        super().__init__(context, progress, plan, actions=actions,
                         session_checks={'retained-after': 'retained-before'})


class RetainedUnlockJourney(AllowanceJourney):
    def __init__(self, context, progress, plan=RETAINED_UNLOCK_PLAN, *, actions=None, transport=None):
        super().__init__(context, progress, plan, actions=actions, transport=transport)


class DesktopSessionJourney(InstalledJourney):
    """Installed envelope for one session-control attempt; review cannot pass it."""

    def __init__(self, context, progress, plan, *, actions=None, transport=None):
        super().__init__(context, progress, plan, actions=actions, transport=transport)


def fixture_desktop_plan(role, greeter='gdm', *, retained=False, refused=None):
    """One guarded sign-in with an independently observed desktop.

    `refused` submits the right password on a Plasma greeter that opens no
    desktop; the caller checks why. `time-denied` reads the greeter's reason at
    zero time and `refused` only its usable account list.
    """
    from private_artifacts import require

    require(not retained or role == 'child', 'fixture-desktop:retained-role')
    require(refused in (None, 'time-denied', 'refused')
            and (refused is None or greeter != 'gdm'), 'fixture-desktop:refused-greeter')
    if greeter in ('sddm', 'plasmalogin'):
        # Either Plasma greeter: SDDM on Kubuntu, Plasma Login Manager on Fedora KDE.
        require(role in ('child', 'standard', 'parent'), 'fixture-desktop:role')
        account = {'child': 'child', 'standard': 'other-child', 'parent': 'parent'}[role]
        entry = sddm_sign_in(account, result='time-denied' if refused else 'desktop', provider=greeter)
        if refused == 'refused':
            entry[f'{account}-refused'] = f'ui:{greeter}-{account}-refused'
        desktop = {} if refused else {f'{account}-desktop': f'system:{role}-plasma-desktop'}
        return JourneyPlan(
            prefix='fixture-desktop', worker_mode=f'fixture_{greeter}_desktop', greeter_provider=greeter,
            screen_tags={**entry, **desktop},
            phases={'ready': 'setup', 'setup-detached': 'setup',
                    **{stage: 'step-1' for stage in (*entry, *desktop)}},
            invocations=tuple(entry),
            challenges={f'{account}-login': (account, f'{account}-recipient', f'{account}-recipient-rechecked')},
        )
    require(role in ('child', 'standard'), 'fixture-desktop:role')
    account = 'child' if role == 'child' else 'other-child'
    prefix = 'return' if retained else 'login'
    screens = prefixed_stages(prefix, desktop_entry(account, source='gdm',
                                                   entry='retained' if retained else 'fresh'))
    return JourneyPlan(
        prefix='fixture-desktop', worker_mode=f'fixture_{role}_desktop', screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **{stage: 'step-1' for stage in screens}},
        invocations=tuple(stage for stage, tag in screens.items() if tag.startswith('ui:')),
        challenges={prefix: (account, f'{prefix}-{role}-recipient-qualified',
                             f'{prefix}-{role}-recipient-rechecked')},
    )


def fixture_station_plan(step, greeter='sddm'):
    """One request-station step at a Plasma greeter for an installed check.

    `refused` presses the tile with Xfce chosen for the station, then chooses
    Plasma again. `onpc_sddm::fixture_station` sends the input; Cancel and the
    returned account list are observed.
    """
    from private_artifacts import require

    require(step in ('refused', 'entry', 'exit') and greeter in ('sddm', 'plasmalogin'), 'fixture-station:step')
    returned = f'ui:{greeter}-station-returned'
    screens = {
        'refused': {**sddm_station_x11_refusal(greeter), **station_desktop_choice('restore', 'plasma', greeter)},
        'entry': {**sddm_station_entry(provider=greeter), 'station-branch': 'ui:station-initial-entry',
                  'station-form': 'ui:kiosk-request-form'},
        # After a pause the form can show Approved time; Cancel is on the Request tab.
        'exit': {'station-child': 'ui:kiosk-request-child', 'station-request-tab': 'ui:kiosk-saved-tab-request',
                 'station-cancel': 'ui:kiosk-request-cancel', 'station-returned': returned},
    }[step]
    return JourneyPlan(
        prefix='fixture-station', worker_mode=f'fixture_{greeter}_station_{step}', greeter_provider=greeter,
        screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1')},
        invocations=tuple(stage for stage, tag in screens.items() if tag.startswith(f'ui:{greeter}-')
                          and tag != returned),
        # The form's child binding; nothing is requested.
        kiosk_request=('child', 'parent', 75, True) if step == 'exit' else None,
    )


def plasma_steps(greeter):
    """Each Plasma step of an installed check at either Plasma greeter."""
    ready = f'ui:{greeter}-greeter-ready'
    return {
        # The child answers its retained lock screen, brought forward by Parent's
        # sign-out or left there by its own lock.
        'locker': plasma_locker_unlock('child', 'unlocked'),
        'unlock': plasma_locker_unlock('child', 'unlocked-at-once'),
        # In the administrator's desktop open during installation, Parent opens once
        # from the launcher; the pending restart shows its modal, which Close dismisses.
        'launcher': {'launcher-ready': 'ui:plasma-launcher-ready', 'launcher-search': 'ui:plasma-launcher-search',
                     'launcher-result': 'ui:plasma-launcher-result', 'parent-notice': 'ui:restart-parent-read',
                     'parent-close': 'ui:restart-parent-close', 'parent-closed': 'ui:restart-parent-closed'},
        # Parent signs in and opens Parent, whose platform notice follows the installed support map.
        'parent-notice': {**sddm_sign_in('parent', provider=greeter), 'parent-desktop': 'system:parent-plasma-desktop',
                          'parent-command': PARENT_COMMANDS[greeter], 'parent-window': 'ui:parent-window',
                          'parent-platform': 'ui:parent-platform-notice'},
        # After activation the child's Child App shows the restart modal: Close keeps
        # the boot, and Reboot now from the reopened app restarts to the greeter.
        'activation-modal': {**sddm_sign_in('child', provider=greeter), 'child-desktop': 'system:child-plasma-desktop',
                             'overlay-launch': 'ui:child-command-launch', 'overlay-notice': 'ui:restart-overlay-read',
                             **restart_reentry('overlay'), 'reboot-requested': 'ui:restart-overlay-read',
                             'reboot-greeter': ready},
        # After removal the running greeter may keep the station's tile, which must
        # open nothing. After the next boot the tile is gone.
        'station-removed': {'station-greeter': ready, 'station-tile': f'ui:{greeter}-station-removed'},
        'station-gone': {'station-greeter': ready, 'station-tile': f'ui:{greeter}-product-free-account'},
    }


def fixture_plasma_plan(step, greeter='sddm'):
    """One Plasma step for an installed check; `onpc_sddm::fixture_plasma` sends its input."""
    from private_artifacts import require

    require(greeter in ('sddm', 'plasmalogin') and step in plasma_steps(greeter), 'fixture-plasma:step')
    screens = plasma_steps(greeter)[step]
    modal = step == 'activation-modal'
    return JourneyPlan(
        prefix='fixture-plasma', worker_mode=f'fixture_{greeter}_plasma_{step.replace("-", "_")}',
        greeter_provider=greeter, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **dict.fromkeys(screens, 'step-1')},
        invocations=tuple(stage for stage, tag in screens.items() if stage != 'parent-command'
                          and tag.startswith((f'ui:{greeter}-', 'ui:plasma-locker-', 'ui:plasma-launcher-'))),
        challenges=sddm_challenges(sddm_entries(screens)),
        # A reboot ends the guest's SSH server; close the kept connection first.
        stage_actions={'child-desktop': 'end-ssh-session'} if modal else {},
        modal_reboots={'reboot-requested': 'overlay'} if modal else {},
        reboot_transition=('reboot-requested', 'reboot-greeter') if modal else (),
    )


def run_attached(directory, lease, transport, ledger, plan, *, expected_inputs,
                 progress, actions=None, journey_type=InstalledJourney,
                 credentials=None, context=None, verified=None, timeout=600,
                 stop_before=None):
    """Use shared guarded input while the installed owner keeps its live guest.

    This completes controller stages and closes its worker. The caller retains
    the session, transport, VM watch and restoration authority; no completed
    worker module or customer acceptance result is claimed. A diagnostic, or a
    caller that ends the attempt itself, may stop before a declared stage,
    retaining only its verified completed prefix.
    """
    from private_artifacts import require
    from fixture_credentials import FixtureCredentials
    import e2e_worker

    directory = Path(directory)
    require(stop_before is None or stop_before in plan.stages[2:],
            plan.prefix + ':attached-stop-stage')
    stages = (plan.stages if stop_before is None else
              plan.stages[:plan.stages.index(stop_before)])
    require(context is None or context.lease is lease, plan.prefix + ':attached-context')
    values = {} if context is None else vars(context).copy()
    values.update(directory=directory, lease=lease, commands=transport.commands)
    if verified is not None:
        values['verified'] = verified
    context = SimpleNamespace(**values)
    expected_inputs = dict(expected_inputs)

    # The dispatcher captures host helpers once. Uncaptured checkout reads are
    # allowed to stay live; source edits are not a mid-history failure gate.
    journey = journey_type(context, progress, plan, actions=actions, transport=transport)
    credentials = FixtureCredentials() if credentials is None else credentials
    require(type(credentials) is FixtureCredentials, plan.prefix + ':attached-credentials')
    credentials.provision_online(lease, transport)

    def step(guard):
        def guarded(**options):
            guard(**options)
            return guard()
        if stop_before is not None and (directory / (stop_before + '.request.json')).exists():
            guarded()
            validate_boundary(journey, directory, stop_before)
            return True
        journey.step(guarded)
        return stop_before is None and len(journey.steps) == len(stages)

    def validate():
        require(not journey.failed and journey.trace_token is None,
                plan.prefix + ':attached-incomplete')
        require([item['stage'] for item in journey.steps] == list(stages)
                and all(item.get('outcome') == 'passed' for item in journey.steps),
                plan.prefix + ':missing-stages')
        for observed in journey.steps[2:]:
            stage = observed['stage']
            kind, operation = plan.screen_tags[stage].split(':', 1)
            require(observed.get(kind, {}).get('operation') == operation
                    and observed[kind].get('outcome') == 'passed',
                    plan.prefix + ':' + kind + '-evidence')
            if plan.challenge_at(stage):
                require(observed.get('challenge') == plan.challenge_at(stage),
                        plan.prefix + ':challenge-evidence')

    worker = e2e_worker.run_distribution(
        directory, lease, ledger, expected_inputs=expected_inputs,
        observe=lambda: None, guarded_observe=step, validate=validate,
        credentials=credentials, attached=stop_before is None,
        maintenance=stop_before is not None, timeout=timeout,
        on_failure=lambda _category, code: (
            journey.collect_failure() if code != 'worker-interrupted' else None))
    require(worker['outcome'] == ('passed' if stop_before is None else 'scene-retained')
            and worker['scene_retained'] is True
            and worker['worker_stopped'] is True and worker['callback_closed'] is True,
            plan.prefix + ':attached-cleanup')
    worker['controller_observations'] = list(journey.steps)
    if stop_before is not None:
        worker['stop_before'] = stop_before
    return worker
