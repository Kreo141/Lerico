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

    set_size(w, h) {
        this.width = w;
        this.height = h;
    }

    set_x_align(align) { this.actorXAlign = align; }
    set_y_align(align) { this.actorYAlign = align; }
    set_pivot_point() {}

    set_position() {}

    set_child(child) {
        this._children = child ? [child] : [];
    }

    destroy_all_children() {
        this._children = [];
    }

    get_allocation_box() {
        return { x1: 0, y1: 0, x2: this.width, y2: this.height };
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
            slider: {
                Slider: class extends FakeActor {
                    constructor(value) {
                        super();
                        this.actor = new FakeActor({ width: 200 });
                        this.value = value;
                    }
                    setValue(value) { this.value = value; }
                },
            },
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

    // B. Enter and wait 120ms -> opens overlay with a persistent panel lyric
    applet.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet._overlayOpen === true, 'overlay opens after 120ms');
    assert(spyInstance.expandCalls === 1, 'overlay.expand called once');
    assert(applet._clip.opacity === 255, 'panel lyric remains visible while open');
    assert(applet.actor.visible === true, 'applet.actor remains visible while overlay open');

    // Tick loop should run even when line_index === -1 while overlay is open
    assert(applet._tickId > 0, 'tick loop runs while overlay open even when line_index < 0');
    const prevTickCalls = spyInstance.tickCalls;
    timerHub.advanceBy(66);
    assert(spyInstance.tickCalls > prevTickCalls, 'overlay.tick invoked during 33ms tick loop');

    // C. State update while overlay open keeps the current panel lyric visible
    applet._applyState(Object.assign({}, playingState, {
        line_index: 0,
        line: { text: 'First lyric line', start: 5.0, end: 8.0 },
    }));
    assert(applet._clip.opacity === 255, 'panel lyric stays visible across state updates while overlay open');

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

// --- Part 3: Stuck-overlay regression tests (watchdog, width freeze, contract reactivity, chrome, explicit dismiss) ---
{
    const timerHub = createFakeTimerHub();
    const { mockImports, mockGlobal } = createMockEnv(timerHub);

    // Extend mock env for pointer tracking, stage capture, chrome registration, and real LyricsOverlay
    let pointerPos = [850, 1055]; // Inside applet actor [800..960, 1040..1080]
    let appletSyncHoverCalls = 0;
    let overlaySyncHoverCalls = 0;
    const chromeLog = { added: [], removed: [] };

    mockGlobal.get_pointer = () => [pointerPos[0], pointerPos[1]];
    mockGlobal.stage = new FakeActor();

    mockImports.gi.Clutter.EventType = {
        KEY_PRESS: 1,
        BUTTON_PRESS: 2,
    };
    mockImports.gi.Clutter.KEY_Escape = 0xff1b;

    mockImports.gi.St.Align = { START: 0, MIDDLE: 1, END: 2 };
    mockImports.gi.St.Bin = FakeActor;
    mockImports.gi.Pango.WrapMode = { WORD: 0, CHAR: 1, WORD_CHAR: 2 };
    mockImports.gi.GLib.PRIORITY_DEFAULT_IDLE = 200;
    mockImports.gi.GLib.FileTest = { EXISTS: 1 };
    mockImports.gi.GLib.file_test = () => false;
    mockImports.gi.GLib.idle_add = (_prio, cb) => timerHub.timeoutAdd(0, 0, cb);

    mockImports.ui.main.layoutManager.addChrome = (actor, params) => {
        chromeLog.added.push({ actor, params });
        mockImports.ui.main.uiGroup.add_child(actor);
    };
    mockImports.ui.main.layoutManager.removeChrome = (actor) => {
        chromeLog.removed.push(actor);
        mockImports.ui.main.uiGroup.remove_child(actor);
    };

    // Real LyricsOverlay with deferred contract ease so we can test brushing during closing fade
    const overlayMod = loadOverlay(repoRoot, mockImports, highlightMod);
    const realOverlay = new overlayMod.LyricsOverlay({ width: 380, height: 440 });
    assert(chromeLog.added.length === 1 && chromeLog.added[0].params.affectsInputRegion === true,
        'LyricsOverlay registers actor with Main.layoutManager.addChrome');

    let brushEnters = 0;
    let deferredContractComplete = null;
    realOverlay._onEnter = () => { brushEnters++; };
    realOverlay.actor.ease = (params) => {
        realOverlay.actor.lastEase = Object.assign({}, params);
        if (!realOverlay.isOpen && typeof params.onComplete === 'function') {
            deferredContractComplete = params.onComplete;
        } else if (typeof params.onComplete === 'function') {
            params.onComplete();
        }
    };
    realOverlay.actor.set_pivot_point = () => {};
    realOverlay.actor.set_position = () => {};
    realOverlay.actor.set_size = (w, h) => {
        realOverlay.actor.width = w;
        realOverlay.actor.height = h;
    };
    realOverlay.actor.get_parent = () => mockImports.ui.main.uiGroup;
    realOverlay.actor.get_transformed_position = () => [700, 592];
    realOverlay.actor.get_transformed_size = () => [380, 440];
    realOverlay.actor.set_hover = (v) => { realOverlay.actor.hover = v; };
    realOverlay.actor.sync_hover = () => { overlaySyncHoverCalls++; };

    const anchorActor = new FakeActor();
    realOverlay.expand(anchorActor, mockImports.gi.St.Side.BOTTOM);
    assert(realOverlay.isOpen === true && realOverlay.actor.reactive === true,
        'LyricsOverlay.expand sets reactive=true');

    const seeks = [];
    const first = { start: 0, end: 5, text: 'First' };
    const second = { start: 5, end: 10, text: 'Second' };
    const sample = {
        status: 'Playing', lyrics_status: 'found', position: 2.5, offset: 0.5,
        track: { title: 'Low Tide', length: 100, accent_color: '#db6b45' },
        lines: [first, second], line: first, line_index: 0,
    };
    realOverlay.updateOptions({ onSeek: ms => seeks.push(ms) });
    realOverlay.setState(sample);
    timerHub.advanceBy(0);
    assert(realOverlay._elapsed.text === '0:02' && realOverlay._duration.text === '1:40',
        'clock uses media time, excluding the lyric offset');
    const slider = realOverlay._slider;
    assertClose(slider.value, 0.02, 1e-6, 'slider reflects track fraction');
    slider.emit('drag-begin');
    slider.value = 0.65;
    slider.emit('value-changed', slider.value);
    realOverlay.tick(sample, 10);
    assert(realOverlay.holdsOpen && seeks.length === 0 && realOverlay._elapsed.text === '1:05',
        'scrubbing holds the overlay and previews locally without sending seeks');
    slider.emit('drag-end');
    assert(!realOverlay.holdsOpen && seeks.length === 1 && seeks[0] === 65500,
        'releasing sends one seek with offset compensation');
    slider.emit('value-changed', 0.3);
    slider.emit('drag-end');
    assert(seeks.length === 2 && seeks[1] === 30500, 'keyboard seek is not dispatched twice');

    realOverlay._scrollView.emit('scroll-event');
    assert(realOverlay._followButton.visible && realOverlay._manualScrollPaused,
        'manual scrolling exposes the follow button');
    realOverlay._followButton.emit('clicked');
    assert(!realOverlay._followButton.visible && !realOverlay._manualScrollPaused &&
        realOverlay._manualScrollTimerId === 0, 'Now singing resumes immediately');
    realOverlay._scrollView.emit('scroll-event');
    timerHub.advanceBy(3000);
    assert(!realOverlay._followButton.visible && !realOverlay._manualScrollPaused,
        'automatic return hides the follow button');
    realOverlay._scrollView.emit('scroll-event');
    realOverlay._rows[1].btn.emit('clicked');
    assert(seeks[2] === 5000 && !realOverlay._manualScrollPaused,
        'lyric click uses the original lyric timestamp and resumes following');
    slider.emit('drag-begin');
    realOverlay.setState(Object.assign({}, sample, { track: { title: 'Next', length: 140 } }));
    slider.emit('drag-end');
    assert(seeks.length === 3, 'track change during scrubbing cancels the old seek');
    const originalTrack = { ...sample, player: 'playerA' };
    for (const replacement of [
        { ...originalTrack, player: 'playerB' },
        { ...originalTrack, track: { ...sample.track, length: 140 } },
    ]) {
        realOverlay.setState(originalTrack);
        slider.emit('drag-begin');
        slider.value = 0.65;
        slider.emit('value-changed', slider.value);
        realOverlay.setState(replacement);
        slider.emit('drag-end');
        assert(seeks.length === 3, 'player or duration change cancels a same-title drag');
    }
    slider.emit('drag-begin');
    realOverlay.setState(originalTrack);
    realOverlay.setState({ ...originalTrack, track: { ...sample.track, length: 140 } });
    slider.emit('drag-end');
    assert(seeks.length === 3, 'returning to the starting track cannot revive a cancelled drag');
    realOverlay.setState(Object.assign({}, sample, { track: { title: 'Stream', length: 0 } }));
    slider.emit('value-changed', 0.1);
    assert(!slider.actor.reactive && seeks.length === 3, 'unknown duration disables scrubbing');
    realOverlay._pin.emit('clicked');
    assert(realOverlay.pinned && realOverlay.holdsOpen, 'pin holds the overlay open');
    realOverlay._scrollView.emit('scroll-event');
    realOverlay.contract();
    assert(!realOverlay.holdsOpen && realOverlay._manualScrollTimerId === 0,
        'dismissal resets pin and manual scroll state');
    assert(realOverlay.isOpen === false && realOverlay.actor.reactive === false,
        'LyricsOverlay.contract immediately sets reactive=false');
    // Simulate pointer brushing the fading overlay during the 190ms contract animation
    realOverlay.actor.emit('enter-event');
    realOverlay.actor.hover = true;
    realOverlay.actor.emit('notify::hover');
    assert(brushEnters === 0, 'brushing fading overlay during contract() does not trigger onEnter');
    if (deferredContractComplete) {
        deferredContractComplete();
    }
    assert(realOverlay.actor.hover === false && realOverlay.actor.visible === false,
        'contract() completion clears hover and hides overlay');

    realOverlay.destroy();
    assert(chromeLog.removed.length === 1, 'LyricsOverlay.destroy calls Main.layoutManager.removeChrome');

    // Now test TaskbarLyricsApplet watchdog, width freeze, and explicit dismissals
    let contextMenuOpenCb = null;
    class BaseAppletWithMenu {
        constructor() {
            this.actor = new FakeActor();
            this.actor.sync_hover = () => { appletSyncHoverCalls++; };
            this._applet_context_menu = {
                addMenuItem() {},
                connect(sig, cb) {
                    if (sig === 'open-state-changed') {
                        contextMenuOpenCb = cb;
                    }
                    return 77;
                },
                disconnect() { contextMenuOpenCb = null; },
            };
        }
        setAllowedLayout() {}
        set_applet_tooltip() {}
    }
    mockImports.ui.applet.Applet = BaseAppletWithMenu;

    let overlayBox = { x: 700, y: 592, w: 380, h: 440, visible: false };
    let spy2 = null;
    class WatchdogSpyOverlay {
        constructor(opts) {
            this.opts = opts;
            this.expandCalls = 0;
            this.contractCalls = 0;
            this.destroyed = false;
            spy2 = this;
        }
        updateOptions() {}
        setState() {}
        tick() {}
        containsPoint(px, py) {
            return overlayBox.visible &&
                px >= overlayBox.x && px <= overlayBox.x + overlayBox.w &&
                py >= overlayBox.y && py <= overlayBox.y + overlayBox.h;
        }
        syncHover() { overlaySyncHoverCalls++; }
        expand() {
            this.expandCalls++;
            overlayBox.visible = true;
        }
        contract() {
            this.contractCalls++;
            overlayBox.visible = false;
        }
        destroy() {
            this.destroyed = true;
            overlayBox.visible = false;
        }
    }

    const appletMod2 = loadApplet(repoRoot, mockImports, mockGlobal, highlightMod, { LyricsOverlay: WatchdogSpyOverlay });
    const applet2 = appletMod2.main({ uuid: 'taskbar-lyrics@local' }, mockImports.gi.St.Side.BOTTOM, 40, 2);

    let prefWidth = 240;
    applet2._currentLabel.get_preferred_width = () => [prefWidth, prefWidth];

    const baseState = {
        version: 1,
        status: 'Playing',
        player: 'spotify',
        track: { artist: 'Artist', title: 'Song', album: 'Album', length: 180.0 },
        lyrics_status: 'found',
        provider: 'lrclib',
        line_index: 0,
        line_count: 10,
        line: { text: 'Wide lyric line here', start: 1.0, end: 5.0 },
        position: 2.0,
        anchor_monotonic: 0.0,
        rate: 1.0,
    };

    applet2._applyState(baseState);
    assert(applet2._clip.width === 240, 'initial clip width matches wide lyric line');

    // 1. Open overlay with pointer inside applet
    pointerPos = [850, 1055];
    applet2.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet2._overlayOpen === true && applet2._hoverWatchTimerId > 0,
        'watchdog starts when overlay opens');

    // 2. Shorter lyric line arrives while open -> width frozen until close
    prefWidth = 40;
    applet2._applyState(Object.assign({}, baseState, {
        line_index: 1,
        line: { text: 'Hi', start: 5.0, end: 8.0 },
    }));
    assert(applet2._clip.width === 240, 'clip width does not shrink out from under pointer while overlay is open');
    assert(applet2._pendingClipWidth === 40, 'pending clip width recorded for close');

    // 3. Move pointer away WITHOUT emitting leave-event (simulating missed crossing event)
    pointerPos = [100, 100];
    timerHub.advanceBy(120 + 220);
    assert(applet2._overlayOpen === false, 'pointer watchdog closes overlay after missed leave-event');
    assert(applet2._appletHovered === false, 'pointer watchdog clears stuck _appletHovered');
    assert(appletSyncHoverCalls > 0, 'pointer watchdog calls actor.sync_hover()');
    assert(applet2._clip.width === 40 && applet2._pendingClipWidth === null,
        'pending clip width applied when overlay closes');
    assert(applet2._hoverWatchTimerId === 0, 'watchdog stops after overlay closes');
    assert(mockGlobal.stage.signalCount('captured-event') === 0,
        'stage captured-event disconnected after overlay closes');

    // 4. Clicking opens immediately and a pin prevents automatic dismissal.
    pointerPos = [850, 1055];
    applet2.actor.emit('enter-event');
    applet2.on_applet_clicked({});
    assert(applet2._overlayOpen && !applet2._hoverOpenTimerId, 'click opens before the hover timeout');
    spy2.holdsOpen = spy2.pinned = true;
    pointerPos = [100, 100];
    applet2.actor.emit('leave-event');
    mockGlobal.stage.emit('captured-event', {
        type: () => mockImports.gi.Clutter.EventType.BUTTON_PRESS,
        get_coords: () => pointerPos,
    });
    timerHub.advanceBy(500);
    assert(applet2._overlayOpen, 'outside click and pointer watchdog respect a pin');
    applet2._applyState(Object.assign({}, baseState, { lyrics_status: 'loading', line: null }));
    assert(applet2._overlayOpen, 'pin stays active while the next track is loading');
    applet2._applyState(baseState);
    applet2.on_applet_clicked({});
    assert(!applet2._overlayOpen, 'panel click dismisses a pinned overlay');
    spy2.holdsOpen = spy2.pinned = false;

    // Explicit dismissal via applet click
    pointerPos = [850, 1055];
    applet2.on_applet_clicked({});
    spy2.holdsOpen = spy2.pinned = true;
    applet2._applyState({ ...baseState, lyrics_status: 'loading', line: null });
    assert(applet2._overlayOpen, 'pinned loading card is available to dismiss');
    applet2.on_applet_clicked({});
    spy2.holdsOpen = spy2.pinned = false;
    assert(!applet2._shouldShow && !applet2._canExpandOverlay(),
        'dismissing a loading card immediately ends the pinned visibility exception');
    applet2.on_applet_clicked({});
    assert(!applet2._overlayOpen, 'loading card cannot reopen during fade-out');
    applet2._applyState(baseState);
    applet2.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet2._overlayOpen === true, 'overlay opens for click-dismiss test');
    applet2.on_applet_clicked({});
    assert(applet2._overlayOpen === false, 'clicking applet closes open overlay immediately');

    // 5. Explicit dismissal via context menu open
    applet2.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet2._overlayOpen === true && typeof contextMenuOpenCb === 'function',
        'overlay opens for context-menu dismiss test');
    contextMenuOpenCb(applet2._applet_context_menu, true);
    assert(applet2._overlayOpen === false, 'opening applet context menu closes overlay immediately');

    // 6. Stage captured-event: click inside overlay keeps open, click outside or Escape closes
    applet2.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet2._overlayOpen === true && mockGlobal.stage.signalCount('captured-event') === 1,
        'stage captured-event connected while overlay open');

    mockGlobal.stage.emit('captured-event', {
        type: () => mockImports.gi.Clutter.EventType.BUTTON_PRESS,
        get_coords: () => [750, 700], // Inside overlay
    });
    assert(applet2._overlayOpen === true, 'clicking inside overlay does not dismiss it');

    mockGlobal.stage.emit('captured-event', {
        type: () => mockImports.gi.Clutter.EventType.BUTTON_PRESS,
        get_coords: () => [200, 200], // Outside both
    });
    assert(applet2._overlayOpen === false, 'clicking outside overlay and applet dismisses overlay');

    applet2.actor.emit('enter-event');
    timerHub.advanceBy(120);
    assert(applet2._overlayOpen === true, 'overlay opens for Escape-dismiss test');
    mockGlobal.stage.emit('captured-event', {
        type: () => mockImports.gi.Clutter.EventType.KEY_PRESS,
        get_key_symbol: () => mockImports.gi.Clutter.KEY_Escape,
    });
    assert(applet2._overlayOpen === false, 'pressing Escape dismisses overlay');

    applet2.on_applet_removed_from_panel();
    assert(applet2._hoverWatchTimerId === 0 &&
        applet2.actor.signalCount('notify::hover') === 0 &&
        mockGlobal.stage.signalCount('captured-event') === 0 &&
        contextMenuOpenCb === null,
        'removal cleans up watchdog, notify::hover, stage capture, and context menu signals');
}

if (failures > 0) {
    printerr(failures + ' test(s) failed.');
    System.exit(1);
}
print('All hover logic and overlay positioning tests passed.');
