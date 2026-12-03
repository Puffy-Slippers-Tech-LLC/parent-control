"""Cooperate with GNOME's public logout protocol before exiting the station,
and record when the station's session loses or regains the display."""

from gi.repository import Gio, GLib
from common.oh_no_parent_control_ui.diagnostic_events import get_logger, operation_scope, record_exception

LOG = get_logger('kiosk')

NAME = 'org.gnome.SessionManager'
PATH = '/org/gnome/SessionManager'
CLIENT = NAME + '.ClientPrivate'


class KioskLogout:
    def __init__(self, application):
        self._application = application
        self._connection = None
        self._subscription = self._deadline = 0
        self._started = self._closed = False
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

    def begin(self):
        if self._started or self._closed:
            return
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
                        requested=self._started)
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


LOGIN1 = 'org.freedesktop.login1'


class SessionActivity:
    """Record logind's Active flag for the station's session; observation only."""

    def __init__(self):
        self._cancellable = Gio.Cancellable()
        self._proxy = None
        self._handler = 0
        self._state = None
        Gio.bus_get(Gio.BusType.SYSTEM, self._cancellable, self._bus_ready)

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

    @staticmethod
    @operation_scope
    def _log(state):
        # A separate operation keeps active -> inactive -> active in storage.
        try:
            LOG.info('kiosk.session-active', state=state)
        except Exception:
            pass

    def close(self):
        self._cancellable.cancel()
        if self._handler:
            self._proxy.disconnect(self._handler)
            self._handler = 0
