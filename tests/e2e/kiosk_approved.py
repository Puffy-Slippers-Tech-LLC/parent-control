"""Case 49: Cancel, surface close and approved exit return to usable GDM."""

from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import fresh_desktop, parent_management, prefixed_stages, station_entry
from request_composition import KioskRequestJourney
from request_flow import CHOICES, prepared_request, daily_station_entry, kiosk_choices
from kiosk_approved_flow import approved_request


CHILD_SCREENS = {'fresh-' + stage: operation
                 for stage, operation in fresh_desktop('child').items()}
REMEMBERED_REQUEST = {
    **station_entry('cancel-'),
    'open-request-tab': 'ui:kiosk-saved-tab-request',
    'open-remembered': 'ui:kiosk-valid-fraction-soft-read',
}
APPROVAL_CHOICES = {**CHOICES, 'allow_soft': False}
EXIT_SCREENS = {
    **prefixed_stages('cancel-exit', {
        **prepared_request(prefix='open', entry='open', initial='default', compact=True, **CHOICES),
        'cancel-action': 'ui:kiosk-request-cancel',
        'cancel-returned': 'ui:gdm-station-returned',
    }),
    **prefixed_stages('close-exit', {
        **REMEMBERED_REQUEST,
        'escape-ready': 'ui:kiosk-request-escape-ready',
        'escape-returned': 'ui:gdm-station-returned',
    }),
}
SCREENS = {
    **fresh_desktop('parent'), **parent_management(),
    **daily_station_entry(),
    **EXIT_SCREENS,
    **REMEMBERED_REQUEST,
    'open-exclude-soft': 'ui:kiosk-valid-fraction-excluded-select',
    'open-estimate': 'ui:kiosk-request-estimate',
    **approved_request(exit='immediate', explicit=True, **APPROVAL_CHOICES),
    **CHILD_SCREENS,
    'countdown': 'ui:child-countdown-present',
}
PLAN = JourneyPlan(
    prefix='kiosk-request-exit-case', worker_mode='kiosk_approved', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in SCREENS}, 'installed-greeter': 'start',
            **{stage: 'step-4' for stage in SCREENS
               if stage.startswith(('open-', 'cancel-station-', 'approval-'))
               or stage in ('new-returned', 'countdown') or stage in CHILD_SCREENS},
            **{stage: 'step-2' if stage.startswith('cancel-exit-') else 'step-3'
               for stage in EXIT_SCREENS}},
    advance_after={'station-branch': 'step-2',
                   'cancel-exit-cancel-returned': 'step-3',
                   'close-exit-escape-returned': 'step-4'},
    balance_checks={'time-explanation-read': 900},
    kiosk_request=kiosk_choices(**APPROVAL_CHOICES),
    countdown_checks={'countdown': ('open-estimate', 975, 1, 180)},
    invocations=tuple(CHILD_SCREENS),
    challenges={'child-login': ('child', 'fresh-child-recipient-qualified',
                                'fresh-child-recipient-rechecked')},
    assertions_after={'cancel-exit-cancel-returned': 'cancel-result',
                      'close-exit-escape-returned': 'close-result',
                      'countdown': 'visible-result'},
)


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=1800,
                             journey_type=KioskRequestJourney)


E2E_CASES = {'kiosk-approved': execute}
