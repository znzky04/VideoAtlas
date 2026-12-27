"""Windows shortcuts. Open the viewer, or choose local material without copying it."""
import os
import sys

from common import MEDIA, IMAGES, WatchError
from subtitles import EXTENSIONS
from server import start
from watch import process


def select_files():
    try:
        from tkinter import Tk, filedialog
        window = Tk()
    except Exception as exc:
        raise WatchError("无法打开选取窗口。可以把文件拖到「添加素材.cmd」。") from exc
    window.withdraw()
    try:
        window.attributes("-topmost", True)
        return filedialog.askopenfilenames(
            parent=window, title="选择视频、音频、图片或字幕，可多选",
            filetypes=[("本机素材", " ".join("*"+s for s in sorted(MEDIA|IMAGES|EXTENSIONS)))])
    finally:
        window.destroy()


def launch(argv):
    target = ""
    if argv[0] == "add":
        files = argv[1:] or select_files()
        if not files:
            return 0
        print("使用本机文件，不上传、不移动原件。请保留这个窗口。", flush=True)
        records = process(files, lambda msg: print(msg, flush=True))
        ids = [r["id"] for r in records if r.get("id")]
        if not ids:
            raise WatchError("没有成功添加的文件。可检查上面的提示后重试。")
        target = ids[0]
    return start(no_open=os.environ.get("VIDEOATLAS_NO_OPEN") == "1", focus=target)


if __name__ == "__main__":
    try:
        sys.exit(launch(sys.argv[1:]))
    except WatchError as e:
        print(e, file=sys.stderr)
        sys.exit(2)
    except OSError:
        print("请检查本机目录、磁盘空间和文件占用。", file=sys.stderr)
        sys.exit(3)
    except KeyboardInterrupt:
        print("已停止，已完成的片段可以复用。")
