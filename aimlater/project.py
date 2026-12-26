"""Edit projects: Working/projects/<slug>/project.json is the single hand-off document between agent, UI and renderer."""
import json, re, time, subprocess, os, shutil
from . import paths, render, clips

STATUSES = ("draft", "needs_user", "user_done", "rendered")


def pdir(slug):
    if not re.fullmatch(r"[a-z0-9_-]+", str(slug)):
        raise ValueError(f"bad project name: {slug!r}")
    return paths.PROJECTS / slug


def load(slug):
    return json.loads((pdir(slug) / "project.json").read_text(encoding="utf-8"))


def save(p):
    f = paths.out(pdir(p["slug"]) / "project.json")
    if f.exists():
        shutil.copyfile(f, f.with_suffix(".bak.json"))
    p["updated"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(p, indent=1, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)
    return f


def new(slug, brief, w=1920, h=1080, fps=30):
    slug = re.sub(r"[^a-z0-9_-]+", "-", slug.lower()).strip("-")
    if w % 2 or h % 2:
        raise ValueError("width and height must be even numbers")
    if (pdir(slug) / "project.json").exists():
        raise FileExistsError(f"project exists: {slug}")
    p = {"slug": slug, "brief": brief, "status": "draft", "output": {"width": w, "height": h, "fps": fps},
         "agent_message": "", "user_message": "", "music": None, "xfade": 0.0, "shots": []}
    save(p)
    return p


def add_shot(p, clip, t_in, t_out, why="", action="approve", ask="", yaw=0.0, pitch=0.0, fov=95.0, speed=1.0):
    """action = what the user must do in the review UI: approve | aim | track | trim."""
    c = clips.find(clip)
    n = 1 + max([int(s["id"][1:]) for s in p["shots"]] or [0])
    s = {"id": f"s{n:02d}", "clip": c["id"], "kind": c["kind"], "in": round(float(t_in), 2), "out": round(float(t_out), 2),
         "speed": speed, "mute": False, "why": why, "action": action, "ask": ask, "decision": None, "user_note": "",
         "keyframes": [{"t": round(float(t_in), 2), "yaw": yaw, "pitch": pitch, "roll": 0.0, "fov": fov}]}
    p["shots"].append(s)
    return s


def prepare(p, log=print, pad=8.0):
    """Build review proxies. Long clips (> 45 s) only get the part around the shots (+- pad seconds) rendered."""
    for cid in dict.fromkeys(s["clip"] for s in p["shots"]):
        ss = [s for s in p["shots"] if s["clip"] == cid]
        win = None
        c = clips.find(cid)
        if c["kind"] == "360" and clips.probe(c["path"])["duration"] > 45:
            win = (min(s["in"] for s in ss) - pad, max(s["out"] for s in ss) + pad)
        log(f"proxy: {cid} {win or 'full'}")
        render.make_proxy(cid, log=log, window=win)


def accepted(p):
    return [s for s in p["shots"] if s.get("decision") != "reject"]


def burn_caption(f, cap, w, h):
    """Burn a day-card style caption (big + small line, fades in/out) into rendered shot f (in place)."""
    big, small = cap.get("big", ""), cap.get("small", "")
    t0, t1 = float(cap.get("start", 0.0)), float(cap.get("end", 1.9))
    fa = f"if(lt(t,{t0}+0.3),(t-{t0})/0.3,if(gt(t,{t1}-0.4),({t1}-t)/0.4,1))"
    win = os.name == "nt"                       # elsewhere let fontconfig pick a bold sans font
    font = r"fontfile='C\:/Windows/Fonts/impact.ttf'" if win else "font='Sans Bold'"
    font2 = r"fontfile='C\:/Windows/Fonts/segoeuib.ttf'" if win else "font='Sans Bold'"
    common = f"fontcolor=white:shadowcolor=black@0.7:shadowx=3:shadowy=3:alpha='{fa}':enable='between(t,{t0},{t1})':x=(w-text_w)/2"
    vf = (f"drawtext={font}:text='{big}':fontsize={int(h*0.075)}:y=h*0.40:{common},"
          f"drawtext={font2}:text='{small}':fontsize={int(h*0.030)}:y=h*0.40+{int(h*0.095)}:{common}")
    tmp = f.with_name(f.stem + "_cap.mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-vf", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "17",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", str(tmp)])
    if r.returncode:
        raise RuntimeError("caption failed")
    os.replace(tmp, f)


def render_all(p, draft=False, only=None, log=print):
    o = p["output"]
    w, h = o["width"], o["height"]
    if draft:
        w, h = (w // 2) // 2 * 2, (h // 2) // 2 * 2
    outs = []
    for s in accepted(p):
        if only and s["id"] not in only:
            continue
        f = pdir(p["slug"]) / ("draft" if draft else "shots") / f"{s['id']}.mp4"
        log(f"render {s['id']} {s['clip']} {s['in']}-{s['out']}s")
        render.render_shot(s, f, w, h, o["fps"], draft=draft, log=log)
        if s.get("caption"):
            burn_caption(f, s["caption"], w, h)
        outs.append(f)
    return outs


def assemble(p, draft=False, log=print):
    """Join rendered shots in order (hard cuts, or crossfades if p['xfade'] > 0), optionally mix music under it."""
    d = pdir(p["slug"])
    files = [d / ("draft" if draft else "shots") / f"{s['id']}.mp4" for s in accepted(p)]
    files = [f for f in files if f.exists()]
    if not files:
        raise RuntimeError("no rendered shots")
    name = f"{p['slug']}{'_draft' if draft else ''}.mp4"
    final = paths.out((d if draft else paths.WORK / "Reels") / name)
    joined = paths.out(d / "_joined.mp4")
    xf = float(p.get("xfade") or 0)
    if xf <= 0 or len(files) == 1:
        lst = paths.out(d / "_concat.txt")
        lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in files), encoding="utf-8")
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)]
    else:
        durs = [clips.probe(f)["duration"] for f in files]
        cmd = ["ffmpeg", "-v", "error", "-y"]
        for f in files:
            cmd += ["-i", str(f)]
        fc, v, a, off = [], "[0:v]", "[0:a]", 0.0
        for i in range(1, len(files)):
            off += durs[i - 1] - xf
            fc.append(f"{v}[{i}:v]xfade=transition=fade:duration={xf}:offset={off:.3f}[v{i}]")
            fc.append(f"{a}[{i}:a]acrossfade=d={xf}[a{i}]")
            v, a = f"[v{i}]", f"[a{i}]"
        cmd += ["-filter_complex", ";".join(fc), "-map", v, "-map", a, "-c:v", "libx264", "-preset", "medium", "-crf", "17",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(joined)]
    if subprocess.run(cmd).returncode:
        raise RuntimeError("assemble failed")
    m = p.get("music")
    if m and m.get("file"):
        dur = clips.probe(joined)["duration"]
        fo = max(0, dur - 2)
        fc = (f"[0:a]volume={m.get('original_volume', 0.4)}[o];[1:a]volume={m.get('volume', 0.8)},afade=t=out:st={fo:.2f}:d=2[m];"
              f"[o][m]amix=inputs=2:duration=first:normalize=0[a]")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-ss", str(m.get("start", 0)), "-i", str(m["file"]),
               "-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
               "-movflags", "+faststart", str(final)]
        if subprocess.run(cmd).returncode:
            raise RuntimeError("music mix failed")
        joined.unlink(missing_ok=True)
    else:
        os.replace(joined, final)
    return final
