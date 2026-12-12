import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import St from 'gi://St';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

import {appLogoPath, appName} from './branding.js';
import {RemainingTimeIndicator} from './remainingTimeIndicator.js';
import {ChildErrorHandler, recordChildProcessExit} from './errorHandler.js';
import {logInfo, logWarning} from './logger.js';
import {canOpenRequest, requestCompletionState} from './indicatorLogic.mjs';
import {TranslationContext} from './localization.js';
import {ChildApplicationUi} from './applicationUi.js';
import {GnomeApplicationUiAdapter} from './gnomeApplicationUiAdapter.js';
import {createReminderPreview} from './reminderBanner.js';
import {WellbeingSuppression} from './wellbeingSuppression.js';
import {LockedSessionFocus} from './lockedSessionFocus.js';
import {SessionDiagnostics} from './sessionDiagnostics.js';
import {SessionUnlockRecovery} from './sessionUnlock.js';
import {OVERLAY_BUS_NAME, OVERLAY_OBJECT_PATH, watchOverlayRefresh} from './overlayRefresh.js';

const INSTALLED_REQUEST_APP = '/usr/bin/oh-no-parent-control';
const PARENT_DESKTOP_ID = 'com.puffyslippers.OhNoParentControl.Parent.desktop';
const SETTINGS_SCHEMA = 'com.puffyslippers.oh-no-parent-control.child';

export default class OhNoParentControlExtension extends Extension {
    _requestAppArgv() {
        return [INSTALLED_REQUEST_APP, '--child-overlay'];
    }

    enable() {
        this._errors = new ChildErrorHandler(() => this._requestAppArgv());
        try {
            this._enable();
        } catch (error) {
            this._sessionUnlock?.close();
            this._sessionUnlock = null;
            this._sessionDiagnostics?.close();
            this._sessionDiagnostics = null;
            this._lockedSessionFocus?.close();
            this._lockedSessionFocus = null;
            this._errors.report(error, 'startup');
            // Keep GNOME's extension startup failure visible to the broker;
            // a reporting dialog cannot make a failed enforcer healthy.
            throw new Error('Child App could not start; see the error report.');
        }
    }

    _enable() {
        this._recordLifecycle('enable-start');
        logInfo('child.enabled');
        this._startSessionMonitoring();
        this._lockedSessionFocus = new LockedSessionFocus(
            global.stage.context.get_backend().get_default_seat(), global.stage,
            Main.sessionMode, outcome => (outcome === 'failed' ? logWarning : logInfo)(
                'child.lock-focus-sync', {outcome}));
        this._appName = appName(this);
        this._settings = this.getSettings(SETTINGS_SCHEMA);
        this._requestProcess = null;
        this._openingRequest = false;
        this._translations = new TranslationContext(this.path);
        this._indicator = this._createIndicator();
        this._monitorParentLauncher();
        this._recordDisplays();
        Main.layoutManager.connectObject('monitors-changed', () => this._recordDisplays(), this._indicator);
        try {
            this._wellbeing = new WellbeingSuppression(Main.timeLimitsManager, Main.sessionMode,
                () => this._indicator?._notifications?.preferences,
                error => this._errors?.report(error, 'wellbeing'),
                (stage, outcome) => (outcome === 'failed' ? logWarning : logInfo)(
                    'child.wellbeing', {stage, outcome}));
        } catch (error) {
            // Optional banner suppression must never prevent enforcement startup.
            logWarning('child.wellbeing', {stage: 'startup', outcome: 'failed'});
            try { this._errors.report(error, 'wellbeing'); } catch (_error) { /* optional feature */ }
        }
        try {
            this._reminderPreview = createReminderPreview(this._appName, appLogoPath(this),
                this._translations, () => this._showRequest(true));
        } catch (_error) {
            // Preview availability must not disable countdown or locking.
            this._errors.report(_error, 'reminder-preview');
        }
        this._applicationUiAdapter = new GnomeApplicationUiAdapter(this._indicator, this._reminderPreview);
        try {
            this._applicationUi = new ChildApplicationUi(this._applicationUiAdapter);
        } catch (_error) {
            this._applicationUiAdapter.close();
            // A UI transport failure must not disable screen-time enforcement.
            this._errors.report(_error, 'ui-transport');
        }
        // The ordinary child command can open the overlay independently of
        // _showRequest. Follow its actual application lifetime in this session,
        // so every overlay exit reloads the child's saved presentation settings.
        this._requestOwner = null;
        this._requestWatch = Gio.bus_watch_name_on_connection(Gio.DBus.session,
            OVERLAY_BUS_NAME, Gio.BusNameWatcherFlags.NONE,
            (_connection, _name, owner) => { this._requestOwner = owner; },
            () => {
                if (!this._requestOwner) return;
                this._requestOwner = null;
                this._refreshLanguage();
            });
        this._requestRefreshWatch = watchOverlayRefresh(Gio.DBus.session,
            () => this._requestProcess, () => this._indicator?.refreshEstimate());
        this._refreshLanguage();
    }

    _startSessionMonitoring() {
        try {
            const monitor = new SessionDiagnostics(Main.timeLimitsManager,
                Main.sessionMode, fields => logInfo('child.session-state', fields),
                () => logWarning('child.session-monitor-failed'));
            this._sessionDiagnostics = monitor;
            monitor.ready.then(binding => {
                if (!binding || this._sessionDiagnostics !== monitor)
                    return;
                try {
                    this._sessionUnlock = new SessionUnlockRecovery(Main.timeLimitsManager,
                        Main.sessionMode, Main.screenShield, binding.session, binding.login,
                        fields => (['failed', 'expired', 'observation-expired', 'observed-interruption']
                            .includes(fields.stage) ? logWarning : logInfo)(
                            'child.unlock-recovery', fields),
                        () => logWarning('child.unlock-recovery-unavailable'));
                } catch (_error) {
                    logWarning('child.unlock-recovery-unavailable');
                }
            });
        } catch (_error) {
            logWarning('child.session-monitor-failed', {}, 'dependency');
        }
    }

    _refreshLanguage() {
        this._translations?.refresh(() => {
            this._indicator?.refreshLanguage();
            this._indicator?.refreshNotifications();
        }, error => {
            this._errors?.report(error, 'language');
            this._indicator?.refreshNotifications();
        });
    }

    _recordDisplays() {
        try {
            const themeScale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
            const textScale = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'})
                .get_double('text-scaling-factor');
            for (const monitor of Main.layoutManager.monitors.slice(0, 32)) {
                logInfo('child.display', {width: monitor.width, height: monitor.height,
                    scale: monitor.geometry_scale, theme_scale: themeScale, text_scale: textScale});
            }
        } catch (_error) {
            // Optional display diagnostics must never interrupt enforcement.
        }
    }

    _monitorParentLauncher() {
        try {
            const apps = Shell.AppSystem.get_default();
            let lastState;
            const observe = reason => {
                let state = 'unknown';
                try {
                    const app = apps.lookup_app(PARENT_DESKTOP_ID);
                    if (!app)
                        state = 'absent';
                    else if (app.app_info)
                        state = app.app_info.should_show() ? 'listed' : 'hidden';
                } catch (_error) { /* optional Shell observation */ }
                if (lastState !== state) {
                    lastState = state;
                    logInfo('child.parent-launcher', {reason, state});
                }
            };
            apps.connectObject('installed-changed', () => observe('catalogue-change'), this._indicator);
            Main.overview.connectObject('showing', () => observe('overview'), this._indicator);
            observe('initial');
        } catch (_error) {
            logInfo('child.parent-launcher', {reason: 'initial', state: 'unknown'});
        }
    }

    _createIndicator() {
        return new RemainingTimeIndicator(
            preferences => this._showRequest(preferences),
            0,
            false,
            this._appName,
            '',
            appLogoPath(this),
            this._settings,
            (error, operation) => this._errors.report(error, operation), this._translations,
            () => this._refreshLanguage());
    }

    _recordLifecycle(phase) {
        try {
            const mode = Main.sessionMode.currentMode;
            const locked = Main.sessionMode.isLocked;
            const greeter = Main.sessionMode.isGreeter;
            if (typeof locked !== 'boolean' || typeof greeter !== 'boolean')
                return;
            logInfo('child.lifecycle-context', {phase, locked, greeter,
                mode: ['user', 'unlock-dialog', 'gdm'].includes(mode) ? mode : 'other'});
        } catch (_error) { /* diagnostics must not interrupt startup or teardown */ }
    }

    disable() {
        this._recordLifecycle('disable-start');
        if (this._requestWatch) Gio.bus_unwatch_name(this._requestWatch);
        this._requestWatch = 0;
        this._requestOwner = null;
        if (this._requestRefreshWatch) Gio.DBus.session.signal_unsubscribe(this._requestRefreshWatch);
        this._requestRefreshWatch = 0;
        this._sessionUnlock?.close();
        this._sessionUnlock = null;
        this._sessionDiagnostics?.close();
        this._sessionDiagnostics = null;
        this._lockedSessionFocus?.close();
        this._lockedSessionFocus = null;
        try { this._wellbeing?.close(); } catch (_error) {
            logWarning('child.wellbeing', {stage: 'shutdown', outcome: 'failed'}, 'operation');
        }
        this._wellbeing = null;
        this._reminderPreview?.close();
        this._reminderPreview = null;
        this._applicationUi?.close();
        this._applicationUi = null;
        this._applicationUiAdapter?.close();
        this._applicationUiAdapter = null;
        if (this._translations) this._translations.closed = true;
        this._translations = null;
        this._errors?.close();
        this._stopRequest();
        this._indicator?.destroy();
        this._indicator = null;
        this._settings = null;
        logInfo('child.disabled');
    }

    _showRequest(preferences = false) {
        if (preferences && this._requestProcess) {
            Gio.DBus.session.call(OVERLAY_BUS_NAME,
                OVERLAY_OBJECT_PATH, 'org.gtk.Actions', 'Activate',
                new GLib.Variant('(sava{sv})', ['preferences', [], {}]), null,
                Gio.DBusCallFlags.NONE, 5000, null, (connection, result) => {
                    try { connection.call_finish(result); }
                    catch (error) { this._errors?.report(error, 'request-activate'); }
                });
            return;
        }
        if (!canOpenRequest(Boolean(this._requestProcess), this._openingRequest))
            return;

        this._openingRequest = true;
        this._indicator?.setRequestActive(true);
        try {
            const argv = this._requestAppArgv();
            if (preferences) argv.push('--preferences');
            logInfo('child.overlay-opened');
            this._requestProcess = Gio.Subprocess.new(
                argv, Gio.SubprocessFlags.NONE);
            this._requestProcess.wait_async(null, (process, result) => {
                if (this._requestProcess !== process)
                    return;
                try {
                    process.wait_finish(result);
                    recordChildProcessExit(process, 'request');
                } catch (error) {
                    this._errors?.report(error, 'request-wait');
                }
                this._requestProcess = null;
                const completion = requestCompletionState();
                this._indicator?.setRequestActive(completion.requestActive);
                if (completion.refreshEstimate)
                    this._indicator?.refreshEstimate();
                this._refreshLanguage();
            });
        } catch (error) {
            this._errors.report(error, 'request-start');
            this._indicator?.setRequestActive(false);
        } finally {
            this._openingRequest = false;
        }
    }

    _stopRequest() {
        const process = this._requestProcess;
        this._requestProcess = null;
        if (!process)
            return;
        try {
            process.force_exit();
        } catch (_error) {
            logWarning('child.overlay-stop-failed', {}, 'operation');
        }
    }
}
