import pathlib
import tempfile
import threading
import unittest
import io
from types import SimpleNamespace
from unittest.mock import patch

from pc_remote import PcRemoteHandler


class PcRemoteFilesTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temporary_directory.name)
        self.home = self.root / "home"
        self.home.mkdir()
        self.outside = self.root / "outside"
        self.outside.mkdir()
        (self.home / "folder").mkdir()
        (self.home / "folder" / "needle.log").write_text(
            "match", encoding="utf-8"
        )
        (self.home / "needle-root.txt").write_text("root match", encoding="utf-8")
        (self.home / "file.txt").write_text("contents", encoding="utf-8")
        (self.home / "folder" / "Needle Folder").mkdir()
        (self.home / ".private").write_text("hidden", encoding="utf-8")
        (self.outside / "secret.txt").write_text("secret", encoding="utf-8")
        (self.home / "outside-link").symlink_to(self.outside, target_is_directory=True)
        self.home_patch = patch.object(pathlib.Path, "home", return_value=self.home)
        self.home_patch.start()

    def tearDown(self):
        self.home_patch.stop()
        self.temporary_directory.cleanup()

    def test_resolves_only_home_paths(self):
        self.assertEqual(
            PcRemoteHandler.resolve_pc_file_path("file.txt"),
            self.home / "file.txt",
        )
        for unsafe_path in ("../outside/secret.txt", ".private", "/etc/passwd"):
            with self.subTest(path=unsafe_path), self.assertRaises(ValueError):
                PcRemoteHandler.resolve_pc_file_path(unsafe_path)

    def test_blocks_symlink_escape(self):
        with self.assertRaises(ValueError):
            PcRemoteHandler.resolve_pc_file_path("outside-link/secret.txt")

    def test_create_pc_folder_under_home(self):
        message = PcRemoteHandler.create_pc_folder("folder", "new-folder")
        self.assertIn("Created folder new-folder", message)
        self.assertTrue((self.home / "folder" / "new-folder").is_dir())
        with self.assertRaises(FileExistsError):
            PcRemoteHandler.create_pc_folder("folder", "new-folder")

    def test_create_pc_folder_rejects_unsafe_names_and_symlink_parents(self):
        for name in ("", ".", "..", ".hidden", "../outside", "folder/name", "folder\\name"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                PcRemoteHandler.create_pc_folder("", name)
        with self.assertRaises(ValueError):
            PcRemoteHandler.create_pc_folder("outside-link", "new-folder")

    def test_delete_pc_file_and_recursive_folder(self):
        message = PcRemoteHandler.delete_pc_file("file.txt")
        self.assertIn("Deleted file file.txt", message)
        self.assertFalse((self.home / "file.txt").exists())

        message = PcRemoteHandler.delete_pc_file("folder")
        self.assertIn("Deleted folder folder", message)
        self.assertFalse((self.home / "folder").exists())

    def test_delete_pc_file_rejects_home_and_symlink_paths(self):
        with self.assertRaises(ValueError):
            PcRemoteHandler.delete_pc_file("")
        with self.assertRaises(ValueError):
            PcRemoteHandler.delete_pc_file("outside-link")
        with self.assertRaises(ValueError):
            PcRemoteHandler.delete_pc_file("outside-link/secret.txt")

    def test_file_list_filters_hidden_and_symlinks(self):
        response = PcRemoteHandler.list_pc_files(self.home)
        self.assertEqual(response["offset"], 0)
        self.assertEqual(response["total"], 3)
        self.assertFalse(response["has_more"])
        self.assertEqual(
            [entry["name"] for entry in response["entries"]],
            ["folder", "file.txt", "needle-root.txt"],
        )
        self.assertEqual(response["entries"][1]["size"], len("contents"))

    def test_file_list_pages_results(self):
        for index in range(205):
            (self.home / f"item-{index:03}.txt").touch()
        first_page = PcRemoteHandler.list_pc_files(self.home)
        next_page = PcRemoteHandler.list_pc_files(self.home, 200)
        self.assertEqual(len(first_page["entries"]), 200)
        self.assertEqual(first_page["total"], 208)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(len(next_page["entries"]), 8)
        self.assertFalse(next_page["has_more"])

    def test_file_search_finds_files_and_folders_under_pc_home(self):
        response = PcRemoteHandler.search_pc_files("NEEDLE")
        self.assertEqual(response["offset"], 0)
        self.assertEqual(response["total"], 3)
        self.assertFalse(response["truncated"])
        self.assertEqual(
            [(entry["name"], entry["directory"], entry["location"])
             for entry in response["entries"]],
            [
                ("Needle Folder", True, "folder"),
                ("needle-root.txt", False, ""),
                ("needle.log", False, "folder"),
            ],
        )

    def test_file_search_accepts_a_single_character(self):
        response = PcRemoteHandler.search_pc_files("N")
        self.assertEqual(response["total"], 3)

    def test_file_search_omits_hidden_and_symbolic_link_paths(self):
        (self.home / ".needle-secret").touch()
        (self.home / "needle-link").symlink_to(
            self.outside / "secret.txt"
        )
        response = PcRemoteHandler.search_pc_files("needle")
        self.assertEqual(
            [entry["name"] for entry in response["entries"]],
            ["Needle Folder", "needle-root.txt", "needle.log"],
        )

    def test_file_search_validates_query(self):
        for query in ("", "bad\nquery", "x" * 129):
            with self.subTest(query=query), self.assertRaises(ValueError):
                PcRemoteHandler.search_pc_files(query)

    @patch("pc_remote.MAX_PC_FILE_SEARCH_SCANNED", 1)
    def test_file_search_reports_when_scan_is_bounded(self):
        response = PcRemoteHandler.search_pc_files("needle")
        self.assertTrue(response["truncated"])
        self.assertLessEqual(response["scanned"], 1)

    def test_upload_destination_is_confined_and_does_not_overwrite(self):
        destination = PcRemoteHandler.resolve_pc_upload_target("", "phone.txt")
        self.assertEqual(destination, self.home / "phone.txt")
        for name in ("../escape.txt", ".hidden", "sub/file.txt", "sub\\file.txt"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                PcRemoteHandler.resolve_pc_upload_target("", name)

        (self.home / "existing.txt").write_text("keep", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            PcRemoteHandler.resolve_pc_upload_target("", "existing.txt")

    def test_phone_upload_writes_exact_bytes_and_returns_path(self):
        destination = PcRemoteHandler.resolve_pc_upload_target("", "phone.txt")
        response = {}
        handler = SimpleNamespace(
            rfile=io.BytesIO(b"phone file contents"),
            send_json=lambda status, value: response.update(
                {"status": status, "value": value}
            ),
        )
        PcRemoteHandler.receive_pc_file_upload(
            handler, destination, len(b"phone file contents")
        )
        self.assertEqual(
            destination.read_bytes(),
            b"phone file contents",
        )
        self.assertEqual(response["status"], 201)
        self.assertEqual(response["value"]["path"], "phone.txt")
        self.assertEqual(response["value"]["size"], len(b"phone file contents"))

    def test_incomplete_upload_is_removed(self):
        destination = PcRemoteHandler.resolve_pc_upload_target("", "partial.txt")
        handler = SimpleNamespace(
            rfile=io.BytesIO(b"short"),
            send_json=lambda _status, _value: self.fail(
                "Incomplete upload must not return success."
            ),
        )
        with self.assertRaises(ValueError):
            PcRemoteHandler.receive_pc_file_upload(handler, destination, 20)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.home.glob(".camrec-upload-*")), [])

    @patch("pc_remote.shutil.which", return_value="/usr/bin/pactl")
    @patch("pc_remote.subprocess.run")
    def test_pc_volume_controls_clamp_each_channel(self, run, _which):
        run.side_effect = [
            SimpleNamespace(stdout=(
                "Volume: front-left: 65536 / 100% / 0.00 dB, "
                "front-right: 64225 / 98% / -0.20 dB"
            )),
            SimpleNamespace(),
        ]
        result = PcRemoteHandler.adjust_pc_volume(True)
        self.assertEqual(result, "PC output volume set to 100%.")
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", "100%", "100%"],
        )

    @patch("pc_remote.shutil.which", return_value="/usr/bin/pactl")
    @patch("pc_remote.subprocess.run")
    def test_pc_volume_reports_when_already_at_limit(self, run, _which):
        run.return_value = SimpleNamespace(stdout=(
            "Volume: front-left: 65536 / 100% / 0.00 dB, "
            "front-right: 65536 / 100% / 0.00 dB"
        ))

        result = PcRemoteHandler.adjust_pc_volume(True)

        self.assertIn("already at its maximum", result)
        run.assert_called_once()

    @patch("pc_remote.shutil.which", return_value="/usr/bin/pactl")
    @patch("pc_remote.subprocess.run")
    def test_pc_volume_reports_when_already_at_minimum(self, run, _which):
        run.return_value = SimpleNamespace(stdout=(
            "Volume: front-left: 0 / 0% / -inf dB, "
            "front-right: 0 / 0% / -inf dB"
        ))

        result = PcRemoteHandler.adjust_pc_volume(False)

        self.assertIn("already at its minimum", result)
        run.assert_called_once()

    @patch("pc_remote.shutil.which", return_value="/usr/bin/xrandr")
    @patch("pc_remote.subprocess.run")
    def test_pc_brightness_uses_primary_and_caps_at_one(self, run, _which):
        run.side_effect = [
            SimpleNamespace(stdout=(
                "eDP-1 connected primary 1920x1080+0+0\n"
                "        Brightness: 0.95\n"
                "HDMI-1 connected 1280x720+1920+0\n"
                "        Brightness: 0.50\n"
            )),
            SimpleNamespace(),
        ]
        result = PcRemoteHandler.adjust_pc_brightness(True)
        self.assertIn("100%", result)
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["/usr/bin/xrandr", "--output", "eDP-1", "--brightness", "1.00"],
        )

    @patch("pc_remote.shutil.which", return_value="/usr/bin/xrandr")
    @patch("pc_remote.subprocess.run")
    def test_pc_brightness_reports_when_already_at_limit(self, run, _which):
        run.return_value = SimpleNamespace(stdout=(
            "eDP-1 connected primary 1920x1080+0+0\n"
            "        Brightness: 1.00\n"
        ))

        result = PcRemoteHandler.adjust_pc_brightness(True)

        self.assertIn("already at its maximum", result)
        run.assert_called_once()

    @patch("pc_remote.shutil.which", return_value="/usr/bin/xrandr")
    @patch("pc_remote.subprocess.run")
    def test_pc_brightness_reports_when_already_at_minimum(self, run, _which):
        run.return_value = SimpleNamespace(stdout=(
            "eDP-1 connected primary 1920x1080+0+0\n"
            "        Brightness: 0.10\n"
        ))

        result = PcRemoteHandler.adjust_pc_brightness(False)

        self.assertIn("already at its minimum", result)
        run.assert_called_once()

    @patch("pc_remote.time.sleep")
    @patch("pc_remote.subprocess.run")
    @patch.object(PcRemoteHandler, "focus_xfce_screensaver", return_value=("100", "3231"))
    @patch.object(PcRemoteHandler, "focus_xfce_auth_dialog", return_value=("200", "4321"))
    @patch(
        "pc_remote.shutil.which",
        side_effect=lambda name: {
            "xdotool": "/usr/bin/xdotool",
            "xset": "/usr/bin/xset",
        }.get(name),
    )
    def test_unlock_reveals_password_prompt_before_typing(
            self, _which, _focus_auth, _focus, run, _sleep):
        lock_states = iter(("yes", "yes", "yes", "no"))
        handler = SimpleNamespace(
            server=SimpleNamespace(
                unlock_lock=threading.Lock(),
                unlock_failures={},
            ),
            client_address=("127.0.0.1", 1234),
            active_desktop_session=lambda: "2",
            session_property=lambda _session_id, key: (
                "x11" if key == "Type" else next(lock_states)
            ),
        )
        handler.session_is_locked = lambda session: (
            PcRemoteHandler.session_is_locked(handler, session)
        )
        request = {"password": "test-password"}

        status, message = PcRemoteHandler.perform_unlock(handler, request)

        self.assertEqual(status, 200)
        self.assertIn("unlocked", message)
        self.assertEqual(request["password"], "")
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(commands[1], ["/usr/bin/xdotool", "key", "--clearmodifiers", "space"])
        self.assertEqual(
            commands[2],
            ["/usr/bin/xdotool", "key", "--clearmodifiers", "ctrl+a", "BackSpace"],
        )
        self.assertEqual(commands[3][1], "type")
        self.assertEqual(
            commands[4], ["/usr/bin/xdotool", "key", "--clearmodifiers", "Return"]
        )
        self.assertEqual(_sleep.call_args_list[0].args[0], 1)
        self.assertEqual(_focus.call_count, 1)
        self.assertEqual(_focus_auth.call_count, 1)

    @patch("pc_remote.time.sleep")
    @patch("pc_remote.time.monotonic", side_effect=(0, 0.1))
    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.os.scandir")
    @patch("pc_remote.os.readlink", return_value="/usr/libexec/xfce4-screensaver-dialog")
    @patch("pc_remote.os.path.isfile", return_value=True)
    @patch("pc_remote.shutil.which", return_value=None)
    def test_focuses_visible_xfce_password_dialog(
            self, _which, _isfile, _readlink, _scandir, run, _monotonic, _sleep):
        _scandir.return_value.__enter__.return_value = [
            SimpleNamespace(name="4321")
        ]

        def result_for_command(command, **_kwargs):
            arguments = tuple(command[1:])
            if arguments[:1] == ("search",):
                output = "200\n"
            elif arguments == ("getwindowpid", "200"):
                output = "4321\n"
            elif arguments == ("getwindowgeometry", "--shell", "200"):
                output = "WINDOW=200\nX=0\nY=0\nWIDTH=640\nHEIGHT=480\n"
            elif arguments == ("getwindowfocus",):
                output = "200\n"
            elif arguments == ("getwindowpid", "200"):
                output = "4321\n"
            else:
                output = ""
            return SimpleNamespace(returncode=0, stdout=output)

        run.side_effect = result_for_command

        result = PcRemoteHandler.focus_xfce_auth_dialog("/usr/bin/xdotool")

        self.assertEqual(result, ("200", "4321"))
        self.assertEqual(
            run.call_args_list[0].args[0],
            ["/usr/bin/xdotool", "search", "--onlyvisible", "--pid", "4321"],
        )
        self.assertIn(
            ["/usr/bin/xdotool", "windowfocus", "200"],
            [call.args[0] for call in run.call_args_list],
        )

    @patch("pc_remote.os.path.isfile", return_value=False)
    @patch("pc_remote.shutil.which", return_value=None)
    def test_auth_dialog_focus_fails_when_helper_is_missing(self, _which, _isfile):
        with self.assertRaisesRegex(RuntimeError, "password-dialog process"):
            PcRemoteHandler.focus_xfce_auth_dialog("/usr/bin/xdotool")

    @patch("pc_remote.time.sleep")
    @patch("pc_remote.time.monotonic", side_effect=(0, 0.1))
    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.os.scandir")
    @patch("pc_remote.os.readlink", return_value="/usr/libexec/xfce4-screensaver-dialog")
    @patch("pc_remote.os.path.isfile", return_value=True)
    @patch("pc_remote.shutil.which", return_value=None)
    def test_auth_dialog_focus_rejects_multiple_targets(
            self, _which, _isfile, _readlink, scandir, run, _monotonic, _sleep):
        scandir.return_value.__enter__.return_value = [
            SimpleNamespace(name="4321"),
            SimpleNamespace(name="4322"),
        ]

        def result_for_command(command, **_kwargs):
            arguments = tuple(command[1:])
            if arguments[:1] == ("search",):
                output = f"{arguments[-1]}\n"
            elif arguments[:1] == ("getwindowpid",):
                output = f"{arguments[1]}\n"
            elif arguments[:2] == ("getwindowgeometry", "--shell"):
                output = "WIDTH=640\nHEIGHT=480\n"
            else:
                output = ""
            return SimpleNamespace(returncode=0, stdout=output)

        run.side_effect = result_for_command

        with self.assertRaisesRegex(RuntimeError, "Multiple XFCE password dialogs"):
            PcRemoteHandler.focus_xfce_auth_dialog("/usr/bin/xdotool")

        self.assertNotIn(
            "windowfocus",
            [call.args[0][1] for call in run.call_args_list],
        )

    @patch("pc_remote.os.readlink", return_value="/usr/bin/xfce4-screensaver")
    @patch("pc_remote.shutil.which", return_value="/usr/bin/xfce4-screensaver")
    @patch("pc_remote.subprocess.run")
    def test_focuses_visible_xfce_lock_window(self, run, _which, _readlink):
        def result_for_command(command, **_kwargs):
            arguments = tuple(command[1:])
            if arguments[:1] == ("search",):
                output = "12345\n12346\n"
            elif arguments == ("getwindowpid", "12345"):
                output = "3231\n"
            elif arguments == ("getwindowpid", "12346"):
                output = "3231\n"
            elif arguments == ("getwindowgeometry", "--shell", "12345"):
                output = "WINDOW=12345\nX=-100\nY=-100\nWIDTH=10\nHEIGHT=10\n"
            elif arguments == ("getwindowgeometry", "--shell", "12346"):
                output = "WINDOW=12346\nX=0\nY=0\nWIDTH=1920\nHEIGHT=1080\n"
            elif arguments == ("getwindowfocus",):
                output = "12346\n"
            else:
                output = ""
            return SimpleNamespace(returncode=0, stdout=output)

        run.side_effect = result_for_command

        result = PcRemoteHandler.focus_xfce_screensaver("/usr/bin/xdotool")

        self.assertEqual(result, ("12346", "3231"))
        self.assertEqual(
            run.call_args_list[0].args[0],
            [
                "/usr/bin/xdotool", "search", "--onlyvisible",
                "--name", "xfce4-screensaver",
            ],
        )
        self.assertEqual(
            run.call_args_list[-2].args[0],
            ["/usr/bin/xdotool", "windowfocus", "12346"],
        )
        self.assertEqual(
            run.call_args_list[-1].args[0],
            ["/usr/bin/xdotool", "getwindowfocus"],
        )

    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.shutil.which", return_value="/usr/bin/xfce4-screensaver-command")
    def test_xfce_active_screensaver_counts_as_locked(self, _which, run):
        run.return_value = SimpleNamespace(stdout="The screensaver is active\n")
        handler = SimpleNamespace(
            session_property=lambda _session, _property: "no",
        )

        self.assertTrue(PcRemoteHandler.session_is_locked(handler, "2"))
        self.assertEqual(
            run.call_args.args[0],
            ["/usr/bin/xfce4-screensaver-command", "--query"],
        )

    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.shutil.which", side_effect=lambda name: {
        "xset": "/usr/bin/xset",
        "xdotool": "/usr/bin/xdotool",
    }.get(name))
    @patch.object(PcRemoteHandler, "active_desktop_session")
    @patch.object(PcRemoteHandler, "focus_xfce_screensaver")
    @patch.object(PcRemoteHandler, "focus_xfce_auth_dialog")
    def test_wake_only_awakes_display_without_sending_input(
            self, auth_focus, surface_focus, session, _which, run):

        message = PcRemoteHandler.perform_action({"action": "wake"})

        self.assertEqual(
            message,
            "PC display awakened. Enter the Linux password at the PC to unlock.",
        )
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["/usr/bin/xset", "dpms", "force", "on"],
                ["/usr/bin/xdotool", "key", "--clearmodifiers", "Shift_L"],
            ],
        )
        self.assertEqual(
            run.call_args_list[1].kwargs,
            {"check": True, "capture_output": True, "timeout": 5},
        )
        self.assertEqual(
            run.call_args_list[0].args[0],
            ["/usr/bin/xset", "dpms", "force", "on"],
        )
        session.assert_not_called()
        surface_focus.assert_not_called()
        auth_focus.assert_not_called()

    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.pathlib.Path.exists", return_value=True)
    @patch("pc_remote.shutil.which", side_effect=lambda name: {
        "ip": "/usr/sbin/ip",
        "nmcli": "/usr/bin/nmcli",
    }.get(name))
    def test_wake_info_uses_active_wifi_route_and_broadcast(
            self, _which, _exists, run):
        run.side_effect = [
            SimpleNamespace(stdout='[{"dev":"wlan0"}]'),
            SimpleNamespace(stdout='[{"address":"08:91:52:a7:55:b5"}]'),
            SimpleNamespace(stdout=(
                '[{"addr_info":[{"local":"192.168.40.63",'
                '"broadcast":"192.168.41.255"}]}]'
            )),
            SimpleNamespace(stdout="UT1\n"),
            SimpleNamespace(stdout="0x8\n"),
        ]

        result = PcRemoteHandler.get_wake_on_lan_config()

        self.assertEqual(result, {
            "interface": "wlan0",
            "mac": "08:91:52:a7:55:b5",
            "broadcast": "192.168.41.255",
        })
        self.assertEqual(
            [call.args[0] for call in run.call_args_list],
            [
                ["/usr/sbin/ip", "-j", "-4", "route", "show", "default"],
                ["/usr/sbin/ip", "-j", "link", "show", "dev", "wlan0"],
                ["/usr/sbin/ip", "-j", "-4", "address", "show", "dev", "wlan0"],
                ["/usr/bin/nmcli", "-g", "GENERAL.CONNECTION", "device", "show",
                 "wlan0"],
                ["/usr/bin/nmcli", "-g", "802-11-wireless.wake-on-wlan",
                 "connection", "show", "UT1"],
            ],
        )

    @patch("pc_remote.subprocess.run")
    @patch("pc_remote.shutil.which", return_value="/usr/bin/xfce4-screensaver-command")
    def test_unlock_rejects_inactive_xfce_screensaver(self, _which, run):
        run.return_value = SimpleNamespace(stdout="The screensaver is inactive\n")
        handler = SimpleNamespace(
            server=SimpleNamespace(
                unlock_lock=threading.Lock(),
                unlock_failures={},
            ),
            client_address=("127.0.0.1", 1234),
            active_desktop_session=lambda: "2",
            session_property=lambda _session, key: (
                "x11" if key == "Type" else "no"
            ),
        )
        handler.session_is_locked = lambda session: (
            PcRemoteHandler.session_is_locked(handler, session)
        )

        with self.assertRaisesRegex(RuntimeError, "Lock the PC first"):
            PcRemoteHandler.perform_unlock(handler, {"password": "test-password"})

        self.assertEqual(run.call_count, 1)

    @patch("pc_remote.subprocess.run")
    def test_poweroff_queues_systemd_action(self, run):
        result = PcRemoteHandler.perform_action({"action": "poweroff"})
        self.assertEqual(result, "PC poweroff was queued with systemd.")
        self.assertEqual(
            run.call_args.args[0],
            ["systemctl", "--no-block", "poweroff"],
        )

    @patch("pc_remote.subprocess.run")
    def test_hibernate_queues_systemd_action(self, run):
        result = PcRemoteHandler.perform_action({"action": "hibernate"})
        self.assertEqual(result, "PC hibernate was queued with systemd.")
        self.assertEqual(
            run.call_args.args[0],
            ["systemctl", "--no-block", "hibernate"],
        )

    def test_password_change_uses_current_and_confirmation_prompts(self):
        fake_passwd = self.root / "passwd"
        fake_passwd.write_text(
            "#!/bin/sh\n"
            "printf 'Current password: '\n"
            "IFS= read -r current\n"
            "[ \"$current\" = 'old-pass' ] || exit 1\n"
            "printf 'New password: '\n"
            "IFS= read -r new\n"
            "printf 'Retype new password: '\n"
            "IFS= read -r confirmation\n"
            "[ \"$new\" = \"$confirmation\" ] || exit 1\n",
            encoding="utf-8",
        )
        fake_passwd.chmod(0o755)
        request = {
            "current_password": "old-pass",
            "new_password": "new-pass",
            "confirm_password": "new-pass",
        }

        with patch("pc_remote.shutil.which", return_value=str(fake_passwd)):
            result = PcRemoteHandler.change_account_password(request)

        self.assertIn("changed", result)
        self.assertEqual(request, {
            "current_password": "",
            "new_password": "",
            "confirm_password": "",
        })

    def test_password_change_stops_if_linux_requests_confirmation_again(self):
        fake_passwd = self.root / "passwd"
        fake_passwd.write_text(
            "#!/bin/sh\n"
            "printf 'Current password: '\n"
            "IFS= read -r current\n"
            "printf 'New password: '\n"
            "IFS= read -r new\n"
            "printf 'Retype new password: '\n"
            "IFS= read -r confirmation\n"
            "printf 'Retype new password: '\n"
            "IFS= read -r retry\n",
            encoding="utf-8",
        )
        fake_passwd.chmod(0o755)
        request = {
            "current_password": "old-pass",
            "new_password": "new-pass",
            "confirm_password": "new-pass",
        }

        with patch("pc_remote.shutil.which", return_value=str(fake_passwd)):
            with self.assertRaisesRegex(RuntimeError, "confirm the new password again"):
                PcRemoteHandler.change_account_password(request)

        self.assertEqual(request, {
            "current_password": "",
            "new_password": "",
            "confirm_password": "",
        })


if __name__ == "__main__":
    unittest.main()
