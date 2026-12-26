"""Local review server: one web page where the user watches candidate shots, aims/tracks the virtual camera,
trims, approves and hands the project back to the agent. Binds to 127.0.0.1 only."""
import json, os, re, threading, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from . import moves, paths, project, track

UI = paths.TOOL / "ui" / "index.html"
PATH_UI = paths.TOOL / "ui" / "path.html"
_track_lock = threading.Lock()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _file(self, path, ctype):
        if not path.exists():
            return self._json({"error": "not found"}, 404)
        size = path.stat().st_size
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else end
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 18, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (ConnectionError, OSError):
            pass

    def _local(self):
        """Only answer our own pages: blocks other websites open in the same browser from reaching this server."""
        me = {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in me and (origin is None or origin.partition("://")[2] in me):
            return True
        self.close_connection = True
        self._json({"error": "forbidden"}, 403)
        return False

    def do_GET(self):
        if not self._local():
            return
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path in ("/", "/index.html"):
                return self._file(UI, "text/html; charset=utf-8")
            if u.path == "/path":
                return self._file(PATH_UI, "text/html; charset=utf-8")
            if u.path == "/api/path":
                p = project.load(q["project"])
                return self._json(moves.path_data(p, next(s for s in p["shots"] if s["id"] == q["shot"])))
            if u.path == "/api/projects":
                out = []
                if paths.PROJECTS.exists():
                    for d in sorted(paths.PROJECTS.iterdir()):
                        if (d / "project.json").exists():
                            p = project.load(d.name)
                            out.append({"slug": p["slug"], "status": p["status"], "brief": p["brief"], "updated": p.get("updated")})
                return self._json(out)
            if u.path == "/api/project":
                p = project.load(q["slug"])
                d = project.pdir(p["slug"])
                p["_outputs"] = {"draft": (d / f"{p['slug']}_draft.mp4").exists(),
                                 "final": (paths.WORK / "Reels" / f"{p['slug']}.mp4").exists()}
                p["_proxies"] = {s["clip"]: (paths.CACHE / "proxy" / (s["clip"] + ".mp4")).exists() for s in p["shots"]}
                return self._json(p)
            m = re.match(r"/media/proxy/([\w-]+)\.mp4$", u.path)
            if m:
                return self._file(paths.CACHE / "proxy" / (m.group(1) + ".mp4"), "video/mp4")
            m = re.match(r"/media/(draft|final)/([\w-]+)\.mp4$", u.path)
            if m:
                slug = m.group(2)
                f = project.pdir(slug) / f"{slug}_draft.mp4" if m.group(1) == "draft" else paths.WORK / "Reels" / f"{slug}.mp4"
                return self._file(f, "video/mp4")
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)

    def do_POST(self):
        if not self._local():
            return
        u = urlparse(self.path)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if u.path == "/api/project":
                cur = project.load(body["slug"])
                for k in list(body):
                    if k.startswith("_"):
                        body.pop(k)
                if cur.get("updated") != body.get("updated"):
                    return self._json({"error": "conflict", "detail": "project.json changed on disk (agent edit?). Reload the page."}, 409)
                project.save(body)
                return self._json({"ok": True, "updated": body["updated"]})
            if u.path == "/api/path":
                p = project.load(body["project"])
                moves.apply_samples(next(s for s in p["shots"] if s["id"] == body["shot"]), body["samples"])
                project.save(p)
                return self._json({"ok": True})
            if u.path == "/api/track":
                if not re.fullmatch(r"[\w-]+", body["clip"]):
                    raise ValueError("bad clip name")
                with _track_lock:
                    res = track.track(body["clip"], float(body["t0"]), float(body["t1"]), float(body["yaw"]), float(body["pitch"]),
                                      float(body.get("size", 14)))
                return self._json(res)
            return self._json({"error": "not found"}, 404)
        except Exception as e:
            traceback.print_exc()
            return self._json({"error": str(e)}, 500)


def serve(port=8360):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"AimLater360 review UI: http://127.0.0.1:{port}/   (Ctrl+C to stop)", flush=True)
    srv.serve_forever()
