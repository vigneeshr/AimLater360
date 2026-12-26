"""Decode -> stitch/level/reframe (numpy + OpenCV) -> encode. Sources are opened read-only; outputs go through paths.out()."""
import subprocess, os, json
import numpy as np, cv2
from . import geom, orient, clips, paths, campath

LENS_FOV = 193.0          # equidistant fisheye, degrees across the full frame width (Insta360 X5, fitted)
OVERLAP = 3.0             # degrees of feathered blend at the seam
STAB = 1.5                # seconds of heading smoothing ("follow" stabilisation); the proxy and all shots use this
STEP = 8
DEWARP_MAX = 0.8          # strongest dewarp used by shot "dewarp": "auto" (1 = fully stereographic)


# ---------------------------------------------------------------- orientation cache
import threading
_OFF_LOCK = threading.Lock()


def _offsets():
    f = paths.CACHE / "orient" / "offsets.json"
    return json.loads(f.read_text()) if f.exists() else {}


def orientation(clip, raw=False):
    """raw=True ignores the per-clip IMU time offset measured by calibrate_offset()."""
    f = paths.CACHE / "orient" / (clip["id"] + ".npz")
    if f.exists():
        z = np.load(f)
        ori = {"t": z["t"], "B": z["B"], "frame_t0": float(z["frame_t0"])}
    else:
        ori = orient.compute(clip["path"])
        if ori is None:
            return None
        np.savez(paths.out(f), **ori)
    if not raw:
        ori["frame_t0"] += float(_offsets().get(clip["id"], 0.0))
    return ori


def calibrate_offset(clip_id, t, offs=(-0.08, -0.06, -0.05, -0.04, -0.03, -0.02, 0.0, 0.02), secs=4.0, log=print):
    """Gyro/video sync per clip: render a fixed forward view at each candidate offset, keep the one whose frames move
    least (residual shake). Stored in _cache/orient/offsets.json and applied by orientation()."""
    clip = clips.find(clip_id)
    info = clips.probe(clip["path"])
    fps = info["fps"]
    kind = "lrv" if clip["lrv"] else "insv"
    a = int(max(0.0, min(t, info["duration"] - secs - 0.5)) * fps)
    n = int(secs * fps)
    base = orientation(clip, raw=True)
    if base is None:
        log(f"  {clip['id']}: no gyro data in this file, nothing to sync")
        return 0.0
    rd = Reader(clip, kind, a)
    frames = []
    for k in range(n):
        pl = rd.seek_to(a + k)
        frames.append(None if pl is None else tuple(tuple(x.copy() for x in lens) for lens in pl))   # reader reuses its buffers
    S = rd.S
    rd.close()
    frames = [f for f in frames if f is not None]
    score = {}
    for o in offs:
        ori = dict(base, frame_t0=base["frame_t0"] + o)
        Bs = orient.frame_matrices(ori, fps, len(frames), a, STAB)
        prev, mv = None, []
        for k, planes in enumerate(frames):
            # yaw 0 looks away from the selfie stick, so the frame is scenery (should be still once synced)
            g = flat_frame(planes, S, Bs[k], {"yaw": 0.0, "pitch": 0.0, "roll": 0.0, "fov": 100.0}, 320, 320)[0].astype(np.float32)
            if prev is not None:
                mv.append(cv2.phaseCorrelate(prev, g)[0])
            prev = g
        score[o] = float(np.abs(np.array(mv)).sum(1).mean())     # a fixed view of scenery should not move
    best = min(score, key=score.get)
    f = paths.CACHE / "orient" / "offsets.json"
    with _OFF_LOCK:
        d = _offsets(); d[clip["id"]] = best
        paths.out(f).write_text(json.dumps(d, indent=1))
    log(f"  {clip['id'][-3:]} offset {best:+.2f}  " + " ".join(f"{k:+.2f}:{v:.2f}" for k, v in score.items()))
    return best


def body_matrices(clip, src_fps, first, count, smooth=None):
    """smooth: seconds of heading smoothing (default STAB); larger = calmer view when the camera swings."""
    ori = orientation(clip)
    if ori is None:
        return np.repeat(np.eye(3)[None], count, 0)
    return orient.frame_matrices(ori, src_fps, count, first, STAB if smooth is None else smooth)


# ---------------------------------------------------------------- decoding
class Reader:
    """Sequential reader of dual-fisheye frames as YUV420 planes. kind: 'insv' (full quality) or 'lrv' (proxy)."""

    def __init__(self, clip, kind, start_frame=0, half=False, quiet=True):
        self.kind = kind
        src = clip["path"] if kind == "insv" else clip["lrv"]
        info = clips.probe(src)
        self.fps = info["fps"]
        cmd = ["ffmpeg", "-v", "error", "-nostdin"]
        if start_frame > 0:
            cmd += ["-ss", f"{(start_frame - 0.5) / self.fps:.6f}"]
        cmd += ["-i", str(src)]
        if kind == "insv":
            s = info["height"] // 2 if half else info["height"]
            sc = f",scale={2 * s}:{s}" if half else ""
            cmd += ["-filter_complex", f"[0:v:0][0:v:1]hstack=inputs=2{sc}[v]", "-map", "[v]"]
        else:
            s = info["height"]
            cmd += ["-map", "0:v:0"]
        cmd += ["-f", "rawvideo", "-pix_fmt", "yuv420p", "-"]
        self.S = s
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, bufsize=0, stderr=subprocess.DEVNULL if quiet else None)
        self.nbytes = 2 * s * s * 3 // 2
        self.buf = bytearray(self.nbytes)
        self.index = start_frame - 1
        self.planes = None

    def next(self):
        mv, got = memoryview(self.buf), 0
        while got < self.nbytes:
            n = self.proc.stdout.readinto(mv[got:])
            if not n:
                return None
            got += n
        s = self.S
        a = np.frombuffer(self.buf, np.uint8)
        y = a[:2 * s * s].reshape(s, 2 * s)
        u = a[2 * s * s:2 * s * s + s * s // 2].reshape(s // 2, s)
        v = a[2 * s * s + s * s // 2:].reshape(s // 2, s)
        h = s // 2
        if self.kind == "insv":       # [front | back]
            self.planes = ((y[:, :s], u[:, :h], v[:, :h]), (y[:, s:], u[:, h:], v[:, h:]))
        else:                         # LRV is stored [back | front]
            self.planes = ((y[:, s:], u[:, h:], v[:, h:]), (y[:, :s], u[:, :h], v[:, :h]))
        self.index += 1
        return self.planes

    def seek_to(self, idx):
        """Advance to frame idx (>= current). Returns planes or the last available frame at EOF."""
        while self.index < idx:
            if self.next() is None:
                break
        return self.planes

    def close(self):
        try:
            self.proc.stdout.close()
            self.proc.kill()
        except Exception:
            pass


# ---------------------------------------------------------------- stitching
def grid(w, h, step=STEP):
    """Coarse sample coordinates (padded by one cell) for an output of w x h."""
    xs = (np.arange(-1, w // step + 1) + 0.5) * step
    ys = (np.arange(-1, h // step + 1) + 0.5) * step
    return xs, ys


def stitch(planes, dirs_body, S, w, h, step=STEP, cubic=False):
    """planes: ((Yf,Uf,Vf),(Yb,Ub,Vb)); dirs_body: coarse padded grid of body-frame rays. Returns Y,U,V (uint8)."""
    xf, yf, th = geom.fisheye_xy(dirs_body, {"fov": LENS_FOV}, S)
    xb, yb, _ = geom.fisheye_xy(dirs_body, {"fov": LENS_FOV, "back": True}, S)
    wt = geom.blend_weight(th, OVERLAP)
    gh, gw = wt.shape

    def up(m, div):
        st = step // div
        r = cv2.resize(m, (gw * st, gh * st), interpolation=cv2.INTER_LINEAR)
        return r[st:st + h // div, st:st + w // div]

    out = []
    for pi, div in ((0, 1), (1, 2), (2, 2)):
        sc = 1.0 / div
        off = -0.5
        wfull = up(wt, div)
        interp = cv2.INTER_CUBIC if (cubic and div == 1) else cv2.INTER_LINEAR
        bv = 0 if pi == 0 else 128
        res = None
        if wfull.max() > 0:
            res = cv2.remap(planes[0][pi], up(xf, div) * sc + off, up(yf, div) * sc + off, interp,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=bv)
        if wfull.min() < 1:
            b = cv2.remap(planes[1][pi], up(xb, div) * sc + off, up(yb, div) * sc + off, interp,
                          borderMode=cv2.BORDER_CONSTANT, borderValue=bv)
            res = b if res is None else cv2.blendLinear(res, b, wfull, 1 - wfull)
        out.append(res)
    return out


def flat_frame(planes, S, B, cam, w, h, cubic=False):
    """One reframed frame. B: body->world; cam: dict(yaw,pitch,roll,fov[,dewarp,sx,sy]).
    dewarp: 0 rectilinear .. 1 stereographic (see geom.flat_dirs). sx/sy: shake correction in degrees, applied in the
    view's own axes (turn right / tilt up), so it works the same at any pitch."""
    xs, ys = grid(w, h)
    V = geom.view_matrix(cam["yaw"], cam["pitch"], cam.get("roll", 0.0) + cam.get("sr", 0.0))
    sx, sy = cam.get("sx", 0.0), cam.get("sy", 0.0)
    if sx or sy:
        V = V @ geom.rot_y(np.radians(sx)) @ geom.rot_x(np.radians(-sy))
    d = geom.flat_dirs(w, h, cam["fov"], xs, ys, cam.get("dewarp", 0.0)) @ V.T @ B
    return stitch(planes, d, S, w, h, cubic=cubic)


def equirect_frame(planes, S, B, w, h):
    xs, ys = grid(w, h)
    return stitch(planes, geom.equirect_dirs(w, h, xs, ys) @ B, S, w, h)


def yuv_to_bgr(yuv):
    y, u, v = yuv
    h, w = y.shape
    i420 = np.concatenate([y.reshape(-1), u.reshape(-1), v.reshape(-1)]).reshape(h * 3 // 2, w)
    return cv2.cvtColor(i420, cv2.COLOR_YUV2BGR_I420)


# ---------------------------------------------------------------- encoding
def _encoder(out_path, w, h, fps, audio_args, crf, preset, gop=None):
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{w}x{h}", "-r", f"{fps:.6f}",
           "-i", "-"] + audio_args + ["-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p",
                                      "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", "-shortest"]
    if gop:
        cmd += ["-g", str(gop)]
    return subprocess.Popen(cmd + [str(out_path)], stdin=subprocess.PIPE)


def _write(enc, yuv):
    for p in yuv:
        enc.stdin.write(np.ascontiguousarray(p).tobytes())


def _finish(enc, tmp, final):
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError("ffmpeg encode failed")
    os.replace(tmp, final)


def _audio_args(src, t_in, dur, speed=1.0, mute=False):
    has = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=index", "-of", "csv=p=0",
                          str(src)], capture_output=True, text=True).stdout.strip()
    if mute or not has or not (0.5 <= speed <= 2.0):
        return ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-map", "0:v", "-map", "1:a"]
    a = ["-ss", f"{t_in:.4f}", "-t", f"{dur:.4f}", "-i", str(src)]
    if abs(speed - 1) > 1e-3:
        return a + ["-filter_complex", f"[1:a]atempo={speed:.4f}[a]", "-map", "0:v", "-map", "[a]"]
    return a + ["-map", "0:v", "-map", "1:a:0"]


# ---------------------------------------------------------------- public renders
def make_proxy(clip_id, w=1440, force=False, log=print, window=None):
    """Levelled + heading-smoothed equirectangular H.264 proxy for the review UI / tracking / analysis.
    window=(t0,t1): only that part is really rendered (fast, for long clips); the rest of the timeline is black padding so
    clip times stay valid. A window proxy is rebuilt when a later call asks for a window it does not cover."""
    clip = clips.find(clip_id)
    final = paths.CACHE / "proxy" / (clip["id"] + ".mp4")
    side = final.with_suffix(".window.json")
    if final.exists() and not force:
        if not side.exists():
            return final
        have = json.loads(side.read_text())
        if window is None or (have[0] <= window[0] and have[1] >= window[1]):
            return final
        force = True
    if side.exists():
        paths.out(side).unlink()
    if window and clip["kind"] == "360":
        info = clips.probe(clip["path"])
        a, b = max(0.0, window[0]), min(info["duration"], window[1])
        kind = "lrv" if clip["lrv"] else "insv"
        fps = info["fps"]
        start, n = int(a * fps), max(1, int((b - a) * fps))
        rd = Reader(clip, kind, start, half=True)
        Bs = body_matrices(clip, rd.fps, start, n)
        h = w // 2
        seg = paths.out(final.with_suffix(".seg.mp4"))
        enc = _encoder(seg, w, h, rd.fps, _audio_args(clip["path"], start / fps, n / fps), 24, "veryfast", gop=15)
        i = 0
        while i < n and rd.next() is not None:
            _write(enc, equirect_frame(rd.planes, rd.S, Bs[i], w, h))
            i += 1
        rd.close()
        enc.stdin.close()
        if enc.wait() != 0:
            raise RuntimeError("ffmpeg encode failed")
        pad = start / fps
        tmp = paths.out(final.with_suffix(".tmp.mp4"))
        vf = f"tpad=start_duration={pad:.3f}:color=black" if pad > 0 else "null"
        af = f"adelay={int(pad * 1000)}|{int(pad * 1000)}" if pad > 0 else "anull"
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(seg), "-vf", vf, "-af", af, "-c:v", "libx264", "-preset", "ultrafast",
                            "-crf", "28", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(tmp)])
        if r.returncode:
            raise RuntimeError("proxy padding failed")
        os.replace(tmp, final)
        seg.unlink(missing_ok=True)
        paths.out(side).write_text(json.dumps([a, b]))
        return final
    tmp = paths.out(final.with_suffix(".tmp.mp4"))
    if clip["kind"] != "360":            # flat footage: plain small transcode so the browser can play it
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(clip["path"]), "-vf", "scale=-2:720", "-c:v", "libx264",
                            "-preset", "veryfast", "-crf", "24", "-g", "15", "-c:a", "aac", "-movflags", "+faststart", str(tmp)])
        if r.returncode:
            raise RuntimeError("proxy transcode failed")
        os.replace(tmp, final)
        return final
    kind = "lrv" if clip["lrv"] else "insv"
    rd = Reader(clip, kind, 0, half=True)
    info = clips.probe(clip["path"])
    n = info["frames"]
    Bs = body_matrices(clip, rd.fps, 0, n)
    h = w // 2
    enc = _encoder(tmp, w, h, rd.fps, _audio_args(clip["path"], 0, info["duration"]), 24, "veryfast", gop=15)
    i = 0
    while i < n and rd.next() is not None:
        _write(enc, equirect_frame(rd.planes, rd.S, Bs[i], w, h))
        i += 1
        if i % 300 == 0:
            log(f"  proxy {clip['id']}: {i}/{n} frames")
    rd.close()
    _finish(enc, tmp, final)
    return final


def dewarp_amount(setting, fov):
    """Per-frame dewarp (0 rectilinear .. 1 stereographic) from a shot's "dewarp" setting:
    a number = constant; "auto" = none up to fov 90, rising to DEWARP_MAX at fov 125 and wider."""
    fov = np.asarray(fov, float)
    if setting in (None, False, 0):
        return np.zeros_like(fov)
    if setting == "auto":
        return DEWARP_MAX * np.clip((fov - 90.0) / 35.0, 0, 1)
    return np.full_like(fov, float(setting))


def view_extras(shot, t_src, fov):
    """dewarp + shake correction (shot["shake_fix"] = {t, x, y} in source seconds / degrees) per output frame."""
    out = {"dewarp": dewarp_amount(shot.get("dewarp"), fov)}
    fix = shot.get("shake_fix")
    if fix:
        out["sx"] = np.interp(t_src, fix["t"], fix["x"])
        out["sy"] = np.interp(t_src, fix["t"], fix["y"])
        if "r" in fix:
            out["sr"] = np.interp(t_src, fix["t"], fix["r"])
    return out


def render_shot(shot, out_path, w=1920, h=1080, fps=30.0, draft=False, log=print):
    """shot: dict(clip, in, out, keyframes[, speed, mute, fit]). Writes an mp4 with audio at exactly w x h @ fps."""
    clip = clips.find(shot["clip"])
    final = paths.out(out_path)
    tmp = final.with_suffix(".tmp.mp4")
    t_in, t_out = float(shot["in"]), float(shot["out"])
    speed = float(shot.get("speed", 1.0))
    if clip["kind"] != "360":
        return _render_flat(clip, shot, tmp, final, w, h, fps)
    kind = "lrv" if (draft and clip["lrv"]) else "insv"
    info = clips.probe(clip["path"])
    sfps = info["fps"]
    n_out = max(1, int(round((t_out - t_in) / speed * fps)))
    t_src = t_in + np.arange(n_out) * speed / fps
    fi = np.clip(np.round(t_src * sfps).astype(int), 0, info["frames"] - 1)
    first = int(fi.min())
    Bs = body_matrices(clip, sfps, first, int(fi.max()) - first + 1, shot.get("stab"))
    cam = campath.sample(shot.get("keyframes") or [], t_src)
    cam.update(view_extras(shot, t_src, cam["fov"]))
    rd = Reader(clip, kind, first, half=draft and kind == "insv")
    enc = _encoder(tmp, w, h, fps, _audio_args(clip["path"], t_in, t_out - t_in, speed, shot.get("mute", False)),
                   23 if draft else 17, "veryfast" if draft else "medium")
    for k in range(n_out):
        planes = rd.seek_to(int(fi[k]))
        if planes is None:
            break
        c = {name: float(cam[name][k]) for name in cam}
        _write(enc, flat_frame(planes, rd.S, Bs[int(fi[k]) - first], c, w, h, cubic=not draft))
        if (k + 1) % 150 == 0:
            log(f"  shot {shot.get('id', '')}: {k + 1}/{n_out} frames")
    rd.close()
    _finish(enc, tmp, final)
    return final


def _render_flat(clip, shot, tmp, final, w, h, fps):
    t_in, t_out, speed = float(shot["in"]), float(shot["out"]), float(shot.get("speed", 1.0))
    pre = ""
    if shot.get("rotate") in (90, -90, 180):                       # footage filmed sideways / upside down
        pre = {90: "transpose=1,", -90: "transpose=2,", 180: "hflip,vflip,"}[shot["rotate"]]
    if clip["kind"] == "pro_fisheye":                               # single-lens fisheye: de-warp to a flat vertical view
        k = (shot.get("keyframes") or [{}])[0]
        pre += (f"v360=input=fisheye:ih_fov=190:iv_fov=190:output=flat:h_fov={k.get('fov', 100) * w / h:.1f}:v_fov={k.get('fov', 100)}"
                f":yaw={k.get('yaw', 0)}:pitch={k.get('pitch', 0)}:w={w}:h={h},")
    if pre:
        shot = dict(shot, fit="cover")
    vf = (f"[0:v]{pre}setpts=PTS/{speed},fps={fps},split[a][b];[a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
          f"boxblur=20:5[bg];[b]scale={w}:{h}:force_original_aspect_ratio=decrease[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,format=yuv420p[v]")
    if shot.get("fit") == "cover":
        vf = f"[0:v]{pre}setpts=PTS/{speed},fps={fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},format=yuv420p[v]"
    mute = shot.get("mute", False) or not (0.5 <= speed <= 2.0)
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{t_in:.4f}", "-t", f"{t_out - t_in:.4f}", "-i", str(clip["path"])]
    if mute:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-filter_complex", vf, "-map", "[v]", "-map", "1:a", "-shortest"]
    else:
        cmd += ["-filter_complex", vf + f";[0:a]atempo={speed}[a]", "-map", "[v]", "-map", "[a]"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "17", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", str(tmp)]
    if subprocess.run(cmd).returncode:
        raise RuntimeError("flat shot render failed")
    os.replace(tmp, final)
    return final


def still(clip_id, t, cam=None, w=1280, h=720, source="lrv", smooth=None):
    """Single frame as BGR: reframed view (cam given) or levelled equirect (cam None). For previews and analysis."""
    clip = clips.find(clip_id)
    kind = "lrv" if (source == "lrv" and clip["lrv"]) else "insv"
    fps = clips.probe(clip["path"])["fps"]
    idx = max(0, int(round(t * fps)))
    # the LRV can run at a different rate than the .insv (e.g. 120 fps slow-motion clips have a 30 fps LRV)
    src_fps = rd_fps = clips.probe(clip["lrv"])["fps"] if kind == "lrv" else fps
    rd = Reader(clip, kind, max(0, int(round(t * src_fps))), quiet=True)
    planes = rd.next()
    rd.close()
    if planes is None:
        return None
    B = body_matrices(clip, fps, idx, 1, smooth)[0]
    yuv = flat_frame(planes, rd.S, B, {**campath.DEFAULT, **cam}, w, h) if cam else equirect_frame(planes, rd.S, B, w, h)
    return yuv_to_bgr(yuv)
