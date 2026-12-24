from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from taskbar_lyrics import distro


class TestDistro(unittest.TestCase):
    def test_pure_stdlib_import(self) -> None:
        repo_daemon = str(Path(__file__).resolve().parent.parent / "daemon")
        script = (
            "import sys\n"
            "for blocked in ('dbus', 'gi', 'yaml', 'PIL'):\n"
            "    sys.modules[blocked] = None\n"
            "import taskbar_lyrics.distro as d\n"
            "assert d.detect_distro is not None\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = repo_daemon
        proc = subprocess.run(
            [sys.executable, "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)

    def test_parse_os_release(self) -> None:
        sample = """
        # comment line
        NAME="Linux Mint"
        ID=linuxmint
        ID_LIKE="ubuntu debian"
        PRETTY_NAME='Linux Mint 22 "Wilma"'
        QUOTED="a=b \\"c\\" \\\\ d"
        """
        parsed = distro.parse_os_release(sample)
        self.assertEqual(parsed["NAME"], "Linux Mint")
        self.assertEqual(parsed["ID"], "linuxmint")
        self.assertEqual(parsed["ID_LIKE"], "ubuntu debian")
        self.assertEqual(parsed["PRETTY_NAME"], 'Linux Mint 22 "Wilma"')
        self.assertEqual(parsed["QUOTED"], 'a=b "c" \\ d')

    def test_detect_distro_matrix(self) -> None:
        cases = [
            ('ID=linuxmint\nID_LIKE="ubuntu debian"\nNAME="Linux Mint"\n', "linuxmint", "apt"),
            ("ID=ubuntu\nID_LIKE=debian\nNAME=Ubuntu\n", "ubuntu", "apt"),
            ('ID=pop\nID_LIKE="ubuntu debian"\nNAME="Pop!_OS"\n', "ubuntu", "apt"),
            ("ID=zorin\nID_LIKE=ubuntu\nNAME=Zorin\n", "ubuntu", "apt"),
            ("ID=elementary\nID_LIKE=ubuntu\nNAME=elementary\n", "ubuntu", "apt"),
            ("ID=debian\nNAME=Debian\n", "debian", "apt"),
            ("ID=raspbian\nID_LIKE=debian\nNAME=Raspbian\n", "debian", "apt"),
            ("ID=fedora\nNAME=Fedora\n", "fedora", "dnf"),
            ('ID=rhel\nID_LIKE="fedora"\nNAME=RHEL\n', "fedora", "dnf"),
            ('ID=rocky\nID_LIKE="rhel centos fedora"\nNAME=Rocky\n', "fedora", "dnf"),
            ('ID=almalinux\nID_LIKE="rhel centos fedora"\nNAME=AlmaLinux\n', "fedora", "dnf"),
            ("ID=nobara\nID_LIKE=fedora\nNAME=Nobara\n", "fedora", "dnf"),
            ("ID=arch\nNAME=Arch\n", "arch", "pacman"),
            ("ID=manjaro\nID_LIKE=arch\nNAME=Manjaro\n", "arch", "pacman"),
            ("ID=endeavouros\nID_LIKE=arch\nNAME=EndeavourOS\n", "arch", "pacman"),
            ("ID=garuda\nID_LIKE=arch\nNAME=Garuda\n", "arch", "pacman"),
            ("ID=cachyos\nID_LIKE=arch\nNAME=CachyOS\n", "arch", "pacman"),
            ("ID=artix\nNAME=Artix\n", "arch", "pacman"),
            ('ID="opensuse-tumbleweed"\nID_LIKE="opensuse suse"\n', "opensuse", "zypper"),
            ('ID="opensuse-leap"\nID_LIKE="suse opensuse"\n', "opensuse", "zypper"),
            ("ID=opensuse\nNAME=openSUSE\n", "opensuse", "zypper"),
            ("ID=sles\nNAME=SLES\n", "opensuse", "zypper"),
            ("ID=customarch\nID_LIKE=arch\nNAME=CustomArch\n", "arch", "pacman"),
            ("ID=nixos\nNAME=NixOS\n", "generic", "unknown"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (content, exp_family, exp_pkg) in enumerate(cases):
                path = Path(tmp) / f"os-release-{idx}"
                path.write_text(content, encoding="utf-8")
                info = distro.detect_distro(path)
                self.assertEqual(info.family, exp_family, msg=content)
                self.assertEqual(info.pkg_manager, exp_pkg, msg=content)

            missing = distro.detect_distro(Path(tmp) / "does-not-exist")
            self.assertEqual(missing.family, "generic")
            self.assertEqual(missing.pkg_manager, "unknown")

    def test_detect_desktop_environments(self) -> None:
        no_bins = lambda _name: None

        self.assertEqual(
            distro.detect_desktop_environments(env={}, which_fn=no_bins),
            ["daemon-only"],
        )
        self.assertEqual(
            distro.detect_desktop_environments(
                env={"XDG_CURRENT_DESKTOP": "X-Cinnamon"}, which_fn=no_bins
            ),
            ["cinnamon"],
        )
        self.assertEqual(
            distro.detect_desktop_environments(
                env={"XDG_CURRENT_DESKTOP": "ubuntu:GNOME"}, which_fn=no_bins
            ),
            ["gnome"],
        )
        self.assertEqual(
            distro.detect_desktop_environments(
                env={"DESKTOP_SESSION": "plasmawayland"}, which_fn=no_bins
            ),
            ["plasma"],
        )
        self.assertEqual(
            distro.detect_desktop_environments(
                env={"XDG_CURRENT_DESKTOP": "KDE"},
                which_fn=lambda name: f"/usr/bin/{name}" if name in ("plasmashell", "cinnamon") else None,
            ),
            ["plasma", "cinnamon"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            waybar_dir = Path(tmp) / ".config" / "waybar"
            waybar_dir.mkdir(parents=True)
            self.assertEqual(
                distro.detect_desktop_environments(
                    env={}, which_fn=no_bins, home=Path(tmp)
                ),
                ["waybar"],
            )

    def test_check_dependencies_package_maps(self) -> None:
        all_missing_probe = lambda _py: {"dbus": False, "gi": False, "yaml": False, "PIL": False}
        only_pil_missing = lambda _py: {"dbus": True, "gi": True, "yaml": True, "PIL": False}
        no_bins = lambda _name: None
        all_bins = lambda name: f"/usr/bin/{name}"

        apt_info = distro.DistroInfo("ubuntu", "Ubuntu", "ubuntu", "apt", ("debian",))
        res_apt = distro.check_dependencies(
            ["cinnamon", "gnome", "plasma", "waybar", "xfce"],
            which_fn=no_bins,
            distro=apt_info,
            probe_fn=all_missing_probe,
        )
        self.assertFalse(res_apt["ok"])
        self.assertEqual(res_apt["missing_python"], ["dbus", "gi", "yaml", "PIL"])
        self.assertIn("sudo apt install -y", res_apt["install_command"])
        for pkg in (
            "python3-dbus",
            "python3-gi",
            "python3-yaml",
            "python3-pil",
            "libglib2.0-bin",
            "dbus",
            "libglib2.0-dev-bin",
            "libkf6package-bin",
            "waybar",
            "gir1.2-gtk-3.0",
            "xfce4-genmon-plugin",
        ):
            self.assertIn(pkg, res_apt["packages"])
        # Deduplicated
        self.assertEqual(len(res_apt["packages"]), len(set(res_apt["packages"])))

        dnf_info = distro.DistroInfo("fedora", "Fedora", "fedora", "dnf", ())
        res_dnf = distro.check_dependencies(
            ["plasma", "waybar"],
            which_fn=no_bins,
            distro=dnf_info,
            probe_fn=only_pil_missing,
        )
        self.assertFalse(res_dnf["ok"])
        self.assertEqual(res_dnf["missing_python"], ["PIL"])
        self.assertEqual(
            res_dnf["install_command"],
            "sudo dnf install -y python3-pillow kf6-kpackage waybar gtk3",
        )

        pacman_info = distro.DistroInfo("arch", "Arch", "arch", "pacman", ())
        res_pac = distro.check_dependencies(
            ["gnome", "xfce"],
            which_fn=no_bins,
            distro=pacman_info,
            probe_fn=only_pil_missing,
        )
        self.assertEqual(
            res_pac["install_command"],
            "sudo pacman -S --needed python-pillow glib2 xfce4-genmon-plugin gtk3",
        )

        zypper_info = distro.DistroInfo("opensuse-tumbleweed", "openSUSE", "opensuse", "zypper", ())
        res_zyp = distro.check_dependencies(
            ["all"],
            which_fn=no_bins,
            distro=zypper_info,
            probe_fn=all_missing_probe,
        )
        self.assertTrue(res_zyp["install_command"].startswith("sudo zypper install "))
        for pkg in (
            "python3-dbus-python",
            "python3-gobject",
            "python3-PyYAML",
            "python3-Pillow",
            "glib2-tools",
            "kf6-kpackage",
            "waybar",
            "typelib-1_0-Gtk-3_0",
            "xfce4-panel-plugin-genmon",
        ):
            self.assertIn(pkg, res_zyp["packages"])

        # All OK case
        all_ok = distro.check_dependencies(
            ["daemon-only"],
            which_fn=all_bins,
            distro=apt_info,
            probe_fn=lambda _py: {"dbus": True, "gi": True, "yaml": True, "PIL": True},
        )
        self.assertTrue(all_ok["ok"])
        self.assertEqual(all_ok["packages"], [])
        self.assertEqual(all_ok["install_command"], "")

        # Unknown pkg manager
        unk = distro.DistroInfo("nixos", "NixOS", "generic", "unknown", ())
        res_unk = distro.check_dependencies(
            ["daemon-only"],
            which_fn=all_bins,
            distro=unk,
            probe_fn=only_pil_missing,
        )
        self.assertFalse(res_unk["ok"])
        self.assertEqual(res_unk["install_command"], "")

    def test_cli_modes(self) -> None:
        with mock.patch.object(distro, "detect_desktop_environments", return_value=["plasma", "waybar"]):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = distro.main(["--detect-de"])
            self.assertEqual(rc, 0)
            self.assertEqual(buf.getvalue().strip(), "plasma,waybar")

        fake_result = {
            "distro": {"id": "ubuntu", "name": "Ubuntu", "family": "ubuntu", "pkg_manager": "apt", "id_like": ["debian"]},
            "targets": ["plasma"],
            "python_exe": "/usr/bin/python3",
            "present_python": ["dbus", "gi", "yaml"],
            "missing_python": ["PIL"],
            "missing_optional": [],
            "missing_de_tools": {},
            "packages": ["python3-pil"],
            "install_command": "sudo apt install -y python3-pil",
            "ok": False,
        }
        with mock.patch.object(distro, "check_dependencies", return_value=fake_result):
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = distro.main(["--check-deps", "--de", "plasma", "--json"])
            self.assertEqual(rc, 1)
            self.assertEqual(json.loads(buf.getvalue()), fake_result)

            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc2 = distro.main(["--install-hint", "--de", "plasma"])
            self.assertEqual(rc2, 0)
            self.assertEqual(buf2.getvalue().strip(), "sudo apt install -y python3-pil")

        ok_result = dict(fake_result, missing_python=[], packages=[], install_command="", ok=True)
        with mock.patch.object(distro, "check_dependencies", return_value=ok_result):
            buf3 = io.StringIO()
            with redirect_stdout(buf3):
                rc3 = distro.main(["--check-deps", "--de", "plasma"])
            self.assertEqual(rc3, 0)
            self.assertIn("Status: OK", buf3.getvalue())

            buf4 = io.StringIO()
            with redirect_stdout(buf4):
                rc4 = distro.main(["--install-hint", "--de", "plasma"])
            self.assertEqual(rc4, 0)
            self.assertEqual(buf4.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
