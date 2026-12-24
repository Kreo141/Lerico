import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const REPO_ROOT = path.resolve(__dirname, '../..');

const CINNAMON_DIR = path.join(REPO_ROOT, 'applet', 'taskbar-lyrics@local');
const GNOME_DIR = path.join(REPO_ROOT, 'frontends', 'gnome', 'taskbar-lyrics@lerico.local');
const PLASMA_HIGHLIGHT = path.join(
    REPO_ROOT,
    'frontends',
    'plasma',
    'org.taskbarlyrics.plasma',
    'contents',
    'ui',
    'highlight.js'
);

function listJsFiles(dir) {
    return fs
        .readdirSync(dir)
        .filter((f) => f.endsWith('.js'))
        .sort()
        .map((f) => path.join(dir, f));
}

function checkSyntax(filePath, { isModule = false, stripPragma = false } = {}) {
    let src = fs.readFileSync(filePath, 'utf8');
    if (stripPragma) {
        src = src.replace(/^\s*\.pragma\s+library\s*\r?\n/, '');
    }
    const args = isModule ? ['--input-type=module', '--check'] : ['--check'];
    const res = spawnSync(process.execPath, args, {
        input: src,
        encoding: 'utf8',
    });
    assert.equal(
        res.status,
        0,
        `Syntax check failed for ${path.relative(REPO_ROOT, filePath)}:\n${res.stderr}`
    );
}

// 1. Syntax-check all Cinnamon, GNOME, and Plasma JS files.
const cinnamonFiles = listJsFiles(CINNAMON_DIR);
assert.ok(cinnamonFiles.length > 0, 'Expected Cinnamon JS files');
for (const f of cinnamonFiles) {
    checkSyntax(f, { isModule: false });
}

const gnomeFiles = listJsFiles(GNOME_DIR);
assert.ok(gnomeFiles.length > 0, 'Expected GNOME JS files');
for (const f of gnomeFiles) {
    checkSyntax(f, { isModule: true });
}

assert.ok(fs.existsSync(PLASMA_HIGHLIGHT), 'Expected Plasma highlight.js');
checkSyntax(PLASMA_HIGHLIGHT, { isModule: false, stripPragma: true });

// 2. Load all three highlight.js implementations.
function loadCinnamonHighlight() {
    const src = fs.readFileSync(path.join(CINNAMON_DIR, 'highlight.js'), 'utf8');
    const mod = { exports: {} };
    new Function('module', 'exports', src)(mod, mod.exports);
    return mod.exports;
}

function loadPlasmaHighlight() {
    const raw = fs.readFileSync(PLASMA_HIGHLIGHT, 'utf8');
    const stripped = raw.replace(/^\s*\.pragma\s+library\s*\r?\n/, '');
    return new Function(
        `${stripped}\nreturn { clamp, effectiveEnd, sungChars, lineProgress, escapeHtml, parseColor, rgbaCss, buildRichText, focusColors, formatTime };`
    )();
}

const C = loadCinnamonHighlight();
const G = await import(pathToFileURL(path.join(GNOME_DIR, 'highlight.js')).href);
const P = loadPlasmaHighlight();

function assertClose(actual, expected, eps, label) {
    assert.ok(
        Math.abs(actual - expected) <= eps,
        `${label}: expected ${expected}, got ${actual}`
    );
}

// 3. clamp parity
for (const [v, lo, hi] of [
    [-5, 0, 10],
    [15, 0, 10],
    [4.5, 0, 10],
    [Number.NaN, 2, 8],
]) {
    assert.equal(G.clamp(v, lo, hi), C.clamp(v, lo, hi), `GNOME clamp(${v},${lo},${hi})`);
    assert.equal(P.clamp(v, lo, hi), C.clamp(v, lo, hi), `Plasma clamp(${v},${lo},${hi})`);
}

// 4. effectivePosition parity (Cinnamon & GNOME)
for (const [state, now] of [
    [{ status: 'Playing', position: 10.0, anchor_monotonic: 100.0, rate: 1.0 }, 102.5],
    [{ status: 'Playing', position: 10.0, anchor_monotonic: 100.0, rate: 1.5 }, 102.0],
    [{ status: 'Paused', position: 10.0, anchor_monotonic: 100.0, rate: 1.0 }, 150.0],
    [{ status: 'NoPlayer' }, 50.0],
]) {
    assertClose(G.effectivePosition(state, now), C.effectivePosition(state, now), 1e-9, 'effectivePosition');
}

// 5. effectiveEnd parity (including gap cap & emoji code points)
const endCases = [
    [{ start: 10.0, text: 'Short' }, 13.0],
    [{ start: 10.0, text: 'No next' }, null],
    [{ start: 10.0, text: '0123456789' }, 50.0],
    [{ start: 10.0, text: '😊'.repeat(10) }, 50.0], // 10 code points, 20 UTF-16 code units
    [{ start: 10.0, text: '' }, 50.0],
    [{ start: 10.0, text: 'a'.repeat(200) }, 50.0],
    [{ start: 10.0, end: 10.0, text: 'Zero dur' }, null],
    [{ start: 10.0, end: 8.0, text: 'Negative dur' }, null],
];
for (const [line, nextStart] of endCases) {
    const expected = C.effectiveEnd(line, nextStart);
    assertClose(G.effectiveEnd(line, nextStart), expected, 1e-9, `GNOME effectiveEnd(${line.text})`);
    assertClose(P.effectiveEnd(line, nextStart), expected, 1e-9, `Plasma effectiveEnd(${line.text})`);
}

// 6. sungChars & lineProgress parity (emoji code points, line-sync, word-sync array & object)
const lineOnly = { start: 10.0, end: 14.0, text: 'Hello 😊!' };
const wordTupleLine = {
    start: 10.0,
    end: 13.0,
    text: 'We are 😊 one',
    words: [
        [10.0, 11.0, 'We '],
        [11.0, 11.8, 'are '],
        [11.8, 12.2, '😊 '],
        [12.2, 13.0, 'one'],
    ],
};
const wordObjLine = {
    start: 1.0,
    end: 4.0,
    text: 'Rock & Roll',
    words: [
        { start: 1.0, end: 2.0, text: 'Rock ' },
        { start: 2.0, end: 2.0, text: '& ' }, // zero duration
        { start: 2.0, end: 4.0, text: 'Roll' },
    ],
};

for (const [line, times] of [
    [lineOnly, [9.0, 10.0, 11.25, 12.0, 13.9, 15.0]],
    [wordTupleLine, [9.5, 10.5, 11.4, 12.0, 12.6, 13.5]],
    [wordObjLine, [0.5, 1.5, 2.0, 3.0, 4.5]],
]) {
    for (const t of times) {
        assertClose(G.sungChars(line, t), C.sungChars(line, t), 1e-9, `GNOME sungChars@${t}`);
        assertClose(P.sungChars(line, t), C.sungChars(line, t), 1e-9, `Plasma sungChars@${t}`);
        assertClose(G.lineProgress(line, t), C.lineProgress(line, t), 1e-9, `GNOME lineProgress@${t}`);
        assertClose(P.lineProgress(line, t), C.lineProgress(line, t), 1e-9, `Plasma lineProgress@${t}`);
    }
}

// 7. parseColor parity
for (const col of ['#f0a', '#1a2B3c', '#1a2b3c80', 'rgb(255, 128, 0)', 'rgba(255,255,255,0.45)', 'invalid', null]) {
    const ec = C.parseColor(col);
    const gc = G.parseColor(col);
    const pc = P.parseColor(col);
    assert.equal(gc.hex, ec.hex, `GNOME parseColor hex(${col})`);
    assertClose(gc.alpha, ec.alpha, 1e-9, `GNOME parseColor alpha(${col})`);
    assert.equal(pc.hex, ec.hex, `Plasma parseColor hex(${col})`);
    assertClose(pc.alpha, ec.alpha, 1e-9, `Plasma parseColor alpha(${col})`);
}

// 8. focusColors parity
const sungStock = 'rgb(255,255,255)';
const unsungStock = 'rgba(255,255,255,0.45)';
for (const [accent, tint, s, u] of [
    ['#db6b45', true, sungStock, unsungStock],
    ['#DB6B45', true, '#00ffaa', '#abcdef'],
    ['#db6b45', false, sungStock, unsungStock],
    ['invalid', true, sungStock, unsungStock],
    ['', true, sungStock, unsungStock],
]) {
    const ef = C.focusColors(accent, tint, s, u);
    assert.deepEqual(G.focusColors(accent, tint, s, u), ef, `GNOME focusColors(${accent},${tint})`);
    assert.deepEqual(P.focusColors(accent, tint, s, u), ef, `Plasma focusColors(${accent},${tint})`);
}

// 9. Escaping parity
const special = 'Rock & Roll <Live> "2026" \'Remix\' 😊';
const expectedEsc = '&amp;&lt;&gt;&quot;&apos;';
assert.equal(C.escapeMarkup('&<>"\''), expectedEsc);
assert.equal(G.escapeMarkup('&<>"\''), expectedEsc);
assert.equal(P.escapeHtml('&<>"\''), expectedEsc);

// 10. buildMarkup / labelMarkup exact parity (Cinnamon vs GNOME) & fractional blend checks (Plasma)
for (const [txt, sungIdx, s, u] of [
    [special, 0, sungStock, unsungStock],
    [special, 7.5, sungStock, unsungStock],
    [special, 999, sungStock, unsungStock],
    ['abc', 1.5, 'rgb(255,0,0)', 'rgba(0,0,255,0.5)'],
    ['hi', 0, 'rgb(255,255,255)', 'rgba(0,0,0,0)'],
    ['', 2, sungStock, unsungStock],
]) {
    assert.equal(G.buildMarkup(txt, sungIdx, s, u), C.buildMarkup(txt, sungIdx, s, u), `buildMarkup(${txt},${sungIdx})`);
}

const focus = C.focusColors('#db6b45', true, sungStock, unsungStock);
assert.equal(G.labelMarkup('A&B', 1, focus), C.labelMarkup('A&B', 1, focus), 'labelMarkup parity');

// Plasma buildRichText: verify escaping, 3 spans on fractional index, and blended color parity.
const richEsc = P.buildRichText(special, 7.5, sungStock, unsungStock);
assert.ok(richEsc.includes('&amp;') && richEsc.includes('&lt;') && richEsc.includes('&gt;'), 'Plasma buildRichText escapes HTML');
assert.ok(richEsc.includes('😊'), 'Plasma buildRichText preserves emoji');

const richFrac = P.buildRichText('abc', 1.5, 'rgb(255,0,0)', 'rgba(0,0,255,0.5)');
const plasmaSpans = richFrac.match(/<span\s+style="[^"]+">/g) || [];
assert.equal(plasmaSpans.length, 3, `Plasma buildRichText should emit 3 spans for fractional index, got: ${richFrac}`);
assert.ok(
    richFrac.includes('rgba(128,0,128,0.75') ||
        richFrac.includes('rgba(128, 0, 128, 0.75') ||
        richFrac.includes('#800080'),
    `Plasma blended midpoint mismatch: ${richFrac}`
);

// 11. formatTime parity (GNOME & Plasma)
for (const sec of [-5, 0, 59.9, 60, 125.4]) {
    assert.equal(G.formatTime(sec), P.formatTime(sec), `formatTime(${sec})`);
}

console.log(
    `All cross-frontend JS syntax & math parity tests passed (${cinnamonFiles.length} Cinnamon, ${gnomeFiles.length} GNOME, 1 Plasma).`
);
