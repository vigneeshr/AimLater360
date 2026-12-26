"""Make a small, fully synthetic 360 clip so the toolkit can be tried (and tested) without a camera."""
import os, subprocess
import numpy as np, cv2
from . import geom, paths, render

CLIP = "VID_20200101_120000_00_001"


def panorama(W=2880):
    """Equirect test scene: sunset sky, hills, tiled ground and four labelled towers (FRONT / RIGHT / BACK / LEFT)."""
    H = W // 2
    d = geom.equirect_dirs(W, H)
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    up = np.clip(y, 0, 1)[..., None]
    img = np.array([120, 175, 250.0]) * (1 - up) ** 3 + np.array([120, 60, 35.0]) * (1 - (1 - up) ** 3)      # BGR
    s = geom.dir_from_yp(40, 14)
    glow = np.clip(d @ s, 0, 1)[..., None]
    img += np.array([90, 170, 255.0]) * glow ** 60 + np.array([200, 240, 255.0]) * (glow > np.cos(np.radians(3.5)))
    lon = np.arctan2(x, z)
    for k, (h, col) in enumerate(((9, (150, 105, 120)), (5, (105, 70, 80)))):
        ridge = np.radians(h + 3 * np.sin(3 * lon + k) + 1.6 * np.sin(7 * lon + 2 * k))
        img[(np.arcsin(y) < ridge) & (y >= 0)] = col
    g = y < 0
    X, Z = x[g] / -y[g] * 1.6, z[g] / -y[g] * 1.6
    fade = np.clip(np.hypot(X, Z) / 25, 0, 1)[:, None]
    tile = ((np.floor(X) + np.floor(Z)) % 2)[:, None]
    img[g] = (np.array([95, 120, 70.0]) + 28 * tile) * (1 - fade) + np.array([105, 85, 85.0]) * fade
    img = np.clip(img, 0, 255).astype(np.uint8)
    for yaw, name, col in ((0, "FRONT", (80, 80, 235)), (90, "RIGHT", (80, 200, 90)), (180, "BACK", (230, 150, 60)), (-90, "LEFT", (60, 200, 240))):
        cx = int((yaw / 360 + 0.5) * W) % W
        for sx in (cx, cx - W, cx + W):
            w = W // 60
            cv2.rectangle(img, (sx - w, int(H * 0.36)), (sx + w, int(H * 0.56)), col, -1, cv2.LINE_AA)
            cv2.rectangle(img, (sx - w, int(H * 0.36)), (sx + w, int(H * 0.56)), (35, 35, 40), 4, cv2.LINE_AA)
            tw = cv2.getTextSize(name, cv2.FONT_HERSHEY_DUPLEX, W / 1900, 3)[0][0]
            cv2.putText(img, name, (sx - tw // 2, int(H * 0.34)), cv2.FONT_HERSHEY_DUPLEX, W / 1900, (255, 255, 255), 3, cv2.LINE_AA)
    return img


def subject(t):
    """Direction (yaw, pitch) of the moving ball at time t."""
    return -35 + 9 * t, -9 + 2.0 * np.sin(2.2 * t)


def make(seconds=12, size=1440, fps=30):
    """Write <library>/Camera01/<CLIP>.insv: two fisheye video streams, like the camera's own file (but no gyro data)."""
    folder = paths.ROOT / "Camera01"
    f = folder / (CLIP + ".insv")
    if f.exists():
        return f
    if any(p.is_file() and p.suffix != ".tmp" for c in paths.camera_dirs() for p in c.iterdir()):
        raise RuntimeError("this library already has footage; use an empty folder for the demo")
    folder.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    pano = panorama()
    H, W = pano.shape[:2]
    c = (np.arange(size) + 0.5 - size / 2) / (size / 2)
    px, py = np.meshgrid(c, -c)
    th = np.hypot(px, py) * np.radians(render.LENS_FOV / 2)
    ph = np.arctan2(py, px)
    front = np.stack([np.sin(th) * np.cos(ph), np.sin(th) * np.sin(ph), np.cos(th)], -1)
    lenses = [front, front * np.array([-1, 1, -1])]                          # the back lens looks the other way
    still = []
    for d in lenses:
        mx = (np.arctan2(d[..., 0], d[..., 2]) / (2 * np.pi) + 0.5) * W - 0.5
        my = (0.5 - np.arcsin(np.clip(d[..., 1], -1, 1)) / np.pi) * H - 0.5
        im = cv2.remap(pano, mx.astype(np.float32), my.astype(np.float32), cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        im[np.hypot(px, py) > 1] = 0
        still.append(im)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{2 * size}x{size}", "-r", str(fps), "-i", "-",
           "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={seconds}",
           "-filter_complex", f"[0:v]split[a][b];[a]crop={size}:{size}:0:0[f];[b]crop={size}:{size}:{size}:0[k];[1:a]volume=0.05[s]",
           "-map", "[f]", "-map", "[k]", "-map", "[s]", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-shortest", "-f", "mp4", str(tmp)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for n in range(seconds * fps):
        s = geom.dir_from_yp(*subject(n / fps))
        side = geom.dir_from_yp(subject(n / fps)[0] - 30, 35)
        row = []
        for d, im in zip(lenses, still):
            a = np.degrees(np.arccos(np.clip(d @ s, -1, 1)))
            m = a < 5
            if m.any():
                im = im.copy()
                shade = np.clip(0.75 + 2.2 * ((d[m] - s) @ side), 0.35, 1.15)[:, None]
                band = (np.abs(d[m][:, 1] - s[1]) < 0.02)[:, None]
                im[m] = np.clip(np.where(band, (255, 255, 255), (60, 90, 255)) * shade, 0, 255)
            row.append(im)
        enc.stdin.write(np.hstack(row).tobytes())
    enc.stdin.close()
    if enc.wait():
        raise RuntimeError("ffmpeg could not write the demo clip")
    os.replace(tmp, f)
    return f
