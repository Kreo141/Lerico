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

const repoRoot = getRepoRoot();
const appletDirPath = GLib.build_filenamev([repoRoot, 'applet', 'taskbar-lyrics@local']);
const appletDir = Gio.File.new_for_path(appletDirPath);

let failed = false;

const enumerator = appletDir.enumerate_children(
    'standard::name,standard::type',
    Gio.FileQueryInfoFlags.NONE,
    null
);

const jsFiles = [];
let info;
while ((info = enumerator.next_file(null)) !== null) {
    const name = info.get_name();
    if (name.endsWith('.js')) {
        jsFiles.push(name);
    }
}
enumerator.close(null);
jsFiles.sort();

if (jsFiles.length === 0) {
    printerr('FAIL: No .js files found in ' + appletDirPath);
    System.exit(1);
}

const requiredJsFiles = ['applet.js', 'highlight.js', 'overlay.js'];
for (let i = 0; i < requiredJsFiles.length; i++) {
    if (jsFiles.indexOf(requiredJsFiles[i]) === -1) {
        printerr('FAIL: Missing required JS file: ' + requiredJsFiles[i]);
        failed = true;
    }
}

for (let i = 0; i < jsFiles.length; i++) {
    const name = jsFiles[i];
    const fullPath = GLib.build_filenamev([appletDirPath, name]);
    try {
        const src = readTextFile(fullPath);
        new Function('require', 'exports', 'module', '__meta', '__dirname', '__filename', src);
        print('OK   ' + name);
    } catch (e) {
        printerr('FAIL ' + name + ': ' + e);
        failed = true;
    }
}

const jsonFiles = ['metadata.json', 'settings-schema.json'];
for (let i = 0; i < jsonFiles.length; i++) {
    const name = jsonFiles[i];
    const fullPath = GLib.build_filenamev([appletDirPath, name]);
    try {
        const src = readTextFile(fullPath);
        const parsed = JSON.parse(src);
        if (name === 'metadata.json') {
            if (!parsed.uuid || !parsed.name || !parsed.version) {
                throw new Error('Missing required metadata fields');
            }
        }
        if (name === 'settings-schema.json') {
            const expectedKeys = [
                'max-width',
                'sung-color',
                'unsung-color',
                'animation-ms',
                'overflow-mode',
                'hide-when-paused',
                'font-size',
                'bold',
                'enable-hover-expand',
                'overlay-width',
                'overlay-height',
                'accent-tint',
            ];
            for (let k = 0; k < expectedKeys.length; k++) {
                const key = expectedKeys[k];
                if (!parsed[key] || typeof parsed[key] !== 'object') {
                    throw new Error('Missing setting key: ' + key);
                }
            }
        }
        print('OK   ' + name);
    } catch (e) {
        printerr('FAIL ' + name + ': ' + e);
        failed = true;
    }
}

if (failed) {
    System.exit(1);
}
print('All syntax and JSON checks passed.');
