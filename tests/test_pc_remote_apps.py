import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import call, patch

from pc_remote import PcRemoteHandler


class PcRemoteAppsTest(unittest.TestCase):
    def test_search_finds_apps_beyond_default_list_limit(self):
        apps = [
            {"id": f"app-{index:03}.desktop", "name": f"App {index:03}"}
            for index in range(500)
        ]
        apps.append({"id": "vlc.desktop", "name": "VLC media player"})
        with patch.object(PcRemoteHandler, "desktop_app_entries", return_value=apps):
            default_response = PcRemoteHandler.list_desktop_apps()
            search_response = PcRemoteHandler.list_desktop_apps("vlc")

        self.assertEqual(len(default_response["apps"]), 500)
        self.assertEqual(default_response["total"], 501)
        self.assertTrue(default_response["truncated"])
        self.assertEqual(search_response["total"], 1)
        self.assertFalse(search_response["truncated"])
        self.assertEqual(
            search_response["apps"],
            [{"id": "vlc.desktop", "name": "VLC media player"}],
        )

    def test_search_matches_app_name_and_id_case_insensitively(self):
        apps = [
            {"id": "code.desktop", "name": "Visual Studio Code"},
            {"id": "vlc.desktop", "name": "VLC media player"},
        ]
        with patch.object(PcRemoteHandler, "desktop_app_entries", return_value=apps):
            response = PcRemoteHandler.list_desktop_apps("CODE")

        self.assertEqual(
            response["apps"],
            [{"id": "code.desktop", "name": "Visual Studio Code"}],
        )

    def test_search_rejects_oversized_and_control_character_queries(self):
        for query in ("x" * 129, "vlc\n"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                PcRemoteHandler.list_desktop_apps(query)

    def test_uninstall_debian_app_uses_authorized_package_manager(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            desktop_file = pathlib.Path(temporary_directory) / "example.desktop"
            desktop_file.write_text(
                "[Desktop Entry]\nName=Example\nExec=/usr/bin/example\n",
                encoding="utf-8",
            )
            app = {"id": "example.desktop", "name": "Example", "path": str(desktop_file)}
            run_results = [
                SimpleNamespace(returncode=0, stdout=f"example-package: {desktop_file}\n"),
                SimpleNamespace(returncode=0, stdout="installed"),
            ]
            with (
                patch.object(PcRemoteHandler, "desktop_app_entries", return_value=[app]),
                patch("pc_remote.shutil.which", side_effect=lambda name: {
                    "dpkg-query": "/usr/bin/dpkg-query",
                    "apt-get": "/usr/bin/apt-get",
                }.get(name)),
                patch("pc_remote.subprocess.run", side_effect=run_results) as run,
                patch.object(
                    PcRemoteHandler, "run_privileged_desktop_command"
                ) as privileged,
            ):
                message = PcRemoteHandler.uninstall_desktop_app({"id": "example.desktop"})

        self.assertIn("Uninstalled Example", message)
        self.assertEqual(
            run.call_args_list,
            [
                call(
                    ["/usr/bin/dpkg-query", "-S", "--", str(desktop_file)],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                ),
                call(
                    [
                        "/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status}",
                        "--", "example-package",
                    ],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=10,
                ),
            ],
        )
        privileged.assert_called_once_with(
            ["/usr/bin/apt-get", "remove", "--assume-yes", "--", "example-package"],
            "uninstall the Debian package",
        )

    def test_uninstall_rejects_unknown_apps(self):
        with patch.object(PcRemoteHandler, "desktop_app_entries", return_value=[]):
            with self.assertRaisesRegex(ValueError, "no longer installed"):
                PcRemoteHandler.uninstall_desktop_app({"id": "missing.desktop"})

    def test_uninstall_does_not_remove_unmanaged_desktop_entries(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            desktop_file = pathlib.Path(temporary_directory) / "manual.desktop"
            desktop_file.write_text(
                "[Desktop Entry]\nName=Manual App\nExec=/opt/manual-app\n",
                encoding="utf-8",
            )
            app = {
                "id": "manual.desktop",
                "name": "Manual App",
                "path": str(desktop_file),
            }
            with (
                patch.object(PcRemoteHandler, "desktop_app_entries", return_value=[app]),
                patch("pc_remote.shutil.which", side_effect=lambda name: {
                    "dpkg-query": "/usr/bin/dpkg-query",
                    "apt-get": "/usr/bin/apt-get",
                }.get(name)),
                patch(
                    "pc_remote.subprocess.run",
                    return_value=SimpleNamespace(
                        returncode=1, stdout="", stderr=""
                    ),
                ),
                patch.object(
                    PcRemoteHandler, "run_privileged_desktop_command"
                ) as privileged,
            ):
                with self.assertRaisesRegex(ValueError, "not installed through"):
                    PcRemoteHandler.uninstall_desktop_app({"id": "manual.desktop"})

        privileged.assert_not_called()


if __name__ == "__main__":
    unittest.main()
