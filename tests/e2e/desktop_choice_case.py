"""Case 278: a child with screen-time limits can sign in only to GNOME.

Jamie edits Jordan's limit in Parent through the existing GDM and PARENT blocks.
Every other sign-in uses the command-driven desktop block; Sway is installed
from its downloaded local packages after the limit is on.
"""

from accessible_ui import NAMED_CHILD_OPERATIONS
from installed_journey import InstalledJourney, JourneyPlan, record_installed_journey
from journey_blocks import fresh_desktop, limit_visit, prefixed_stages
from package_command import PackageCommand
from private_artifacts import require


def plan(prefix, worker_mode, steps, *, stage_actions=None):
    """One ordered journey; each step's stages follow the previous step's."""
    screens = {stage: tag for _, stages in steps for stage, tag in stages.items()}
    logins = [login for login in ('enable', 'disable') if login + '-installed-greeter' in screens]
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup',
                **{stage: step for step, stages in steps for stage in stages},
                next(iter(screens)): 'start'},
        stage_actions=stage_actions or {},
        child_bindings={stage: 'existing' for stage, tag in screens.items()
                        if tag.startswith('ui:') and tag[3:] in NAMED_CHILD_OPERATIONS},
        invocations=tuple(stage for login in logins
                          for stage in prefixed_stages(login, fresh_desktop('parent'))),
        challenges={login: ('parent', login + '-recipient-qualified', login + '-recipient-rechecked')
                    for login in logins})


# The qualified FLOW16 binding for Jordan: limit on with 30 minutes, so daily
# time never decides a sign-in here.
STEPS = (
    ('step-1', {'capability': 'system:desktop-capability',
                'jordan-plasma': 'system:desktop-standard-plasma-runs',
                'jordan-saved-plasma': 'system:desktop-standard-saved-plasma'}),
    ('step-2', limit_visit('enable', {'enable-limit': 'ui:time-explanation-setup-thirty-read',
                                      'enable-notice': 'ui:parent-gnome-only-notice'},
                           selected='ui:existing-returned')),
    ('step-3', {'jordan-saved-default': 'system:desktop-standard-saved-default',
                'jordan-gnome': 'system:desktop-standard-default-runs'}),
    ('step-4', {'jordan-plasma-refused': 'system:desktop-standard-plasma-refused',
                'jordan-xfce-refused': 'system:desktop-standard-xfce-refused',
                'jordan-sway-refused': 'system:desktop-standard-sway-refused'}),
    ('step-5', {'riley-plasma': 'system:desktop-child-plasma-runs',
                'riley-sway': 'system:desktop-child-sway-runs'}),
    ('step-6', {**limit_visit('disable', {'disable-limit': 'ui:parent-toggle-disabled'},
                              selected='ui:discovery-ready'),
                'jordan-plasma-again': 'system:desktop-standard-plasma-runs'}),
    # Last: Jamie's GDM sign-ins above open GNOME from the account list.
    ('step-7', {'jamie-xfce': 'system:desktop-parent-xfce-runs'}),
)
PLAN = plan('desktop-choice-case', 'desktop_choice_case', STEPS,
            stage_actions={'enable-notice': 'install-sway'})

# Live qualification of the desktop block alone: unlimited accounts only.
QUALIFICATION_PLAN = plan('desktop-sign-in', 'desktop_sign_in', (
    ('step-1', {'capability': 'system:desktop-capability',
                'riley-plasma': 'system:desktop-child-plasma-runs',
                'riley-saved-plasma': 'system:desktop-child-saved-plasma',
                'jamie-gnome': 'system:desktop-parent-default-runs',
                'jamie-xfce': 'system:desktop-parent-xfce-runs',
                'jamie-plasma-visit': 'system:desktop-parent-plasma-visit'}),))


def install_sway(journey, guard):
    """Jamie installs Sway from its downloaded local packages while limits are on."""
    guard()
    command = PackageCommand(journey.transport, journey.context.verified)
    command.submit_offline('install-sway')
    guard()
    return command.read_offline_result()


class DesktopChoiceJourney(InstalledJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        require(actions is None, 'desktop-choice:unexpected-actions')
        super().__init__(context, progress, plan, actions={'install-sway': install_sway})


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=3600, journey_type=DesktopChoiceJourney)


E2E_CASES = {'limited-child-gnome-only': execute}
