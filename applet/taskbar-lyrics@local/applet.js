'use strict';

const St = imports.gi.St;
const Clutter = imports.gi.Clutter;
const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Pango = imports.gi.Pango;
const Applet = imports.ui.applet;
const Settings = imports.ui.settings;
const PopupMenu = imports.ui.popupMenu;

const Highlight = require('./highlight');

const DBUS_NAME = 'org.taskbarlyrics.Daemon';
const DBUS_PATH = '/org/taskbarlyrics/Daemon';
const DBUS_IFACE = 'org.taskbarlyrics.Daemon1';
const PANEL_EDIT_MODE_KEY = 'panel-edit-mode';
const TICK_INTERVAL_MS = 33;

class TaskbarLyricsApplet extends Applet.Applet {
    constructor(metadata, orientation, panelHeight, instanceId) {
        super(orientation, panelHeight, instanceId);

        this.setAllowedLayout(Applet.AllowedLayout.BOTH);

        this._destroyed = false;
        this._orientation = orientation;
        this._tickId = 0;
        this._busWatchId = 0;
        this._dbusSignalId = 0;
        this._panelEditModeSignalId = 0;
        this._refetchSignalId = 0;

        this._state = null;
        this._lastTrackKey = null;
        this._lastLineIndex = null;
        this._lastLineText = null;
        this._lastQuant = null;
        this._currentNatWidth = 0;
        this._shouldShow = false;

        this._maxWidth = 450;
        this._sungColor = 'rgb(255,255,255)';
        this._unsungColor = 'rgba(255,255,255,0.45)';
        this._animationMs = 280;
        this._overflowMode = 'marquee';
        this._hideWhenPaused = true;
        this._fontSize = 0;
        this._bold = true;

        this.actor.add_style_class_name('taskbar-lyrics-box');

        this._clip = new St.Widget({
            clip_to_allocation: true,
            layout_manager: new Clutter.BinLayout(),
            y_expand: true,
        });
        this.actor.add_child(this._clip);

        this._currentLabel = this._createLabel();
        this._incomingLabel = this._createLabel();
        this._incomingLabel.opacity = 0;
        this._clip.add_child(this._incomingLabel);
        this._clip.add_child(this._currentLabel);

        this.settings = new Settings.AppletSettings(this, metadata.uuid, instanceId);
        this.settings.bind('max-width', '_maxWidth', () => this._onSettingsChanged());
        this.settings.bind('sung-color', '_sungColor', () => this._onSettingsChanged());
        this.settings.bind('unsung-color', '_unsungColor', () => this._onSettingsChanged());
        this.settings.bind('animation-ms', '_animationMs', () => this._onSettingsChanged());
        this.settings.bind('overflow-mode', '_overflowMode', () => this._onSettingsChanged());
        this.settings.bind('hide-when-paused', '_hideWhenPaused', () => this._onSettingsChanged());
        this.settings.bind('font-size', '_fontSize', () => this._onSettingsChanged());
        this.settings.bind('bold', '_bold', () => this._onSettingsChanged());

        this._refetchMenuItem = new PopupMenu.PopupMenuItem('Refetch lyrics');
        this._refetchSignalId = this._refetchMenuItem.connect('activate', () => this._onRefetchActivated());
        this._applet_context_menu.addMenuItem(this._refetchMenuItem);

        this._inPanelEditMode = global.settings.get_boolean(PANEL_EDIT_MODE_KEY);
        this._panelEditModeSignalId = global.settings.connect(
            'changed::' + PANEL_EDIT_MODE_KEY,
            () => this._onPanelEditModeChanged()
        );

        this._applyLabelSettings();
        this.set_applet_tooltip('Taskbar Lyrics');

        if (!this._inPanelEditMode) {
            this.actor.opacity = 0;
            this.actor.hide();
        } else {
            this._updateDisplay(false);
        }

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
                    global.logError('[taskbar-lyrics] StateChanged handler error: ' + e);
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

    _isVertical() {
        return this._orientation === St.Side.LEFT || this._orientation === St.Side.RIGHT;
    }

    _applyLabelSettings() {
        const ellipsize = this._overflowMode === 'truncate'
            ? Pango.EllipsizeMode.END
            : Pango.EllipsizeMode.NONE;
        const parts = [];
        if (this._fontSize > 0) {
            parts.push('font-size: ' + this._fontSize + 'pt;');
        }
        parts.push('font-weight: ' + (this._bold ? 'bold' : 'normal') + ';');
        const styleStr = parts.join(' ');

        const labels = [this._currentLabel, this._incomingLabel];
        for (let i = 0; i < labels.length; i++) {
            const label = labels[i];
            if (!label) {
                continue;
            }
            label.clutter_text.set_ellipsize(ellipsize);
            label.style = styleStr;
        }
    }

    _onSettingsChanged() {
        if (this._destroyed) {
            return;
        }
        try {
            this._applyLabelSettings();
            this._lastQuant = null;
            this._updateDisplay(false);
        } catch (e) {
            global.logError('[taskbar-lyrics] Settings change error: ' + e);
        }
    }

    _onPanelEditModeChanged() {
        if (this._destroyed) {
            return;
        }
        try {
            this._inPanelEditMode = global.settings.get_boolean(PANEL_EDIT_MODE_KEY);
            this._lastQuant = null;
            this._updateDisplay(false);
        } catch (e) {
            global.logError('[taskbar-lyrics] Panel edit mode error: ' + e);
        }
    }

    on_orientation_changed(orientation) {
        if (this._destroyed) {
            return;
        }
        try {
            this._orientation = orientation;
            this._lastQuant = null;
            this._updateDisplay(false);
        } catch (e) {
            global.logError('[taskbar-lyrics] Orientation change error: ' + e);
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
                        global.logError('[taskbar-lyrics] Refetch call failed: ' + e);
                    }
                }
            );
        } catch (e) {
            global.logError('[taskbar-lyrics] Refetch error: ' + e);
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
                        global.logError('[taskbar-lyrics] GetState failed: ' + e);
                    }
                }
            );
        } catch (e) {
            global.logError('[taskbar-lyrics] Daemon appeared error: ' + e);
        }
    }

    _onDaemonVanished() {
        if (this._destroyed) {
            return;
        }
        try {
            this._state = null;
            this._stopTick();
            this.set_applet_tooltip('Taskbar Lyrics');
            this._updateDisplay(true);
        } catch (e) {
            global.logError('[taskbar-lyrics] Daemon vanished error: ' + e);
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
        return player + '|' + artist + '|' + title + '|' + album;
    }

    _applyState(state) {
        if (this._destroyed) {
            return;
        }
        this._state = state;

        if (!state || state.status === 'NoPlayer' || !state.track ||
            (!state.track.artist && !state.track.title)) {
            this.set_applet_tooltip('Taskbar Lyrics');
        } else {
            const artist = state.track.artist || '';
            const title = state.track.title || '';
            const base = (artist && title) ? (artist + ' — ' + title) : (title || artist);
            const tip = state.provider ? (base + ' · ' + state.provider) : base;
            this.set_applet_tooltip(tip);
        }

        this._updateDisplay(true);
    }

    _showActor(animate) {
        this._shouldShow = true;
        this.actor.remove_all_transitions();
        const duration = animate ? Math.max(0, this._animationMs) : 0;
        if (!this.actor.visible) {
            this.actor.opacity = duration > 0 ? 0 : 255;
            this.actor.show();
        }
        if (duration > 0 && this.actor.opacity < 255) {
            this.actor.ease({
                opacity: 255,
                duration: duration,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {
                    if (this._destroyed) {
                        return;
                    }
                },
            });
        } else {
            this.actor.opacity = 255;
        }
    }

    _hideActor(animate) {
        this._shouldShow = false;
        this.actor.remove_all_transitions();
        if (!this.actor.visible) {
            this.actor.opacity = 0;
            return;
        }
        const duration = animate ? Math.max(0, this._animationMs) : 0;
        if (duration > 0) {
            this.actor.ease({
                opacity: 0,
                duration: duration,
                mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                onComplete: () => {
                    if (this._destroyed || this._shouldShow) {
                        return;
                    }
                    this.actor.hide();
                },
            });
        } else {
            this.actor.opacity = 0;
            this.actor.hide();
        }
    }

    _updateMarquee(label, line, pos, natW) {
        if (this._overflowMode === 'marquee' && line && natW > this._maxWidth) {
            const progress = Highlight.lineProgress(line, pos);
            label.translation_x = -(natW - this._maxWidth) * Highlight.clamp(progress * 1.15 - 0.05, 0, 1);
        } else {
            label.translation_x = 0;
        }
    }

    _updateDisplay(allowTransition) {
        if (this._destroyed) {
            return;
        }

        if (this._inPanelEditMode) {
            this._stopTick();
            this._currentLabel.remove_all_transitions();
            this._incomingLabel.remove_all_transitions();
            this._clip.remove_all_transitions();

            this._currentLabel.add_style_class_name('taskbar-lyrics-placeholder');
            this._incomingLabel.remove_style_class_name('taskbar-lyrics-placeholder');
            this._currentLabel.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);

            const placeholder = this._isVertical() ? '♪' : '♪ Taskbar Lyrics';
            this._currentLabel.clutter_text.set_markup(Highlight.escapeMarkup(placeholder));
            this._currentLabel.translation_x = 0;
            this._currentLabel.translation_y = 0;
            this._currentLabel.opacity = 255;
            this._currentLabel.show();

            this._incomingLabel.opacity = 0;
            this._incomingLabel.translation_y = 0;
            this._incomingLabel.clutter_text.set_markup('');

            const [, natW] = this._currentLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._clip.width = Math.max(1, Math.min(Math.ceil(natW), this._maxWidth));
            this._showActor(false);
            return;
        }

        this._currentLabel.remove_style_class_name('taskbar-lyrics-placeholder');
        this._incomingLabel.remove_style_class_name('taskbar-lyrics-placeholder');

        const st = this._state;
        const hasLyrics = Boolean(st && st.lyrics_status === 'found');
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
            this._lastTrackKey = null;
            this._lastLineIndex = null;
            this._lastLineText = null;
            this._lastQuant = null;
            this._hideActor(allowTransition);
            return;
        }

        const wasHidden = !this._shouldShow || !this.actor.visible;
        this._showActor(allowTransition && wasHidden);

        if (this._isVertical()) {
            this._stopTick();
            this._currentLabel.remove_all_transitions();
            this._incomingLabel.remove_all_transitions();
            this._clip.remove_all_transitions();

            this._currentLabel.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);
            const noteMarkup = Highlight.buildMarkup('♪', 0, this._sungColor, this._unsungColor);
            this._currentLabel.clutter_text.set_markup(noteMarkup);
            this._currentLabel.translation_x = 0;
            this._currentLabel.translation_y = 0;
            this._currentLabel.opacity = 255;
            this._currentLabel.show();

            this._incomingLabel.opacity = 0;
            this._incomingLabel.translation_y = 0;
            this._incomingLabel.clutter_text.set_markup('');

            const [, natW] = this._currentLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._clip.width = Math.max(1, Math.ceil(natW));
            return;
        }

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
            newMarkup = Highlight.buildMarkup('♪', 0, this._sungColor, this._unsungColor);
        } else {
            const nowMono = GLib.get_monotonic_time() / 1e6;
            pos = Highlight.effectivePosition(st, nowMono);
            const sung = Highlight.sungChars(st.line, pos);
            this._lastQuant = Math.floor(sung * 4);
            newMarkup = Highlight.buildMarkup(lineText, sung, this._sungColor, this._unsungColor);
        }

        if (doSlide) {
            this._currentLabel.remove_all_transitions();
            this._incomingLabel.remove_all_transitions();
            this._clip.remove_all_transitions();

            const oldLabel = this._currentLabel;
            const newLabel = this._incomingLabel;
            this._currentLabel = newLabel;
            this._incomingLabel = oldLabel;

            newLabel.clutter_text.set_markup(newMarkup);
            const [, natW] = newLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._updateMarquee(newLabel, isPlaceholderNote ? null : st.line, pos, natW);

            const targetW = Math.max(1, Math.min(Math.ceil(natW), this._maxWidth));
            const duration = Math.max(0, this._animationMs);
            const h = this._clip.height > 0 ? this._clip.height : 24;

            if (duration > 0) {
                oldLabel.ease({
                    translation_y: -direction * h,
                    opacity: 0,
                    duration: duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    onComplete: () => {
                        if (this._destroyed) {
                            return;
                        }
                        if (oldLabel !== this._currentLabel) {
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
                    duration: duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                    onComplete: () => {
                        if (this._destroyed) {
                            return;
                        }
                    },
                });

                this._clip.ease({
                    width: targetW,
                    duration: duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                });
            } else {
                oldLabel.opacity = 0;
                oldLabel.translation_y = 0;
                oldLabel.clutter_text.set_markup('');
                newLabel.show();
                newLabel.translation_y = 0;
                newLabel.opacity = 255;
                this._clip.width = targetW;
            }
        } else {
            this._currentLabel.remove_all_transitions();
            this._incomingLabel.remove_all_transitions();
            this._clip.remove_all_transitions();

            this._incomingLabel.opacity = 0;
            this._incomingLabel.translation_y = 0;
            this._incomingLabel.clutter_text.set_markup('');

            this._currentLabel.show();
            this._currentLabel.translation_y = 0;
            this._currentLabel.opacity = 255;
            this._currentLabel.clutter_text.set_markup(newMarkup);

            const [, natW] = this._currentLabel.get_preferred_width(-1);
            this._currentNatWidth = natW;
            this._updateMarquee(this._currentLabel, isPlaceholderNote ? null : st.line, pos, natW);

            const targetW = Math.max(1, Math.min(Math.ceil(natW), this._maxWidth));
            const duration = allowTransition && !wasHidden ? Math.max(0, this._animationMs) : 0;
            if (duration > 0 && this._clip.width > 0) {
                this._clip.ease({
                    width: targetW,
                    duration: duration,
                    mode: Clutter.AnimationMode.EASE_OUT_QUAD,
                });
            } else {
                this._clip.width = targetW;
            }
        }

        if (st.status === 'Playing' && !isPlaceholderNote) {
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
            if (!st || st.status !== 'Playing' || st.lyrics_status !== 'found' ||
                !st.line || !st.line.text || this._isVertical() || this._inPanelEditMode) {
                this._tickId = 0;
                return GLib.SOURCE_REMOVE;
            }

            const nowMono = GLib.get_monotonic_time() / 1e6;
            const pos = Highlight.effectivePosition(st, nowMono);
            const sung = Highlight.sungChars(st.line, pos);
            const quant = Math.floor(sung * 4);

            if (quant !== this._lastQuant) {
                this._lastQuant = quant;
                const markup = Highlight.buildMarkup(st.line.text, sung, this._sungColor, this._unsungColor);
                this._currentLabel.clutter_text.set_markup(markup);
                const [, natW] = this._currentLabel.get_preferred_width(-1);
                this._currentNatWidth = natW;
            }

            this._updateMarquee(this._currentLabel, st.line, pos, this._currentNatWidth);
            return GLib.SOURCE_CONTINUE;
        } catch (e) {
            global.logError('[taskbar-lyrics] Tick error: ' + e);
            this._tickId = 0;
            return GLib.SOURCE_REMOVE;
        }
    }

    on_applet_removed_from_panel() {
        this._destroyed = true;
        try {
            this._stopTick();

            if (this._dbusSignalId > 0) {
                Gio.DBus.session.signal_unsubscribe(this._dbusSignalId);
                this._dbusSignalId = 0;
            }
            if (this._busWatchId > 0) {
                Gio.bus_unwatch_name(this._busWatchId);
                this._busWatchId = 0;
            }
            if (this._panelEditModeSignalId > 0) {
                global.settings.disconnect(this._panelEditModeSignalId);
                this._panelEditModeSignalId = 0;
            }
            if (this._refetchMenuItem && this._refetchSignalId > 0) {
                this._refetchMenuItem.disconnect(this._refetchSignalId);
                this._refetchSignalId = 0;
            }
            if (this.settings) {
                this.settings.finalize();
                this.settings = null;
            }

            if (this.actor) {
                this.actor.remove_all_transitions();
            }
            if (this._clip) {
                this._clip.remove_all_transitions();
            }
            if (this._currentLabel) {
                this._currentLabel.remove_all_transitions();
                this._currentLabel.destroy();
                this._currentLabel = null;
            }
            if (this._incomingLabel) {
                this._incomingLabel.remove_all_transitions();
                this._incomingLabel.destroy();
                this._incomingLabel = null;
            }
            if (this._clip) {
                this._clip.destroy();
                this._clip = null;
            }
        } catch (e) {
            global.logError('[taskbar-lyrics] Cleanup error: ' + e);
        }
    }
}

function main(metadata, orientation, panelHeight, instanceId) {
    return new TaskbarLyricsApplet(metadata, orientation, panelHeight, instanceId);
}
