"""Official Douyin workflow. Synthetic payloads, no WSL, network or live account."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common as c
import catalog
import douyin
import dy_account as account
import dy_client as client
import online
import server
import watch
import test_douyin as fixture
from test_douyin import ONE, TWO, THREE, NOTE


def sample(key, title="构图教程"):
    return dict(ItemInfo=dict(BaseInfo=dict(Id=int(key), Desc=title, OpenUserId="hidden", GroupId=1),
                              MarkerInfo=dict(IsCollected=True), VideoInfo=dict(Cover="omit"),
                              ShareInfo=dict(Url="https://www.iesdouyin.com/share/video/"+key+"/?t=omit")),
                RelatedUserInfo={"hidden": {"BaseInfo": {"Nickname": "讲师", "Other": "omit"}}})


def page(keys, items, more=False, cursor=0):
    return {"err_no": 0, "data": {"ItemIds": list(map(int, keys)), "Items": items,
                                  "HasMore": more, "Cursor": cursor, "FilterReason": {}}}


class AccountTests(unittest.TestCase):
    def setUp(self):
        fixture.DouyinWorkflow.setUp(self)
        self.blocked = self.enterContext(patch.object(client, "_wsl", side_effect=AssertionError("no WSL")))
        self.enterContext(patch.object(client, "_download", side_effect=AssertionError("no downloads")))

    def test_subset_nonpositional_19digit_ids_and_allowlist(self):
        with patch.object(client, "login", return_value={"status": "ready", "binding":"a"*64}), \
                patch.object(client, "call", return_value=page([ONE, TWO, THREE], [sample(TWO)])):
            first = douyin.sync_account()
            again = douyin.sync_account()
        self.assertEqual((first["added"], first["ids"]), (3, [ONE, TWO, THREE]))
        self.assertEqual(again["added"], 0)
        self.assertIn("2 项未返回", first["coverage"])
        self.assertEqual(first["channel"], "account")
        rows = douyin.state()["entries"]
        self.assertEqual(rows[TWO]["title"], "构图教程")
        self.assertEqual(rows[TWO]["author"], "讲师")
        self.assertEqual(rows[ONE]["title"], "")
        self.assertEqual(douyin.state()["updates"], [ONE, TWO, THREE])
        self.assertTrue(all(k not in douyin.location().read_text(encoding="utf8")
                            for k in ("omit", "hidden", "ShareInfo", "RelatedUserInfo")))
        self.assertEqual(catalog.snapshot()["info"]["dy_favorites"], 3)
        self.assertEqual(catalog.snapshot()["rows"][ONE]["label"], "仅编号")
        self.assertEqual(catalog.snapshot()["rows"][TWO]["label"], "仅目录")

    def test_serial_pages_time_bounds_and_deduplication(self):
        cursor = 1700000000000000
        with patch.object(account.time, "time_ns", return_value=(cursor+account.DAY)*1000), \
                patch.object(client, "call", side_effect=[page([ONE, TWO], [sample(TWO)], True, cursor),
                                                         page([TWO, THREE], [sample(ONE)], False)]) as call:
            with self.assertRaises(c.WatchError):
                account.read_recent({})
            self.assertEqual(call.call_args_list[1].args[-1], str(cursor))
            self.assertEqual(call.call_args_list[1].args[-3], str(cursor-29*account.DAY))
        with patch.object(account.time, "time_ns", return_value=(cursor+account.DAY)*1000), \
                patch.object(client, "call", side_effect=[page([ONE,TWO], [], True, cursor),
                                                         page([TWO,THREE], [sample(TWO)])]):
            batch, meta = account.read_recent({})
        self.assertEqual(list(batch), [ONE, TWO, THREE])
        self.assertEqual(meta["through"], cursor+account.DAY)
        self.assertEqual(batch[TWO]["title"], "构图教程")

    def test_missing_cursor_never_advances_checkpoint(self):
        old = {"through": 1700000000000000}
        for cursor in (1, None, "bad", 1700000000000, 99999999999999999):
            with patch.object(client, "call", return_value=page([ONE], [], True, cursor)) as call:
                batch, meta = account.read_recent(old)
                self.assertIn("部分", meta["coverage"])
                self.assertEqual(meta["through"], old["through"])
                self.assertEqual(call.call_count, 1)
                self.assertEqual(call.call_args.args[-3], str(old["through"]-account.DAY))

    def test_second_page_failure_preserves_batch_and_index(self):
        douyin.sync(NOTE)
        before = douyin.location().read_bytes(), c.INDEX.read_bytes(), online.feed_file().read_bytes()
        cursor = 1700000000000000
        with patch.object(account.time, "time_ns", return_value=(cursor+account.DAY)*1000), \
                patch.object(client, "login", return_value={"status":"ready", "binding":"a"*64}), \
                patch.object(client, "call", side_effect=[page([ONE], [], True, cursor), c.WatchError("timeout")]):
            with self.assertRaises(c.WatchError):
                douyin.sync_account()
        self.assertEqual((douyin.location().read_bytes(), c.INDEX.read_bytes(), online.feed_file().read_bytes()), before)

    def test_page_limit_resumes_only_on_manual_request_then_catches_up(self):
        upper = 1800000000000000
        keys = [str(int(ONE)+100+i) for i in range(20)]
        pages = [page([key], [], True, upper-(i+1)*1000000) for i,key in enumerate(keys)]
        auth = {"status": "ready", "binding": "a"*64}
        with patch.object(account.time, "time_ns", return_value=upper*1000), \
                patch.object(client, "login", return_value=auth), \
                patch.object(client, "call", side_effect=pages) as read:
            partial = douyin.sync_account()
            self.assertEqual(partial["added"], 20)
            self.assertIn("下次手动", partial["coverage"])
            self.assertNotIn("binding", partial)
            self.assertNotIn("resume", partial)
            online.updates(source="dy")
            self.assertEqual(read.call_count, 20)
        old = douyin.state()
        self.assertEqual(old["through"], 0)
        self.assertEqual(old["resume"], [upper-30*account.DAY, upper-20000000, upper])
        douyin.sync(NOTE)
        self.assertEqual(douyin.state()["resume"], old["resume"])
        later = upper + 50000000
        with patch.object(account.time, "time_ns", return_value=later*1000), \
                patch.object(client, "login", return_value=auth), \
                patch.object(client, "call", side_effect=[
                    page([ONE, keys[-1]], [sample(ONE)]), page([THREE, keys[0]], [])]) as read:
            final = douyin.sync_account()
        self.assertEqual(read.call_count, 2)
        self.assertEqual(read.call_args_list[0].args[-1], str(old["resume"][1]))
        self.assertEqual(read.call_args_list[1].args[-3:], (str(upper-account.DAY),"--max-time",str(later)))
        self.assertEqual(final["ids"], [THREE, ONE])
        self.assertNotIn("resume", douyin.state())
        self.assertEqual(douyin.state()["through"], later)
        self.assertEqual(len(douyin.state()["entries"]), 23)
        self.assertEqual(len(online.updates(source="dy",batch=partial["lastChange"])), 20)

    def test_account_change_blocks_sync_and_selected_text_without_leaking_identity(self):
        identity = {"logged_in": True, "open_id": "test-original"}
        with patch.object(client, "call", side_effect=[identity, page([ONE],[sample(ONE)])]):
            result = douyin.sync_account()
        binding = douyin.state()["binding"]
        self.assertNotIn("test-original", douyin.location().read_text(encoding="utf8"))
        self.assertNotIn(binding, str(result))
        self.assertNotIn(binding, c.INDEX.read_text(encoding="utf8"))
        before = douyin.location().read_bytes(), c.INDEX.read_bytes()
        for info in ({"logged_in": True}, {"logged_in": True, "open_id":"test-other"}):
            for operation in (douyin.sync_account, lambda: account.text(ONE)):
                with patch.object(client, "call", return_value=info) as call, \
                        self.assertRaisesRegex(c.WatchError, "账号"):
                    operation()
                call.assert_called_once_with("auth", "status")
        self.assertEqual((douyin.location().read_bytes(), c.INDEX.read_bytes()), before)
        with patch.object(client, "call", side_effect=[identity, {"high_quality_text":"相同账号"}]):
            self.assertEqual(account.text(ONE)["text"], "相同账号")

    def test_expired_missing_permissions_and_unconfirmed_logout(self):
        info = {"logged_in": False, "token_expired": True, "open_id": "test-expired"}
        with patch.object(client, "call", return_value=info) as call:
            self.assertEqual(client.status(), {"active":False, "needsScan":False})
            self.assertEqual(client.login()["status"], "renew-on-use")
            self.assertEqual(client.login(identify=True)["status"], "ready")
            self.assertTrue(all(x.args==("auth","status") for x in call.call_args_list))
        for extra in ({"scope_metadata_missing":True}, {"missing_scopes":[client.SCOPE]},
                      {"credential_status":"missing"}):
            with patch.object(client, "call", return_value=dict(info, **extra)):
                self.assertEqual(client.status(), {"active":False, "needsScan":True})
        with patch.object(client, "call", return_value={"logged_in":True, "missing_scopes":"unknown"}):
            with self.assertRaises(c.WatchError):
                client.status()
        for first in ({}, client.LoginRequired("expired")):
            with patch.object(client,"_home", return_value="test"), \
                    patch.object(client,"call", side_effect=[first,info]) as call, \
                    self.assertRaisesRegex(c.WatchError, "无法确认退出"):
                client.logout()
            self.assertEqual(call.call_count,2)

    def test_refresh_failure_never_opens_qr_or_overwrites_previous_results(self):
        douyin.sync(NOTE)
        before = douyin.location().read_bytes(), c.INDEX.read_bytes()
        self.blocked.side_effect = [
            (0,b'{"ok":true,"data":{"token_expired":true,"open_id":"fixture"}}'),
            (1,b'{"ok":false,"error":{"code":"AUTH_REFRESH_FAILED","message":"private"}}')]
        with patch.object(client,"_home",return_value="test"), self.assertRaisesRegex(c.WatchError, "续期") as err:
            douyin.sync_account()
        self.assertNotIn("private",str(err.exception))
        self.assertEqual(self.blocked.call_count,2)
        self.assertEqual((douyin.location().read_bytes(),c.INDEX.read_bytes()),before)

    def test_empty_success_and_old_notes(self):
        with patch.object(client, "login", return_value={"status":"ready", "binding":"a"*64}), \
                patch.object(client, "call", return_value=page([], [])):
            self.assertEqual(douyin.sync_account()["added"], 0)
            through = douyin.state()["through"]
            self.assertGreater(through, 0)
            douyin.sync(NOTE)
            self.assertEqual(douyin.state()["through"], through)
            result = douyin.sync_account()
            self.assertEqual(result["added"], 0)
            self.assertEqual(douyin.state()["updates"], [TWO])
            self.assertEqual(douyin.state()["entries"][TWO]["kind"], "note")

    def test_bad_envelope_mismatched_details_and_negative_marker(self):
        conflict = sample(ONE)
        conflict["ItemInfo"]["ShareInfo"]["Url"] = NOTE
        uncollected = sample(ONE)
        uncollected["ItemInfo"]["MarkerInfo"]["IsCollected"] = False
        for invalid in ({"err_no":1,"data":page([ONE],[])["data"]}, {}, {"Items":[]},
                        page([ONE], [sample(TWO)]), page([ONE],[uncollected]), page([ONE],[conflict]),
                        page(["123"], []), page([ONE], ["bad"]), page([ONE]*31, [])):
            with patch.object(client, "call", return_value=invalid), self.assertRaises(c.WatchError):
                account.read_recent({})
        self.assertFalse(douyin.location().exists())

    def test_status_or_search_never_calls_cli(self):
        v = server.Viewer()
        for payload in ({"manual":True},{"manual":1,"confirmed":False},{"manual":True,"confirmed":None},
                        {"manual":True,"confirmed":False,"due":True},{"manual":True,"confirmed":False,"source":"dy"}):
            with self.assertRaises(c.WatchError):
                v.post("sync-dy-account", payload)
        for payload in ({}, {"manual":True}, {"manual":True,"confirmLogout":1}):
            with self.assertRaises(c.WatchError):
                v.post("logout-dy", payload)
        with redirect_stdout(io.StringIO()), patch.object(client,"call") as call:
            for args in ("status", "refresh", "updates --source dy", "search --scope dy-favorites"):
                watch.run(watch.cli().parse_args(args.split()))
            for args in ("sync --account", "sync --source dy --confirm", "sync --source dy --account --full",
                         "sync --source dy --account --file -", "sync --source dy --account "+ONE):
                with self.assertRaises(c.WatchError):
                    watch.run(watch.cli().parse_args(args.split()))
            call.assert_not_called()

    def test_pending_never_reads_the_account_or_writes(self):
        v = server.Viewer()
        with patch.object(client, "login", return_value={"status":"pending", "image":"test.png"}), \
                patch.object(client, "qr_bytes", return_value=b"test"), patch.object(account,"read_recent") as read:
            response = v.post("sync-dy-account", {"manual":True,"confirmed":False})
            self.assertNotIn("image", response)
            self.assertIn("qr", response)
            read.assert_not_called()
        self.assertFalse(douyin.location().exists())

    def test_login_confirmation_and_logout_are_explicit(self):
        with patch.object(client, "call", side_effect=[{"status":"success"}, {"logged_in":True}]) as call:
            self.assertEqual(client.login(True), {"status":"ready"})
            self.assertEqual(call.call_args_list[0].args, ("auth","login","--complete"))
        with patch.object(client, "_home", return_value="test"), \
                patch.object(client, "call", side_effect=[{}, {"logged_in":False,"credential_status":"missing"}]) as call:
            self.assertEqual(client.logout()["status"], "signed-out")
            self.assertEqual(call.call_args_list[0].args, ("auth","logout"))
        with patch.object(client, "call", return_value={"logged_in":True, "missing_scopes":["user.video.list.info"]}):
            self.assertFalse(client.status()["needsScan"])
        with patch.object(client, "call", return_value={"logged_in":True, "missing_scopes":[client.SCOPE]}):
            self.assertTrue(client.status()["needsScan"])

    def test_qr_bounds_expiration_and_no_raw_diagnostics(self):
        h = "/dev/shm/videoatlas-dy.1234567890"
        with patch.object(client, "_home", return_value=h):
            for val in (h+"/../../file.png",h+"/a.txt", "/dev/shm/other/a.png", "C:/temp/x.png", h+"/qr.png?extra"):
                with self.assertRaises(c.WatchError):
                    client._qr_path(val)
            with patch.object(client, "call", return_value={"status":"pending","expires_at":"2000-01-01T00:00:00Z"}):
                with self.assertRaisesRegex(c.WatchError, "失效"):
                    client.login(True)
            self.blocked.side_effect = None
            for raw in (b"not-json", b'{"ok":false,"error":{"code":"AUTH_DEVICE_UNAVAILABLE","message":"private"}}',
                        b'{"ok":false,"data":{"secret":"private"}}'):
                self.blocked.return_value = (1, raw)
                with self.assertRaises(c.WatchError) as exc:
                    client.call("auth","status")
                self.assertNotIn("private",str(exc.exception))

    def test_targeted_text_only(self):
        douyin.sync(ONE)
        with patch.object(client,"status",return_value={"needsScan":False}), \
                patch.object(client,"call",return_value={"err_no":0,"data":{"high_quality_text":"步骤一 颜色"}}) as call:
            with self.assertRaises(c.WatchError):
                account.text(TWO)
            call.assert_not_called()
            self.assertEqual(account.text(ONE)["text"], "步骤一 颜色")
            call.assert_called_once_with("video","text","--video-id", ONE)
            call.return_value = {"data":{"high_quality_text":"other", "item_id":TWO}}
            with self.assertRaises(c.WatchError):
                account.text(ONE)

if __name__ == "__main__":
    unittest.main()
