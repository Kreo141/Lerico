import Pango from 'gi://Pango';
import System from 'system';

import {
    labelMarkup,
    focusColors,
    clamp,
    effectivePosition,
    effectiveEnd,
    sungChars,
    lineProgress,
    escapeMarkup,
    parseColor,
    buildMarkup,
    formatTime,
    computeOverlayPosition,
} from '../../frontends/gnome/taskbar-lyrics@lerico.local/highlight.js';

let failures = 0;

function assert(cond, msg) {
    if (!cond) {
        printerr(`FAIL: ${msg}`);
        failures++;
    }
}

function assertClose(actual, expected, eps, msg) {
    if (Math.abs(actual - expected) > eps) {
        printerr(`FAIL: ${msg} (expected ${expected}, got ${actual})`);
        failures++;
    }
}

function assertPangoValid(markup, expectedPlain, msg) {
    try {
        const [ok, _attrs, plain, _accel] = Pango.parse_markup(markup, -1, '');
        assert(ok, `${msg} (Pango.parse_markup returned false)`);
        assert(plain === expectedPlain, `${msg} (plain mismatch: got "${plain}", expected "${expectedPlain}")`);
    } catch (e) {
        printerr(`FAIL: ${msg} threw ${e} on markup: ${markup}`);
        failures++;
    }
}

// 1. Core timing math
assert(clamp(-5, 0, 10) === 0, 'clamp below');
assert(clamp(15, 0, 10) === 10, 'clamp above');
assertClose(
    effectivePosition({ status: 'Playing', position: 10.0, anchor_monotonic: 100.0, rate: 1.5 }, 102.0),
    13.0,
    1e-6,
    'effectivePosition playing rate 1.5'
);
assertClose(
    effectivePosition({ status: 'Paused', position: 10.0, anchor_monotonic: 100.0, rate: 1.0 }, 150.0),
    10.0,
    1e-6,
    'effectivePosition paused stays fixed'
);
assertClose(effectiveEnd({ start: 10.0, text: '0123456789' }, 50.0), 12.2, 1e-6, 'effectiveEnd gap cap');

// 2. Line & word progress
const lineOnly = { start: 10.0, end: 14.0, text: 'Hello 😊!' };
assertClose(sungChars(lineOnly, 12.0), 4.0, 1e-6, 'line sungChars midpoint');
assertClose(lineProgress(lineOnly, 12.0), 0.5, 1e-6, 'lineProgress midpoint');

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
assertClose(sungChars(wordLine, 11.5), 5.0, 1e-6, 'word sungChars halfway second word');

// 3. Colors, escaping, and Pango markup validation
assert(escapeMarkup('&<>"\'') === '&amp;&lt;&gt;&quot;&apos;', 'escapeMarkup XML entities');
const parsedRgba = parseColor('rgba(255,255,255,0.45)');
assert(parsedRgba.hex === '#ffffff' && Math.abs(parsedRgba.alpha - 0.45) < 1e-6, 'parseColor rgba');

const sungCol = 'rgb(255,255,255)';
const unsungCol = 'rgba(255,255,255,0.45)';
const specialText = 'Rock & Roll <Live> "2026" \'Remix\' 😊';

assertPangoValid(buildMarkup(specialText, 0, sungCol, unsungCol), specialText, 'buildMarkup at 0');
assertPangoValid(buildMarkup(specialText, 7.5, sungCol, unsungCol), specialText, 'buildMarkup midpoint');
assertPangoValid(buildMarkup(specialText, 999, sungCol, unsungCol), specialText, 'buildMarkup full');

const blended = buildMarkup('abc', 1.5, 'rgb(255,0,0)', 'rgba(0,0,255,0.5)');
assertPangoValid(blended, 'abc', 'buildMarkup blended 3-span');
assert(blended.includes('foreground="#800080"'), 'buildMarkup midpoint blend is #800080');

const zeroAlpha = buildMarkup('hi', 0, 'rgb(255,255,255)', 'rgba(0,0,0,0)');
assertPangoValid(zeroAlpha, 'hi', 'buildMarkup zero alpha stays valid');
assert(zeroAlpha.includes('fgalpha="1"'), 'buildMarkup clamps fgalpha min to 1');

const focus = focusColors('#db6b45', true, sungCol, unsungCol);
assert(focus.sung === focus.accent && focus.sung !== focus.unsung, 'focusColors tints stock colors');
const custom = focusColors('#db6b45', true, '#00ffaa', '#abcdef');
assert(custom.sung === '#00ffaa' && custom.unsung === '#abcdef', 'focusColors preserves custom colors');
const fallback = focusColors('bad', true, sungCol, unsungCol);
assert(fallback.accent === '#ffb48d', 'focusColors invalid accent falls back to peach');

const label = labelMarkup('A&B', 1, focus);
assertPangoValid(label, '\u200bA&B', 'labelMarkup valid Pango with ZWSP prefix');
assert(label.startsWith('\u200b<span') && label.includes('>A</span>'), 'labelMarkup keeps ZWSP outside spans');

// 4. Time formatting and overlay positioning
assert(formatTime(0) === '0:00', 'formatTime zero');
assert(formatTime(-3) === '0:00', 'formatTime negative clamps');
assert(formatTime(125.9) === '2:05', 'formatTime floors seconds');

const topPos = computeOverlayPosition(900, 0, 120, 32, 0, 0, 1920, 1080, 380, 440, true);
assert(topPos.x === 770 && topPos.y === 40 && topPos.pivotY === 0.0 && topPos.slideY === -12, 'top panel position');
const clampedRight = computeOverlayPosition(1850, 0, 60, 32, 0, 0, 1920, 1080, 380, 440, true);
assert(clampedRight.x === 1530, 'overlay right edge clamped to monitor');

if (failures > 0) {
    printerr(`${failures} test(s) failed.`);
    System.exit(1);
}
print('All GNOME GJS highlight.js tests passed.');
