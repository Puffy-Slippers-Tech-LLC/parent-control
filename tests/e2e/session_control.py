"""Fixed system session operations over the owned VM's guarded SSH transport.

This module is also sent on stdin to the guest. Customer operations accept
fixture roles; root maintenance logout binds an explicit UID and session.
It never observes or changes private product state.
"""

import json
import grp
import hashlib
import math
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import sys
import time


ACCOUNTS = {'parent': 'onpc-parent-jamie', 'second-parent': 'onpc-parent-casey', 'standard': 'onpc-child-jordan',
            'child': 'onpc-child-riley'}
BINDINGS = {role + '-' + action: (role, action)
            for role in ACCOUNTS
            for action in ('switch-user', 'logout', 'lock', 'return-greeter')}
BINDINGS.update({'child-switch-user': ('child', 'switch-user'),
                 'child-logout': ('child', 'logout'),
                 'child-prepare-greeter': ('child', 'prepare-greeter'),
                 'parent-command-context': ('parent', 'command-context'),
                 'parent-command-refused': ('parent', 'command-refused'),
                 'parent-continuous-activity': ('parent', 'continuous-activity')})
LABELS = {'switch-user': 'Switching to the greeter',
          'prepare-greeter': 'Preparing the fixture greeter entry',
          'logout': 'Logging out the fixture desktop', 'lock': 'Locking the fixture desktop',
          'return-greeter': 'Returning from the locked fixture session to the greeter'}
LABELS.update({'command-context': 'Verifying the administrator package command context',
               'command-refused': 'Checking command refusal outside the fixture desktop',
               'continuous-activity': 'Preparing the Parent desktop for continuous accessibility input'})
# Baseline turns the idle delay off, so GNOME would count forever after a key
# press on the lock screen. This is the shortest GNOME choice that leaves time
# to read the station while GNOME still counts.
IDLE_DELAY_SECONDS = 240
BINDINGS['child-idle-delay'] = ('child', 'idle-delay')
LABELS['idle-delay'] = 'Setting the child’s GNOME idle delay'
BINDINGS['child-enter-locked'] = ('child', 'enter-locked')
LABELS['enter-locked'] = 'Entering the preserved locked child session'
BINDINGS['child-enter-locked-from-parent'] = ('child', 'enter-locked-from-parent')
LABELS['enter-locked-from-parent'] = 'Returning from Parent to the preserved locked child session'
BINDINGS['child-retained-locked'] = ('child', 'retained-locked')
LABELS['retained-locked'] = 'Verifying the same preserved locked child session'
BINDINGS['child-select-classic'] = ('child', 'select-classic')
BINDINGS['child-verify-classic'] = ('child', 'verify-classic')
LABELS['select-classic'] = 'Selecting GNOME Classic for the fixture child'
LABELS['verify-classic'] = 'Verifying the active GNOME Classic desktop'
CLASSIC = ('gnome-classic', 'wayland')
STATION_ROUTING = ['oh-no-parent-control', 'wayland']
STATION_REFUSAL = 'onpc.session-gate outcome=refused reason=station-entry'
BINDINGS['standard-select-station'] = ('standard', 'select-station')
BINDINGS['standard-verify-station-refusal'] = ('standard', 'verify-station-refusal')
LABELS['select-station'] = 'Selecting the request-station session through AccountsService'
LABELS['verify-station-refusal'] = 'Verifying the station refusal and closed login session'
BINDINGS['parent-desktop-identity'] = ('parent', 'desktop-identity')
BINDINGS['second-parent-desktop-identity'] = ('second-parent', 'desktop-identity')
BINDINGS['child-desktop-identity'] = ('child', 'desktop-identity')
BINDINGS['standard-desktop-identity'] = ('standard', 'desktop-identity')
LABELS['desktop-identity'] = 'Verifying the preserved desktop identity'
BINDINGS['parent-plasma-desktop'] = ('parent', 'plasma-desktop')
BINDINGS['child-plasma-desktop'] = ('child', 'plasma-desktop')
BINDINGS['standard-plasma-desktop'] = ('standard', 'plasma-desktop')
BINDINGS['parent-plasma-logout'] = ('parent', 'plasma-logout')
BINDINGS['child-plasma-logout'] = ('child', 'plasma-logout')
BINDINGS['standard-plasma-logout'] = ('standard', 'plasma-logout')
# A parent's ordinary Plasma sign-out can return to the child's lock screen.
BINDINGS['parent-plasma-logout-locked'] = ('parent', 'plasma-logout-locked')
# Signing out while other desktops stay locked still ends at SDDM's greeter.
BINDINGS['parent-plasma-logout-retained'] = ('parent', 'plasma-logout-retained')
BINDINGS['child-plasma-logout-retained'] = ('child', 'plasma-logout-retained')
BINDINGS['standard-plasma-logout-retained'] = ('standard', 'plasma-logout-retained')
BINDINGS['parent-plasma-return-greeter'] = ('parent', 'plasma-return-greeter')
BINDINGS['child-plasma-return-greeter'] = ('child', 'plasma-return-greeter')
BINDINGS['standard-plasma-return-greeter'] = ('standard', 'plasma-return-greeter')
BINDINGS['parent-plasma-retained-desktop'] = ('parent', 'plasma-retained-desktop')
BINDINGS['child-plasma-retained-desktop'] = ('child', 'plasma-retained-desktop')
BINDINGS['standard-plasma-retained-desktop'] = ('standard', 'plasma-retained-desktop')
BINDINGS['parent-plasma-lock'] = ('parent', 'plasma-lock')
BINDINGS['child-plasma-lock'] = ('child', 'plasma-lock')
BINDINGS['standard-plasma-lock'] = ('standard', 'plasma-lock')
BINDINGS['standard-retained-locked'] = ('standard', 'retained-locked')
# The product's own lock of the same active Plasma desktop when its time runs out.
BINDINGS['child-plasma-expiry-lock'] = ('child', 'plasma-expiry-lock')
BINDINGS['standard-plasma-expiry-lock'] = ('standard', 'plasma-expiry-lock')
LABELS['plasma-expiry-lock'] = 'Waiting for the Plasma desktop to lock when its time runs out'
# Plasma's Switch User locks the desktop, then asks SDDM for a fresh greeter.
BINDINGS['parent-plasma-lock'] = ('parent', 'plasma-lock')
BINDINGS['parent-plasma-return-greeter'] = ('parent', 'plasma-return-greeter')
LABELS['plasma-lock'] = 'Locking the Plasma desktop'
LABELS['plasma-desktop'] = 'Reading the active Plasma Wayland session'
LABELS['plasma-retained-desktop'] = 'Reading the same retained Plasma session after the login screen'
# SDDM names the retained session when leaving it. Plasma Login Manager also
# records its identity from fresh sign-in through each entry and switch stage.
RETAINED_PLASMA = '/run/onpc-e2e-retained-plasma-{uid}'
PLASMALOGIN_STAGES = ('plasma-desktop', 'plasma-lock', 'plasma-return-greeter', 'plasma-retained-desktop')
PLASMALOGIN_BINDINGS = {'child-plasmalogin-' + action.removeprefix('plasma-'): ('child', action)
                       for action in PLASMALOGIN_STAGES}
PLASMALOGIN_BINDINGS.update({'parent-plasmalogin-' + action.removeprefix('plasma-'): ('parent', action)
                            for action in PLASMALOGIN_STAGES[:-1]})
BINDINGS.update(PLASMALOGIN_BINDINGS)
# Remove every panel of the child's Plasma desktop through Plasma's scripting
# interface, or read that none came back. Removing just a widget invites repair.
BINDINGS['child-plasma-panels-remove'] = ('child', 'plasma-panels-remove')
BINDINGS['child-plasma-panels-absent'] = ('child', 'plasma-panels-absent')
# Save a Plasma screen layout that differs in both resolution and scale, as
# KWin keeps it for the request station to apply.
BINDINGS['child-plasma-display-layout'] = ('child', 'plasma-display-layout')
LABELS['plasma-display-layout'] = 'Saving a different Plasma screen resolution and scale'
# The child's connected panel holding the clock, its widget IDs in order and
# the countdown's place: once one loaded countdown is there, once none is left
# on any panel, or after moving the countdown to the panel's first place and
# the product's next panel check, observed on the child's bus, has finished.
PLASMA_PANEL_ACTIONS = ('plasma-panel-countdown', 'plasma-panel-plain', 'plasma-countdown-move')
for _action in PLASMA_PANEL_ACTIONS:
    BINDINGS['child-' + _action] = ('child', _action)
LABELS['plasma-panel-countdown'] = 'Reading one countdown in the child’s Plasma panel and its neighbours'
LABELS['plasma-panel-plain'] = 'Reading the child’s Plasma panel without a countdown'
LABELS['plasma-countdown-move'] = ('Moving the countdown to the start of the child’s Plasma panel '
                                   'and reading it after Plasma’s next check')
# Native observations of the child's Plasma desktop, run as the child (see
# PLASMA_WINDOWS_SCRIPT): turn on Qt accessibility for apps started later;
# read the one request window, focused and fullscreen on the panel's output
# in the current activity and desktop; press the panel's countdown again
# while it is open, observing the fresh activation token delivered to it;
# open the countdown menu through the panel API and close it by pressing the
# stock clock, leaving no request window.
PLASMA_WINDOW_ACTIONS = ('plasma-accessibility', 'plasma-request-window', 'plasma-request-again',
                         'plasma-countdown-menu')
for _action in PLASMA_WINDOW_ACTIONS:
    BINDINGS['child-' + _action] = ('child', _action)
# The administrator's launcher is public from the parent's next sign-in.
BINDINGS['parent-plasma-accessibility'] = ('parent', 'plasma-accessibility')
LABELS['plasma-accessibility'] = 'Turning on Qt accessibility for the next Plasma sign-in'
LABELS['plasma-request-window'] = 'Reading the request window in KWin: one, focused and fullscreen'
LABELS['plasma-request-again'] = 'Pressing the panel countdown again while the request window is open'
LABELS['plasma-countdown-menu'] = 'Opening the countdown menu and closing it from the panel clock'
# Every external name below is stock Plasma 6 (KWin scripting, plasmashell's
# accessibility tree and the English Digital Clock); the product publishes
# `child-request-button` as its Qt object name.
PLASMA_WINDOWS_SCRIPT = r'''
import hashlib, json, os, queue, re, subprocess, sys, threading, time
import gi
gi.require_version('Atspi', '2.0')
from gi.repository import Atspi, Gio, GLib

REQUEST = 'com.puffyslippers.OhNoParentControl.ChildRequest'
OBSERVER = 'com.puffyslippers.OhNoParentControl.Test.Windows'
PATH = '/com/puffyslippers/OhNoParentControl/Test/Windows'
# A layer-shell surface in the "notification" scope is a notification window;
# stackingOrder grows towards the top.
JS = """
%s
const report = workspace.windowList().map(w => ({cls: w.resourceClass, pid: w.pid, id: String(w.internalId),
  active: w === workspace.activeWindow, fullscreen: w.fullScreen, output: w.output ? w.output.name : null,
  normal: w.normalWindow, dock: w.dock, popup: w.popupWindow, transient: w.transient,
  minimized: w.minimized, activities: w.activities, desktops: (w.desktops || []).map(d => d.id),
  notification: w.notification || w.criticalNotification, stacking: w.stackingOrder}));
callDBus('%s', '%s', '%s', 'Report', JSON.stringify({windows: report, activity: workspace.currentActivity,
  desktop: workspace.currentDesktop ? workspace.currentDesktop.id : null,
  output: workspace.activeScreen ? workspace.activeScreen.name : null}));
"""
action, deadline = sys.argv[1], time.monotonic() + int(sys.argv[2])
# plasma-leave-fullscreen: the one window, by KWin's internal ID, leaves fullscreen first.
LEAVE = ("workspace.windowList().filter(w => String(w.internalId) === %s).forEach(w => { w.fullScreen = false; });"
         % json.dumps(sys.argv[3]) if action == 'plasma-leave-fullscreen' else '')
JS = JS % (LEAVE, OBSERVER, PATH, OBSERVER)
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
loop = GLib.MainLoop()
reports = []


class Refused(Exception):
    pass


def require(value, code):
    if not value:
        raise Refused(code)


def call(name, path, interface, method, arguments, signature):
    return bus.call_sync(name, path, interface, method, arguments, GLib.VariantType.new(signature),
                         Gio.DBusCallFlags.NONE, 10000, None).unpack()


def owner(name):
    return call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'GetNameOwner',
                GLib.Variant('(s)', (name,)), '(s)')[0]


def wait(read, code):
    while (value := read()) is None:
        require(time.monotonic() < deadline, code)
        time.sleep(.5)
    return value


def kwin():
    """One windowList snapshot, reported by a one-off KWin script to this process only."""
    reports.clear()
    name = 'onpc-windows-%d' % os.getpid()
    script = os.path.join(os.environ['XDG_RUNTIME_DIR'], name + '.js')
    with open(script, 'w') as handle:
        handle.write(JS)
    try:
        number = call('org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting', 'loadScript',
                      GLib.Variant('(ss)', (script, name)), '(i)')[0]
        require(number >= 0, 'plasma-windows-script')
        call('org.kde.KWin', '/Scripting/Script%d' % number, 'org.kde.kwin.Script', 'run', None, '()')
        timer = GLib.timeout_add(max(1, int((deadline - time.monotonic()) * 1000)), loop.quit)
        loop.run()
        if reports:
            GLib.source_remove(timer)
    finally:
        call('org.kde.KWin', '/Scripting', 'org.kde.kwin.Scripting', 'unloadScript',
             GLib.Variant('(s)', (name,)), '(b)')
        os.unlink(script)
    require(reports, 'plasma-windows-timeout')
    return json.loads(reports[0])


def reported(connection, sender, path, interface, method, parameters, invocation):
    # Only KWin's own connection may report.
    if sender == owner('org.kde.KWin'):
        reports.append(parameters.unpack()[0])
        loop.quit()
    invocation.return_value(None)


def started(pid):
    return open('/proc/%d/stat' % pid).read().rsplit(') ', 1)[1].split()[19]


def requests(state):
    return [window for window in state['windows'] if window['cls'] == REQUEST
            and window['normal'] and not window['transient']]


def bound(state):
    """The one request window, focused and fullscreen on the panel's output in this activity and desktop."""
    windows = requests(state)
    require(len(windows) <= 1, 'plasma-request-windows')
    panels = {window['output'] for window in state['windows'] if window['dock'] and window['cls'] == 'plasmashell'}
    require(len(panels) == 1, 'plasma-panel-output')
    if not windows:
        return None
    window = windows[0]
    if not (window['active'] and window['fullscreen'] and not window['minimized']):
        return None
    require(window['output'] == state['output'] == next(iter(panels))
            and window['activities'] == [state['activity']] and window['desktops'] == [state['desktop']],
            'plasma-request-binding')
    identity = [open('/proc/sys/kernel/random/boot_id').read(), os.getuid(), window['id'],
                window['pid'], started(window['pid'])]
    return {'window': hashlib.sha256(json.dumps(identity).encode()).hexdigest(), 'output': window['output'],
            'focused': True, 'fullscreen': True, 'activity_bound': True}


def shell_panel():
    """plasmashell's panel windows on this account's accessibility bus."""
    desktop = Atspi.get_desktop(0)
    shells = []
    for index in range(desktop.get_child_count()):
        application = desktop.get_child_at_index(index)
        if application is None or application.get_name() != 'plasmashell':
            continue
        pid = application.get_process_id()
        status = open('/proc/%d/status' % pid).read()
        if re.search(r'^Uid:\s+%d\s' % os.getuid(), status, re.M) and open('/proc/%d/comm' % pid).read() == 'plasmashell\n':
            shells.append(application)
    require(len(shells) == 1, 'plasma-shell-accessibility')
    return [child for index in range(shells[0].get_child_count())
            if (child := shells[0].get_child_at_index(index)) is not None
            and child.get_accessible_id() == 'QApplication.PanelView']


def find(match):
    found = []

    def walk(node, depth):
        for index in range(node.get_child_count() if depth < 32 else 0):
            child = node.get_child_at_index(index)
            if child is not None:
                if match(child):
                    found.append(child)
                walk(child, depth + 1)
    for panel in shell_panel():
        walk(panel, 0)
    require(len(found) == 1, 'plasma-panel-control')
    states = found[0].get_state_set()
    require(all(states.contains(getattr(Atspi.StateType, name)) for name in ('SHOWING', 'ENABLED', 'SENSITIVE')),
            'plasma-panel-control-state')
    return found[0]


def press(node):
    action = node.get_action_iface()
    require(action is not None, 'plasma-panel-action')
    names = [Atspi.Action.get_action_name(action, index) for index in range(Atspi.Action.get_n_actions(action))]
    if 'Press' not in names:
        print('plasma-panel-actions:', json.dumps(names), file=sys.stderr, flush=True)
    # Qt can list a control's press twice, as its own action and as its
    # role's; both perform the same one press.
    require('Press' in names and Atspi.Action.do_action(action, names.index('Press')), 'plasma-panel-press')


def countdown():
    return find(lambda node: (node.get_accessible_id() or '').endswith('.child-request-button'))


def clock():
    return find(lambda node: node.get_accessible_id() == 'QApplication.PanelView.expandApplet'
                and node.get_name() == 'Digital Clock')


def activation():
    """Press the countdown once and read the one activation it delivers to the open window."""
    before = wait(lambda: bound(kwin()), 'plasma-request-window')
    button = countdown()
    monitor = subprocess.Popen(['/usr/bin/dbus-monitor', '--session',
                                "type='method_call',interface='org.gtk.Application'"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line.rstrip('\n')) for line in monitor.stdout], daemon=True).start()
    header = re.compile(r'method call time=\S+ sender=\S+ -> destination=(\S+) serial=\d+ path=\S+; '
                        r'interface=org\.gtk\.Application; member=(\w+)$')

    def line():
        remaining = deadline - time.monotonic()
        require(remaining > 0 and monitor.poll() is None, 'plasma-activation-timeout')
        try:
            return lines.get(timeout=min(remaining, 1))
        except queue.Empty:
            return None
    try:
        # dbus-monitor loses its own name once it is monitoring.
        while (text := line()) is None or 'member=NameLost' not in text:
            pass
        destinations = {REQUEST, owner(REQUEST)}
        press(button)
        calls, current, token = [], None, None
        settled = None
        while settled is None:
            text = line()
            if text is not None:
                match = header.match(text)
                if match:
                    current = match.groups() if match[1] in destinations else None
                    if current:
                        calls.append(current)
                    token = None
                elif current and text.strip() == 'string "activation-token"':
                    token = ''
                elif current and token == '' and (value := re.search(r'variant\s+string "([^"]+)"', text)):
                    current = (*current, hashlib.sha256(value[1].encode()).hexdigest())
                    calls[-1] = current
                    token = None
            if any(len(item) == 3 for item in calls):
                settled = bound(kwin())
        require(len(calls) == 1 and calls[0][1] == 'CommandLine' and len(calls[0]) == 3, 'plasma-activation-count')
        require(settled == before and owner(REQUEST) in destinations, 'plasma-request-replaced')
        return {**settled, 'token_sha256': calls[0][2], 'activations': 1}
    finally:
        monitor.kill()
        monitor.wait()


def menu():
    """Open the countdown menu, then close it by pressing the clock, never opening a request."""
    def shell_windows(state, popup):
        return [window['id'] for window in state['windows'] if window['cls'] in ('plasmashell', 'org.kde.plasmashell')
                and not window['dock'] and window['popup'] is popup and (popup or window['cls'] == 'org.kde.plasmashell')]
    before = kwin()
    require(not requests(before) and not shell_windows(before, True) and not shell_windows(before, False),
            'plasma-menu-start')
    call('com.puffyslippers.OhNoParentControl.ChildUI', '/com/puffyslippers/OhNoParentControl/ApplicationUI',
         'com.puffyslippers.OhNoParentControl.ApplicationUI1', 'Call',
         GLib.Variant('(ssss)', ('child-screen-time-indicator', 'child-countdown-menu', 'activate', '{}')), '(s)')
    wait(lambda: True if len(shell_windows(kwin(), True)) == 1 else None, 'plasma-menu-shown')
    target = clock()
    press(target)

    def dismissed():
        state = kwin()
        require(not requests(state), 'plasma-menu-request')
        return True if not shell_windows(state, True) and len(shell_windows(state, False)) == 1 else None
    wait(dismissed, 'plasma-menu-dismissed')
    press(target)

    def closed():
        state = kwin()
        require(not requests(state) and not shell_windows(state, True), 'plasma-menu-request')
        return True if not shell_windows(state, False) else None
    wait(closed, 'plasma-calendar-closed')
    return {'menu_shown': True, 'dismissed': True, 'request_closed': True}


def accessibility():
    status = ('org.a11y.Bus', '/org/a11y/bus', 'org.freedesktop.DBus.Properties')
    call(*status, 'Set', GLib.Variant('(ssv)', ('org.a11y.Status', 'IsEnabled', GLib.Variant('b', True))), '()')
    require(call(*status, 'Get', GLib.Variant('(ss)', ('org.a11y.Status', 'IsEnabled')), '(v)')[0] is True,
            'plasma-accessibility')
    return {'accessibility': True}


try:
    if action == 'plasma-accessibility':
        result = accessibility()
    else:
        info = Gio.DBusNodeInfo.new_for_xml("<node><interface name='%s'><method name='Report'>"
                                            "<arg type='s' direction='in'/></method></interface></node>" % OBSERVER)
        bus.register_object(PATH, info.interfaces[0], reported, None, None)
        require(call('org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus', 'RequestName',
                     GLib.Variant('(su)', (OBSERVER, 4)), '(u)')[0] == 1, 'plasma-windows-observer')
        Atspi.init()
        result = {'plasma-request-window': lambda: wait(lambda: bound(kwin()), 'plasma-request-window'),
                  'plasma-request-again': activation, 'plasma-countdown-menu': menu,
                  # Raw KWin state for the reminder observer in accessible_ui.
                  'plasma-windows-state': kwin, 'plasma-leave-fullscreen': kwin}[action]()
except Refused as error:
    result = {'refused': str(error)}
print(json.dumps(result))
'''
PLASMA_COUNTDOWN = 'com.puffyslippers.ohnoParentControl'
PLASMA_CLOCK = 'org.kde.plasma.digitalclock'
PLASMA_LAYOUT_SCRIPT = ('print(JSON.stringify(panels().map(function (panel) { return {id: panel.id, '
                        'screen: panel.screen, widgets: panel.widgets().map(function (widget) { '
                        'return [widget.index, widget.id, widget.type, !!widget.version]; })}; })))')
PLASMA_MOVE_SCRIPT = (f"panels().forEach(function (panel) {{ panel.widgets('{PLASMA_COUNTDOWN}')"
                      ".forEach(function (widget) { widget.index = 0; }); })")
LABELS['plasma-panels-remove'] = 'Removing the child’s Plasma panels'
LABELS['plasma-panels-absent'] = 'Reading that the child’s Plasma panels stay removed'
LABELS['plasma-logout'] = 'Signing out of the Plasma desktop'
LABELS['plasma-logout-locked'] = 'Signing out of Plasma to the child’s locked desktop'
LABELS['plasma-logout-retained'] = 'Signing out of Plasma to the login screen while other desktops stay'
LABELS['plasma-return-greeter'] = 'Returning from the locked Plasma desktop to the login screen'
PLASMA_DESKTOP = {'Service': 'sddm', 'Type': 'wayland', 'Desktop': 'KDE'}
for _action in ('overview-open', 'overview-close'):
    BINDINGS['standard-' + _action] = ('standard', _action)
LABELS['overview-open'] = 'Showing the desktop panel above fullscreen work'
LABELS['overview-close'] = 'Returning to the fullscreen work'
for _role in ACCOUNTS:
    for _mode in ('fresh', 'retained', 'same', 'lock', 'refusals'):
        BINDINGS[_role + '-entry-' + _mode] = (_role, 'entry-' + _mode)
        LABELS['entry-' + _mode] = 'Verifying the declared desktop entry ' + _mode
LOGOUT_COMMAND = ['/usr/bin/gnome-session-quit', '--logout', '--no-prompt']
TRANSITION_WAIT_SECONDS = 180
TRANSITION_ACTIONS = frozenset(('switch-user', 'lock', 'return-greeter', 'prepare-greeter',
                               'plasma-desktop', 'plasma-logout', 'plasma-logout-locked',
                               'plasma-logout-retained', 'plasma-return-greeter', 'plasma-expiry-lock',
                               'plasma-retained-desktop', 'plasma-lock',
                               'plasma-panels-remove', 'plasma-panels-absent', 'plasma-display-layout',
                               *PLASMA_PANEL_ACTIONS, *PLASMA_WINDOW_ACTIONS, 'enter-locked', 'enter-locked-from-parent',
                               'overview-open', 'overview-close', 'desktop-identity'))
# GNOME can wait over a minute for a session client to finish. Leave room for
# that shutdown and a slow guest; this polls the result without repeating input.
LOGOUT_WAIT_SECONDS = 240
GDM_DENIAL_OPERATION = 'gdm-child-time-denied'
GDM_TIME_CHECK = 'oh-no-parent-control-session-limit-check'
GDM_TIME_DENIAL = ('onpc.session-limit authentication outcome=denied-no-time service=gdm-password '
                   'target=[Child user]')


class SessionError(RuntimeError):
    pass


class ObservationTimeout(SessionError):
    pass


def require(value, code):
    if not value:
        raise SessionError('session:' + code)


def call(argv, *, deadline=None, timeout=15, **options):
    if deadline is not None:
        timeout = deadline - time.monotonic()
        if timeout <= 0:
            raise ObservationTimeout('session:observation-timeout')
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, check=True, timeout=timeout, **options)
    except subprocess.TimeoutExpired:
        if deadline is not None:
            raise ObservationTimeout('session:observation-timeout') from None
        raise
    if deadline is not None and time.monotonic() >= deadline:
        raise ObservationTimeout('session:observation-timeout')
    return result.stdout


def package_format():
    release = dict(line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines()
                   if '=' in line)
    values = {key: value.strip('"') for key, value in release.items()}
    if values.get('ID') == 'ubuntu':
        return 'deb'
    require(values.get('ID') == 'fedora', 'package-platform')
    return 'rpm'


def administrator_group():
    return 'wheel' if package_format() == 'rpm' else 'sudo'


def package_path(binding='current'):
    require(binding in ('current', 'previous'), 'package-binding')
    return Path('/var/lib/onpc-e2e-assets/' + ('previous/' if binding == 'previous' else '')
                + 'package.' + package_format())


def installed_package_version(name):
    """Bound public package metadata, with distro package-name translation."""
    require(name in ('oh-no-parent-control', 'gdm3', 'gnome-shell', 'mate-polkit',
                     'nautilus', 'libgtk-4-1', 'gnome-text-editor', 'gcr', 'polkit-kde-agent-1'), 'package-name')
    if package_format() == 'rpm':
        name = {'gdm3': 'gdm', 'libgtk-4-1': 'gtk4', 'gcr': 'gcr3', 'polkit-kde-agent-1': 'polkit-kde'}.get(name, name)
        argv = ['/usr/bin/rpm', '-q', '--queryformat', '%{EPOCHNUM}:%{VERSION}-%{RELEASE}', name]
    else:
        argv = ['/usr/bin/dpkg-query', '--show', '--showformat=${Version}', name]
    version = subprocess.check_output(argv, text=True, timeout=5).strip()
    require(re.fullmatch(r'[A-Za-z0-9_.+:@()/-]{1,128}', version), 'package-version')
    return version


def session_ids(*, deadline=None):
    options = {} if deadline is None else {'deadline': deadline}
    rows = call(['/usr/bin/loginctl', 'list-sessions', '--no-legend', '--no-pager'],
                **options).splitlines()
    require(len(rows) <= 32, 'session-bound')
    identities = []
    for row in rows:
        fields = row.split()
        require(len(fields) >= 2 and re.fullmatch(r'[a-zA-Z0-9]+', fields[0]), 'session-row')
        identity = fields[0]
        require(identity not in identities, 'duplicate-session')
        identities.append(identity)
    return identities


def session_scan(*, deadline=None, desktop_metadata=False, session_origin=False):
    """Collect properties sequentially; this alone is not a stable snapshot."""
    options = {} if deadline is None else {'deadline': deadline}
    properties = ('User', 'Active', 'Remote', 'Class', 'Type', 'Seat', 'LockedHint', 'State')
    if desktop_metadata:
        properties += ('Service', 'Desktop')
    if session_origin:
        properties += ('Leader', 'TimestampMonotonic')
    result = {}
    for identity in session_ids(**options):
        try:
            raw = call(['/usr/bin/loginctl', 'show-session', identity, '--no-pager',
                        *('--property=' + name for name in properties)],
                       **options)
        except subprocess.CalledProcessError:
            # Logout can remove a session between list and show. Confirm that
            # disappearance through a fresh read; never repeat the action.
            require(identity not in session_ids(**options), 'session-read')
            continue
        pairs = [line.split('=', 1) for line in raw.splitlines()]
        require(all(len(pair) == 2 for pair in pairs), 'session-properties')
        props = dict(pairs)
        require(len(props) == len(pairs) and props.keys() == set(properties),
            'session-properties')
        # Opening/closing take precedence over foreground status in logind;
        # neither lifecycle state determines the independent Active property.
        require(props['State'] in ('opening', 'online', 'active', 'closing')
                and props['Active'] in ('yes', 'no')
                and (props['State'] in ('opening', 'closing')
                     or props['Active'] == ('yes' if props['State'] == 'active' else 'no')),
                'session-state')
        result[identity] = props
    return result


def sessions(*, diagnostic=None, deadline=None, desktop_metadata=False, session_origin=False):
    """Require convergent readback before interpreting session relationships.

    A seat switch can happen between show-session calls: the old desktop can
    be read active before the switch and the greeter active afterward. Never
    treat that torn scan as evidence of two simultaneously active sessions.
    Compare complete scans, including ownership and lock state, rather than
    filtering away an unexpected session. Stable ambiguity still reaches the
    caller's refusal checks. Only observations repeat, never session input.
    An optional monotonic deadline bounds every command in the scan batch.
    """
    options = {} if deadline is None else {'deadline': deadline}
    if desktop_metadata:
        options['desktop_metadata'] = True
    if session_origin:
        options['session_origin'] = True
    previous = session_scan(**options)
    scans = [previous]
    for _ in range(3):
        current = session_scan(**options)
        scans.append(current)
        if current == previous:
            if callable(diagnostic):
                diagnostic(scans)
            # The failing switch is intermittent. Retain its convergent reads
            # too, so a passing diagnostic can show session churn and which
            # side of the single submission observed it. No extra reads.
            elif diagnostic is not None:
                print('session-switch-observation: ' + json.dumps(
                    {'phase': diagnostic, 'scans': scans}, sort_keys=True), file=sys.stderr)
            # logind's closing state means logged out with leftover processes.
            # A GDM worker can retain that record after the desktop has exited.
            # Compare complete scans first; only logged-in sessions can be an
            # input source, retained desktop or fresh-entry obstruction.
            return {identity: props for identity, props in current.items()
                    if props['State'] != 'closing'}
        previous = current
    # Private engineering evidence. Keep the existing four-scan bound and
    # refusal; never resubmit input or accept a torn scan.
    # These are public logind IDs/properties, without names or credentials.
    if callable(diagnostic):
        diagnostic(scans)
    print('session-unstable-observation: ' + json.dumps(
        {'phase': 'logout-diagnostic' if callable(diagnostic) else diagnostic,
         'scans': scans}, sort_keys=True), file=sys.stderr)
    raise SessionError('session:unstable-observation')


def plasma_session_fields(provider):
    fields = {'desktop_metadata': True}
    if provider == 'plasmalogin':
        fields['session_origin'] = True
    return fields


def plasma_sessions(deadline, *, provider='sddm'):
    """One convergent Plasma read, or None while a seat hand-over still churns."""
    try:
        return sessions(deadline=deadline, **plasma_session_fields(provider))
    except SessionError as error:
        if str(error) != 'session:unstable-observation':
            raise
        return None


def local_graphical(props):
    return (props['Remote'] == 'no' and props['Seat'] == 'seat0'
            and props['Type'] in ('wayland', 'x11'))


def source_identity(current, uid):
    """Validate the foreground desktop before consulting its owned user bus."""
    active = [(identity, props) for identity, props in current.items()
              if local_graphical(props) and props['Active'] == 'yes']
    require(len(active) == 1, 'active-session')
    identity, props = active[0]
    require(props.get('State') != 'opening', 'source-opening')
    require(props['User'] == str(uid) and props['Class'] in ('user', 'user-early'), 'source-owner')
    owned = [key for key, item in current.items() if local_graphical(item)
             and item['User'] == str(uid) and item['Class'] in ('user', 'user-early')]
    require(owned == [identity], 'ambiguous-source')
    return identity


def active_graphical(current):
    active = [(identity, props) for identity, props in current.items()
              if local_graphical(props) and props['Active'] == 'yes']
    require(len(active) <= 1, 'active-session')
    return active[0] if active and active[0][1]['State'] != 'opening' else None


def plasma_greeter(current, provider):
    require(provider in ('sddm', 'plasmalogin'), 'plasma-provider')
    active = active_graphical(current)
    if active is None or active[1]['Class'] != 'greeter':
        return None
    identity, props = active
    require(props['Service'] == provider + '-greeter', provider + '-greeter-owner')
    account = pwd.getpwnam(provider)
    require(props['User'] == str(account.pw_uid) and account.pw_uid > 0, provider + '-greeter-owner')
    require(provider == 'sddm' or props['Type'] == 'wayland', 'plasmalogin-greeter-type')
    return identity, account.pw_uid


def sddm_greeter(current):
    return plasma_greeter(current, 'sddm')


def plasmalogin_session_digest(identity, props):
    leader, started = props['Leader'], props['TimestampMonotonic']
    require(re.fullmatch('[1-9][0-9]*', leader) and re.fullmatch('[1-9][0-9]*', started),
            'plasmalogin-session-origin')
    try:
        helper = os.readlink('/proc/' + leader + '/exe')
    except OSError:
        raise SessionError('session:plasmalogin-session-helper') from None
    require(helper == '/usr/libexec/plasmalogin-helper', 'plasmalogin-session-helper')
    fields = ('User', 'Class', 'Remote', 'Seat', 'Type', 'Desktop', 'Service', 'Leader', 'TimestampMonotonic')
    return hashlib.sha256(json.dumps([identity, helper, *[props[key] for key in fields]]).encode()).hexdigest()


def plasma_source(current, uid, *, provider=None):
    """`uid`'s active Plasma desktop under `provider`, by default the live login manager; readable by that account."""
    identity = source_identity(current, uid)
    require({**PLASMA_DESKTOP, 'Service': provider or plasma_provider()}.items() <= current[identity].items(),
            'plasma-session')
    return identity


def plasma_metadata(current, uid, *, provider='sddm'):
    identity = plasma_source(current, uid, provider=provider)
    metadata = {**PLASMA_DESKTOP, 'Service': provider}
    if provider == 'plasmalogin':
        metadata['session_sha256'] = plasmalogin_session_digest(identity, current[identity])
    return identity, metadata


def locked_front(current, active, deadline, uid=None, *, provider='sddm'):
    """Whether the active user session is a retained Plasma desktop, `uid`'s if given, still locked."""
    if active is None or active[1]['Class'] != 'user' or uid is not None and active[1]['User'] != str(uid):
        return False
    uid = int(active[1]['User'])
    identity, _metadata = plasma_metadata(current, uid, provider=provider)
    require(active[0] == identity, 'plasma-destination-changed')
    return session_locked(identity, uid, deadline=deadline)


def plasma_provider():
    """The live Plasma login manager: Plasma Login Manager on Fedora KDE, SDDM on Kubuntu."""
    unit = call(['/usr/bin/systemctl', 'show', '--property=Id', '--value', 'display-manager.service']).strip()
    require(unit in ('sddm.service', 'plasmalogin.service'), 'plasma-provider')
    return unit.removesuffix('.service')


def switch_to_greeter(deadline, *, provider='sddm'):
    """Ask the display manager's only seat to show its greeter once."""
    display = 'org.freedesktop.DisplayManager'
    seats = json.loads(call(['/usr/bin/busctl', '--system', '--json=short', 'get-property',
                             display, '/org/freedesktop/DisplayManager', display, 'Seats'], deadline=deadline))
    require(seats.get('type') == 'ao' and len(seats['data']) == 1, provider + '-seat')
    call(['/usr/bin/busctl', '--system', 'call', display, seats['data'][0],
          display + '.Seat', 'SwitchToGreeter'], deadline=deadline)


def plasma_entry(account, *, logout=None, retained=None, provider='sddm'):
    """Read the active Plasma desktop, or sign out to `logout`: 'greeter' or the child's 'locked' desktop.

    'retained' also signs out to the greeter while other desktops stay locked:
    SDDM may first bring one of them forward, so its greeter is asked for once.
    """
    require(logout in (None, 'greeter', 'locked', 'retained'), 'plasma-destination')
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    uid = account.pw_uid
    observed = retained if provider == 'sddm' else None
    switched = False
    if logout:
        before = sessions(deadline=deadline, **plasma_session_fields(provider))
        source, _metadata = plasma_metadata(before, uid, provider=provider)
        require(before[source]['LockedHint'] == 'no', 'plasma-session')
        as_user = dict(env=environment(account), user=uid, group=account.pw_gid,
                       extra_groups=os.getgrouplist(account.pw_name, account.pw_gid))
        request = ['/usr/bin/busctl', '--user', 'call', 'org.kde.Shutdown', '/Shutdown',
                   'org.kde.Shutdown', 'logout']

        def desktop_state():
            """The graphical session target's state and whether Plasma's logout helper runs."""
            try:
                target = call(['/usr/bin/systemctl', '--user', 'show', '-P', 'ActiveState',
                               'graphical-session.target'], deadline=deadline, **as_user).strip()
                helper = call(['/usr/bin/busctl', '--user', 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                               'org.freedesktop.DBus', 'NameHasOwner', 's', 'org.kde.Shutdown'],
                              deadline=deadline, **as_user).strip() == 'b true'
            except subprocess.CalledProcessError:
                return 'gone', True  # The user's manager or bus is already stopping.
            return target, helper

        # A logout requested while Plasma's startup splash still runs can hang.
        while call(['/usr/bin/systemctl', '--user', 'show', '-P', 'ActiveState', 'plasma-ksplash.service'],
                   deadline=deadline, **as_user).strip() == 'activating':
            time.sleep(.2)
        call(request, deadline=deadline, **as_user)
        requested = time.monotonic()
        state = None
    reason = ''
    try:
        while time.monotonic() < deadline:
            current = plasma_sessions(deadline, provider=provider)
            if current is None:
                reason = ':unstable'
            elif logout:
                active = active_graphical(current)
                if source not in current and logout in ('greeter', 'retained') and plasma_greeter(current, provider):
                    return {'destination': 'greeter'}
                if source not in current and logout == 'locked' and locked_front(
                        current, active, deadline, pwd.getpwnam(ACCOUNTS['child']).pw_uid, provider=provider):
                    return {'destination': 'locked'}
                if (source not in current and logout == 'retained' and not switched
                        and locked_front(current, active, deadline, provider=provider)):
                    switch_to_greeter(deadline, provider=provider)
                    switched = True
                if (source in current and current[source]['State'] == 'active'
                        and time.monotonic() - requested >= 1):
                    # Plasma's logout helper keeps its bus name until the session
                    # ends, but quits early when Plasma cancels the logout, as a
                    # just-started desktop can. A repeat during a running logout
                    # can cancel it, so ask again only once the helper has quit.
                    state = desktop_state()
                    if state == ('active', False):
                        call(request, deadline=deadline, **as_user)
                        requested = time.monotonic()
                # Closed reasons only: the departing session's state or the active class.
                reason = (':source-' + current[source]['State'] if source in current else
                          ':active-' + (active[1]['Class'] if active is not None else 'none'))
                if source in current and state is not None:
                    reason += f':target-{state[0]}:helper-{"yes" if state[1] else "no"}'
            else:
                active = active_graphical(current)
                if active is not None and active[1]['Class'] != 'greeter':
                    identity, metadata = plasma_metadata(current, uid, provider=provider)
                    require(observed in (None, identity)
                            and retained in (None, metadata.get('session_sha256', identity)),
                            'plasma-destination-changed')
                    observed = identity
                    # The login manager can return the seat before KWin publishes the unlock.
                    if current[identity]['LockedHint'] == 'no':
                        if provider == 'sddm' or not screen_saver_active(uid, deadline=deadline, plasma=True):
                            return metadata
                reason = (':locked' if observed is not None and observed in current else
                          ':active-' + (active[1]['Class'] if active is not None else 'none'))
            time.sleep(min(.2, max(0, deadline - time.monotonic())))
    except ObservationTimeout:
        pass  # A read crossed the deadline; report the last state seen.
    raise SessionError('session:plasma-destination-timeout' + reason)


def plasma_lock(uid, *, provider='sddm', expected=None):
    """Lock the unlocked Plasma desktop once, as its Lock shortcut does."""
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    fields = plasma_session_fields(provider)
    before = sessions(deadline=deadline, **fields)
    source, metadata = plasma_metadata(before, uid, provider=provider)
    require(before[source]['LockedHint'] == 'no' and before[source]['Active'] == 'yes', 'plasma-session')
    require(expected in (None, metadata.get('session_sha256')), 'plasma-source-changed')
    # A fresh desktop publishes its locker after logind admits the session.
    # Wait for that locker, then make the shortcut's single session-bus request.
    require(not screen_saver_active(uid, plasma=True), 'plasma-session')
    if expected is not None:
        before = sessions(deadline=deadline, **fields)
        require(plasma_metadata(before, uid, provider=provider) == (source, metadata)
                and before[source]['LockedHint'] == 'no', 'plasma-source-changed')
    account = pwd.getpwuid(uid)
    session_bus_call('org.freedesktop.ScreenSaver', '/ScreenSaver', 'org.freedesktop.ScreenSaver.Lock',
                     deadline=deadline, env=environment(account), user=uid, group=account.pw_gid,
                     extra_groups=os.getgrouplist(account.pw_name, account.pw_gid))
    while time.monotonic() < deadline:
        current = sessions(deadline=deadline, **fields)
        require(source_identity(current, uid) == source, 'plasma-source-changed')
        if expected is not None:
            require(plasmalogin_session_digest(source, current[source]) == expected, 'plasma-source-changed')
        if current[source]['LockedHint'] == 'yes':
            return {'locked': True}
        time.sleep(.2)
    raise SessionError('session:plasma-lock-timeout')


def plasma_expiry_lock(uid):
    """Wait, without input, until the same active Plasma desktop is natively locked; it stays signed in.

    Guest-monotonic times let a caller date the lock against a deadline:
    `armed_ns` starts the first read that found the desktop unlocked (null if
    none did), and `lock_read_bounds` run from the start of the last such read,
    or of the first read, to the end of the first read that found it locked.
    """
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    source = plasma_source(sessions(deadline=deadline, desktop_metadata=True), uid)
    armed = unlocked = None
    while True:
        started = time.monotonic_ns()
        current = sessions(deadline=deadline, desktop_metadata=True)
        require(source_identity(current, uid) == source and current[source]['Active'] == 'yes',
                'plasma-source-changed')
        if session_locked(source, uid, deadline=deadline):
            break
        armed = started if armed is None else armed
        unlocked = started
        require(time.monotonic() < deadline, 'plasma-expiry-lock-timeout')
        time.sleep(.5)
    ended = time.monotonic_ns()
    identity = [source, *[current[source][key] for key in ('User', 'Remote', 'Class', 'Type', 'Seat')]]
    return {'session_sha256': hashlib.sha256(json.dumps(identity).encode()).hexdigest(), 'locked': True,
            'armed_ns': armed, 'lock_read_bounds': [started if unlocked is None else unlocked, ended]}


def plasma_return_greeter(uid, *, provider='sddm', expected=None):
    """Ask the login manager to show its greeter once, leaving the desktop locked."""
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    fields = plasma_session_fields(provider)
    before = sessions(deadline=deadline, **fields)
    source = source_identity(before, uid)
    fixture = {**PLASMA_DESKTOP, 'Service': provider, 'User': str(uid), 'Seat': 'seat0', 'Remote': 'no'}
    # KWin may establish the lock before its asynchronous logind hint arrives.
    # Wait for the hint while the original fixture still owns the seat.
    hint_deadline = min(deadline, time.monotonic() + 15)
    while True:
        require(source_identity(before, uid) == source and fixture.items() <= before[source].items(),
                'plasma-locked-source')
        if expected is not None:
            require(plasmalogin_session_digest(source, before[source]) == expected, 'plasma-source-changed')
        if before[source]['LockedHint'] == 'yes':
            break
        require(time.monotonic() < hint_deadline, 'plasma-lock-hint-timeout')
        time.sleep(min(.2, max(0, hint_deadline - time.monotonic())))
        before = sessions(deadline=hint_deadline, **fields)
    locked = {**fixture, 'LockedHint': 'yes'}
    switch_to_greeter(deadline, provider=provider)
    while time.monotonic() < deadline:
        current = plasma_sessions(deadline, provider=provider)
        if current is not None:
            require(locked.items() <= current.get(source, {}).items(), 'plasma-source-changed')
            if expected is not None:
                require(plasmalogin_session_digest(source, current[source]) == expected, 'plasma-source-changed')
            if plasma_greeter(current, provider) and current[source]['State'] == 'online':
                identity = source
                if provider == 'plasmalogin':
                    retained, _target = locked_entry_source(current, uid, deadline=deadline)
                    require(retained == source, 'plasma-source-changed')
                    identity = plasmalogin_session_digest(source, current[source])
                Path(RETAINED_PLASMA.format(uid=uid)).write_text(identity)
                return {'source_retained': True, 'destination': 'greeter'}
        time.sleep(.2)
    raise SessionError('session:plasma-greeter-timeout')


def plasmalogin_stage(account, action):
    """Carry the fresh Plasma Login Manager identity through lock and switch."""
    provider = 'plasmalogin'
    uid = account.pw_uid
    marker = Path(RETAINED_PLASMA.format(uid=uid))
    if action == 'plasma-desktop':
        result = plasma_entry(account, provider=provider)
        try:
            with marker.open('x') as record:
                record.write(action + ' ' + result['session_sha256'])
        except FileExistsError:
            raise SessionError('session:plasma-retained-order') from None
        return result

    require(marker.is_file(), 'plasma-retained-order')
    prior = PLASMALOGIN_STAGES[PLASMALOGIN_STAGES.index(action) - 1]
    receipt = re.fullmatch(prior + ' ([0-9a-f]{64})', marker.read_text())
    require(receipt is not None, 'plasma-retained-order')
    expected = receipt[1]
    if action == 'plasma-lock':
        result = plasma_lock(uid, provider=provider, expected=expected)
    elif action == 'plasma-return-greeter':
        result = plasma_return_greeter(uid, provider=provider, expected=expected)
    else:
        result = plasma_entry(account, provider=provider, retained=expected)
        marker.unlink()
        return {**result, 'retained': True}
    if action == 'plasma-return-greeter' and account.pw_name == ACCOUNTS['parent']:
        marker.unlink()  # The administrator's composition ends at the greeter.
    else:
        marker.write_text(action + ' ' + expected)
    return {**result, 'session_sha256': expected}


def plasma_panels(uid, *, remove=False):
    """Remove every panel of the unlocked Plasma desktop, or read that none returned."""
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    source = plasma_source(sessions(deadline=deadline, desktop_metadata=True), uid)
    require(not session_locked(source, uid, deadline=deadline), 'plasma-session')
    account = pwd.getpwuid(uid)
    identity = {'env': environment(account), 'user': uid, 'group': account.pw_gid,
                'extra_groups': os.getgrouplist(account.pw_name, account.pw_gid)}

    def script(text):
        # gdbus prints the returned string as a GVariant tuple.
        return plasma_bus_call('org.kde.plasmashell', '/PlasmaShell', 'org.kde.PlasmaShell.evaluateScript',
                               text, deadline=deadline, **identity)

    def count():
        panels = re.fullmatch(r"\('(\d+)(?:\\n)?',\)", script('print(panelIds.length)'))
        require(panels is not None, 'plasma-script')
        return int(panels[1])

    if remove:
        # A first sign-in answers scripts before its default layout has a panel.
        while not count():
            require(time.monotonic() < deadline, 'plasma-panels-missing')
            time.sleep(.5)
        script('panels().forEach(function (p) { p.remove() })')
        while count():
            require(time.monotonic() < deadline, 'plasma-panels-present')
            time.sleep(.5)
    require(count() == 0, 'plasma-panels-present')
    require(source_identity(sessions(deadline=deadline), uid) == source, 'plasma-source-changed')
    return {'panels': 0}


def plasma_panel_layout(uid, action):
    """Wait for the declared countdown state in the panel holding the clock, after any move.

    Right after sign-in Plasma briefly reports its panel on no screen; a read
    waits for one connected panel with the clock. Positions follow widget order.
    """
    require(action in PLASMA_PANEL_ACTIONS, 'plasma-panel-action')
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    source = plasma_source(sessions(deadline=deadline, desktop_metadata=True), uid)
    require(not session_locked(source, uid, deadline=deadline), 'plasma-session')
    account = pwd.getpwuid(uid)
    identity = {'env': environment(account), 'user': uid, 'group': account.pw_gid,
                'extra_groups': os.getgrouplist(account.pw_name, account.pw_gid)}

    def script(text):
        return plasma_bus_call('org.kde.plasmashell', '/PlasmaShell', 'org.kde.PlasmaShell.evaluateScript',
                               text, deadline=deadline, **identity)

    def read():
        printed = re.fullmatch(r"\('(\[.*\])(?:\\n)?',\)", script(PLASMA_LAYOUT_SCRIPT))
        require(printed is not None, 'plasma-script')
        panels = json.loads(printed[1])
        clocks = [panel for panel in panels if panel['screen'] >= 0
                  and any(widget[2] == PLASMA_CLOCK for widget in panel['widgets'])]
        if len(clocks) != 1:
            return None
        widgets = sorted(clocks[0]['widgets'])
        countdowns = [place for place, widget in enumerate(widgets) if widget[2] == PLASMA_COUNTDOWN]
        # Never more than one countdown, on any panel, and never one that failed to load.
        require(len(countdowns) == sum(widget[2] == PLASMA_COUNTDOWN for panel in panels
                                       for widget in panel['widgets']) <= 1
                and all(widgets[place][3] for place in countdowns), 'plasma-countdown-instances')
        return {'panel': clocks[0]['id'], 'widgets': [widget[1] for widget in widgets],
                'countdown': countdowns[0] if countdowns else None,
                'clock': [widget[2] for widget in widgets].index(PLASMA_CLOCK)}

    def wait(expected):
        while (layout := read()) is None or not expected(layout['countdown']):
            require(time.monotonic() < deadline, 'plasma-panel-state')
            time.sleep(.5)
        return layout

    if action == 'plasma-countdown-move':
        require(wait(lambda place: place is not None)['countdown'] != 0, 'plasma-countdown-first')
        script(PLASMA_MOVE_SCRIPT)
        wait(lambda place: place == 0)
        plasma_verification(identity, deadline)
    layout = wait({'plasma-panel-countdown': lambda place: place is not None,
                   'plasma-panel-plain': lambda place: place is None,
                   'plasma-countdown-move': lambda place: place == 0}[action])
    require(source_identity(sessions(deadline=deadline), uid) == source, 'plasma-source-changed')
    return layout


def plasma_verification(identity, deadline):
    """Wait for the product's next panel script on the child's bus and its successful reply.

    Only the product's script prints `onpc-panel-ready`; this module's reads do
    not, and none runs while the monitor does. Plasma answers the script after
    any change it makes to the panel.
    """
    import queue
    import threading
    call_header = re.compile(r'method call time=\S+ sender=(\S+) -> destination=\S+ serial=(\d+) '
                             r'path=/PlasmaShell; interface=org\.kde\.PlasmaShell; member=evaluateScript')
    reply_header = re.compile(r'(method return|error) time=\S+ sender=\S+ -> destination=(\S+) '
                              r'(?:serial=\d+|error_name=\S+) reply_serial=(\d+)')
    monitor = subprocess.Popen(
        ['/usr/bin/dbus-monitor', '--session',
         "type='method_call',interface='org.kde.PlasmaShell',member='evaluateScript'",
         "type='method_return'", "type='error'"],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, **identity)
    lines = queue.Queue()
    threading.Thread(target=lambda: [lines.put(line) for line in monitor.stdout], daemon=True).start()
    try:
        header, body, product = None, [], None
        while True:
            remaining = deadline - time.monotonic()
            require(remaining > 0 and monitor.poll() is None, 'plasma-verification-timeout')
            try:
                line = lines.get(timeout=min(remaining, 1))
            except queue.Empty:
                continue
            if line[:1].isspace():
                body.append(line)
                continue
            if header is not None and product is None and 'onpc-panel-ready' in ''.join(body):
                product = header.groups()
            header, body = call_header.match(line), []
            reply = reply_header.match(line)
            if product is not None and reply is not None and reply.groups()[1:] == product:
                require(reply[1] == 'method return', 'plasma-verification-error')
                return
    finally:
        monitor.kill()
        monitor.wait()


def plasma_windows(uid, action):
    """Run one native window observation as the child on its unlocked Plasma desktop."""
    require(action in PLASMA_WINDOW_ACTIONS, 'plasma-window-action')
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    source = plasma_source(sessions(deadline=deadline, desktop_metadata=True), uid)
    require(not session_locked(source, uid, deadline=deadline), 'plasma-session')
    account = pwd.getpwuid(uid)
    observed = subprocess.run(
        ['/usr/bin/python3', '-I', '-c', PLASMA_WINDOWS_SCRIPT, action, str(int(deadline - time.monotonic()))],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TRANSITION_WAIT_SECONDS + 30,
        env=environment(account), user=uid, group=account.pw_gid,
        extra_groups=os.getgrouplist(account.pw_name, account.pw_gid))
    lines = observed.stdout.splitlines()
    try:
        result = json.loads(lines[-1])
    except (IndexError, ValueError):
        print(observed.stderr[-4000:], file=sys.stderr, flush=True)
        raise SessionError('session:plasma-windows-failed') from None
    refused = result.get('refused') if type(result) is dict else None
    if refused is not None:
        print(observed.stderr[-4000:], file=sys.stderr, flush=True)
    require(refused is None or re.fullmatch('[a-z-]{1,48}', refused), 'plasma-windows-failed')
    require(refused is None, refused or '')
    require(observed.returncode == 0, 'plasma-windows-failed')
    require(source_identity(sessions(deadline=deadline), uid) == source, 'plasma-source-changed')
    return result


def plasma_display_layout(uid):
    """Apply scale 2 and another mode once with kscreen-doctor; read both back and from KWin's saved file.

    The mode keeps at least 800x480 logical pixels at scale 2, Mutter's
    smallest, with the refresh rate nearest 60 Hz, then the fewest pixels.
    """
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    source = plasma_source(sessions(deadline=deadline, desktop_metadata=True), uid)
    require(not session_locked(source, uid, deadline=deadline), 'plasma-session')
    account = pwd.getpwuid(uid)
    env = environment(account)
    runtime = Path(env['XDG_RUNTIME_DIR'])
    sockets = [path.name for path in runtime.iterdir() if re.fullmatch(r'wayland-[0-9]{1,3}', path.name)
               and stat.S_ISSOCK(path.lstat().st_mode) and path.lstat().st_uid == uid]
    require(len(sockets) == 1, 'plasma-wayland-display')
    identity = {'env': {**env, 'WAYLAND_DISPLAY': sockets[0], 'QT_QPA_PLATFORM': 'wayland'}, 'user': uid,
                'group': account.pw_gid, 'extra_groups': os.getgrouplist(account.pw_name, account.pw_gid)}

    def output():
        state = json.loads(call(['/usr/bin/kscreen-doctor', '--json'], deadline=deadline, **identity))
        enabled = [item for item in state['outputs'] if item.get('enabled') and item.get('connected')]
        require(len(enabled) == 1 and re.fullmatch(r'[A-Za-z0-9-]{1,32}', enabled[0]['name']),
                'plasma-display-outputs')
        current = [mode for mode in enabled[0]['modes'] if str(mode['id']) == str(enabled[0]['currentModeId'])]
        require(len(current) == 1, 'plasma-display-mode')
        return enabled[0], (current[0]['size']['width'], current[0]['size']['height']), enabled[0]['scale']

    screen, size, scale = output()
    require(scale != 2, 'plasma-display-scale')
    choices = [mode for mode in screen['modes'] if (mode['size']['width'], mode['size']['height']) != size
               and mode['size']['width'] * mode['size']['height'] >= 4 * 800 * 480
               and re.fullmatch(r'[A-Za-z0-9_-]{1,32}', str(mode['id']))]
    require(choices, 'plasma-display-choice')
    chosen = min(choices, key=lambda mode: (abs(mode['refreshRate'] - 60),
                                            mode['size']['width'] * mode['size']['height']))
    name, width, height = screen['name'], chosen['size']['width'], chosen['size']['height']
    call(['/usr/bin/kscreen-doctor', f'output.{name}.mode.{chosen["id"]}', f'output.{name}.scale.2'],
         deadline=deadline, **identity)
    path = Path(account.pw_dir) / '.config/kwinoutputconfig.json'

    def saved_size(mode):
        # KWin 6.8 nests a mode under its timing; earlier versions keep it flat.
        if 'cvt' in mode:
            return mode['cvt'].get('hdisplay'), mode['cvt'].get('vdisplay')
        mode = mode.get('basic', mode)
        return mode.get('width'), mode.get('height')

    def saved():
        try:
            sections = {section['name']: section['data'] for section in json.loads(path.read_text())}
        except (FileNotFoundError, KeyError, TypeError, ValueError):
            return False  # Absent, or KWin is still writing it.
        return any(item.get('connectorName') == name and item.get('scale') == 2
                   and saved_size(item.get('mode', {})) == (width, height) for item in sections.get('outputs', ()))

    while output()[1:] != ((width, height), 2) or not saved():
        require(time.monotonic() < deadline, 'plasma-display-readback')
        time.sleep(.5)
    require(source_identity(sessions(deadline=deadline), uid) == source, 'plasma-source-changed')
    return {'layout': {'width': width, 'height': height, 'scale': 2}}


def session_locked(identity, uid, *, deadline=None):
    """Read the native lock of the session's own desktop."""
    # Plasma's lock state is on the freedesktop screensaver interface.
    desktop = call(['/usr/bin/loginctl', 'show-session', identity, '--property=Desktop', '--value'],
                   **({} if deadline is None else {'deadline': deadline})).strip()
    return screen_saver_active(uid, deadline=deadline, plasma=desktop == 'KDE')


def source_session(current, uid, *, locked=False, deadline=None):
    identity = source_identity(current, uid)
    require(session_locked(identity, uid, deadline=deadline) == locked,
            'source-unlocked' if locked else 'source-locked')
    return identity


def unlocked_desktop_identity(uid):
    """Read back the foreground desktop after GNOME or Plasma finishes unlocking it."""
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    # A retained entry from GDM submits the password before GDM switches the
    # seat back to the desktop. Keep observing, never repeating input, only
    # while the greeter or no desktop owns the seat; any other foreground
    # desktop is refused below.
    while True:
        try:
            current = sessions(deadline=deadline)
        except SessionError as error:
            if str(error) != 'session:unstable-observation' or time.monotonic() >= deadline:
                raise
            continue
        active = [props for props in current.values()
                  if local_graphical(props) and props['Active'] == 'yes']
        switching = not active or (len(active) == 1 and active[0]['Class'] == 'greeter')
        if not switching or time.monotonic() >= deadline:
            break
        time.sleep(min(.2, max(0, deadline - time.monotonic())))
    source = source_identity(current, uid)
    # Unlock submission returns before GNOME clears the screen saver. Only
    # observe the transition while the same fixture desktop owns the seat.
    while session_locked(source, uid, deadline=deadline):
        time.sleep(min(.2, max(0, deadline - time.monotonic())))
        require(source_identity(sessions(deadline=deadline), uid) == source, 'source-changed')
    current = sessions(deadline=deadline)
    require(source_session(current, uid, deadline=deadline) == source, 'source-changed')
    identity = [source, *[current[source][key] for key in ('User', 'Remote', 'Class', 'Type', 'Seat')]]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def environment(account):
    runtime = Path('/run/user') / str(account.pw_uid)
    info = runtime.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == account.pw_uid, 'runtime-owner')
    info = (runtime / 'bus').lstat()
    require(stat.S_ISSOCK(info.st_mode) and info.st_uid == account.pw_uid, 'bus-owner')
    return {'HOME': account.pw_dir, 'USER': account.pw_name, 'LANG': 'C.UTF-8',
            'PATH': '/usr/bin:/bin', 'XDG_RUNTIME_DIR': str(runtime),
            'DBUS_SESSION_BUS_ADDRESS': 'unix:path=' + str(runtime / 'bus')}


def screen_saver_active(uid, *, deadline=None, plasma=False):
    """Fresh native lock classification, never a protected-surface input proof.

    Initial GNOME locks can leave logind's LockedHint unset. Query only the
    validated fixture account's bus, under that account rather than root.
    """
    require(type(uid) is int and uid >= 1000, 'fixture-identity')
    account = pwd.getpwuid(uid)
    require(account.pw_uid == uid and account.pw_name in ACCOUNTS.values(), 'fixture-identity')
    caller = os.geteuid()
    require(caller in (0, uid), 'lock-reader-owner')
    env = environment(account)
    identity = ({'user': uid, 'group': account.pw_gid,
                 'extra_groups': os.getgrouplist(account.pw_name, account.pw_gid)}
                if caller == 0 else {})
    service, path = (('org.freedesktop.ScreenSaver', '/ScreenSaver') if plasma
                     else ('org.gnome.ScreenSaver', '/org/gnome/ScreenSaver'))
    method = service + '.GetActive'
    try:
        result = (plasma_bus_call(service, path, method, deadline=deadline or time.monotonic() + 15,
                                  timeout=10, env=env, **identity) if plasma else
                  session_bus_call(service, path, method, deadline=deadline, timeout=10, env=env,
                                   **identity).strip())
    except ObservationTimeout:
        # Private engineering evidence: every logind session, closing ones
        # included, as public IDs and properties, and Plasma's startup units.
        evidence = {'sessions': session_scan(deadline=time.monotonic() + 10, desktop_metadata=True)}
        if plasma:
            for name, argv, user in (
                    ('jobs', ['/usr/bin/systemctl', '--user', 'list-jobs', '--no-legend', '--no-pager'], True),
                    ('kwin', ['/usr/bin/journalctl', '--user', '-b', '-u', 'plasma-kwin_wayland.service',
                              '-o', 'cat', '-n', '60', '--no-pager'], True),
                    ('system', ['/usr/bin/journalctl', '-b', '-o', 'short-monotonic', '-n', '60', '--no-pager',
                                '-g', 'Xwayland|fapolicyd|kcminit|deny'], False),
                    ('owner', ['/usr/bin/busctl', '--user', 'call', 'org.freedesktop.DBus', '/org/freedesktop/DBus',
                               'org.freedesktop.DBus', 'NameHasOwner', 's', service], True)):
                try:
                    evidence[name] = call(argv, deadline=time.monotonic() + 10,
                                          **(dict(env=env, **identity) if user else {})).splitlines()
                except (subprocess.CalledProcessError, ObservationTimeout):
                    evidence[name] = 'unavailable'
        for name, value in evidence.items():
            print(f'lock-reader-timeout {name}: ' + json.dumps(value, sort_keys=True), file=sys.stderr)
        raise
    require(result in ('(true,)', '(false,)'), 'lock-state')
    return result == '(true,)'


def plasma_bus_call(service, path, method, *args, deadline, **options):
    """Plasma registers its session services after its desktop appears; wait only for that."""
    while True:
        try:
            return session_bus_call(service, path, method, *args, deadline=deadline, **options).strip()
        except subprocess.CalledProcessError as error:
            name = re.search(r'GDBus\.Error:org\.freedesktop\.DBus\.Error\.([A-Za-z]+):',
                             error.stderr or '')
            category = name[1] if name else 'command-failed'
            if category not in ('ServiceUnknown', 'NameHasNoOwner') or time.monotonic() >= deadline:
                raise SessionError('session:plasma-bus:' + category) from None
            time.sleep(min(.25, max(0, deadline - time.monotonic())))


def session_bus_call(service, path, method, *args, deadline=None, **options):
    command = ['/usr/bin/gdbus', 'call', '--session', '--dest', service,
               '--object-path', path, '--method', method]
    if deadline is not None:
        # gdbus has its own default reply timeout. Let the subprocess enforce
        # the shared deadline instead of letting the CLI abandon it first.
        command += ['--timeout', str(max(1, math.ceil(deadline - time.monotonic())))]
    return call([*command, *args], deadline=deadline, **options)


def submit(action, *, deadline):
    """One selected route. Failure is uncertain input; there is no fallback."""
    require(action in LABELS, 'action')
    if action == 'logout':
        call(LOGOUT_COMMAND, deadline=deadline)
        return
    # Resolve the switching dependency before the first mutation.
    if action in ('switch-user', 'return-greeter'):
        import gi
        gi.require_version('Gdm', '1.0')
        from gi.repository import Gdm
        require(callable(Gdm.goto_login_session_sync), 'switch-api')
    # A lock/denial result must be observed before return-greeter. Preserve
    # that already locked session; no unlock, extra Lock or Shell navigation.
    if action != 'return-greeter':
        session_bus_call('org.gnome.ScreenSaver', '/org/gnome/ScreenSaver',
                         'org.gnome.ScreenSaver.Lock', deadline=deadline)
    if action in ('switch-user', 'return-greeter'):
        # GDM resolves the calling process's seat. An SSH process belongs to a
        # remote session even after setuid; the desktop user's service manager
        # runs this fixed command outside that remote session so GDM resolves
        # the sole graphical session we validated above.
        call(['/usr/bin/systemd-run', '--user', '--quiet', '--collect', '--wait',
              '--pipe', '--service-type=exec', '/usr/bin/python3', '-I', '-c',
              'import gi; gi.require_version("Gdm", "1.0"); '
              'from gi.repository import Gdm; '
              'raise SystemExit(0 if Gdm.goto_login_session_sync(None) else 1)'], deadline=deadline)


def destination(current, source, uid, action, *, deadline=None):
    """Independent system readback; product results are observed by the caller."""
    original = current.get(source)
    if original is not None:
        require(original['User'] == str(uid) and local_graphical(original)
                and original['Class'] in ('user', 'user-early'), 'source-replaced')
    if action == 'lock':
        require(original is not None, 'source-lost')
        return (original['Active'] == 'yes' and source_identity(current, uid) == source
                and screen_saver_active(uid, deadline=deadline))
    active = [props for props in current.values()
              if local_graphical(props) and props['Active'] == 'yes']
    require(len(active) <= 1, 'ambiguous-destination')
    greeter = bool(active and active[0]['Class'] == 'greeter'
                   and active[0].get('State') != 'opening')
    if action in ('switch-user', 'return-greeter'):
        require(original is not None, 'source-lost')
        if not greeter or original['Active'] != 'no':
            return False
        try:
            return locked_entry_source(current, uid, deadline=deadline)[0] == source
        except SessionError as error:
            if str(error) != 'session:entry-locked':
                raise
            return False
    return greeter and original is None


def package_digest(binding='current'):
    """Read the immutable FIX04 package, retaining descriptor/path identity."""
    path = package_path(binding)
    require(path.parent.resolve() == path.parent, 'package-parent')
    parent = path.parent.stat()
    require(parent.st_uid == 0 and not parent.st_mode & 0o022, 'package-parent')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_uid == 0
                and before.st_nlink == 1 and not before.st_mode & 0o022,
                'package-owner')
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        def identity(info):
            return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
                    info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        require(identity(os.fstat(stream.fileno())) == identity(before)
                and identity(path.lstat()) == identity(before), 'package-changed')
    return digest


def maintenance_logout(uid, identity):
    """Root maintenance can log out one pinned desktop even while it is locked.

    Customer journeys retain their foreground/unlocked entry contract. This
    administrative operation instead binds an explicit UID and session, keeps
    the observer root, and runs only GNOME's logout command as the desktop user.
    There is no forced termination or retry after uncertain input.
    """
    require(os.geteuid() == 0 and type(uid) is int and uid >= 1000
            and isinstance(identity, str) and re.fullmatch(r'[a-zA-Z0-9]+', identity),
            'maintenance-binding')
    account = pwd.getpwuid(uid)

    def owned(current):
        matches = [key for key, item in current.items() if local_graphical(item)
                   and item['User'] == str(uid) and item['Class'] in ('user', 'user-early')]
        require(matches == [identity], 'maintenance-source')
        require(current[identity].get('State') != 'opening', 'source-opening')
        return current[identity]

    before = sessions()
    source = owned(before)
    others = {key: item for key, item in before.items() if key != identity
              and local_graphical(item) and item['Class'] in ('user', 'user-early')}
    env = environment(account)
    require(owned(sessions()) == source, 'source-changed')
    subprocess.run(LOGOUT_COMMAND, stdin=subprocess.DEVNULL, capture_output=True,
                   check=True, timeout=15, env=env, user=uid, group=account.pw_gid,
                   extra_groups=os.getgrouplist(account.pw_name, account.pw_gid))
    deadline = time.monotonic() + 45
    while True:
        current = sessions()
        for key, item in others.items():
            require(key in current and all(current[key][field] == item[field]
                    for field in ('User', 'Remote', 'Class', 'Type', 'Seat')),
                    'maintenance-other-session-lost')
        if identity not in current:
            require(not any(local_graphical(item) and item['User'] == str(uid)
                            and item['Class'] in ('user', 'user-early')
                            for item in current.values()), 'maintenance-source-replaced')
            return {'operation': 'maintenance-logout', 'outcome': 'passed',
                    'source_retained': False, 'other_desktops_retained': True}
        retained = owned(current)
        require(all(retained[field] == source[field]
                    for field in ('User', 'Remote', 'Class', 'Type', 'Seat')),
                'maintenance-source-changed')
        require(time.monotonic() < deadline, 'destination-timeout')
        time.sleep(.2)


def prepare_continuous_activity():
    """Verify persistent baseline idle prevention without changing the session."""
    command = ['/usr/bin/gsettings', 'get', 'org.gnome.desktop.session', 'idle-delay']
    previous = call(command).strip()
    require(re.fullmatch(r'uint32 [0-9]+', previous) is not None, 'idle-delay-value')
    seconds = int(previous.split()[1])
    require(0 <= seconds <= 4294967295, 'idle-delay-value')
    require(seconds == 0, 'idle-delay-baseline-stale; run tools/prepare-vm')
    require(call(command).strip() == 'uint32 0', 'idle-delay-readback')
    return seconds


def locked_entry_source(current, uid, *, deadline=None):
    """One retained locked target, entered from the sole active greeter."""
    active = [item for item in current.values()
              if local_graphical(item) and item['Active'] == 'yes']
    require(len(active) == 1 and active[0]['Class'] == 'greeter', 'entry-greeter')
    require(active[0].get('State') != 'opening', 'entry-opening')
    return locked_target(current, uid, deadline=deadline)


def locked_target(current, uid, *, deadline=None):
    """Identify one inactive protected desktop without changing its state."""
    owned = [(key, item) for key, item in current.items() if local_graphical(item)
             and item['User'] == str(uid) and item['Class'] in ('user', 'user-early')]
    require(len(owned) == 1, 'entry-target')
    identity, target = owned[0]
    require(target.get('State') != 'opening', 'entry-opening')
    require(target['Active'] == 'no' and session_locked(identity, uid, deadline=deadline), 'entry-locked')
    return identity, target


def enter_locked(account, *, from_parent=False):
    """Activate once through logind; never authenticate, unlock or relock."""
    before = sessions()
    if from_parent:
        parent_uid = pwd.getpwnam(ACCOUNTS['parent']).pw_uid
        require(parent_uid != account.pw_uid, 'entry-source-target')
        origin = source_session(before, parent_uid)
        source, target = locked_target(before, account.pw_uid)
    else:
        source, target = locked_entry_source(before, account.pw_uid)
    peer_locks = {}
    for key, item in before.items():
        if key != source and local_graphical(item) and item['Class'] in ('user', 'user-early'):
            peer_uid = int(item['User'])
            if pwd.getpwuid(peer_uid).pw_name in ACCOUNTS.values():
                peer_locks[key] = (peer_uid, session_locked(key, peer_uid))
    confirmed = sessions()
    if from_parent:
        require(source_session(confirmed, parent_uid) == origin
                and all(confirmed[origin][key] == before[origin][key]
                        for key in ('User', 'Remote', 'Class', 'Type', 'Seat')), 'source-changed')
        confirmed_source, confirmed_target = locked_target(confirmed, account.pw_uid)
    else:
        confirmed_source, confirmed_target = locked_entry_source(confirmed, account.pw_uid)
    require(confirmed_source == source and all(confirmed_target[key] == target[key]
            for key in target if key != 'LockedHint'), 'source-changed')
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    call(['/usr/bin/loginctl', 'activate', source], deadline=deadline)
    while True:
        current = sessions(deadline=deadline)
        original = current.get(source)
        require(original is not None and all(original[key] == target[key]
                for key in ('User', 'Remote', 'Class', 'Type', 'Seat')), 'entry-replaced')
        owned = [key for key, item in current.items() if local_graphical(item)
                 and item['User'] == str(account.pw_uid) and item['Class'] in ('user', 'user-early')]
        require(owned == [source], 'entry-target')
        require(original.get('State') != 'opening' and session_locked(source, account.pw_uid, deadline=deadline),
                'entry-locked')
        for key, item in before.items():
            if key != source and local_graphical(item) and item['Class'] in ('user', 'user-early'):
                require(key in current and all(current[key][field] == item[field]
                        for field in ('User', 'Remote', 'Class', 'Type', 'Seat')),
                        'entry-other-session-changed')
                if key in peer_locks:
                    peer_uid, was_locked = peer_locks[key]
                    require(session_locked(key, peer_uid, deadline=deadline) == was_locked,
                            'entry-other-session-changed')
                else:
                    require(current[key]['LockedHint'] == item['LockedHint'],
                            'entry-other-session-changed')
        active = [key for key, item in current.items() if local_graphical(item) and item['Active'] == 'yes']
        require(len(active) <= 1, 'ambiguous-destination')
        remaining = deadline - time.monotonic()
        require(remaining > 0, 'destination-timeout')
        if active == [source]:
            if call(['/usr/bin/loginctl', 'show-session', source, '--property=Desktop', '--value'],
                    deadline=deadline).strip() == 'KDE':
                # A later unlock at Plasma's lock screen returns this same session.
                Path(RETAINED_PLASMA.format(uid=account.pw_uid)).write_text(source)
            return {'source_retained': True, 'destination': 'locked'}
        time.sleep(min(.2, remaining))


def entry_identity(current, uid, mode):
    """Read-only FLOW15 guard; an entry declaration never repairs its source."""
    require(mode in ('fresh', 'retained', 'same', 'lock'), 'entry-mode')
    if mode in ('same', 'lock'):
        source = source_session(current, uid, locked=mode == 'lock')
        target = current[source]
    else:
        active = [item for item in current.values()
                  if local_graphical(item) and item['Active'] == 'yes']
        require(len(active) == 1 and active[0]['Class'] == 'greeter', 'entry-greeter')
        require(active[0].get('State') != 'opening', 'entry-opening')
        owned = [(key, item) for key, item in current.items() if local_graphical(item)
                 and item['User'] == str(uid) and item['Class'] in ('user', 'user-early')]
        if mode == 'fresh':
            require(not owned, 'entry-not-fresh')
            return None
        source, target = locked_entry_source(current, uid)
    identity = [source, *[target[key] for key in ('User', 'Remote', 'Class', 'Type', 'Seat')]]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def entry_snapshot(current):
    """Compare desktops and foreground greeters across entry observations."""
    # GDM can retire an inactive greeter while the desktop remains foreground.
    # Native lock state is checked separately by entry_identity.
    return {key: {field: value for field, value in item.items() if field != 'LockedHint'}
            for key, item in current.items()
            if local_graphical(item) and (item['Class'] != 'greeter' or item['Active'] == 'yes')}


def gdm_denial_guest(role, boot, attempt):
    """Read the PAM decision and verify the child did not gain desktop access."""
    require(role in ('child', 'standard') and os.geteuid() == 0, 'gdm-denial-account')
    uid = str(pwd.getpwnam(ACCOUNTS[role]).pw_uid)
    boot_file = Path('/proc/sys/kernel/random/boot_id')
    require(hashlib.sha256(boot_file.read_bytes()).hexdigest() == boot, 'gdm-denial-boot')

    def child_sessions(current):
        owned = {key: props for key, props in current.items()
                 if local_graphical(props) and props['User'] == uid
                 and props['Class'] in ('user', 'user-early')}
        require(len(owned) <= 1 and all(props['Active'] == 'no' for props in owned.values()),
                'gdm-denial-desktop-access')
        return hashlib.sha256(json.dumps(owned, sort_keys=True).encode()).hexdigest()

    def greeter_sessions(current):
        active = [p['Class'] for p in current.values() if local_graphical(p) and p['Active'] == 'yes']
        require(active == ['greeter'], 'gdm-denial-greeter')
        return child_sessions(current)

    if attempt is None:
        before = greeter_sessions(sessions())
        return {'since_us': time.monotonic_ns() // 1000, 'sessions': before}

    require(gdm_denial_receipt(attempt) and attempt['since_us'] <= time.monotonic_ns() // 1000,
            'gdm-denial-receipt')
    deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
    while time.monotonic() < deadline:
        raw = call(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '2', '--output=json',
                    '--output-fields=MESSAGE', '_TRANSPORT=syslog', '_UID=0',
                    'SYSLOG_IDENTIFIER=' + GDM_TIME_CHECK], deadline=deadline)
        records = [json.loads(line) for line in raw.splitlines()]
        recent = [record for record in records
                  if int(record['__MONOTONIC_TIMESTAMP']) >= attempt['since_us']]
        require(len(recent) <= 1, 'gdm-denial-ambiguous')
        if recent:
            require(recent[0].get('MESSAGE') == GDM_TIME_DENIAL, 'gdm-denial-time-check-outcome')
            require(greeter_sessions(sessions(deadline=deadline)) == attempt['sessions'],
                    'gdm-denial-session-changed')
            require(hashlib.sha256(boot_file.read_bytes()).hexdigest() == boot, 'gdm-denial-boot')
            return {'operation': GDM_DENIAL_OPERATION, 'outcome': 'passed',
                    'interface': 'system session', 'reason': 'time-limit', 'desktop_access': False}
        time.sleep(min(.2, max(0, deadline - time.monotonic())))
    raise SessionError('session:gdm-denial-unobserved')


def gdm_denial_receipt(value):
    return (type(value) is dict and set(value) == {'since_us', 'sessions'}
            and type(value['since_us']) is int and 0 < value['since_us'] < 10**16
            and type(value['sessions']) is str and re.fullmatch(r'[0-9a-f]{64}', value['sessions']))


def observe_gdm_denial(transport, role, boot, attempt=None):
    import watch_activity

    require(role in ('child', 'standard') and type(boot) is str
            and re.fullmatch(r'[0-9a-f]{64}', boot)
            and (attempt is None or gdm_denial_receipt(attempt)), 'gdm-denial-binding')
    label = 'Preparing the GDM denial observation' if attempt is None else 'Checking GDM and PAM for time denial'
    with watch_activity.operation(label):
        raw = transport.call(['/usr/bin/python3', '-I', '-', GDM_DENIAL_OPERATION, role, boot,
                              json.dumps(attempt)], input=Path(__file__).read_bytes(),
                             timeout=TRANSITION_WAIT_SECONDS + 60)
    require(type(raw) is bytes and 0 < len(raw) <= 512, 'gdm-denial-response')
    result = json.loads(raw)
    require(gdm_denial_receipt(result) if attempt is None else result == {
                'operation': GDM_DENIAL_OPERATION, 'outcome': 'passed',
                'interface': 'system session', 'reason': 'time-limit', 'desktop_access': False},
            'gdm-denial-response')
    return result


def classic_session(account, action):
    """Change only the fresh attempt's child routing, or witness its live desktop."""
    sys.path.insert(0, '/var/tmp/onpc-system-input')
    import system_guest as guest

    guest.guard()
    uid = account.pw_uid
    if action == 'select-classic':
        require(Path('/usr/share/wayland-sessions/gnome-classic.desktop').is_file(),
                'classic-session-missing; the selected VM baseline needs GNOME Classic on Wayland')
        entry_identity(sessions(), uid, 'fresh')
        address = ['org.freedesktop.Accounts', f'/org/freedesktop/Accounts/User{uid}',
                   'org.freedesktop.Accounts.User']
        read = ['/usr/bin/busctl', '--system', 'get-property', *address]
        routing = dict(zip(('Session', 'SessionType'), CLASSIC))
        for name, value in routing.items():
            if call([*read, name]).strip() != f's "{value}"':
                call(['/usr/bin/busctl', '--system', 'call', *address, 'Set' + name, 's', value])
        require(all(call([*read, name]).strip() == f's "{value}"' for name, value in routing.items()),
                'classic-routing')
        entry_identity(sessions(), uid, 'fresh')
        identity = None
    else:
        current = sessions()
        source = source_identity(current, uid)
        require(current[source]['Type'] == CLASSIC[1], 'classic-session-type')
        identity = entry_identity(current, uid, 'same')
        # The Classic session activates both units. Saved routing
        # alone cannot distinguish a live Classic desktop from normal GNOME.
        units = subprocess.run([
            '/usr/bin/systemctl', '--user', 'show', '--value', '-p', 'ActiveState',
            'gnome-session@gnome-classic.target', 'org.gnome.Shell@classic.service',
        ], stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
            timeout=15, env=environment(account), user=uid, group=account.pw_gid,
            extra_groups=os.getgrouplist(account.pw_name, account.pw_gid)).stdout.split()
        require(units == ['active', 'active'] and entry_identity(sessions(), uid, 'same') == identity,
                'classic-session-not-active')
    return {'desktop_session': CLASSIC[0], 'type': CLASSIC[1], 'session_sha256': identity}


def station_attempt_receipt(receipt):
    require(type(receipt) is dict and set(receipt) == {'since_us', 'uid'}
            and type(receipt['since_us']) is int and 0 < receipt['since_us'] < 10**16
            and type(receipt['uid']) is int and receipt['uid'] >= 1000, 'station-attempt-receipt')


def station_attempt(account, receipt):
    """Select the station once. Leave the next GDM choice to the product."""
    sys.path.insert(0, '/var/tmp/onpc-system-input')
    import system_guest as guest

    guest.guard()
    entry_identity(sessions(), account.pw_uid, 'fresh')
    if receipt is not None:
        require(receipt['uid'] == account.pw_uid and receipt['since_us'] <= time.monotonic_ns() // 1000,
                'station-attempt-identity')
        call(['/usr/bin/journalctl', '--sync'])
        raw = call(['/usr/bin/journalctl', '-b', '--no-pager', '-n', '1', '--output=json',
                    '--output-fields=MESSAGE', f'_UID={account.pw_uid}',
                    'SYSLOG_IDENTIFIER=oh-no-parent-control-session-gate', 'MESSAGE=' + STATION_REFUSAL])
        require(raw and int(json.loads(raw)['__MONOTONIC_TIMESTAMP']) >= receipt['since_us'],
                'station-entry-refusal-unobserved')
        return {'station_entry_refused': True, 'ordinary_session_closed': True}

    address = ['org.freedesktop.Accounts', f'/org/freedesktop/Accounts/User{account.pw_uid}',
               'org.freedesktop.Accounts.User']
    properties = ('Session', 'SessionType')

    def read_routing():
        return [json.loads(call(['/usr/bin/busctl', '--system', '--json=short',
                                 'get-property', *address, name]))['data'] for name in properties]

    before = read_routing()
    require(before[0] != STATION_ROUTING[0], 'station-attempt-already-selected')
    for name, old, value in zip(properties, before, STATION_ROUTING):
        if old != value:
            call(['/usr/bin/busctl', '--system', 'call', *address, 'Set' + name, 's', value])
    require(read_routing() == STATION_ROUTING, 'station-attempt-routing-readback')
    return {'attempt': {'since_us': time.monotonic_ns() // 1000, 'uid': account.pw_uid}}


def execute(binding, *, diagnostic=False, station_receipt=None):
    require(binding in BINDINGS and os.geteuid() == 0, 'binding')
    require(type(diagnostic) is bool and (not diagnostic or binding == 'standard-logout'),
            'diagnostic-binding')
    role, action = BINDINGS[binding]
    account = pwd.getpwnam(ACCOUNTS[role])
    require(account.pw_uid >= 1000, 'fixture-identity')
    if action == 'verify-station-refusal':
        station_attempt_receipt(station_receipt)
    else:
        require(station_receipt is None, 'station-attempt-binding')
    if action in ('select-station', 'verify-station-refusal'):
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **station_attempt(account, station_receipt)}
    if action in ('select-classic', 'verify-classic'):
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **classic_session(account, action)}
    if action.startswith('entry-'):
        mode = action.removeprefix('entry-')
        current = sessions()
        if mode == 'refusals':
            entry_identity(current, account.pw_uid, 'same')
            for wrong in ('fresh', 'retained', 'lock'):
                try:
                    entry_identity(current, account.pw_uid, wrong)
                except SessionError:
                    continue
                require(False, 'entry-wrong-mode-accepted')
            identity = entry_identity(current, account.pw_uid, 'same')
        else:
            identity = entry_identity(current, account.pw_uid, mode)
        confirmed = sessions()
        if entry_snapshot(confirmed) != entry_snapshot(current):
            # Private engineering evidence: public session IDs/properties only,
            # never names, passwords or product state.
            print('session-entry-observation: ' + json.dumps(
                {'before': current, 'after': confirmed}, sort_keys=True), file=sys.stderr)
            raise SessionError('session:source-changed')
        require(entry_identity(confirmed, account.pw_uid,
                'same' if mode == 'refusals' else mode) == identity, 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'entry': mode, 'session_sha256': identity}
    if action in ('enter-locked', 'enter-locked-from-parent'):
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **enter_locked(account, from_parent=action == 'enter-locked-from-parent')}
    if action == 'retained-locked':
        source, target = locked_entry_source(sessions(), account.pw_uid)
        identity = [source, *[target[key] for key in ('User', 'Remote', 'Class', 'Type', 'Seat')]]
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'session_sha256': hashlib.sha256(json.dumps(identity).encode()).hexdigest(),
                'locked': True}
    if action == 'desktop-identity':
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'session_sha256': unlocked_desktop_identity(account.pw_uid), 'unlocked': True}
    if binding in PLASMALOGIN_BINDINGS:
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasmalogin_stage(account, action)}
    if action in ('plasma-desktop', 'plasma-logout', 'plasma-logout-locked', 'plasma-logout-retained'):
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_entry(account, logout={'plasma-logout': 'greeter', 'plasma-logout-locked': 'locked',
                                                'plasma-logout-retained': 'retained'}.get(action),
                               provider=plasma_provider())}
    if action == 'plasma-return-greeter':
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_return_greeter(account.pw_uid, provider=plasma_provider())}
    if action == 'plasma-lock':
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_lock(account.pw_uid, provider=plasma_provider())}
    if action == 'plasma-expiry-lock':
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_expiry_lock(account.pw_uid)}
    if action in ('plasma-panels-remove', 'plasma-panels-absent'):
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_panels(account.pw_uid, remove=action == 'plasma-panels-remove')}
    if action == 'plasma-display-layout':
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_display_layout(account.pw_uid)}
    if action in PLASMA_PANEL_ACTIONS:
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_panel_layout(account.pw_uid, action)}
    if action in PLASMA_WINDOW_ACTIONS:
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **plasma_windows(account.pw_uid, action)}
    if action == 'plasma-retained-desktop':
        # The same session returns unlocked; plasma_entry refuses any other one.
        marker = Path(RETAINED_PLASMA.format(uid=account.pw_uid))
        require(marker.is_file(), 'plasma-retained-order')
        retained = marker.read_text()
        metadata = plasma_entry(account, retained=retained, provider=plasma_provider())
        require(sum(local_graphical(props) and props['User'] == str(account.pw_uid)
                    for props in sessions(desktop_metadata=True).values()) == 1, 'plasma-second-desktop')
        marker.unlink()
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                **metadata, 'retained': True}
    if action == 'command-refused':
        current = sessions()
        active = [props for props in current.values()
                  if local_graphical(props) and props['Active'] == 'yes']
        require(len(active) == 1 and active[0]['Class'] == 'greeter', 'expected-greeter')
        try:
            source_session(current, account.pw_uid)
        except SessionError as error:
            require(str(error) == 'session:source-owner', 'unexpected-refusal')
            return {'operation': binding, 'outcome': 'passed',
                    'interface': 'system session', 'wrong_entry_refused': True}
        require(False, 'wrong-entry-accepted')
    switch_diagnostic = binding == 'parent-switch-user'
    last_scans = None
    trace_count = 0

    def logout_trace(scans):
        nonlocal last_scans, trace_count
        changed = last_scans is None or scans[-1] != last_scans[-1]
        last_scans = scans
        if changed and trace_count < 24:
            trace_count += 1
            print('session-logout-observation: ' + json.dumps({
                'monotonic_ns': time.monotonic_ns(), 'observer_uid': os.geteuid(),
                'scans': scans}, sort_keys=True), file=sys.stderr)

    current = sessions(diagnostic=logout_trace if diagnostic else
                       'source' if switch_diagnostic else None)
    if action == 'prepare-greeter':
        # Setup grants can leave the seeded desktop unlocked. Select its
        # navigation route before input; later expiry checks still require
        # return-greeter's already-locked source and never add another Lock.
        if any(local_graphical(item) and item['Active'] == 'yes'
               and item['Class'] == 'greeter' for item in current.values()):
            action = 'return-greeter'
        else:
            source_identity(current, account.pw_uid)
            action = ('return-greeter' if screen_saver_active(account.pw_uid)
                      else 'switch-user')
    locked = action == 'return-greeter'
    if locked and any(local_graphical(item) and item['Active'] == 'yes'
                      and item['Class'] == 'greeter' for item in current.values()):
        # Natural expiry can already have returned to GDM. Confirm the same
        # retained locked target before accepting that destination, with no input.
        source, target = locked_entry_source(current, account.pw_uid)
        confirmed = sessions()
        confirmed_source, confirmed_target = locked_entry_source(confirmed, account.pw_uid)
        require(confirmed_source == source and all(confirmed_target[key] == target[key]
                for key in target if key != 'LockedHint')
                and destination(confirmed, source, account.pw_uid, action), 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'source_retained': True, 'destination': 'greeter'}
    source = source_session(current, account.pw_uid, locked=locked)
    env = environment(account)
    administrator_gid = grp.getgrnam(administrator_group()).gr_gid if action == 'command-context' else None
    os.initgroups(account.pw_name, account.pw_gid)
    os.setgid(account.pw_gid)
    os.setuid(account.pw_uid)
    os.environ.clear()
    os.environ.update(env)
    # Recheck after changing identity, immediately before the single submission.
    require(source_session(sessions(
        diagnostic=logout_trace if diagnostic else
                   'before-submit' if switch_diagnostic else None),
        account.pw_uid, locked=locked) == source, 'source-changed')
    if action in ('overview-open', 'overview-close'):
        active = action == 'overview-open'
        shell = 'org.gnome.Shell', '/org/gnome/Shell'
        properties = 'org.freedesktop.DBus.Properties.'
        deadline = time.monotonic() + TRANSITION_WAIT_SECONDS
        # One supported Shell action, under the already verified child account.
        # Never toggle blindly or retry a submission after an uncertain reply.
        session_bus_call(*shell, properties + 'Set', 'org.gnome.Shell',
                         'OverviewActive', '<true>' if active else '<false>', deadline=deadline)
        while True:
            observed = session_bus_call(*shell, properties + 'Get', 'org.gnome.Shell',
                                        'OverviewActive', deadline=deadline)
            require(observed.strip() in ('(<true>,)', '(<false>,)'), 'overview-state')
            remaining = deadline - time.monotonic()
            require(remaining > 0, 'overview-timeout')
            if (observed.strip() == '(<true>,)') == active:
                break
            time.sleep(min(.2, remaining))
        require(source_session(sessions(deadline=deadline), account.pw_uid) == source, 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'overview': active}
    if action == 'continuous-activity':
        previous = prepare_continuous_activity()
        require(source_session(sessions(), account.pw_uid) == source, 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'idle_delay_seconds': 0, 'previous_idle_delay_seconds': previous}
    if action == 'idle-delay':
        key = ['org.gnome.desktop.session', 'idle-delay']
        call(['/usr/bin/gsettings', 'set', *key, f'uint32 {IDLE_DELAY_SECONDS}'])
        require(call(['/usr/bin/gsettings', 'get', *key]).strip() == f'uint32 {IDLE_DELAY_SECONDS}',
                'idle-delay-readback')
        require(source_session(sessions(), account.pw_uid) == source, 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'idle_delay_seconds': IDLE_DELAY_SECONDS}
    if action == 'command-context':
        require(os.geteuid() == account.pw_uid and administrator_gid in os.getgroups(),
                'administrator-authority')
        # Read the FIX04 package as the bound desktop administrator, without
        # installing it or invoking a privileged product helper.
        digest = package_digest()
        require(source_session(sessions(), account.pw_uid) == source, 'source-changed')
        return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                'administrator': True, 'package_sha256': digest}
    if diagnostic:
        print('session-logout-submit: ' + json.dumps({
            'monotonic_ns': time.monotonic_ns(), 'source': source,
            'observer_uid': os.geteuid()}), file=sys.stderr)
    deadline = time.monotonic() + (LOGOUT_WAIT_SECONDS if action == 'logout' else TRANSITION_WAIT_SECONDS)
    submit(action, deadline=deadline)
    while time.monotonic() < deadline:
        matched = False
        try:
            current = sessions(diagnostic=logout_trace if diagnostic else
                               'after-submit' if switch_diagnostic else None, deadline=deadline)
            matched = (time.monotonic() < deadline
                       and destination(current, source, account.pw_uid, action, deadline=deadline))
        except ObservationTimeout:
            break
        except SessionError as error:
            if str(error) != 'session:unstable-observation':
                raise
            # Greeter creation, its user manager and the seat switch can
            # change every scan in one batch. Keep observing within the
            # existing deadline; never interpret a torn scan or repeat input.
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        if matched:
            return {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                    'source_retained': action != 'logout',
                    'destination': 'locked' if action == 'lock' else 'greeter'}
        time.sleep(min(.2, remaining))
    if diagnostic:
        print('session-logout-deadline: ' + json.dumps({
            'monotonic_ns': time.monotonic_ns(), 'source': source,
            'scans': last_scans}, sort_keys=True), file=sys.stderr)
    raise SessionError('session:destination-timeout')


def observe(transport, binding, *, diagnostic=False, station_receipt=None):
    """Shared controller leaf; the transport already binds the owned VM/attempt."""
    import watch_activity
    require(binding in BINDINGS, 'binding')
    require(type(diagnostic) is bool and (not diagnostic or binding == 'standard-logout'),
            'diagnostic-binding')
    role, action = BINDINGS[binding]
    classic = action in ('select-classic', 'verify-classic')
    selection = action in ('select-station', 'verify-station-refusal')
    if action == 'verify-station-refusal':
        station_attempt_receipt(station_receipt)
        arguments = [json.dumps(station_receipt)]
    else:
        require(station_receipt is None, 'station-attempt-binding')
        arguments = ['--diagnostic'] if diagnostic else []
    with watch_activity.operation(LABELS[action] + ' [' + role + ']'):
        environment = ['env', 'ONPC_EXPECTED_RUN=' + transport.config['run']] if classic or selection else []
        timeout = (LOGOUT_WAIT_SECONDS + 60 if action == 'logout' else
                   TRANSITION_WAIT_SECONDS + 60 if action in TRANSITION_ACTIONS else 90)
        raw = transport.call([*environment, '/usr/bin/python3', '-I', '-', binding, *arguments],
                             input=Path(__file__).read_bytes(), timeout=timeout)
    require(type(raw) is bytes and 0 < len(raw) <= 1024, 'response-bound')
    result = json.loads(raw)
    if binding in PLASMALOGIN_BINDINGS:
        identity = result.get('session_sha256') if type(result) is dict else None
        require(type(identity) is str and re.fullmatch('[0-9a-f]{64}', identity), 'plasma-response')
        desktop = {**PLASMA_DESKTOP, 'Service': 'plasmalogin'}
        details = {'plasma-desktop': desktop,
                   'plasma-lock': {'locked': True},
                   'plasma-return-greeter': {'source_retained': True, 'destination': 'greeter'},
                   'plasma-retained-desktop': {**desktop, 'retained': True}}[action]
        require(result == {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                           'session_sha256': identity, **details}, 'plasma-response')
        return result
    if action in ('plasma-desktop', 'plasma-logout', 'plasma-logout-locked', 'plasma-logout-retained',
                  'plasma-retained-desktop', 'plasma-lock', 'plasma-panels-remove', 'plasma-panels-absent'):
        desktop = PLASMA_DESKTOP
        if action in ('plasma-desktop', 'plasma-retained-desktop') and type(result) is dict and result.get(
                'Service') == 'plasmalogin':
            # Plasma Login Manager's desktop also carries its session's origin digest.
            identity = result.get('session_sha256')
            require(type(identity) is str and re.fullmatch('[0-9a-f]{64}', identity), 'plasma-response')
            desktop = {**PLASMA_DESKTOP, 'Service': 'plasmalogin', 'session_sha256': identity}
        require(result == {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                           **({'locked': True} if action == 'plasma-lock' else
                              {'panels': 0} if action.startswith('plasma-panels-') else
                              desktop if action == 'plasma-desktop' else
                              {**desktop, 'retained': True} if action == 'plasma-retained-desktop'
                              else {'destination': 'locked'}
                              if action == 'plasma-logout-locked'
                              else {'destination': 'greeter'})},
                'plasma-response')
        return result
    if action == 'plasma-display-layout':
        layout = result.get('layout') if type(result) is dict else None
        require(type(layout) is dict and layout.keys() == {'width', 'height', 'scale'}
                and all(type(layout[key]) is int and 0 < layout[key] < 65536 for key in ('width', 'height'))
                and layout['scale'] == 2 and result == {'operation': binding, 'outcome': 'passed',
                                                        'interface': 'system session', 'layout': layout},
                'plasma-display-response')
        return result
    if action in PLASMA_WINDOW_ACTIONS:
        base = {'operation': binding, 'outcome': 'passed', 'interface': 'system session'}
        if action == 'plasma-accessibility':
            expected = {**base, 'accessibility': True}
        elif action == 'plasma-countdown-menu':
            expected = {**base, 'menu_shown': True, 'dismissed': True, 'request_closed': True}
        else:
            window, output, token = (result.get(key) if type(result) is dict else None
                                     for key in ('window', 'output', 'token_sha256'))
            require(type(window) is str and re.fullmatch('[0-9a-f]{64}', window)
                    and type(output) is str and re.fullmatch('[A-Za-z0-9-]{1,32}', output),
                    'plasma-window-response')
            expected = {**base, 'window': window, 'output': output, 'focused': True, 'fullscreen': True,
                        'activity_bound': True}
            if action == 'plasma-request-again':
                require(type(token) is str and re.fullmatch('[0-9a-f]{64}', token), 'plasma-window-response')
                expected.update(token_sha256=token, activations=1)
        require(result == expected, 'plasma-window-response')
        return result
    if action in PLASMA_PANEL_ACTIONS:
        panel, widgets, place, clock = (result.get(key) if type(result) is dict else None
                                        for key in ('panel', 'widgets', 'countdown', 'clock'))
        require(type(widgets) is list and 0 < len(widgets) <= 64 and len(set(widgets)) == len(widgets)
                and all(type(widget) is int and widget >= 0 for widget in widgets)
                and type(panel) is int and type(clock) is int and 0 <= clock < len(widgets)
                and (place is None if action == 'plasma-panel-plain' else type(place) is int
                     and 0 <= place < len(widgets) and place != clock)
                and (action != 'plasma-countdown-move' or place == 0)
                and result == {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                               'panel': panel, 'widgets': widgets, 'countdown': place, 'clock': clock},
                'plasma-panel-response')
        return result
    if selection:
        expected = {'operation': binding, 'outcome': 'passed', 'interface': 'system session'}
        if action == 'verify-station-refusal':
            expected.update(station_entry_refused=True, ordinary_session_closed=True)
        else:
            station_attempt_receipt(result.get('attempt'))
            expected['attempt'] = result['attempt']
        require(result == expected, 'selection-response')
        return result
    if classic:
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'desktop_session', 'type', 'session_sha256'}
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session'
            and (result['desktop_session'], result['type']) == CLASSIC
            and (result['session_sha256'] is None if action == 'select-classic' else
                 isinstance(result['session_sha256'], str)
                 and re.fullmatch('[0-9a-f]{64}', result['session_sha256'])), 'response')
        return result
    if action.startswith('entry-'):
        mode = action.removeprefix('entry-')
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'entry', 'session_sha256'}
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session' and result['entry'] == mode
            and (result['session_sha256'] is None if mode == 'fresh' else
                 type(result['session_sha256']) is str
                 and re.fullmatch('[0-9a-f]{64}', result['session_sha256'])), 'response')
        return result
    if action == 'desktop-identity':
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'session_sha256', 'unlocked'}
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session' and result['unlocked'] is True
            and type(result['session_sha256']) is str
            and re.fullmatch('[0-9a-f]{64}', result['session_sha256']), 'response')
        return result
    if action in ('overview-open', 'overview-close'):
        require(type(result) is dict and type(result.get('overview')) is bool
                and result == {'operation': binding, 'outcome': 'passed',
                           'interface': 'system session',
                           'overview': action == 'overview-open'}, 'response')
        return result
    if action in ('retained-locked', 'plasma-expiry-lock'):
        timing = {'armed_ns', 'lock_read_bounds'} if action == 'plasma-expiry-lock' else set()
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'session_sha256', 'locked', *timing}
            and (not timing or type(result['lock_read_bounds']) is list
                 and len(result['lock_read_bounds']) == 2
                 and all(type(value) is int for value in result['lock_read_bounds'])
                 and result['lock_read_bounds'][0] <= result['lock_read_bounds'][1]
                 and (result['armed_ns'] is None or type(result['armed_ns']) is int
                      and result['armed_ns'] <= result['lock_read_bounds'][0]))
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session' and result['locked'] is True
            and type(result['session_sha256']) is str
            and re.fullmatch('[0-9a-f]{64}', result['session_sha256']), 'response')
        return result
    if action == 'continuous-activity':
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'idle_delay_seconds', 'previous_idle_delay_seconds'}
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session'
            and type(result['idle_delay_seconds']) is int and result['idle_delay_seconds'] == 0
            and type(result['previous_idle_delay_seconds']) is int
            and 0 <= result['previous_idle_delay_seconds'] <= 4294967295, 'response')
        return result
    if action == 'idle-delay':
        require(result == {'operation': binding, 'outcome': 'passed', 'interface': 'system session',
                           'idle_delay_seconds': IDLE_DELAY_SECONDS}, 'response')
        return result
    if action == 'command-refused':
        require(result == {'operation': binding, 'outcome': 'passed',
                           'interface': 'system session', 'wrong_entry_refused': True}, 'response')
        return result
    if action == 'command-context':
        require(type(result) is dict and set(result) == {
            'operation', 'outcome', 'interface', 'administrator', 'package_sha256'}
            and result['operation'] == binding and result['outcome'] == 'passed'
            and result['interface'] == 'system session' and result['administrator'] is True
            and type(result['package_sha256']) is str
            and re.fullmatch('[0-9a-f]{64}', result['package_sha256']), 'response')
        return result
    require(result == {'operation': binding, 'outcome': 'passed',
                       'interface': 'system session', 'source_retained': action != 'logout',
                       'destination': 'locked' if action in (
                           'lock', 'enter-locked', 'enter-locked-from-parent') else 'greeter'}, 'response')
    return result


if __name__ == '__main__':
    try:
        if len(sys.argv) == 5 and sys.argv[1] == GDM_DENIAL_OPERATION:
            require(len(sys.argv[4]) <= 256, 'gdm-denial-arguments')
            result = gdm_denial_guest(sys.argv[2], sys.argv[3], json.loads(sys.argv[4]))
        elif len(sys.argv) == 4 and sys.argv[1] == 'maintenance-logout':
            result = maintenance_logout(int(sys.argv[2]), sys.argv[3])
        elif len(sys.argv) == 3 and sys.argv[1] == 'standard-verify-station-refusal':
            require(len(sys.argv[2]) <= 256, 'station-attempt-arguments')
            result = execute(sys.argv[1], station_receipt=json.loads(sys.argv[2]))
        else:
            require(len(sys.argv) in (2, 3) and sys.argv[2:] in ([], ['--diagnostic']), 'arguments')
            result = execute(sys.argv[1], diagnostic=len(sys.argv) == 3)
        print(json.dumps(result, sort_keys=True))
    except SessionError as error:
        print(str(error), file=sys.stderr)
        sys.exit(1)
    except Exception:
        # Neither account names nor command output belongs in shared evidence.
        print('session:operation-failed', file=sys.stderr)
        sys.exit(1)
