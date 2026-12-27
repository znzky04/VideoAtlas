"""Serve a disposable empty library. Never use the developer's archive or a live website."""
from pathlib import Path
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
        import server
        import public_sample
        from test_online import A, B, C, D, E, capture

        def fake(payload):
            if payload["op"] == "feed":
                return capture(E, A, B, C, D) if online.state() else capture(A, B, C, D)
            if payload["op"] == "search":
                return {"rows": [dict(id=E, title="示例工作流", author="演示")]}
            raise c.WatchError("仅允许离线测试。")

        def share(code, timeout):
            if code != "ExampleCode":
                raise c.WatchError("模拟短链未识别。")
            return "https://www.douyin.com/video/1000000000000000003"

        douyin.resolve_share = share
        online.read_public = public_sample.read_public = fake
        with server.Server((server.HOST, 0), server.Handler) as http:
            http.viewer = server.Viewer()
            print(f"http://{server.HOST}:{http.server_port}", flush=True)
            http.serve_forever(poll_interval=.1)


if __name__ == "__main__":
    serve()
