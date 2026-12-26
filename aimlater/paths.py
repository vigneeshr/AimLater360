"""Folder layout + the hard safety rule: Camera* folders (your original footage) are READ-ONLY."""
import os
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent
# The library is the folder that holds your Camera01, Camera02 ... folders. Set it with --library or the
# AIMLATER_LIBRARY environment variable; the default is the folder this toolkit was cloned into.
ROOT = Path(os.environ.get("AIMLATER_LIBRARY") or TOOL.parent).expanduser().resolve()
WORK = ROOT / "Working"
CACHE = WORK / "_cache"
PROJECTS = WORK / "projects"
CLASSIFICATION = ROOT / "classification"


def camera_dirs():
    """Every Camera* folder in the library, also inside DCIM (the layout of the camera's own card)."""
    out = []
    for base in (ROOT, ROOT / "DCIM"):
        if base.is_dir():
            out += [p for p in base.iterdir() if p.is_dir() and p.name.lower().startswith("camera")]
    return sorted(out)


def out(path):
    """Validate a path we are about to WRITE. Refuses anything inside a Camera folder. Creates parent dirs."""
    p = Path(path).resolve()
    for c in camera_dirs():
        if c.resolve() == p or c.resolve() in p.parents:
            raise PermissionError(f"refusing to write inside read-only footage folder: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)
    return p
