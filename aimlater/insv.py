"""Read-only parser for the Insta360 .insv trailer (IMU, frame timestamps, camera metadata)."""
import os, re, struct
import numpy as np

MAGIC = b"8db42d694ccc418790edff439fe026bf"


def read_trailer(path):
    """Return dict {record_id: bytes} for the records in the trailer index. Empty dict if no trailer."""
    n = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(n - 78)
        tail = f.read(78)
        if not tail.endswith(MAGIC):
            return {}
        tlen = struct.unpack_from("<I", tail, 38)[0]
        start = n - tlen
        f.seek(n - 88 - 300)
        table = f.read(300)
        recs = {}
        for k in range(30):
            rid, ln, off = struct.unpack_from("<HII", table, k * 10)
            if ln == 0 or off + ln > tlen or (rid & 0xFF) != k:
                continue
            f.seek(start + off)
            recs[k] = f.read(ln)
        return recs


def metadata(recs):
    d = recs.get(1, b"")
    out = {"model": None, "offset": None}
    m = re.search(rb"Insta360 [\x20-\x7e]{1,20}", d)
    if m:
        out["model"] = m.group().decode().strip()
    m = re.search(rb"2_[0-9.]+_[0-9.]+_[0-9.]+_[-0-9.]+_[-0-9.]+_[-0-9.]+_[0-9.]+_[0-9.]+_[0-9.]+_[-0-9.]+_[-0-9.]+_[-0-9.]+_\d+_\d+", d)
    if m:
        out["offset"] = m.group().decode()
    return out


def imu(recs):
    """Return (t_seconds, accel[N,3] in g, gyro[N,3] raw-centred) in SENSOR axes, or None."""
    d = recs.get(3)
    if not d or len(d) % 20:
        return None
    a = np.frombuffer(d, dtype=np.dtype([("t", "<u8"), ("v", "<u2", 6)]))
    v = a["v"].astype(np.float64) - 32768.0
    return a["t"].astype(np.float64) / 1e6, v[:, :3] / 1024.0, v[:, 3:]


def frame_times(recs):
    d = recs.get(4)
    if not d or len(d) % 16:
        return None
    a = np.frombuffer(d, dtype=np.dtype([("t", "<u8"), ("e", "<f8")]))
    return a["t"].astype(np.float64) / 1e6


def first_frame_time(recs, ft=None):
    """Timestamp (s, IMU clock) of the first VIDEO frame. The frame-time table (record 4) starts ~1 s before the
    first encoded frame; the true start is stored as a microsecond varint in the metadata record."""
    ft = frame_times(recs) if ft is None else ft
    d = recs.get(1, b"")
    if ft is None or not len(ft):
        return None
    lo, hi = ft[0] - 0.05, ft[0] + 3.0
    for i in range(len(d)):
        v = s = 0
        j = i
        while j < len(d) and s < 63:
            b = d[j]
            v |= (b & 0x7F) << s
            s += 7
            j += 1
            if not b & 0x80:
                break
        if s >= 21 and lo < v / 1e6 < hi and (v / 1e6 - ft[0]) > 0.2:
            return v / 1e6
    return float(ft[0])
