"""Recover the Plasma countdown widget after its first activation fails (system 332).

The child is signed in to Plasma with limits off. Plasma's own scripting API
removes every panel of that live desktop, so the widget has nowhere to go.
Parent's live enable must still succeed and take effect, while the broker's
panel worker reports a separate `core.plasma-panel` layout diagnostic and
keeps retrying. The same scripting API then rebuilds the original panel in the
same session. Without another save or grant, the worker's next pass must add
one working widget just before the clock, and its later verification must keep
that one instance. These Plasma scripting reads stay in this engineering check.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import pwd
import time

from product_logs import read_events
import system_guest as guest
from system_assertions import accepted, account_property, call, counting_daily_allowance, validation_stage
from system_enforcement import sign_out
from system_entry_retry import desktop_session, matching_events
from system_graphical_expiry import wait_for
from system_kiosk_confinement import user_command
from system_session_expiry import LIMITS, identities

DAILY_MINUTES = 60
PLUGIN = 'com.puffyslippers.ohnoParentControl'
CLOCK = 'org.kde.plasma.digitalclock'
CHILD_UI = ('com.puffyslippers.OhNoParentControl.ChildUI', '/com/puffyslippers/OhNoParentControl/ApplicationUI',
            'com.puffyslippers.OhNoParentControl.ApplicationUI1')
# The worker retries a missing layout every five seconds and checks an applied
# widget again after sixty.
RETRY_SECONDS = 5
RECONFIRM_SECONDS = 60 + 2 * RETRY_SECONDS
# The broker's log keeps one copy of an identical event per minute.
LOG_REPEAT_SECONDS = 60
LAYOUT = ('print(JSON.stringify(panels().map(function (panel) { return {'
          'id: panel.id, screen: panel.screen, location: panel.location, '
          'widgets: panel.widgets().map(function (widget) { return {'
          'id: widget.id, type: widget.type, index: widget.index, loaded: !!widget.version}; })}; })));')
REMOVE = 'panels().forEach(function (panel) { panel.remove(); }); print(panelIds.length);'
# A new panel is empty; each widget is appended in its original order.
RESTORE = ('(function (original) { var panel = new Panel; panel.location = original.location; '
           'original.types.forEach(function (type) { panel.addWidget(type); }); print(panelIds.length); })')


def require(condition, category):
    guest.require(condition, 'plasma-panel:' + category)


def busctl(uid, *arguments, reply_type='s'):
    reply = json.loads(user_command(pwd.getpwuid(uid), [
        '/usr/bin/busctl', '--user', '--json=short', '--timeout=10s', 'call', *arguments], timeout=20))
    require(reply.get('type') == reply_type and len(reply.get('data', ())) == 1, 'bus-reply')
    return reply['data'][0]


def layout_warning_since(moment):
    """The worker's missing-layout warning, written after the given time on this guest's clock."""
    return any(row['event'] == 'core.plasma-panel' and row['fields'].get('stage') == 'layout'
               and datetime.fromisoformat(row['timestamp']) >= moment for row in read_events('broker'))


def has_owner(uid, name):
    return busctl(uid, 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'NameHasOwner',
                  's', name, reply_type='b')


def script(uid, text):
    return busctl(uid, 'org.kde.plasmashell', '/PlasmaShell', 'org.kde.PlasmaShell', 'evaluateScript',
                  's', text).strip()


def layout(uid):
    """Every panel with its widgets in panel order."""
    panels = json.loads(script(uid, LAYOUT))
    require(isinstance(panels, list) and len(panels) <= 8, 'layout')
    for panel in panels:
        panel['widgets'].sort(key=lambda widget: widget['index'])
    return panels


def types(panel):
    return [widget['type'] for widget in panel['widgets']]


def default_layout(uid, timeout=90):
    """The last layout read, waiting until Plasma shows a panel with its clock on a screen."""
    deadline = time.monotonic() + timeout
    while True:
        panels = layout(uid)
        if any(CLOCK in types(panel) and panel['screen'] >= 0 for panel in panels) or time.monotonic() >= deadline:
            return panels
        time.sleep(1)


def expected_types(original):
    """The original widgets with one instance just before the clock, or at the end."""
    result = list(original)
    result.insert(result.index(CLOCK) if CLOCK in result else len(result), PLUGIN)
    return result


def remaining_seconds(uid):
    """The live countdown from the widget's own application endpoint, or None without one."""
    if not has_owner(uid, CHILD_UI[0]):
        return None
    value = json.loads(busctl(uid, *CHILD_UI, 'Call', 'ssss', 'child-screen-time-indicator',
                              'child-remaining-time', 'getValue', '{}'))
    require(type(value) is int, 'countdown-value')
    return value


def recovered(uid, original):
    """One connected panel with the original widgets and one loaded instance before the clock."""
    panels = layout(uid)
    if len(panels) != 1 or panels[0]['screen'] < 0 or types(panels[0]) != expected_types(original):
        return None
    widget, = (widget for widget in panels[0]['widgets'] if widget['type'] == PLUGIN)
    seconds = remaining_seconds(uid)
    if not widget['loaded'] or seconds is None or seconds <= 0:
        return None
    return panels[0], widget['id'], seconds


def verify(record, enter):
    accounts = identities()
    child, parent = accounts['child'], accounts['parent']
    account = pwd.getpwuid(child)
    manager = Path('/etc/systemd/system/display-manager.service').resolve(strict=True).name
    require(manager == 'sddm.service', 'requires-sddm')
    settings = json.loads(accepted(call(parent, 'GetPreferences', '(u)', (child,)))[0])
    require(not settings['parent_control_enabled'] and desktop_session(child, plasma=True) is None
            and account_property(child, LIMITS, 'ActiveExtension') == [0, 0], 'requires-clean-fixture')

    def stage(name):
        return validation_stage('plasma-panel', name, record=record)

    def result(name, value):
        record('onpc.plasma-panel.' + name, json.dumps(value, sort_keys=True))

    original = removed = None
    try:
        with stage('panel-removed'):
            enter('plasma-panel-child-initial')
            session = desktop_session(child, plasma=True)
            require(session is not None and session[2:] == ('no', 'yes'), 'child-desktop')
            # Plasma registers its shell after the desktop appears, and a first
            # sign-in answers scripts before its default layout has a panel.
            wait_for(lambda: has_owner(child, 'org.kde.plasmashell'), 'plasma-panel:shell-missing', timeout=60)
            started = time.monotonic()
            panels = default_layout(child)
            result('default-layout', {'seconds': round(time.monotonic() - started), 'panels': [
                {'screen': panel['screen'], 'location': panel['location'], 'widgets': types(panel)}
                for panel in panels]})
            require(len(panels) == 1 and panels[0]['screen'] >= 0 and CLOCK in types(panels[0])
                    and PLUGIN not in types(panels[0]), 'default-layout')
            original = {'location': panels[0]['location'], 'types': types(panels[0])}
            removed = True
            require(script(child, REMOVE) == '0', 'panels-not-removed')
            # Absence holds before enabling: Plasma has no panel to place a widget on.
            time.sleep(RETRY_SECONDS)
            require(layout(child) == [] and remaining_seconds(child) is None, 'panel-returned')
            result('removed', {'panels': 0, 'original_widgets': len(original['types'])})

        with stage('enable-without-panel'):
            accepted(call(parent, 'SetParentControl', '(ubu)', (child, True, DAILY_MINUTES)))
            enabled_at = datetime.now(timezone.utc)
            enabled = json.loads(accepted(call(parent, 'GetPreferences', '(u)', (child,)))[0])
            require(enabled['parent_control_enabled'] and enabled['daily_time_limit_minutes'] == DAILY_MINUTES,
                    'enable-not-saved')
            # Limits take effect while the widget cannot be activated.
            wait_for(lambda: counting_daily_allowance(parent, child), 'plasma-panel:daily-not-ticking', timeout=60)
            wait_for(lambda: layout_warning_since(enabled_at), 'plasma-panel:diagnostic-missing',
                     timeout=LOG_REPEAT_SECONDS + 3 * RETRY_SECONDS)
            require(layout(child) == [] and remaining_seconds(child) is None
                    and desktop_session(child, plasma=True) == session, 'activation-not-failed')
            result('failed-activation', {'saved': True, 'daily_counting': True, 'diagnostic': 'layout'})

        with stage('panel-restored'):
            recovered_before = matching_events('core.panel-recovered', enabled=True)
            require(script(child, RESTORE + '(' + json.dumps(original) + ');') == '1', 'panel-not-restored')
            removed = False
            panel, widget, seconds = wait_for(lambda: recovered(child, original['types']),
                                              'plasma-panel:widget-not-recovered', timeout=60)
            require(0 < seconds <= DAILY_MINUTES * 60, 'countdown')
            wait_for(lambda: matching_events('core.panel-recovered', recovered_before, enabled=True),
                     'plasma-panel:recovery-not-recorded', timeout=30)
            result('recovered', {'panels': 1, 'instances': 1, 'before_clock': CLOCK in original['types']})

        with stage('reconciled'):
            # The worker checks the applied widget again; it keeps the same instance.
            time.sleep(RECONFIRM_SECONDS)
            again = recovered(child, original['types'])
            require(again is not None and again[0]['id'] == panel['id'] and again[1] == widget,
                    'widget-changed-after-reconciliation')
            require(account_property(child, LIMITS, 'ActiveExtension') == [0, 0]
                    and desktop_session(child, plasma=True) == session, 'grant-or-session-changed')
            result('reconciled', {'instances': 1, 'same_widget': True, 'grant': 0})
    finally:
        with stage('restoration'):
            try:
                accepted(call(parent, 'SetParentControl', '(ubu)',
                              (child, False, settings['daily_time_limit_minutes'])))
                if removed and desktop_session(child, plasma=True) is not None:
                    script(child, RESTORE + '(' + json.dumps(original) + ');')
            finally:
                remaining = desktop_session(child, plasma=True)
                if remaining is not None:
                    if remaining[2:] == ('no', 'yes'):
                        sign_out(account, plasma=True)
                    else:
                        guest.run(['loginctl', 'terminate-session', remaining[0]], timeout=30)
                    wait_for(lambda: desktop_session(child, plasma=True) is None,
                             'plasma-panel:child-not-signed-out')
