import pathlib
import tempfile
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
        (self.home / "file.txt").write_text("contents", encoding="utf-8")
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

    def test_file_list_filters_hidden_and_symlinks(self):
        response = PcRemoteHandler.list_pc_files(self.home)
        self.assertEqual(response["offset"], 0)
        self.assertEqual(response["total"], 2)
        self.assertFalse(response["has_more"])
        self.assertEqual(
            [entry["name"] for entry in response["entries"]],
            ["folder", "file.txt"],
        )
        self.assertEqual(response["entries"][1]["size"], len("contents"))

    def test_file_list_pages_results(self):
        for index in range(205):
            (self.home / f"item-{index:03}.txt").touch()
        first_page = PcRemoteHandler.list_pc_files(self.home)
        next_page = PcRemoteHandler.list_pc_files(self.home, 200)
        self.assertEqual(len(first_page["entries"]), 200)
        self.assertEqual(first_page["total"], 207)
        self.assertTrue(first_page["has_more"])
        self.assertEqual(len(next_page["entries"]), 7)
        self.assertFalse(next_page["has_more"])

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
        self.assertIn("100%, 100%", result)
        self.assertEqual(
            run.call_args_list[1].args[0],
            ["/usr/bin/pactl", "set-sink-volume", "@DEFAULT_SINK@", "100%", "100%"],
        )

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


if __name__ == "__main__":
    unittest.main()
