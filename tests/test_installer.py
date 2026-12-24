import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[1]
INSTALL_SH = REPO_ROOT / "scripts" / "install.sh"
UNINSTALL_SH = REPO_ROOT / "scripts" / "uninstall.sh"


class TestInstaller(unittest.TestCase):
    def _base_env(self, home: Path, python_exe: str | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env["HOME"] = str(home)
        if python_exe is not None:
            env["TASKBAR_LYRICS_PYTHON"] = python_exe
        elif os.access("/usr/bin/python3", os.X_OK):
            env["TASKBAR_LYRICS_PYTHON"] = "/usr/bin/python3"
        else:
            env["TASKBAR_LYRICS_PYTHON"] = sys.executable
        return env

    def _run(self, script: Path, args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(script), *args],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_help_flags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._base_env(Path(tmp))
            res_in = self._run(INSTALL_SH, ["--help"], env)
            self.assertEqual(res_in.returncode, 0, res_in.stderr)
            for flag in ("--de", "--check-deps", "--skip-tests", "--no-systemd", "--dry-run"):
                self.assertIn(flag, res_in.stdout)

            res_un = self._run(UNINSTALL_SH, ["--help"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr)
            for flag in ("--de", "--no-systemd", "--dry-run"):
                self.assertIn(flag, res_un.stdout)

    def test_invalid_arguments_return_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._base_env(Path(tmp))
            self.assertEqual(self._run(INSTALL_SH, ["--bogus"], env).returncode, 2)
            self.assertEqual(self._run(INSTALL_SH, ["--de", "invalid-de"], env).returncode, 2)
            self.assertEqual(self._run(UNINSTALL_SH, ["--bogus"], env).returncode, 2)
            self.assertEqual(self._run(UNINSTALL_SH, ["--de", "invalid-de"], env).returncode, 2)

    def test_check_deps_reports_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = self._base_env(Path(tmp))
            res = self._run(INSTALL_SH, ["--check-deps", "--de", "daemon-only"], env)
            self.assertIn(res.returncode, (0, 1), res.stderr)
            self.assertIn("Target desktop(s): daemon-only", res.stdout)

            res_multi = self._run(INSTALL_SH, ["--check-deps", "--de", "gnome,waybar"], env)
            self.assertIn(res_multi.returncode, (0, 1), res_multi.stderr)
            self.assertIn("gnome,waybar", res_multi.stdout)

    def test_dry_run_makes_no_mutations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            env = self._base_env(home)
            res = self._run(
                INSTALL_SH,
                ["--dry-run", "--de", "cinnamon,gnome,plasma,waybar,xfce"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("[dry-run]", res.stdout)
            self.assertEqual(list(home.iterdir()), [])

            res_un = self._run(UNINSTALL_SH, ["--dry-run", "--de", "all"], env)
            self.assertEqual(res_un.returncode, 0, res_un.stderr)
            self.assertIn("[dry-run]", res_un.stdout)

    def test_end_to_end_temp_home_install_and_uninstall_all_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            home.mkdir()

            # Symlink real python3 at a custom path so ExecStart substitution is verified end-to-end.
            real_py = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else sys.executable
            custom_py = tmp_path / "custom-python3"
            custom_py.symlink_to(real_py)
            env = self._base_env(home, python_exe=str(custom_py))

            # Pre-seed user cache & config to assert uninstall preserves them.
            cache_file = home / ".cache" / "taskbar-lyrics" / "lyrics" / "keep.json"
            cache_file.parent.mkdir(parents=True)
            cache_file.write_text('{"keep": true}\n', encoding="utf-8")
            config_file = home / ".config" / "taskbar-lyrics" / "config.json"
            config_file.parent.mkdir(parents=True)
            config_file.write_text('{"offset_ms": 150}\n', encoding="utf-8")

            # 1. daemon-only
            res = self._run(
                INSTALL_SH,
                ["--de", "daemon-only", "--no-systemd", "--skip-tests"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            daemon_dir = home / ".local" / "share" / "taskbar-lyrics"
            self.assertTrue((daemon_dir / "taskbar_lyrics" / "__main__.py").is_file())

            service_file = home / ".config" / "systemd" / "user" / "taskbar-lyrics.service"
            self.assertTrue(service_file.is_file())
            service_text = service_file.read_text(encoding="utf-8")
            self.assertIn(f"ExecStart={custom_py} -m taskbar_lyrics", service_text)

            for wrapper in ("lerico-bridge", "lerico-focus", "lerico-waybar", "lerico-xfce-genmon"):
                wp = home / ".local" / "bin" / wrapper
                self.assertTrue(wp.is_file(), f"Missing wrapper {wp}")
                self.assertTrue(os.access(wp, os.X_OK), f"Wrapper {wp} not executable")
                syntax = subprocess.run(["bash", "-n", str(wp)], capture_output=True, text=True)
                self.assertEqual(syntax.returncode, 0, syntax.stderr)
                self.assertIn(str(custom_py), wp.read_text(encoding="utf-8"))

            # 2. gnome, plasma, waybar, xfce
            res = self._run(
                INSTALL_SH,
                ["--de", "gnome,plasma,waybar,xfce", "--no-systemd", "--skip-tests"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            gnome_dest = home / ".local" / "share" / "gnome-shell" / "extensions" / "taskbar-lyrics@lerico.local"
            self.assertTrue((gnome_dest / "metadata.json").is_file())
            self.assertTrue((gnome_dest / "extension.js").is_file())

            plasma_dest = home / ".local" / "share" / "plasma" / "plasmoids" / "org.taskbarlyrics.plasma"
            self.assertTrue((plasma_dest / "metadata.json").is_file())
            self.assertTrue((plasma_dest / "contents" / "ui" / "main.qml").is_file())

            bridge_unit = home / ".config" / "systemd" / "user" / "taskbar-lyrics-bridge.service"
            self.assertTrue(bridge_unit.is_file())
            bridge_text = bridge_unit.read_text(encoding="utf-8")
            self.assertIn(f"ExecStart={custom_py} -m taskbar_lyrics.bridge serve", bridge_text)

            waybar_dest = daemon_dir / "frontends" / "waybar"
            self.assertTrue((waybar_dest / "config.jsonc").is_file())
            self.assertTrue((waybar_dest / "style.css").is_file())
            self.assertFalse((home / ".config" / "waybar" / "config").exists())

            xfce_script = home / ".local" / "bin" / "lerico-xfce-genmon.sh"
            self.assertTrue(xfce_script.is_file())
            self.assertTrue(os.access(xfce_script, os.X_OK))

            # Verify targeted uninstall removes only plasma + bridge service
            res_p_un = self._run(UNINSTALL_SH, ["--de", "plasma", "--no-systemd"], env)
            self.assertEqual(res_p_un.returncode, 0, res_p_un.stdout + res_p_un.stderr)
            self.assertFalse(plasma_dest.exists())
            self.assertFalse(bridge_unit.exists())
            self.assertTrue(service_file.exists())
            self.assertTrue(gnome_dest.exists())
            self.assertTrue(cache_file.exists())

            # Verify full uninstall removes remaining files but keeps cache & config
            res_all_un = self._run(UNINSTALL_SH, ["--no-systemd"], env)
            self.assertEqual(res_all_un.returncode, 0, res_all_un.stdout + res_all_un.stderr)
            self.assertFalse(daemon_dir.exists())
            self.assertFalse(service_file.exists())
            self.assertFalse(gnome_dest.exists())
            self.assertFalse(xfce_script.exists())
            for wrapper in ("lerico-bridge", "lerico-focus", "lerico-waybar", "lerico-xfce-genmon"):
                self.assertFalse((home / ".local" / "bin" / wrapper).exists())

            self.assertTrue(cache_file.is_file())
            self.assertEqual(cache_file.read_text(encoding="utf-8"), '{"keep": true}\n')
            self.assertTrue(config_file.is_file())
            self.assertEqual(config_file.read_text(encoding="utf-8"), '{"offset_ms": 150}\n')


    def test_custom_python_and_home_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "my home"
            home.mkdir()
            py_dir = tmp_path / "py dir"
            py_dir.mkdir()
            real_py = "/usr/bin/python3" if os.access("/usr/bin/python3", os.X_OK) else sys.executable
            custom_py = py_dir / "py3"
            custom_py.symlink_to(real_py)
            env = self._base_env(home, python_exe=str(custom_py))

            res = self._run(
                INSTALL_SH,
                ["--de", "daemon-only,plasma", "--no-systemd", "--skip-tests"],
                env,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

            unit = home / ".config" / "systemd" / "user" / "taskbar-lyrics.service"
            self.assertIn(f'ExecStart="{custom_py}" -m taskbar_lyrics', unit.read_text(encoding="utf-8"))
            wrapper = home / ".local" / "bin" / "lerico-bridge"
            self.assertEqual(
                subprocess.run(["bash", "-n", str(wrapper)], capture_output=True, text=True).returncode,
                0,
            )


if __name__ == "__main__":
    unittest.main()
