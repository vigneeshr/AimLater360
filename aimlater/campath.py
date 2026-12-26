"""Virtual-camera path: keyframes [{t, yaw, pitch, roll, fov}] -> smooth per-frame values.
Cubic Hermite (Catmull-Rom tangents, zero at the ends = ease in/out). The review UI implements the same maths."""
import numpy as np

DEFAULT = {"yaw": 0.0, "pitch": 0.0, "roll": 0.0, "fov": 95.0}


def normalise(keys):
    keys = sorted(({**DEFAULT, **k} for k in keys), key=lambda k: k["t"]) or [dict(DEFAULT, t=0.0)]
    for a, b in zip(keys, keys[1:]):                      # unwrap yaw so we always take the short way round
        while b["yaw"] - a["yaw"] > 180:
            b["yaw"] -= 360
        while b["yaw"] - a["yaw"] < -180:
            b["yaw"] += 360
    return keys


def sample(keys, times):
    keys = normalise(keys)
    t = np.array([k["t"] for k in keys], float)
    times = np.asarray(times, float)
    out = {}
    for name in ("yaw", "pitch", "roll", "fov"):
        v = np.array([k[name] for k in keys], float)
        if len(v) == 1:
            out[name] = np.full(len(times), v[0])
            continue
        m = np.zeros(len(v))
        m[1:-1] = (v[2:] - v[:-2]) / np.maximum(t[2:] - t[:-2], 1e-6)
        i = np.clip(np.searchsorted(t, times, side="right") - 1, 0, len(t) - 2)
        h = np.maximum(t[i + 1] - t[i], 1e-6)
        s = np.clip((times - t[i]) / h, 0, 1)
        out[name] = ((2 * s**3 - 3 * s**2 + 1) * v[i] + (s**3 - 2 * s**2 + s) * h * m[i]
                     + (-2 * s**3 + 3 * s**2) * v[i + 1] + (s**3 - s**2) * h * m[i + 1])
    out["fov"] = np.clip(out["fov"], 20, 150)
    out["pitch"] = np.clip(out["pitch"], -89.9, 89.9)
    return out
