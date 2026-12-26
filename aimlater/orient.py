"""Camera orientation from the .insv IMU: gyro integration + gravity correction -> per-frame body->world rotations.

World frame: X right, Y up (true vertical), Z forward. Body frame: X right, Y camera-top, Z front-lens axis.
"""
import math
import numpy as np
from . import insv

# Calibrated for Insta360 X5 (see CALIBRATION_NOTES.md). d_body = M @ d_sensor
DEFAULT_CAL = {
    "M": [[0, 0, 1], [-1, 0, 0], [0, 1, 0]],
    "gyro_dps_per_lsb": 2000.0 / 32768.0,
    "gyro_scale": 1.0,
    "time_offset": 0.0,      # seconds added to frame times
    "up_window": 2.0,        # seconds of accel averaging for the gravity estimate
}


def _integrate(w, dt):
    """w[N,3] rad/s (sensor frame), dt[N] -> quaternions[N,4] sensor->inertial (w,x,y,z)."""
    out = np.empty((len(w), 4))
    q0, q1, q2, q3 = 1.0, 0.0, 0.0, 0.0
    wl = w.tolist()
    dl = dt.tolist()
    sin, cos, sqrt = math.sin, math.cos, math.sqrt
    for i in range(len(wl)):
        x, y, z = wl[i]
        n = sqrt(x * x + y * y + z * z)
        h = n * dl[i] * 0.5
        if n > 1e-12:
            s = sin(h) / n
            a, b, c, d = cos(h), x * s, y * s, z * s
            q0, q1, q2, q3 = (q0 * a - q1 * b - q2 * c - q3 * d, q0 * b + q1 * a + q2 * d - q3 * c,
                              q0 * c - q1 * d + q2 * a + q3 * b, q0 * d + q1 * c - q2 * b + q3 * a)
        out[i] = (q0, q1, q2, q3)
    out /= np.linalg.norm(out, axis=1, keepdims=True)
    return out


def _quat_to_mat(q):
    w, x, y, z = q.T
    return np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w),
                     2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w),
                     2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)


def _align(u, target):
    """Rotation matrices [N,3,3] taking unit vectors u[N,3] onto `target` by the shortest arc."""
    ax = np.cross(u, target)
    s = np.linalg.norm(ax, axis=1)
    c = u @ target
    ax = ax / np.maximum(s, 1e-12)[:, None]
    K = np.zeros((len(u), 3, 3))
    K[:, 0, 1], K[:, 0, 2], K[:, 1, 0] = -ax[:, 2], ax[:, 1], ax[:, 2]
    K[:, 1, 2], K[:, 2, 0], K[:, 2, 1] = -ax[:, 0], -ax[:, 1], ax[:, 0]
    return np.eye(3)[None] + s[:, None, None] * K + (1 - c)[:, None, None] * (K @ K)


def _ortho(R):
    u, _, vt = np.linalg.svd(R)
    return u @ vt


def compute(path, cal=None):
    """Return dict(t[N] seconds (IMU clock), B[N,3,3] body->world 'lock' matrices at ~250 Hz, frame_t0) or None."""
    cal = {**DEFAULT_CAL, **(cal or {})}
    recs = insv.read_trailer(path)
    d = insv.imu(recs)
    ft = insv.frame_times(recs)
    if d is None or ft is None or len(d[0]) < 100:
        return None
    t, acc, gyr = d
    dt = np.diff(t, append=t[-1] + 0.001)
    dt = np.clip(dt, 0, 0.02)
    w = np.radians(gyr * cal["gyro_dps_per_lsb"] * cal["gyro_scale"])
    Rg = _quat_to_mat(_integrate(w, dt))                       # sensor -> drifting inertial
    gi = np.einsum("nij,nj->ni", Rg, acc)
    win = max(3, int(cal["up_window"] / np.median(np.diff(t))))
    cs = np.cumsum(np.vstack([np.zeros((1, 3)), gi]), 0)
    idx = np.arange(len(gi))
    lo, hi = np.clip(idx - win // 2, 0, len(gi)), np.clip(idx + win // 2 + 1, 0, len(gi))
    u = (cs[hi] - cs[lo]) / (hi - lo)[:, None]
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    target = u.mean(0)
    target /= np.linalg.norm(target)
    M = np.array(cal["M"], float)
    C = _align(u, target) @ Rg @ M.T                             # body -> level inertial
    # fixed change of basis into the world frame (Y = up, Z = initial forward)
    up = target
    c0 = C[min(len(C) - 1, 50)]
    fwd = c0[:, 2] - up * (c0[:, 2] @ up)
    if np.linalg.norm(fwd) < 0.3:                                # lens pointing up/down: use camera-top instead
        fwd = -(c0[:, 1] - up * (c0[:, 1] @ up)) * np.sign(c0[:, 2] @ up or 1)
    fwd /= np.linalg.norm(fwd)
    right = np.cross(up, fwd)
    if right @ c0[:, 0] < 0 and abs(right @ c0[:, 0]) > 0.2:
        right = -right
    Q = np.stack([right, up, fwd])
    B = Q[None] @ C
    step = 4
    return {"t": t[::step].copy(), "B": B[::step].astype(np.float32), "frame_t0": float(insv.first_frame_time(recs, ft)) + cal["time_offset"]}


def frame_matrices(ori, fps, n_frames, start_frame=0, heading_smooth=1.5):
    """Per-frame body->world matrices. heading_smooth: seconds of smoothing applied to the camera heading that the
    world frame FOLLOWS (so the view turns with the camera, smoothly). None / 'lock' = world never turns."""
    ft = ori["frame_t0"] + (start_frame + np.arange(n_frames)) / fps
    t, B = ori["t"], ori["B"].astype(np.float64)
    i = np.clip(np.searchsorted(t, ft), 1, len(t) - 1)
    a = np.clip((ft - t[i - 1]) / np.maximum(t[i] - t[i - 1], 1e-9), 0, 1)[:, None, None]
    Bf = _ortho(B[i - 1] * (1 - a) + B[i] * a)
    if heading_smooth in (None, "lock"):
        return Bf
    # heading over the whole clip (so that sub-ranges are consistent), smoothed
    z = B[:, :, 2]
    y = B[:, :, 1]
    use_z = np.hypot(z[:, 0], z[:, 2]) > 0.35
    psi_raw = np.where(use_z, np.arctan2(z[:, 0], z[:, 2]), np.arctan2(-y[:, 0] * np.sign(z[:, 1]), -y[:, 2] * np.sign(z[:, 1])))
    psi = np.unwrap(psi_raw)
    if heading_smooth and heading_smooth > 0:
        sig = heading_smooth / np.median(np.diff(t))
        r = int(sig * 3)
        k = np.exp(-0.5 * (np.arange(-r, r + 1) / sig) ** 2)
        k /= k.sum()
        psi = np.convolve(np.pad(psi, r, mode="edge"), k, mode="valid")
    pf = np.interp(ft, t, psi)
    c, s = np.cos(-pf), np.sin(-pf)
    Ry = np.zeros((n_frames, 3, 3))
    Ry[:, 0, 0], Ry[:, 0, 2], Ry[:, 1, 1], Ry[:, 2, 0], Ry[:, 2, 2] = c, s, 1, -s, c
    return Ry @ Bf
