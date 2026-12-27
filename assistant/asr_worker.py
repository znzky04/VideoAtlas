"""Offline speech recognition worker, launched only with a local model directory."""
import json
from pathlib import Path
import sys


def transcribe(model_folder, start):
    import numpy as np
    from faster_whisper import WhisperModel
    from opencc import OpenCC

    pcm = np.frombuffer(sys.stdin.buffer.read(), dtype="<f4")
    if not len(pcm):
        raise ValueError("empty audio")
    model = WhisperModel(str(model_folder), device="cpu", compute_type="int8",
                         cpu_threads=4, local_files_only=True)
    segments, info = model.transcribe(pcm, beam_size=3, vad_filter=True,
                                      condition_on_previous_text=False,
                                      vad_parameters=dict(min_silence_duration_ms=500))
    cc = OpenCC("t2s")
    rows = []
    for s in segments:
        text = cc.convert(s.text.strip())
        if text:
            rows.append(dict(start=round(start+s.start, 3), end=round(start+s.end, 3), text=text))
    return {"language": info.language, "segments": rows}


if __name__ == "__main__":
    print(json.dumps(transcribe(Path(sys.argv[1]), float(sys.argv[2])), ensure_ascii=False))
