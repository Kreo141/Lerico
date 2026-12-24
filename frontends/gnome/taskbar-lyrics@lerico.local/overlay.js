import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Pango from 'gi://Pango';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Slider } from 'resource:///org/gnome/shell/ui/slider.js';

import {
    labelMarkup,
    focusColors,
    clamp,
    effectivePosition,
    sungChars,
    escapeMarkup,
    formatTime,
    computeOverlayPosition,
} from './highlight.js';

const MANUAL_SCROLL_RESUME_MS = 3000;
const ACTIVE_CENTER = 0.435;
const EXPAND_DURATION_MS = 240;
const CONTRACT_DURATION_MS = 190;
const SCROLL_EASE_MS = 380;

let _boxUsesOrientation = null;

function _supportsBoxOrientation() {
    if (_boxUsesOrientation !== null) {
        return _boxUsesOrientation;
    }
    const proto = St.BoxLayout.prototype;
    _boxUsesOrientation = Boolean(
        Clutter.Orientation !== undefined &&
        proto &&
        ('orientation' in proto || typeof proto.set_orientation === 'function')
    );
    return _boxUsesOrientation;
}

function _makeVBox(props = {}) {
    if (_supportsBoxOrientation()) {
        return new St.BoxLayout({
            ...props,
            orientation: Clutter.Orientation.VERTICAL,
        });
    }
    return new St.BoxLayout({
        ...props,
        vertical: true,
    });
}

function _setScrollChild(scrollView, child) {
    if (typeof scrollView.set_child === 'function') {
        scrollView.set_child(child);
    } else if (typeof scrollView.add_actor === 'function') {
        scrollView.add_actor(child);
    } else {
        scrollView.add_child(child);
    }
}

function _getVAdj(scrollView) {
    if (!scrollView) {
        return null;
    }
    if (scrollView.vadjustment) {
        return scrollView.vadjustment;
    }
    const vscroll = scrollView.vscroll ||
        (typeof scrollView.get_vscroll_bar === 'function'
            ? scrollView.get_vscroll_bar()
            : null);
    return vscroll && vscroll.adjustment ? vscroll.adjustment : null;
}

export class LyricsOverlay {
    constructor(options = {}) {
        this._width = (typeof options.width === 'number' && options.width > 0) ? options.width : 380;
        this._height = (typeof options.height === 'number' && options.height > 0) ? options.height : 440;
        this._accentTint = options.accentTint !== undefined ? Boolean(options.accentTint) : true;
        this._sungColor = options.sungColor || 'rgb(255,255,255)';
        this._unsungColor = options.unsungColor || 'rgba(255,255,255,0.45)';
        this._onSeek = typeof options.onSeek === 'function' ? options.onSeek : null;
        this._onRefetch = typeof options.onRefetch === 'function' ? options.onRefetch : null;
        this._onEnter = typeof options.onEnter === 'function' ? options.onEnter : null;
        this._onLeave = typeof options.onLeave === 'function' ? options.onLeave : null;

        this._destroyed = false;
        this._isOpen = false;
        this._pinned = false;
        this._dragging = false;
        this._dragTrack = null;
        this._dragDuration = null;
        this._settingSliderValue = false;
        this._length = 0;
        this._offset = 0;
        this._manualScrollPaused = false;
        this._manualScrollTimerId = 0;
        this._layoutIdleId = 0;
        this._lastSlideY = -12;
        this._addedToChrome = false;

        this._enterSignalId = 0;
        this._leaveSignalId = 0;
        this._hoverNotifySignalId = 0;
        this._scrollSignalId = 0;
        this._pinSignalId = 0;
        this._refetchSignalId = 0;
        this._followSignalId = 0;
        this._sliderDragBeginId = 0;
        this._sliderValueId = 0;
        this._sliderDragEndId = 0;

        this._state = null;
        this._lastTrackKey = null;
        this._lastStructureKey = null;
        this._lastArtPath = null;
        this._lastAccentColor = undefined;
        this._activeRowIndex = -1;
        this._lastQuant = null;
        this._rows = [];

        this.actor = _makeVBox({
            reactive: true,
            track_hover: true,
            clip_to_allocation: true,
            style_class: 'taskbar-lyrics-overlay',
            visible: false,
        });
        this.actor.set_size(this._width, this._height);

        if (Main.layoutManager && typeof Main.layoutManager.addChrome === 'function') {
            Main.layoutManager.addChrome(this.actor, {
                affectsStruts: false,
                affectsInputRegion: true,
                trackFullscreen: false,
            });
            this._addedToChrome = true;
        } else if (Main.uiGroup) {
            Main.uiGroup.add_child(this.actor);
        }

        this._enterSignalId = this.actor.connect('enter-event', () => {
            if (!this._destroyed && this._isOpen && this._onEnter) {
                this._onEnter();
            }
            return Clutter.EVENT_PROPAGATE;
        });

        this._leaveSignalId = this.actor.connect('leave-event', (_actor, event) => {
            if (!this._destroyed && this._onLeave) {
                if (event && typeof event.get_related === 'function') {
                    const related = event.get_related();
                    if (related && (related === this.actor ||
                        (typeof this.actor.contains === 'function' && this.actor.contains(related)))) {
                        return Clutter.EVENT_PROPAGATE;
                    }
                }
                this._onLeave();
            }
            return Clutter.EVENT_PROPAGATE;
        });

        this._hoverNotifySignalId = this.actor.connect('notify::hover', () => {
            if (this._destroyed) {
                return;
            }
            if (this.actor.hover) {
                if (this._isOpen && this._onEnter) {
                    this._onEnter();
                }
            } else if (this._onLeave) {
                this._onLeave();
            }
        });

        this._buildHeader();
        this._buildViewport();
        this._applyCardStyle(true);
    }

    get isOpen() {
        return this._isOpen;
    }

    get pinned() {
        return this._pinned;
    }

    get holdsOpen() {
        return this._pinned || this._dragging;
    }

    setPinned(pinned) {
        if (!this._destroyed) {
            this._setPinned(Boolean(pinned));
        }
    }

    containsPoint(px, py) {
        if (this._destroyed || !this.actor || !this.actor.visible) {
            return false;
        }
        const [ox, oy] = this.actor.get_transformed_position();
        const [ow, oh] = this.actor.get_transformed_size();
        return px >= ox && px <= ox + ow && py >= oy && py <= oy + oh;
    }

    syncHover() {
        if (!this._destroyed && this.actor && typeof this.actor.sync_hover === 'function') {
            this.actor.sync_hover();
        }
    }

    _setPinned(pinned) {
        this._pinned = pinned;
        if (!this._pin) {
            return;
        }
        this._pin.accessible_name = pinned ? 'Unpin lyrics' : 'Pin lyrics';
        this._pin.style = pinned
            ? `background-color: ${this._colors.accent}; color: rgb(${this._colors.base});`
            : null;
        if (this._pin.child) {
            this._pin.child.rotation_angle_z = pinned ? 0 : 35;
        }
    }

    _buildHeader() {
        const header = new St.Widget({
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
            style_class: 'taskbar-lyrics-overlay-header',
        });
        this._art = new St.Widget({
            style_class: 'taskbar-lyrics-art',
            x_expand: true,
            y_expand: true,
        });
        const shade = new St.Widget({
            style_class: 'taskbar-lyrics-shade',
            x_expand: true,
            y_expand: true,
        });
        this._blend = new St.Widget({
            style_class: 'taskbar-lyrics-blend',
            x_expand: true,
            y_expand: true,
            y_align: Clutter.ActorAlign.END,
        });
        const content = _makeVBox({
            x_expand: true,
            y_expand: true,
            style_class: 'taskbar-lyrics-header-content',
        });
        header.add_child(this._art);
        header.add_child(shade);
        header.add_child(this._blend);
        header.add_child(content);
        this.actor.add_child(header);

        const row = new St.BoxLayout({
            style_class: 'taskbar-lyrics-overlay-header-row',
            y_expand: true,
        });
        const meta = _makeVBox({
            x_expand: true,
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'taskbar-lyrics-overlay-meta',
        });
        this._titleLabel = new St.Label({ style_class: 'taskbar-lyrics-overlay-title' });
        this._artistLabel = new St.Label({ style_class: 'taskbar-lyrics-overlay-artist' });
        for (const label of [this._titleLabel, this._artistLabel]) {
            label.clutter_text.set_ellipsize(Pango.EllipsizeMode.END);
            label.clutter_text.single_line_mode = true;
            meta.add_child(label);
        }

        const actions = new St.BoxLayout({
            style_class: 'taskbar-lyrics-header-actions',
            y_align: Clutter.ActorAlign.START,
        });

        const refetchIcon = new St.Icon({
            icon_name: 'view-refresh-symbolic',
            icon_size: 16,
        });
        this._refetch = new St.Button({
            style_class: 'taskbar-lyrics-header-btn',
            child: refetchIcon,
            can_focus: true,
            track_hover: true,
            accessible_name: 'Refetch lyrics',
        });
        this._refetchSignalId = this._refetch.connect('clicked', () => {
            if (!this._destroyed && this._onRefetch) {
                this._onRefetch();
            }
        });

        const pinIcon = new St.Icon({
            icon_name: 'view-pin-symbolic',
            icon_size: 16,
        });
        pinIcon.set_pivot_point(0.5, 0.5);
        this._pin = new St.Button({
            style_class: 'taskbar-lyrics-pin',
            child: pinIcon,
            can_focus: true,
            track_hover: true,
            accessible_name: 'Pin lyrics',
        });
        this._pinSignalId = this._pin.connect('clicked', () => {
            if (!this._destroyed) {
                this._setPinned(!this._pinned);
            }
        });

        actions.add_child(this._refetch);
        actions.add_child(this._pin);
        row.add_child(meta);
        row.add_child(actions);
        content.add_child(row);

        const clock = new St.BoxLayout({ style_class: 'taskbar-lyrics-clock' });
        this._elapsed = new St.Label({ y_align: Clutter.ActorAlign.CENTER, text: '0:00' });
        this._duration = new St.Label({ y_align: Clutter.ActorAlign.CENTER, text: '–:––' });
        this._slider = new Slider(0);
        this._slider.add_style_class_name('taskbar-lyrics-slider');
        this._slider.accessible_name = 'Seek in track';
        this._slider.x_expand = true;
        this._slider.y_align = Clutter.ActorAlign.CENTER;
        this._slider.can_focus = false;
        this._slider.reactive = false;
        clock.add_child(this._elapsed);
        clock.add_child(this._slider);
        clock.add_child(this._duration);
        content.add_child(clock);

        // Preview locally during a drag. Send just one seek on release.
        this._sliderDragBeginId = this._slider.connect('drag-begin', () => {
            if (this._destroyed) {
                return;
            }
            this._dragging = true;
            this._dragTrack = this._lastTrackKey;
            this._dragDuration = this._length;
        });
        this._sliderValueId = this._slider.connect('notify::value', () => {
            if (this._destroyed || this._settingSliderValue) {
                return;
            }
            const fraction = this._slider.value;
            if (this._dragging) {
                this._elapsed.text = formatTime(fraction * (this._length || 0));
            } else {
                this._seekFraction(fraction);
            }
        });
        this._sliderDragEndId = this._slider.connect('drag-end', () => {
            // Keyboard adjustments also emit drag-end after notify::value.
            if (this._destroyed || !this._dragging) {
                return;
            }
            this._dragging = false;
            const dragValid = this._dragTrack !== null &&
                this._dragTrack === this._lastTrackKey &&
                this._dragDuration === this._length;
            this._dragTrack = null;
            this._dragDuration = null;
            if (dragValid) {
                this._seekFraction(this._slider.value);
            }
        });
    }

    _seekFraction(fraction) {
        if (this._isOpen && this._length > 0 && this._onSeek) {
            const position = this._length * clamp(fraction, 0, 1);
            this._onSeek(Math.round((position + this._offset) * 1000));
            this._resumeFollowing();
        }
    }

    _buildViewport() {
        this._viewport = new St.Widget({
            layout_manager: new Clutter.BinLayout(),
            x_expand: true,
            y_expand: true,
            clip_to_allocation: true,
            style_class: 'taskbar-lyrics-viewport-stack taskbar-lyrics-viewport',
        });

        this._scrollView = new St.ScrollView({
            style_class: 'taskbar-lyrics-scroll',
            hscrollbar_policy: St.PolicyType.NEVER,
            vscrollbar_policy: St.PolicyType.AUTOMATIC,
            reactive: true,
            x_expand: true,
            y_expand: true,
        });

        this._listBox = _makeVBox({
            style_class: 'taskbar-lyrics-list',
            x_expand: true,
        });

        _setScrollChild(this._scrollView, this._listBox);

        this._scrollSignalId = this._scrollView.connect('scroll-event', () => {
            if (this._destroyed) {
                return Clutter.EVENT_PROPAGATE;
            }
            this._manualScrollPaused = true;
            this._followButton.show();
            this._clearManualScrollTimer();
            this._manualScrollTimerId = GLib.timeout_add(
                GLib.PRIORITY_DEFAULT,
                MANUAL_SCROLL_RESUME_MS,
                () => {
                    this._manualScrollTimerId = 0;
                    if (this._destroyed) {
                        return GLib.SOURCE_REMOVE;
                    }
                    this._resumeFollowing();
                    return GLib.SOURCE_REMOVE;
                }
            );
            return Clutter.EVENT_PROPAGATE;
        });

        this._fadeTop = new St.Widget({
            style_class: 'taskbar-lyrics-fade-top',
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.START,
            reactive: false,
        });

        this._fadeBottom = new St.Widget({
            style_class: 'taskbar-lyrics-fade-bottom',
            x_expand: true,
            y_expand: true,
            x_align: Clutter.ActorAlign.FILL,
            y_align: Clutter.ActorAlign.END,
            reactive: false,
        });

        this._viewport.add_child(this._scrollView);
        this._viewport.add_child(this._fadeTop);
        this._viewport.add_child(this._fadeBottom);

        this._followButton = new St.Button({
            label: 'Now singing',
            style_class: 'taskbar-lyrics-follow',
            can_focus: true,
            x_expand: true,
            y_expand: true,
            visible: false,
        });
        // St.Button's x_align/y_align properties align its child (St.Align).
        this._followButton.set_x_align(Clutter.ActorAlign.CENTER);
        this._followButton.set_y_align(Clutter.ActorAlign.END);
        this._followSignalId = this._followButton.connect('clicked', () => {
            if (!this._destroyed) {
                this._resumeFollowing();
            }
        });
        this._viewport.add_child(this._followButton);
        this.actor.add_child(this._viewport);
    }

    _resumeFollowing() {
        this._clearManualScrollTimer();
        this._manualScrollPaused = false;
        if (this._followButton) {
            this._followButton.hide();
        }
        this._scrollToActive(true);
    }

    _clearManualScrollTimer() {
        if (this._manualScrollTimerId > 0) {
            GLib.source_remove(this._manualScrollTimerId);
            this._manualScrollTimerId = 0;
        }
    }

    _clearLayoutIdle() {
        if (this._layoutIdleId > 0) {
            GLib.source_remove(this._layoutIdleId);
            this._layoutIdleId = 0;
        }
    }

    _scheduleLayoutSync(animateScroll) {
        this._clearLayoutIdle();
        if (this._destroyed) {
            return;
        }
        this._layoutIdleId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._layoutIdleId = 0;
            if (this._destroyed || !this._isOpen) {
                return GLib.SOURCE_REMOVE;
            }
            this._scrollToActive(Boolean(animateScroll));
            if (this._state) {
                this._updateProgress(this._state, GLib.get_monotonic_time() / 1e6);
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _scrollToActive(animate) {
        if (this._destroyed || this._manualScrollPaused || !this._isOpen) {
            return;
        }
        const adj = _getVAdj(this._scrollView);
        if (!adj) {
            return;
        }

        const vpBox = this._scrollView.get_allocation_box();
        let viewportH = Math.max(0, vpBox.y2 - vpBox.y1);
        if (viewportH <= 0) {
            viewportH = adj.page_size || 0;
        }
        const maxScroll = Math.max(0, adj.upper - adj.page_size);

        let target = 0;
        if (this._activeRowIndex >= 0 && this._activeRowIndex < this._rows.length) {
            const row = this._rows[this._activeRowIndex];
            const rowBox = row.btn.get_allocation_box();
            const center = (rowBox.y1 + rowBox.y2) / 2;
            target = clamp(center - viewportH * ACTIVE_CENTER, 0, maxScroll);
        }

        if (animate && typeof adj.ease === 'function') {
            adj.ease(target, {
                duration: SCROLL_EASE_MS,
                mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
            });
        } else {
            if (typeof adj.remove_transition === 'function') {
                adj.remove_transition('value');
            }
            adj.value = target;
        }
    }

    _extractTrackMeta(state) {
        const track = (state && state.track) ? state.track : null;
        const artPath = (track && track.art_path) || (state && state.art_path) || null;
        const accentColor = (track && track.accent_color) || (state && state.accent_color) || null;
        const lines = (state && Array.isArray(state.lines))
            ? state.lines
            : ((track && Array.isArray(track.lines)) ? track.lines : []);
        return { track, artPath, accentColor, lines };
    }

    _applyCardStyle(force) {
        const { accentColor } = this._extractTrackMeta(this._state);
        const key = this._accentTint ? (accentColor || '') : 'disabled';
        if (!force && key === this._lastAccentColor) {
            return;
        }
        this._lastAccentColor = key;
        this._colors = focusColors(accentColor, this._accentTint, this._sungColor, this._unsungColor);
        const { base, accent } = this._colors;
        this.actor.style = `background-color: rgb(${base});`;
        const fade = (start, end) =>
            'background-gradient-direction: vertical;' +
            `background-gradient-start: rgba(${base},${start});` +
            `background-gradient-end: rgba(${base},${end});`;
        this._blend.style = fade(0, 1);
        this._fadeTop.style = fade(1, 0);
        this._fadeBottom.style = fade(0, 1);
        this._slider.style =
            `color: ${accent};` +
            `-barlevel-active-background-color: ${accent};` +
            `-slider-active-background-color: ${accent};`;
        this._setPinned(this._pinned);
    }

    _updateArt(artPath) {
        const path = typeof artPath === 'string' && artPath.length ? artPath : null;
        if (path === this._lastArtPath) {
            return;
        }
        this._lastArtPath = path;
        if (path && GLib.file_test(path, GLib.FileTest.EXISTS)) {
            const uri = Gio.File.new_for_path(path).get_uri().replace(/'/g, '%27');
            this._art.style = `background-image: url('${uri}'); background-size: cover; background-position: center;`;
        } else {
            this._art.style = null;
        }
    }

    _disconnectRows() {
        for (let i = 0; i < this._rows.length; i++) {
            const row = this._rows[i];
            if (row && row.btn) {
                if (row.signalId > 0) {
                    row.btn.disconnect(row.signalId);
                    row.signalId = 0;
                }
                if (row.hoverSignalId > 0) {
                    row.btn.disconnect(row.hoverSignalId);
                    row.hoverSignalId = 0;
                }
            }
        }
        this._rows = [];
    }

    _rebuildRows(lines, lyricsStatus) {
        this._disconnectRows();
        this._listBox.destroy_all_children();
        this._activeRowIndex = -1;
        this._lastQuant = null;

        this._topSpacer = new St.Widget();
        this._listBox.add_child(this._topSpacer);

        if (lyricsStatus === 'instrumental') {
            const box = _makeVBox({
                x_expand: true,
                style_class: 'taskbar-lyrics-empty-box',
            });
            const title = new St.Label({
                style_class: 'taskbar-lyrics-empty',
                text: '♪ Instrumental',
                x_align: Clutter.ActorAlign.CENTER,
            });
            const dots = new St.Label({
                style_class: 'taskbar-lyrics-empty-dots',
                text: '• • •',
                x_align: Clutter.ActorAlign.CENTER,
            });
            box.add_child(title);
            box.add_child(dots);
            this._listBox.add_child(box);
        } else if (lyricsStatus !== 'found' || !lines || lines.length === 0) {
            const box = _makeVBox({
                x_expand: true,
                style_class: 'taskbar-lyrics-empty-box',
            });
            const emptyLabel = new St.Label({
                style_class: 'taskbar-lyrics-empty',
                text: lyricsStatus === 'loading' ? 'Finding lyrics…' : 'No synced lyrics available',
                x_align: Clutter.ActorAlign.CENTER,
            });
            box.add_child(emptyLabel);
            this._listBox.add_child(box);
        } else {
            for (let i = 0; i < lines.length; i++) {
                const line = lines[i] || {};
                const rawText = (line.text !== undefined && line.text !== null) ? String(line.text) : '';
                const displayText = rawText.trim().length > 0 ? rawText : '• • •';

                const label = new St.Label({
                    style_class: 'taskbar-lyrics-row-label',
                    text: displayText,
                    x_align: Clutter.ActorAlign.START,
                    x_expand: true,
                });
                label.clutter_text.line_wrap = true;
                label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
                label.clutter_text.single_line_mode = false;
                label.clutter_text.set_ellipsize(Pango.EllipsizeMode.NONE);

                const startSec = Number.isFinite(line.start) ? line.start : 0;
                const stamp = new St.Label({
                    text: formatTime(startSec),
                    style_class: 'taskbar-lyrics-timecode',
                    y_align: Clutter.ActorAlign.CENTER,
                    visible: false,
                });
                const content = new St.BoxLayout({ x_expand: true });
                content.add_child(label);
                content.add_child(stamp);
                const btn = new St.Button({
                    style_class: 'taskbar-lyrics-row taskbar-lyrics-row-upcoming',
                    reactive: true,
                    track_hover: true,
                    x_expand: true,
                    x_align: Clutter.ActorAlign.FILL,
                    child: content,
                    can_focus: true,
                    accessible_name: `${displayText}, ${stamp.text}`,
                });
                const hoverSignalId = btn.connect('notify::hover', () => {
                    stamp.visible = btn.hover;
                });
                const signalId = btn.connect('clicked', () => {
                    if (!this._destroyed && this._onSeek) {
                        this._onSeek(Math.round(startSec * 1000));
                        this._resumeFollowing();
                    }
                });

                this._listBox.add_child(btn);
                this._rows.push({
                    btn,
                    label,
                    line,
                    rawText,
                    displayText,
                    stateClass: 'taskbar-lyrics-row-upcoming',
                    signalId,
                    hoverSignalId,
                });
            }
        }

        this._bottomSpacer = new St.Widget();
        this._listBox.add_child(this._bottomSpacer);
        this._sizeSpacers();
    }

    _sizeSpacers() {
        // Leave enough room to center even the first and last lines.
        const available = Math.max(0, this._height - 133 - 8);
        this._topSpacer.height = Math.round(available * ACTIVE_CENTER);
        this._bottomSpacer.height = Math.round(available * (1 - ACTIVE_CENTER));
    }

    _setRowStateClass(row, nextClass) {
        if (row.stateClass === nextClass) {
            return;
        }
        if (row.stateClass) {
            row.btn.remove_style_class_name(row.stateClass);
        }
        row.btn.add_style_class_name(nextClass);
        row.stateClass = nextClass;
    }

    _renderActiveRowMarkup(state, nowMono) {
        if (this._activeRowIndex < 0 || this._activeRowIndex >= this._rows.length) {
            return;
        }
        const row = this._rows[this._activeRowIndex];
        if (!row || !row.label) {
            return;
        }
        if (row.rawText.trim().length === 0) {
            row.label.clutter_text.set_markup(escapeMarkup(row.displayText));
            this._lastQuant = null;
            return;
        }
        const pos = effectivePosition(state, nowMono);
        const nextLine = (this._activeRowIndex + 1 < this._rows.length)
            ? this._rows[this._activeRowIndex + 1].line
            : null;
        const nextStart = nextLine ? nextLine.start : null;
        const sung = sungChars(row.line, pos, nextStart);
        this._lastQuant = Math.floor(sung * 4);
        row.label.clutter_text.set_markup(labelMarkup(row.rawText, sung, this._colors));
    }

    _updateActiveRow(newIndex, state, nowMono, animateScroll) {
        if (this._activeRowIndex >= 0 &&
            this._activeRowIndex < this._rows.length &&
            this._activeRowIndex !== newIndex) {
            const prev = this._rows[this._activeRowIndex];
            if (prev && prev.label) {
                prev.label.clutter_text.set_markup(escapeMarkup(prev.displayText));
            }
        }

        for (let i = 0; i < this._rows.length; i++) {
            const row = this._rows[i];
            let cls;
            if (newIndex >= 0 && i < newIndex) {
                cls = 'taskbar-lyrics-row-past';
            } else if (i === newIndex) {
                cls = 'taskbar-lyrics-row-active';
            } else {
                cls = 'taskbar-lyrics-row-upcoming';
            }
            this._setRowStateClass(row, cls);
        }

        this._activeRowIndex = newIndex;
        this._lastQuant = null;
        this._renderActiveRowMarkup(state, nowMono);

        // Let the newly active line wrap at its larger size before measuring.
        if (this._isOpen && !this._manualScrollPaused) {
            this._scheduleLayoutSync(animateScroll);
        }
    }

    _updateProgress(state, nowMono) {
        const length = state && state.track && state.track.length;
        const duration = Number.isFinite(length) && length > 0 ? length : 0;
        this._offset = state && Number.isFinite(state.offset) ? state.offset : 0;
        if (duration !== this._length) {
            if (this._dragging) {
                // Duration changed mid-drag: invalidate stale seek.
                this._dragTrack = null;
                this._dragDuration = null;
            }
            this._length = duration;
            this._slider.reactive = duration > 0;
            this._slider.can_focus = duration > 0;
            this._duration.text = duration ? formatTime(duration) : '–:––';
        }
        if (this._dragging) {
            return;
        }
        const elapsed = Math.max(0, effectivePosition(state, nowMono) - this._offset);
        const position = this._length ? Math.min(this._length, elapsed) : elapsed;
        const elapsedText = formatTime(position);
        if (this._elapsed.text !== elapsedText) {
            this._elapsed.text = elapsedText;
        }
        const fraction = this._length ? clamp(position / this._length, 0, 1) : 0;
        const pixels = Math.max(1, this._slider.width || 0);
        if (Math.round(this._slider.value * pixels) !== Math.round(fraction * pixels)) {
            this._settingSliderValue = true;
            try {
                this._slider.value = fraction;
            } finally {
                this._settingSliderValue = false;
            }
        }
    }

    updateOptions(options = {}) {
        if (this._destroyed) {
            return;
        }
        if (typeof options.width === 'number' && options.width > 0) {
            this._width = options.width;
        }
        if (typeof options.height === 'number' && options.height > 0) {
            this._height = options.height;
            if (this._topSpacer && this._bottomSpacer) {
                this._sizeSpacers();
            }
        }
        if (options.accentTint !== undefined) {
            this._accentTint = Boolean(options.accentTint);
        }
        if (options.sungColor) {
            this._sungColor = options.sungColor;
        }
        if (options.unsungColor) {
            this._unsungColor = options.unsungColor;
        }
        if (typeof options.onSeek === 'function') {
            this._onSeek = options.onSeek;
        }
        if (typeof options.onRefetch === 'function') {
            this._onRefetch = options.onRefetch;
        }
        if (typeof options.onEnter === 'function') {
            this._onEnter = options.onEnter;
        }
        if (typeof options.onLeave === 'function') {
            this._onLeave = options.onLeave;
        }

        if (this.actor) {
            this.actor.set_size(this._width, this._height);
            this._applyCardStyle(true);
        }
        if (this._state) {
            this._lastQuant = null;
            this._renderActiveRowMarkup(this._state, GLib.get_monotonic_time() / 1e6);
        }
    }

    setState(state) {
        if (this._destroyed) {
            return;
        }
        this._state = state || null;

        const { track, artPath, lines } = this._extractTrackMeta(this._state);
        if (!this._state || this._state.status === 'NoPlayer' || !track) {
            this._titleLabel.text = 'Not Playing';
            this._artistLabel.text = '';
        } else {
            this._titleLabel.text = track.title ? String(track.title) : '';
            this._artistLabel.text = track.artist ? String(track.artist) : '';
        }

        this._updateArt(artPath);
        this._applyCardStyle(false);

        const trackKey = track
            ? JSON.stringify([this._state.player, track.artist, track.title, track.album, track.length])
            : '';
        const lineCount = lines.length > 0
            ? lines.length
            : (this._state && typeof this._state.line_count === 'number' ? this._state.line_count : 0);
        const lyricsStatus = (this._state && this._state.lyrics_status)
            ? String(this._state.lyrics_status)
            : 'none';
        const provider = (this._state && this._state.provider)
            ? String(this._state.provider)
            : '';
        const structureKey = `${trackKey}::${lineCount}::${lyricsStatus}::${provider}`;

        const trackChanged = (this._lastTrackKey !== null && trackKey !== this._lastTrackKey);
        if (trackChanged && this._dragging) {
            // Keep previewing until release, but never revive a stale seek.
            this._dragTrack = null;
            this._dragDuration = null;
        }
        this._lastTrackKey = trackKey;

        const rebuilt = (structureKey !== this._lastStructureKey);
        if (rebuilt) {
            this._lastStructureKey = structureKey;
            if (trackChanged) {
                this._followButton.hide();
                this._manualScrollPaused = false;
                this._clearManualScrollTimer();
            }
            this._rebuildRows(lines, lyricsStatus);
            const adj = _getVAdj(this._scrollView);
            if (adj) {
                if (typeof adj.remove_transition === 'function') {
                    adj.remove_transition('value');
                }
                adj.value = 0;
            }
        }

        const nowMono = GLib.get_monotonic_time() / 1e6;
        const lineIndex = (this._state && typeof this._state.line_index === 'number')
            ? this._state.line_index
            : -1;

        if (rebuilt || lineIndex !== this._activeRowIndex) {
            this._updateActiveRow(lineIndex, this._state, nowMono, !rebuilt);
        } else {
            this._renderActiveRowMarkup(this._state, nowMono);
        }

        this._updateProgress(this._state, nowMono);
    }

    updateState(state) {
        return this.setState(state);
    }

    tick(state, nowMono) {
        if (!this._isOpen || this._destroyed || !state) {
            return;
        }
        this._state = state;
        const now = (typeof nowMono === 'number' && Number.isFinite(nowMono))
            ? nowMono
            : (GLib.get_monotonic_time() / 1e6);

        this._updateProgress(state, now);

        if (state.status !== 'Playing' ||
            this._activeRowIndex < 0 ||
            this._activeRowIndex >= this._rows.length) {
            return;
        }

        const row = this._rows[this._activeRowIndex];
        if (!row || !row.line || row.rawText.trim().length === 0) {
            return;
        }

        const nextLine = (this._activeRowIndex + 1 < this._rows.length)
            ? this._rows[this._activeRowIndex + 1].line
            : null;
        const nextStart = nextLine ? nextLine.start : null;
        const sung = sungChars(row.line, effectivePosition(state, now), nextStart);
        const quant = Math.floor(sung * 4);

        if (quant !== this._lastQuant) {
            this._lastQuant = quant;
            row.label.clutter_text.set_markup(labelMarkup(row.rawText, sung, this._colors));
        }
    }

    expand(anchorActor, isTopPanel) {
        if (this._destroyed || !this.actor || !anchorActor) {
            return;
        }
        this._clearLayoutIdle();
        const wasOpen = this._isOpen;
        this._isOpen = true;
        this.actor.reactive = true;
        this.actor.remove_all_transitions();

        const [ax, ay] = anchorActor.get_transformed_position();
        const [aw, ah] = anchorActor.get_transformed_size();
        const monitor = Main.layoutManager.findMonitorForActor(anchorActor) || Main.layoutManager.primaryMonitor;
        const monX = monitor ? monitor.x : 0;
        const monY = monitor ? monitor.y : 0;
        const monW = monitor ? monitor.width : 1920;
        const monH = monitor ? monitor.height : 1080;
        const topPanel = (typeof isTopPanel === 'boolean')
            ? isTopPanel
            : (ay + ah / 2) <= (monY + monH / 2);

        const pos = computeOverlayPosition(
            ax, ay, aw, ah,
            monX, monY, monW, monH,
            this._width, this._height,
            topPanel
        );
        this._lastSlideY = pos.slideY;

        this.actor.set_pivot_point(pos.pivotX, pos.pivotY);
        this.actor.set_position(pos.x, pos.y);
        if (Main.uiGroup &&
            typeof this.actor.get_parent === 'function' &&
            this.actor.get_parent() === Main.uiGroup &&
            typeof Main.uiGroup.set_child_above_sibling === 'function') {
            Main.uiGroup.set_child_above_sibling(this.actor, null);
        }

        if (!wasOpen) {
            if (!this.actor.visible) {
                this.actor.opacity = 0;
                this.actor.scale_x = 0.94;
                this.actor.scale_y = 0.94;
                this.actor.translation_y = pos.slideY;
                this.actor.show();
            }
            this.actor.ease({
                opacity: 255,
                scale_x: 1.0,
                scale_y: 1.0,
                translation_y: 0,
                duration: EXPAND_DURATION_MS,
                mode: Clutter.AnimationMode.EASE_OUT_CUBIC,
                onComplete: () => {
                    if (!this._destroyed && this._isOpen) {
                        this._scrollToActive(false);
                    }
                },
            });
        } else {
            this.actor.opacity = 255;
            this.actor.scale_x = 1.0;
            this.actor.scale_y = 1.0;
            this.actor.translation_y = 0;
            this.actor.show();
        }

        this._scheduleLayoutSync(false);
    }

    contract(onComplete) {
        if (this._destroyed || !this.actor) {
            if (!this._destroyed && onComplete) {
                onComplete();
            }
            return;
        }
        this._isOpen = false;
        this._setPinned(false);
        this._dragTrack = null;
        this._dragDuration = null;
        this._dragging = false;
        this._resumeFollowing();
        this._clearLayoutIdle();
        this.actor.reactive = false;
        this.actor.remove_all_transitions();

        if (!this.actor.visible) {
            if (typeof this.actor.set_hover === 'function') {
                this.actor.set_hover(false);
            }
            if (onComplete) {
                onComplete();
            }
            return;
        }

        this.actor.ease({
            opacity: 0,
            scale_x: 0.95,
            scale_y: 0.95,
            translation_y: this._lastSlideY,
            duration: CONTRACT_DURATION_MS,
            mode: Clutter.AnimationMode.EASE_IN_CUBIC,
            onComplete: () => {
                if (!this._destroyed && !this._isOpen && this.actor) {
                    if (typeof this.actor.set_hover === 'function') {
                        this.actor.set_hover(false);
                    }
                    this.actor.hide();
                }
                if (!this._destroyed && onComplete) {
                    onComplete();
                }
            },
        });
    }

    destroy() {
        if (this._destroyed) {
            return;
        }
        this._destroyed = true;
        this._isOpen = false;

        this._clearManualScrollTimer();
        this._clearLayoutIdle();
        this._disconnectRows();

        if (this._enterSignalId > 0 && this.actor) {
            this.actor.disconnect(this._enterSignalId);
            this._enterSignalId = 0;
        }
        if (this._leaveSignalId > 0 && this.actor) {
            this.actor.disconnect(this._leaveSignalId);
            this._leaveSignalId = 0;
        }
        if (this._hoverNotifySignalId > 0 && this.actor) {
            this.actor.disconnect(this._hoverNotifySignalId);
            this._hoverNotifySignalId = 0;
        }
        if (this._scrollSignalId > 0 && this._scrollView) {
            this._scrollView.disconnect(this._scrollSignalId);
            this._scrollSignalId = 0;
        }
        if (this._pinSignalId > 0 && this._pin) {
            this._pin.disconnect(this._pinSignalId);
            this._pinSignalId = 0;
        }
        if (this._refetchSignalId > 0 && this._refetch) {
            this._refetch.disconnect(this._refetchSignalId);
            this._refetchSignalId = 0;
        }
        if (this._followSignalId > 0 && this._followButton) {
            this._followButton.disconnect(this._followSignalId);
            this._followSignalId = 0;
        }
        if (this._slider) {
            if (this._sliderDragBeginId > 0) {
                this._slider.disconnect(this._sliderDragBeginId);
                this._sliderDragBeginId = 0;
            }
            if (this._sliderValueId > 0) {
                this._slider.disconnect(this._sliderValueId);
                this._sliderValueId = 0;
            }
            if (this._sliderDragEndId > 0) {
                this._slider.disconnect(this._sliderDragEndId);
                this._sliderDragEndId = 0;
            }
        }

        if (this.actor) {
            this.actor.remove_all_transitions();
            if (this._addedToChrome &&
                Main.layoutManager &&
                typeof Main.layoutManager.removeChrome === 'function') {
                Main.layoutManager.removeChrome(this.actor);
            } else {
                const parent = this.actor.get_parent();
                if (parent) {
                    parent.remove_child(this.actor);
                }
            }
            this._addedToChrome = false;
            this.actor.destroy();
            this.actor = null;
        }

        this._scrollView = null;
        this._listBox = null;
        this._viewport = null;
        this._fadeTop = null;
        this._fadeBottom = null;
        this._topSpacer = null;
        this._bottomSpacer = null;
        this._slider = null;
        this._pin = null;
        this._refetch = null;
        this._art = null;
        this._blend = null;
        this._followButton = null;
        this._titleLabel = null;
        this._artistLabel = null;
        this._elapsed = null;
        this._duration = null;
        this._state = null;
        this._onSeek = null;
        this._onRefetch = null;
        this._onEnter = null;
        this._onLeave = null;
    }
}

export { computeOverlayPosition };
