import io
import json
import pathlib
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from windows_pc_remote import NO_WINDOW, WindowsPcRemoteHandler, run_powershell


class WindowsPcRemoteFileTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.temporary_directory.name)
        (self.home / "folder").mkdir()
        (self.home / "folder" / "needle.txt").write_text("match", encoding="utf-8")
        (self.home / "visible.txt").write_text("contents", encoding="utf-8")
        (self.home / ".hidden").write_text("hidden", encoding="utf-8")
        self.home_patch = patch.object(pathlib.Path, "home", return_value=self.home)
        self.home_patch.start()

    def tearDown(self):
        self.home_patch.stop()
        self.temporary_directory.cleanup()

    def test_resolves_only_visible_home_paths(self):
        self.assertEqual(
            WindowsPcRemoteHandler.resolve_pc_file_path("folder/needle.txt"),
            self.home / "folder" / "needle.txt",
        )
        for unsafe in ("../outside.txt", ".hidden", "/etc/passwd", "C:\\Windows"):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                WindowsPcRemoteHandler.resolve_pc_file_path(unsafe)

    def test_lists_visible_files_and_folders(self):
        response = WindowsPcRemoteHandler.list_pc_files(self.home)
        self.assertEqual(response["total"], 2)
        self.assertEqual(
            [entry["name"] for entry in response["entries"]],
            ["folder", "visible.txt"],
        )
        self.assertEqual(
            [entry["path"] for entry in response["entries"]],
            ["folder", "visible.txt"],
        )

    def test_creates_and_deletes_files(self):
        message = WindowsPcRemoteHandler.create_pc_folder("", "new-folder")
        self.assertIn("Created folder new-folder", message)
        self.assertTrue((self.home / "new-folder").is_dir())

        message = WindowsPcRemoteHandler.delete_pc_file("visible.txt")
        self.assertIn("Deleted file visible.txt", message)
        self.assertFalse((self.home / "visible.txt").exists())

    def test_search_is_confined_to_visible_home_items(self):
        response = WindowsPcRemoteHandler.search_pc_files("needle")
        self.assertEqual(response["total"], 1)
        self.assertEqual(response["entries"][0]["name"], "needle.txt")
        self.assertEqual(response["entries"][0]["path"], "folder/needle.txt")
        self.assertEqual(response["entries"][0]["location"], "folder")

    def test_rejects_hidden_and_existing_uploads(self):
        with self.assertRaises(ValueError):
            WindowsPcRemoteHandler.resolve_pc_upload_target("", ".hidden.txt")
        (self.home / "existing.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            WindowsPcRemoteHandler.resolve_pc_upload_target("", "existing.txt")

    def test_upload_writes_exact_bytes_without_overwriting(self):
        target = WindowsPcRemoteHandler.resolve_pc_upload_target("", "phone.txt")
        response = {}
        handler = SimpleNamespace(
            rfile=io.BytesIO(b"phone data"),
            send_json=lambda status, value: response.update(
                {"status": status, "value": value}
            ),
        )
        WindowsPcRemoteHandler.receive_pc_file_upload(handler, target, 10)
        self.assertEqual(target.read_bytes(), b"phone data")
        self.assertEqual(response["status"], 201)
        self.assertEqual(response["value"]["path"], "phone.txt")

    def test_password_change_checks_confirmation_and_clears_input(self):
        request = {
            "current_password": "current",
            "new_password": "new",
            "confirm_password": "different",
        }
        with self.assertRaisesRegex(ValueError, "do not match"):
            WindowsPcRemoteHandler.change_account_password(request)
        self.assertEqual(request, {
            "current_password": "",
            "new_password": "",
            "confirm_password": "",
        })

    def test_password_change_uses_windows_verification_api(self):
        request = {
            "current_password": "current",
            "new_password": "new-safe-pass",
            "confirm_password": "new-safe-pass",
        }
        fake_netapi = SimpleNamespace(NetUserChangePassword=Mock(return_value=0))
        with patch("windows_pc_remote.ctypes.WinDLL", return_value=fake_netapi,
                   create=True):
            message = WindowsPcRemoteHandler.change_account_password(request)
        self.assertIn("changed", message)
        args = fake_netapi.NetUserChangePassword.call_args.args
        self.assertIsNone(args[0])
        self.assertEqual(args[2:], ("current", "new-safe-pass"))
        self.assertEqual(request["new_password"], "")

    def test_wake_info_uses_default_physical_adapter(self):
        output = json.dumps({
            "interface": "Wi-Fi",
            "mac": "01-23-45-67-89-ab",
            "address": "192.168.10.5",
            "prefix": 24,
        })
        with patch("windows_pc_remote.run_powershell",
                   return_value=SimpleNamespace(stdout=output)):
            result = WindowsPcRemoteHandler.get_wake_info()
        self.assertEqual(result["mac"], "01:23:45:67:89:ab")
        self.assertEqual(result["broadcast"], "192.168.10.255")

    def test_apps_endpoint_returns_flat_apps_array_for_android_client(self):
        apps_response = {
            "apps": [{"id": "uwp:Example.App!Main", "name": "Example"}],
            "total": 1,
            "truncated": False,
        }
        handler = SimpleNamespace(
            path="/v1/apps?q=",
            authorized=lambda: True,
            list_apps=lambda _query: apps_response,
            send_json=Mock(),
        )

        WindowsPcRemoteHandler.do_GET(handler)

        handler.send_json.assert_called_once_with(200, apps_response)

    def test_brightness_uses_ddc_when_windows_wmi_is_unavailable(self):
        with (
            patch("windows_pc_remote.run_powershell",
                  side_effect=RuntimeError("No adjustable display found.")),
            patch.object(WindowsPcRemoteHandler, "adjust_ddc_brightness",
                         return_value=True) as adjust_ddc,
        ):
            status, message = WindowsPcRemoteHandler.perform_action(
                {"action": "brightness_up"}
            )

        self.assertEqual(status, 200)
        self.assertIn("brightness changed", message)
        adjust_ddc.assert_called_once_with(10)

    def test_brightness_reports_unsupported_displays(self):
        with (
            patch("windows_pc_remote.run_powershell",
                  side_effect=RuntimeError("No adjustable display found.")),
            patch.object(WindowsPcRemoteHandler, "adjust_ddc_brightness",
                         return_value=False),
            self.assertRaisesRegex(RuntimeError, "WMI or DDC/CI"),
        ):
            WindowsPcRemoteHandler.perform_action({"action": "brightness_up"})

    def test_file_list_endpoint_returns_android_expected_shape(self):
        response = {
            "offset": 0,
            "total": 1,
            "has_more": False,
            "entries": [{"name": "visible.txt", "directory": False,
                         "size": 8, "path": "visible.txt",
                         "location": "visible.txt"}],
        }
        handler = SimpleNamespace(
            path="/v1/files?path=&offset=0",
            authorized=lambda: True,
            resolve_pc_file_path=lambda _path: self.home,
            list_pc_files=lambda _directory, _offset: response,
            send_json=Mock(),
        )

        WindowsPcRemoteHandler.do_GET(handler)

        handler.send_json.assert_called_once_with(200, response)

    def test_camera_device_parser_accepts_ffmpeg_directshow_log_prefix(self):
        result = SimpleNamespace(
            stderr=(
                '[dshow @ 000001ab] "Integrated Camera" (video)\n'
                '[dshow @ 000001ab] "Microphone Array" (audio)\n'
            )
        )
        with (
            patch.object(WindowsPcRemoteHandler, "ffmpeg_executable",
                         return_value="ffmpeg"),
            patch("windows_pc_remote.subprocess.run", return_value=result),
        ):
            device = WindowsPcRemoteHandler.get_camera_device()

        self.assertEqual(device, "Integrated Camera")

    def test_powershell_runs_without_opening_a_console_window(self):
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        with patch("windows_pc_remote.subprocess.run",
                   return_value=result) as run:
            run_powershell("Write-Output test")

        self.assertEqual(
            run.call_args.kwargs["creationflags"],
            NO_WINDOW,
        )

    def test_screen_capture_ffmpeg_runs_without_opening_a_console_window(self):
        lock = threading.Lock()
        lock.acquire()
        process = SimpleNamespace(
            poll=Mock(return_value=0),
            stdout=SimpleNamespace(close=Mock()),
        )
        handler = SimpleNamespace(
            ffmpeg_executable=lambda: "ffmpeg",
            read_jpeg_frame=Mock(side_effect=RuntimeError("test stream stop")),
            send_json=Mock(),
        )
        with (
            patch("windows_pc_remote.subprocess.Popen",
                  return_value=process) as popen,
        ):
            WindowsPcRemoteHandler.stream_mjpeg(handler, False, lock)

        self.assertEqual(
            popen.call_args.kwargs["creationflags"],
            NO_WINDOW,
        )
        self.assertFalse(lock.locked())

    def test_msi_uninstall_uses_registered_product_code(self):
        app_id = "shortcut:C:\\Program Files\\Example\\Example.lnk"
        app = {"id": app_id, "name": "Example"}
        product = "{12345678-1234-1234-1234-123456789ABC}"
        with (
            patch.object(WindowsPcRemoteHandler, "_shortcut_apps",
                         return_value={app_id: app}),
            patch.object(WindowsPcRemoteHandler, "_uninstall_entries",
                         return_value=[{
                             "name": "Example",
                             "key": product,
                             "windows_installer": True,
                             "uninstall": "",
                         }]),
            patch("windows_pc_remote.subprocess.Popen") as popen,
        ):
            result = WindowsPcRemoteHandler.uninstall_app(app_id)
        self.assertIn("Started the uninstaller", result)
        self.assertEqual(popen.call_args.args[0], ["msiexec.exe", "/x", product])

    def test_lock_screen_unlock_does_not_inject_credentials(self):
        response = {}
        handler = SimpleNamespace(send_json=lambda status, value:
                                  response.update({"status": status, **value}))
        request = {"password": "do-not-store"}
        WindowsPcRemoteHandler.perform_unlock(handler, request)
        self.assertEqual(response["status"], 501)
        self.assertIn("secure desktop", response["error"])
        self.assertNotIn("password", request)


if __name__ == "__main__":
    unittest.main()
