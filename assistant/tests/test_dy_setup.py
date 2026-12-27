"""Local, synthetic setup tests. Do not launch a distribution or contact the CDN."""
import hashlib
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common as c
import dy_client as cli


class SetupTests(unittest.TestCase):
    def setUp(self):
        tmp = c.STORE / "tmp"
        tmp.mkdir(exist_ok=True, parents=True)
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=tmp)))
        self.enterContext(patch.object(c, "STORE", root / "test db"))
        self.wsl = self.enterContext(patch.object(cli, "_wsl", side_effect=AssertionError("no WSL")))
        self.download = self.enterContext(patch.object(cli, "_download", side_effect=AssertionError("offline")))
        self.data = b"fixture, not executable"
        self.enterContext(patch.object(cli, "ARCHIVE_SHA", hashlib.sha256(self.data).hexdigest()))
        self.cfg = c.STORE / "douyin-client.json"

    def test_unconfigured_login_and_invalid_distro_do_not_download(self):
        self.assertFalse(cli.configured())
        with self.assertRaisesRegex(c.WatchError, "dy-setup"):
            cli.login()
        for distro in ("", "--help", "../Demo", "Demo\n", "Demo:bad", "x"*65):
            with self.assertRaises(c.WatchError):
                cli.setup(distro)
        self.wsl.assert_not_called()
        self.download.assert_not_called()
        self.assertFalse(self.cfg.exists())

    def test_invalid_saved_config_does_not_start_a_process(self):
        for change in ({"distro": 123}, {"distro": "../Demo"}, {"useNobody": 1}, {"version":"0"}):
            c.dump(self.cfg, {**dict(distro="Demo", useNobody=False, version=cli.VERSION), **change})
            self.assertFalse(cli.configured())
            with self.assertRaisesRegex(c.WatchError, "dy-setup"):
                cli._configuration()
        self.wsl.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows WSL adapter")
    def test_noexec_environment_does_not_enable_login(self):
        self.wsl.side_effect = [(0,b"1000"), (82,b"")]
        self.download.side_effect = [self.data]
        with self.assertRaisesRegex(c.WatchError, "不允许执行"):
            cli.setup("Demo")
        self.assertFalse(cli.configured())
        self.assertFalse((c.STORE/"douyin-runtime.json").exists())

    def test_replaced_or_unusable_program_stops_without_login_retry(self):
        self.wsl.side_effect = [(83,b"diagnostic"), (126,b"diagnostic")]
        with patch.object(cli, "_home", return_value="/dev/shm/videoatlas-dy.1234567890"):
            for hint in ("版本或文件已变化", "无法执行"):
                with self.assertRaisesRegex(c.WatchError, hint) as error:
                    cli.call("auth", "status")
                self.assertNotIn("diagnostic", str(error.exception))
        self.assertEqual(self.wsl.call_count, 2)
        self.download.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows WSL adapter")
    def test_verified_download_only_once_with_private_settings(self):
        self.wsl.side_effect = [(0,b"1000\n"),(0,b"")]*2
        self.download.side_effect = [self.data]
        for _ in range(2):
            self.assertEqual(cli.setup("Ubuntu-24.04")["status"], "configured")
        self.assertTrue(cli.configured())
        self.assertFalse(cli._configuration()["useNobody"])
        self.assertEqual(self.download.call_count, 1)
        self.assertEqual(cli._archive().read_bytes(), self.data)
        self.assertEqual(self.wsl.call_args.args[0], cli.PROBE)
        self.assertFalse((c.STORE/"douyin-runtime.json").exists())
        self.assertFalse((c.STORE/"douyin.json").exists())

    @unittest.skipUnless(os.name == "nt", "Windows WSL adapter")
    def test_local_archive_root_fallback_and_binding(self):
        path = c.STORE.parent / "official copy.tar.gz"
        path.write_bytes(self.data)
        self.wsl.side_effect = [(0,b"0\n"), (0,b""), (0,b"1000")]
        cli.setup("Demo", path)
        self.assertTrue(cli._configuration()["useNobody"])
        c.dump(c.STORE / "douyin-runtime.json", {"home":"/dev/shm/videoatlas-dy.1234567890"})
        with self.assertRaisesRegex(c.WatchError,"dy-logout"):
            cli.setup("Other")
        self.assertEqual(cli._configuration()["distro"],"Demo")
        self.download.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows WSL adapter")
    def test_damaged_archive_or_failed_probe_never_enables_sign_in(self):
        self.wsl.side_effect = [(0,b"1000"), (0,b"1000"), (1,b"")]
        self.download.side_effect = [b"invalid", self.data]
        with self.assertRaisesRegex(c.WatchError, "校验失败"):
            cli.setup("Demo")
        self.assertFalse(cli._archive().exists())
        with self.assertRaisesRegex(c.WatchError, "检查失败"):
            cli.setup("Demo")
        self.assertFalse(cli.configured())
        self.assertFalse((c.STORE/"douyin-runtime.json").exists())


if __name__ == "__main__":
    unittest.main()
