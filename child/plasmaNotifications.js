import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import {REMINDER_POPUP_SECONDS, ReminderSchedule, currentReminder, observeReminder,
    reminderSeconds, reminderText} from './notificationLogic.mjs';
import {readNotificationPreferences} from './notificationSettings.js';
import {ReminderPreview} from './reminderPreview.js';
import {logInfo} from './logger.js';

const BUS = 'org.freedesktop.Notifications';
const PATH = '/org/freedesktop/Notifications';
const ICON = 'com.puffyslippers.OhNoParentControl';
const DESKTOP_ENTRY = `${ICON}.ChildRequest`;
const DUPLICATE_ERROR = `${BUS}.Error.ExcessNotificationGeneration`;

/** Deliver the shared reminder decisions through Plasma's native notification server. */
export class PlasmaNotifications {
    constructor(title, translations, onError, changed, openPreferences, connection = Gio.DBus.session) {
        this.title = title;
        this.translations = translations;
        this.onError = onError;
        this.changed = changed;
        this.openPreferences = openPreferences;
        this.schedule = new ReminderSchedule();
        this.preferences = null;
        this.lastDelivery = null;
        this.deliveryGeneration = GLib.uuid_string_random();
        this._cancellable = new Gio.Cancellable();
        this._connection = connection;
        this._owner = null;
        this._banner = null;
        this._fullscreen = false;
        this._closed = false;
        this._pending = false;
        this._signals = this._connection.signal_subscribe(BUS, BUS, null, PATH, null,
            Gio.DBusSignalFlags.NONE, (_connection, sender, _path, _interface, name, args) =>
                this._handleSignal(sender, name, args));
        this._watch = Gio.bus_watch_name_on_connection(this._connection, BUS, Gio.BusNameWatcherFlags.NONE,
            (_connection, _name, owner) => this._setOwner(owner), () => this._setOwner(null));
    }

    get current() { return this._banner?.reminder ? this._banner : null; }

    createPreview(canShow) {
        return new ReminderPreview(this.translations, canShow, (body, seconds, translations, onClosed) => {
            if (!this._owner || this._closed) throw new Error('Notification service unavailable');
            return this._showBanner(body, seconds, 'critical', translations, null, canShow, onClosed);
        }, this._connection);
    }

    refresh() {
        if (this._closed || this._pending) return;
        this._pending = true;
        readNotificationPreferences(this._cancellable, preferences => {
            this._pending = false;
            if (this._closed) return;
            this.schedule.retainThresholds(this.preferences?.reminders ?? [], preferences.reminders);
            this.preferences = preferences;
            logInfo('child.reminder-settings', {count: preferences.reminders.length,
                fullscreen: preferences.show_in_fullscreen});
            const current = this.current;
            if (current) {
                const saved = currentReminder(preferences, current.reminder);
                if (!saved) this._dismiss(current);
                else {
                    current.urgency = preferences.show_in_fullscreen ? 'critical' : 'high';
                    this._updateBanner(current, current.seconds);
                }
            }
            this.changed?.();
        }, error => {
            this._pending = false;
            // Keep the last verified preferences on read failure.
            if (!this._closed) this.onError?.(error, 'reminder-settings');
        });
    }

    update(remaining, active, softApp = false, fullscreen = false) {
        if (this._closed) return;
        this._fullscreen = fullscreen;
        const {clear, reminder} = this.schedule.sample(this.preferences?.reminders, remaining, active, softApp);
        // A preview can be available without an active countdown. Its session
        // guard still closes it on lock or desktop deactivation.
        if (this._banner && (this.current ? clear : !this._banner.canShow())) this._dismiss(this._banner);
        try {
            if (reminder) {
                const critical = this.preferences.show_in_fullscreen;
                logInfo('child.reminder-trigger', {threshold: reminderSeconds(reminder), remaining, critical});
                this._showBanner(reminderText(reminder, this.translations, softApp, remaining), remaining,
                    critical ? 'critical' : 'high', this.translations, reminder);
            } else if (this.current) {
                this._updateBanner(this.current, remaining);
            }
        } catch (error) {
            if (this._banner) this._dismiss(this._banner);
            this.onError?.(error, 'reminder-render');
        }
    }

    nextDelay(remaining, fallback) {
        return this.schedule.nextDelay(this.preferences?.reminders ?? [], remaining, fallback,
            this.current?.reminder);
    }

    observeCurrent(visible = this.current?.visible ?? false) {
        return observeReminder(this.current, visible);
    }

    _showBanner(body, seconds, urgency, translations, reminder, canShow = null, onClosed = null) {
        if (this._banner) this._dismiss(this._banner);
        const banner = {
            id: GLib.uuid_string_random(), reminder, seconds, urgency, translations, canShow, onClosed, body,
            notification: {title: this.title, body},
            softApp: Boolean(reminder && this.schedule.softApp),
            visible: false, native: null, pending: false, activationToken: null,
            autoClose: seconds >= 60, timer: 0, retry: 0, expiresAt: null,
            remainingUntil: GLib.get_monotonic_time() + seconds * 1_000_000,
            isFullscreen: () => this._fullscreen,
            dismiss: () => this._dismiss(banner),
            preferences: () => this._preferences(banner),
            countdown: () => this._countdown(banner),
        };
        if (!reminder) banner.ready = new Promise((resolve, reject) => {
            banner.delivered = resolve;
            banner.failed = reject;
        });
        this._banner = banner;
        if (reminder) this.lastDelivery = {...this.observeCurrent(),
            sequence: (this.lastDelivery?.sequence ?? 0) + 1, monotonic_us: GLib.get_monotonic_time()};
        try {
            this._syncNative(banner);
        } catch (error) {
            this._renderFailed(banner, error);
        }
        return banner;
    }

    _updateBanner(banner, seconds) {
        banner.seconds = seconds;
        banner.remainingUntil = GLib.get_monotonic_time() + seconds * 1_000_000;
        banner.body = reminderText(banner.reminder, this.translations, banner.softApp, seconds);
        this._syncNative(banner);
    }

    _countdown(banner) {
        const deadline = banner.autoClose ? banner.expiresAt : banner.remainingUntil;
        return deadline === null || banner.seconds === 0 ? null :
            Math.max(0, Math.ceil((deadline - GLib.get_monotonic_time()) / 1_000_000));
    }

    _suppressed(banner) {
        return (banner.urgency === 'high' && this._fullscreen) || (banner.canShow && !banner.canShow());
    }

    _syncNative(banner, allowRetry = true) {
        if (this._banner !== banner) return;
        if (this._suppressed(banner)) {
            this._withdraw(banner);
            return;
        }
        const owner = this._owner;
        if (!owner || banner.pending || banner.retry) return;
        const {body, urgency, translations} = banner;
        const actions = ['preferences', translations.text('PREFERENCES'), 'dismiss', translations.text('DISMISS')];
        const content = JSON.stringify([body, urgency, actions]);
        const previous = banner.native;
        if (previous?.content === content) return;
        const hints = {
            'desktop-entry': new GLib.Variant('s', DESKTOP_ENTRY),
            'x-kde-xdgTokenAppId': new GLib.Variant('s', DESKTOP_ENTRY),
            transient: new GLib.Variant('b', true),
            urgency: new GLib.Variant('y', urgency === 'critical' ? 2 : 1),
        };
        if (!banner.reminder) hints['x-kde-user-action-feedback'] = new GLib.Variant('b', true);
        // Plasma applies markup to bodies and ignores timeout for Critical
        // notifications. Keep literal text and own the single expiry timer.
        const args = new GLib.Variant('(susssasa{sv}i)', [this.title, previous?.id ?? 0, ICON,
            this.title, GLib.markup_escape_text(body, -1), actions, hints, 0]);
        banner.pending = true;
        this._connection.call(owner, PATH, BUS, 'Notify', args, new GLib.VariantType('(u)'),
            Gio.DBusCallFlags.NONE, 3000, null, (connection, result) => {
                banner.pending = false;
                const current = this._banner === banner;
                try {
                    const [id] = connection.call_finish(result).deep_unpack();
                    if (!id) throw new Error('Notification ID unavailable');
                    if (!current || owner !== this._owner || banner.native !== previous || this._suppressed(banner)) {
                        this._closeNative({owner, id});
                    } else {
                        this._delivered(banner, {owner, id, content}, body);
                    }
                    if (current) this._syncNative(banner);
                } catch (error) {
                    if (this._banner !== banner) return;
                    if (owner !== this._owner && this._owner !== null) this._syncNative(banner);
                    else if (allowRetry && error instanceof GLib.Error &&
                        Gio.DBusError.get_remote_error(error) === DUPLICATE_ERROR) {
                        // Plasma rate-limits identical requests within one second,
                        // including a quick reappearance after fullscreen changes.
                        banner.retry = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1000, () => {
                            banner.retry = 0;
                            try { this._syncNative(banner, false); }
                            catch (retryError) { this._renderFailed(banner, retryError); }
                            return GLib.SOURCE_REMOVE;
                        });
                    } else this._renderFailed(banner, error);
                }
            });
    }

    _delivered(banner, native, body) {
        banner.native = native;
        banner.notification.body = body;
        banner.visible = true;
        if (banner.autoClose && banner.expiresAt === null) {
            banner.expiresAt = GLib.get_monotonic_time() + REMINDER_POPUP_SECONDS * 1_000_000;
            banner.timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, REMINDER_POPUP_SECONDS * 1000, () => {
                banner.timer = 0;
                this._dismiss(banner);
                this.changed?.();
                return GLib.SOURCE_REMOVE;
            });
        }
        if (this.current === banner && !this.lastDelivery.visible) this.lastDelivery = {...this.lastDelivery,
            ...this.observeCurrent(), monotonic_us: GLib.get_monotonic_time()};
        banner.delivered?.();
        banner.delivered = banner.failed = null;
        this.changed?.();
    }

    _setOwner(owner) {
        if (this._closed || this._owner === owner) return;
        this._owner = owner;
        const banner = this._banner;
        if (!banner) return;
        try {
            this._withdraw(banner);
            this._syncNative(banner);
        } catch (error) {
            this._renderFailed(banner, error);
        }
    }

    _handleSignal(sender, name, args) {
        const banner = this._banner;
        if (!banner?.native || sender !== banner.native.owner) return;
        const [id, detail] = args.deep_unpack();
        if (id !== banner.native.id) return;
        if (name === 'NotificationClosed') {
            banner.native = null;
            this._dismiss(banner);
            this.changed?.();
        } else if (name === 'ActivationToken') {
            banner.activationToken = detail;
        } else if (name === 'ActionInvoked' && banner.visible && !this._suppressed(banner)) {
            if (detail === 'preferences') this._preferences(banner);
            else if (detail === 'dismiss') this._dismiss(banner);
        }
    }

    _preferences(banner) {
        if (this._banner !== banner || !banner.visible || this._suppressed(banner)) return;
        const token = banner.activationToken;
        this._dismiss(banner);
        this.openPreferences?.(token);
    }

    _closeNative({owner, id}) {
        this._connection.call(owner, PATH, BUS, 'CloseNotification', new GLib.Variant('(u)', [id]),
            null, Gio.DBusCallFlags.NONE, 3000, null, (connection, result) => {
                // The desktop may have already closed the banner or exited.
                try { connection.call_finish(result); } catch (_error) { /* already gone */ }
            });
    }

    _withdraw(banner) {
        const native = banner.native;
        banner.native = null;
        banner.visible = false;
        banner.activationToken = null;
        if (native) this._closeNative(native);
    }

    _dismiss(banner, error = null) {
        if (this._banner !== banner) return;
        this._banner = null;
        this._withdraw(banner);
        if (banner.timer) GLib.source_remove(banner.timer);
        if (banner.retry) GLib.source_remove(banner.retry);
        banner.failed?.(error ?? new Error('Preview was closed'));
        banner.onClosed?.();
    }

    _renderFailed(banner, error) {
        this._dismiss(banner, error);
        this.onError?.(error, 'reminder-render');
        this.changed?.();
    }

    close() {
        if (this._closed) return;
        this._closed = true;
        this._cancellable.cancel();
        Gio.bus_unwatch_name(this._watch);
        this._connection.signal_unsubscribe(this._signals);
        if (this._banner) this._dismiss(this._banner);
        this.lastDelivery = null;
    }
}
