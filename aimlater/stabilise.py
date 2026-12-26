"""Optical stabilisation for a reframed 360 shot.

The gyro already levels the horizon, but walking still leaves a small jiggle: side-to-side and up-down bounce plus a
slight rocking (roll), from body sway, gyro/frame timing and parallax. Because the source is a full sphere it can be
removed without cropping: render a draft pass of the shot, track features from frame to frame (robustly: RANSAC per
frame, outlier frames replaced by their neighbours' median, the near ground and leaves sweeping past are ignored),
take out the motion the planned camera move explains, keep only the fast part (the jiggle) and turn the virtual camera
against it. Passes repeat on the corrected result; the steadiest one is kept.

Stored as shot["shake_fix"] = {t: source seconds, x: turn right, y: tilt up, r: roll, all degrees}."""
import subprocess
import numpy as np, cv2
from scipy.ndimage import gaussian_filter1d, median_filter
from . import render, campath, paths

AW, AH = 360, 640          # analysis size (portrait); landscape shots are measured at 640 x 360
BAND = (0.08, 0.72)        # rows used for tracking (fraction of height): scenery + subject, not the ground at the feet


def _f_px(w, h, fov, dewarp):
    half = np.radians(np.asarray(fov, float)) / 2
    d = np.asarray(dewarp, float)
    return (max(w, h) / 2) / ((d + 1) * np.sin(half) / (d + np.cos(half)))     # px per radian at the centre


def measure(video, fov, dewarp, w, h, band=BAND):
    """Per-frame picture motion at the centre: x right (deg), y down (deg), rotation clockwise (deg)."""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={w}:{h}", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    mask = None
    prev, mv = None, [(0.0, 0.0, 0.0)]
    c = np.array([w / 2, h / 2])
    while True:
        b = p.stdout.read(w * h)
        if len(b) < w * h:
            break
        g = np.frombuffer(b, np.uint8).reshape(h, w)
        if mask is None:
            mask = np.zeros_like(g); mask[int(band[0] * h):int(band[1] * h)] = 255
        if prev is not None:
            r = (np.nan,) * 3
            pts = cv2.goodFeaturesToTrack(prev, 300, 0.01, 8, mask=mask)
            if pts is not None and len(pts) > 12:
                nx, st, _ = cv2.calcOpticalFlowPyrLK(prev, g, pts, None, winSize=(21, 21), maxLevel=3)
                ok = st[:, 0] == 1
                if ok.sum() > 12:
                    M, inl = cv2.estimateAffinePartial2D(pts[ok], nx[ok], method=cv2.RANSAC, ransacReprojThreshold=0.6)
                    if M is not None and inl.sum() > 10:
                        mc = M[:, :2] @ c + M[:, 2] - c
                        r = (mc[0], mc[1], np.degrees(np.arctan2(M[1, 0], M[0, 0])))
            mv.append(r)
        prev = g
    p.wait()
    mv = np.array(mv, float)
    for k in range(3):                                   # frames that could not be measured: interpolate
        bad = np.isnan(mv[:, k])
        if bad.all():
            mv[:, k] = 0
        elif bad.any():
            mv[bad, k] = np.interp(np.flatnonzero(bad), np.flatnonzero(~bad), mv[~bad, k])
    med = median_filter(mv, size=(5, 1), mode="nearest")       # single-frame spikes (leaves, people crossing)
    bad = np.abs(mv - med) > np.array([2.5, 2.5, 0.4])
    mv[bad] = med[bad]
    n = min(len(mv), len(fov))
    f = _f_px(w, h, fov[:n], dewarp[:n])
    return np.c_[np.degrees(mv[:n, :2] / f[:, None]), mv[:n, 2]]


def stabilise(shot, out_w=1080, out_h=1920, fps=30.0, passes=3, sigma=1.0, limit=5.0, log=print):
    """Compute shot["shake_fix"]. sigma: seconds; motion slower than this is kept as intended camera movement."""
    t_in, t_out, speed = float(shot["in"]), float(shot["out"]), float(shot.get("speed", 1.0))
    n = max(1, int(round((t_out - t_in) / speed * fps)))
    t_src = t_in + np.arange(n) * speed / fps
    cam = campath.sample(shot.get("keyframes") or [], t_src)
    dew = render.dewarp_amount(shot.get("dewarp"), cam["fov"])
    w, h = (AW, AH) if out_h >= out_w else (AH, AW)
    tmp = paths.CACHE / "stab" / f"{shot.get('id', 'shot')}_{shot['clip'][-3:]}.mp4"
    sg = sigma * fps / speed
    # while the planned view swings fast, shake is invisible and hard to measure -> fade the correction out
    turn = np.hypot(np.gradient(cam["yaw"]) * np.cos(np.radians(cam["pitch"])), np.gradient(cam["pitch"])) * fps / speed
    wgt = gaussian_filter1d(np.clip(1.5 - turn / 30.0, 0, 1), 0.3 * fps, mode="nearest")
    # picture motion the planned camera move itself causes (x = -turn right, y = +tilt up, rot = -roll), per frame
    yaw_u = np.degrees(np.unwrap(np.radians(cam["yaw"])))
    plan = np.stack([-np.gradient(yaw_u) * np.cos(np.radians(cam["pitch"])), np.gradient(cam["pitch"]),
                     -np.gradient(cam["roll"])], 1)
    fix = np.zeros((n, 3))
    best = (np.inf, fix.copy())
    for k in range(passes + 1):
        s = dict(shot, shake_fix={"t": t_src.tolist(), "x": fix[:, 0].tolist(), "y": fix[:, 1].tolist(),
                                  "r": fix[:, 2].tolist()})
        render.render_shot(s, tmp, w, h, fps, draft=True, log=lambda *a: None)
        mv = measure(tmp, cam["fov"], dew, w, h)
        m = len(mv)
        pos = np.cumsum(mv - plan[:m], 0)                              # only what the plan does not explain
        jig = pos - gaussian_filter1d(pos, sg, axis=0, mode="nearest")
        rms = np.sqrt((np.diff(jig, axis=0) ** 2 * wgt[1:m, None]).mean(0))
        score = rms[0] + rms[1] + rms[2] * 0.5
        log(f"  pass {k}: shake {rms[0]:.3f} / {rms[1]:.3f} / roll {rms[2]:.3f} deg per frame")
        if score < best[0]:
            best = (score, fix.copy())
        if k == passes:
            break
        g = 1.0 if k == 0 else 0.6
        # picture moved right -> turn right; moved down -> tilt down; turned clockwise -> roll clockwise
        fix[:m] = np.clip(fix[:m] + g * wgt[:m, None] * jig * np.array([1, -1, 1]), -limit, limit)
    fix = gaussian_filter1d(best[1], 0.7, axis=0, mode="nearest")      # no frame-to-frame grain in the fix itself
    shot["shake_fix"] = {"t": [round(float(v), 4) for v in t_src], "x": [round(float(v), 3) for v in fix[:, 0]],
                         "y": [round(float(v), 3) for v in fix[:, 1]], "r": [round(float(v), 3) for v in fix[:, 2]],
                         "sigma": sigma}
    return shot
