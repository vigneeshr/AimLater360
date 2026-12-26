"""Ready-made camera moves and drawn camera paths, stored as ordinary keyframes."""
import hashlib, json
import numpy as np
from . import campath


def _ease(x):
    return np.where(x < 0.5, 4 * x**3, 1 - (-2 * x + 2) ** 3 / 2)


def _keys(t, c):
    return [{"t": round(float(a), 2), "yaw": round(float(y), 2), "pitch": round(float(p), 2), "roll": round(float(r), 2),
             "fov": round(float(f), 1)} for a, y, p, r, f in zip(t, c["yaw"], c["pitch"], c["roll"], c["fov"])]


def _hash(keys):
    return hashlib.md5(json.dumps(keys, sort_keys=True).encode()).hexdigest()


def base_path(shot):
    """The camera path underneath a drawn path or spin (usually "follow the subject"). If the keyframes were changed
    since (aimed or tracked again), those new keyframes are the base."""
    if shot.get("path_base") and shot.get("path_hash") == _hash(shot["keyframes"]):
        return shot["path_base"]
    return shot["keyframes"]


def _store(shot, base, keys):
    shot["path_base"], shot["keyframes"] = base, keys
    shot["path_hash"] = _hash(keys)
    shot.pop("shake_fix", None)               # measured for the old path


def spin(shot, start, dur=5.0, turn=360.0, tilt=0.0, fov=None):
    """Follow -> spin -> follow: turn the view by `turn` degrees on top of the shot's own path."""
    base = base_path(shot)
    t = np.arange(shot["in"], shot["out"] + 1e-6, 0.1)
    c = campath.sample(base, t)
    u = np.clip((t - start) / dur, 0, 1)
    bump = np.sin(np.pi * u) ** 2
    c["yaw"] = c["yaw"] + turn * _ease(u)
    c["pitch"] = np.clip(c["pitch"] + tilt * bump, -89, 89)
    if fov:
        c["fov"] = c["fov"] + (fov - c["fov"]) * bump
    _store(shot, base, _keys(t, c))


def apply_samples(shot, samples):
    """Store a path drawn in the camera-path page ([{t, yaw, pitch, fov}, ...])."""
    keys = [{"t": round(float(s["t"]), 2), "yaw": round(float(s["yaw"]), 2), "pitch": round(float(s["pitch"]), 2), "roll": 0.0,
             "fov": round(float(s["fov"]), 1)} for s in samples]
    if len(keys) < 2 or not all(np.isfinite(v) for k in keys for v in k.values()):
        raise ValueError("camera path is empty or damaged")
    _store(shot, base_path(shot), keys)


def path_data(project, shot):
    """What the camera-path page needs to draw one shot."""
    t = np.arange(shot["in"], shot["out"] + 0.05, 0.1)
    c = campath.sample(base_path(shot), t)
    o = project["output"]
    drawn = base_path(shot) is not shot["keyframes"]
    now = campath.sample(shot["keyframes"], t)
    return {"slug": project["slug"], "shot": shot["id"], "clip": shot["clip"], "label": f"{project['slug']}_{shot['id']}",
            "in": shot["in"], "out": shot["out"], "fov": round(float(c["fov"][0]), 1), "aspect": o["width"] / o["height"],
            "video": f"/media/proxy/{shot['clip']}.mp4",
            "follow": [{"t": round(float(a), 2), "yaw": round(float(y), 2), "pitch": round(float(p), 2)}
                       for a, y, p in zip(t, c["yaw"], c["pitch"])],
            "current": [[round(float(v), 2) for v in r] for r in zip(now["yaw"], now["pitch"], now["fov"])] if drawn else None}
