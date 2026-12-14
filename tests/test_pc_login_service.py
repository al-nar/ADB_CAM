import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from pc_login_service import LoginHandler


class PcLoginServiceTest(unittest.TestCase):
    def test_validate_login_returns_password_bytes_for_transient_use(self):
        account = SimpleNamespace(pw_uid=1000)
        with patch("pc_login_service.pwd.getpwnam", return_value=account):
            username, password = LoginHandler.validate_login("test-user", "secret")
        self.assertEqual(username, "test-user")
        self.assertEqual(password, bytearray(b"secret"))

    def test_validate_login_rejects_bad_names_and_control_characters(self):
        account = SimpleNamespace(pw_uid=1000)
        with patch("pc_login_service.pwd.getpwnam", return_value=account):
            for username in ("", "user name", "bad/name", "a" * 33):
                with self.subTest(username=username), self.assertRaises(ValueError):
                    LoginHandler.validate_login(username, "secret")
            for password in ("", "multi\nline", "nul\0byte"):
                with self.subTest(password=password), self.assertRaises(ValueError):
                    LoginHandler.validate_login("test-user", password)

    def test_validate_login_rejects_root_account(self):
        with patch(
            "pc_login_service.pwd.getpwnam",
            return_value=SimpleNamespace(pw_uid=0),
        ):
            with self.assertRaisesRegex(ValueError, "root account"):
                LoginHandler.validate_login("root", "secret")

    def test_seat_session_reads_named_properties(self):
        handler = object.__new__(LoginHandler)
        with patch(
            "pc_login_service.subprocess.run",
            side_effect=[
                SimpleNamespace(stdout="2\n"),
                SimpleNamespace(stdout="Name=king\nClass=user\n"),
            ],
        ) as run:
            self.assertEqual(handler.seat_session(), ("user", "king"))
        self.assertEqual(
            run.call_args_list[1].args[0],
            [
                "/usr/bin/loginctl", "show-session", "2",
                "--property=Class", "--property=Name",
            ],
        )

    def test_attempts_are_limited_per_remote_address(self):
        handler = object.__new__(LoginHandler)
        handler.server = SimpleNamespace(
            login_lock=threading.Lock(),
            login_attempts={},
        )
        handler.client_address = ("192.0.2.1", 1234)
        with patch("pc_login_service.time.monotonic", return_value=100):
            self.assertTrue(handler.allow_login_attempt())
            self.assertTrue(handler.allow_login_attempt())
            self.assertTrue(handler.allow_login_attempt())
            self.assertFalse(handler.allow_login_attempt())
            self.assertFalse(handler.allow_login_attempt())

    @patch("pc_login_service.trusted_system_program", return_value="/usr/bin/xdotool")
    @patch.object(LoginHandler, "lightdm_is_active", return_value=True)
    @patch.object(LoginHandler, "seat_session", return_value=("user", "king"))
    @patch.object(LoginHandler, "run_xdotool")
    def test_login_refuses_to_type_into_an_active_user_session(
            self, run_xdotool, _seat_session, _lightdm_active, _which):
        handler = object.__new__(LoginHandler)
        handler.server = SimpleNamespace(
            login_lock=threading.Lock(),
            login_attempts={},
        )
        handler.client_address = ("192.0.2.1", 1234)

        status, message = handler.perform_login("king", bytearray(b"secret"))

        self.assertEqual(status, 409)
        self.assertIn("LightDM login screen", message)
        run_xdotool.assert_not_called()

    @patch("pc_login_service.trusted_system_program", return_value="/usr/bin/xdotool")
    @patch.object(LoginHandler, "lightdm_is_active", return_value=True)
    @patch.object(LoginHandler, "seat_session",
                  side_effect=[("greeter", "lightdm"), ("user", "king")])
    @patch.object(LoginHandler, "run_xdotool")
    @patch("pc_login_service.time.sleep")
    def test_login_does_not_send_password_after_greeter_session_changes(
            self, _sleep, run_xdotool, _seat_session, _lightdm_active, _which):
        handler = object.__new__(LoginHandler)
        handler.server = SimpleNamespace(
            login_lock=threading.Lock(),
            login_attempts={},
        )
        handler.client_address = ("192.0.2.1", 1234)

        status, message = handler.perform_login("king", bytearray(b"secret"))

        self.assertEqual(status, 409)
        self.assertIn("before the password was sent", message)
        self.assertEqual(run_xdotool.call_count, 3)

    @patch("pc_login_service.trusted_system_program",
           side_effect=["/usr/sbin/lightdm", "/usr/bin/xdotool"])
    @patch.object(LoginHandler, "lightdm_is_active", return_value=True)
    @patch.object(LoginHandler, "seat_session",
                  side_effect=[
                      ("greeter", "lightdm"),
                      ("greeter", "lightdm"),
                      ("user", "king"),
                  ])
    @patch.object(LoginHandler, "run_xdotool")
    @patch("pc_login_service.time.sleep")
    def test_login_submits_credentials_only_to_the_greeter(
            self, _sleep, run_xdotool, _seat_session, _lightdm_active, _program):
        handler = object.__new__(LoginHandler)
        handler.server = SimpleNamespace(
            login_lock=threading.Lock(),
            login_attempts={},
        )
        handler.client_address = ("192.0.2.1", 1234)

        status, message = handler.perform_login("king", bytearray(b"secret"))

        self.assertEqual(status, 200)
        self.assertIn("successful", message)
        self.assertEqual(run_xdotool.call_count, 5)
        self.assertEqual(run_xdotool.call_args_list[1].args[1][-2:],
                         ["--file", "-"])
        self.assertEqual(run_xdotool.call_args_list[1].args[2], b"king")
        self.assertEqual(run_xdotool.call_args_list[3].args[2], bytearray(b"secret"))
        self.assertEqual(handler.server.login_attempts, {})

    @patch("pc_login_service.subprocess.run")
    def test_password_is_sent_through_stdin_not_process_arguments(self, run):
        secret = bytearray(b"secret")
        LoginHandler.run_xdotool(
            "/usr/bin/xdotool",
            ["type", "--clearmodifiers", "--delay", "25", "--file", "-"],
            secret,
        )
        arguments = run.call_args.args[0]
        self.assertNotIn("secret", arguments)
        self.assertEqual(run.call_args.kwargs["input"], secret)
        self.assertEqual(
            run.call_args.kwargs["env"]["XAUTHORITY"],
            "/var/run/lightdm/root/:0",
        )


if __name__ == "__main__":
    unittest.main()
