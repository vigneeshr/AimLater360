"""Locate footage files (read-only) and probe them."""
import json, subprocess, functools
from pathlib import Path
from . import paths


@functools.lru_cache(None)
def _all_files():
    return {p.name: p for c in paths.camera_dirs() for p in c.iterdir() if p.is_file()}


def find(clip_id):
    """clip_id = file stem, e.g. VID_20200101_120000_00_001. Returns dict(kind, path, lrv)."""
    clip_id = Path(clip_id).stem
    files = _all_files()
    for ext, kind in ((".insv", "360"), (".mp4", "flat"), (".jpg", "photo")):
        if clip_id + ext in files:
            lrv = None
            if kind == "360":
                parts = clip_id.split("_")
                cand = "LRV_" + "_".join(parts[1:3]) + "_01_" + parts[-1] + ".lrv"
                lrv = files.get(cand)
            if kind == "flat" and clip_id.startswith("PRO_"):
                kind = "pro_fisheye"
            return {"id": clip_id, "kind": kind, "path": files[clip_id + ext], "lrv": lrv}
    raise FileNotFoundError(f"clip not found in the Camera folders of {paths.ROOT}: {clip_id}")


@functools.lru_cache(None)
def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_frames:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    a, b = s["r_frame_rate"].split("/")
    fps = int(a) / int(b)
    dur = float(j["format"]["duration"])
    n = int(s["nb_frames"]) if str(s.get("nb_frames", "")).isdigit() else int(round(dur * fps))
    return {"width": s["width"], "height": s["height"], "fps": fps, "frames": n, "duration": dur}


def all_ids(kinds=("360", "flat", "pro_fisheye")):
    out = []
    for name in sorted(_all_files()):
        stem, ext = name.rsplit(".", 1)
        if ext in ("insv", "mp4"):
            c = find(stem)
            if c["kind"] in kinds:
                out.append(stem)
    return out
