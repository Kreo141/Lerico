import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

import {
    labelMarkup,
    focusColors,
    clamp,
    effectivePosition,
    sungChars,
    lineProgress,
} from './highlight.js';
import { LyricsOverlay } from './overlay.js';

const DBUS_NAME = 'org.taskbarlyrics.Daemon';
const DBUS_PATH = '/org/taskbarlyrics/Daemon';
const DBUS_IFACE = 'org.taskbarlyrics.Daemon1';
const TICK_INTERVAL_MS = 33;
const HOVER_OPEN_DELAY_MS = 120;
const HOVER_CLOSE_DELAY_MS = 220;
const HOVER_WATCH_INTERVAL_MS = 120;
const CAIRO_LINE_CAP_ROUND = 1;
const VALID_PANEL_BOXES = new Set(['left', 'center', 'right']);

const LericoIndicator = GObject.registerClass(
class LericoIndicator extends PanelMenu.Button {
    _init(callbacks) {
        super._init(0.5, 'Lerico — Taskbar Lyrics', false);
        this._callbacks = callbacks || {};

        this.reactive = true;
        this.track_hover = true;
        this.add_style_class_name('taskbar-lyrics-button');

        this.box = new St.BoxLayout({
            style_class: 'taskbar-lyrics-box',
            y_align: Clutter.ActorAlign.CENTER,
        });

        this.wave = new St.DrawingArea({
            style_class: 'taskbar-lyrics-wave',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._waveRepaintId = this.wave.connect('repaint', area => {
            const cr = area.get_context();
            try {
                const [w, h] = area.get_surface_size();
                const fg = area.get_theme_node().get_foreground_color();
                cr.setSourceRGBA(fg.red / 255, fg.green / 255, fg.blue / 255, fg.alpha / 255);
                cr.setLineWidth(w / 9);
                cr.setLineCap(CAIRO_LINE_CAP_ROUND);
                [0.2, 0.62, 0.9, 0.53, 0.25].forEach((fraction, index) => {
                    const x = w * (index + 0.5) / 5;
                    cr.moveTo(x, h * (1 - fraction) / 2);
                    cr.lineTo(x, h * (1 + fraction) / 2);
                });
                cr.stroke();
            } finally {
                cr.$dispose();
            }
        });
        this.box.add_child(this.wave);

        this.clip = new St.Widget({
            clip_to_allocation: true,
            layout_manager: new Clutter.BinLayout(),
            y_expand: true,
        });
        this.box.add_child(this.clip);

        this.chevron = new St.Icon({
            icon_name: 'pan-down-symbolic',
            icon_size: 12,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'taskbar-lyrics-chevron',
        });
        this.box.add_child(this.chevron);

        this.currentLabel = this._createLabel();
        this.incomingLabel = this._createLabel();
        this.incomingLabel.opacity = 0;
        this.clip.add_child(this.incomingLabel);
        this.clip.add_child(this.currentLabel);

        this.add_child(this.box);

        this.openFocusItem = new PopupMenu.PopupMenuItem('Open Focus');
        this.refetchItem = new PopupMenu.PopupMenuItem('Refetch lyrics');
        this.prefsItem = new PopupMenu.PopupMenuItem('Preferences…');
        this._openFocusSignalId = this.openFocusItem.connect('activate', () => {
            if (this._callbacks.onOpenFocus) {
                this._callbacks.onOpenFocus();
            }
        });
        this._refetchSignalId = this.refetchItem.connect('activate', () => {
            if (this._callbacks.onRefetch) {
                this._callbacks.onRefetch();
            }
        });
        this._prefsSignalId = this.prefsItem.connect('activate', () => {
            if (this._callbacks.onOpenPreferences) {
                this._callbacks.onOpenPreferences();
            }
        });

        this.menu.addMenuItem(this.openFocusItem);
        this.menu.addMenuItem(this.refetchItem);
        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        this.menu.addMenuItem(this.prefsItem);
    }

    _createLabel() {
        const label = new St.Label({
            style_class: 'taskbar-lyrics-label',
            x_align: Clutter.ActorAlign.START,
            y_align: Clutter.ActorAlign.CENTER,
        });
        label.clutter_text.single_line_mode = true;
        label.clutter_text.line_wrap = false;
        return label;
    }

    vfunc_event(event) {
        const type = event && typeof event.type === 'function' ? event.type() : null;
        if (type === Clutter.EventType.BUTTON_PRESS) {
            const button = event.get_button();
            const secondary = Clutter.BUTTON_SECONDARY !== undefined ? Clutter.BUTTON_SECONDARY : 3;
            const primary = Clutter.BUTTON_PRIMARY !== undefined ? Clutter.BUTTON_PRIMARY : 1;
            if (button === secondary) {
                this.menu.toggle();
                return Clutter.EVENT_STOP;
            }
            if (button === primary) {
                if (this.menu.isOpen) {
                    this.menu.close();
                }
                if (this._callbacks.onPrimaryClick) {
                    this._callbacks.onPrimaryClick();
                }
                return Clutter.EVENT_STOP;
            }
        } else if (type === Clutter.EventType.TOUCH_BEGIN) {
            if (this.menu.isOpen) {
                this.menu.close();
            }
            if (this._callbacks.onPrimaryClick) {
                this._callbacks.onPrimaryClick();
            }
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }

    cleanup() {
        if (this._waveRepaintId > 0 && this.wave) {
            this.wave.disconnect(this._waveRepaintId);
            this._waveRepaintId = 0;
        }
        if (this._openFocusSignalId > 0 && this.openFocusItem) {
            this.openFocusItem.disconnect(this._openFocusSignalId);
            this._openFocusSignalId = 0;
        }
        if (this._refetchSignalId > 0 && this.refetchItem) {
            this.refetchItem.disconnect(this._refetchSignalId);
            this._refetchSignalId = 0;
        }
        if (this._prefsSignalId > 0 && this.prefsItem) {
            this.prefsItem.disconnect(this._prefsSignalId);
            this._prefsSignalId = 0;
        }
        if (this.currentLabel) {
            this.currentLabel.remove_all_transitions();
        }
        if (this.incomingLabel) {
            this.incomingLabel.remove_all_transitions();
        }
        if (this.clip) {
            this.clip.remove_all_transitions();
        }
        this.remove_all_transitions();
        this._callbacks = {};
    }
});

export default class LericoExtension extends Extension {
    enable() {
        this._destroyed = false;
        this._tickId = 0;
        this._busWatchId = 0;
        this._dbusSignalId = 0;
        this._settingsChangedId = 0;
        this._enterSignalId = 0;
        this._leaveSignalId = 0;
        this._hoverNotifySignalId = 0;
        this._menuOpenSignalId = 0;
        this._stageCapturedEventId = 0;

        this._indicatorHovered = false;
        this._overlayHovered = false;
        this._overlayOpen = false;
        this._hoverOpenTimerId = 0;
        this._hoverCloseTimerId = 0;
        this._hoverWatchTimerId = 0;
        this._pendingClipWidth = null;
        this._indicator = null;
        this._overlay = null;

        this._state = null;
        this._lastTrackKey = null;
        this._lastLineIndex = null;
        this._lastLineText = null;
        this._lastQuant = null;
        this._currentNatWidth = 0;
        this._shouldShow = false;
        this._colors = focusColors(null, true, 'rgb(255,255,255)', 'rgba(255,255,255,0.45)');

        this._settings = this.getSettings();
        this._loadSettings();
        this._settingsChangedId = this._settings.connect('changed', (_settings, key) => {
            this._onSettingChanged(key);
        });

        this._overlay = new LyricsOverlay({
            width: this._overlayWidth,
            height: this._overlayHeight,
            accentTint: this._accentTint,
            sungColor: this._sungColor,
            unsungColor: this._unsungColor,
            onSeek: positionMs => this._onSeekRequested(positionMs),
            onRefetch: () => this._onRefetchActivated(),
            onEnter: () => this._onOverlayEnter(),
            onLeave: () => this._onOverlayLeave(),
        });

        this._mountIndicator();

        this._dbusSignalId = Gio.DBus.session.signal_subscribe(
            null,
            DBUS_IFACE,
            'StateChanged',
            DBUS_PATH,
            null,
            Gio.DBusSignalFlags.NONE,
            (_conn, _sender, _path, _iface, _signal, params) => {
                if (this._destroyed) {
                    return;
                }
                try {
                    const [jsonStr] = params.deep_unpack();
                    const state = JSON.parse(jsonStr);
                    this._applyState(state);
                } catch (e) {
                    console.error('[taskbar-lyrics] StateChanged handler error:', e);
                }
            }
        );

        this._busWatchId = Gio.bus_watch_name(
            Gio.BusType.SESSION,
            DBUS_NAME,
            Gio.BusNameWatcherFlags.NONE,
            () => this._onDaemonAppeared(),
            () => this._onDaemonVanished()
        );
    }

    disable() {
        this._destroyed = true;
        try {
            this._stopTick();
            this._stopHoverWatch();
            this._disconnectStageDismiss();
            this._cancelHoverTimers();
            this._indicatorHovered = false;
            this._overlayHovered = false;
            this._overlayOpen = false;
            this._pendingClipWidth = null;

            if (this._dbusSignalId > 0) {
                Gio.DBus.session.signal_unsubscribe(this._dbusSignalId);
                this._dbusSignalId = 0;
            }
            if (this._busWatchId > 0) {
                Gio.bus_unwatch_name(this._busWatchId);
                this._busWatchId = 0;
            }
            if (this._settings && this._settingsChangedId > 0) {
                this._settings.disconnect(this._settingsChangedId);
                this._settingsChangedId = 0;
            }
            this._settings = null;

            if (this._overlay) {
                this._overlay.destroy();
                this._overlay = null;
            }

            this._unmountIndicator();

            this._state = null;
            this._colors = null;
            this._lastTrackKey = null;
            this._lastLineIndex = null;
            this._lastLineText = null;
            this._lastQuant = null;
            this._currentNatWidth = 0;
            this._shouldShow = false;
        } catch (e) {
            console.error('[taskbar-lyrics] Cleanup error:', e);
        }
    }

    _loadSettings() {
        this._maxWidth = this._settings.get_int('max-width');
        this._sungColor = this._settings.get_string('sung-color');
        this._unsungColor = this._settings.get_string('unsung-color');
        this._animationMs = this._settings.get_int('animation-ms');
        this._overflowMode = this._settings.get_string('overflow-mode');
        this._hideWhenPaused = this._settings.get_boolean('hide-when-paused');
        this._fontSize = this._settings.get_int('font-size');
        this._bold = this._settings.get_boolean('bold');
        this._enableHoverExpand = this._settings.get_boolean('enable-hover-expand');
        this._overlayWidth = this._settings.get_int('overlay-width');
        this._overlayHeight = this._settings.get_int('overlay-height');
        this._accentTint = this._settings.get_boolean('accent-tint');
        const box = this._settings.get_string('panel-box');
        this._panelBox = VALID_PANEL_BOXES.has(box) ? box : 'center';
    }

    _mountIndicator() {
        if (this._indicator) {
            this._unmountIndicator();
        }
        this._indicator = new LericoIndicator({
            onPrimaryClick: () => this._onIndicatorClicked(),
            onOpenFocus: () => this._openOverlayFromMenu(),
            onRefetch: () => this._onRefetchActivated(),
            onOpenPreferences: () => this.openPreferences(),
        });

        Main.panel.addToStatusArea(this.uuid, this._indicator, 0, this._panelBox);

        this._enterSignalId = this._indicator.connect('enter-event', () => this._onIndicatorEnter());
        this._leaveSignalId = this._indicator.connect('leave-event', () => this._onIndicatorLeave());
        this._hoverNotifySignalId = this._indicator.connect('notify::hover', () => {
            if (!this._destroyed && this._indicator && !this._indicator.hover && this._indicatorHovered) {
                this._indicatorHovered = false;
                this._scheduleCloseIfUnhovered();
            }
        });
        this._menuOpenSignalId = this._indicator.menu.connect('open-state-changed', (_menu, isOpen) => {
            if (!this._destroyed && isOpen) {
                this._dismissOverlayNow();
            }
        });

        this._applyLabelSettings();
        this._updateMenuSensitivity();
        this._indicator.opacity = 0;
        this._indicator.hide();
        this._updateDisplay(false);
    }

    _unmountIndicator() {
        if (!this._indicator) {
            return;
        }
        const indicator = this._indicator;
        this._indicator = null;

        if (this._enterSignalId > 0) {
            indicator.disconnect(this._enterSignalId);
            this._enterSignalId = 0;
        }
        if (this._leaveSignalId > 0) {
            indicator.disconnect(this._leaveSignalId);
            this._leaveSignalId = 0;
        }
        if (this._hoverNotifySignalId > 0) {
            indicator.disconnect(this._hoverNotifySignalId);
            this._hoverNotifySignalId = 0;
        }
        if (this._menuOpenSignalId > 0 && indicator.menu) {
            indicator.menu.disconnect(this._menuOpenSignalId);
            this._menuOpenSignalId = 0;
        }
        indicator.cleanup();
        indicator.destroy();
    }

    _applyLabelSettings() {
        if (!this._indicator) {
            return;
        }
        const ellipsize = this._overflowMode === 'truncate'
            ? Pango.EllipsizeMode.END
            : Pango.EllipsizeMode.NONE;
        const parts = [];
        if (this._fontSize > 0) {
            parts.push(`font-size: ${this._fontSize}pt;`);
        }
        parts.push(`font-weight: ${this._bold ? 'bold' : 'normal'};`);
        const styleStr = parts.join(' ');

        for (const label of [this._indicator.currentLabel, this._indicator.incomingLabel]) {
            if (!label) {
                continue;
            }
            label.clutter_text.set_ellipsize(ellipsize);
            label.style = styleStr;
        }
    }

    _getOverlayOptions() {
        return {
            width: this._overlayWidth,
            height: this._overlayHeight,
            accentTint: this._accentTint,
            sungColor: this._sungColor,
            unsungColor: this._unsungColor,
        };
    }

    _onSettingChanged(key) {
        if (this._destroyed || !this._settings) {
            return;
        }
        try {
            const prevBox = this._panelBox;
            this._loadSettings();

            if (key === 'panel-box' && this._panelBox !== prevBox) {
                this._dismissOverlayNow();
                this._lastTrackKey = null;
                this._lastLineIndex = null;
                this._lastLineText = null;
                this._lastQuant = null;
                this._mountIndicator();
                return;
            }

            const overlayKeys = new Set([
                'enable-hover-expand',
                'overlay-width',
                'overlay-height',
                'accent-tint',
            ]);

            this._applyLabelSettings();
            if (this._overlay) {
                this._overlay.updateOptions(this._getOverlayOptions());
            }
            if (overlayKeys.has(key)) {
                if (this._overlayOpen && this._enableHoverExpand && this._indicator) {
                    this._overlay.expand(this._indicator, this._isTopPanel());
                }
                this._lastQuant = null;
                this._updateDisplay(false);
                if (!this._enableHoverExpand && (this._overlayOpen || this._hoverOpenTimerId > 0)) {
                    this._dismissOverlayNow();
                }
            } else {
                this._lastQuant = null;
                this._updateDisplay(false);
            }
        } catch (e) {
            console.error('[taskbar-lyrics] Settings change error:', e);
        }
    }

    _isTopPanel() {
        if (!this._indicator) {
            return true;
        }
        const [, ay] = this._indicator.get_transformed_position();
        const [, ah] = this._indicator.get_transformed_size();
        const monitor = Main.layoutManager.findMonitorForActor(this._indicator) || Main.layoutManager.primaryMonitor;
        if (!monitor) {
            return true;
        }
        return (ay + ah / 2) <= (monitor.y + monitor.height / 2);
    }

    _hasActiveTrack() {
        return Boolean(
            this._state &&
            this._state.status !== 'NoPlayer' &&
            this._state.status !== 'Stopped'
        );
    }

    _updateMenuSensitivity() {
        if (!this._indicator) {
            return;
        }
        const hasTrack = this._hasActiveTrack();
        this._indicator.openFocusItem.setSensitive(hasTrack);
        this._indicator.refetchItem.setSensitive(hasTrack);
    }

    _canExpandOverlay() {
        return !this._destroyed &&
            this._enableHoverExpand &&
            this._shouldShow &&
            this._hasActiveTrack();
    }

    _cancelHoverOpenTimer() {
        if (this._hoverOpenTimerId > 0) {
            GLib.source_remove(this._hoverOpenTimerId);
            this._hoverOpenTimerId = 0;
        }
    }

    _cancelHoverCloseTimer() {
        if (this._hoverCloseTimerId > 0) {
            GLib.source_remove(this._hoverCloseTimerId);
            this._hoverCloseTimerId = 0;
        }
    }

    _cancelHoverTimers() {
        this._cancelHoverOpenTimer();
        this._cancelHoverCloseTimer();
    }

    _onIndicatorEnter() {
        if (this._destroyed) {
            return Clutter.EVENT_PROPAGATE;
        }
        this._indicatorHovered = true;
        this._cancelHoverCloseTimer();
        if (!this._overlayOpen && this._canExpandOverlay() && this._hoverOpenTimerId === 0) {
            this._hoverOpenTimerId = GLib.timeout_add(
                GLib.PRIORITY_DEFAULT,
                HOVER_OPEN_DELAY_MS,
                () => {
                    this._hoverOpenTimerId = 0;
                    if (!this._destroyed) {
                        this._openOverlay();
                    }
                    return GLib.SOURCE_REMOVE;
                }
            );
        }
        return Clutter.EVENT_PROPAGATE;
    }

    _onIndicatorLeave() {
        if (this._destroyed) {
            return Clutter.EVENT_PROPAGATE;
        }
        this._indicatorHovered = false;
        this._scheduleCloseIfUnhovered();
        return Clutter.EVENT_PROPAGATE;
    }

    _onIndicatorClicked() {
        if (this._overlayOpen) {
            this._dismissOverlayNow();
        } else if (this._canExpandOverlay()) {
            this._cancelHoverTimers();
            this._indicatorHovered = true;
            this._openOverlay();
        }
    }

    _openOverlayFromMenu() {
        if (this._destroyed || !this._hasActiveTrack() || !this._indicator || !this._overlay) {
            return;
        }
        this._cancelHoverTimers();
        this._overlay.setPinned(true);
        this._openOverlay({ fromMenu: true });
    }

    _onOverlayEnter() {
        if (this._destroyed) {
            return;
        }
        this._overlayHovered = true;
        this._cancelHoverCloseTimer();
    }

    _onOverlayLeave() {
        if (this._destroyed) {
            return;
        }
        this._overlayHovered = false;
        this._scheduleCloseIfUnhovered();
    }

    _isPointerInsideIndicator(px, py) {
        if (!this._indicator || !this._indicator.visible) {
            return false;
        }
        const [ax, ay] = this._indicator.get_transformed_position();
        const [aw, ah] = this._indicator.get_transformed_size();
        return px >= ax && px <= ax + aw && py >= ay && py <= ay + ah;
    }

    _isPointerInsideOverlay(px, py) {
        return Boolean(
            this._overlay &&
            typeof this._overlay.containsPoint === 'function' &&
            this._overlay.containsPoint(px, py)
        );
    }

    _isPointerInsideBridge() {
        if (typeof global.get_pointer !== 'function') {
            return false;
        }
        const [px, py] = global.get_pointer();
        return this._isPointerInsideIndicator(px, py) || this._isPointerInsideOverlay(px, py);
    }

    _startHoverWatch() {
        if (this._destroyed || this._hoverWatchTimerId > 0 || typeof global.get_pointer !== 'function') {
            return;
        }
        this._hoverWatchTimerId = GLib.timeout_add(
            GLib.PRIORITY_DEFAULT,
            HOVER_WATCH_INTERVAL_MS,
            () => {
                if (this._destroyed || !this._overlayOpen) {
                    this._hoverWatchTimerId = 0;
                    return GLib.SOURCE_REMOVE;
                }
                this._checkPointerHover();
                return GLib.SOURCE_CONTINUE;
            }
        );
    }

    _stopHoverWatch() {
        if (this._hoverWatchTimerId > 0) {
            GLib.source_remove(this._hoverWatchTimerId);
            this._hoverWatchTimerId = 0;
        }
    }

    _checkPointerHover() {
        if (this._destroyed || !this._overlayOpen || typeof global.get_pointer !== 'function') {
            return;
        }
        const [px, py] = global.get_pointer();
        const inIndicator = this._isPointerInsideIndicator(px, py);
        const inOverlay = this._isPointerInsideOverlay(px, py);

        if (!inIndicator && this._indicatorHovered) {
            if (this._indicator && typeof this._indicator.sync_hover === 'function') {
                this._indicator.sync_hover();
            }
            this._indicatorHovered = false;
        }
        if (!inOverlay && this._overlayHovered) {
            if (this._overlay && typeof this._overlay.syncHover === 'function') {
                this._overlay.syncHover();
            }
            this._overlayHovered = false;
        }

        if (inIndicator || inOverlay) {
            this._cancelHoverCloseTimer();
        } else {
            this._scheduleCloseIfUnhovered();
        }
    }

    _connectStageDismiss() {
        if (this._destroyed || this._stageCapturedEventId > 0 ||
            !global.stage || typeof global.stage.connect !== 'function') {
            return;
        }
        this._stageCapturedEventId = global.stage.connect('captured-event', (_stage, event) => {
            if (this._destroyed || !this._overlayOpen || !event) {
                return Clutter.EVENT_PROPAGATE;
            }
            const type = typeof event.type === 'function' ? event.type() : null;
            if (Clutter.EventType &&
                type === Clutter.EventType.KEY_PRESS &&
                typeof event.get_key_symbol === 'function' &&
                event.get_key_symbol() === Clutter.KEY_Escape) {
                this._dismissOverlayNow();
                return Clutter.EVENT_PROPAGATE;
            }
            if (Clutter.EventType && this._overlay && !this._overlay.holdsOpen &&
                type === Clutter.EventType.BUTTON_PRESS &&
                typeof event.get_coords === 'function') {
                const [px, py] = event.get_coords();
                if (!this._isPointerInsideIndicator(px, py) && !this._isPointerInsideOverlay(px, py)) {
                    this._dismissOverlayNow();
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });
    }

    _disconnectStageDismiss() {
        if (this._stageCapturedEventId > 0 &&
            global.stage &&
            typeof global.stage.disconnect === 'function') {
            global.stage.disconnect(this._stageCapturedEventId);
            this._stageCapturedEventId = 0;
        }
    }

    _dismissOverlayNow() {
        this._cancelHoverTimers();
        this._indicatorHovered = false;
        this._overlayHovered = false;
        this._closeOverlay();
        // Loading is visible only while Focus is open and pinned.
        if (this._state && this._state.lyrics_status === 'loading') {
            this._updateDisplay(true);
        }
    }

    _scheduleCloseIfUnhovered() {
        if (!this._indicatorHovered && !this._overlayHovered) {
            this._cancelHoverOpenTimer();
            if (this._overlayOpen && this._overlay && !this._overlay.holdsOpen && this._hoverCloseTimerId === 0) {
                this._hoverCloseTimerId = GLib.timeout_add(
                    GLib.PRIORITY_DEFAULT,
                    HOVER_CLOSE_DELAY_MS,
                    () => {
                        if (this._destroyed || !this._overlay || this._overlay.holdsOpen) {
                            this._hoverCloseTimerId = 0;
                            return GLib.SOURCE_REMOVE;
                        }
                        if (!this._indicatorHovered && !this._overlayHovered && this._overlayOpen) {
                            if (this._isPointerInsideBridge()) {
                                return GLib.SOURCE_CONTINUE;
                            }
                            this._hoverCloseTimerId = 0;
                            this._dismissOverlayNow();
                            return GLib.SOURCE_REMOVE;
                        }
                        this._hoverCloseTimerId = 0;
                        return GLib.SOURCE_REMOVE;
                    }
                );
            }
        }
    }

    _openOverlay({ fromMenu = false } = {}) {
        if (this._overlayOpen || !this._indicator || !this._overlay) {
            return;
        }
        if (!fromMenu) {
            if (!this._canExpandOverlay() || (!this._indicatorHovered && !this._overlayHovered)) {
                return;
            }
            if (typeof global.get_pointer === 'function' && !this._isPointerInsideBridge()) {
                this._indicatorHovered = false;
                this._overlayHovered = false;
                return;
            }
        } else if (!this._hasActiveTrack()) {
            return;
        }

        this._overlayOpen = true;
        this._overlay.setState(this._state);
        this._overlay.expand(this._indicator, this._isTopPanel());
        this._startHoverWatch();
        this._connectStageDismiss();
        this._updatePanelStyle();

        if (this._state && this._state.status === 'Playing' &&
            (this._state.lyrics_status === 'found' || this._state.lyrics_status === 'loading')) {
            this._startTick();
        }
    }

    _closeOverlay() {
        this._stopHoverWatch();
        this._disconnectStageDismiss();
        this._cancelHoverCloseTimer();
        this._overlayHovered = false;
        if (!this._overlayOpen) {
            return;
        }
        this._overlayOpen = false;
        if (this._overlay) {
            this._overlay.contract();
        }
        this._updatePanelStyle();
        if (this._pendingClipWidth !== null && this._indicator) {
            this._indicator.clip.width = this._pendingClipWidth;
            this._pendingClipWidth = null;
        }
    }

    _updatePanelStyle() {
        if (!this._indicator) {
            return;
        }
        this._indicator.wave.visible = true;
        this._indicator.chevron.visible = this._enableHoverExpand;
        const up = this._isTopPanel() === this._overlayOpen;
        this._indicator.chevron.icon_name = up ? 'pan-up-symbolic' : 'pan-down-symbolic';
        if (this._overlayOpen) {
            this._indicator.add_style_class_name('taskbar-lyrics-open');
        } else {
            this._indicator.remove_style_class_name('taskbar-lyrics-open');
        }
        const st = this._state;
        const accent = st && ((st.track && st.track.accent_color) || st.accent_color);
        this._colors = focusColors(accent, this._accentTint, this._sungColor, this._unsungColor);
        this._indicator.wave.style = `color: ${this._colors.accent};`;
    }

    _onSeekRequested(positionMs) {
        if (this._destroyed || !Number.isFinite(positionMs)) {
            return;
        }
        const posMs = Math.round(positionMs);
        try {
            const payload = JSON.stringify({ action: 'seek', position_ms: posMs });
            Gio.DBus.session.call(
                DBUS_NAME,
                DBUS_PATH,
                DBUS_IFACE,
                'Command',
                new GLib.Variant('(s)', [payload]),
                null,
                Gio.DBusCallFlags.NONE,
                -1,
                null,
                (conn, res) => {
                    if (this._destroyed) {
                        return;
                    }
                    try {
                        conn.call_finish(res);
                    } catch (e) {
                        console.error('[taskbar-lyrics] Command seek failed:', e);
                    }
                }
            );
        } catch (e) {
            console.error('[taskbar-lyrics] Command seek error:', e);
        }
    }

    _onRefetchActivated() {
        if (this._destroyed) {
            return;
        }
        try {
            Gio.DBus.session.call(
                DBUS_NAME,
                DBUS_PATH,
                DBUS_IFACE,
                'Refetch',
                null,
                new GLib.VariantType('(b)'),
                Gio.DBusCallFlags.NONE,
                -1,
                null,
                (conn, res) => {
                    if (this._destroyed) {
                        return;
                    }
                    try {
                        conn.call_finish(res);
                    } catch (e) {
                        console.error('[taskbar-lyrics] Refetch call failed:', e);
                    }
                }
            );
        } catch (e) {
            console.error('[taskbar-lyrics] Refetch error:', e);
        }
    }

    _onDaemonAppeared() {
        if (this._destroyed) {
            return;
        }
        try {
            Gio.DBus.session.call(
                DBUS_NAME,
                DBUS_PATH,
                DBUS_IFACE,
                'GetState',
                null,
                new GLib.VariantType('(s)'),
                Gio.DBusCallFlags.NONE,
                -1,
                null,
                (conn, res) => {
                    if (this._destroyed) {
                        return;
                    }
                    try {
                        const reply = conn.call_finish(res);
                        const [jsonStr] = reply.deep_unpack();
                        const state = JSON.parse(jsonStr);
                        this._applyState(state);
                    } catch (e) {
                        console.error('[taskbar-lyrics] GetState failed:', e);
                    }
                }
            );
        } catch (e) {
            console.error('[taskbar-lyrics] Daemon appeared error:', e);
        }
    }

    _onDaemonVanished() {
        if (this._destroyed) {
            return;
        }
        try {
            this._state = null;
            this._stopTick();
            if (this._overlay) {
                this._overlay.setState(null);
            }
            this._updateMenuSensitivity();
            this._updateDisplay(true);
        } catch (e) {
            console.error('[taskbar-lyrics] Daemon vanished error:', e);
        }
    }

    _trackKey(state) {
        if (!state || !state.track) {
            return '';
        }
        const artist = state.track.artist || '';
        const title = state.track.title || '';
        const album = state.track.album || '';
        const player = state.player || '';
        return `${player}|${artist}|${title}|${album}`;
    }

    _applyState(state) {
        if (this._destroyed) {
            return;
        }
        this._state = state;
        this._updateMenuSensitivity();

        if (this._overlay) {
            this._overlay.setState(state);
        }

        if (this._indicator) {
            if (!state || state.status === 'NoPlayer' || !state.track ||
                (!state.track.artist && !state.track.title)) {
                this._indicator.accessible_name = 'Lerico — Taskbar Lyrics';
            } else {
                const artist = state.track.artist || '';
                const title = state.track.title || '';
                const base = (artist && title) ? `${artist} — ${title}` : (title || artist);
                this._indicator.accessible_name = state.provider ? `${base} · ${state.provider}` : base;
            }
        }

        this._updateDisplay(true);
    }

    _showIndicator(animate) {
        if (!this._indicator) {
            return;
        }
        this._shouldShow = true;
        this._indicator.remove_all_transitions();
        const duration = animate ? Math.max(0, this._animationMs) : 0;
        if (!this._indicator.visible) {
            this._indicator.opacity = duration > 0 ? 0 : 255;
            this._indicator.show();
        }
        if (duration > 0 && this._indicator.opacity < 255) {
            this._indicator.ease({
                opacity: 255,
                duration,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            });
        } else {
            this._indicator.opacity = 255;
        }
    }

    _hideIndicator(animate) {
        if (!this._indicator) {
            return;
        }
        this._shouldShow = false;
        this._indicator.remove_all_transitions();
        if (!this._indicator.visible) {
            this._indicator.opacity = 0;
            return;
        }
        const duration = animate ? Math.max(0, this._animationMs) : 0;
        if (duration > 0) {
            this._indicator.ease({
                opacity: 0,
                duration,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {
                    if (this._destroyed || this._shouldShow || !this._indicator) {
                        return;
                    }
                    this._indicator.hide();
                },
            });
        } else {
            this._indicator.opacity = 0;
            this._indicator.hide();
        }
    }

    _updateMarquee(label, line, pos, natW) {
        if (this._overflowMode === 'marquee' && line && natW > this._maxWidth) {
            const progress = lineProgress(line, pos);
            label.translation_x = -(natW - this._maxWidth) * clamp(progress * 1.15 - 0.05, 0, 1);
        } else {
            label.translation_x = 0;
        }
    }

    _updateDisplay(allowTransition) {
        if (this._destroyed || !this._indicator) {
            return;
        }

        this._updatePanelStyle();

        const st = this._state;
        const hasLyrics = Boolean(st && (
            st.lyrics_status === 'found' ||
            (st.lyrics_status === 'loading' && this._overlayOpen && this._overlay && this._overlay.pinned)
        ));
        const status = st ? st.status : 'NoPlayer';
        let shouldShow = false;
        if (hasLyrics) {
            if (status === 'Playing') {
                shouldShow = true;
            } else if (status === 'Paused' && !this._hideWhenPaused) {
                shouldShow = true;
            }
        }

        if (!shouldShow) {
            this._stopTick();
            this._cancelHoverTimers();
            this._indicatorHovered = false;
            this._overlayHovered = false;
            this._closeOverlay();
            this._lastTrackKey = null;
            this._lastLineIndex = null;
            this._lastLineText = null;
            this._lastQuant = null;
            this._hideIndicator(allowTransition);
            return;
        }

        const wasHidden = !this._shouldShow || !this._indicator.visible;
        this._showIndicator(allowTransition && wasHidden);
        this._applyLabelSettings();

        const trackKey = this._trackKey(st);
        const lineIndex = (typeof st.line_index === 'number') ? st.line_index : -1;
        const lineText = (lineIndex >= 0 && st.line && st.line.text) ? String(st.line.text) : '';
        const isPlaceholderNote = (lineIndex < 0 || lineText.length === 0);

        const trackChanged = (this._lastTrackKey !== null && trackKey !== this._lastTrackKey);
        const lineChanged = (this._lastLineIndex !== null &&
            (lineIndex !== this._lastLineIndex || lineText !== this._lastLineText));
        const doSlide = allowTransition && !wasHidden && (trackChanged || lineChanged);

        let direction = 1;
        if (!trackChanged && this._lastLineIndex !== null && lineIndex < this._lastLineIndex) {
            direction = -1;
        }

        this._lastTrackKey = trackKey;
        this._lastLineIndex = lineIndex;
        this._lastLineText = lineText;

        let pos = 0;
        let newMarkup = '';
        if (isPlaceholderNote) {
            this._lastQuant = null;
            newMarkup = labelMarkup('♪', 0, this._colors);
        } else {
            const nowMono = GLib.get_monotonic_time() / 1e6;
            pos = effectivePosition(st, nowMono);
            const sung = sungChars(st.line, pos);
            this._lastQuant = Math.floor(sung * 4);
            newMarkup = labelMarkup(lineText, sung, this._colors);
        }

        const ind = this._indicator;
        if (doSlide && !this._overlayOpen) {
            ind.currentLabel.remove_all_transitions();
            ind.incomingLabel.remove_all_transitions();
            ind.clip.remove_all_transitions();

            const oldLabel = ind.currentLabel;
            const newLabel = ind.incomingLabel;
            ind.currentLabel = newLabel;
            ind.incomingLabel = oldLabel;

            newLabel.clutter_text.set_markup(newMarkup);
            const [, natW] = newLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._updateMarquee(newLabel, isPlaceholderNote ? null : st.line, pos, natW);

            const targetW = Math.max(1, Math.min(Math.ceil(natW), this._maxWidth));
            const duration = Math.max(0, this._animationMs);
            const h = ind.clip.height > 0 ? ind.clip.height : 24;

            if (duration > 0) {
                oldLabel.ease({
                    translation_y: -direction * h,
                    opacity: 0,
                    duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    onComplete: () => {
                        if (this._destroyed || !this._indicator) {
                            return;
                        }
                        if (oldLabel !== this._indicator.currentLabel) {
                            oldLabel.translation_y = 0;
                            oldLabel.clutter_text.set_markup('');
                        }
                    },
                });

                newLabel.show();
                newLabel.translation_y = direction * h;
                newLabel.opacity = 0;
                newLabel.ease({
                    translation_y: 0,
                    opacity: 255,
                    duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                });

                ind.clip.ease({
                    width: targetW,
                    duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                });
            } else {
                oldLabel.opacity = 0;
                oldLabel.translation_y = 0;
                oldLabel.clutter_text.set_markup('');
                newLabel.show();
                newLabel.translation_y = 0;
                newLabel.opacity = 255;
                ind.clip.width = targetW;
            }
        } else {
            ind.currentLabel.remove_all_transitions();
            ind.incomingLabel.remove_all_transitions();
            ind.clip.remove_all_transitions();

            ind.incomingLabel.opacity = 0;
            ind.incomingLabel.translation_y = 0;
            ind.incomingLabel.clutter_text.set_markup('');

            ind.currentLabel.show();
            ind.currentLabel.translation_y = 0;
            ind.currentLabel.opacity = 255;
            ind.currentLabel.clutter_text.set_markup(newMarkup);

            const [, natW] = ind.currentLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._updateMarquee(ind.currentLabel, isPlaceholderNote ? null : st.line, pos, natW);

            const targetW = Math.max(1, Math.min(Math.ceil(natW), this._maxWidth));
            if (this._overlayOpen) {
                // Grow to fit longer lyrics, but never shrink the hover target.
                if (targetW >= ind.clip.width || (this._overlay && this._overlay.pinned)) {
                    ind.clip.width = targetW;
                    this._pendingClipWidth = null;
                } else {
                    this._pendingClipWidth = targetW;
                }
            } else {
                this._pendingClipWidth = null;
                const duration = allowTransition && !wasHidden ? Math.max(0, this._animationMs) : 0;
                if (duration > 0 && ind.clip.width > 0) {
                    ind.clip.ease({
                        width: targetW,
                        duration,
                        mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    });
                } else {
                    ind.clip.width = targetW;
                }
            }
        }

        if (st.status === 'Playing' && (!isPlaceholderNote || this._overlayOpen)) {
            this._startTick();
        } else {
            this._stopTick();
        }
    }

    _startTick() {
        if (this._destroyed || this._tickId > 0) {
            return;
        }
        this._tickId = GLib.timeout_add(
            GLib.PRIORITY_DEFAULT,
            TICK_INTERVAL_MS,
            () => this._onTick()
        );
    }

    _stopTick() {
        if (this._tickId > 0) {
            GLib.source_remove(this._tickId);
            this._tickId = 0;
        }
    }

    _onTick() {
        if (this._destroyed) {
            this._tickId = 0;
            return GLib.SOURCE_REMOVE;
        }
        try {
            const st = this._state;
            const hasLine = Boolean(st && st.line && st.line.text);
            const shouldTick = Boolean(
                st &&
                st.status === 'Playing' &&
                (st.lyrics_status === 'found' || (this._overlayOpen && st.lyrics_status === 'loading')) &&
                (hasLine || this._overlayOpen)
            );
            if (!shouldTick) {
                this._tickId = 0;
                return GLib.SOURCE_REMOVE;
            }

            const nowMono = GLib.get_monotonic_time() / 1e6;

            if (hasLine && this._indicator) {
                const pos = effectivePosition(st, nowMono);
                const sung = sungChars(st.line, pos);
                const quant = Math.floor(sung * 4);

                if (quant !== this._lastQuant) {
                    this._lastQuant = quant;
                    const markup = labelMarkup(st.line.text, sung, this._colors);
                    this._indicator.currentLabel.clutter_text.set_markup(markup);
                    const [, natW] = this._indicator.currentLabel.get_preferred_width(-1);
                    this._currentNatWidth = natW;
                }

                this._updateMarquee(this._indicator.currentLabel, st.line, pos, this._currentNatWidth);
            }

            if (this._overlayOpen && this._overlay) {
                this._overlay.tick(st, nowMono);
            }

            return GLib.SOURCE_CONTINUE;
        } catch (e) {
            console.error('[taskbar-lyrics] Tick error:', e);
            this._tickId = 0;
            return GLib.SOURCE_REMOVE;
        }
    }
}
