// The widget's session-bus controller shares the installed JS catalogue,
// settings and Application UI transport with GNOME. No Shell imports.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {ChildApplicationUi} from './applicationUi.js';
import {PanelApplicationUiAdapter} from './panelApplicationUiAdapter.js';
import {appName} from './branding.js';
import {recordChildFailure} from './errorHandler.js';
import {formatRemainingTime, remainingSeconds, softAppDeadline, timeUntilLock} from './indicatorLogic.mjs';
import {TranslationContext} from './localization.js';
import {OVERLAY_BUS_NAME, OVERLAY_OBJECT_PATH} from './overlayRefresh.js';
import {PlasmaNotifications} from './plasmaNotifications.js';
import {prepareOwnSession} from './sessionPreparationClient.js';
import {queryOwnSoftAppLock} from './timeCalculationClient.js';

const SERVICE = 'com.puffyslippers.OhNoParentControl.Plasma';
const PATH = '/com/puffyslippers/OhNoParentControl/Plasma';
const BROKER = 'com.puffyslippers.OhNoParentControl1';
const BROKER_PATH = '/com/puffyslippers/OhNoParentControl1';
const LOGIN = 'org.freedesktop.login1';
const PROPERTIES = 'org.freedesktop.DBus.Properties';
const ANIMATION = 'one-minute-countdown-animation';
const XML = `<node><interface name="${SERVICE}">
    <method name="View"><arg type="s" direction="in"/><arg type="b" direction="in"/>
        <arg type="b" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="out"/></method>
    <method name="SetAnimation"><arg type="s" direction="in"/><arg type="b" direction="in"/></method>
    <method name="DismissReminder"><arg type="s" direction="in"/><arg type="s" direction="in"/></method>
    <method name="Detach"><arg type="s" direction="in"/></method>
    <signal name="Changed"/>
    <signal name="Action"><arg type="s"/><arg type="s"/></signal>
</interface></node>`;

function systemCall(name, path, iface, method, args, reply) {
    return new Promise((resolve, reject) => {
        Gio.DBus.system.call(name, path, iface, method, args, new GLib.VariantType(reply),
            Gio.DBusCallFlags.NONE, 5000, null, (bus, result) => {
                try { resolve(bus.call_finish(result).deepUnpack()); }
                catch (error) { reject(error); }
            });
    });
}

// The panel retries these broker calls after two seconds. Busy only means
// another transaction is running, so it is not a failure to record.
function recordRetriedFailure(error, operation) {
    if (!(error instanceof GLib.Error) ||
        Gio.DBusError.get_remote_error(error) !== `${BROKER}.Error.Busy`)
        recordChildFailure(error, operation);
}

class PlasmaApplicationUi extends PanelApplicationUiAdapter {
    _state() {
        const panel = this._indicator;
        const available = Boolean(panel?.attached);
        const visible = available && panel.active && panel.view.visible;
        return {available, visible, enabled: visible && !panel.overlay};
    }

    _notificationVisible(current) {
        return this._indicator.active && current.visible;
    }

    _remainingSeconds() {
        return this._indicator.view.seconds;
    }

    _controls() {
        const panel = this._indicator;
        return {
            description: panel.view.description,
            requestText: () => panel.view.request,
            request: () => panel.action('request'),
            label: () => panel.view.label,
            tooltip: () => panel.view.tooltip,
            openMenu: () => panel.action('menu'),
            animationText: () => panel.view.animationText,
            animationEnabled: () => panel.settings.get_boolean(ANIMATION),
            setAnimation: value => panel.setAnimation(value),
            writable: panel.settings.is_writable(ANIMATION),
        };
    }
}

export class PlasmaPanel {
    constructor(owner, title, settings, translations, quit) {
        this.owner = owner;
        this.settings = settings;
        this.translations = translations;
        this.quit = quit;
        this.uid = Gio.Credentials.new().get_unix_user();
        this.lastView = GLib.get_monotonic_time();
        this.view = {visible: false, seconds: 0};
        this.active = false;
        this.deadline = this.softEnd = this.nextRefresh = 0;
        this.sessionCheck = 0;
        this.revision = 0;
        this.subscriptions = [];
        this.exported = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this.exported.export(Gio.DBus.session, PATH);
        this._notifications = new PlasmaNotifications(title, translations, recordChildFailure,
            () => this.changed(), () => this.action('preferences'));
        try {
            this.preview = this._notifications.createPreview(() => this.attached && this.active);
        } catch (error) { recordChildFailure(error, 'reminder-preview'); }
        this.ui = new ChildApplicationUi(new PlasmaApplicationUi(this, this.preview));
        this.watchSession();
    }

    get attached() {
        return Boolean(this.id && GLib.get_monotonic_time() - this.lastView < 3_000_000);
    }

    watchSession() {
        const subscribe = (bus, name, iface, signal, path, arg, callback) => {
            const id = bus.signal_subscribe(name, iface, signal, path, arg, Gio.DBusSignalFlags.NONE,
                (_bus, _sender, source, _iface, _signal, params) => callback(params, source));
            this.subscriptions.push(() => bus.signal_unsubscribe(id));
        };
        // Another user's lock or switch must not restart this child's
        // reminder schedule or repeat their session-entry reconciliation.
        subscribe(Gio.DBus.system, LOGIN, PROPERTIES, 'PropertiesChanged', null, LOGIN + '.Session',
            (args, path) => {
                if (path !== this.sessionPath) return;
                const [, map, invalidated] = args.deepUnpack();
                if (['Active', 'LockedHint'].some(key => key in map || invalidated.includes(key))) {
                    if (map.LockedHint?.unpack() || map.Active?.unpack() === false) this.leave();
                    this.checkSession();
                }
            });
        subscribe(Gio.DBus.system, LOGIN, LOGIN + '.Manager', 'PrepareForSleep',
            '/org/freedesktop/login1', null, args => args.deepUnpack()[0] ? this.leave() : this.checkSession());
        subscribe(Gio.DBus.system, 'org.freedesktop.Accounts', PROPERTIES, 'PropertiesChanged',
            '/org/freedesktop/Accounts/User' + this.uid, 'com.endlessm.ParentalControls.SessionLimits',
            () => this.refresh());
        subscribe(Gio.DBus.session, OVERLAY_BUS_NAME, OVERLAY_BUS_NAME + '1', 'CountdownChanged',
            OVERLAY_OBJECT_PATH, null, () => this.refresh());
        const watch = (bus, name, appeared, lost) => {
            const id = Gio.bus_watch_name_on_connection(bus, name, Gio.BusNameWatcherFlags.NONE, appeared, lost);
            this.subscriptions.push(() => Gio.bus_unwatch_name(id));
        };
        watch(Gio.DBus.session, this.owner, null, this.quit);
        watch(Gio.DBus.session, OVERLAY_BUS_NAME, () => { this.overlay = true; }, () => {
            if (this.overlay) this.refresh(true);
            this.overlay = false;
        });
        watch(Gio.DBus.system, BROKER, () => this.refresh(true), () => { this.revision++; });
        this.checkSession();
    }

    leave() {
        this.revision++;
        this.sessionCheck++;
        this.active = false;
        this.preparation = null;
        this.deadline = this.softEnd = 0;
        this._notifications.update(0, false);
        this.changed();
    }

    async checkSession() {
        const check = ++this.sessionCheck;
        try {
            if (!this.sessionPath) {
                // A D-Bus activated process may be outside the login scope.
                // Resolve the user's graphical session to its signal path.
                const [path] = await systemCall(LOGIN, '/org/freedesktop/login1', LOGIN + '.Manager',
                    'GetSession', new GLib.Variant('(s)', ['auto']), '(o)');
                if (this.closed || this.sessionCheck !== check) return;
                this.sessionPath = path;
            }
            const [session] = await systemCall(LOGIN, this.sessionPath,
                PROPERTIES, 'GetAll', new GLib.Variant('(s)', [LOGIN + '.Session']), '(a{sv})');
            if (this.closed || this.sessionCheck !== check) return;
            if (!session.Active.unpack() || session.LockedHint.unpack() ||
                session.Remote.unpack() || session.Type.unpack() !== 'wayland' ||
                session.User.deepUnpack()[0] !== this.uid) {
                this.leave();
                return;
            }
            const entered = !this.active;
            this.active = true;
            this.refresh(entered || !this.languageLoaded || !this._notifications.preferences);
        } catch (error) {
            if (this.closed || this.sessionCheck !== check) return;
            this.sessionPath = null;
            this.leave();
            recordChildFailure(error, 'session-monitor-attach');
        }
    }

    prepare() {
        // Entry enforcement has already run. A slow follow-up must not
        // delay the balance. Discard completions from before a lock.
        if (this.preparation) return;
        const attempt = this.preparation = prepareOwnSession();
        attempt.catch(error => {
            if (this.closed || this.preparation !== attempt) return;
            this.preparation = null;
            this.nextRefresh = GLib.get_monotonic_time() + 2_000_000;
            recordRetriedFailure(error, 'session-prepare');
        });
    }

    async refresh(preferences = false) {
        if (this.closed || !this.active) return;
        this.prepare();
        if (preferences) {
            this.translations.refresh(() => {
                this.languageLoaded = true;
                this.changed();
            }, error => recordChildFailure(error, 'language'));
            this._notifications.refresh();
        }
        const revision = ++this.revision;
        if (this.pending) {
            this.again = true;
            return;
        }
        this.pending = true;
        this.nextRefresh = GLib.get_monotonic_time() + 30_000_000;
        try {
            // Anchor each deadline as its own reply arrives. Waiting for
            // the other clock must never add time to a verified balance.
            const [status, soft] = await Promise.allSettled([
                systemCall(BROKER, BROKER_PATH, BROKER, 'GetTimeStatus',
                    new GLib.Variant('(uu)', [this.uid, 0]), '(uuuu)')
                    .then(reply => GLib.get_monotonic_time() + reply[3] * 1_000_000),
                queryOwnSoftAppLock().then(seconds =>
                    softAppDeadline(this.softEnd, seconds, GLib.get_monotonic_time())),
            ]);
            if (this.closed || revision !== this.revision) return;
            if (status.status === 'fulfilled') this.deadline = status.value;
            else recordRetriedFailure(status.reason, 'countdown-refresh');
            if (soft.status === 'fulfilled') this.softEnd = soft.value;
            else recordRetriedFailure(soft.reason, 'soft-app-lock');
            if (status.status === 'rejected' || soft.status === 'rejected')
                this.nextRefresh = GLib.get_monotonic_time() + 2_000_000;
            this.changed();
        } finally {
            this.pending = false;
            if (this.again) {
                this.again = false;
                this.refresh();
            }
        }
    }

    changed() {
        if (this.attached) this.exported.emit_signal('Changed', null);
    }

    action(action) {
        this.exported.emit_signal('Action', new GLib.Variant('(ss)', [this.id, action]));
    }

    setAnimation(value) {
        if (!this.settings.set_boolean(ANIMATION, value)) return false;
        this.changed();
        return true;
    }

    ViewAsync([id, vertical, fullscreen, shown], invocation) {
        if (invocation.get_sender() !== this.owner || !/^\d{1,10}$/.test(id) ||
            (this.attached && this.id !== id)) {
            invocation.return_dbus_error(SERVICE + '.Unavailable', 'Widget unavailable');
            return;
        }
        this.id = id;
        const now = this.lastView = GLib.get_monotonic_time();
        const total = Math.max(0, remainingSeconds(this.deadline / 1e6, now / 1e6));
        const visible = this.active && total > 0;
        const {seconds, softApp} = timeUntilLock(total, this.softEnd, now);
        const text = (key, values) => this.translations.text(key, values);
        const label = vertical && seconds > 60
            ? text(seconds >= 3600 ? 'COMPACT_HOURS' : 'COMPACT_MINUTES',
                {count: Math.floor(seconds / (seconds >= 3600 ? 3600 : 60))})
            : formatRemainingTime(seconds, false);
        this.view = {visible, seconds, label, rtl: this.translations.direction === 'rtl',
            request: text('PANEL_REQUEST_TIME', {time: label}),
            description: text('PANEL_DESCRIPTION'),
            tooltip: text(softApp ? 'PANEL_GAME_TOOLTIP' : 'PANEL_TOOLTIP',
                {time: formatRemainingTime(seconds, false, true)}),
            animationText: text('COUNTDOWN_ANIMATION'),
            animation: this.settings.get_boolean(ANIMATION),
            writable: !this.overlay && this.settings.is_writable(ANIMATION)};
        this._notifications.update(seconds, visible, softApp, fullscreen);
        this._notifications.confirm(shown);
        this.view.reminder = this._notifications.view;
        invocation.return_value(new GLib.Variant('(s)', [JSON.stringify(this.view)]));
    }

    SetAnimationAsync([id, value], invocation) {
        if (invocation.get_sender() !== this.owner || this.id !== id || !this.attached ||
            !this.active || this.overlay || !this.view.visible || !this.setAnimation(value))
            invocation.return_dbus_error(SERVICE + '.Unavailable', 'Widget unavailable');
        else invocation.return_value(null);
    }

    DismissReminderAsync([id, reminder], invocation) {
        invocation.return_value(null);
        if (invocation.get_sender() === this.owner && this.id === id) this._notifications.dismiss(reminder);
    }

    DetachAsync([id], invocation) {
        invocation.return_value(null);
        if (invocation.get_sender() === this.owner && this.id === id) this.quit();
    }

    close() {
        this.closed = true;
        this.id = null;
        this.exported.unexport();
        this.ui.close();
        this.preview?.close();
        this._notifications.close();
        this.translations.closed = true;
        for (const unsubscribe of this.subscriptions) unsubscribe();
    }
}

export function runPanel() {
    const loop = new GLib.MainLoop(null, false);
    const dir = Gio.File.new_for_uri(import.meta.url).get_parent();
    const path = dir.get_path();
    const schema = Gio.SettingsSchemaSource.new_from_directory(path + '/schemas',
        Gio.SettingsSchemaSource.get_default(), false).lookup('com.puffyslippers.oh-no-parent-control.child', false);
    const [owner] = Gio.DBus.session.call_sync('org.freedesktop.DBus', '/org/freedesktop/DBus',
        'org.freedesktop.DBus', 'GetNameOwner', new GLib.Variant('(s)', ['org.kde.plasmashell']),
        new GLib.VariantType('(s)'), Gio.DBusCallFlags.NONE, 3000, null).deepUnpack();
    const panel = new PlasmaPanel(owner, appName({dir, path}), new Gio.Settings({settings_schema: schema}),
        new TranslationContext(path), () => loop.quit());
    const name = Gio.bus_own_name_on_connection(Gio.DBus.session, SERVICE, Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
        null, () => loop.quit());
    // A crashed or removed applet cannot leave a polling daemon behind.
    const timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
        const now = GLib.get_monotonic_time();
        if (now - panel.lastView > 5_000_000) loop.quit();
        else if (now >= panel.nextRefresh && !panel.pending) {
            panel.nextRefresh = now + 5_000_000;
            panel.checkSession();
        }
        return GLib.SOURCE_CONTINUE;
    });
    try { loop.run(); }
    finally {
        GLib.source_remove(timer);
        Gio.bus_unown_name(name);
        panel.close();
    }
}
