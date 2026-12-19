'use strict';

const Gio = imports.gi.Gio;
const GLib = imports.gi.GLib;
const Pango = imports.gi.Pango;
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

function loadHighlight(repoRoot) {
    const path = GLib.build_filenamev([repoRoot, 'applet', 'taskbar-lyrics@local', 'highlight.js']);
    const file = Gio.File.new_for_path(path);
    const [ok, contents] = file.load_contents(null);
    if (!ok) {
        throw new Error('Failed to load ' + path);
    }
    const src = new TextDecoder('utf-8').decode(contents);
    const mod = { exports: {} };
    const fn = new Function('module', 'exports', src);
    fn(mod, mod.exports);
    return mod.exports;
}

let failures = 0;

function assert(cond, msg) {
    if (!cond) {
        printerr('FAIL: ' + msg);
        failures++;
    }
}

function assertClose(actual, expected, eps, msg) {
    if (Math.abs(actual - expected) > eps) {
        printerr('FAIL: ' + msg + ' (expected ' + expected + ', got ' + actual + ')');
        failures++;
    }
}

function assertPangoValid(markup, expectedPlain, msg) {
    try {
        const [ok, _attrs, plain, _accel] = Pango.parse_markup(markup, -1, '');
        assert(ok, msg + ' (Pango.parse_markup returned false)');
        assert(plain === expectedPlain, msg + ' (plain text mismatch: got "' + plain + '", expected "' + expectedPlain + '")');
    } catch (e) {
        printerr('FAIL: ' + msg + ' threw ' + e + ' on markup: ' + markup);
        failures++;
    }
}

const repoRoot = getRepoRoot();
const H = loadHighlight(repoRoot);

// 1. clamp
assert(H.clamp(-5, 0, 10) === 0, 'clamp below');
assert(H.clamp(15, 0, 10) === 10, 'clamp above');
assert(H.clamp(4.5, 0, 10) === 4.5, 'clamp inside');

// 2. effectivePosition
assertClose(
    H.effectivePosition({ status: 'Playing', position: 10.0, anchor_monotonic: 100.0, rate: 1.0 }, 102.5),
    12.5,
    1e-6,
    'effectivePosition playing rate 1.0'
);
assertClose(
    H.effectivePosition({ status: 'Playing', position: 10.0, anchor_monotonic: 100.0, rate: 1.5 }, 102.0),
    13.0,
    1e-6,
    'effectivePosition playing rate 1.5'
);
assertClose(
    H.effectivePosition({ status: 'Paused', position: 10.0, anchor_monotonic: 100.0, rate: 1.0 }, 150.0),
    10.0,
    1e-6,
    'effectivePosition paused stays fixed'
);

// 3. effectiveEnd & gap cap
assertClose(
    H.effectiveEnd({ start: 10.0, text: 'Short' }, 13.0),
    13.0,
    1e-6,
    'effectiveEnd uses nextStart'
);
assertClose(
    H.effectiveEnd({ start: 10.0, text: 'No next' }, null),
    15.0,
    1e-6,
    'effectiveEnd defaults to start + 5'
);
// Gap > 10s: text len = 10 -> clamp(0.07*10 + 1.5, 2.0, 10.0) = 2.2
assertClose(
    H.effectiveEnd({ start: 10.0, text: '0123456789' }, 50.0),
    12.2,
    1e-6,
    'effectiveEnd gap cap clamps to 0.07*len + 1.5'
);
// Gap > 10s with empty text -> clamp(1.5, 2.0, 10.0) = 2.0
assertClose(
    H.effectiveEnd({ start: 10.0, text: '' }, 50.0),
    12.0,
    1e-6,
    'effectiveEnd gap cap minimum 2.0'
);
// Gap > 10s with very long text (200 chars) -> clamped to 10.0
assertClose(
    H.effectiveEnd({ start: 10.0, text: 'a'.repeat(200) }, 50.0),
    20.0,
    1e-6,
    'effectiveEnd gap cap maximum 10.0'
);
// end <= start -> start + 0.5
assertClose(
    H.effectiveEnd({ start: 10.0, end: 10.0, text: 'Zero dur' }, null),
    10.5,
    1e-6,
    'effectiveEnd zero duration becomes start + 0.5'
);

// 4. Line-level sungChars & lineProgress
const lineOnly = { start: 10.0, end: 14.0, text: 'Hello 😊!' }; // 8 code points (emoji is 1 code point)
assert(Array.from(lineOnly.text).length === 8, 'emoji code point length check');
assertClose(H.sungChars(lineOnly, 9.0), 0.0, 1e-6, 'line sungChars before start');
assertClose(H.sungChars(lineOnly, 12.0), 4.0, 1e-6, 'line sungChars midpoint');
assertClose(H.sungChars(lineOnly, 15.0), 8.0, 1e-6, 'line sungChars after end');
assertClose(H.lineProgress(lineOnly, 12.0), 0.5, 1e-6, 'lineProgress midpoint');

// 5. Word-level sungChars & lineProgress
const wordLine = {
    start: 10.0,
    end: 13.0,
    text: 'We are one',
    words: [
        [10.0, 11.0, 'We '],
        [11.0, 12.0, 'are '],
        [12.0, 13.0, 'one'],
    ],
};
assertClose(H.sungChars(wordLine, 9.5), 0.0, 1e-6, 'word sungChars before first word');
assertClose(H.sungChars(wordLine, 10.5), 1.5, 1e-6, 'word sungChars halfway first word');
assertClose(H.sungChars(wordLine, 11.5), 5.0, 1e-6, 'word sungChars halfway second word');
assertClose(H.sungChars(wordLine, 13.5), 10.0, 1e-6, 'word sungChars after last word');
assertClose(H.lineProgress(wordLine, 11.5), 0.5, 1e-6, 'word lineProgress');

// 6. parseColor
const c1 = H.parseColor('rgb(255, 128, 0)');
assert(c1.hex === '#ff8000' && Math.abs(c1.alpha - 1.0) < 1e-6, 'parseColor rgb');

const c2 = H.parseColor('rgba(255,255,255,0.45)');
assert(c2.hex === '#ffffff' && Math.abs(c2.alpha - 0.45) < 1e-6, 'parseColor rgba');

const c3 = H.parseColor('#1a2B3c');
assert(c3.hex === '#1a2b3c' && Math.abs(c3.alpha - 1.0) < 1e-6, 'parseColor hex');

// 7. escapeMarkup & buildMarkup + Pango validation
const specialText = 'Rock & Roll <Live> "2026" \'Remix\' 😊';
assert(
    H.escapeMarkup('&<>"\'') === '&amp;&lt;&gt;&quot;&apos;',
    'escapeMarkup escapes all 5 XML special chars'
);

const sungCol = 'rgb(255,255,255)';
const unsungCol = 'rgba(255,255,255,0.45)';

const m0 = H.buildMarkup(specialText, 0, sungCol, unsungCol);
assertPangoValid(m0, specialText, 'buildMarkup at 0');

const mMid = H.buildMarkup(specialText, 7.5, sungCol, unsungCol);
assertPangoValid(mMid, specialText, 'buildMarkup fractional midpoint');

const mFull = H.buildMarkup(specialText, 999, sungCol, unsungCol);
assertPangoValid(mFull, specialText, 'buildMarkup at end');

// Verify blended character is present in fractional markup (3 spans: sung prefix, blended char, unsung suffix)
const mFrac = H.buildMarkup('abc', 1.5, 'rgb(255,0,0)', 'rgba(0,0,255,0.5)');
assertPangoValid(mFrac, 'abc', 'buildMarkup blended 3-span');
const spanMatches = mFrac.match(/<span foreground="(#[0-9a-f]{6})" fgalpha="(\d+)">/g) || [];
assert(spanMatches.length === 3, 'buildMarkup produces 3 spans for fractional index');
// Midpoint blend between (255,0,0,1.0) and (0,0,255,0.5) => #800080, alpha 0.75 => fgalpha ~ 49151
assert(mFrac.indexOf('foreground="#800080"') !== -1, 'buildMarkup blended color is #800080');

// Verify fgalpha bounds [1, 65535] even at alpha=0
const mZeroAlpha = H.buildMarkup('hi', 0, 'rgb(255,255,255)', 'rgba(0,0,0,0)');
assertPangoValid(mZeroAlpha, 'hi', 'buildMarkup zero alpha stays Pango-valid');
assert(mZeroAlpha.indexOf('fgalpha="1"') !== -1, 'buildMarkup clamps fgalpha min to 1');

// 8. Album colors apply to the defaults, never to custom colors or the timing text.
const focus = H.focusColors('#db6b45', true, sungCol, unsungCol);
assert(focus.sung === focus.accent && focus.sung !== focus.unsung, 'accent highlights stock lyrics');
const custom = H.focusColors('#db6b45', true, '#00ffaa', '#abcdef');
assert(custom.sung === '#00ffaa' && custom.unsung === '#abcdef', 'custom colors override Focus');
const off = H.focusColors('#db6b45', false, sungCol, unsungCol);
assert(off.sung === sungCol && off.unsung === unsungCol, 'tint off restores the configured colors');
const fallback = H.focusColors('invalid', true, sungCol, unsungCol);
assert(fallback.accent === '#ffb48d', 'missing or malformed accent uses peach');
const label = H.labelMarkup('A&B', 1, focus);
assertPangoValid(label, '\u200bA&B', 'the St theme foreground cannot override the first span');
assert(label.startsWith('\u200b<span') && label.includes('>A</span>'), 'timing excludes the zero-width prefix');

if (failures > 0) {
    printerr(failures + ' test(s) failed.');
    System.exit(1);
}
print('All highlight.js tests passed.');
