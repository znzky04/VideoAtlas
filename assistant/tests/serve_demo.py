"""Serve a disposable empty library. Never use the developer's archive or a live website."""
import base64
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import common as c


def serve():
    c.guard(5_000_000)
    tmp = c.STORE / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmp) as td:
        c.ROOT = root = Path(td)
        c.STORE, c.INBOX, c.NOTES = root / "db", root / "inbox", root / "notes"
        c.INDEX = c.STORE / "catalog.json"
        c.DY, c.BRIDGE, c.ART = (root / key for key in ("dy", "jobs", "guides"))
        import online
        import douyin
        import dy_client
        import server
        import public_sample
        from test_online import A, B, C, D, E, F, capture

        def fake(payload):
            if payload["op"] == "feed":
                return capture(E, A, B, C, D) if online.state() else capture(A, B, C, D)
            if payload["op"] == "search" and payload["q"] == "玻璃杯布光":
                if payload["site"] == "dy":
                    return {"rows": [dict(id="1000000000000000005", title="玻璃杯布光 · 侧光", author="演示")]}
                return {"rows": [dict(id=F, title="玻璃杯布光 · 逆光", author="演示")]}
            raise c.WatchError("仅允许离线测试。")

        def share(code, timeout):
            if code != "ExampleCode":
                raise c.WatchError("模拟短链未识别。")
            return "https://www.douyin.com/video/1000000000000000003"

        douyin.resolve_share = share
        online.read_public = public_sample.read_public = fake
        # Simulate the official API at the Python boundary. No access to WSL, credentials or a live account.
        home = "/dev/shm/videoatlas-dy.1234567890"
        def offline(*args, **kwargs):
            raise AssertionError("offline test attempted to start WSL or download a client")
        dy_client._wsl = dy_client._download = offline
        dy_client._home = lambda: home
        dy_client._configuration = lambda: {"distro": "Demo"}
        dy_client.qr_bytes = lambda path: base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        authorized = False
        def account(*args):
            nonlocal authorized
            if args == ("auth", "status"):
                return {"logged_in": authorized, "open_id": "demo",
                        "credential_status": "valid" if authorized else "missing"}
            if args == ("auth", "login", "--begin"):
                return dict(status="pending", qr_image_path=home+"/demo.png", expires_at="2099-12-31T12:00:00Z")
            if args == ("auth", "login", "--complete"):
                authorized = True
                return {"status": "success"}
            if args == ("auth", "logout"):
                authorized = False
                return {}
            if args[:2] == ("user", "favorites") and authorized:
                key = "1000000000000000004"
                folder = c.STORE / "prepared" / key
                if not folder.exists():
                    folder.mkdir(parents=True)
                    frame = "at_4000000.jpg"
                    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                                    "color=c=blue:s=320x180", "-frames:v", "1", str(folder/frame)],
                                   check=True, timeout=15, creationflags=c.CREATE_FLAGS)
                    c.dump(folder/"source.json", {"id":key, "state":"ready", "title":"示例 · 玻璃反光控制"})
                    c.dump(folder/"frames.json", [{"pts":4, "time":4, "file":frame}])
                item = {"ItemInfo":{"BaseInfo":{"Id":int(key),"Desc":"示例 · 玻璃反光控制"}}}
                return {"err_no":0, "data":{"ItemIds":[int(key)], "Items":[item], "HasMore":False}}
            raise c.WatchError("只允许模拟的扫码和收藏查询。")
        dy_client.call = account
        with server.Server((server.HOST, 0), server.Handler) as http:
            http.viewer = server.Viewer()
            print(f"http://{server.HOST}:{http.server_port}", flush=True)
            http.serve_forever(poll_interval=.1)


if __name__ == "__main__":
    serve()
