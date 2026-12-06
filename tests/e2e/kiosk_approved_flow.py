"""Finite kiosk FLOW05/06; preparation and approval retain their owned leaves."""
from dataclasses import replace
from kiosk_approval import PLAN as APPROVAL_PLAN
from private_artifacts import require
from request_flow import CHOICES, RequestFlowJourney, prepared_request


def approved_request(*, child, approver, duration_seconds, allow_soft, exit, explicit=False):
    """FLOW05 from the independently prepared form; one invocation per attempt."""
    require(type(explicit) is bool, 'approved-flow:binding')
    if explicit:
        from accessible_ui import BOUND_MATE_IMMEDIATE, BOUND_MATE_ORDER
        from request_flow import kiosk_choices
        binding = kiosk_choices(child, approver, duration_seconds, allow_soft)
        require(exit == 'automatic' or exit == 'immediate' and binding == ('child', 'parent', 75, False),
                'approved-flow:exit')
        order = BOUND_MATE_ORDER if exit == 'automatic' else (*BOUND_MATE_ORDER[:-1], BOUND_MATE_IMMEDIATE)
        return {**{'approval-' + stage: 'ui:' + operation for stage, operation in
                   zip(('open', 'qualified', 'rechecked', 'success'), order, strict=True)},
                'new-returned': 'ui:gdm-station-returned'}
    require(dict(child=child, approver=approver, duration_seconds=duration_seconds,
                 allow_soft=allow_soft) == {**CHOICES, 'duration_seconds': duration_seconds}
            and duration_seconds in (75, 120, 180, 240, 480, 600, 1200)
            and type(duration_seconds) is int and allow_soft is True,
            'approved-flow:choices')
    require(exit in ('automatic', 'immediate', 'close'), 'approved-flow:exit')
    if duration_seconds != 75:
        require(exit == 'automatic', 'approved-flow:long-exit')
        binding = 'kiosk-long-mate' if duration_seconds == 600 else f'kiosk-request-{duration_seconds}-mate'
        return {
            **{'approval-' + suffix: f'ui:{binding}-' + operation
               for suffix, operation in (('open', 'open'), ('qualified', 'qualified'),
                                         ('rechecked', 'rechecked'), ('success', 'submit-success'))},
            'new-returned': 'ui:gdm-station-returned',
        }
    if exit == 'close':
        return {
            'approval-open': 'ui:kiosk-mate-open',
            'approval-qualified': 'ui:kiosk-mate-qualified',
            'approval-rechecked': 'ui:kiosk-mate-rechecked',
            'approval-close': 'ui:kiosk-pending-close',
            'new-returned': 'ui:gdm-station-returned',
        }
    return {
        'approval-open': 'ui:kiosk-mate-open',
        'approval-qualified': 'ui:kiosk-mate-qualified',
        'approval-rechecked': 'ui:kiosk-mate-rechecked',
        'approval-success': ('ui:kiosk-mate-submit-immediate' if exit == 'immediate'
                             else 'ui:kiosk-mate-submit-success'),
        'new-returned': 'ui:gdm-station-returned',
    }


def obtain_time(*, initial, child, approver, duration_seconds, allow_soft, exit):
    """FLOW06 starts at GDM; no policy setup or later child login is implicit."""
    require(exit == 'automatic', 'approved-flow:exit')
    choices = dict(child=child, approver=approver, duration_seconds=duration_seconds,
                   allow_soft=allow_soft)
    approval = approved_request(**choices, exit=exit, explicit=initial == 'observed')
    return {**prepared_request(prefix='new', entry='new', initial=initial, **choices),
            **approval}


def chinese_approval(prefix):
    """One Chinese native challenge; caller owns fresh entry and GDM return."""
    require(prefix in ('first', 'second'), 'approved-flow:chinese-prefix')
    return {prefix + '-approval-' + suffix: 'ui:chinese-mate-' + operation
            for suffix, operation in (('open', 'open'), ('qualified', 'qualified'),
                                      ('rechecked', 'rechecked'), ('success', 'submit-success'))}


# Keep the independent open-form/refusal qualification, then compose fresh FLOW06.
_entry = list(APPROVAL_PLAN.screen_tags).index('cancel-station-list')
SCREENS = dict(list(APPROVAL_PLAN.screen_tags.items())[:_entry])
SCREENS.update(obtain_time(initial='selected', **CHOICES, exit='automatic'))
PLAN = replace(APPROVAL_PLAN, worker_mode='kiosk_approved_flow', screen_tags=SCREENS)


class KioskApprovedFlowJourney(RequestFlowJourney):
    def __init__(self, context, progress):
        super().__init__(context, progress, plan=PLAN)
