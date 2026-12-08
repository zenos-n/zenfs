from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

import compat


TOKEN = "a" * 64


class CompatibilityTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("ZENFS_TEST_BWRAP"), "requires bubblewrap")
    def test_realhome_view_is_read_only_and_not_created_on_host(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            (home / ".private").mkdir(parents=True)
            (home / ".rogue").write_text("visible")
            child = """
from pathlib import Path
import errno, os
p = Path.home()
assert (p/'.realhome/.rogue').read_text() == 'visible'
for target in [p/'.realhome/.rogue', p/'.realhome/.new', p/'.realhome/.private/new']:
    try:
        target.write_text('must fail')
    except OSError as e:
        assert e.errno in (errno.EROFS, errno.EACCES), e
    else:
        raise AssertionError('Writable real-home view: '+str(target))
(p/'.new-contained').write_text('contained')
assert os.environ['ZENOS_REAL_HOME'] == str(p/'.realhome')
"""
            command = compat.sandbox_command(home, compat.CODEX_DESKTOP_TOKEN,
                [sys.executable, "-c", child], compat.default_settings(compat.CODEX_DESKTOP_TOKEN),
                runtime_directory=Path(directory), bwrap=os.environ["ZENFS_TEST_BWRAP"])
            subprocess.run(command, check=True, timeout=10)
            self.assertFalse((home / '.realhome').exists())
            self.assertFalse((home / '.new-contained').exists())
            self.assertEqual('visible', (home / '.rogue').read_text())

    @unittest.skipUnless(os.environ.get("ZENFS_TEST_BWRAP"), "requires bubblewrap")
    def test_nested_realhome_keeps_original_view(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / 'home'
            (home / '.private').mkdir(parents=True)
            (home / '.original').write_text('host')
            child = """
import compat, os, subprocess, sys
from pathlib import Path
p=Path.home()
command=compat.sandbox_command(p, compat.MAT_TOKEN, [sys.executable,'-c',
    "from pathlib import Path; p=Path.home(); assert (p/'.realhome/.original').read_text()=='host'"],
    compat.default_settings(compat.MAT_TOKEN), runtime_directory=Path('/tmp'), bwrap=os.environ['ZENFS_TEST_BWRAP'])
subprocess.run(command,check=True)
"""
            command=compat.sandbox_command(home, compat.CODEX_DESKTOP_TOKEN,
                [sys.executable,'-c',child], compat.default_settings(compat.CODEX_DESKTOP_TOKEN),
                runtime_directory=Path(directory), bwrap=os.environ['ZENFS_TEST_BWRAP'])
            subprocess.run(command,check=True,timeout=10)

    @unittest.skipUnless(os.environ.get("ZENFS_TEST_BWRAP"), "requires bubblewrap")
    def test_developer_tools_keep_cwd_and_public_files_but_contain_child_dotfiles(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            (home / ".private").mkdir(parents=True)
            project = home / "Projects" / "nested project"
            project.mkdir(parents=True)
            (home / "Games").mkdir()
            (home / "notes.txt").write_text("public file")
            (home / "Linked Games").symlink_to(home / "Games", target_is_directory=True)
            (home / ".host-only").write_text("not shared")
            child = (
                "from pathlib import Path; import os; "
                "p=Path.home(); assert Path.cwd()==p/'Projects/nested project'; "
                "assert (p/'notes.txt').read_text()=='public file'; "
                "assert not (p/'.host-only').exists(); assert (p/'.realhome/.host-only').read_text()=='not shared'; "
                "(p/'Games/new save').write_text('saved'); "
                "assert (p/'Linked Games/new save').read_text()=='saved'; "
                "(p/'.supabase').mkdir(); (p/'.supabase/telemetry.json').write_text('contained'); "
                "(p/'.private/shared-state').write_text('shared'); "
                "assert os.environ['ZENOS_SYNTHETIC_HOME']"
            )
            for token in sorted(compat.PUBLIC_HOME_TOKENS):
                settings = compat.default_settings(token)
                self.assertEqual(["*"], settings["sharedDirectories"])
                command = compat.sandbox_command(
                    home, token,
                    [sys.executable, "-c", "import subprocess,sys; subprocess.run([sys.executable,'-c',sys.argv[1]],check=True)", child],
                    settings, runtime_directory=Path(directory),
                    bwrap=os.environ["ZENFS_TEST_BWRAP"], working_directory=project,
                )
                subprocess.run(command, check=True, timeout=10)
                self.assertFalse((home / ".supabase").exists())
                self.assertEqual("contained", (compat.app_state(home, token) / "home/.supabase/telemetry.json").read_text())
                self.assertEqual("shared", (home / ".private/shared-state").read_text())
                self.assertEqual("saved", (home / "Games/new save").read_text())
                if token == compat.CODEX_DESKTOP_TOKEN:
                    attachment = home / ".private/Packages/codex/attachments/image.png"
                    attachment.write_bytes(b"attachment")
                    check = compat.sandbox_command(
                        home, token, [sys.executable, "-c", "from pathlib import Path; assert (Path.home()/'.codex-attachments/image.png').read_bytes()==b'attachment'"],
                        settings, runtime_directory=Path(directory), bwrap=os.environ["ZENFS_TEST_BWRAP"], working_directory=project,
                    )
                    subprocess.run(check, check=True, timeout=10)

    def test_wildcard_cannot_be_mixed_with_named_shares(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                compat.configure(Path(directory), TOKEN, shared_directories=["*", "Projects"])

    def test_steam_uses_a_private_home_with_public_folders(self) -> None:
        settings = compat.default_settings(compat.STEAM_TOKEN)
        self.assertTrue(settings["syntheticHome"])
        self.assertEqual(sorted(compat.PUBLIC_DIRECTORIES), settings["sharedDirectories"])

    def test_gnosis_defaults_to_private_home_with_public_folders(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            settings = compat.load_settings(Path(directory), compat.GNOSIS_TOKEN)
            self.assertTrue(settings["syntheticHome"])
            self.assertEqual(sorted(compat.SHAREABLE_DIRECTORIES), settings["sharedDirectories"])

    @unittest.skipUnless(os.environ.get("ZENFS_TEST_BWRAP"), "requires bubblewrap")
    def test_browser_reads_project_html_and_assets_without_leaking_home_files(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory) / "home"
            (home / ".private").mkdir(parents=True)
            project = home / "Projects" / "demo"
            project.mkdir(parents=True)
            (project / "index ł #1.html").write_text("local HTML")
            (project / "style.css").write_text("relative asset")
            (home / ".host-only").write_text("hidden")
            script = (
                "from pathlib import Path; p=Path.home(); "
                "assert (p/'Projects/demo/index ł #1.html').read_text() == 'local HTML'; "
                "assert (p/'Projects/demo/style.css').read_text() == 'relative asset'; "
                "assert not (p/'.host-only').exists(); assert (p/'.realhome/.host-only').read_text()=='hidden'; "
                "(p/'.browser-cache').write_text('private')"
            )
            command = compat.sandbox_command(
                home, compat.GNOSIS_TOKEN, [sys.executable, "-c", script],
                compat.default_settings(compat.GNOSIS_TOKEN),
                runtime_directory=Path(directory), bwrap=os.environ["ZENFS_TEST_BWRAP"],
            )
            subprocess.run(command, check=True, timeout=10)
            self.assertFalse((home / ".browser-cache").exists())
            self.assertEqual("private", (compat.app_state(home, compat.GNOSIS_TOKEN) / "home/.browser-cache").read_text())

    def test_explicit_gnosis_shares_remain_explicit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            compat.configure(home, compat.GNOSIS_TOKEN, shared_directories=["Documents"])
            self.assertEqual(["Documents"], compat.load_settings(home, compat.GNOSIS_TOKEN)["sharedDirectories"])

    def test_seahorse_defaults_to_a_synthetic_home(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            token = compat.app_token("nix-config", "org.gnome.seahorse.Application.desktop")
            self.assertTrue(compat.load_settings(Path(directory), token)["syntheticHome"])

    def test_defaults_do_not_enable_synthetic_home(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(
                {
                    "schema": 1,
                    "syntheticHome": False,
                    "sharedDirectories": [],
                },
                compat.load_settings(Path(directory), TOKEN),
            )

    def test_settings_are_validated_and_written_privately(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            settings = compat.configure(
                home,
                TOKEN,
                synthetic_home=True,
                shared_directories=["Downloads", "Documents"],
            )

            self.assertEqual(["Documents", "Downloads"], settings["sharedDirectories"])
            path = compat.app_state(home, TOKEN) / "compatibility.json"
            self.assertEqual(0o600, path.stat().st_mode & 0o777)
            self.assertEqual(settings, compat.load_settings(home, TOKEN))

    def test_rejects_unknown_shared_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaisesRegex(ValueError, "invalid directory"):
                compat.configure(
                    Path(directory),
                    TOKEN,
                    shared_directories=[".ssh"],
                )

    def test_can_clear_shared_directories(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            compat.configure(home, TOKEN, shared_directories=["Documents"])
            settings = compat.configure(home, TOKEN, shared_directories=[])
            self.assertEqual([], settings["sharedDirectories"])

    def test_sandbox_hides_home_and_rebinds_private_and_public_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "Users/alice"
            runtime = root / "run/user/1000"
            (home / ".private").mkdir(parents=True)
            (home / "Documents").mkdir()
            runtime.mkdir(parents=True)
            settings = {
                "schema": 1,
                "syntheticHome": True,
                "sharedDirectories": ["Documents", "Downloads"],
            }

            command = compat.sandbox_command(
                home,
                TOKEN,
                ["example", "--flag"],
                settings,
                runtime_directory=runtime,
                bwrap="/bin/bwrap",
            )

            state = compat.app_state(home, TOKEN)
            self.assertEqual(["/bin/bwrap", "--bind", "/", "/"], command[:4])
            self.assertNotIn("--clearenv", command)
            self.assertIn(["--dev-bind", "/dev", "/dev"],
                          [command[index:index + 3] for index in range(len(command) - 2)])
            self.assertIn(
                ["--bind", str(state / "home"), str(home)],
                [command[index : index + 3] for index in range(len(command) - 2)],
            )
            self.assertIn(
                ["--bind", str(home / ".private"), str(home / ".private")],
                [command[index : index + 3] for index in range(len(command) - 2)],
            )
            self.assertIn(
                ["--bind", str(home / "Documents"), str(home / "Documents")],
                [command[index : index + 3] for index in range(len(command) - 2)],
            )
            self.assertNotIn(str(home / "Downloads"), command)
            self.assertEqual(["--", "example", "--flag"], command[-3:])

    def test_disabled_sandbox_returns_original_command(self) -> None:
        command = ["example", "--flag"]
        self.assertEqual(
            command,
            compat.sandbox_command(
                Path("/Users/alice"),
                TOKEN,
                command,
                compat.default_settings(),
                runtime_directory=Path("/run/user/1000"),
            ),
        )


if __name__ == "__main__":
    unittest.main()
