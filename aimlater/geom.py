"""Projection maths. World/body frame: X right, Y up, Z forward. yaw + = right, pitch + = up, roll + = clockwise."""
import numpy as np


def rot_y(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_x(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_z(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def view_matrix(yaw, pitch, roll=0.0):
    """Camera-to-world rotation for a virtual camera (degrees)."""
    y, p, r = np.radians([yaw, pitch, roll])
    return rot_y(y) @ rot_x(-p) @ rot_z(-r)


def dir_from_yp(yaw, pitch):
    y, p = np.radians(yaw), np.radians(pitch)
    return np.array([np.sin(y) * np.cos(p), np.sin(p), np.cos(y) * np.cos(p)])


def yp_from_dir(d):
    d = np.asarray(d, float)
    d = d / np.linalg.norm(d)
    return float(np.degrees(np.arctan2(d[0], d[2]))), float(np.degrees(np.arcsin(np.clip(d[1], -1, 1))))


def equirect_dirs(w, h, xs=None, ys=None):
    u = (np.arange(w) + 0.5 if xs is None else xs) / w
    v = (np.arange(h) + 0.5 if ys is None else ys) / h
    w, h = len(u), len(v)
    yaw = (u - 0.5) * 2 * np.pi
    pit = (0.5 - v) * np.pi
    cy, sy = np.cos(yaw)[None, :], np.sin(yaw)[None, :]
    cp, sp = np.cos(pit)[:, None], np.sin(pit)[:, None]
    return np.stack([sy * cp, np.broadcast_to(sp, (h, w)), cy * cp], -1)


def flat_dirs(w, h, fov_deg, xs=None, ys=None, dewarp=0.0):
    """Unit camera-space rays of a view. fov = field of view across the LONGER side of the frame.
    dewarp: 0 = rectilinear (straight lines stay straight, but wide views stretch badly towards the edges);
    1 = stereographic (shapes keep their proportions right to the edge, lines bow slightly). In between = the
    general perspective projection seen from a point `dewarp` behind the sphere centre.
    xs / ys: optional pixel coordinates to sample (defaults to every pixel centre)."""
    d0 = float(dewarp)
    half = np.radians(fov_deg) / 2
    f = (max(w, h) / 2) / ((d0 + 1) * np.sin(half) / (d0 + np.cos(half)))
    xs = np.arange(w) + 0.5 if xs is None else xs
    ys = np.arange(h) + 0.5 if ys is None else ys
    x = (xs - w / 2) / f
    y = -(ys - h / 2) / f
    w, h = len(xs), len(ys)
    X, Y = np.broadcast_to(x[None, :], (h, w)), np.broadcast_to(y[:, None], (h, w))
    if d0 <= 0:
        d = np.stack([X, Y, np.ones((h, w))], -1)
        return d / np.linalg.norm(d, axis=-1, keepdims=True)
    # ray from (0,0,-d0) through the image-plane point (X, Y, 1), intersected with the unit sphere
    A = X * X + Y * Y + (1 + d0) ** 2
    t = (d0 * (1 + d0) + np.sqrt(np.maximum(d0 * d0 * (1 + d0) ** 2 - A * (d0 * d0 - 1), 0))) / A
    d = np.stack([t * X, t * Y, t * (1 + d0) - d0], -1)
    return d / np.linalg.norm(d, axis=-1, keepdims=True)


def fisheye_xy(d, lens, size):
    """Map body-frame directions (...,3) to pixel coords in one square fisheye image of `size` px.
    lens: dict(back=bool, fov=deg across full image width, roll=deg, cx, cy offsets in fraction of size,
               flip=bool). Returns x, y (float32) and theta (rad from the lens axis)."""
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    if lens.get("back"):
        x, z = -x, -z
    if lens.get("flip"):
        x = -x
    theta = np.arccos(np.clip(z, -1, 1))
    phi = np.arctan2(y, x) + np.radians(lens.get("roll", 0.0))
    r = theta / np.radians(lens["fov"] / 2) * (size / 2)
    px = size * (0.5 + lens.get("cx", 0.0)) + r * np.cos(phi)
    py = size * (0.5 + lens.get("cy", 0.0)) - r * np.sin(phi)
    return px.astype(np.float32), py.astype(np.float32), theta


def blend_weight(theta, overlap_deg=6.0):
    """Weight of the FRONT lens given angle from the front axis (smooth across 90 deg)."""
    t = np.clip((np.degrees(theta) - (90 - overlap_deg / 2)) / overlap_deg, 0, 1)
    return (1 - t * t * (3 - 2 * t)).astype(np.float32)
