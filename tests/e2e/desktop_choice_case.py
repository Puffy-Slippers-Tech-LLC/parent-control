"""Case 278: a child with screen-time limits can sign in only to GNOME.

Jamie edits Jordan's limit in Parent through the existing GDM and PARENT blocks.
Desktop choice uses the command-driven block followed by guarded graphical
authentication. Sway is installed from the baseline's downloaded local packages.
"""

from accessible_ui import NAMED_CHILD_OPERATIONS
from installed_journey import InstalledJourney, JourneyPlan, record_installed_journey
from journey_blocks import fresh_desktop, limit_visit, prefixed_stages
from package_command import PackageCommand
from private_artifacts import require
import sign_in_routes


def desktop_attempt(stage, tag, *, x11=True):
    """One stage with its SIGN01 GDM entry, if any: (stages, invoked stages, challenges).

    Matches onpc_sign_in_routes::desktop_login.
    """
    role, action, desktop = sign_in_routes.BINDINGS.get(tag.removeprefix('system:'), (None, None, None))
    entry, invocations, challenges = {}, set(), {}
    if action in ('runs', 'refused') and (x11 or desktop != 'xfce'):
        login_role = 'other-child' if role == 'standard' else role
        authentication = fresh_desktop(login_role)
        del authentication['desktop']  # SIGN01 observes the actual destination.
        login = prefixed_stages(stage, authentication)
        entry = {stage + '-prepare': tag + '-prepare', **login}
        invocations.update(login)
        challenges[stage] = (login_role, *tuple(login)[-2:])
    entry[stage] = tag
    if action == 'refused' and desktop in ('plasma', 'sway'):
        entry[stage + '-returned'] = 'ui:gdm-returned'
        invocations.add(stage + '-returned')
    return entry, invocations, challenges


def visit_login(prefix):
    """Invoked stages and challenge of a `limit_visit` Parent GDM entry."""
    return set(prefixed_stages(prefix, fresh_desktop('parent'))), {
        prefix: ('parent', prefix + '-recipient-qualified', prefix + '-recipient-rechecked')}


def plan(prefix, worker_mode, steps, *, stage_actions=None, x11=True):
    """One ordered journey; each step's stages follow the previous step's."""
    screens, phases, challenges = {}, {}, {}
    invocations = set()
    for step, stages in steps:
        for stage, tag in stages.items():
            entry, entered, challenge = desktop_attempt(stage, tag, x11=x11)
            invocations.update(entered)
            challenges.update(challenge)
            screens.update(entry)
            phases.update(dict.fromkeys(entry, step))
    for login in ('enable', 'disable'):
        if login + '-installed-greeter' in screens:
            entered, challenge = visit_login(login)
            invocations.update(entered)
            challenges.update(challenge)
    return JourneyPlan(
        prefix=prefix, worker_mode=worker_mode, screen_tags=screens,
        phases={'ready': 'setup', 'setup-detached': 'setup', **phases, 'capability': 'start'},
        stage_actions=stage_actions or {},
        child_bindings={stage: 'existing' for stage, tag in screens.items()
                        if tag.startswith('ui:') and tag[3:] in NAMED_CHILD_OPERATIONS},
        invocations=tuple(stage for stage in screens if stage in invocations),
        challenges=challenges)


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
                'jordan-retry': 'system:desktop-standard-default-runs',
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
QUALIFICATION_STEPS = (
    ('step-1', {'capability': 'system:desktop-capability',
                'riley-plasma': 'system:desktop-child-plasma-runs',
                'riley-saved-plasma': 'system:desktop-child-saved-plasma',
                'jamie-gnome': 'system:desktop-parent-default-runs',
                'jamie-xfce': 'system:desktop-parent-xfce-runs',
                'jamie-plasma-visit': 'system:desktop-parent-plasma-visit'}),)
QUALIFICATION_PLAN = plan('desktop-sign-in', 'desktop_sign_in', QUALIFICATION_STEPS)


def install_sway(journey, guard):
    """Jamie installs Sway from its downloaded local packages while limits are on."""
    guard()
    command = PackageCommand(journey.transport, journey.context.verified)
    command.submit_offline('install-sway')
    guard()
    return command.read_offline_result()


class DesktopAttemptJourney(InstalledJourney):
    """Each prepared SIGN01 attempt's receipt binds its own result."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.desktop_receipt = None

    def observe_system_stage(self, binding, reply):
        _, action, _ = sign_in_routes.BINDINGS.get(binding, (None, None, None))
        if action == 'prepare':
            require(self.desktop_receipt is None, 'desktop-choice:attempt-order')
            result = sign_in_routes.observe(self.transport, binding)
            self.desktop_receipt = result.pop('receipt')
            return result
        if action in ('runs', 'refused'):
            receipt, self.desktop_receipt = self.desktop_receipt, None
            return sign_in_routes.observe(self.transport, binding, receipt=receipt)
        return super().observe_system_stage(binding, reply)

    def validate(self):
        require(self.desktop_receipt is None, 'desktop-choice:attempt-incomplete')
        return super().validate()


class DesktopChoiceJourney(DesktopAttemptJourney):
    def __init__(self, context, progress, plan=PLAN, *, actions=None):
        require(actions is None, 'desktop-choice:unexpected-actions')
        super().__init__(context, progress, plan,
                         actions={'install-sway': install_sway} if plan.stage_actions else None)

    def observe_system_stage(self, binding, reply):
        _, action, _ = sign_in_routes.BINDINGS.get(binding, (None, None, None))
        if action == 'capability':
            result = sign_in_routes.observe(self.transport, binding)
            if not result['x11']:
                current = self.plan
                steps = QUALIFICATION_STEPS if current is QUALIFICATION_PLAN else STEPS
                self.plan = plan(current.prefix, current.worker_mode, steps,
                                 stage_actions=current.stage_actions, x11=False)
            reply.update(self.plan.worker_invocations)
            return result
        return super().observe_system_stage(binding, reply)


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=3600, journey_type=DesktopChoiceJourney)


E2E_CASES = {'limited-child-gnome-only': execute}
