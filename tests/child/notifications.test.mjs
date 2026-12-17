import assert from 'node:assert/strict';
import test from 'node:test';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {REMINDER_POPUP_SECONDS, ReminderSchedule, currentReminder, notificationPreferences,
    observeReminder, reminderSeconds, reminderText} from '../../child/notificationLogic.mjs';
import {createIndicator, loadPanelAdapter} from './support/indicator.mjs';
import {diagnosticEnvelope} from '../../child/diagnosticEvents.mjs';
import {displayState} from '../../child/indicatorLogic.mjs';

// All state is private to each test: no Shell, sockets, processes or files written.
const reminders = [
    {id: 'ten', value: 10, unit: 'minute', text: ''},
    {id: 'five', value: 5, unit: 'minute', text: ''},
    {id: 'one', value: 1, unit: 'minute', text: ''},
    {id: 'seconds', value: 15, unit: 'second', text: ''},
];
const translations = {text: (key, values) => key === 'TIME_REMAINING_NOTIFICATION'
    ? `${values.time} left` : key === 'TIME_REMAINING_SAVE_GAMES_NOTIFICATION'
        ? `${values.time} left, save your games!`
        : key === 'TIME_REMAINING_GAMES_NOTIFICATION' ? `${values.time} left for games`
        : key === 'COMPACT_SECONDS' ? `${values.count}s`
        : key === 'PREFERENCES' ? 'Preferences' : key === 'DISMISS' ? 'Dismiss'
        : `${values.count} ${key === 'MINUTE_COUNT' ? 'minute' : 'second'}${values.count === 1 ? '' : 's'}`};

test('thresholds are deduplicated and rearmed by renewed usable time', () => {
    const schedule = new ReminderSchedule();
    const delivered = [];
    for (const remaining of [601, 600, 600, 601, 600, 599, 301, 300, 61, 60, 16, 15, 14, 0]) {
        const reminder = schedule.update(reminders, remaining, true);
        if (reminder) delivered.push(reminder.id);
    }
    assert.deepEqual(delivered, ['ten', 'five', 'one', 'seconds']);
    assert.equal(schedule.update(reminders, 180, true), null);
    assert.equal(schedule.update(reminders, 60, true).id, 'one');
});

test('startup, missed ticks, empty configuration and locked samples do not flood notifications', () => {
    assert.equal(new ReminderSchedule().update(reminders, 44, true), null);
    assert.equal(new ReminderSchedule().update(reminders, 60, true).id, 'one');
    const schedule = new ReminderSchedule();
    schedule.update(reminders, 700, true);
    assert.equal(schedule.update(reminders, 14, true).id, 'seconds');
    assert.equal(schedule.update(reminders, 13, true), null);
    assert.equal(schedule.update(reminders, 60, false), null);
    assert.equal(schedule.update([], 15, true), null);
});

test('custom minute/second thresholds schedule earlier ticks and literal custom text bypasses translation', () => {
    const schedule = new ReminderSchedule();
    const custom = {id: 'custom', value: 75, unit: 'second', text: ''};
    assert.equal(reminderSeconds(custom), 75);
    assert.equal(schedule.nextDelay([custom], 90, 30), 15);
    assert.equal(schedule.nextDelay([custom], 75, 15), 15);
    assert.equal(reminderText(custom, translations), '75 seconds left');
    assert.equal(reminderText({...custom, unit: 'minute', value: 15, text: '\t\n\u2003'}, translations),
        '15 minutes left');
    assert.equal(reminderText({...custom, text: ' <b>Save now</b> '}, {text() { assert.fail(); }}),
        ' <b>Save now</b> ');
});

test('default wording respects singulars and names game time with the strict subminute boundary', () => {
    for (const softApp of [false, true]) {
        const games = softApp ? ' for games' : '';
        assert.equal(reminderText(reminders[0], translations, softApp), `10 minutes left${games}`);
        assert.equal(reminderText(reminders[2], translations, softApp), `1 minute left${games}`);
        assert.equal(reminderText({...reminders[3], value: 60}, translations, softApp), `60 seconds left${games}`);
        for (const value of [1, 15, 59]) {
            const time = `${value} second${value === 1 ? '' : 's'}`;
            assert.equal(reminderText({...reminders[3], value}, translations, softApp),
                `${time} left${softApp ? ', save your games!' : ''}`);
        }
        assert.equal(reminderText({...reminders[3], text: 'Save my work'}, translations, softApp), 'Save my work');
    }
});

function harness() {
    class SignalObject {
        constructor(params) { Object.assign(this, params); this.handlers = {}; }
        connect(name, fn) { (this.handlers[name] ??= []).push(fn); }
        connectObject(name, fn) { this.connect(name, fn); }
        destroy() { this.destroyed = true; for (const fn of this.handlers.destroy ?? []) fn(this); }
    }
    class Source extends SignalObject {
        constructor(params) {
            super(params);
            assert.deepEqual(Object.keys(params).sort(), ['icon', 'title']);
            this.policy = {showBanners: true};
            sources.push(this);
        }
        addNotification(notification) { this.notification = notification; }
        destroy() { this.notification?.destroy(); super.destroy(); }
    }
    const sources = [], errors = [], callbacks = [], cancelled = [], banners = [], chrome = [];
    const diagnostics = [];
    const catalog = JSON.parse(readFileSync(new URL(
        '../../common/oh_no_parent_control_ui/diagnostic_catalog.json', import.meta.url), 'utf8'));
    const timers = new Map();
    let now = 0, serial = 0, preferencesOpened = 0, deliverySerial = 0;
    // One pre-existing hold belongs to another Shell feature. Our banners
    // must balance only their own hold, including suppressed/error paths.
    let unredirectHolds = 1;
    const compositor = {
        disable_unredirect() { unredirectHolds++; },
        enable_unredirect() { assert.ok(unredirectHolds > 1); unredirectHolds--; },
    };
    class Actor extends SignalObject {
        constructor(params = {}) {
            super({width: 100, visible: true, ...params});
            this.children = [];
            this.clutter_text = {};
        }
        add_child(child) { this.children.push(child); child.parent = this; }
        set_style(style) { this.style = style; }
        set_request_mode(mode) { this.request_mode = mode; }
        get_style() { return this.style; }
        set_position(x, y) { this.x = x; this.y = y; }
        get_preferred_width() {
            let root = this;
            while (root.parent) root = root.parent;
            assert.ok(chrome.includes(root), 'measure themed controls only after stage attachment');
            return [this.width, this.width];
        }
        set_text_direction(value) { this.direction = value; }
        get_text_direction() { return this.direction; }
        get_transformed_position() { return [this.x ?? 0, this.y ?? 0]; }
        get_transformed_size() { return [this.width, 40]; }
        get_preferred_height() { return [20, 20]; }
        get_pango_context() { return {get_font_map: () => ({add_font_file: () => true})}; }
    }
    const file = path => ({get_path: () => path, get_parent: () => file(path + '/..'),
        get_child: name => file(path + '/' + name), query_exists: () => true});
    const sessionMode = new SignalObject({isLocked: false, isGreeter: false});
    const primaryMonitor = {index: 0, x: 0, y: 0, width: 1920, height: 1080, inFullscreen: false};
    const topWindowGroup = {};
    const layers = [{}, topWindowGroup];
    const addChrome = actor => {
        chrome.push(actor);
        if (actor.style_class === 'screen-time-reminder') banners.push(actor);
    };
    const layoutManager = new SignalObject({primaryMonitor, monitors: [primaryMonitor],
        addChrome: (actor, params) => {
            assert.equal(params.trackFullscreen, false);
            layers.splice(layers.indexOf(topWindowGroup), 0, actor);
            addChrome(actor);
        }, addTopChrome: (actor, params) => {
            assert.equal(params.trackFullscreen, false);
            layers.push(actor);
            addChrome(actor);
        }, removeChrome: actor => {
            layers.splice(layers.indexOf(actor), 1);
            chrome.splice(chrome.indexOf(actor), 1);
            if (banners.includes(actor)) banners.splice(banners.indexOf(actor), 1);
        }});
    class GLibError extends Error {
        constructor(remote) { super('private failure'); this.remote = remote; }
    }
    const context = vm.createContext({
        Gio: {DBusError: {get_remote_error: error => error.remote}, FileIcon: class {constructor(params) { Object.assign(this, params); }
                get_file() { return file(this.file); }},
            File: {new_for_path: path => path}, Cancellable: class {cancel() { cancelled.push(true); }},
            DBusCallFlags: {NONE: 0}, DBus: {system: {call: (...args) => callbacks.push(args.at(-1))}}},
        GLib: {Error: GLibError, VariantType: class {}, get_monotonic_time: () => now,
            uuid_string_random: () => `delivery-${++deliverySerial}`,
            timeout_add: (_priority, _interval, callback) => { timers.set(++serial, callback); return serial; },
            source_remove: id => timers.delete(id), SOURCE_REMOVE: false, SOURCE_CONTINUE: true},
        Clutter: {ActorAlign: {CENTER: 2, START: 1}, Orientation: {VERTICAL: 1}, BinLayout: class {},
            OffscreenRedirect: {AUTOMATIC_FOR_OPACITY: 1},
            RequestMode: {HEIGHT_FOR_WIDTH: 0, WIDTH_FOR_HEIGHT: 1},
            TextDirection: {LTR: 0, RTL: 1}},
        St: {BoxLayout: Actor, Label: Actor, Icon: Actor, Button: Actor, Widget: Actor,
            ThemeContext: {get_for_stage: () => ({scale_factor: 1})}},
        describeControl: () => {},
        logInfo: (event, fields) => diagnostics.push(JSON.parse(diagnosticEnvelope(
            catalog, event, JSON.parse(JSON.stringify(fields))))),
        global: {stage: {}, display: new SignalObject(), compositor},
        Pango: {WrapMode: {WORD_CHAR: 2}, EllipsizeMode: {NONE: 0}},
        Main: {sessionMode, layoutManager},
        MessageTray: {Source, Notification: SignalObject, Urgency: {CRITICAL: 3, HIGH: 2}, PrivacyScope: {USER: 0}},
        REMINDER_POPUP_SECONDS, ReminderSchedule, currentReminder, notificationPreferences,
        observeReminder, reminderSeconds, reminderText,
    });
    const settingsSource = readFileSync(new URL('../../child/notificationSettings.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export function readNotificationPreferences', 'function readNotificationPreferences');
    vm.runInContext(settingsSource, context);
    const bannerSource = readFileSync(new URL('../../child/reminderBanner.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export function createReminderPreview', 'function createReminderPreview')
        .replace('export function showReminderBanner', 'function showReminderBanner');
    vm.runInContext(bannerSource, context);
    const source = readFileSync(new URL('../../child/remainingTimeNotifications.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export class RemainingTimeNotifications', 'globalThis.RemainingTimeNotifications = class');
    vm.runInContext(source, context);
    const notifier = new context.RemainingTimeNotifications('Product', '/logo.png', translations,
        error => errors.push(error), () => {}, () => preferencesOpened++);
    const reply = settings => callbacks.shift()({call_finish: () => ({deep_unpack: () => [JSON.stringify(settings)]})}, {});
    const advance = milliseconds => {
        now += milliseconds * 1000;
        for (const [id, callback] of [...timers]) if (!callback()) timers.delete(id);
    };
    return {notifier, sources, errors, callbacks, cancelled, banners, chrome, layers, topWindowGroup, reply,
        advance, timers, sessionMode, layoutManager, context, diagnostics, preferencesOpened: () => preferencesOpened,
        unredirectHolds: () => unredirectHolds};
}

test('Plasma distinguishes fullscreen suppression, widget confirmation and dismissal without popup data', () => {
    const {context, diagnostics} = harness();
    const source = readFileSync(new URL('../../child/plasmaNotifications.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export class PlasmaNotifications', 'globalThis.PlasmaNotifications = class');
    vm.runInContext(source, context);
    const panel = new context.PlasmaNotifications('Private title', translations, assert.fail);
    panel.preferences = {show_in_fullscreen: false, reminders};
    panel.update(60, true, false, true);
    panel.confirm('');
    assert.equal(panel.view, null);
    panel.update(59, true);
    panel.confirm('');
    const id = panel.view.id;
    panel.confirm(id);
    panel.confirm(id);
    panel.dismiss(id);
    const states = diagnostics.filter(row => row.event === 'child.plasma-reminder');
    assert.deepEqual(states.map(row => row.fields.state), ['suppressed', 'waiting', 'shown', 'dismissed']);
    assert.ok(states.every(row => row.fields.threshold === 60 && !row.fields.critical));
    assert.ok(!JSON.stringify(states).includes(id));
    panel.close();
});

test('visible reminders hold composition through refreshes and release only their own hold', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.update(60, true);
    assert.equal(h.unredirectHolds(), 2);
    for (let remaining = 59; remaining >= 56; remaining--) {
        h.notifier.update(remaining, true);
        for (const sync of h.notifier.current.notification.handlers['notify::body']) sync();
        assert.equal(h.unredirectHolds(), 2);
    }
    h.advance(5000);
    assert.equal(h.unredirectHolds(), 1);
    h.notifier.schedule.previous = 15;
    h.notifier.present(reminders[3]);
    h.advance(6000);
    assert.equal(h.unredirectHolds(), 2);
    const old = h.notifier.current;
    h.notifier.present(reminders[3]);
    old.dismiss();
    assert.equal(h.unredirectHolds(), 2);
    h.notifier.current.dismiss();
    assert.equal(h.unredirectHolds(), 1);
    h.notifier.present(reminders[3]);
    h.notifier.close();
    assert.equal(h.unredirectHolds(), 1);
    assert.deepEqual(h.errors, []);
});

test('suppression, monitor loss, locking and construction errors balance composition holds', () => {
    const h = harness();
    const monitor = h.layoutManager.primaryMonitor;
    monitor.inFullscreen = true;
    h.notifier.preferences = {show_in_fullscreen: false, reminders};
    h.notifier.present(reminders[2]);
    const original = h.notifier.current;
    assert.equal(original.urgency, 'high');
    assert.equal(h.unredirectHolds(), 1);
    const sync = () => h.context.global.display.handlers['in-fullscreen-changed'].forEach(fn => fn());
    monitor.inFullscreen = false;
    sync();
    assert.equal(h.notifier.current, original);
    assert.equal(h.unredirectHolds(), 2);
    monitor.inFullscreen = true;
    sync();
    assert.equal(h.notifier.current, original);
    assert.equal(h.unredirectHolds(), 1);
    monitor.inFullscreen = false;
    sync();
    assert.equal(h.unredirectHolds(), 2);
    Object.assign(h.layoutManager, {primaryMonitor: null, monitors: []});
    sync();
    assert.equal(h.unredirectHolds(), 1);
    Object.assign(h.layoutManager, {primaryMonitor: monitor, monitors: [monitor]});
    sync();
    assert.equal(h.unredirectHolds(), 2);
    h.sessionMode.isLocked = true;
    sync();
    assert.equal(h.unredirectHolds(), 1);
    assert.equal(h.notifier.current, null);

    const failed = harness();
    failed.notifier.preferences = {show_in_fullscreen: true, reminders};
    failed.context.GLib.get_monotonic_time = () => { throw new Error('clock fixture failure'); };
    failed.notifier.update(60, true);
    assert.equal(failed.errors.length, 1);
    assert.equal(failed.unredirectHolds(), 1);
    assert.equal(failed.chrome.length, 0);
    assert.equal(failed.timers.size, 0);
});

test('reminder diagnostics distinguish triggering, suppression, mapping and disposal without content', () => {
    const h = harness();
    const privateText = 'private@example.test /home/private';
    h.notifier.refresh();
    h.reply({show_in_fullscreen: false, reminders: [{...reminders[2], text: privateText}]});
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.update(61, true);
    h.notifier.update(60, true);
    assert.deepEqual(h.diagnostics.map(item => item.event), [
        'child.reminder-settings', 'child.reminder-trigger', 'child.reminder-presentation']);
    assert.deepEqual(h.diagnostics[1].fields, {threshold: 60, remaining: 60, critical: false});
    assert.deepEqual(h.diagnostics.at(-1).fields, {closed: false, visible: false,
        mapped: false, fullscreen: true, critical: false, inhibited: false});
    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders: [{...reminders[2], text: privateText}]});
    const current = h.notifier.current;
    current.notification.handlers['notify::urgency'].forEach(fn => fn());
    current.card.mapped = true;
    current.card.handlers['notify::mapped'].forEach(fn => fn());
    assert.deepEqual(h.diagnostics.at(-1).fields, {closed: false, visible: true,
        mapped: true, fullscreen: true, critical: true, inhibited: true});
    const count = h.diagnostics.length;
    for (let i = 0; i < 20; i++) current.notification.handlers['notify::body'].forEach(fn => fn());
    assert.equal(h.diagnostics.length, count, 'unchanged state does not log per-tick history');
    current.dismiss();
    assert.deepEqual(h.diagnostics.at(-1).fields, {closed: true, visible: false,
        mapped: false, fullscreen: true, critical: true, inhibited: false});
    assert(!JSON.stringify(h.diagnostics).includes(privateText));
    assert(!JSON.stringify(h.diagnostics).includes('one'));
});

test('production notification uses Shell urgency, logo, literal text and owned replacement/cleanup', () => {
    const h = harness();
    h.notifier.refresh();
    h.notifier.refresh();
    assert.equal(h.callbacks.length, 1);
    h.reply({show_in_fullscreen: true, reminders});
    h.notifier.update(61, true);
    h.notifier.update(60, true);
    const first = h.sources[0];
    assert.equal(first.notification.urgency, 3);
    assert.equal(first.notification.gicon.file, '/logo.png');
    assert.equal(first.notification.useBodyMarkup, false);
    assert.equal(first.notification.body, '1 minute left');
    assert.equal(first.notification.title, '');
    assert.equal(first.icon.file, '/logo.png');
    assert.equal(first.notification.privacyScope, 0);
    h.notifier.update(16, true);
    h.notifier.update(15, true);
    assert.equal(first.destroyed, true);
    assert.equal(h.sources.length, 2);
    h.notifier.refresh();
    h.reply({show_in_fullscreen: false, reminders});
    assert.equal(h.notifier.current.notification.urgency, 2);
    assert.equal(h.notifier.current.urgency, 'high');
    h.notifier.update(14, false);
    assert.equal(h.sources[1].destroyed, true);
    assert.equal(h.notifier.current, null);
    h.notifier.close();
    h.notifier.close();
    assert.equal(h.cancelled.length, 1);
    assert.deepEqual(h.errors, []);
});

test('default banners follow the time until lock, name game time and keep custom text literal', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders: [reminders[0]]};
    h.notifier.update(601, true);
    h.notifier.update(600, true);
    h.notifier.update(540, true);
    assert.equal(h.notifier.current.notification.body, '9 minutes left');
    const totalTimeSource = h.sources[0];
    h.notifier.update(539, true, true);
    assert.equal(totalTimeSource.destroyed, true);
    const notification = h.notifier.current.notification;
    for (const [seconds, expected] of [[539, '9 minutes left for games'], [60, '1 minute left for games'],
        [59, '59 seconds left, save your games!'], [58, '58 seconds left, save your games!']]) {
        h.notifier.update(seconds, true, true);
        assert.equal(notification.body, expected);
        assert.equal(h.notifier.observeCurrent(true).soft_app, true);
        assert.equal(h.notifier.current.notification, notification);
        assert.equal(h.notifier.current.seconds, seconds);
    }
    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders: [reminders[0]]});
    assert.equal(notification.body, '58 seconds left, save your games!');
    assert.equal(h.sources.length, 2);
    h.notifier.update(1, true, true);
    assert.equal(notification.body, '1 second left, save your games!');
    h.notifier.update(0, true);
    assert.equal(h.notifier.current, null);

    const custom = {...reminders[0], text: ' <b>Save now</b> '};
    const literal = harness();
    literal.notifier.preferences = {show_in_fullscreen: true, reminders: [custom]};
    literal.notifier.update(700, true);
    literal.notifier.update(59, true, true);
    assert.equal(literal.notifier.current.notification.body, custom.text);
    assert.equal(literal.notifier.lastDelivery.soft_app, true);
});

test('second defaults schedule live ticks', () => {
    const h = harness();
    const seconds = {...reminders[3], value: 75};
    h.notifier.preferences = {show_in_fullscreen: true, reminders: [seconds]};
    h.notifier.update(75, true);
    assert.equal(h.notifier.nextDelay(75, 15), 1);
    h.notifier.update(74, true);
    assert.equal(h.notifier.current.notification.body, '74 seconds left');
    h.notifier.update(59, true);
    h.notifier.update(57, true);
    assert.equal(h.notifier.current.notification.body, '57 seconds left');
    assert.equal(h.sources.length, 1);
    h.notifier.clear();
    assert.equal(h.notifier.nextDelay(57, 30), 30);
});

test('game time that starts shows the nearest reminder at once, and total time returns rearmed', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    h.notifier.update(3600, true);
    // Game time starts with less left than two reminder times: only the nearest shows.
    h.notifier.update(200, true, true);
    assert.equal(h.sources.length, 1);
    assert.equal(h.notifier.current.reminder.id, 'five');
    assert.equal(h.notifier.current.notification.body, '4 minutes left for games');
    assert.equal(h.notifier.lastDelivery.soft_app, true);
    h.notifier.update(199, true, true);
    assert.equal(h.sources.length, 1);
    // A pause, a revocation or an approval with soft apps blocked returns to
    // total time, retires the warning and rearms.
    h.notifier.update(3598, true);
    assert.equal(h.notifier.current, null);
    assert.equal(h.notifier.schedule.delivered.size, 0);
    h.notifier.update(600, true);
    assert.equal(h.notifier.current.notification.body, '10 minutes left');
    assert.equal(h.notifier.lastDelivery.soft_app, false);
    h.notifier.update(250, true);
    assert.equal(h.notifier.current.notification.body, '5 minutes left');
    // Game time has its own warning even if total time already passed this threshold.
    h.notifier.update(200, true, true);
    assert.equal(h.notifier.current.notification.body, '4 minutes left for games');
    h.notifier.update(248, true);
    assert.equal(h.notifier.current, null);
    // Game time with only seconds left skips straight to the last reminder.
    h.notifier.update(14, true, true);
    assert.equal(h.notifier.current.reminder.id, 'seconds');
    assert.equal(h.notifier.current.notification.body, '14 seconds left, save your games!');
    // The panel holds game time at zero until the lock, with no reminder.
    h.notifier.update(0, true, true);
    assert.equal(h.notifier.current, null);
    // Total time returns after the lock and rearms the reminders.
    h.notifier.update(0, false);
    h.notifier.update(900, true);
    assert.equal(h.notifier.current, null);
    h.notifier.update(600, true);
    assert.equal(h.notifier.current.notification.body, '10 minutes left');
    assert.equal(h.sources.length, 6);
    assert.equal(h.callbacks.length, 0, 'the wording needs no broker read');
    assert.deepEqual(h.errors, []);
});

test('minute banners expire after five seconds and subminute countdowns persist until dismissed', () => {
    for (const seconds of [59, 60, 61]) {
        const h = harness();
        h.notifier.preferences = {show_in_fullscreen: true, reminders};
        h.notifier.schedule.previous = seconds;
        h.notifier.present(reminders[2]);
        const current = h.notifier.current;
        const delivered = h.notifier.lastDelivery;
        assert.equal(current.countdown(), seconds >= 60 ? 5 : seconds);
        h.advance(4900);
        assert.equal(h.notifier.current, current);
        h.advance(100);
        assert.equal(h.notifier.current, seconds >= 60 ? null : current);
        if (seconds < 60) {
            h.advance(60000);
            assert.equal(h.notifier.current, current);
            current.dismiss();
        }
        assert.equal(h.notifier.current, null);
        assert.equal(h.notifier.lastDelivery, delivered);
        assert.equal(delivered.seconds, seconds);
        assert.equal(h.banners.length, 0);
        assert.equal(h.timers.size, 0);
    }
});

test('shared countdown has one cell per second and drains whole cells against its original total', () => {
    for (const seconds of [1, 5, 15, 59, 60]) {
        const h = harness();
        h.notifier.preferences = {show_in_fullscreen: true, reminders};
        h.notifier.schedule.previous = seconds;
        h.notifier.present({...reminders[3], text: 'Save now'});
        const current = h.notifier.current;
        const countdown = current.card.children[1].children[1];
        const [track, label] = countdown.children[0].children;
        const total = seconds >= 60 ? 5 : seconds;
        assert.equal(countdown.visible, true);
        assert.equal(track.children.length, total);
        const filled = () => track.children.filter(cell => cell.children[0].visible).length;
        assert.equal(filled(), total);
        h.advance(999);
        assert.equal(filled(), total);
        h.advance(1);
        assert.equal(track.children.length, total);
        assert.equal(filled(), total - 1);
        assert.equal(label.text, `${total - 1}s`);
        if (seconds < 60 && seconds > 1) {
            // A delayed verified sample corrects the bar even with literal text.
            h.notifier.schedule.delivered = new Set(reminders.map(reminder => reminder.id));
            h.notifier.update(1, true);
            assert.equal(filled(), 1);
            assert.equal(label.text, '1s');
            assert.equal(current.notification.body, 'Save now');
            h.advance(1000);
            assert.equal(filled(), 0);
            assert.equal(h.notifier.current, current);
        }
        h.notifier.close();
        assert.equal(h.timers.size, 0);
    }
});

test('suppressed subminute countdown follows elapsed usable time before becoming visible', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: false, reminders};
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.schedule.previous = 59;
    h.notifier.present({...reminders[3], text: 'Save now'});
    const current = h.notifier.current;
    assert.equal(current.card.visible, false);
    h.advance(10000);
    h.layoutManager.primaryMonitor.inFullscreen = false;
    for (const sync of h.context.global.display.handlers['in-fullscreen-changed']) sync();
    assert.equal(current.card.visible, true);
    assert.equal(current.countdown(), 49);
    current.dismiss();
    assert.equal(h.timers.size, 0);
});

test('new banners retire previous timers and Preferences uses the shared overlay action', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    h.notifier.present(reminders[2]);
    const old = h.notifier.current;
    h.advance(3000);
    h.notifier.schedule.previous = 15;
    h.notifier.present(reminders[3]);
    const current = h.notifier.current;
    assert.equal(old.source.destroyed, true);
    assert.equal(h.timers.size, 1);
    h.advance(10000);
    old.dismiss();
    assert.equal(h.notifier.current, current);
    current.preferences();
    assert.equal(h.notifier.current, null);
    assert.equal(h.preferencesOpened(), 1);
});

test('fullscreen preference controls delivery without changing persistence or touching other chrome', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: false, reminders};
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.present(reminders[2]);
    const current = h.notifier.current;
    assert.equal(current.card.visible, false);
    assert.equal(h.timers.size, 0);
    h.layoutManager.primaryMonitor.inFullscreen = false;
    for (const sync of h.context.global.display.handlers['in-fullscreen-changed']) sync();
    assert.equal(current.card.visible, true);
    assert.equal(current.countdown(), 5);
    h.sessionMode.isLocked = true;
    for (const sync of h.sessionMode.handlers.updated) sync();
    assert.equal(h.notifier.current, null);
    assert.equal(h.timers.size, 0);
});

test('external-only fullscreen reminder stays above application layers without changing app focus', () => {
    for (const enabled of [false, true]) {
        const h = harness();
        const external = h.layoutManager.primaryMonitor;
        external.inFullscreen = true;
        const game = {get_monitor: () => 0};
        h.context.global.display.focus_window = game;
        h.notifier.preferences = {show_in_fullscreen: enabled, reminders};
        h.notifier.present(reminders[2]);
        const current = h.notifier.current;
        assert.equal(current.card.visible, enabled);
        assert.equal(current.countdown(), enabled ? 5 : null);
        assert(h.layers.indexOf(current.card) > h.layers.indexOf(h.topWindowGroup));
        const tooltip = h.chrome.find(actor => actor.style_class === 'dash-label screen-time-tooltip');
        assert(h.layers.indexOf(tooltip) > h.layers.indexOf(current.card));
        assert.equal(h.context.global.display.focus_window, game);
        current.dismiss();
        assert.equal(h.chrome.length, 0);
        assert.equal(h.layers.length, 2);
        assert.equal(h.timers.size, 0);
    }
});

test('reminder stays on the Primary Display and uses its fullscreen state', () => {
    const h = harness();
    const primary = h.layoutManager.primaryMonitor;
    primary.inFullscreen = true;
    // A window focused on another display neither moves the reminder nor decides its hold.
    const external = {index: 1, x: 1920, y: -200, width: 2560, height: 1440, inFullscreen: false};
    h.layoutManager.monitors.push(external);
    h.context.global.display.focus_window = {get_monitor: () => 1};
    h.notifier.preferences = {show_in_fullscreen: false, reminders};
    h.notifier.present(reminders[2]);
    const current = h.notifier.current;
    assert.equal(current.card.visible, false);
    assert.equal(current.countdown(), null);
    assert.equal(current.card.x, Math.round(primary.x + (primary.width - current.card.width) / 2));
    assert.equal(current.card.y, primary.y + 8);

    // Changing the preference shows the same warning over the Primary Display's fullscreen app.
    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders});
    for (const sync of current.notification.handlers['notify::urgency']) sync();
    assert.equal(current.card.visible, true);
    assert.equal(current.countdown(), 5);

    const tooltip = h.chrome.find(actor => actor.style_class === 'dash-label screen-time-tooltip');
    const control = current.card.children.at(-1).children[0];
    Object.assign(control, {x: primary.x + primary.width - 50, y: primary.y + 100,
        mapped: true, hover: true});
    control.handlers['notify::hover'][0]();
    assert.equal(tooltip.visible, true);
    assert(tooltip.x >= primary.x);
    assert(tooltip.x + tooltip.width <= primary.x + primary.width);
    assert(tooltip.y >= primary.y);
    current.dismiss();
    assert.deepEqual(h.errors, []);
});

test('critical reminders stay above override-redirect games through external-only monitor changes', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.schedule.previous = 15;
    h.notifier.present(reminders[3]);
    const current = h.notifier.current;
    const tooltip = h.chrome.find(actor => actor.style_class === 'dash-label screen-time-tooltip');
    assert.equal(current.card.visible, true);
    assert.ok(h.layers.indexOf(current.card) > h.layers.indexOf(h.topWindowGroup));
    assert.ok(h.layers.indexOf(tooltip) > h.layers.indexOf(current.card));
    const monitorsChanged = () => {
        for (const sync of h.layoutManager.handlers['monitors-changed']) sync();
    };
    h.layoutManager.primaryMonitor = null;
    h.layoutManager.monitors = [];
    monitorsChanged();
    assert.equal(current.card.visible, false);
    assert.equal(current.countdown(), 15);
    h.layoutManager.primaryMonitor = {x: 1920, y: 120, width: 2560, height: 1440, inFullscreen: true};
    h.layoutManager.monitors = [h.layoutManager.primaryMonitor];
    monitorsChanged();
    assert.equal(current.card.visible, true);
    assert.equal(current.card.x, Math.round(1920 + (2560 - current.card.width) / 2));
    assert.equal(current.card.y, 128);
    h.advance(6000);
    assert.equal(h.notifier.current, current);
    h.notifier.clear();
    assert.equal(h.layers.length, 2);
    assert.equal(h.layers[1], h.topWindowGroup);
    assert.equal(h.chrome.length, 0);
    assert.equal(h.timers.size, 0);
});

test('preview source destruction releases its sender watch without recursive destruction', () => {
    const h = harness();
    let unwatched = 0;
    h.context.Gio.bus_watch_name_on_connection = () => 1;
    h.context.Gio.bus_unwatch_name = () => unwatched++;
    h.context.Gio.BusNameWatcherFlags = {NONE: 0};
    h.context.GLib.Variant = class {};
    const source = readFileSync(new URL('../../child/reminderPreview.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export class ReminderPreview', 'globalThis.ReminderPreview = class');
    vm.runInContext(source, h.context);
    h.context.Gio.DBus.session = {};
    h.context.Gio.Credentials = {new: () => ({get_unix_user: () => 1000})};
    h.context.Gio.DBusExportedObject = {wrapJSObject: () => ({export() {}})};
    h.context.Gio.BusNameOwnerFlags = {DO_NOT_QUEUE: 0};
    h.context.Gio.bus_own_name_on_connection = () => 1;
    const preview = h.context.createReminderPreview('Product', '/logo.png', translations, () => {});
    preview._dispatch = (_invocation, operation) => operation('sender');
    preview.PreviewTimedAsync(['Save now', 0, 60], {});
    const current = preview.current;
    let destructions = 0;
    current.source.connect('destroy', () => destructions++);
    current.dismiss();
    assert.equal(destructions, 1);
    assert.equal(unwatched, 1);
    assert.equal(preview.current, null);
    assert.equal(h.banners.length, 0);
    assert.equal(h.timers.size, 0);
    h.context.TranslationContext = class {
        apply(language) { this.language = language; }
        text(key) {
            assert.equal(this.language, 'zh-Hans');
            return {PREFERENCES: '偏好设置', DISMISS: '关闭',
                COMPACT_SECONDS: '5 秒'}[key];
        }
    };
    preview.PreviewLocalizedAsync(['还剩 20 秒', 0, 20, 'zh-Hans'], {});
    const texts = actor => [actor.text, ...actor.children.flatMap(texts),
        ...(actor.child ? texts(actor.child) : [])];
    assert(!texts(preview.current.card).includes('偏好设置'));
    assert(!texts(preview.current.card).includes('关闭'));
    assert.equal(preview.translations, translations);
    const tooltip = h.chrome.find(actor => actor.style_class === 'dash-label screen-time-tooltip');
    const controls = preview.current.card.children.at(-1).children;
    for (const [index, expected] of ['偏好设置', '关闭'].entries()) {
        controls[index].mapped = true;
        controls[index].hover = true;
        controls[index].handlers['notify::hover'][0]();
        assert.equal(tooltip.text, expected);
        assert.equal(tooltip.visible, true);
        controls[index].hover = false;
        controls[index].handlers['notify::hover'][0]();
        assert.equal(tooltip.visible, false);
    }
    preview.current.dismiss();
    assert.equal(tooltip.destroyed, true);
    assert.equal(h.chrome.length, 0);
});

test('failed reads retain custom preferences, late replies are ignored and emission failures stay bounded', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: false, reminders: []};
    h.notifier.refresh();
    h.callbacks.shift()({call_finish() { throw new Error('unavailable'); }}, {});
    assert.equal(h.notifier.preferences.reminders.length, 0);
    assert.equal(h.errors.length, 1);
    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders: [{}]});
    assert.equal(h.notifier.preferences.reminders.length, 0);
    assert.equal(h.errors.length, 2);
    h.notifier.refresh();
    h.notifier.close();
    h.reply({show_in_fullscreen: true, reminders});
    assert.equal(h.notifier.preferences.reminders.length, 0);
    const other = harness();
    other.notifier.preferences = {show_in_fullscreen: true, reminders};
    other.notifier.show = () => { throw new Error('Shell unavailable'); };
    other.notifier.update(16, true);
    other.notifier.update(15, true);
    other.notifier.update(15, true);
    assert.equal(other.errors.length, 1);
});

test('renewed usable time clears a stale warning and preference deletion drops retained delivery state', () => {
    const h = harness();
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    h.notifier.update(61, true);
    h.notifier.update(60, true);
    const first = h.sources[0];
    h.notifier.update(180, true);
    assert.equal(first.destroyed, true);
    assert.equal(h.notifier.current, null);
    h.notifier.update(60, true);
    assert.equal(h.sources.length, 2);
    h.notifier.refresh();
    h.reply({show_in_fullscreen: false, reminders: []});
    assert.equal(h.notifier.current, null);
    assert.equal(h.notifier.schedule.delivered.size, 0);
});

test('editing a delivered threshold rearms its new time without replaying text-only edits', () => {
    const h = harness();
    const one = [{id: 'save', value: 1, unit: 'minute', text: ''}];
    h.notifier.preferences = {show_in_fullscreen: true, reminders: one};
    h.notifier.update(61, true);
    h.notifier.update(60, true);
    assert.equal(h.sources.length, 1);

    // Equivalent units and new text retain delivery for the same threshold.
    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders: [
        {id: 'save', value: 60, unit: 'second', text: 'Save now'},
    ]});
    assert.equal(h.notifier.schedule.delivered.has('save'), true);
    h.notifier.update(61, true);
    h.notifier.update(60, true);
    assert.equal(h.sources.length, 1);

    h.notifier.refresh();
    h.reply({show_in_fullscreen: true, reminders: [
        {id: 'save', value: 15, unit: 'second', text: 'Save now'},
    ]});
    assert.equal(h.notifier.schedule.delivered.has('save'), false);
    h.notifier.update(16, true);
    h.notifier.update(15, true);
    assert.equal(h.sources.length, 2);
    assert.equal(h.notifier.current.notification.body, 'Save now');
    assert.equal(h.notifier.current.seconds, 15);
    h.notifier.update(15, true);
    assert.equal(h.sources.length, 2);
});

test('notification UI adapter exposes actual current text and canonical urgency with lifecycle guards', () => {
    const Main = {sessionMode: {isLocked: false, isGreeter: false}};
    const h = harness();
    const context = vm.createContext({Main, GLib: h.context.GLib});
    loadPanelAdapter(context);
    const source = readFileSync(new URL('../../child/gnomeApplicationUiAdapter.js', import.meta.url), 'utf8')
        .replace(/^import[\s\S]*?;\n/gm, '')
        .replace('export class GnomeApplicationUiAdapter', 'globalThis.Adapter = class');
    vm.runInContext(source, context);
    h.notifier.preferences = {show_in_fullscreen: false, reminders};
    h.notifier.update(16, true);
    h.notifier.update(15, true);
    const indicator = {_notifications: h.notifier, _statusLoaded: true,
        _timeUntilLock: () => ({seconds: 15, softApp: false}),
        container: {visible: true}, _requestButton: {visible: true, reactive: true,
            get_parent: () => null, get_accessible: () => ({get_description: () => ''})}};
    const preview = {current: h.notifier.current};
    const adapter = new context.Adapter(indicator, preview);
    assert.equal(adapter.listSurfaces().at(-1).id, 'child-time-notification');
    const elements = adapter.elements('child-time-notification');
    const delivery = elements.find(element => element.id === 'child-time-notification');
    const deliveryId = delivery.getValue();
    const readReminder = () => adapter.elements('child-screen-time-indicator')[0].getReminderState();
    const initial = readReminder();
    assert.equal(initial.generation, h.notifier.deliveryGeneration);
    assert.equal(initial.seconds, 15);
    assert.equal(initial.current.delivery_id, deliveryId);
    assert.equal(initial.last_delivery.sequence, 1);
    assert.equal(adapter.listSurfaces().at(-1).delivery_id, deliveryId);
    assert.equal(adapter.elements('child-time-notification')[0].getValue(), deliveryId);
    assert.equal(elements.find(element => element.id === 'child-time-notification-message').getText(),
        h.notifier.current.notification.body);
    assert.equal(elements.find(element => element.id === 'child-time-notification-message').getValue(), 15);
    assert.equal(elements.find(element => element.id === 'child-time-notification-urgency').getValue(), 'high');
    assert(elements.find(element => element.id === 'child-time-notification-close').activate);
    assert(elements.find(element => element.id === 'child-time-notification-preferences').activate);
    h.notifier.update(14, true);
    assert.equal(delivery.getValue(), deliveryId);
    assert.equal(adapter.elements('child-time-notification').find(
        element => element.id === 'child-time-notification-message').getValue(), 14);
    indicator.container.visible = false;
    for (const surface of ['child-time-notification', 'child-reminder-preview']) {
        assert(adapter.listSurfaces().find(item => item.id === surface).enabled,
            'a hidden fullscreen panel must not disable its banner');
        for (const sessionFlag of ['isLocked', 'isGreeter']) {
            Main.sessionMode[sessionFlag] = true;
            assert(h.notifier.current.card.visible, 'actor has not processed the session transition');
            const metadata = adapter.listSurfaces().find(item => item.id === surface);
            assert(!metadata.visible && !metadata.enabled);
            assert(adapter.elements(surface).every(element => !element.visible && !element.enabled));
            Main.sessionMode[sessionFlag] = false;
        }
        h.notifier.current.card.visible = false;
        assert.equal(readReminder().current.body, null);
        assert(!adapter.listSurfaces().find(item => item.id === surface).enabled);
        assert.equal(adapter.listSurfaces().find(item => item.id === 'child-time-notification').delivery_id,
            deliveryId, 'surface identity remains independently readable during suppression');
        assert(adapter.elements(surface).every(element => !element.visible && !element.enabled));
        h.notifier.current.card.visible = true;
    }
    adapter.elements('child-time-notification').find(
        element => element.id === 'child-time-notification-close').activate();
    assert.equal(adapter.elements('child-time-notification'), null);
    const closed = readReminder();
    assert.equal(closed.current, null);
    assert.equal(closed.last_delivery, initial.last_delivery);
    assert.throws(() => delivery.getValue(), /no longer current/);
    h.notifier.update(19, true);
    h.notifier.update(15, true);
    assert.notEqual(adapter.elements('child-time-notification')[0].getValue(), deliveryId);
    assert.notEqual(adapter.listSurfaces().at(-1).delivery_id, deliveryId);
    assert.equal(readReminder().last_delivery.sequence, 2);
    preview.current = null;
    assert.equal(adapter.elements('child-reminder-preview'), null);
    h.notifier.clear();
    assert.equal(adapter.elements('child-time-notification'), null);
    adapter.close();
    assert.equal(adapter.listSurfaces().length, 0);
});

test('production indicator schedules custom thresholds and still locks at zero', () => {
    let remaining = 90;
    const updates = [], delays = [];
    const indicator = createIndicator({Main: {sessionMode: {isLocked: false, isGreeter: false},
        timeLimitsManager: {getCurrentTime: () => 0, dailyLimitEnabled: true}},
        displayState: ({calculatedEnd}) => ({remaining: calculatedEnd, visible: calculatedEnd > 0,
            shouldLock: calculatedEnd <= 0, nextUpdateSeconds: 30})});
    const schedule = new ReminderSchedule();
    Object.assign(indicator, {_statusLoaded: true, _sessionPrepared: true,
        _preview: true, _notifications: {update: (...args) => updates.push(args),
            nextDelay: (time, fallback) => schedule.nextDelay([{value: 75, unit: 'second'}], time, fallback)},
        _prepareSession() {}, _setShown() {}, _updateLabel() {}, _schedule: delay => delays.push(delay),
        _clearTimeout() {}, _stopRequestIconSpin() {}, _lockSession() { updates.push('lock'); }});
    indicator._deadlineUsec = remaining * 1_000_000;
    indicator._sync();
    assert.deepEqual(delays, [15]);
    indicator._preview = false;
    indicator._deadlineUsec = 0;
    // Avoid diagnostics unrelated to this isolated scheduling contract.
    indicator._expiryDiagnostic = 'loaded=true limitEnabled=true locked=false greeter=false pending=undefined';
    indicator._sync();
    assert.deepEqual(updates, [[90, true, false], [0, false, false], 'lock']);
});

test('real countdown controller delivers both final reminders while a fullscreen game hides the panel', () => {
    const h = harness();
    let now = 0;
    let locked = false;
    const delays = [];
    h.layoutManager.primaryMonitor.inFullscreen = true;
    h.notifier.preferences = {show_in_fullscreen: true, reminders};
    const indicator = createIndicator({displayState, logInfo() {},
        GLib: {get_monotonic_time: () => now * 1_000_000},
        Main: {sessionMode: h.sessionMode,
            timeLimitsManager: {getCurrentTime: () => now, dailyLimitEnabled: true}}});
    // The broker reported game time, which ends with the total.
    Object.assign(indicator, {_statusLoaded: true, _softAppLockUsec: 163_000_000,
        _deadlineUsec: 163_000_000, _notifications: h.notifier, _preview: false,
        container: {mapped: false}, _prepareSession() {}, _setShown() {}, _updateLabel() {},
        _schedule: delay => delays.push(delay), _clearTimeout() {}, _stopRequestIconSpin() {},
        _lockSession() { locked = true; }});
    indicator._sync();
    assert.equal(h.notifier.current, null);
    assert.equal(delays.at(-1), 1);
    now = 43;
    indicator._sync();
    assert.equal(delays.at(-1), 1);
    now = 103;
    indicator._sync();
    assert.equal(h.notifier.current.notification.body, '1 minute left for games');
    assert.equal(h.notifier.current.card.visible, true);
    assert.equal(h.unredirectHolds(), 2);
    h.advance(5000);
    assert.equal(h.notifier.current, null);
    now = 147;
    indicator._sync();
    now = 148;
    indicator._sync();
    assert.equal(h.notifier.current.notification.body, '15 seconds left, save your games!');
    assert.equal(h.notifier.current.card.visible, true);
    assert.equal(h.unredirectHolds(), 2);
    now = 163;
    indicator._sync();
    assert.equal(locked, true);
    assert.equal(h.notifier.current, null);
    assert.equal(h.unredirectHolds(), 1);
    assert.deepEqual(h.errors, []);
});
