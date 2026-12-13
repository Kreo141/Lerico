'use strict';

const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const System = imports.system;

function getRepoRoot() {
    const stack = (new Error()).stack || '';
    const lines = stack.split('\n');
    for (let i = 0; i < lines.length; i++) {
        const match = lines[i].match(/@(.+?):\d+:\d+$/);
        if (match && match[1] !== '<command line>') {
            let scriptPath = match[1];
            if (!GLib.path_is_absolute(scriptPath)) {
                scriptPath = GLib.build_filenamev([GLib.get_current_dir(), scriptPath]);
            }
            const scriptDir = GLib.path_get_dirname(scriptPath);
            return GLib.canonicalize_filename('../..', scriptDir);
        }
    }
    return GLib.get_current_dir();
}

function readTextFile(path) {
    const file = Gio.File.new_for_path(path);
    const [ok, contents] = file.load_contents(null);
    if (!ok) {
        throw new Error('Failed to read ' + path);
    }
    return new TextDecoder('utf-8').decode(contents);
}

let failures = 0;

function assert(cond, msg) {
    if (!cond) {
        printerr('FAIL: ' + msg);
        failures++;
    }
}

function assertClose(actual, expected, eps, msg) {
    if (typeof actual !== 'number' || Number.isNaN(actual) || Math.abs(actual - expected) > eps) {
        printerr('FAIL: ' + msg + ' (expected ' + expected + ', got ' + actual + ')');
        failures++;
    }
}

function createFakeTimerHub() {
    let nextId = 1;
    let nowMs = 0;
    const timers = new Map();

    return {
        timeoutAdd(_priority, delayMs, cb) {
            const id = nextId++;
            timers.set(id, {
                id,
                fireAt: nowMs + delayMs,
                intervalMs: delayMs,
                cb,
            });
            return id;
        },
        sourceRemove(id) {
            return timers.delete(id);
        },
        activeCount() {
            return timers.size;
        },
        hasTimer(id) {
            return timers.has(id);
        },
        nowMicros() {
            return nowMs * 1000;
        },
        advanceBy(ms) {
            const target = nowMs + ms;
            while (true) {
                let earliest = null;
                for (const t of timers.values()) {
                    if (t.fireAt <= target && (!earliest || t.fireAt < earliest.fireAt || (t.fireAt === earliest.fireAt && t.id < earliest.id))) {
                        earliest = t;
                    }
                }
                if (!earliest) {
                    break;
                }
                nowMs = earliest.fireAt;
                const keep = earliest.cb();
                if (keep === true || keep === GLib.SOURCE_CONTINUE) {
                    if (timers.has(earliest.id)) {
                        earliest.fireAt = nowMs + earliest.intervalMs;
                    }
                } else {
                    timers.delete(earliest.id);
                }
            }
            nowMs = target;
        },
    };
}

class FakeActor {
    constructor(props) {
        this._signals = new Map();
        this._nextSignalId = 1;
        this._styles = new Set();
        this._children = [];
        this.opacity = 255;
        this.visible = true;
        this.width = 0;
        this.height = 0;
        this.translation_x = 0;
        this.translation_y = 0;
        this.reactive = false;
        this.track_hover = false;
        this.lastEase = null;
        this.transitionsRemoved = 0;
        this.destroyed = false;
        this.clutter_text = {
            single_line_mode: false,
            line_wrap: false,
            _markup: '',
            _ellipsize: 0,
            set_ellipsize(mode) { this._ellipsize = mode; },
            set_markup(m) { this._markup = m; },
        };
        if (props) {
            Object.assign(this, props);
        }
    }

    connect(signal, fn) {
        const id = this._nextSignalId++;
        if (!this._signals.has(signal)) {
            this._signals.set(signal, new Map());
        }
        this._signals.get(signal).set(id, fn);
        return id;
    }

    disconnect(id) {
        for (const map of this._signals.values()) {
            if (map.delete(id)) {
                return true;
            }
        }
        return false;
    }

    emit(signal, ...args) {
        const map = this._signals.get(signal);
        if (!map) {
            return;
        }
        for (const fn of Array.from(map.values())) {
            fn(this, ...args);
        }
    }

    signalCount(signal) {
        const map = this._signals.get(signal);
        return map ? map.size : 0;
    }

    add_child(child) {
        this._children.push(child);
    }

    remove_child(child) {
        const idx = this._children.indexOf(child);
        if (idx >= 0) {
            this._children.splice(idx, 1);
        }
    }

    add_style_class_name(cls) {
        this._styles.add(cls);
    }

    remove_style_class_name(cls) {
        this._styles.delete(cls);
    }

    remove_all_transitions() {
        this.transitionsRemoved++;
    }

    ease(params) {
        this.lastEase = Object.assign({}, params);
        if (typeof params.opacity === 'number') {
            this.opacity = params.opacity;
        }
        if (typeof params.translation_y === 'number') {
            this.translation_y = params.translation_y;
        }
        if (typeof params.width === 'number') {
            this.width = params.width;
        }
        if (typeof params.onComplete === 'function') {
            params.onComplete();
        }
    }

    show() {
        this.visible = true;
    }

    hide() {
        this.visible = false;
    }

    get_preferred_width(_forHeight) {
        return [120, 120];
    }

    get_transformed_position() {
        return [800, 1040];
    }

    get_transformed_size() {
        return [160, 40];
    }

    destroy() {
        this.destroyed = true;
    }
}

function createMockEnv(timerHub) {
    const St = {
        Side: { TOP: 0, RIGHT: 1, BOTTOM: 2, LEFT: 3 },
        PolicyType: { NEVER: 0, AUTOMATIC: 1, ALWAYS: 2 },
        IconType: { SYMBOLIC: 0, FULLCOLOR: 1 },
        Widget: FakeActor,
        Label: FakeActor,
        BoxLayout: FakeActor,
        ScrollView: FakeActor,
        DrawingArea: FakeActor,
        Icon: FakeActor,
        Button: FakeActor,
    };

    const Clutter = {
        ActorAlign: { FILL: 0, START: 1, CENTER: 2, END: 3 },
        AnimationMode: { LINEAR: 0, EASE_OUT_QUAD: 1, EASE_OUT_CUBIC: 2, EASE_IN_CUBIC: 3 },
        EVENT_PROPAGATE: false,
        EVENT_STOP: true,
        BinLayout: class BinLayout {},
    };

    const Pango = {
        EllipsizeMode: { NONE: 0, START: 1, MIDDLE: 2, END: 3 },
    };

    const GdkPixbuf = {
        Pixbuf: {
            new_from_file_at_scale() { return null; },
            new_from_stream_at_scale() { return null; },
        },
    };

    const Cairo = {
        Operator: { CLEAR: 0, SOURCE: 1, OVER: 2 },
    };

    const uiGroup = new FakeActor();
    const Main = {
        uiGroup,
        layoutManager: {
            uiGroup,
            findMonitorForActor() {
                return { x: 0, y: 0, width: 1920, height: 1080 };
            },
        },
    };

    class BaseApplet {
        constructor(_orientation, _panelHeight, _instanceId) {
            this.actor = new FakeActor();
            this._applet_context_menu = { addMenuItem() {} };
            this._tooltip = '';
        }
        setAllowedLayout() {}
        set_applet_tooltip(tip) { this._tooltip = tip; }
    }

    const Applet = {
        Applet: BaseApplet,
        AllowedLayout: { HORIZONTAL: 0, VERTICAL: 1, BOTH: 2 },
    };

    const Settings = {
        AppletSettings: class AppletSettings {
            constructor(target) {
                this._target = target;
            }
            bind() {}
            finalize() {}
        },
    };

    const PopupMenu = {
        PopupMenuItem: class PopupMenuItem {
            constructor(label) {
                this.label = label;
            }
            connect() { return 1; }
            disconnect() {}
        },
    };

    const mockGLib = {
        PRIORITY_DEFAULT: 0,
        SOURCE_REMOVE: false,
        SOURCE_CONTINUE: true,
        timeout_add: (prio, ms, cb) => timerHub.timeoutAdd(prio, ms, cb),
        source_remove: (id) => timerHub.sourceRemove(id),
        get_monotonic_time: () => timerHub.nowMicros(),
        Variant: function Variant(sig, val) { return { sig, val }; },
        VariantType: function VariantType(sig) { return { sig }; },
    };

    const dbusCalls = [];
    const mockGio = {
        DBusSignalFlags: { NONE: 0 },
        DBusCallFlags: { NONE: 0 },
        BusType: { SESSION: 0 },
        BusNameWatcherFlags: { NONE: 0 },
        DBus: {
            session: {
                signal_subscribe() { return 101; },
                signal_unsubscribe() {},
                call(name, path, iface, method, params, replyType, flags, timeout, cancellable, cb) {
                    dbusCalls.push({ name, path, iface, method, params });
                    if (cb) {
                        // Do not invoke callback unless needed
                    }
                },
            },
        },
        bus_watch_name() { return 202; },
        bus_unwatch_name() {},
    };

    const mockGlobal = {
        settings: {
            get_boolean() { return false; },
            connect() { return 303; },
            disconnect() {},
        },
        logError(msg) {
            printerr('LOGERROR: ' + msg);
        },
    };

    const mockImports = {
        gi: {
            St,
            Clutter,
            Pango,
            GdkPixbuf,
            Cairo,
            GLib: mockGLib,
            Gio: mockGio,
        },
        cairo: Cairo,
        ui: {
            main: Main,
            applet: Applet,
            settings: Settings,
            popupMenu: PopupMenu,
        },
    };

    return { mockImports, mockGlobal, dbusCalls };
}

function loadHighlight(repoRoot) {
    const path = GLib.build_filenamev([repoRoot, 'applet', 'taskbar-lyrics@local', 'highlight.js']);
    const src = readTextFile(path);
    const mod = { exports: {} };
    const fn = new Function('module', 'exports', src);
    fn(mod, mod.exports);
    return mod.exports;
}

function loadOverlay(repoRoot, mockImports, highlightMod) {
    const path = GLib.build_filenamev([repoRoot, 'applet', 'taskbar-lyrics@local', 'overlay.js']);
    const src = readTextFile(path);
    const mod = { exports: {} };
    const req = (id) => {
        if (id === './highlight') {
            return highlightMod;
        }
        throw new Error('Unexpected require in overlay.js: ' + id);
    };
    const fn = new Function('require', 'exports', 'module', 'imports', src);
    fn(req, mod.exports, mod, mockImports);
    return mod.exports;
}

function loadApplet(repoRoot, mockImports, mockGlobal, highlightMod, overlayMockMod) {
    const path = GLib.build_filenamev([repoRoot, 'applet', 'taskbar-lyrics@local', 'applet.js']);
    const src = readTextFile(path);
    const mod = { exports: {} };
    const req = (id) => {
        if (id === './highlight') {
            return highlightMod;
        }
        if (id === './overlay') {
            return overlayMockMod;
        }
        throw new Error('Unexpected require in applet.js: ' + id);
    };
    const wrapped = src + '\nmodule.exports = { TaskbarLyricsApplet, main };';
    const fn = new Function('require', 'exports', 'module', 'imports', 'global', wrapped);
    fn(req, mod.exports, mod, mockImports, mockGlobal);
    return mod.exports;
}

const repoRoot = getRepoRoot();
const highlightMod = loadHighlight(repoRoot);

// --- Part 1: computeOverlayPosition tests ---
try {
    const timerHub = createFakeTimerHub();
    const { mockImports } = createMockEnv(timerHub);
    const overlayMod = loadOverlay(repoRoot, mockImports, highlightMod);
    const computeOverlayPosition = overlayMod.computeOverlayPosition;

    assert(typeof computeOverlayPosition === 'function', 'overlay.js exports computeOverlayPosition');

    if (typeof computeOverlayPosition === 'function') {
        // 1. Bottom panel centering
        const bottomCentered = computeOverlayPosition(800, 1040, 200, 40, 0, 0, 1920, 1080, 380, 440, false);
        assertClose(bottomCentered.x, 710, 1e-6, 'bottom panel centering x');
        assertClose(bottomCentered.y, 592, 1e-6, 'bottom panel y sits 8px above panel');
        assertClose(bottomCentered.pivotX, 0.5, 1e-6, 'bottom panel centering pivotX');
        assertClose(bottomCentered.pivotY, 1, 1e-6, 'bottom panel pivotY is 1');
        assertClose(bottomCentered.slideY, 12, 1e-6, 'bottom panel slideY is 12');

        // 2. Left monitor edge clamping (10 px margin) with non-zero monX
        const leftClamped = computeOverlayPosition(105, 1040, 60, 40, 100, 0, 1920, 1080, 380, 440, false);
        assertClose(leftClamped.x, 110, 1e-6, 'left edge clamped to monX + 10');
        assertClose(leftClamped.pivotX, 0.5, 1e-6, 'left clamped pivotX is 0.5');
        assertClose(leftClamped.pivotY, 1, 1e-6, 'left clamped pivotY is 1');

        // 3. Right monitor edge clamping (10 px margin)
        const rightClamped = computeOverlayPosition(1950, 1040, 60, 40, 100, 0, 1920, 1080, 380, 440, false);
        assertClose(rightClamped.x, 100 + 1920 - 380 - 10, 1e-6, 'right edge clamped to monX + monW - cardW - 10');
        assertClose(rightClamped.pivotX, 0.5, 1e-6, 'right clamped pivotX is 0.5');
        assertClose(rightClamped.pivotY, 1, 1e-6, 'right clamped pivotY is 1');

        // 4. Top panel
        const topPanel = computeOverlayPosition(800, 0, 200, 40, 0, 0, 1920, 1080, 380, 440, true);
        assertClose(topPanel.x, 710, 1e-6, 'top panel centering x');
        assertClose(topPanel.y, 48, 1e-6, 'top panel y sits 8px below panel');
        assertClose(topPanel.pivotX, 0.5, 1e-6, 'top panel pivotX is 0.5');
        assertClose(topPanel.pivotY, 0, 1e-6, 'top panel pivotY is 0');
        assertClose(topPanel.slideY, -12, 1e-6, 'top panel slideY is -12');
    }
} catch (e) {
    printerr('FAIL: Part 1 (overlay.js computeOverlayPosition): ' + e);
    failures++;
}

// --- Part 2: Applet hover state machine & lifecycle tests ---
{
    const timerHub = createFakeTimerHub();
    const { mockImports, mockGlobal, dbusCalls } = createMockEnv(timerHub);

    let spyInstance = null;
    class SpyLyricsOverlay {
        constructor(opts) {
            this.opts = opts;
            this.expandCalls = 0;
            this.contractCalls = 0;
            this.setStateCalls = 0;
            this.tickCalls = 0;
            this.updateOptionsCalls = 0;
            this.destroyed = false;
            this._open = false;
            spyInstance = this;
        }
        updateOptions(opts) {
            this.updateOptionsCalls++;
            this.opts = Object.assign({}, this.opts, opts);
        }
        setState(st) {
            this.setStateCalls++;
            this.lastState = st;
        }
        tick(st, nowMono) {
            this.tickCalls++;
            this.lastTick = { st, nowMono };
        }
        expand(anchor, orientation) {
            this.expandCalls++;
            this._open = true;
            this.lastExpand = { anchor, orientation };
        }
        contract(onComplete) {
            this.contractCalls++;
            this._open = false;
            if (typeof onComplete === 'function') {
                onComplete();
            }
        }
        isOpen() {
            return this._open;
        }
        destroy() {
            this.destroyed = true;
            this._open = false;
        }
    }

    const appletMod = loadApplet(repoRoot, mockImports, mockGlobal, highlightMod, { LyricsOverlay: SpyLyricsOverlay });
    const applet = appletMod.main({ uuid: 'taskbar-lyrics@local' }, mockImports.gi.St.Side.BOTTOM, 40, 1);

    assert(applet.actor.reactive === true && applet.actor.track_hover === true, 'applet actor enables reactive & track_hover');
    assert(applet.actor.signalCount('enter-event') === 1, 'enter-event connected once');
    assert(applet.actor.signalCount('leave-event') === 1, 'leave-event connected once');

    const playingState = {
        version: 1,
        status: 'Playing',
        player: 'spotify',
        track: { artist: 'Artist', title: 'Song', album: 'Album', length: 180.0 },
        lyrics_status: 'found',
        provider: 'lrclib',
        line_index: -1,
        line_count: 10,
        line: null,
        position: 2.0,
        anchor_monotonic: 0.0,
        rate: 1.0,
    };

    applet._applyState(playingState);
    assert(applet._shouldShow === true, 'applet is visible for found + Playing');

    // A. Rapid enter -> leave within 120ms cancels open timer, never opens
    applet.actor.emit('enter-event');
    assert(applet._hoverOpenTimerId > 0, 'enter-event schedules open timer');
    const firstTimerId = applet._hoverOpenTimerId;
    // Duplicate enter-event must NOT allocate a second timer
    applet.actor.emit('enter-event');
    assert(applet._hoverOpenTimerId === firstTimerId, 'duplicate enter-event does not create duplicate open timer');

    timerHub.advanceBy(60);
    applet.actor.emit('leave-event');
    assert(applet._hoverOpenTimerId === 0, 'leave-event before 120ms cancels open timer');
    timerHub.advanceBy(200);
    assert(applet._overlayOpen === false && spyInstance.expandCalls === 0, 'rapid hover leave prevents opening');

    // B. Enter and wait 120ms -> opens overlay and fades inner clip without hiding actor
    applet.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet._overlayOpen === true, 'overlay opens after 120ms');
    assert(spyInstance.expandCalls === 1, 'overlay.expand called once');
    assert(applet._clip.opacity === 0, 'inner clip faded to opacity 0 while open');
    assert(applet.actor.visible === true, 'applet.actor remains visible while overlay open');

    // Tick loop should run even when line_index === -1 while overlay is open
    assert(applet._tickId > 0, 'tick loop runs while overlay open even when line_index < 0');
    const prevTickCalls = spyInstance.tickCalls;
    timerHub.advanceBy(66);
    assert(spyInstance.tickCalls > prevTickCalls, 'overlay.tick invoked during 33ms tick loop');

    // C. State update while overlay open keeps _clip.opacity === 0
    applet._applyState(Object.assign({}, playingState, {
        line_index: 0,
        line: { text: 'First lyric line', start: 5.0, end: 8.0 },
    }));
    assert(applet._clip.opacity === 0, 'inner clip remains opacity 0 across state updates while overlay open');

    // D. Applet leave -> overlay enter within 220ms keeps overlay open (zero flicker)
    applet.actor.emit('leave-event');
    assert(applet._hoverCloseTimerId > 0, 'leave-event schedules close timer');
    timerHub.advanceBy(100);
    spyInstance.opts.onEnter();
    assert(applet._hoverCloseTimerId === 0, 'overlay onEnter cancels pending close timer');
    timerHub.advanceBy(300);
    assert(applet._overlayOpen === true && spyInstance.contractCalls === 0, 'overlay remains open across applet->overlay gap');

    // E. Overlay leave -> wait 220ms closes overlay and restores _clip
    spyInstance.opts.onLeave();
    assert(applet._hoverCloseTimerId > 0, 'overlay onLeave schedules close timer');
    timerHub.advanceBy(220);
    assert(applet._overlayOpen === false, 'overlay closes after 220ms unhovered');
    assert(spyInstance.contractCalls === 1, 'overlay.contract called once');
    assert(applet._clip.opacity === 255, 'inner clip restored to opacity 255 on close');

    // F. Seek callback dispatches D-Bus Command
    spyInstance.opts.onSeek(42500);
    const seekCall = dbusCalls.find((c) => c.method === 'Command');
    assert(Boolean(seekCall), 'onSeek triggers D-Bus Command method');
    if (seekCall) {
        assert(
            seekCall.params.val[0] === JSON.stringify({ action: 'seek', position_ms: 42500 }),
            'Command payload contains seek action and position_ms'
        );
    }

    // G. Playback becomes Stopped while overlay is open -> immediately closes before hiding actor
    applet.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet._overlayOpen === true, 'overlay reopened for stop test');
    applet._applyState(Object.assign({}, playingState, { status: 'Stopped' }));
    assert(applet._overlayOpen === false, 'Stopped state closes overlay immediately');
    assert(spyInstance.contractCalls === 2, 'contract called when playback stops');
    assert(applet._appletHovered === false && applet._overlayHovered === false, 'hover flags reset when hidden');

    // H. Cleanup on removal cancels timers, disconnects events, destroys overlay
    applet._applyState(playingState);
    applet.actor.emit('enter-event');
    assert(applet._hoverOpenTimerId > 0, 'open timer active before removal');
    applet.on_applet_removed_from_panel();
    assert(applet._hoverOpenTimerId === 0 && applet._hoverCloseTimerId === 0, 'removal cancels hover timers');
    assert(applet.actor.signalCount('enter-event') === 0, 'removal disconnects enter-event');
    assert(applet.actor.signalCount('leave-event') === 0, 'removal disconnects leave-event');
    assert(spyInstance.destroyed === true, 'removal destroys overlay');
}

if (failures > 0) {
    printerr(failures + ' test(s) failed.');
    System.exit(1);
}
print('All hover logic and overlay positioning tests passed.');
