"""Case 279: a child with screen-time limits is refused outside the sign-in screen.

Jamie turns Jordan's limit on in Parent through the existing GDM and PARENT
blocks. SSH and text-console sign-ins then use the command-driven console block.
"""

from accessible_ui import NAMED_CHILD_OPERATIONS
from installed_journey import JourneyPlan, record_installed_journey
from journey_blocks import fresh_desktop, limit_visit, prefixed_stages


def text_console(prefix, role, result):
    """Matches onpc_sign_in_routes::text_console for one account on VT6."""
    return {f'{prefix}-login-ready': f'system:console-vt-{role}-login-ready',
            f'{prefix}-password-ready': f'system:console-vt-{role}-password-ready',
            f'{prefix}-{result}': f'system:console-vt-{role}-{result}'}


VISIT = limit_visit('enable', {'enable-limit': 'ui:time-explanation-setup-thirty-read'},
                    selected='ui:existing-returned')
SSH = {'ssh-jordan': 'system:console-ssh-standard-refused',
       'ssh-riley': 'system:console-ssh-child-signed-in',
       'ssh-root': 'system:console-ssh-root'}
CONSOLE = {**text_console('vt-jordan', 'standard', 'refused'),
           **text_console('vt-jamie', 'parent', 'signed-in')}
SCREENS = {**VISIT, **SSH, **CONSOLE}
PLAN = JourneyPlan(
    prefix='console-refusal-case', worker_mode='console_refusal_case', screen_tags=SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup', **{stage: 'step-1' for stage in VISIT},
            'enable-installed-greeter': 'start', **{stage: 'step-2' for stage in SSH},
            **{stage: 'step-3' for stage in CONSOLE}},
    child_bindings={stage: 'existing' for stage, tag in SCREENS.items()
                    if tag.startswith('ui:') and tag[3:] in NAMED_CHILD_OPERATIONS},
    invocations=tuple(prefixed_stages('enable', fresh_desktop('parent'))),
    challenges={'enable': ('parent', 'enable-recipient-qualified', 'enable-recipient-rechecked')})

# Live qualification of the console block alone: unlimited accounts only.
QUALIFICATION_SCREENS = {'ssh-riley': SSH['ssh-riley'], 'ssh-root': SSH['ssh-root'],
                         **text_console('vt-jamie', 'parent', 'signed-in')}
QUALIFICATION_PLAN = JourneyPlan(
    prefix='console-sign-in', worker_mode='console_sign_in', screen_tags=QUALIFICATION_SCREENS,
    phases={'ready': 'setup', 'setup-detached': 'setup',
            **{stage: 'step-1' for stage in QUALIFICATION_SCREENS}, 'ssh-riley': 'start'})


def execute(recorder, context):
    record_installed_journey(recorder, context, PLAN, timeout=1800)


E2E_CASES = {'limited-child-console-refused': execute}
