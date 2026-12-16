"""Cooperate with GNOME's public logout protocol before exiting the station,
and record when the station's session loses or regains the display."""

from gi.repository import Gio, GLib
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, operation_scope, record_exception

LOG = get_logger('kiosk')

NAME = 'org.gnome.SessionManager'
PATH = '/org/gnome/SessionManager'
CLIENT = NAME + '.ClientPrivate'
DISPLAY = 'org.freedesktop.DisplayManager'
LOGIN1 = 'org.freedesktop.login1'
GREETER_TIMEOUT_MS = 10000


class KioskLogout:
    def __init__(self, application):
        self._application = application
        self._connection = None
        self._subscription = self._deadline = 0
        self._requested = self._started = self._closed = False
        self._client = None
        self._registering = False

    def prepare(self):
        """Register while the form is idle, without requesting session exit."""
        if self._closed or self._client is not None or self._registering:
            return
        try:
            self._connection = self._application.get_dbus_connection()
            if self._connection is None:
                self._record('connection', 'unavailable')
                if self._started:
                    self._finish()
                return
            self._registering = True
            self._call(PATH, NAME, 'RegisterClient', GLib.Variant('(ss)', (
                self._application.get_application_id(), '')), '(o)', self._registered)
        except Exception as error:
            self._record('register-dispatch', 'failed', error)
            self._registering = False
            if self._started:
                self._finish()

    def begin(self, activity=None):
        if self._requested or self._closed:
            return
        self._requested = True
        if activity is None:
            self._logout()
            return
        # Escape can arrive before logind has resolved the station's display.
        self._deadline = GLib.timeout_add(GREETER_TIMEOUT_MS, self._greeter_timeout)
        activity.when_ready(self._show_greeter)

    def _show_greeter(self, proxy):
        if self._closed or self._started:
            return
        try:
            if proxy is None:
                self._record('greeter', 'unavailable')
            elif proxy.get_cached_property('Active').unpack():
                service = proxy.get_cached_property('Service').unpack()
                seat, _path = proxy.get_cached_property('Seat').unpack()
                if service in ('sddm', 'plasmalogin') and seat.startswith('seat'):
                    proxy.get_connection().call(
                        LOGIN1, '/org/freedesktop/login1', LOGIN1 + '.Manager', 'ListSessions',
                        None, GLib.VariantType.new('(a(susso))'), Gio.DBusCallFlags.NO_AUTO_START,
                        3000, None, self._sessions_ready, (proxy, service, seat))
                    return
        except Exception as error:
            self._record('greeter', 'failed', error)
        self._logout()

    def _sessions_ready(self, connection, result, context):
        if self._closed or self._started:
            return
        proxy, service, seat = context
        try:
            sessions, = connection.call_finish(result).unpack()
            # With no other desktop the manager starts its own greeter on
            # logout. Starting one early can strand the next desktop behind it.
            others = [path for _, _, name, location, path in sessions
                      if location == seat and name != service and path != proxy.get_object_path()]
            if not others or not proxy.get_cached_property('Active').unpack():
                self._logout()
                return
            # Both managers can keep the outgoing greeter alive for five
            # seconds. SwitchToGreeter would reuse it just before it exits.
            if any(name == service and location == seat for _, _, name, location, _ in sessions):
                GLib.timeout_add(200, self._show_greeter, proxy)
                return
            self._check_desktop(connection, context, others)
            return
        except Exception as error:
            self._record('greeter', 'failed', error)
        self._logout()

    def _check_desktop(self, connection, context, others):
        connection.call(
            LOGIN1, others.pop(), 'org.freedesktop.DBus.Properties', 'GetAll',
            GLib.Variant('(s)', (LOGIN1 + '.Session',)), GLib.VariantType.new('(a{sv})'),
            Gio.DBusCallFlags.NO_AUTO_START, 3000, None, self._desktop_ready, (context, others))

    def _desktop_ready(self, connection, result, data):
        if self._closed or self._started:
            return
        context, others = data
        proxy, service, seat = context
        try:
            properties, = connection.call_finish(result).unpack()
            if not proxy.get_cached_property('Active').unpack():
                self._logout()
                return
            # A console login or a lingering record from a closed desktop
            # is not a display the manager can bring back to the foreground.
            if (properties['Service'] in (service, service + '-autologin')
                    and properties['Class'] == 'user' and not properties['Remote']
                    and properties['Type'] in ('wayland', 'x11')
                    and properties['State'] == 'online'):
                connection.call(
                    DISPLAY, '/org/freedesktop/DisplayManager/Seat' + seat[4:],
                    DISPLAY + '.Seat', 'SwitchToGreeter', None, GLib.VariantType.new('()'),
                    Gio.DBusCallFlags.NO_AUTO_START, 5000, None, self._greeter_reply,
                    proxy if service == 'sddm' else None)
                return
            if others:
                self._check_desktop(connection, context, others)
                return
        except Exception as error:
            self._record('greeter', 'failed', error)
        self._logout()

    def _greeter_reply(self, connection, result, station):
        if self._closed or self._started:
            return
        try:
            connection.call_finish(result)
            if station is not None:
                # Ubuntu's SDDM resets the foreground VT on logout. Have
                # Xorg release it normally first, so SDDM resets the exiting
                # station and can then return to the greeter it just added.
                connection.call(
                    LOGIN1, station.get_object_path(), LOGIN1 + '.Session', 'Activate',
                    None, GLib.VariantType.new('()'), Gio.DBusCallFlags.NO_AUTO_START,
                    3000, None, self._station_reply, station)
                return
        except Exception as error:
            self._record('greeter', 'failed', error)
        self._logout()

    def _station_reply(self, connection, result, station):
        if self._closed or self._started:
            return
        try:
            connection.call_finish(result)
            self._wait_active(station)
            return
        except Exception as error:
            self._record('greeter', 'failed', error)
        self._logout()

    def _wait_active(self, station):
        if self._closed or self._started:
            return
        active = station.get_cached_property('Active')
        if active is not None and not active.unpack():
            GLib.timeout_add(50, self._wait_active, station)
            return
        self._logout()

    def _greeter_timeout(self):
        self._deadline = 0
        self._record('greeter', 'timeout')
        self._logout()
        return GLib.SOURCE_REMOVE

    def _logout(self):
        if self._started or self._closed:
            return
        if self._deadline:
            GLib.source_remove(self._deadline)
        self._started = True
        # OnSuccess on the app unit remains the fallback. Bound the extra
        # handoff time if the manager is missing, unresponsive or shutting down.
        self._deadline = GLib.timeout_add(750, self._expired)
        if self._client is not None:
            self._request_logout()
        else:
            self.prepare()

    def _call(self, path, interface, method, parameters, signature, completed):
        self._connection.call(NAME, path, interface, method, parameters,
            GLib.VariantType.new(signature), Gio.DBusCallFlags.NO_AUTO_START,
            750, None, completed)

    def _registered(self, connection, result):
        if self._closed:
            return
        self._registering = False
        try:
            self._client, = connection.call_finish(result).unpack()
            self._subscription = connection.signal_subscribe(
                NAME, CLIENT, None, self._client, None, Gio.DBusSignalFlags.NONE,
                self._signal)
            # Keep this client alive to acknowledge QueryEndSession. Exiting
            # first leaves a clientless manager waiting for its one-second
            # query timer before it can return the display to GDM.
            if self._started:
                self._request_logout()
        except Exception as error:
            self._record('register-reply', 'failed', error)
            if self._started:
                self._finish()

    def _request_logout(self):
        try:
            self._call(PATH, NAME, 'Logout', GLib.Variant('(u)', (2,)),
                       '()', lambda connection, result: self._reply(connection, result, 'logout-reply'))
        except Exception as error:
            self._record('logout-dispatch', 'failed', error)
            self._finish()

    def _signal(self, _connection, _sender, _path, _interface, signal, _parameters):
        if self._closed:
            return
        if signal == 'Stop' or (signal == 'CancelEndSession' and self._started):
            self._finish()
        elif signal in ('QueryEndSession', 'EndSession'):
            try:
                self._call(self._client, CLIENT, 'EndSessionResponse',
                           GLib.Variant('(bs)', (True, '')), '()',
                           lambda connection, result: self._reply(connection, result, 'response-reply'))
            except Exception as error:
                self._record('response-dispatch', 'failed', error)
                self._finish()

    def _reply(self, connection, result, stage):
        if not self._closed:
            try:
                connection.call_finish(result)
            except Exception as error:
                self._record(stage, 'failed', error)
                self._finish()

    def _expired(self):
        self._deadline = 0
        if not self._closed:
            self._record('deadline', 'timeout')
        self._finish()
        return GLib.SOURCE_REMOVE

    def _record(self, stage, outcome, error=None):
        try:
            LOG.warning('kiosk.logout-fallback', stage=stage, outcome=outcome,
                        requested=self._requested)
            if error is not None:
                record_exception(error)
        except Exception:
            # Logging cannot delay the existing 750 ms fallback or logout.
            pass

    def _finish(self):
        if not self._closed:
            self.close()
            self._application.quit()

    def close(self):
        self._closed = True
        if self._subscription:
            self._connection.signal_unsubscribe(self._subscription)
            self._subscription = 0
        if self._deadline:
            GLib.source_remove(self._deadline)
            self._deadline = 0


class SessionActivity:
    """Observe the station's logind session and supply it for sign-out."""

    def __init__(self):
        self._cancellable = Gio.Cancellable()
        self._proxy = None
        self._handler = 0
        self._state = None
        self._ready = None
        Gio.bus_get(Gio.BusType.SYSTEM, self._cancellable, self._bus_ready)

    def when_ready(self, callback):
        if self._state is None:
            self._ready = callback
        else:
            callback(self._proxy)

    def _bus_ready(self, _source, result):
        try:
            bus = Gio.bus_get_finish(result)
            # The app runs as a user service, outside the session; logind's
            # Display property names the user's graphical session.
            bus.call(LOGIN1, '/org/freedesktop/login1/user/self', 'org.freedesktop.DBus.Properties',
                     'Get', GLib.Variant('(ss)', (LOGIN1 + '.User', 'Display')),
                     GLib.VariantType.new('(v)'), Gio.DBusCallFlags.NONE, 5000,
                     self._cancellable, self._display_found)
        except Exception:
            self._unavailable()

    def _display_found(self, bus, result):
        try:
            (_session_id, path), = bus.call_finish(result).unpack()
            if path == '/':
                raise ValueError('no graphical session')
            Gio.DBusProxy.new(bus, Gio.DBusProxyFlags.NONE, None, LOGIN1, path,
                              LOGIN1 + '.Session', self._cancellable, self._proxy_ready)
        except Exception:
            self._unavailable()

    def _proxy_ready(self, _source, result):
        try:
            self._proxy = Gio.DBusProxy.new_finish(result)
            self._handler = self._proxy.connect('g-properties-changed', lambda *_: self._observe())
            self._observe()
        except Exception:
            self._unavailable()

    def _observe(self):
        value = self._proxy.get_cached_property('Active')
        self._record('unavailable' if value is None else 'active' if value.unpack() else 'inactive')

    def _unavailable(self):
        if not self._cancellable.is_cancelled():
            self._record('unavailable')

    def _record(self, state):
        if state != self._state:
            self._state = state
            self._log(state)
            if self._ready is not None:
                callback, self._ready = self._ready, None
                callback(self._proxy)

    @staticmethod
    @operation_scope
    def _log(state):
        # A separate operation keeps active -> inactive -> active in storage.
        try:
            LOG.info('kiosk.session-active', state=state)
        except Exception:
            pass

    def close(self):
        self._ready = None
        self._cancellable.cancel()
        if self._handler:
            self._proxy.disconnect(self._handler)
            self._handler = 0
