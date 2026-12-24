from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import glob
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

CORE_PYTHON_MODULES: Tuple[str, ...] = ("dbus", "gi", "yaml", "PIL")
SUPPORTED_DES: Tuple[str, ...] = ("cinnamon", "gnome", "plasma", "waybar", "xfce")

_PYTHON_PACKAGE_MAP: Dict[str, Dict[str, str]] = {
    "apt": {
        "dbus": "python3-dbus",
        "gi": "python3-gi",
        "yaml": "python3-yaml",
        "PIL": "python3-pil",
    },
    "dnf": {
        "dbus": "python3-dbus",
        "gi": "python3-gobject",
        "yaml": "python3-pyyaml",
        "PIL": "python3-pillow",
    },
    "pacman": {
        "dbus": "python-dbus",
        "gi": "python-gobject",
        "yaml": "python-yaml",
        "PIL": "python-pillow",
    },
    "zypper": {
        "dbus": "python3-dbus-python",
        "gi": "python3-gobject",
        "yaml": "python3-PyYAML",
        "PIL": "python3-Pillow",
    },
}

_DE_TOOL_PACKAGE_MAP: Dict[str, Dict[str, Tuple[str, ...]]] = {
    "apt": {
        "cinnamon": ("libglib2.0-bin", "dbus"),
        "gnome": ("libglib2.0-dev-bin",),
        "plasma": ("libkf6package-bin",),
        "waybar": ("waybar", "gir1.2-gtk-3.0"),
        "xfce": ("xfce4-genmon-plugin", "gir1.2-gtk-3.0"),
    },
    "dnf": {
        "gnome": ("glib2-devel",),
        "plasma": ("kf6-kpackage",),
        "waybar": ("waybar", "gtk3"),
        "xfce": ("xfce4-genmon-plugin", "gtk3"),
    },
    "pacman": {
        "gnome": ("glib2",),
        "plasma": ("kpackage",),
        "waybar": ("waybar", "gtk3"),
        "xfce": ("xfce4-genmon-plugin", "gtk3"),
    },
    "zypper": {
        "gnome": ("glib2-tools",),
        "plasma": ("kf6-kpackage",),
        "waybar": ("waybar", "typelib-1_0-Gtk-3_0"),
        "xfce": ("xfce4-panel-plugin-genmon", "typelib-1_0-Gtk-3_0"),
    },
}

_DE_TOOL_BINARIES: Dict[str, Tuple[str, ...]] = {
    "cinnamon": ("gsettings", "dbus-send"),
    "gnome": ("glib-compile-schemas",),
    "plasma": ("kpackagetool6",),
    "waybar": ("waybar",),
    "xfce": ("xfce4-panel",),
}

_DE_SHELL_BINARIES: Tuple[Tuple[str, str], ...] = (
    ("cinnamon", "cinnamon"),
    ("gnome", "gnome-shell"),
    ("plasma", "plasmashell"),
    ("waybar", "waybar"),
    ("xfce", "xfce4-panel"),
)

_INSTALL_PREFIX: Dict[str, str] = {
    "apt": "sudo apt install -y",
    "dnf": "sudo dnf install -y",
    "pacman": "sudo pacman -S --needed",
    "zypper": "sudo zypper install",
}

_PROBE_SCRIPT = (
    "import importlib, json\n"
    f"mods = {list(CORE_PYTHON_MODULES)!r}\n"
    "out = {}\n"
    "for m in mods:\n"
    "    try:\n"
    "        importlib.import_module(m)\n"
    "        out[m] = True\n"
    "    except Exception:\n"
    "        out[m] = False\n"
    "print(json.dumps(out))\n"
)

_ENV_SPLIT_RE = re.compile(r"[:;,\s]+")


@dataclass(frozen=True)
class DistroInfo:
    """Detected Linux distribution metadata and package manager."""

    id: str
    name: str
    family: str
    pkg_manager: str
    id_like: Tuple[str, ...] = ()


def _unquote_os_release_value(raw: str) -> str:
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        quote = val[0]
        inner = val[1:-1]
        if quote == '"':
            inner = re.sub(r'\\(["\\$`])', r"\1", inner)
        return inner
    return val


def parse_os_release(text: str) -> Dict[str, str]:
    """Parse freedesktop os-release formatted text into a dictionary."""
    result: Dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, raw_val = stripped.split("=", 1)
        key = key.strip()
        if not key:
            continue
        result[key] = _unquote_os_release_value(raw_val)
    return result


def _classify_token(token: str) -> Optional[Tuple[str, str]]:
    if token == "linuxmint":
        return ("linuxmint", "apt")
    if token in ("ubuntu", "pop", "zorin", "elementary"):
        return ("ubuntu", "apt")
    if token in ("debian", "raspbian"):
        return ("debian", "apt")
    if token in ("fedora", "rhel", "centos", "rocky", "almalinux", "nobara"):
        return ("fedora", "dnf")
    if token in ("arch", "manjaro", "endeavouros", "garuda", "cachyos", "artix"):
        return ("arch", "pacman")
    if token in ("opensuse-tumbleweed", "opensuse-leap", "opensuse", "sles", "suse"):
        return ("opensuse", "zypper")
    return None


def detect_distro(os_release_path: Path = Path("/etc/os-release")) -> DistroInfo:
    """Detect Linux distribution family and package manager from os-release."""
    path = Path(os_release_path)
    text: Optional[str] = None
    candidates_paths = [path]
    if path == Path("/etc/os-release"):
        candidates_paths.append(Path("/usr/lib/os-release"))

    for cand in candidates_paths:
        try:
            text = cand.read_text(encoding="utf-8", errors="replace")
            break
        except OSError:
            continue

    if text is None:
        return DistroInfo(
            id="unknown",
            name="Unknown Linux",
            family="generic",
            pkg_manager="unknown",
            id_like=(),
        )

    data = parse_os_release(text)
    distro_id = data.get("ID", "unknown").strip().lower() or "unknown"
    id_like_raw = data.get("ID_LIKE", "").strip().lower()
    id_like = tuple(tok for tok in id_like_raw.split() if tok)
    name = (
        data.get("NAME")
        or data.get("PRETTY_NAME")
        or (distro_id if distro_id != "unknown" else "Unknown Linux")
    )

    family = "generic"
    pkg_manager = "unknown"
    for tok in (distro_id, *id_like):
        matched = _classify_token(tok)
        if matched is not None:
            family, pkg_manager = matched
            break

    return DistroInfo(
        id=distro_id,
        name=name,
        family=family,
        pkg_manager=pkg_manager,
        id_like=id_like,
    )


def _detect_des_from_env(env: Mapping[str, str]) -> List[str]:
    found: List[str] = []
    combined = " ".join(
        filter(
            None,
            (
                env.get("XDG_CURRENT_DESKTOP", ""),
                env.get("DESKTOP_SESSION", ""),
            ),
        )
    ).lower()
    tokens = [tok for tok in _ENV_SPLIT_RE.split(combined) if tok]

    def add(de: str) -> None:
        if de not in found:
            found.append(de)

    for tok in tokens:
        if "cinnamon" in tok:
            add("cinnamon")
        if "gnome" in tok:
            add("gnome")
        if "kde" in tok or "plasma" in tok:
            add("plasma")
        if "waybar" in tok:
            add("waybar")
        if "xfce" in tok:
            add("xfce")
    return found


def detect_desktop_environments(
    env: Optional[Mapping[str, str]] = None,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
    home: Optional[Path] = None,
) -> List[str]:
    """Detect active and installed desktop environments/bars in deterministic order."""
    actual_env: Mapping[str, str] = os.environ if env is None else env
    detected: List[str] = _detect_des_from_env(actual_env)

    for de, binary in _DE_SHELL_BINARIES:
        if de not in detected and which_fn(binary):
            detected.append(de)

    if "waybar" not in detected and home is not None:
        if (Path(home) / ".config" / "waybar").is_dir():
            detected.append("waybar")

    return detected if detected else ["daemon-only"]


def _probe_python_modules(python_exe: str) -> Dict[str, bool]:
    try:
        proc = subprocess.run(
            [python_exe, "-c", _PROBE_SCRIPT],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {mod: False for mod in CORE_PYTHON_MODULES}

    if proc.returncode != 0:
        return {mod: False for mod in CORE_PYTHON_MODULES}

    try:
        parsed = json.loads(proc.stdout.strip())
    except (ValueError, json.JSONDecodeError):
        return {mod: False for mod in CORE_PYTHON_MODULES}

    return {mod: bool(parsed.get(mod, False)) for mod in CORE_PYTHON_MODULES}


def _normalize_targets(targets: Sequence[str]) -> List[str]:
    normalized: List[str] = []
    for raw in targets:
        for part in str(raw).split(","):
            tok = part.strip().lower()
            if not tok:
                continue
            if tok == "all":
                for de in SUPPORTED_DES:
                    if de not in normalized:
                        normalized.append(de)
            elif tok not in normalized:
                normalized.append(tok)
    return normalized


def _has_xfce_genmon_plugin() -> bool:
    patterns = (
        "/usr/lib/*/xfce4/panel/plugins/libgenmon.so",
        "/usr/lib/xfce4/panel/plugins/libgenmon.so",
        "/usr/lib64/xfce4/panel/plugins/libgenmon.so",
    )
    return any(glob.glob(pat) for pat in patterns)


def _format_install_command(pkg_manager: str, packages: Sequence[str]) -> str:
    if not packages:
        return ""
    prefix = _INSTALL_PREFIX.get(pkg_manager)
    if not prefix:
        return ""
    return f"{prefix} {' '.join(packages)}"


def check_dependencies(
    targets: Sequence[str],
    python_exe: str = sys.executable,
    which_fn: Callable[[str], Optional[str]] = shutil.which,
    *,
    distro: Optional[DistroInfo] = None,
    probe_fn: Optional[Callable[[str], Mapping[str, bool]]] = None,
) -> Dict[str, Any]:
    """Check core Python modules and target DE tooling, returning distro package hints."""
    info = detect_distro() if distro is None else distro
    norm_targets = _normalize_targets(targets)

    probe_result = (
        probe_fn(python_exe) if probe_fn is not None else _probe_python_modules(python_exe)
    )
    present_python = [m for m in CORE_PYTHON_MODULES if probe_result.get(m, False)]
    missing_python = [m for m in CORE_PYTHON_MODULES if not probe_result.get(m, False)]

    missing_de_tools: Dict[str, List[str]] = {}
    for target in norm_targets:
        bins = _DE_TOOL_BINARIES.get(target, ())
        missing_bins = [b for b in bins if not which_fn(b)]
        if (
            target == "xfce"
            and which_fn is shutil.which
            and not _has_xfce_genmon_plugin()
            and "xfce4-genmon-plugin" not in missing_bins
        ):
            missing_bins.append("xfce4-genmon-plugin")
        if missing_bins:
            missing_de_tools[target] = missing_bins

    missing_optional: List[str] = []
    if not which_fn("systemctl"):
        missing_optional.append("systemctl")

    packages: List[str] = []

    def add_pkg(pkg: str) -> None:
        if pkg and pkg not in packages:
            packages.append(pkg)

    py_map = _PYTHON_PACKAGE_MAP.get(info.pkg_manager, {})
    for mod in missing_python:
        if mod in py_map:
            add_pkg(py_map[mod])

    de_map = _DE_TOOL_PACKAGE_MAP.get(info.pkg_manager, {})
    for target in missing_de_tools:
        for pkg in de_map.get(target, ()):
            add_pkg(pkg)

    install_command = _format_install_command(info.pkg_manager, packages)

    distro_dict = asdict(info)
    distro_dict["id_like"] = list(info.id_like)

    return {
        "distro": distro_dict,
        "targets": norm_targets,
        "python_exe": python_exe,
        "present_python": present_python,
        "missing_python": missing_python,
        "missing_optional": missing_optional,
        "missing_de_tools": missing_de_tools,
        "packages": packages,
        "install_command": install_command,
        "ok": len(missing_python) == 0,
    }


def _parse_de_arg(raw_de: Optional[str]) -> List[str]:
    if not raw_de:
        return detect_desktop_environments()
    return _normalize_targets([raw_de])


def _print_check_deps(result: Dict[str, Any]) -> None:
    d = result["distro"]
    print(f"Distro: {d['name']} (id={d['id']}, family={d['family']}, pkg={d['pkg_manager']})")
    print(f"Python: {result['python_exe']}")
    print(f"Targets: {', '.join(result['targets']) or 'daemon-only'}")
    print(f"Present Python modules: {', '.join(result['present_python']) or 'none'}")
    if result["missing_python"]:
        print(f"Missing Python modules: {', '.join(result['missing_python'])}")
    if result["missing_de_tools"]:
        formatted = "; ".join(
            f"{de}: {', '.join(tools)}"
            for de, tools in result["missing_de_tools"].items()
        )
        print(f"Missing DE tools: {formatted}")
    if result["missing_optional"]:
        print(f"Missing optional tools: {', '.join(result['missing_optional'])}")
    if result["install_command"]:
        print(f"Install command: {result['install_command']}")
    elif result["missing_python"] or result["missing_de_tools"]:
        print(
            "Install command: (unknown package manager; install equivalents for: "
            + ", ".join(result["missing_python"] + list(result["missing_de_tools"]))
            + ")"
        )
    else:
        print("Status: OK (all required dependencies present)")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taskbar_lyrics.distro",
        description="Linux distribution, DE detection, and dependency checker for Lerico",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--detect-de",
        action="store_true",
        help="Print comma-separated detected desktop environments",
    )
    group.add_argument(
        "--check-deps",
        action="store_true",
        help="Check required Python modules and DE tooling",
    )
    group.add_argument(
        "--install-hint",
        action="store_true",
        help="Print only the copy-pasteable install command",
    )
    parser.add_argument(
        "--de",
        default=None,
        help="Comma-separated target DEs (default: auto-detect)",
    )
    parser.add_argument(
        "--python",
        dest="python_exe",
        default=sys.executable,
        help="Python interpreter to probe for core modules",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output --check-deps result as JSON",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.detect_de:
        print(",".join(detect_desktop_environments()))
        return 0

    targets = _parse_de_arg(args.de)
    result = check_dependencies(targets, python_exe=args.python_exe)

    if args.install_hint:
        if result["install_command"]:
            print(result["install_command"])
        return 0

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _print_check_deps(result)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
