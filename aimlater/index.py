"""Content index: contact sheets the agent can LOOK at, plus a persistent tag store (classification/content_tags.json)."""
import json, re, subprocess
from datetime import datetime
import numpy as np, cv2
from . import clips, render, paths

TAGS = paths.CLASSIFICATION / "content_tags.json"


def sheet(clip_id, n=6, force=False):
    """Contact sheet: n frames spread over the clip (360 clips are shown as levelled equirect panoramas)."""
    clip = clips.find(clip_id)
    f = paths.CACHE / "sheets" / (clip["id"] + ".jpg")
    if f.exists() and not force:
        return f
    info = clips.probe(clip["path"])
    tiles = []
    for i in range(n):
        t = info["duration"] * (i + 0.5) / n
        img = None
        if clip["kind"] == "360":
            img = render.still(clip["id"], t, w=800, h=400)
        else:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(clip["path"]), "-frames:v", "1",
                                  "-vf", "scale=800:400:force_original_aspect_ratio=decrease,pad=800:400:(ow-iw)/2:(oh-ih)/2",
                                  "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
            if len(raw) == 960000:
                img = np.frombuffer(raw, np.uint8).reshape(400, 800, 3).copy()
        if img is None:
            img = np.zeros((400, 800, 3), np.uint8)
        for col, th in (((0, 0, 0), 4), ((0, 255, 255), 2)):
            cv2.putText(img, f"{t:6.1f}s", (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, col, th)
        tiles.append(img)
    rows = [np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)]
    cv2.imwrite(str(paths.out(f)), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])
    return f


def load_tags():
    return json.loads(TAGS.read_text(encoding="utf-8")) if TAGS.exists() else {}


def save_tag(clip_id, **fields):
    """Fields: summary, tags[list], people[list], location, rating(1-5), segments[[t0,t1,desc]...]."""
    tags = load_tags()
    cur = tags.get(clip_id, {})
    cur.update({k: v for k, v in fields.items() if v is not None})
    tags[clip_id] = cur
    paths.out(TAGS).write_text(json.dumps(tags, indent=1, ensure_ascii=False), encoding="utf-8")
    return cur


def scan(gap_min=60, log=print):
    """List every clip in the Camera folders in classification/catalog.json. A pause longer than `gap_min` minutes
    starts a new session. Date and time come from the file name (VID_YYYYMMDD_HHMMSS_...)."""
    assets, last, n = [], None, 0
    for cid in clips.all_ids():
        c = clips.find(cid)
        m = re.search(r"(\d{8})_(\d{6})", cid)
        when = datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S") if m else datetime.fromtimestamp(c["path"].stat().st_mtime)
        try:
            dur = round(clips.probe(c["path"])["duration"], 2)
        except Exception as e:
            log(f"skipped {c['path'].name}: cannot be read ({type(e).__name__})")
            continue
        assets.append({"id": cid, "kind": c["kind"], "date": f"{when:%Y-%m-%d}", "captured_at": when.isoformat(), "duration_s": dur})
    assets.sort(key=lambda a: (a["captured_at"], a["id"]))
    for a in assets:
        when = datetime.fromisoformat(a["captured_at"])
        if last is None or (when - last).total_seconds() > gap_min * 60:
            n += 1
        last = when
        a["session"] = f"S{n:02d}"
    paths.out(paths.CLASSIFICATION / "catalog.json").write_text(json.dumps({"assets": assets}, indent=1), encoding="utf-8")
    return assets


def catalog():
    f = paths.CLASSIFICATION / "catalog.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"assets": scan()}


def find(date=None, session=None, kind=None, text=None, untagged=False, min_dur=None):
    tags = load_tags()
    out = []
    for a in catalog()["assets"]:
        if a["kind"] in ("proxy_video", "photo"):
            continue
        tg = tags.get(a["id"], {})
        blob = json.dumps(tg, ensure_ascii=False).lower()
        if date and a["date"] != date:
            continue
        if session and a.get("session") != session:
            continue
        if kind and a["kind"] != kind:
            continue
        if text and not all(w in blob for w in text.lower().split()):
            continue
        if untagged and tg:
            continue
        if min_dur and (a.get("duration_s") or 0) < min_dur:
            continue
        out.append({"id": a["id"], "kind": a["kind"], "date": a["date"], "time": a["captured_at"][11:19],
                    "session": a.get("session"), "duration_s": a.get("duration_s"), "tags": tg})
    return out
