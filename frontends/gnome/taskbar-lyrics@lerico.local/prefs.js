import Adw from 'gi://Adw';
import Gdk from 'gi://Gdk';
import Gio from 'gi://Gio';
import Gtk from 'gi://Gtk';

import { ExtensionPreferences } from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

function _addIntSpinRow(group, settings, key, { title, subtitle, min, max, step }, signalIds) {
    const row = Adw.SpinRow.new_with_range(min, max, step);
    row.title = title;
    row.subtitle = subtitle;
    row.numeric = true;

    let syncing = false;
    row.value = settings.get_int(key);

    row.connect('notify::value', () => {
        if (syncing) {
            return;
        }
        syncing = true;
        try {
            const next = Math.round(row.value);
            if (settings.get_int(key) !== next) {
                settings.set_int(key, next);
            }
        } finally {
            syncing = false;
        }
    });

    const id = settings.connect(`changed::${key}`, () => {
        if (syncing) {
            return;
        }
        syncing = true;
        try {
            row.value = settings.get_int(key);
        } finally {
            syncing = false;
        }
    });
    signalIds.push(id);

    group.add(row);
    return row;
}

function _addSwitchRow(group, settings, key, { title, subtitle }) {
    const row = new Adw.SwitchRow({ title, subtitle });
    settings.bind(key, row, 'active', Gio.SettingsBindFlags.DEFAULT);
    group.add(row);
    return row;
}

function _addComboRow(group, settings, key, { title, subtitle, options }, signalIds) {
    const labels = options.map(opt => opt.label);
    const values = options.map(opt => opt.value);

    const row = new Adw.ComboRow({
        title,
        subtitle,
        model: Gtk.StringList.new(labels),
    });

    let syncing = false;
    const applyFromSettings = () => {
        const current = settings.get_string(key);
        const idx = values.indexOf(current);
        row.selected = idx >= 0 ? idx : 0;
    };

    applyFromSettings();

    row.connect('notify::selected', () => {
        if (syncing) {
            return;
        }
        const selected = values[row.selected];
        if (!selected) {
            return;
        }
        syncing = true;
        try {
            if (settings.get_string(key) !== selected) {
                settings.set_string(key, selected);
            }
        } finally {
            syncing = false;
        }
    });

    const id = settings.connect(`changed::${key}`, () => {
        if (syncing) {
            return;
        }
        syncing = true;
        try {
            applyFromSettings();
        } finally {
            syncing = false;
        }
    });
    signalIds.push(id);

    group.add(row);
    return row;
}

function _addColorRow(group, settings, key, { title, subtitle, fallback }, signalIds) {
    const row = new Adw.ActionRow({ title, subtitle });
    const dialog = new Gtk.ColorDialog({ with_alpha: true });
    const button = new Gtk.ColorDialogButton({
        dialog,
        valign: Gtk.Align.CENTER,
    });

    let syncing = false;
    const applyFromSettings = () => {
        const rgba = new Gdk.RGBA();
        const raw = settings.get_string(key);
        if (!rgba.parse(raw)) {
            rgba.parse(fallback);
        }
        button.set_rgba(rgba);
    };

    applyFromSettings();

    button.connect('notify::rgba', () => {
        if (syncing) {
            return;
        }
        syncing = true;
        try {
            const rgba = button.get_rgba();
            const serialized = rgba.to_string();
            if (settings.get_string(key) !== serialized) {
                settings.set_string(key, serialized);
            }
        } finally {
            syncing = false;
        }
    });

    const id = settings.connect(`changed::${key}`, () => {
        if (syncing) {
            return;
        }
        syncing = true;
        try {
            applyFromSettings();
        } finally {
            syncing = false;
        }
    });
    signalIds.push(id);

    row.add_suffix(button);
    row.activatable_widget = button;
    group.add(row);
    return row;
}

export default class LericoPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        const signalIds = [];

        window.set_default_size(560, 560);

        const panelPage = new Adw.PreferencesPage({
            title: 'Panel',
            icon_name: 'preferences-system-symbolic',
        });

        const displayGroup = new Adw.PreferencesGroup({
            title: 'Display',
            description: 'Control where and how the active lyric line appears on the top bar.',
        });
        _addComboRow(displayGroup, settings, 'panel-box', {
            title: 'Panel position',
            subtitle: 'Section of the GNOME top bar where Lerico is placed',
            options: [
                { label: 'Left', value: 'left' },
                { label: 'Center', value: 'center' },
                { label: 'Right', value: 'right' },
            ],
        }, signalIds);
        _addIntSpinRow(displayGroup, settings, 'max-width', {
            title: 'Maximum lyric width',
            subtitle: 'Maximum horizontal width in pixels before scrolling or truncating',
            min: 100,
            max: 1200,
            step: 10,
        }, signalIds);
        _addIntSpinRow(displayGroup, settings, 'animation-ms', {
            title: 'Line transition duration',
            subtitle: 'Slide and width animation duration in milliseconds (0 disables animation)',
            min: 0,
            max: 1000,
            step: 20,
        }, signalIds);
        _addComboRow(displayGroup, settings, 'overflow-mode', {
            title: 'Long line behavior',
            subtitle: 'How to display lyric lines wider than the maximum width',
            options: [
                { label: 'Marquee scroll', value: 'marquee' },
                { label: 'Truncate with ellipsis', value: 'truncate' },
            ],
        }, signalIds);
        _addSwitchRow(displayGroup, settings, 'hide-when-paused', {
            title: 'Hide when paused',
            subtitle: 'Fade out and hide the indicator while playback is paused',
        });
        panelPage.add(displayGroup);

        const typographyGroup = new Adw.PreferencesGroup({
            title: 'Typography',
        });
        _addIntSpinRow(typographyGroup, settings, 'font-size', {
            title: 'Font size',
            subtitle: 'Custom font size in points (0 uses the panel theme default)',
            min: 0,
            max: 48,
            step: 1,
        }, signalIds);
        _addSwitchRow(typographyGroup, settings, 'bold', {
            title: 'Bold text',
            subtitle: 'Render lyric lines in bold weight',
        });
        panelPage.add(typographyGroup);

        const focusPage = new Adw.PreferencesPage({
            title: 'Focus & Colors',
            icon_name: 'preferences-color-symbolic',
        });

        const focusGroup = new Adw.PreferencesGroup({
            title: 'Focus Card',
            description: 'Customize the floating lyrics overlay.',
        });
        _addSwitchRow(focusGroup, settings, 'enable-hover-expand', {
            title: 'Enable Focus lyrics overlay',
            subtitle: 'Hover over or click the panel lyric to open Focus',
        });
        _addIntSpinRow(focusGroup, settings, 'overlay-width', {
            title: 'Floating card width',
            subtitle: 'Width of the expanded floating lyrics card in pixels',
            min: 300,
            max: 600,
            step: 10,
        }, signalIds);
        _addIntSpinRow(focusGroup, settings, 'overlay-height', {
            title: 'Floating card height',
            subtitle: 'Height of the expanded floating lyrics card in pixels',
            min: 300,
            max: 700,
            step: 10,
        }, signalIds);
        _addSwitchRow(focusGroup, settings, 'accent-tint', {
            title: 'Use album colors in Focus and the panel',
            subtitle: 'Use cover art for the card tint and default lyric colors',
        });
        focusPage.add(focusGroup);

        const colorsGroup = new Adw.PreferencesGroup({
            title: 'Colors',
            description: 'Custom colors override automatic album-art lyric tinting.',
        });
        _addColorRow(colorsGroup, settings, 'sung-color', {
            title: 'Sung text color',
            subtitle: 'Color for the already-sung portion of the lyric line',
            fallback: 'rgb(255,255,255)',
        }, signalIds);
        _addColorRow(colorsGroup, settings, 'unsung-color', {
            title: 'Unsung text color',
            subtitle: 'Color for the upcoming portion of the lyric line',
            fallback: 'rgba(255,255,255,0.45)',
        }, signalIds);
        focusPage.add(colorsGroup);

        window.add(panelPage);
        window.add(focusPage);

        window.connect('close-request', () => {
            for (const id of signalIds) {
                settings.disconnect(id);
            }
            signalIds.length = 0;
            return false;
        });
    }
}
