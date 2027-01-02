"""FLOW04's finite kiosk composition and independent open/new qualification.

The enabled target and earlier public balance are supplied by the caller.
This flow neither changes policy nor submits a request.
"""
from installed_journey import JourneyPlan
from journey_blocks import (PARENT_COMMANDS, fresh_desktop, overlay_entry, parent_management, plasma_leave,
                            prefixed_stages, sddm_desktop, sddm_station_entry, station_entry)
from request_composition import KioskRequestJourney
from private_artifacts import require


def transfer_allowances():
    """Publicly enable both transfer children with ample independent daily time."""
    return {
        **fresh_desktop('parent'), **parent_management(),
        'riley-allowance': 'ui:time-explanation-setup-thirty-read',
        'existing-child-picker-opened': 'ui:existing-child-picker-opened',
        'existing-child-choice-highlighted': 'ui:existing-child-choice-highlighted',
        'existing-returned': 'ui:discovery-ready',
        'jordan-allowance': 'ui:time-explanation-setup-thirty-read',
        'repeat-desktop': 'ui:desktop', 'switch-user': 'system:parent-switch-user',
        'gdm-switched': 'ui:gdm-returned',
    }


def kiosk_to_overlay(prefix, *, child, entry, choices='qualification'):
    """FLOW12: leave a captured station form and read the untouched child overlay."""
    from journey_blocks import desktop_entry, prefixed_stages
    require(child in ('riley', 'jordan'), 'request-transfer:child')
    require(entry in ('fresh', 'retained'), 'request-transfer:entry')
    require(choices in ('qualification', 'remembered'), 'request-transfer:choices')
    binding = 'transfer' if choices == 'qualification' else choices
    role = 'child' if child == 'riley' else 'other-child'
    return {
        **prefixed_stages(prefix, {
            'cancel': 'ui:kiosk-request-cancel', 'greeter': 'ui:gdm-station-returned'}),
        **prefixed_stages(prefix + '-entry', desktop_entry(role, source='gdm', entry=entry)),
        prefix + '-launch': f'ui:{binding}-overlay-{child}-launch',
        prefix + '-read': f'ui:{binding}-overlay-{child}-read',
    }


def overlay_to_kiosk(prefix, *, child, choices='qualification'):
    """FLOW12: cancel an explicitly captured overlay and read the destination untouched."""
    from journey_blocks import prefixed_stages
    require(child in ('riley', 'jordan'), 'request-transfer:child')
    require(choices in ('qualification', 'remembered'), 'request-transfer:choices')
    binding = 'transfer' if choices == 'qualification' else choices
    role = 'child' if child == 'riley' else 'standard'
    return prefixed_stages(prefix, {
        'cancel': f'ui:{binding}-overlay-{child}-cancel',
        'desktop': f'ui:{binding}-overlay-{child}-returned',
        'switch': f'system:{role}-switch-user', 'greeter': 'ui:gdm-returned',
        **station_entry(),
        'child': f'ui:{binding}-kiosk-{child}-select',
        'read': f'ui:{binding}-kiosk-{child}-read',
    })


def remembered_request(prefix):
    """Open Request time on fresh entry with a positive balance, then read saved choices."""
    return {**station_entry('cancel-'),
            prefix + '-request-tab': 'ui:kiosk-saved-tab-request',
            prefix + '-estimate': 'ui:kiosk-valid-fraction-soft-read'}


def prepared_request(*, prefix, entry, initial, child, approver, duration_seconds, allow_soft,
                     surface='kiosk', compact=False):
    """Declare custom input, optionally reusing independently read saved choices."""
    require(prefix in ('open', 'new'), 'request-flow:prefix')
    if surface == 'kiosk' and initial == 'observed':
        kiosk_choices(child, approver, duration_seconds, allow_soft)
        require(entry in ('open', 'new') and compact is False, 'request-flow:entry')
        return {**(station_entry('cancel-') if entry == 'new' else {}),
                prefix + '-choices': 'ui:kiosk-request-select',
                prefix + '-estimate': 'ui:kiosk-request-estimate'}
    if surface == 'overlay' and initial == 'observed':
        overlay_choices(child, approver, duration_seconds, allow_soft)
        require(entry in ('open', 'new') and compact is False, 'request-flow:entry')
        return {**({prefix + '-launch': 'ui:child-command-launch'} if entry == 'new' else {}),
                prefix + '-choices': 'ui:overlay-request-select',
                prefix + '-estimate': 'ui:overlay-request-estimate'}
    require(entry in ('open', 'new') and initial in ('default', 'selected'),
            'request-flow:entry')
    require(child == 'fixture-child' and approver == 'fixture-parent'
            and type(duration_seconds) is int and duration_seconds in (75, 120, 180, 240, 480, 600, 1200)
            and allow_soft is True, 'request-flow:choices')
    require(surface in ('kiosk', 'overlay'), 'request-flow:surface')
    require(type(compact) is bool and (not compact or
            surface == 'kiosk' and duration_seconds == 75), 'request-flow:compact-binding')
    if compact and initial == 'selected':
        return {**(station_entry('cancel-') if entry == 'new' else {}),
                prefix + '-estimate': 'ui:kiosk-valid-fraction-soft-read'}
    if duration_seconds != 75:
        require(surface == 'kiosk', 'request-flow:long-surface')
        binding = ('kiosk-long-request' if duration_seconds == 600 and initial == 'default'
                   else f'kiosk-request-{duration_seconds}')
        stages = station_entry('cancel-') if entry == 'new' else {}
        stages.update({
            prefix + '-form': 'ui:kiosk-request-form' if initial == 'default' else 'ui:kiosk-valid-fraction-soft-read',
            prefix + '-child': 'ui:kiosk-child-select' if initial == 'default' else 'ui:kiosk-flow-child-select',
            prefix + '-approver': 'ui:kiosk-approver-select' if initial == 'default' else 'ui:kiosk-flow-approver-select',
            prefix + '-selections': 'ui:kiosk-enabled-form' if initial == 'default' else 'ui:kiosk-valid-fraction-soft-read',
            prefix + '-duration': f'ui:{binding}-' + ('duration-select' if initial == 'default' else 'included-duration-select'),
            prefix + '-duration-read': f'ui:{binding}-' + ('duration-read' if initial == 'default' else 'soft-read'),
            prefix + '-apps': f'ui:{binding}-soft-select',
            prefix + '-estimate': ('ui:kiosk-long-request-soft-read' if duration_seconds == 600
                                   else f'ui:{binding}-soft-read'),
        })
        return stages
    if surface == 'overlay':
        stages = overlay_entry(prefix + '-entry', 'command', form_operation=(
            'overlay-request-form' if initial == 'default' else 'overlay-valid-fraction-soft-read')) if entry == 'new' else {}
        stages.update({
            prefix + '-form': 'ui:overlay-request-form' if initial == 'default' else 'ui:overlay-valid-fraction-soft-read',
            prefix + '-approver': 'ui:overlay-valid-approver-select' if initial == 'default' else 'ui:overlay-flow-approver-select',
            prefix + '-selections': 'ui:overlay-valid-approver-read' if initial == 'default' else 'ui:overlay-valid-fraction-soft-read',
            prefix + '-duration': 'ui:overlay-valid-custom-open',
            **{prefix + '-text-' + action: 'ui:text-overlay-fraction-' + action
               for action in ('focus', 'selected', 'read')},
            prefix + '-duration-read': 'ui:overlay-valid-fraction-read' if initial == 'default' else 'ui:overlay-valid-fraction-soft-read',
            prefix + '-apps': 'ui:overlay-valid-fraction-soft-select',
            prefix + '-estimate': 'ui:overlay-valid-fraction-soft-read',
        })
        return stages
    stages = station_entry('cancel-') if entry == 'new' else {}
    stages.update({
        prefix + '-form': 'ui:kiosk-request-form' if initial == 'default' else 'ui:kiosk-valid-fraction-soft-read',
        prefix + '-child': 'ui:kiosk-child-select' if initial == 'default' else 'ui:kiosk-flow-child-select',
        prefix + '-approver': 'ui:kiosk-approver-select' if initial == 'default' else 'ui:kiosk-flow-approver-select',
        prefix + '-selections': 'ui:kiosk-enabled-form' if initial == 'default' else 'ui:kiosk-valid-fraction-soft-read',
        prefix + '-duration': 'ui:kiosk-valid-custom-open',
        **{prefix + '-text-' + action: 'ui:text-kiosk-fraction-' + action
           for action in ('focus', 'selected', 'read')},
        prefix + '-duration-read': 'ui:kiosk-valid-fraction-read' if initial == 'default' else 'ui:kiosk-valid-fraction-soft-read',
        prefix + '-apps': 'ui:kiosk-valid-fraction-soft-select',
        prefix + '-estimate': 'ui:kiosk-valid-fraction-soft-read',
    })
    if compact:
        # The final full request independently reads both selections, the exact
        # duration and soft inclusion. Keep all inputs and their fresh guards.
        del stages[prefix + '-selections']
        del stages[prefix + '-duration-read']
    return stages


def continued_request(*, surface, initial_seconds, duration_seconds):
    """Prepare the finite remembered soft-included transitions.

    The caller enters the station/overlay; account eligibility, explicit custom
    input and independent estimates retain the shared operation guards.
    """
    require(type(initial_seconds) is int and type(duration_seconds) is int
            and (surface, initial_seconds, duration_seconds) in (
                ('kiosk', 75, 600), ('kiosk', 75, 1200), ('overlay', 600, 75)),
            'request-flow:continuation')
    if surface == 'kiosk':
        return {
            'new-form': 'ui:kiosk-valid-fraction-soft-read',
            'new-child': 'ui:kiosk-flow-child-select',
            'new-approver': 'ui:kiosk-flow-approver-select',
            'new-duration': ('ui:kiosk-long-included-duration-select' if duration_seconds == 600
                             else 'ui:kiosk-request-1200-included-duration-select'),
            'new-estimate': ('ui:kiosk-long-request-soft-read' if duration_seconds == 600
                             else 'ui:kiosk-request-1200-soft-read'),
        }
    return {
        'open-selections': 'ui:overlay-long-request-read',
        'open-duration': 'ui:overlay-valid-custom-open',
        **{'open-text-' + action: 'ui:text-overlay-fraction-' + action
           for action in ('focus', 'selected', 'read')},
        'open-estimate': 'ui:overlay-valid-fraction-soft-read',
    }


def daily_station_entry():
    """Save the qualified 15-minute preset, read balance and enter the station.

    Requires Parent with the fixture child selected. Request choices and exits
    remain separate so Cancel, Escape and approval share the same preparation.
    """
    return {
        'limit-enabled': 'ui:parent-toggle-enabled',
        'save-enabled': 'ui:parent-save-enabled',
        'allowance-15-select': 'ui:allowance-15-select',
        'allowance-15-read': 'ui:allowance-15-read',
        'time-explanation-read': 'ui:time-explanation-read',
        'switch-user': 'system:parent-switch-user',
        'gdm-switched': 'ui:gdm-returned',
        **station_entry(),
    }


def daily_station_setup(provider):
    """Set the daily allowance in Parent and enter through the active greeter."""
    setup = daily_station_entry()
    if provider == 'gdm':
        return {**fresh_desktop('parent'), **parent_management(), **setup}
    allowance = {stage: setup[stage] for stage in (
        'limit-enabled', 'save-enabled', 'allowance-15-select', 'allowance-15-read', 'time-explanation-read')}
    return {
        **sddm_desktop('parent', 'parent', 'fresh', provider=provider),
        **parent_management(), 'parent-command': PARENT_COMMANDS[provider],
        **allowance, **plasma_leave('parent', 'setup-parent'),
        **prefixed_stages('setup', sddm_station_entry(provider=provider)),
    }


def chinese_request(prefix):
    """Finite Jamie/Jordan/75-second request on an already Chinese owned form."""
    require(prefix in ('first', 'second'), 'request-flow:chinese-prefix')
    return {
        prefix + '-duration': 'ui:chinese-custom-open',
        **{prefix + '-text-' + action: 'ui:text-chinese-kiosk-fraction-' + action
           for action in ('focus', 'selected', 'read')},
        prefix + '-apps': 'ui:chinese-fraction-soft-select',
        prefix + '-choices': 'ui:chinese-fraction-soft-read',
    }


def overlay_authentication(*, result, prefix, exit='automatic', language='en'):
    """Declare Shell authentication separately from form/destination readback.

    Requires the prepared fixed overlay request. Cancel returns prompt absence;
    approval returns explicit success; rejection proves denial before Cancel.
    Lock and Switch User return to the same child; sign-out enters a fresh
    child session. Each independently proves prompt absence.
    The caller owns preserved choices,
    automatic desktop return and activity comparisons. Renaming checkpoints
    does not qualify another request or provider tuple.
    """
    import re
    require(result in ('cancel', 'approval', 'rejection', 'lock', 'switch-user', 'sign-out', 'close'), 'overlay-authentication:result')
    require(language == 'en' or language == 'he' and result == 'approval'
            and exit == 'automatic', 'overlay-authentication:language')
    require(exit in ('automatic', 'immediate') and (result == 'approval' or exit == 'automatic'),
            'overlay-authentication:exit')
    require(type(prefix) is str and re.fullmatch(r'[a-z][a-z0-9-]*', prefix),
            'overlay-authentication:prefix')
    if result == 'close':
        from journey_blocks import prefixed_stages
        return prefixed_stages(prefix, {
            'pending-approval': 'ui:overlay-shell-close-ready',
            'close': 'ui:overlay-pending-close',
            'dismissed': 'ui:overlay-shell-dismissed',
            'closed': 'ui:overlay-desktop',
        })
    if result in ('switch-user', 'sign-out'):
        from journey_blocks import desktop_entry, prefixed_stages
        return prefixed_stages(prefix, {
            **desktop_entry('child', source='pending-overlay',
                            entry='fresh' if result == 'sign-out' else 'retained'),
            'dismissed': 'ui:overlay-shell-dismissed',
        })
    if result == 'lock':
        from journey_blocks import lock_challenge, lock_recipient, prefixed_stages
        return prefixed_stages(prefix, {
            'pending-approval': 'ui:overlay-shell-lock-ready',
            'lock': 'system:child-lock',
            **lock_challenge(account='child'), **lock_recipient(account='child'),
            'unlock-session': 'system:child-desktop-identity',
            'dismissed': 'ui:overlay-shell-dismissed',
        })
    if result == 'cancel':
        return {
            prefix + '-cancel-ready': 'ui:overlay-shell-cancel-ready',
            prefix + '-dismissed': 'ui:overlay-shell-dismissed',
        }
    if result == 'rejection':
        return {
            prefix + '-open': 'ui:overlay-shell-rejection-open',
            prefix + '-qualified': 'ui:overlay-shell-rejection-qualified',
            prefix + '-rechecked': 'ui:overlay-shell-rejection-rechecked',
            prefix + '-submit-ready': 'ui:overlay-shell-rejection-submit-ready',
            prefix + '-cancel-ready': 'ui:overlay-shell-rejection-cancel-ready',
            prefix + '-dismissed': 'ui:overlay-shell-dismissed',
        }
    stages = {
        prefix + '-open': 'ui:overlay-shell-open',
        prefix + '-qualified': 'ui:overlay-shell-qualified',
        prefix + '-rechecked': 'ui:overlay-shell-rechecked',
        prefix + '-submit-ready': 'ui:overlay-shell-submit-ready',
        prefix + '-success': ('ui:overlay-approval-immediate' if exit == 'immediate'
                              else 'ui:overlay-approval-success'),
    }
    return {stage: operation.replace('ui:overlay-', 'ui:overlay-hebrew-', 1)
            if language == 'he' else operation for stage, operation in stages.items()}


def overlay_approved_request(*, child, approver, duration_seconds, allow_soft, exit):
    """FLOW05: caller-bound prepared overlay, explicit success and child return."""
    overlay_choices(child, approver, duration_seconds, allow_soft)
    return {**overlay_authentication(result='approval', prefix='approval', exit=exit),
            'returned': 'ui:overlay-desktop'}


def overlay_choices(child, approver, duration_seconds, allow_soft):
    """Validate caller choices before any entry, policy change or UI discovery."""
    from accessible_ui import validate_overlay_request
    require(child in ('fixture-child', 'existing-fixture-child')
            and approver in ('fixture-parent', 'other-fixture-parent'), 'overlay-flow:choices')
    return validate_overlay_request((
        'child' if child == 'fixture-child' else 'other-child',
        'parent' if approver == 'fixture-parent' else 'other-parent', duration_seconds, allow_soft))


def kiosk_choices(child, approver, duration_seconds, allow_soft):
    from accessible_ui import validate_kiosk_request
    require(child in ('fixture-child', 'existing-fixture-child')
            and approver in ('fixture-parent', 'other-fixture-parent'), 'kiosk-flow:choices')
    return validate_kiosk_request((
        'child' if child == 'fixture-child' else 'other-child',
        'parent' if approver == 'fixture-parent' else 'other-parent', duration_seconds, allow_soft))


def approval_and_return(*, prefix, entry, child, approver, duration_seconds, allow_soft,
                        surface='overlay', child_entry='fresh'):
    """FLOW20: caller supplies GDM/open station or the child's overlay and balance."""
    choices = dict(child=child, approver=approver, duration_seconds=duration_seconds, allow_soft=allow_soft)
    require(surface in ('overlay', 'kiosk') and child_entry in ('fresh', 'retained')
            and (surface == 'kiosk' or child_entry == 'fresh'), 'approval-return:entry')
    if surface == 'kiosk':
        from kiosk_approved_flow import approved_request
        from journey_blocks import desktop_entry, prefixed_stages
        binding = kiosk_choices(**choices)
        return {**prepared_request(prefix=prefix, entry=entry, initial='observed', **choices),
                **approved_request(exit='automatic', explicit=True, **choices),
                **prefixed_stages(child_entry, desktop_entry(binding[0], source='gdm', entry=child_entry)),
                'countdown': 'ui:child-countdown-present'}
    return {**prepared_request(prefix=prefix, entry=entry, initial='observed', surface='overlay', **choices),
            **overlay_approved_request(exit='automatic', **choices),
            'countdown': 'ui:child-countdown-present'}


def overlay_rejected_request(*, outcome, child, approver, duration_seconds, allow_soft,
                             fresh_estimate=False):
    """FLOW07: one denial/Cancel and immutable readback; leave the form open."""
    require(dict(child=child, approver=approver, duration_seconds=duration_seconds,
                 allow_soft=allow_soft) == CHOICES, 'overlay-flow:choices')
    overlay_approved_request(child=child, approver=approver, duration_seconds=duration_seconds,
                             allow_soft=allow_soft, exit='automatic')
    require(outcome in ('rejection', 'cancel'), 'overlay-flow:outcome')
    require(type(fresh_estimate) is bool, 'overlay-flow:estimate-binding')
    operation = ('ui:overlay-fraction-estimate-refresh' if fresh_estimate else
                 'ui:overlay-valid-fraction-soft-read')
    return {'flow-before': operation,
            **overlay_authentication(result=outcome, prefix='rejection' if outcome == 'rejection' else 'shell'),
            'flow-preserved': operation}


CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=75, allow_soft=True)
SCREENS = {
    **fresh_desktop('parent'), **parent_management(),
    'wrong-entry': 'ui:parent-kiosk-refused',
    'valid-wrong-entry': 'ui:parent-kiosk-valid-refused',
    **daily_station_entry(),
    **prepared_request(prefix='open', entry='open', initial='default', **CHOICES),
    'open-cancel': 'ui:kiosk-request-cancel',
    'open-returned': 'ui:gdm-station-returned',
    **prepared_request(prefix='new', entry='new', initial='selected', **CHOICES),
    'new-cancel': 'ui:kiosk-request-cancel',
    'new-returned': 'ui:gdm-station-returned',
}
PLAN = JourneyPlan(
    prefix='request-flow', worker_mode='request_flow', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in SCREENS}, 'installed-greeter': 'start',
            **{stage: 'step-2' for stage in list(SCREENS)[list(SCREENS).index('switch-user'):]}},
    advance_after={'time-explanation-read': 'step-2'},
    request_checks={'new-estimate': ('open-estimate', 'request-flow:reproduced-choices',
                                     'reproduced_choices')},
)


class RequestFlowJourney(KioskRequestJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None, transport=None):
        super().__init__(context, progress, plan=plan, actions=actions, transport=transport)
