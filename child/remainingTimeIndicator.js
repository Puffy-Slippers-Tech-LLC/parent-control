import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

import {describeControl, setAutomationId} from './accessibility.js';
import {queryEstimatedTimes, timerErrorCategory} from './timerQuery.js';
import {calculateOwnDeadline, queryOwnSoftAppLock} from './timeCalculationClient.js';
import {prepareOwnSession} from './sessionPreparationClient.js';
import {RemainingTimeNotifications} from './remainingTimeNotifications.js';
import {ResumeEstimateRefresh} from './resumeEstimateRefresh.js';
import {logDebug, logInfo, logWarning} from './logger.js';
import {
    busyRetryDelay,
    displayState,
    endsAtMidnight,
    formatRemainingTime,
    remainingSeconds,
    shouldPrepareSession,
} from './indicatorLogic.mjs';
const ROLE = 'screenTimeRemaining';
const TIMER_BUS_NAME = 'org.freedesktop.MalcontentTimer1';
const TIMER_OBJECT_PATH = '/org/freedesktop/MalcontentTimer1';
const TIMER_INTERFACE = 'org.freedesktop.MalcontentTimer1.Child';
const SCREEN_SAVER_NAME = 'org.gnome.ScreenSaver';
const SCREEN_SAVER_PATH = '/org/gnome/ScreenSaver';
const SCREEN_SAVER_INTERFACE = 'org.gnome.ScreenSaver';
const COUNTDOWN_ANIMATION_KEY = 'one-minute-countdown-animation';
const BROKER_NAME = 'com.puffyslippers.OhNoParentControl1';
const REFRESH_RETRY_DELAYS_MS = [1000, 3000, 10000];
const LOCK_WINDOW_USEC = 15_000_000;
const MIDNIGHT_RENEWAL_SECONDS = 5;

// Diagnostics retain durations, never native wall-clock deadlines or identities.
function diagnosticSeconds(value) {
    return Number.isFinite(value)
        ? Math.min(0xffffffff, Math.max(0, Math.ceil(value))) : 0;
}

function diagnosticEndpoint(value) {
    if (value === undefined || value === null)
        return 'missing';
    if (typeof value !== 'number' || value < 0 ||
        !Number.isSafeInteger(value * 1_000_000))
        return 'invalid';
    return value === 0 ? 'absent' : 'available';
}

function applyTextLanguage(text, language) {
    const attributes = text.get_attributes()?.copy() ?? new Pango.AttrList();
    attributes.change(Pango.attr_language_new(language));
    text.set_attributes(attributes);
}

function retainLabelLanguage(label, language) {
    label._onpcTextLanguage = language;
    if (!label._onpcLanguageStyleId) {
        // St replaces its text attributes on allocation and hover restyling.
        // Run after that default handler, preserving the freshly applied style.
        // Signals belong to this label, including short-lived popup labels;
        // callbacks do not retain the indicator or its disposed menu actors.
        label._onpcLanguageStyleId = label.connect_after('style-changed', actor =>
            applyTextLanguage(actor.get_clutter_text(), actor._onpcTextLanguage));
        label.connect('destroy', actor => {
            actor.disconnect(actor._onpcLanguageStyleId);
            delete actor._onpcLanguageStyleId;
            delete actor._onpcTextLanguage;
        });
    }
    applyTextLanguage(label.get_clutter_text(), language);
}

export const RemainingTimeIndicator = GObject.registerClass(
class RemainingTimeIndicator extends PanelMenu.Button {
    _init(onRequest, approvedGrantRemaining = 0, preview = false,
        appName = 'Oh No! Parent Control', previewMarker = '', logoPath = '', settings = null,
        onError = null, translations = null, onLanguageRefresh = null) {
        super._init(0.0, appName);
        setAutomationId(this, 'child-screen-time-indicator');
        // Drop the default panel menu. A second menu with this source actor
        // steals hover and press from the request popover, including the
        // header overflow control.
        this.setMenu(null);

        this._onRequest = onRequest;
        this._onError = onError;
        this._translations = translations;
        this._onLanguageRefresh = onLanguageRefresh;
        this._appName = appName;
        this._preview = preview;
        this._previewMarker = preview ? previewMarker : '';
        this._settings = settings;
        this._signals = [];
        this._countdownAnimationsEnabled =
            this._settings?.get_boolean(COUNTDOWN_ANIMATION_KEY) ?? false;

        const content = new St.BoxLayout({
            style_class: 'screen-time-remaining-content',
            y_align: Clutter.ActorAlign.CENTER,
        });

        this._label = new St.Label({
            style_class: 'screen-time-remaining-label',
            y_align: Clutter.ActorAlign.CENTER,
        });
        setAutomationId(this._label, 'child-remaining-time');

        if (!logoPath)
            throw new Error('could not read app logo');
        this._requestIcon = new St.Icon({
            gicon: new Gio.FileIcon({file: Gio.File.new_for_path(logoPath)}),
            style_class: 'screen-time-request-logo',
            icon_size: 28,
            y_align: Clutter.ActorAlign.CENTER,
            // Keep the rounded-square mark visible while it spins in the
            // final ten seconds; St clips painted overflow by default.
            clip_to_allocation: false,
        });
        this._requestIcon.set_pivot_point(0.5, 0.5);
        this._requestIconSpinning = false;

        this._buttonContent = new St.BoxLayout({
            style_class: 'screen-time-request-button-content',
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._buttonContent.add_child(this._label);
        this._buttonContent.add_child(this._requestIcon);
        this._requestButton = new St.Button({
            style_class: 'screen-time-request-button',
            child: this._buttonContent,
            can_focus: true,
            reactive: true,
            track_hover: true,
            accessible_name: appName,
            y_align: Clutter.ActorAlign.CENTER,
        });
        describeControl(
            this._requestButton,
            'child-request-button',
            appName,
            this._text('PANEL_DESCRIPTION'));
        this._requestButton.connect('clicked', () => this._activateRequest());
        content.add_child(this._requestButton);
        this.add_child(content);
        this._tooltip = new St.Label({
            style_class: 'dash-label screen-time-tooltip',
            reactive: false,
            visible: false,
        });
        setAutomationId(this._tooltip, 'child-request-tooltip');
        Main.layoutManager.addChrome(this._tooltip);
        this._connect(this._requestButton, 'notify::hover', () => this._syncTooltip());
        this._connect(this._requestButton, 'notify::mapped', () => this._syncTooltip());
        this._installContextMenuHandler();
        this.reactive = false;
        this.can_focus = false;
        this.track_hover = false;

        this._timeoutId = 0;
        this._timeoutDeadline = 0;
        this._layoutSyncId = 0;
        this._flashTimeoutId = 0;
        this._contextMenuDestroyId = 0;
        this._contextMenuInputGuard = false;
        this._destroyed = false;
        this._notifications = this._preview ? null : new RemainingTimeNotifications(
            appName, logoPath, translations, onError, () => this._sync(),
            () => onRequest(true));
        // Synthetic duration is used only by the development preview. Product
        // grants always require a broker-issued absolute deadline.
        this._deadlineUsec = preview
            ? GLib.get_monotonic_time() + approvedGrantRemaining * 1_000_000 : 0;
        this._statusLoaded = false;
        this._lockPending = false;
        this._lockDecision = null;
        this._expiryDiagnostic = null;
        this._refreshPending = false;
        this._refreshAgain = false;
        this._refreshSerial = 0;
        this._deadlineSerial = null;
        this._refreshRetryId = 0;
        this._refreshRetries = 0;
        this._refreshFailures = 0;
        this._brokerOwner = null;
        this._sessionPreparePending = false;
        this._sessionPrepared = false;
        this._sessionPrepareRetryId = 0;
        this._sessionPrepareRetries = 0;
        // Soft-app time until lock, a monotonic deadline like the total one.
        this._softAppLockUsec = 0;
        this._softAppLockPending = false;
        this._softAppLockAgain = false;
        this._softAppLockTimerId = 0;
        this._softAppLockRetries = 0;
        this._softAppLockReported = false;
        // Whether the desktop was locked since the last unlocked refresh.
        this._sessionLockSeen = false;
        this._softAppLockCancellable = this._preview ? null : new Gio.Cancellable();
        this._resumeEstimateRefresh = this._preview ? null : new ResumeEstimateRefresh(
            Main.timeLimitsManager, error => this._onError?.(error, 'resume-refresh'));
        this._vertical = null;
        this._timerSignalId = this._preview ? 0 : Gio.DBus.system.signal_subscribe(
            TIMER_BUS_NAME, TIMER_INTERFACE, 'EstimatedTimesChanged',
            TIMER_OBJECT_PATH, null, Gio.DBusSignalFlags.NONE,
            () => this.refreshEstimate());
        this._brokerWatchId = this._preview ? 0 : Gio.bus_watch_name_on_connection(
            Gio.DBus.system, BROKER_NAME, Gio.BusNameWatcherFlags.NONE,
            (_connection, _name, owner) => this._brokerOwnerChanged(owner),
            () => this._brokerOwnerChanged(null));

        // Register the indicator while the panel is being initialized.  The
        // time-limits manager obtains its estimate asynchronously at login, so
        // waiting for a positive remaining time before adding the actor can
        // leave it outside the initialized panel layout.
        Main.panel.addToStatusArea(ROLE, this, 1, 'center');
        this.container.hide();

        this._connect(Main.timeLimitsManager, 'notify::state', () => {
            this.refreshEstimate();
            this._sync();
        });
        this._connect(Main.timeLimitsManager, 'notify::daily-limit-time',
            () => this.refreshEstimate());
        this._connect(Main.timeLimitsManager, 'notify::daily-limit-enabled',
            () => this.refreshEstimate());
        this._connect(Main.sessionMode, 'updated', () => {
            this.refreshEstimate();
            this._sync();
            if (!Main.sessionMode.isLocked && !Main.sessionMode.isGreeter)
                this._onLanguageRefresh?.();
        });
        this._connect(this.container, 'notify::width', () => this._queueLayoutSync());
        this._connect(this.container, 'notify::height', () => this._queueLayoutSync());
        // Panel extensions may rewrite nested BoxLayout orientations while
        // rebuilding. Reconcile our layout without inspecting their private
        // actor data.
        this._connect(this._buttonContent, 'notify::orientation',
            () => this._queueLayoutSync());
        this._actorDestroyId = this.connect('destroy', () => this._disposeResources());

        if (this._settings) {
            this._connect(
                this._settings,
                `changed::${COUNTDOWN_ANIMATION_KEY}`,
                () => this._syncCountdownAnimationSetting());
        }

        this.refreshLanguage();
        this._queueLayoutSync();
        if (!this._preview)
            this.refreshEstimate();
    }

    setRequestActive(active) {
        if (!this._destroyed) {
            this._requestButton?.set_checked(active);
            if (active)
                this._tooltip.hide();
        }
    }

    _text(key, values = {}) {
        return this._translations?.text(key, values) ?? '';
    }

    refreshLanguage() {
        if (this._destroyed) return;
        const direction = this._translations?.direction === 'rtl'
            ? Clutter.TextDirection.RTL : Clutter.TextDirection.LTR;
        const language = Pango.Language.from_string(this._translations?.language ?? 'en');
        const applyDirection = actor => {
            actor.set_text_direction?.(direction);
            if (actor instanceof St.Label) {
                retainLabelLanguage(actor, language);
            } else if (actor instanceof Clutter.Text) {
                // A private language attribute keeps fallback fonts from splitting
                // combining clusters. Preserve styling without changing Shell's
                // shared Pango context or session language.
                applyTextLanguage(actor, language);
            }
            for (const child of actor.get_children()) applyDirection(child);
        };
        // Only our actors change direction; the host Shell keeps its session locale.
        applyDirection(this);
        applyDirection(this._tooltip);
        if (this._contextMenu) applyDirection(this._contextMenu.actor);
        this._tooltip.set_style(this._translations?.direction === 'rtl'
            ? 'text-align: right;' : 'text-align: left;');
        describeControl(this._requestButton, 'child-request-button', this._appName,
            this._text('PANEL_DESCRIPTION'));
        if (this._countdownAnimationItem) {
            this._countdownAnimationItem.label.text = this._text('COUNTDOWN_ANIMATION');
            describeControl(this._countdownAnimationItem, 'child-countdown-animation-toggle',
                this._text('COUNTDOWN_ANIMATION'), this._text('COUNTDOWN_ANIMATION_DESCRIPTION'));
        }
        this._sync();
    }

    _activateRequest() {
        // Menu closure and focus restoration are not a new request. Keep the
        // guard until a fresh activation press reaches the request button.
        if (this._contextMenuInputGuard || this._contextMenu?.isOpen)
            return;
        this._requestAccess();
    }

    _requestAccess() {
        if (this._destroyed || this._requestButton.checked)
            return;
        this._contextMenu?.close();
        this._tooltip.hide();
        this.setRequestActive(true);
        this._onRequest?.(false);
    }

    _syncTooltip() {
        if (!this._tooltip || this._destroyed)
            return;
        if (!this._requestButton.hover || !this._requestButton.mapped ||
            this._requestButton.checked || this._contextMenu?.isOpen) {
            this._tooltip.hide();
            return;
        }

        const monitor = Main.layoutManager.findMonitorForActor(this._requestButton);
        if (!monitor) {
            this._tooltip.hide();
            return;
        }
        this._tooltip.show();
        const [x, y] = this._requestButton.get_transformed_position();
        const [width, height] = this._requestButton.get_transformed_size();
        const [, tooltipWidth] = this._tooltip.get_preferred_width(-1);
        const [, tooltipHeight] = this._tooltip.get_preferred_height(tooltipWidth);
        const gap = 8;
        let tooltipX = x + (width - tooltipWidth) / 2;
        let tooltipY = y + height + gap;
        if (height > width) {
            tooltipX = x < monitor.x + monitor.width / 2
                ? x + width + gap : x - tooltipWidth - gap;
            tooltipY = y + (height - tooltipHeight) / 2;
        } else if (tooltipY + tooltipHeight > monitor.y + monitor.height) {
            tooltipY = y - tooltipHeight - gap;
        }
        this._tooltip.set_position(
            Math.max(monitor.x, Math.min(tooltipX, monitor.x + monitor.width - tooltipWidth)),
            Math.max(monitor.y, Math.min(tooltipY, monitor.y + monitor.height - tooltipHeight)));
    }

    _installContextMenuHandler() {
        // Keeping a second PopupMenuManager attached to this panel actor while
        // its menu is closed prevents St.Button's normal pointer and keyboard
        // activation. Create the manager only for the lifetime of an opened
        // secondary-click menu.
        this._connect(this._requestButton,
            'button-press-event', (_button, event) => {
                this._tooltip.hide();
                if (event.get_button() !== Clutter.BUTTON_SECONDARY) {
                    this._beginRequestInput();
                    return Clutter.EVENT_PROPAGATE;
                }
                this._releaseForContextMenu();
                this._openContextMenu();
                return Clutter.EVENT_STOP;
            });
        // Capture on the reactive button before its default key handling.
        // Clutter omits non-reactive actors from event delivery, including
        // this passive panel container. A handler there never sees the fresh
        // request press and leaves the context-menu guard permanently armed.
        this._connect(this._requestButton, 'captured-event', (_actor, event) =>
            this._captureRequestKey(event));
        this._connect(this._requestButton, 'popup-menu', () => {
            this._tooltip.hide();
            // The keyboard popup-menu signal has no pointer grab to cancel.
            this._contextMenuInputGuard = true;
            this._openContextMenu();
            return Clutter.EVENT_STOP;
        });
    }

    _captureRequestKey(event) {
        if (event.type() !== Clutter.EventType.KEY_PRESS)
            return Clutter.EVENT_PROPAGATE;
        const keySymbol = event.get_key_symbol();
        // Clutter's captured key-event source is not reliably the actor that
        // owns keyboard focus. Use Shell's public key-focus state to identify
        // the actual recipient. In particular, Space on the countdown toggle
        // must not arm a later synthetic/delayed click on the request button.
        if (global.stage.get_key_focus() !== this._requestButton)
            return Clutter.EVENT_PROPAGATE;
        const opensContextMenu = keySymbol === Clutter.KEY_Menu ||
            (keySymbol === Clutter.KEY_F10 &&
             Boolean(event.get_state() & Clutter.ModifierType.SHIFT_MASK));
        if (opensContextMenu) {
            this._contextMenuInputGuard = true;
            this._tooltip.hide();
            this._openContextMenu();
            return Clutter.EVENT_STOP;
        }
        if ([
            Clutter.KEY_space,
            Clutter.KEY_Return,
            Clutter.KEY_KP_Enter,
            Clutter.KEY_ISO_Enter,
        ].includes(keySymbol))
            this._beginRequestInput();
        return Clutter.EVENT_PROPAGATE;
    }

    _releaseForContextMenu() {
        // Cancel the pointer gesture; only a new request press may disarm
        // the guard, not the menu's closing input or focus restoration.
        this._contextMenuInputGuard = true;
        this._requestButton.fake_release();
    }

    _beginRequestInput() {
        // A new primary pointer press or activation-key press addressed to the
        // source button separates a deliberate request from the tail of the
        // context-menu input. Merely destroying the menu is not such a
        // boundary: its Escape/key release can be dispatched after the menu's
        // accessibility nodes disappear.
        if (!this._contextMenu?.isOpen)
            this._contextMenuInputGuard = false;
    }

    _openContextMenu() {
        this._contextMenuInputGuard = true;
        this._tooltip.hide();
        if (this._contextMenu) {
            this._contextMenu.open();
            return;
        }

        this._contextMenuManager = new PopupMenu.PopupMenuManager(this);
        this._contextMenu = new PopupMenu.PopupMenu(
            this._requestButton, 0.5, St.Side.TOP);
        setAutomationId(this._contextMenu.actor, 'child-countdown-menu');
        this._contextMenu.actor.hide();
        Main.uiGroup.add_child(this._contextMenu.actor);
        this._contextMenuManager.addMenu(this._contextMenu);
        this._contextMenu.connect('open-state-changed', (_menu, open) => {
            logDebug('child.animation-menu', {open});
            if (!open && !this._destroyed && !this._contextMenuDestroyId) {
                this._contextMenuDestroyId = GLib.idle_add(
                    GLib.PRIORITY_DEFAULT_IDLE, () => {
                        this._contextMenuDestroyId = 0;
                        this._destroyContextMenu();
                        return GLib.SOURCE_REMOVE;
                    });
            }
        });

        this._countdownAnimationItem = new PopupMenu.PopupSwitchMenuItem(
            this._text('COUNTDOWN_ANIMATION'), this._countdownAnimationsEnabled);
        describeControl(
            this._countdownAnimationItem,
            'child-countdown-animation-toggle',
            this._text('COUNTDOWN_ANIMATION'),
            this._text('COUNTDOWN_ANIMATION_DESCRIPTION'));
        this._countdownAnimationItem.connect('toggled', (_item, enabled) =>
            this._setCountdownAnimationEnabled(enabled));
        this._contextMenu.addMenuItem(this._countdownAnimationItem);
        this.refreshLanguage();
        this._contextMenu.open();
    }

    _setCountdownAnimationEnabled(enabled) {
        if (this._destroyed || !this._settings?.set_boolean(COUNTDOWN_ANIMATION_KEY, enabled)) {
            logWarning('child.animation-save-failed');
            this._onError?.(new Error('Could not save countdown animation preference'), 'countdown-preference');
            this._syncCountdownAnimationSetting();
            return false;
        }
        this._syncCountdownAnimationSetting();
        logInfo('child.animation', {enabled});
        return true;
    }

    _destroyContextMenu() {
        this._contextMenu?.destroy();
        this._contextMenu = null;
        this._contextMenuManager = null;
        this._countdownAnimationItem = null;
        if (this._destroyed)
            this._contextMenuInputGuard = false;
    }

    _syncCountdownAnimationSetting() {
        if (!this._settings || this._destroyed)
            return;
        const enabled = this._settings.get_boolean(COUNTDOWN_ANIMATION_KEY);
        this._countdownAnimationsEnabled = enabled;
        if (this._countdownAnimationItem?.state !== enabled)
            this._countdownAnimationItem?.setToggleState(enabled);
        if (!enabled)
            this._clearCountdownWarning();
        this._sync();
    }

    _connect(object, signal, callback) {
        this._signals.push([object, object.connect(signal, callback)]);
    }

    destroy() {
        if (this._destroyed)
            return;
        this._disposeResources();
        super.destroy();
    }

    _disposeResources() {
        if (this._destroyed)
            return;
        this._destroyed = true;
        this._cancelLockDecision();
        this._cancelRefreshRetry();
        this._cancelSoftAppLockTimer();
        this._softAppLockCancellable?.cancel();
        this._refreshCancellable?.cancel();
        if (this._sessionPrepareRetryId) {
            GLib.source_remove(this._sessionPrepareRetryId);
            this._sessionPrepareRetryId = 0;
        }
        this._resumeEstimateRefresh?.close();
        this._resumeEstimateRefresh = null;
        this._notifications?.close();
        this._notifications = null;
        this._onRequest = null;
        this._onLanguageRefresh = null;
        this._translations = null;

        for (const [object, id] of this._signals) {
            if (!id)
                continue;
            try {
                object.disconnect(id);
            } catch (_error) {
                logDebug('child.signal-disconnected');
            }
        }
        this._signals = [];

        this._tooltip?.destroy();
        this._tooltip = null;
        this._clearTimeout();
        if (this._layoutSyncId) {
            GLib.source_remove(this._layoutSyncId);
            this._layoutSyncId = 0;
        }
        this._clearFlash();

        if (this._contextMenuDestroyId) {
            GLib.source_remove(this._contextMenuDestroyId);
            this._contextMenuDestroyId = 0;
        }
        this._destroyContextMenu();
        this._settings = null;

        if (this._timerSignalId)
            Gio.DBus.system.signal_unsubscribe(this._timerSignalId);
        this._timerSignalId = 0;
        if (this._brokerWatchId)
            Gio.bus_unwatch_name(this._brokerWatchId);
        this._brokerWatchId = 0;
        this._actorDestroyId = 0;
        logDebug('child.indicator-stopped');
    }

    _clearTimeout() {
        if (this._timeoutId) {
            GLib.source_remove(this._timeoutId);
            this._timeoutId = 0;
        }
        this._timeoutDeadline = 0;
    }

    _queueLayoutSync() {
        if (this._destroyed || this._layoutSyncId)
            return;

        this._layoutSyncId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._layoutSyncId = 0;
            if (!this._destroyed)
                this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }

    _clearFlash() {
        if (this._flashTimeoutId) {
            GLib.source_remove(this._flashTimeoutId);
            this._flashTimeoutId = 0;
        }
        this._buttonContent?.remove_style_pseudo_class('flash');
    }

    _clearCountdownWarning() {
        this._clearFlash();
        this._label?.remove_style_pseudo_class('countdown');
        this._stopRequestIconSpin();
    }

    _stopRequestIconSpin() {
        this._requestIcon?.remove_all_transitions();
        if (this._requestIcon) {
            this._requestIcon.rotation_angle_z = 0;
            this._requestIconSpinning = false;
        }
    }

    _remainingSeconds() {
        return remainingSeconds(this._deadlineUsec / 1_000_000,
            GLib.get_monotonic_time() / 1_000_000);
    }

    refreshEstimate() {
        if (this._preview || this._destroyed)
            return;
        this._cancelRefreshRetry();
        this._refreshRetries = 0;
        this._refreshEstimate();
        this._askSoftAppLock();
    }

    // Upgrades stop the broker for the whole package transaction, and the bus
    // starts it again on demand. A failure from a broker that is gone or was
    // replaced is not a product failure: the name watcher refreshes everything
    // when the broker is back. Only the broker on the bus now can fail.
    _brokerAnswered(owner) {
        return Boolean(this._brokerOwner) && this._brokerOwner === owner;
    }

    _cancelSoftAppLockTimer() {
        if (this._softAppLockTimerId)
            GLib.source_remove(this._softAppLockTimerId);
        this._softAppLockTimerId = 0;
    }

    // The answer only changes what the panel and the reminders count. It never
    // touches the total deadline, its refresh serial or a pending lock decision.
    _askSoftAppLock() {
        // A waiting Busy retry asks soon. Asking now would only skip its delay
        // while the same transaction still holds the broker.
        if (this._softAppLockTimerId)
            return;
        if (this._softAppLockPending) {
            this._softAppLockAgain = true;
            return;
        }
        this._softAppLockPending = true;
        const owner = this._brokerOwner;
        queryOwnSoftAppLock(owner ?? BROKER_NAME, this._softAppLockCancellable).then(seconds => {
            if (this._destroyed || this._brokerOwner !== owner)
                return;
            const now = GLib.get_monotonic_time();
            // Zero while counted soft-app time is left, as after a pause, a
            // revocation or an approval with soft apps blocked, returns to total
            // time at once. Zero at the end keeps the hold until the lock. The
            // broker rounds up to whole seconds, so its end can come a second early.
            if (seconds > 0)
                this._softAppLockUsec = now + seconds * 1_000_000;
            else if (this._softAppLockUsec > now + 1_000_000)
                this._softAppLockUsec = 0;
            this._softAppLockRetries = 0;
            this._softAppLockReported = false;
        }, error => {
            if (this._destroyed || !this._brokerAnswered(owner))
                return;
            // Keep the last answer. Busy means another transaction is writing,
            // as when a new approval lands, so ask again with growing delays.
            // After the last retry or another answer, the next change asks afresh.
            const remote = error instanceof GLib.Error
                ? Gio.DBusError.get_remote_error(error) : null;
            const busy = remote === `${BROKER_NAME}.Error.Busy`;
            const delay = busy ? busyRetryDelay(remote, this._softAppLockRetries) : undefined;
            this._softAppLockRetries = delay === undefined ? 0 : this._softAppLockRetries + 1;
            if (delay !== undefined) {
                this._softAppLockTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
                    this._softAppLockTimerId = 0;
                    this._askSoftAppLock();
                    return GLib.SOURCE_REMOVE;
                });
            } else if (!busy && !this._softAppLockReported) {
                this._softAppLockReported = true;
                this._onError?.(error, 'soft-app-lock');
            }
        }).finally(() => {
            this._softAppLockPending = false;
            if (this._destroyed)
                return;
            if (this._softAppLockAgain) {
                this._softAppLockAgain = false;
                this._askSoftAppLock();
            }
            this._sync();
        });
    }

    // The time until the desktop locks: soft-app time while the broker reports
    // soft-app time left on the running grant, otherwise total time. When the
    // counted soft-app time reaches zero, it holds there until the desktop locks,
    // or moves on to total time if no lock follows within the lock window.
    // Only the panel and the reminders count it; locking follows total time.
    // Soft-app time ends no later than the total, often at the same moment, so
    // estimate rounding only caps the number and never switches the kind.
    _timeUntilLock(total = this._remainingSeconds()) {
        const left = this._softAppLockUsec - GLib.get_monotonic_time();
        return this._softAppLockUsec && left > -LOCK_WINDOW_USEC
            ? {seconds: Math.max(0, Math.min(Math.ceil(left / 1_000_000), total)), softApp: true}
            : {seconds: total, softApp: false};
    }

    _brokerOwnerChanged(owner) {
        if (this._destroyed || owner === this._brokerOwner)
            return;
        this._brokerOwner = owner;
        this.refreshEstimate();
    }

    _cancelRefreshRetry() {
        if (this._refreshRetryId)
            GLib.source_remove(this._refreshRetryId);
        this._refreshRetryId = 0;
    }

    refreshNotifications() {
        this._notifications?.refresh();
    }

    async _refreshEstimate() {
        if (this._destroyed)
            return;
        this._cancelLockDecision();
        const serial = this._refreshSerial = (this._refreshSerial ?? 0) + 1;
        if (this._refreshPending) {
            this._refreshAgain = true;
            this._refreshCancellable?.cancel();
            return;
        }

        this._refreshPending = true;
        const cancellable = new Gio.Cancellable();
        this._refreshCancellable = cancellable;
        let stage = 'timer-estimate';
        let nativeEndpoint = 'not-read';
        let timerEndpoint = 'not-read';
        let owner = null;
        const refreshStarted = GLib.get_monotonic_time();
        try {
            const estimates = await queryEstimatedTimes(cancellable);
            if (this._destroyed || serial !== this._refreshSerial)
                return;

            stage = 'allowance-calculation';
            const estimate = estimates[''];
            const currentTime = Main.timeLimitsManager.getCurrentTime();
            // Shell has no deadline until its asynchronous login estimate
            // arrives. Let the broker use the timer fallback in that interval.
            const nativeEnd = Main.timeLimitsManager.dailyLimitTime;
            nativeEndpoint = diagnosticEndpoint(nativeEnd);
            const managerLimit = nativeEnd ?? 0;
            const timerEnd = estimate ? estimate[2] : 0;
            timerEndpoint = diagnosticEndpoint(timerEnd);
            stage = 'broker-calculation';
            const brokerStarted = GLib.get_monotonic_time();
            owner = this._brokerOwner;
            const deadline = await calculateOwnDeadline(
                managerLimit, timerEnd, owner ?? BROKER_NAME);
            if (this._destroyed || serial !== this._refreshSerial)
                return;
            this._recordCountdownRefresh({estimate, currentTime, managerLimit,
                deadline, refreshStarted, brokerStarted});
            this._deadlineUsec = deadline;
            this._deadlineSerial = serial;
            this._statusLoaded = true;
            if (deadline <= GLib.get_monotonic_time()) {
                // A fresh already-exhausted read establishes a current
                // decision even after a slow first load. Subsequent attempts
                // consume this one bound; the live test still owns its
                // independent original-expiry protection deadline.
                this._lockDecision = {
                    until: GLib.get_monotonic_time() + LOCK_WINDOW_USEC,
                    next: 0,
                };
            }
            this._refreshRetries = 0;
            this._refreshFailures = 0;
            logInfo('child.estimate', {remaining: diagnosticSeconds(this._remainingSeconds())});
        } catch (error) {
            if (!this._destroyed && serial === this._refreshSerial) {
                // A transient daemon/database failure says nothing about the
                // last successful estimate. Preserve it until a supported
                // D-Bus query supplies a replacement.
                logWarning('child.refresh-inputs-failed', {
                    stage, category: timerErrorCategory(error),
                    native_endpoint: nativeEndpoint, timer_endpoint: timerEndpoint,
                    loaded: this._statusLoaded,
                    locked: Main.sessionMode.isLocked,
                    greeter: Main.sessionMode.isGreeter,
                });
                const delay = REFRESH_RETRY_DELAYS_MS[this._refreshRetries ?? 0];
                if (delay !== undefined) {
                    this._refreshRetries = (this._refreshRetries ?? 0) + 1;
                    this._refreshRetryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
                        this._refreshRetryId = 0;
                        this._refreshEstimate();
                        return GLib.SOURCE_REMOVE;
                    });
                }
                // Invalidations rearm retries, but cannot hide an unresolved
                // outage. A verified read rearms reporting after recovery.
                // A broker that is away is waited for instead.
                if (stage !== 'broker-calculation' || this._brokerAnswered(owner)) {
                    const failures = this._refreshFailures ?? 0;
                    this._refreshFailures = Math.min(failures + 1, REFRESH_RETRY_DELAYS_MS.length + 1);
                    if (failures === REFRESH_RETRY_DELAYS_MS.length)
                        this._onError?.(error, 'countdown-refresh');
                }
            }
        } finally {
            this._refreshCancellable = null;
            this._refreshPending = false;
            if (!this._destroyed) {
                this._sync();
                if (this._refreshAgain) {
                    this._refreshAgain = false;
                    this._refreshEstimate();
                }
            }
        }
    }

    _recordCountdownRefresh({estimate, currentTime, managerLimit,
        deadline, refreshStarted, brokerStarted}) {
        try {
            const now = GLib.get_monotonic_time();
            const nativeAvailable = Number.isFinite(managerLimit) && managerLimit > 0;
            const timerEnd = Number(estimate?.[2]);
            const previousRemaining = diagnosticSeconds(this._remainingSeconds());
            const remaining = diagnosticSeconds((deadline - now) / 1_000_000);
            const source = nativeAvailable ? 'native' : 'timer';
            const previous = this._countdownSample;
            const reason = !previous ? 'initial'
                : source !== previous.source ? 'source-changed'
                : (remaining === 0) !== previous.zero ? 'zero-transition'
                : remaining > previousRemaining + 2 ? 'deadline-increased'
                : 'periodic';
            if (previous && reason === 'periodic' && now - previous.at < 60_000_000)
                return;
            this._countdownSample = {at: now, source, zero: remaining === 0};
            logInfo('child.countdown-deadline', {
                reason, source, timer_available: Number.isFinite(timerEnd) && timerEnd > 0,
                native_available: nativeAvailable,
                timer_remaining: diagnosticSeconds(timerEnd - currentTime),
                native_remaining: nativeAvailable ? diagnosticSeconds(managerLimit - currentTime) : 0,
                remaining,
                previous_remaining: previousRemaining,
                elapsed_ms: previous ? diagnosticSeconds((now - previous.at) / 1000) : 0,
                refresh_ms: diagnosticSeconds((now - refreshStarted) / 1000),
                broker_ms: diagnosticSeconds((now - brokerStarted) / 1000),
            });
        } catch (_error) {
            // Optional diagnostics must not invalidate a verified time estimate.
        }
    }

    _recordCountdownState(manager, currentTime) {
        try {
            const nativeEnd = Number(manager.dailyLimitTime);
            const fields = {
                loaded: this._statusLoaded,
                limit_enabled: Boolean(manager.dailyLimitEnabled),
                native_available: Number.isFinite(nativeEnd) && nativeEnd > 0,
                locked: Boolean(Main.sessionMode.isLocked),
                greeter: Boolean(Main.sessionMode.isGreeter),
            };
            const key = JSON.stringify(fields);
            if (key === this._countdownState)
                return;
            this._countdownState = key;
            logInfo('child.countdown-state', {...fields,
                native_remaining: fields.native_available ? diagnosticSeconds(nativeEnd - currentTime) : 0,
                remaining: diagnosticSeconds(this._remainingSeconds())});
        } catch (_error) {
            // No diagnostic failure may interrupt countdown or locking.
        }
    }

    async _prepareSession() {
        if (!shouldPrepareSession({
            preview: this._preview,
            destroyed: this._destroyed,
            pending: this._sessionPreparePending || Boolean(this._sessionPrepareRetryId),
            prepared: this._sessionPrepared,
            locked: Main.sessionMode.isLocked,
            greeter: Main.sessionMode.isGreeter,
        }))
            return;

        this._sessionPreparePending = true;
        let attempt = 0;
        let started = null;
        try {
            this._prepareDiagnosticAttempt = Math.min(0x7fffffff, (this._prepareDiagnosticAttempt ?? 0) + 1);
            attempt = this._prepareDiagnosticAttempt;
            started = GLib.get_monotonic_time();
            this._recordPreparation(attempt, started, 'started');
        } catch (_error) { /* optional diagnostics */ }
        const owner = this._brokerOwner;
        try {
            const reconciled = await prepareOwnSession();
            if (this._destroyed) {
                this._recordPreparation(attempt, started, 'disposed');
                return;
            }
            this._sessionPrepared = true;
            this._sessionPrepareRetries = 0;
            this._recordPreparation(attempt, started, reconciled ? 'reconciled' : 'unchanged');
            logInfo('child.prepared', {reconciled});
        } catch (error) {
            this._recordPreparation(attempt, started, this._destroyed ? 'disposed' : 'failed');
            if (!this._destroyed) {
                // Enabling the extension can recreate this indicator before
                // the broker releases its recovery transaction. Retry only
                // that exact transient refusal, without blocking Shell or
                // allowing display ticks to bypass the delay.
                const remote = error instanceof GLib.Error
                    ? Gio.DBusError.get_remote_error(error) : null;
                const delay = remote === `${BROKER_NAME}.Error.Busy`
                    ? busyRetryDelay(remote, this._sessionPrepareRetries ?? 0) : undefined;
                if (delay !== undefined) {
                    this._sessionPrepareRetries = (this._sessionPrepareRetries ?? 0) + 1;
                    this._sessionPrepareRetryId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
                        this._sessionPrepareRetryId = 0;
                        this._prepareSession();
                        return GLib.SOURCE_REMOVE;
                    });
                    try {
                        logInfo('child.session-prepare-retry', {attempt,
                            retry: this._sessionPrepareRetries, delay_ms: delay});
                    } catch (_error) { /* logging cannot interrupt the scheduled retry */ }
                    return;
                }
                logWarning('child.prepare-failed');
                // While the broker is away, the next unlocked update after it
                // returns prepares the session again.
                if (this._brokerAnswered(owner))
                    this._onError?.(error, 'session-prepare');
            }
        } finally {
            this._sessionPreparePending = false;
        }
    }

    _recordPreparation(attempt, started, outcome) {
        try {
            if (started === null)
                return;
            logInfo('child.session-prepare-attempt', {attempt, outcome,
                elapsed_ms: Math.min(0x7fffffff, Math.max(0,
                    Math.floor((GLib.get_monotonic_time() - started) / 1000)))});
        } catch (_error) { /* diagnostics cannot change preparation/reporting */ }
    }

    showGrantedTime(_durationSeconds) {
        // Confirmation may arrive late. Read the live grant; never restart its
        // original duration from the time the confirmation was received.
        this.refreshEstimate();
    }

    _sync() {
        if (this._destroyed)
            return;

        const manager = Main.timeLimitsManager;
        const currentTime = manager.getCurrentTime();
        if (!this._preview)
            this._recordCountdownState(manager, currentTime);
        if (Main.sessionMode.isLocked || Main.sessionMode.isGreeter) {
            this._sessionPrepared = false;
            this._sessionLockSeen = true;
        } else {
            // A lock at or after the end of soft-app time ends the hold at zero.
            // The broker's lock can land in the second before the rounded count ends.
            if (this._sessionLockSeen && this._softAppLockUsec <= GLib.get_monotonic_time() + 1_000_000)
                this._softAppLockUsec = 0;
            this._sessionLockSeen = false;
            this._prepareSession();
        }
        const state = displayState({
            calculatedEnd: this._deadlineUsec / 1_000_000,
            currentTime: GLib.get_monotonic_time() / 1_000_000,
            locked: Main.sessionMode.isLocked,
            greeter: Main.sessionMode.isGreeter,
        });
        const remainingSecs = state.remaining;
        const lock = this._timeUntilLock(remainingSecs);
        if (!state.shouldLock || !manager.dailyLimitEnabled ||
            this._deadlineSerial !== this._refreshSerial)
            this._cancelLockDecision();
        this._notifications?.update(lock.seconds,
            state.visible && this._statusLoaded && manager.dailyLimitEnabled, lock.softApp);
        // Ubuntu uses a primary session mode named "ubuntu", while upstream
        // GNOME commonly uses "user".  Test the session semantics instead of
        // assuming the distribution-specific primary mode name.
        const visible = state.visible;

        // Login-time expiry can overlap Shell's own lock transition. Keep a
        // small, deduplicated state witness; no account or session identifiers
        // are needed to distinguish an unloaded limit from an existing lock.
        if (!this._preview && remainingSecs <= 0) {
            const diagnostic = `loaded=${this._statusLoaded} ` +
                `limitEnabled=${manager.dailyLimitEnabled} ` +
                `locked=${Main.sessionMode.isLocked} ` +
                `greeter=${Main.sessionMode.isGreeter} pending=${this._lockPending}`;
            if (diagnostic !== this._expiryDiagnostic) {
                this._expiryDiagnostic = diagnostic;
                logInfo('child.expiry', {
                    loaded: this._statusLoaded, limit_enabled: manager.dailyLimitEnabled,
                    locked: Main.sessionMode.isLocked, greeter: Main.sessionMode.isGreeter,
                    pending: this._lockPending,
                });
            }
        } else {
            this._expiryDiagnostic = null;
        }

        if (!visible || remainingSecs <= 0) {
            this._clearTimeout();
            this._stopRequestIconSpin();
            this._setShown(false);
            // A source change invalidates the cached balance for locking,
            // including between coalesced reads and after a failed refresh.
            // Display ticks can still expire a deadline from the current read.
            if (!this._preview && this._statusLoaded &&
                this._deadlineSerial === this._refreshSerial &&
                manager.dailyLimitEnabled && state.shouldLock)
                this._lockSession();
            return;
        }

        this._setShown(true);
        this._updateLabel(lock.seconds, lock.softApp);
        this._schedule(this._notifications?.nextDelay(lock.seconds, state.nextUpdateSeconds) ??
            state.nextUpdateSeconds);
    }

    _cancelLockDecision() {
        if (this._lockDecision)
            this._clearTimeout();
        this._lockDecision = null;
    }

    _lockSession() {
        if (this._destroyed || this._preview || this._lockPending ||
            !this._statusLoaded || this._deadlineSerial !== this._refreshSerial ||
            !Main.timeLimitsManager.dailyLimitEnabled ||
            Main.sessionMode.isLocked || Main.sessionMode.isGreeter ||
            this._remainingSeconds() > 0)
            return;

        const now = GLib.get_monotonic_time();
        // Before midnight GNOME never reports a later deadline than midnight. Let
        // the new daily allowance replace this one before locking.
        const elapsed = (now - this._deadlineUsec) / 1_000_000;
        if (elapsed < MIDNIGHT_RENEWAL_SECONDS &&
            endsAtMidnight(Main.timeLimitsManager.getCurrentTime() - elapsed)) {
            this._schedule(1);
            return;
        }
        const decision = this._lockDecision ??= {
            until: (this._deadlineUsec || now) + LOCK_WINDOW_USEC,
            next: 0,
        };
        const remainingMs = Math.floor((decision.until - now) / 1000);
        if (remainingMs <= 0) {
            if (decision.error && !decision.reported) {
                decision.reported = true;
                this._onError?.(decision.error, 'session-lock');
            }
            return;
        }
        if (now < decision.next) {
            this._schedule(1);
            return;
        }
        this._lockPending = true;
        logInfo('child.lock-requested');
        Gio.DBus.session.call(
            SCREEN_SAVER_NAME, SCREEN_SAVER_PATH, SCREEN_SAVER_INTERFACE, 'Lock',
            null, null, Gio.DBusCallFlags.NONE, remainingMs, null,
            (connection, result) => {
                try {
                    connection.call_finish(result);
                    logInfo('child.locked');
                } catch (error) {
                    if (!this._destroyed) {
                        logWarning('child.lock-failed');
                        if (this._lockDecision === decision)
                            decision.error = error;
                    }
                } finally {
                    this._lockPending = false;
                    // A reply is not secure completion. Reuse the existing
                    // timer until native lock is observed. Invalidation retires
                    // this exact decision even while a call remains in flight.
                    if (!this._destroyed && this._lockDecision === decision) {
                        decision.next = GLib.get_monotonic_time() + 1_000_000;
                    }
                    if (!this._destroyed)
                        this._sync();
                }
            });
    }

    _setShown(shown) {
        if (shown && !this.container.visible)
            logInfo('child.indicator-shown');
        if (!shown) {
            this._tooltip.hide();
            this._contextMenu?.close();
        }
        this.container.visible = shown;
    }

    _compactLabel() {
        const [width, height] = this.container.get_transformed_size();
        return height > width;
    }

    _syncOrientation() {
        const vertical = this._compactLabel();
        const orientation = vertical
            ? Clutter.Orientation.VERTICAL
            : Clutter.Orientation.HORIZONTAL;
        // Another panel extension can mutate the BoxLayout after our cached
        // orientation was set, so always compare against the actor too.
        if (this._buttonContent.orientation !== orientation)
            this._buttonContent.orientation = orientation;

        if (this._vertical !== vertical) {
            this._vertical = vertical;
            const method = vertical
                ? 'add_style_class_name'
                : 'remove_style_class_name';
            this._requestButton[method]('screen-time-request-button-vertical');
            this._buttonContent[method]('screen-time-request-button-content-vertical');
            this._label[method]('screen-time-remaining-label-vertical');
        }

        return vertical;
    }

    _updateLabel(remainingSecs, softApp = false) {
        if (remainingSecs >= 60 || !this._countdownAnimationsEnabled)
            this._clearCountdownWarning();

        const compact = this._syncOrientation();
        this._label.text = formatRemainingTime(remainingSecs, compact);
        if (compact && remainingSecs > 60) {
            const minutes = Math.floor(remainingSecs / 60);
            this._label.text = this._text(minutes >= 60 ? 'COMPACT_HOURS' : 'COMPACT_MINUTES',
                {count: minutes >= 60 ? Math.floor(minutes / 60) : minutes});
        }
        const time = formatRemainingTime(remainingSecs, false, true);
        this._tooltip.text = this._text(softApp ? 'PANEL_GAME_TOOLTIP' : 'PANEL_TOOLTIP', {time});
        if (this._tooltip.visible)
            this._syncTooltip();

        if (remainingSecs < 60 && this._countdownAnimationsEnabled) {
            this._label.add_style_pseudo_class('countdown');
            this._flashContent();
        }

        this._updateRequestIcon(remainingSecs);
        const marker = this._previewMarker ? `, ${this._previewMarker}` : '';
        this._requestButton.accessible_name =
            this._text('PANEL_REQUEST_TIME', {time: this._label.text}) + marker;
    }

    _updateRequestIcon(remainingSecs) {
        if (!this._countdownAnimationsEnabled || remainingSecs > 10) {
            this._stopRequestIconSpin();
            return;
        }

        if (this._requestIconSpinning)
            return;

        this._requestIconSpinning = true;
        this._requestIcon.ease({
            rotation_angle_z: 360,
            duration: 1000,
            mode: Clutter.AnimationMode.LINEAR,
            repeatCount: -1,
            // This is an urgent countdown state, not decorative motion. Keep
            // the rotation running when ordinary Shell animations are off;
            // otherwise 360 degrees collapses to the unchanged end frame.
            animationRequired: true,
        });
    }

    _flashContent() {
        this._clearFlash();
        this._buttonContent.add_style_pseudo_class('flash');
        this._flashTimeoutId = GLib.timeout_add(
            GLib.PRIORITY_DEFAULT, 350, () => {
                this._flashTimeoutId = 0;
                this._buttonContent?.remove_style_pseudo_class('flash');
                return GLib.SOURCE_REMOVE;
            });
    }

    _schedule(delay) {
        const deadline = GLib.get_monotonic_time() + delay * 1_000_000;
        // Layout notifications and completed estimate queries also call _sync.
        // They must not postpone a pending tick, especially while the final
        // minute's flashing style repeatedly changes the actor allocation.
        if (this._timeoutId && this._timeoutDeadline <= deadline)
            return;
        this._clearTimeout();

        this._timeoutDeadline = deadline;
        this._timeoutId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, delay, () => {
            this._timeoutId = 0;
            this._timeoutDeadline = 0;
            this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }
});
