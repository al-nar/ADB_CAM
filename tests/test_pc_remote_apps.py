import unittest
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
