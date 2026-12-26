"""Subject tracking on the levelled equirect proxy: follow a clicked point and return virtual-camera keyframes."""
import subprocess
import numpy as np, cv2
from . import geom, paths


def _patch_maps(yaw, pitch, fov, n, W, H):
    V = geom.view_matrix(yaw, pitch)
    d = geom.flat_dirs(n, n, fov) @ V.T
    lon = np.arctan2(d[..., 0], d[..., 2])
    lat = np.arcsin(np.clip(d[..., 1], -1, 1))
    return ((lon / (2 * np.pi) + 0.5) * W - 0.5).astype(np.float32), ((0.5 - lat / np.pi) * H - 0.5).astype(np.float32)


def track(clip_id, t0, t1, yaw, pitch, size_deg=14.0, rate=10.0, log=print):
    """Track the subject at (yaw, pitch) from t0 to t1 (seconds). Returns dict(keys=[{t,yaw,pitch}], lost_at=None|t)."""
    proxy = paths.CACHE / "proxy" / (clip_id + ".mp4")
    if not proxy.exists():
        raise FileNotFoundError("proxy missing - run: python aim.py proxy " + clip_id)
    W, H = 1440, 720
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t0:.3f}", "-t", f"{max(0.1, t1 - t0):.3f}", "-i", str(proxy),
           "-vf", f"fps={rate},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = 192                                     # search patch (pixels), covering 3x the subject size
    fov = min(120.0, size_deg * 3)
    tn = n // 3
    c0 = (n - tn) // 2
    tmpl, keys, lost_at, bad, k = None, [], None, 0, 0
    while True:
        raw = proc.stdout.read(W * H)
        if len(raw) < W * H:
            break
        frame = np.frombuffer(raw, np.uint8).reshape(H, W)
        t = t0 + k / rate
        k += 1
        mx, my = _patch_maps(yaw, pitch, fov, n, W, H)
        patch = cv2.remap(frame, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        if tmpl is None:
            tmpl = patch[c0:c0 + tn, c0:c0 + tn].astype(np.float32)
            keys.append({"t": round(t, 3), "yaw": yaw, "pitch": pitch, "score": 1.0})
            continue
        res = cv2.matchTemplate(patch.astype(np.float32), tmpl, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score < 0.35:
            bad += 1
            if bad >= int(rate * 1.0):
                lost_at = round(t, 2)
                break
            keys.append({"t": round(t, 3), "yaw": yaw, "pitch": pitch, "score": float(score)})
            continue
        bad = 0
        px, py = loc[0] + tn / 2, loc[1] + tn / 2                      # subject centre in the patch
        f = (n / 2) / np.tan(np.radians(fov) / 2)
        d = np.array([(px - n / 2) / f, -(py - n / 2) / f, 1.0])
        yaw, pitch = geom.yp_from_dir(geom.view_matrix(yaw, pitch) @ d)
        if score > 0.6:                                                # slow template refresh from the re-centred view
            mx, my = _patch_maps(yaw, pitch, fov, n, W, H)
            p2 = cv2.remap(frame, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
            tmpl = (0.92 * tmpl + 0.08 * p2[c0:c0 + tn, c0:c0 + tn]).astype(np.float32)
        keys.append({"t": round(t, 3), "yaw": yaw, "pitch": pitch, "score": float(score)})
    proc.kill()
    if lost_at is not None:                                            # drop the stale tail recorded while lost
        keys = [q for q in keys if q["t"] < lost_at - 1.0] or keys[:1]
    if len(keys) > 2:                                                  # smooth + thin out to ~3 keys per second
        yw = np.degrees(np.unwrap(np.radians([q["yaw"] for q in keys])))
        pt = np.array([q["pitch"] for q in keys])
        r = max(1, int(rate * 0.4))
        ker = np.ones(2 * r + 1) / (2 * r + 1)
        yw = np.convolve(np.pad(yw, r, mode="edge"), ker, "valid")
        pt = np.convolve(np.pad(pt, r, mode="edge"), ker, "valid")
        stepk = max(1, int(rate / 3))
        idx = sorted(set(list(range(0, len(keys), stepk)) + [len(keys) - 1]))
        keys = [{"t": keys[i]["t"], "yaw": round(float(yw[i]), 2), "pitch": round(float(pt[i]), 2),
                 "score": round(keys[i]["score"], 2)} for i in idx]
    return {"keys": keys, "lost_at": lost_at}
