"""Exercise the shipped child controller on isolated system and session buses."""

import json
import os
import shutil
import subprocess
import sys
from contextlib import ExitStack
from datetime import datetime, timezone

from gi.repository import Gio, GLib

from common.oh_no_parent_control_ui.application_ui_client import UIClient
from oh_no_parent_control.core import BackendFailure, Busy, TimeStatus
from tests.support.dbus import close_connection, open_bus, private_service, spin_until
from tests.support.paths import ROOT


PANEL = 'com.puffyslippers.OhNoParentControl.Plasma'
PATH = '/com/puffyslippers/OhNoParentControl/Plasma'
OVERLAY = 'com.puffyslippers.OhNoParentControl.ChildRequest'
PREVIEW = 'com.puffyslippers.OhNoParentControl.ReminderPreview'
LOGIN = 'org.freedesktop.login1'
PROPERTIES = 'org.freedesktop.DBus.Properties'
DBUS = 'org.freedesktop.DBus'


def bus_call(bus, method, args):
    return bus.call_sync(DBUS, '/org/freedesktop/DBus', DBUS, method, args, None,
                         Gio.DBusCallFlags.NONE, 3000, None).unpack()[0]


def register(owned, bus, path, xml, handler):
    interface = Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0]
    registration = bus.register_object_with_closures2(path, interface, handler, None, None)
    owned.callback(bus.unregister_object, registration)


def start_panel(owned, harness, child):
    schemas = child / 'schemas'
    schemas.mkdir(parents=True)
    for source in (ROOT / 'child').glob('*.*js'):
        shutil.copyfile(source, child / source.name)
    for source in ('data/brand.json', 'common/oh_no_parent_control_ui/languages.json',
                   'common/oh_no_parent_control_ui/diagnostic_catalog.json',
                   'child/schemas/com.puffyslippers.oh-no-parent-control.child.gschema.xml'):
        target = schemas if source.endswith('.xml') else child
        shutil.copyfile(ROOT / source, target / source.rsplit('/', 1)[-1])
    subprocess.run(['glib-compile-schemas', str(schemas)], check=True, timeout=10)
    subprocess.run([sys.executable, str(ROOT / 'tools/export_messages.py'),
                    '--output', str(child / 'messages.json')], check=True, timeout=10)
    env = {**os.environ, 'DBUS_SESSION_BUS_ADDRESS': harness.session_bus.address,
           'DBUS_SYSTEM_BUS_ADDRESS': harness.system_bus.address, 'GSETTINGS_BACKEND': 'memory',
           'HOME': str(child), 'XDG_CONFIG_HOME': str(child / 'config')}
    log = owned.enter_context((child / 'panel.log').open('w'))
    process = subprocess.Popen(['gjs', '-m', str(child / 'plasmaService.js')],
                               env=env, stdout=log, stderr=subprocess.STDOUT)

    def reap():
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    owned.callback(reap)
    return process


def test_child_panel_follows_time_reminders_and_session_lifetime(private_service, tmp_path):
    harness = private_service
    system = harness.server
    uid = os.getuid()
    session_path = '/org/freedesktop/login1/session/c1'
    state = {'Active': GLib.Variant('b', True), 'LockedHint': GLib.Variant('b', False),
             'Remote': GLib.Variant('b', False), 'Type': GLib.Variant('s', 'wayland'),
             'User': GLib.Variant('(uo)', (uid, '/user'))}
    actions = []
    grant_end = 0
    broker = harness.broker
    broker.get_own_soft_app_lock_end = lambda caller: grant_end
    broker.get_own_notifications = lambda caller: {
        'show_in_fullscreen': False,
        'reminders': [{'id': 'save', 'unit': 'second', 'value': 15, 'text': 'Save <now>'}],
    }

    def session_info(_bus, _sender, _path, _iface, _method, args, invocation):
        if _method == 'GetSession':
            assert args.unpack() == ('auto',)
            invocation.return_value(GLib.Variant('(o)', (session_path,)))
            return
        assert args.unpack() == (LOGIN + '.Session',)
        invocation.return_value(GLib.Variant('(a{sv})', (state,)))

    def lock(value, path=session_path):
        changed = {'LockedHint': GLib.Variant('b', value)}
        if path == session_path:
            state.update(changed)
        system.emit_signal(None, path, PROPERTIES, 'PropertiesChanged',
                           GLib.Variant('(sa{sv}as)', (LOGIN + '.Session', changed, [])))

    def extension_changed():
        system.emit_signal(None, f'/org/freedesktop/Accounts/User{uid}', PROPERTIES, 'PropertiesChanged',
                           GLib.Variant('(sa{sv}as)', ('com.endlessm.ParentalControls.SessionLimits',
                                                      {}, ['ActiveExtension'])))

    def child_failures():
        return [event['fields'] for path in (tmp_path / 'logs/child').glob('????-??-??.events')
                for event in map(json.loads, path.read_text().splitlines()) if event['event'] == 'child.failure']

    def view(fullscreen=False, shown=''):
        reply = shell.call_sync(PANEL, PATH, PANEL, 'View', GLib.Variant('(sbbs)', ('42', False, fullscreen, shown)),
                                None, Gio.DBusCallFlags.NONE, 3000, None)
        return json.loads(reply.unpack()[0])

    with ExitStack() as owned:
        shell = open_bus(harness.session_bus.address)
        owned.callback(close_connection, shell)
        for bus, name in ((shell, 'org.kde.plasmashell'),
                          (system, LOGIN), (system, 'org.freedesktop.Accounts')):
            assert bus_call(bus, 'RequestName', GLib.Variant('(su)', (name, 0))) == 1
        register(owned, system, '/org/freedesktop/login1', f'''<node><interface name="{LOGIN}.Manager">
            <method name="GetSession"><arg type="s"/><arg type="o" direction="out"/></method>
            </interface></node>''', session_info)
        register(owned, system, session_path, f'''<node><interface name="{PROPERTIES}">
            <method name="GetAll"><arg type="s"/><arg type="a{{sv}}" direction="out"/></method>
            </interface></node>''', session_info)
        subscription = shell.signal_subscribe(PANEL, PANEL, 'Action', PATH, None, Gio.DBusSignalFlags.NONE,
                                               lambda *args: actions.append(args[-1].unpack()))
        owned.callback(shell.signal_unsubscribe, subscription)
        process = start_panel(owned, harness, tmp_path / 'child')
        spin_until(lambda: process.poll() is not None or
                   bus_call(shell, 'NameHasOwner', GLib.Variant('(s)', (PANEL,))))
        assert process.poll() is None, (tmp_path / 'child/panel.log').read_text()
        spin_until(lambda: view()['visible'])
        ui = UIClient('child-panel', connection=shell)
        assert ui.getText('child-remaining-time') == '00:02'
        initial = ui.getValue('child-remaining-time')
        assert 145 <= initial <= 150
        assert ('get_time_status', (uid, uid, 0)) in broker.calls
        assert ('get_own_language', (uid,)) in broker.calls
        lock(True, '/org/freedesktop/login1/session/c2')
        spin_until(lambda: view()['seconds'] < initial)
        assert broker.calls.count(('get_time_status', (uid, uid, 0))) == 1
        ui.activate('child-request-button')
        ui.activate('child-countdown-menu')
        spin_until(lambda: actions == [('42', 'request'), ('42', 'menu')])
        enabled = ui.getValue('child-countdown-animation-toggle')
        ui.setValue('child-countdown-animation-toggle', not enabled)
        assert view()['animation'] is not enabled

        assert bus_call(shell, 'RequestName', GLib.Variant('(su)', (OVERLAY, 0))) == 1
        grant_end = datetime(2026, 9, 3, tzinfo=timezone.utc).timestamp() + 14
        shell.emit_signal(None, '/com/puffyslippers/OhNoParentControl/ChildRequest',
                          OVERLAY + '1', 'CountdownChanged', None)
        spin_until(lambda: view(True)['seconds'] == 14)
        assert view(True)['reminder'] is None
        assert not ui.getElementById('child-request-button').enabled
        assert view()['label'] == '14'
        # The widget draws the reminder; it counts as visible once the widget confirms it.
        reminder = view()['reminder']
        assert reminder['body'] == 'Save <now>' and not reminder['critical'] and not reminder['visible']
        assert 0 < reminder['left'] <= reminder['total'] <= 14
        surfaces = {surface['id']: surface for surface in ui.listSurfaces()}
        assert not surfaces['child-time-notification']['visible']
        assert view(shown=reminder['id'])['reminder']['visible']
        assert ui.getSurfaceById('child-time-notification').getText(
            'child-time-notification-message') == 'Save <now>'
        assert view(True, reminder['id'])['reminder'] is None
        assert view(shown=reminder['id'])['reminder']['id'] == reminder['id']
        grant_end = 0
        assert bus_call(shell, 'ReleaseName', GLib.Variant('(s)', (OVERLAY,))) == 1
        spin_until(lambda: view()['seconds'] > 140)
        assert view()['reminder'] is None
        lock(True)
        spin_until(lambda: not view()['visible'])
        assert not ui.getElementById('child-request-button').enabled
        lock(False)
        spin_until(lambda: view()['visible'] and broker.calls.count(('prepare_own_session', (uid,))) == 2)

        # An editor's preview uses the same popup. Its call returns once the widget shows it.
        answers = []
        shell.call(PREVIEW, '/com/puffyslippers/OhNoParentControl/ReminderPreview', PREVIEW, 'PreviewLocalized',
                   GLib.Variant('(suus)', ('Draft <text>', 0, 20, 'en')), None, Gio.DBusCallFlags.NONE, 3000, None,
                   lambda bus, result: answers.append(bus.call_finish(result).unpack()))
        spin_until(lambda: view()['reminder'])
        preview = view()['reminder']
        assert preview['body'] == 'Draft <text>' and preview['critical'] and not answers
        identity = str(preview['id'])  # The widget holds it as text.
        assert view(shown=identity)['reminder']['visible']
        spin_until(lambda: answers == [(1,)])
        shell.call_sync(PANEL, PATH, PANEL, 'DismissReminder', GLib.Variant('(ss)', ('42', identity)),
                        None, Gio.DBusCallFlags.NONE, 3000, None)
        assert view()['reminder'] is None

        # A busy broker is asked again without recording a failure; other errors are recorded.
        replies = [Busy('in progress'), BackendFailure('unavailable'), TimeStatus(0, 90, 0, 90)]

        def next_status(*_args):
            reply = replies.pop(0) if len(replies) > 1 else replies[0]
            if isinstance(reply, Exception):
                raise reply
            return reply

        broker.behaviors['get_time_status'] = next_status
        extension_changed()
        spin_until(lambda: len(replies) == 2)
        assert view()['visible']
        spin_until(lambda: 80 < view()['seconds'] <= 90, timeout=8)
        assert [(event['operation'], event['category']) for event in child_failures()] == [
            ('countdown-refresh', 'backend-failure')]

        broker.behaviors['get_time_status'] = TimeStatus(0, 0, 0, 0)
        extension_changed()
        spin_until(lambda: not view()['visible'])
        assert ui.getValue('child-remaining-time') == 0
        shell.call_sync(PANEL, PATH, PANEL, 'Detach', GLib.Variant('(s)', ('42',)),
                        None, Gio.DBusCallFlags.NONE, 3000, None)
        assert process.wait(timeout=5) == 0
