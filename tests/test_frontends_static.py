import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import unittest
import xml.etree.ElementTree as ET

REPO_ROOT = Path(__file__).resolve().parents[1]
GNOME_DIR = REPO_ROOT / "frontends" / "gnome" / "taskbar-lyrics@lerico.local"
PLASMA_DIR = REPO_ROOT / "frontends" / "plasma" / "org.taskbarlyrics.plasma"
WAYBAR_DIR = REPO_ROOT / "frontends" / "waybar"
XFCE_SCRIPT = REPO_ROOT / "frontends" / "xfce" / "lerico-xfce-genmon.sh"

CINNAMON_SETTING_KEYS = {
    "max-width",
    "sung-color",
    "unsung-color",
    "animation-ms",
    "overflow-mode",
    "hide-when-paused",
    "font-size",
    "bold",
    "enable-hover-expand",
    "overlay-width",
    "overlay-height",
    "accent-tint",
}

PLASMA_SETTING_KEYS = {
    "maxWidth",
    "sungColor",
    "unsungColor",
    "overflowMode",
    "hideWhenPaused",
    "fontSize",
    "bold",
    "overlayWidth",
    "overlayHeight",
    "accentTint",
    "bridgePort",
}


def _strip_comments_and_strings(text: str) -> str:
    """Strip // and /* */ comments and single/double-quoted string literals for brace/code checks."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            out.append("\n")
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        elif ch in ('"', "'"):
            quote = ch
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                elif text[i] == quote:
                    i += 1
                    break
                else:
                    i += 1
            out.append('""')
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _strip_jsonc(text: str) -> str:
    """Strip JSONC comments and trailing commas while preserving strings."""
    out = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        nxt = text[i + 1] if i + 1 < n else ""
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                elif c == '"':
                    i += 1
                    break
                else:
                    i += 1
        elif ch == "/" and nxt == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                i += 1
            i += 2
        else:
            out.append(ch)
            i += 1
    cleaned = "".join(out)
    return re.sub(r",(\s*[}\]])", r"\1", cleaned)


def _has_balanced_braces(text: str) -> bool:
    stripped = _strip_comments_and_strings(text)
    depth = 0
    for ch in stripped:
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


class TestFrontendsStatic(unittest.TestCase):
    def test_gnome_metadata_schema_and_sources(self) -> None:
        meta = json.loads((GNOME_DIR / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["uuid"], "taskbar-lyrics@lerico.local")
        self.assertEqual(meta["settings-schema"], "org.gnome.shell.extensions.taskbar-lyrics")
        self.assertIn("name", meta)
        self.assertIn("description", meta)
        self.assertIn("version", meta)
        for ver in ("45", "46", "47", "48"):
            self.assertIn(ver, meta["shell-version"])

        schema_dir = GNOME_DIR / "schemas"
        schema_xml = schema_dir / "org.gnome.shell.extensions.taskbar-lyrics.gschema.xml"
        root = ET.parse(schema_xml).getroot()
        schemas = root.findall("schema")
        self.assertEqual(len(schemas), 1)
        schema = schemas[0]
        self.assertEqual(schema.attrib["id"], "org.gnome.shell.extensions.taskbar-lyrics")
        self.assertEqual(schema.attrib["path"], "/org/gnome/shell/extensions/taskbar-lyrics/")
        keys = {el.attrib["name"] for el in schema.findall("key")}
        expected_keys = CINNAMON_SETTING_KEYS | {"panel-box"}
        self.assertTrue(expected_keys.issubset(keys), f"Missing GNOME keys: {expected_keys - keys}")

        compiler = shutil.which("glib-compile-schemas")
        if compiler:
            res = subprocess.run(
                [compiler, "--strict", "--dry-run", str(schema_dir)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(res.returncode, 0, res.stderr)

        for fname in ("extension.js", "overlay.js", "prefs.js", "highlight.js"):
            src = (GNOME_DIR / fname).read_text(encoding="utf-8")
            self.assertNotIn("imports.gi", src, f"{fname} must use GNOME 45+ ESM gi:// imports")

        highlight_src = (GNOME_DIR / "highlight.js").read_text(encoding="utf-8")
        self.assertNotIn("gi://", highlight_src, "GNOME highlight.js must stay pure ESM for Node tests")

        ext_src = (GNOME_DIR / "extension.js").read_text(encoding="utf-8")
        self.assertRegex(ext_src, r"export\s+default\s+class\b.*extends\s+Extension")

        prefs_src = (GNOME_DIR / "prefs.js").read_text(encoding="utf-8")
        self.assertIn("resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js", prefs_src)

        css = (GNOME_DIR / "stylesheet.css").read_text(encoding="utf-8")
        self.assertTrue(_has_balanced_braces(css), "GNOME stylesheet.css has unbalanced braces")

    def test_plasma_metadata_config_and_qml(self) -> None:
        meta = json.loads((PLASMA_DIR / "metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta.get("KPackageStructure"), "Plasma/Applet")
        self.assertEqual(str(meta.get("X-Plasma-API-Minimum-Version")), "6.0")

        for forbidden in ("X-Plasma-MainScript", "X-Plasma-API", "ServiceTypes"):
            self.assertNotIn(forbidden, meta, f"Forbidden KF5 key {forbidden} in Plasma metadata.json")
            self.assertNotIn(forbidden, meta.get("KPlugin", {}))

        kplugin = meta["KPlugin"]
        self.assertEqual(kplugin["Id"], "org.taskbarlyrics.plasma")
        for key in ("Name", "Description", "Icon", "Version", "Category", "License"):
            self.assertIn(key, kplugin)

        main_xml = PLASMA_DIR / "contents" / "config" / "main.xml"
        root = ET.parse(main_xml).getroot()
        ns = ""
        if root.tag.startswith("{"):
            ns = root.tag.split("}")[0] + "}"
        groups = [g for g in root.findall(f"{ns}group") if g.attrib.get("name") == "General"]
        self.assertEqual(len(groups), 1)
        entries = {e.attrib["name"] for e in groups[0].findall(f"{ns}entry")}
        self.assertTrue(PLASMA_SETTING_KEYS.issubset(entries), f"Missing KConfigXT keys: {PLASMA_SETTING_KEYS - entries}")

        config_qml = (PLASMA_DIR / "contents" / "config" / "config.qml").read_text(encoding="utf-8")
        self.assertIn("configGeneral.qml", config_qml)
        self.assertTrue(_has_balanced_braces(config_qml))
        self.assertNotRegex(config_qml, r"\bimport\s+QtQuick\s+2\.")

        ui_dir = PLASMA_DIR / "contents" / "ui"
        forbidden_patterns = (
            (r"\bPlasmaCore\.DataSource\b", "Plasma 5 PlasmaCore.DataSource"),
            (r"\bPlasmaCore\.Units\b", "Plasma 5 PlasmaCore.Units"),
            (r"\bPlasmaCore\.Theme\b", "Plasma 5 PlasmaCore.Theme"),
            (r"\bPlasmaCore\.IconItem\b", "Plasma 5 PlasmaCore.IconItem"),
            (r"\bimport\s+QtQuick\s+2\.", "versioned QtQuick 2.x import"),
            (r"\bPlasmoid\.compactRepresentation\b", "Plasma 5 attached Plasmoid.compactRepresentation"),
            (r"\bPlasmoid\.fullRepresentation\b", "Plasma 5 attached Plasmoid.fullRepresentation"),
            (r"\bPlasmoid\.hideOnWindowDeactivate\b", "Plasma 5 attached Plasmoid.hideOnWindowDeactivate"),
            (r"\bPlasmoid\.toolTipMainText\b", "Plasma 5 attached Plasmoid.toolTipMainText"),
        )
        for qml_name in ("main.qml", "CompactRepresentation.qml", "FullRepresentation.qml", "configGeneral.qml"):
            path = ui_dir / qml_name
            src = path.read_text(encoding="utf-8")
            self.assertTrue(_has_balanced_braces(src), f"{qml_name} has unbalanced braces")
            code_only = _strip_comments_and_strings(src)
            for pattern, label in forbidden_patterns:
                self.assertNotRegex(code_only, pattern, f"{qml_name} contains {label}")

        main_qml = _strip_comments_and_strings((ui_dir / "main.qml").read_text(encoding="utf-8"))
        self.assertRegex(main_qml, r"\bPlasmoidItem\s*\{")

        cfg_qml = (ui_dir / "configGeneral.qml").read_text(encoding="utf-8")
        for key in PLASMA_SETTING_KEYS:
            self.assertIn(f"cfg_{key}", cfg_qml, f"configGeneral.qml missing cfg_{key}")

        highlight_js = (ui_dir / "highlight.js").read_text(encoding="utf-8")
        self.assertTrue(highlight_js.lstrip().startswith(".pragma library"))

    def test_waybar_config_and_css(self) -> None:
        raw = (WAYBAR_DIR / "config.jsonc").read_text(encoding="utf-8")
        parsed = json.loads(_strip_jsonc(raw))
        self.assertIn("custom/lerico", parsed)
        mod = parsed["custom/lerico"]
        self.assertEqual(mod.get("return-type"), "json")
        self.assertIn("exec", mod)
        self.assertIn("on-click", mod)

        css = (WAYBAR_DIR / "style.css").read_text(encoding="utf-8")
        self.assertIn("#custom-lerico", css)
        self.assertTrue(_has_balanced_braces(css), "Waybar style.css has unbalanced braces")

    def test_xfce_genmon_script(self) -> None:
        self.assertTrue(XFCE_SCRIPT.is_file())
        self.assertTrue(os.access(XFCE_SCRIPT, os.X_OK), f"{XFCE_SCRIPT} must be executable")
        res = subprocess.run(["bash", "-n", str(XFCE_SCRIPT)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
