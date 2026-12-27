"""E2E-077: Riley's Plasma countdown follows Parent's live saves.

Riley (`child`) is the limited child and Jamie (`parent`) the parent. Riley's
desktop keeps running: each leave locks it and shows the greeter's account list
(SDDM's on Kubuntu, Plasma Login Manager's on Fedora KDE), Jamie signs in beside it, saves once and signs out, and Riley returns to the
same session. The panel holding the clock is read through Plasma's scripting
interface (`session_control.plasma_panel_layout`): Jamie's first save adds one
countdown just before the clock, turning the limit off removes it and turning
it on again adds one countdown while the other widgets keep their place and
identity. A station grant before the Off save shows that the save clears it.
The case (`toggle_plan`) then follows the countdown and its menu, the request
window, two approvals whose game time ends with Riley's own warning over a
full-screen game, and Pause timer from the overlay; `PANEL_PLAN` qualifies its
first three journeys without fixture apps on Kubuntu. The failed first activation
is system case 332; journeys without a working widget are E2E-078 and E2E-079.
`onpc_plasma_panel::run_*` perform the same stages.
"""

import time
from copy import deepcopy

from accessible_ui import KIOSK_BOUND_OPERATIONS, PRESET_LABELS, countdown_seconds
from countdown import CountdownObservation, check_countdown_balance
from greeter_entry_cases import PLASMA_NOTICES, history, plasma_plan, plasma_plans, run
from journey_blocks import (game_usable_app, parent_management, plasma_leave, prefixed_stages, sddm_desktop,
                            sddm_entries, sddm_station_entry)
from journey_checks import AllowanceJourney
from kubuntu_sddm_sign_in import (APP_ACCESS, APP_RULES, LOCKER_CHOICES, LOCKER_REQUEST, PARENT_COMMANDS,
                                  SddmSignInQualification, station_grant)
from private_artifacts import require
from real_interval import interval_action
from request_flow import overlay_authentication, prepared_request
from saved_time_away_daily import ACTIONS as CARD_ACTIONS
from saved_time_retained_unlock import SECONDS_MARGIN, check_running_decrease, elapsed_interval
from ui_observations import SettingsObservation


DAILY_SECONDS = 3600
GRANT_SECONDS = LOCKER_CHOICES['duration_seconds']
# The panel tooltip's first line says which time the countdown is.
GAME_TOOLTIP, TOTAL_TOOLTIP = '• Game time remaining: ', '• Time remaining: '


def parent_visit(name, provider):
    """Jamie signs in beside the locked desktops and selects Riley in a new Parent window."""
    return {**sddm_desktop('parent', name, 'fresh', provider=provider),
            **prefixed_stages(name, {**parent_management(), 'parent-command': PARENT_COMMANDS[provider]})}


def child_return(name, panel, provider):
    """Riley returns to the same desktop, whose panel reaches the declared state.

    `name` differs from every `parent_visit` name: both name greeter entry stages.
    """
    return {**sddm_desktop('child', name, 'retained', provider=provider),
            f'{name}-panel': f'system:child-plasma-panel-{panel}',
            f'{name}-countdown': 'ui:child-countdown-' + ('present' if panel == 'countdown' else 'absent')}


def switches(provider, apps):
    """Jamie turns Riley's limit on, off and on again; `apps` adds the app rules."""
    # Riley signs in before any limit: the stock panel holds no countdown.
    start = {
        **sddm_desktop('child', 'child', 'fresh', provider=provider),
        'stock-panel': 'system:child-plasma-panel-plain',
        # The countdown's controls are public in Riley's fresh sign-in
        # (`fresh-off`): Kubuntu's Plasma reads this choice when it starts.
        'accessibility': 'system:child-plasma-accessibility',
        **plasma_leave('child', 'child-leave'),
    }
    # Jamie turns on Riley's limit with one hour, reads the KDE Plasma notice and,
    # with `apps`, saves H Hard and S Soft. Riley's panel gains one countdown
    # before the clock.
    enable = {
        **parent_visit('enable', provider),
        'enable-toggle': 'ui:parent-toggle-enabled',
        'enable-saved': 'ui:parent-save-enabled',
        'enable-allowance': 'ui:allowance-60-select',
        'enable-allowance-read': 'ui:allowance-60-read',
        'enable-settings': 'ui:parent-selected',
        'enable-time': 'ui:time-explanation-reach-read',
        'notice': PLASMA_NOTICES[provider],
        **(APP_RULES if apps else {}),
        **plasma_leave('parent', 'enable-leave', logout=True),
        **child_return('on', 'countdown', provider),
        **plasma_leave('child', 'on-leave'),
    }
    # A real 20-minute station grant, which the Off save clears. Off removes the
    # countdown from Riley's running desktop and from a fresh sign-in; the hour
    # and, with `apps`, H's rule stay saved.
    disable = {
        **station_grant(provider=provider),
        **parent_visit('off', provider),
        'off-time': 'ui:time-explanation-reach-read',
        'off-toggle': 'ui:parent-toggle-disabled',
        'off-saved': 'ui:parent-save-disabled',
        'off-settings': 'ui:parent-selected',
        **({'off-apps-page': 'ui:parent-apps-page', 'off-hard-row': 'ui:access-hard-row'} if apps else {}),
        **plasma_leave('parent', 'off-leave', logout=True),
        **child_return('cleared', 'plain', provider),
        'cleared-logout': 'system:child-plasma-logout',
        **sddm_desktop('child', 'fresh-off', 'fresh', provider=provider),
        'fresh-off-panel': 'system:child-plasma-panel-plain',
        'fresh-off-countdown': 'ui:child-countdown-absent',
        # Fedora forgets the choice at sign-out and applies it to a running Plasma.
        'fresh-off-accessibility': 'system:child-plasma-accessibility',
        **plasma_leave('child', 'fresh-off-leave'),
    }
    # On again: one countdown, without the cleared grant, beside the same widgets.
    reenable = {
        **parent_visit('again', provider),
        'again-toggle': 'ui:parent-toggle-enabled',
        'again-saved': 'ui:parent-save-enabled',
        'again-settings': 'ui:parent-selected',
        'again-time': 'ui:time-explanation-reach-read',
        **plasma_leave('parent', 'again-leave', logout=True),
        **child_return('back', 'countdown', provider),
    }
    return {**start, **enable, **disable, **reenable}


# Riley moves the countdown to the panel's start, where the product's next
# panel check keeps it, opens its menu and closes it by pressing the clock,
# and saves the final-minute animation choice.
PANEL = {
    'move': 'system:child-plasma-countdown-move',
    'moved-countdown': 'ui:child-countdown-present',
    'menu': 'system:child-plasma-countdown-menu',
    'animation-set': 'ui:child-countdown-animation-off',
    'animation-read': 'ui:child-countdown-animation-read',
}


def hide(provider):
    """The countdown hides and refuses input while Riley's desktop is locked and
    while the greeter is shown in front of it, then returns with Riley on the same
    desktop, with the same panel service and the saved animation choice."""
    return {
        'panel-bound': 'ui:child-countdown-session-pin',
        'hide-lock': 'system:child-plasma-lock',
        'locked-countdown': 'ui:child-countdown-session-locked',
        'hide-return': 'system:child-plasma-return-greeter',
        'greeter-countdown': 'ui:child-countdown-session-greeter',
        **sddm_desktop('child', 'shown', 'retained', provider=provider),
        'panel-restored': 'ui:child-countdown-session-restored',
    }


REQUEST = ('child', 'parent', 600, True)
REQUEST_CHOICES = dict(child='fixture-child', approver='fixture-parent', duration_seconds=600, allow_soft=True)
# The countdown opens the request window: KWin shows one focused fullscreen
# window on the panel's screen, activity and desktop. Pressing the countdown
# again activates the same window with a fresh token and keeps Riley's
# choices; Cancel closes it and the countdown stays.
OPEN = {
    'request-launch': 'ui:overlay-panel-launch-fresh',
    'request-window': 'system:child-plasma-request-window',
    **prepared_request(prefix='open', entry='open', initial='observed', surface='overlay', **REQUEST_CHOICES),
    'request-again': 'system:child-plasma-request-again',
    'again-estimate': 'ui:overlay-request-estimate',
    'request-cancel': 'ui:overlay-request-cancel',
    'request-closed': 'ui:overlay-desktop',
    'cancel-countdown': 'ui:child-countdown-present',
}


def approval(name):
    """A new request from the panel; Jamie approves it in KDE's password prompt and the window closes."""
    return prefixed_stages(name, {
        'launch': 'ui:overlay-panel-launch-fresh',
        'window': 'system:child-plasma-request-window',
        **prepared_request(prefix='new', entry='open', initial='observed', surface='overlay', **REQUEST_CHOICES),
        **overlay_authentication(result='approval', prefix='approval'),
        'closed': 'ui:overlay-desktop',
        'countdown': 'ui:child-countdown-present',
    })


# Riley's full-screen game, open before the first approval and kept through
# both warning intervals.
GAME = {**prefixed_stages('game', game_usable_app(mode='fullscreen')),
        'game-resume': 'ui:game-resume', 'game-resumed': 'ui:game-resumed'}


def interval(name, provider):
    """`approval(name)`, whose game time ends with the countdown hidden on the locked
    desktop; Riley returns to it from the greeter with daily time left.

    Before the approval Riley saves the warning preference in the open request
    (`reminders-on`, `reminders-off`); after it the guest observer follows the
    warning to the lock (`warning-on`, `warning-off`).
    """
    return {**approval(name),
            f'{name}-locked-countdown': 'ui:child-countdown-session-locked',
            f'{name}-return': 'system:child-plasma-return-greeter',
            **sddm_desktop('child', f'{name}-back', 'retained', provider=provider),
            f'{name}-back-countdown': 'ui:child-countdown-present'}


def pause(provider):
    """Riley pauses the timer from the panel's request window, and it starts once at the next sign-in.

    Approved time opens while daily time ticks with the approved minutes
    waiting behind it. Pause timer's sign-out warning is cancelled: the desktop
    and its timer go on. A fresh Pause timer, confirmed, signs Riley out to the
    greeter, where two station reads far apart show the time stopped and saved.
    After Riley's sign-in the moved countdown keeps its animation choice and
    Jamie still reads H's rule.
    """
    return {
        'pause-launch': 'ui:overlay-panel-launch-fresh',
        'pause-window': 'system:child-plasma-request-window',
        'pause-form': 'ui:request-overlay-riley-ready',
        'pause-tab': 'ui:overlay-saved-tab-approved',
        'pause-read': 'ui:overlay-saved-read',
        'pause-warning': 'ui:overlay-allowance-pause',
        'pause-kept': 'ui:overlay-allowance-logout-cancel',
        'pause-reread': 'ui:overlay-saved-read',
        'pause-again': 'ui:overlay-allowance-pause',
        'pause-confirm': 'ui:overlay-allowance-logout-confirm',
        **prefixed_stages('saved', sddm_station_entry(provider=provider)),
        'saved-child': 'ui:kiosk-request-child',
        'saved-tab': 'ui:kiosk-saved-tab-approved',
        'saved-read': 'ui:kiosk-saved-read',
        'saved-reread': 'ui:kiosk-saved-read',
        'saved-cancel': 'ui:kiosk-request-cancel',
        'saved-returned': f'ui:{provider}-station-returned',
        **sddm_desktop('child', 'resumed', 'fresh', provider=provider),
        'resumed-countdown': 'ui:child-countdown-present',
        'resumed-animation': 'ui:child-countdown-animation-read',
        **plasma_leave('child', 'resumed-leave'),
        **parent_visit('rules', provider),
        'rules-apps-page': 'ui:parent-apps-page',
        'rules-hard-row': 'ui:access-hard-row',
        **plasma_leave('parent', 'rules-leave', logout=True),
    }


# Long enough for a ticking timer to show, and a stopped one not to.
HOLD_SECONDS = 30
# A saved grant may lose this much between the accepted sign-in and the desktop.
SIGN_IN_SECONDS = 10
STAGE_ACTIONS = {'first-new-estimate': 'reminders-on', 'first-countdown': 'warning-on',
                 'second-new-estimate': 'reminders-off', 'second-countdown': 'warning-off',
                 'pause-kept': 'real-interval', 'saved-read': 'real-interval'}
# The saved warning: five minutes with literal text.
WARNING = {'value': 300, 'unit': 'second', 'text': 'Save your game now'}
# The panel layouts each of the above compares with Riley's stock panel.
PANELS = {'on-panel': 'before-clock', 'cleared-panel': 'plain', 'fresh-off-panel': 'plain',
          'back-panel': 'before-clock', 'move': 'moved'}
HOUR = (PRESET_LABELS[60],)
SETTINGS = {'enable-parent-selected': SettingsObservation('fixture-child', False, ('0 minutes',)),
            'enable-settings': SettingsObservation('fixture-child', True, HOUR),
            'off-parent-selected': 'enable-settings',
            'off-settings': SettingsObservation('fixture-child', False, HOUR),
            'again-parent-selected': 'off-settings',
            'again-settings': 'enable-settings',
            'rules-parent-selected': 'again-settings'}
ACCESS = {**APP_ACCESS, 'off-hard-row': APP_ACCESS['hard-row'], 'rules-hard-row': APP_ACCESS['hard-row']}


def plan(prefix, worker_mode, provider, steps, actions=None):
    screens = {stage: tag for step in steps for stage, tag in step.items()}
    require(len(screens) == sum(len(step) for step in steps), prefix + ':stage-names')
    # Riley's requests bind the plan; the station grant binds its own stages.
    station = {stage: LOCKER_REQUEST for stage, tag in station_grant(provider=provider).items()
               if stage in screens and tag.removeprefix('ui:') in KIOSK_BOUND_OPERATIONS}
    return history(prefix, worker_mode, steps, entries=sddm_entries(screens), greeter_provider=provider,
                   settings_checks={stage: check for stage, check in SETTINGS.items() if stage in screens},
                   balance_checks={'enable-time': DAILY_SECONDS},
                   # The game is Riley's.
                   child_bindings={'notice': 'child', **{stage: 'child' for stage in GAME if stage in screens}},
                   kiosk_request=REQUEST, overlay_request=REQUEST,
                   kiosk_requests=station, stage_actions={'child-desktop': 'keep-ssh-session', **(actions or {})})


# Live qualification of the panel, menu and request-window bindings (journeys
# 1, 2's panel and 3's window). It prepares no fixture apps, so it saves and
# reads no app rule.
PANEL_PLAN = plan('kubuntu-plasma-panel', 'kubuntu_plasma_panel', 'sddm',
                  (switches('sddm', False), PANEL, hide('sddm'), OPEN, approval('first')))


def toggle_plan(family, provider):
    """The case at one Plasma greeter: each step is one journey of the scenario."""
    return plan(family + '-plasma-panel-toggle', family + '_plasma_panel_toggle', provider,
                (switches(provider, True), {**PANEL, **hide(provider)}, OPEN,
                 {**GAME, **interval('first', provider), **interval('second', provider)}, pause(provider)),
                STAGE_ACTIONS)


PLANS = plasma_plans(toggle_plan)


class PlasmaPanelJourney(AllowanceJourney):
    """Panel layouts against Riley's stock panel; Jamie's balances against the countdown."""

    def __init__(self, context, progress, plan, *, actions=None):
        super().__init__(context, progress, plan, actions=actions)
        self.stock = self.countdown_id = self.balance = self.window = self.game = self.warning = None
        self.running = None
        self.marks, self.deliveries = {}, set()

    def check_panel(self, stage, layout):
        """The stock widgets keep their order and identity; at most one countdown sits in the declared place."""
        expected = PANELS[stage]
        widgets, place = layout['widgets'], layout['countdown']
        neighbours = [widget for index, widget in enumerate(widgets) if index != place]
        require(neighbours == self.stock['widgets'] and layout['panel'] == self.stock['panel'],
                'plasma-panel:neighbours-changed')
        if expected == 'plain':
            require(place is None, 'plasma-panel:countdown-left')
        elif expected == 'before-clock':
            require(place == layout['clock'] - 1, 'plasma-panel:countdown-place')
            self.countdown_id = widgets[place]
        else:
            # The moved countdown is the same widget, first in the panel.
            require(place == 0 and widgets[0] == self.countdown_id, 'plasma-panel:moved-countdown')
        return {'neighbours_unchanged': True, 'countdown_place': expected}

    def check_settings(self, stage, observed):
        super().check_settings(stage, observed)
        # When each check ran, before its reply and so before the next input.
        self.marks[stage] = time.monotonic_ns()
        if stage == 'stock-panel':
            self.stock = deepcopy(observed['system'])
        elif stage in PANELS:
            observed['comparison'] = self.check_panel(stage, observed['system'])
        elif stage in ACCESS:
            app, choice = ACCESS[stage]
            require(observed['ui'].get('access') == {'app': app, 'choice': choice}, 'plasma-panel:access')
        elif stage == 'enable-time':
            self.balance = observed['ui']['time_explanation']
        elif stage in ('off-time', 'again-time'):
            value = observed['ui']['time_explanation']
            daily, grant, total = (value[key]['seconds'] for key in ('daily', 'one_time', 'total'))
            precision = max(value[key]['precision_seconds'] for key in ('daily', 'one_time', 'total'))
            if stage == 'off-time':
                # Riley stays locked, so daily time waits. The grant runs from
                # its approval, issued between the rechecked prompt and success.
                low = (self.ui.read_bounds[0] - self.marks['approval-success']) / 1e9
                high = (self.ui.read_bounds[1] - self.marks['approval-rechecked']) / 1e9
                require(GRANT_SECONDS - high - SECONDS_MARGIN <= grant <= GRANT_SECONDS - low + SECONDS_MARGIN
                        and 0 < daily <= DAILY_SECONDS, 'plasma-panel:granted-balance')
            else:
                # Off cleared the grant. Since Jamie's first read Riley used at
                # most the real time between both reads of the hour.
                elapsed = (value['observed_monotonic_ns'] - self.balance['observed_monotonic_ns']) / 1e9
                first = self.balance['daily']['seconds']
                require(grant == 0 and first - elapsed - precision <= daily <= first + precision
                        and abs(total - daily) <= precision, 'plasma-panel:grant-not-cleared')
                self.balance = value
            observed['comparison'] = {'daily_seconds': daily, 'grant_seconds': grant}
        elif stage in ('back-countdown', 'first-back-countdown', 'second-back-countdown'):
            # Usable time is what Jamie last read plus the minutes approved
            # since, less at most the real time since: one clock counts it.
            countdown = CountdownObservation.from_value(observed['ui']['countdown'], present=True)
            require(stage == 'back-countdown' or countdown.tooltip.startswith(TOTAL_TOOLTIP),
                    'plasma-panel:usable-countdown')
            approvals = {'back-countdown': 0, 'first-back-countdown': 1, 'second-back-countdown': 2}[stage]
            observed['comparison'] = check_countdown_balance(
                countdown, seconds=self.balance['total']['seconds'] + approvals * REQUEST[2],
                precision_seconds=self.balance['total']['precision_seconds'],
                observed_monotonic_ns=self.balance['observed_monotonic_ns'], max_elapsed_seconds=None)
        elif stage in ('animation-read', 'resumed-animation'):
            require(observed['ui']['panel_animation']['animation'] is False, 'plasma-panel:animation-choice')
        elif stage in ('pause-read', 'pause-kept', 'pause-reread', 'saved-read', 'saved-reread'):
            observed['comparison'] = self.check_approved_time(stage, observed['ui'])
        elif stage == 'resumed-countdown':
            # Signing in starts the saved time once: at most the real time since
            # the station's last read has been used.
            total, _grant, _game, _bounds, guest_ns = self.running
            countdown = CountdownObservation.from_value(observed['ui']['countdown'], present=True)
            require(countdown.tooltip.startswith(TOTAL_TOOLTIP), 'plasma-panel:usable-countdown')
            observed['comparison'] = check_countdown_balance(
                countdown, seconds=total, precision_seconds=1, observed_monotonic_ns=guest_ns,
                max_elapsed_seconds=None)
        elif stage == 'request-window':
            self.window = observed['system']
        elif stage == 'request-again':
            # The same window, raised on the same screen, not a second one.
            window = observed['system']
            require(all(window[key] == self.window[key] for key in
                        ('window', 'output', 'focused', 'fullscreen', 'activity_bound')),
                    'plasma-panel:request-window-replaced')
            observed['comparison'] = {'same_window': True}
        elif stage.endswith('-approval-open'):
            self.game = observed['ui']['approval']['soft_app_seconds']
        elif stage in ('first-countdown', 'second-countdown'):
            # Game time runs from the approval, issued after the submit-ready
            # proof and before the success read; nothing else may be quick.
            countdown = CountdownObservation.from_value(observed['ui']['countdown'], present=True)
            low, high = countdown_seconds(countdown.text)
            name = stage.removesuffix('-countdown')
            least = self.game - (self.ui.read_bounds[1] - self.marks[name + '-approval-submit-ready']) / 1e9
            most = self.game - (self.ui.read_bounds[0] - self.marks[name + '-approval-success']) / 1e9
            require(countdown.tooltip.startswith(GAME_TOOLTIP)
                    and low <= most + SECONDS_MARGIN and high >= least - SECONDS_MARGIN, 'plasma-panel:game-countdown')
            observed['comparison'] = {'game_seconds': [low, high], 'expected_seconds': [least, most]}
        elif stage in ('open-estimate', 'again-estimate', 'first-new-estimate', 'second-new-estimate'):
            request = observed['ui']['valid_choice']['request']
            require(request['child'] == 'fixture-child' and request['approver'] == 'fixture-parent'
                    and request['duration_seconds'] == REQUEST[2] and request['allow_soft'] is REQUEST[3],
                    'plasma-panel:request-choices')

    def check_approved_time(self, stage, ui, *, redeemed=False):
        """Daily time ticks first while the approved minutes wait whole; once paused nothing ticks.

        A `redeemed` saved grant starts when the sign-in is accepted, so its
        first read may lack the seconds until daily time starts counting.
        """
        value = ui['saved_time']['time'] if stage == 'pause-kept' else ui['saved_time']
        timer = 'saved' if stage.startswith('saved-') else 'fixed'
        require(value['child'] == 'fixture-child' and value['state'] == 'ready' and value['timer_state'] == timer
                and [name for name, offered in value['actions'].items() if offered] == [CARD_ACTIONS[timer]],
                'plasma-panel:approved-time-state')
        total, grant = value['remaining_seconds'], value['grant_seconds']
        game = (value['soft_apps'] or {}).get('seconds', 0)
        require(0 < grant < total, 'plasma-panel:approved-time-amounts')
        result = {'daily_seconds': total - grant, 'grant_seconds': grant, 'game_seconds': game}
        if stage != 'pause-read':
            before, before_grant, before_game, bounds, _guest = self.running
            require(before_grant - (SIGN_IN_SECONDS if redeemed else 0) <= grant <= before_grant and game == before_game,
                    'plasma-panel:approved-time-grant')
            if stage == 'pause-reread':
                # Cancelling the warning kept the timer running.
                result.update(check_running_decrease((before, bounds), total, self.ui.read_bounds))
            elif stage == 'saved-reread':
                # Stopped: the second read, long after, may straddle a tick only.
                require(abs(before - total) <= 2, 'plasma-panel:saved-time-charged')
            else:
                # The warning and the sign-out at most used the real time between both reads.
                _low, high = elapsed_interval(bounds, self.ui.read_bounds)
                require(0 <= before - total <= high + SECONDS_MARGIN, 'plasma-panel:approved-time-total')
        self.running = (total, grant, game, self.ui.read_bounds, value['observed_monotonic_ns'])
        return result

    def reminder(self, guard, action):
        guard()
        value = self.ui.observe('binding-reminder-overlay-' + action).get('reminders')
        guard()
        return value

    @staticmethod
    def reminders(show):
        """In the open request Riley saves the warning, then turns the full-screen preference off."""
        def save(journey, guard):
            before = journey.reminder(guard, 'open')
            if show:
                require(before['show_in_fullscreen'] is True, 'plasma-panel:fullscreen-default')
                journey.reminder(guard, 'delete-all')
                draft = journey.reminder(guard, 'create-five-minute-warning')
            else:
                draft = journey.reminder(guard, 'fullscreen-false')
            journey.reminder(guard, 'save')
            saved = journey.reminder(guard, 'open')
            journey.reminder(guard, 'cancel')
            rows = saved['records']
            require(rows == draft['records'] and saved['show_in_fullscreen'] is show and len(rows) == 1
                    and {key: rows[0][key] for key in WARNING} == WARNING
                    and (show or rows == journey.warning), 'plasma-panel:saved-warning')
            journey.warning = deepcopy(rows)
            journey.ui.observe('overlay-request-estimate')
            guard()
            return {'records': rows, 'show_in_fullscreen': show}
        return save

    @staticmethod
    def warning_interval(show):
        """The guest observer follows the warning over the full-screen game to the game-time lock."""
        def observe(journey, guard):
            guard()
            journey.ui.natural_reminder_record = {'records': deepcopy(journey.warning), 'language': 'en',
                                                  'fullscreen': show, 'close_previous_game': False,
                                                  'prepared': True}
            result = journey.ui.observe('child-reminder-history-wait')['natural_reminder']
            guard()
            initial, (emission,), shown = result['initial'], result['emissions'], result['visibility']
            # Delivered as the countdown crosses five minutes, once, counting game time.
            threshold = WARNING['value']
            elapsed = [(emission['read_bounds'][0] - initial['read_bounds'][1]) / 1e9,
                       (emission['read_bounds'][1] - initial['read_bounds'][0]) / 1e9]
            require(result['removed'] is True and emission['soft_app'] is True
                    and initial['seconds'] - threshold - 2 <= elapsed[1]
                    and elapsed[0] < initial['seconds'] - threshold + 15
                    and emission['delivery_id'] not in journey.deliveries, 'plasma-panel:warning-crossing')
            require(shown['fullscreen_enabled'] is show and shown['held_while_covered'] is not show
                    and shown['focus_kept'] and shown['auto_closed'] and shown['shown_once'],
                    'plasma-panel:warning-presentation')
            journey.deliveries.add(emission['delivery_id'])
            # Game time ends at the lock, not before.
            elapsed = [(result['lock_read_bounds'][0] - initial['read_bounds'][1]) / 1e9,
                       (result['lock_read_bounds'][1] - initial['read_bounds'][0]) / 1e9]
            require(initial['seconds'] - 2 <= elapsed[1] and elapsed[0] < initial['seconds'] + 15,
                    'plasma-panel:game-time-lock')
            return result
        return observe


class PlasmaPanelQualification(SddmSignInQualification):
    """`check_kubuntu_plasma_panel`: the panel bindings in journeys 1 and 2's own order."""
    plan = PANEL_PLAN
    journey_type = PlasmaPanelJourney


def execute(recorder, context):
    from e2e_fixture_preparation import REMINDER_SUBSETS
    context.fixture_subsets = REMINDER_SUBSETS
    context.fixture_caller = 'E2E-077/plasma-panel-toggle-and-request'
    run(recorder, context, plasma_plan(context, PLANS), PlasmaPanelJourney, 9000, {
        'reminders-on': PlasmaPanelJourney.reminders(True), 'reminders-off': PlasmaPanelJourney.reminders(False),
        'warning-on': PlasmaPanelJourney.warning_interval(True),
        'warning-off': PlasmaPanelJourney.warning_interval(False),
        'real-interval': interval_action(HOLD_SECONDS)})


E2E_CASES = {'plasma-panel-toggle-and-request': execute}

