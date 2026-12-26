"""AimLater360 command line.  python aim.py <command> ...   (see README.md)"""
import argparse, json, os, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
if "--library" in sys.argv[1:-1]:                       # must be known before the modules below are loaded
    _i = sys.argv.index("--library")
    os.environ["AIMLATER_LIBRARY"] = sys.argv[_i + 1]
    del sys.argv[_i:_i + 2]
from aimlater import paths, clips, index, moves, project, render, track as tracker  # noqa: E402


def _ids(a):
    if getattr(a, "ids", None):
        return [Path(i).stem for i in a.ids]
    rows = index.find(date=a.date, session=a.session)
    return [r["id"] for r in rows]


def _shots(p, wanted):
    ids = set(wanted.split(",")) if wanted else None
    hit = [s for s in p["shots"] if (ids is None or s["id"] in ids) and s["kind"] == "360"]
    if not hit:
        raise SystemExit("no matching 360 shots in this project")
    return hit


def cmd_demo(a):
    from aimlater import demo
    print("demo clip:", demo.make())
    index.scan()
    slug = "demo"
    if not (project.pdir(slug) / "project.json").exists():
        p = project.new(slug, "Synthetic demo: follow the red ball, spin round the place, follow it again.", 1080, 1920)
        s = project.add_shot(p, demo.CLIP, 1, 11, "Follow, spin, follow.", "approve", "Play it, then approve or re-aim it.")
        s["dewarp"] = "auto"
        s["keyframes"] = [{"t": float(t), "yaw": round(float(demo.subject(t)[0]), 2), "pitch": round(float(demo.subject(t)[1]), 2),
                           "roll": 0.0, "fov": 95.0} for t in range(1, 12)]
        moves.spin(s, 4, 5, tilt=6, fov=115)
        s2 = project.add_shot(p, demo.CLIP, 2, 6, "The ball passes the front tower.", "track",
                              "Press Track subject, then click the red ball.", yaw=-17, pitch=-9)
        s2["dewarp"] = "auto"
        project.save(p)
    p = project.load(slug)
    project.prepare(p)
    p["status"], p["agent_message"] = "needs_user", "This is a computer-made test scene. Try aiming, tracking and drawing a path."
    project.save(p)
    print("Now run the same command with 'serve' instead of 'demo' and open http://127.0.0.1:8360/?project=demo")


def cmd_scan(a):
    rows = index.scan(a.gap)
    print(f"{len(rows)} clips in {len({r['session'] for r in rows})} sessions -> {paths.CLASSIFICATION / 'catalog.json'}")


def cmd_sync(a):
    for i in a.ids:
        c = clips.find(i)
        t = a.t if a.t is not None else clips.probe(c["path"])["duration"] / 2
        render.calibrate_offset(c["id"], t, log=lambda m: print(m, flush=True))


def cmd_spin(a):
    p = project.load(a.slug)
    for s in _shots(p, a.shot):
        start = a.start if a.start is not None else (s["in"] + s["out"] - a.dur) / 2
        moves.spin(s, start, a.dur, a.turn, a.tilt, a.fov)
        print(f"{s['id']}: {a.turn:+.0f} deg from {start:.1f}s to {start + a.dur:.1f}s")
    project.save(p)


def cmd_stabilise(a):
    from aimlater import stabilise
    p = project.load(a.slug)
    o = p["output"]
    for s in _shots(p, a.only):
        print(s["id"], s["clip"], flush=True)
        stabilise.stabilise(s, o["width"], o["height"], o["fps"], log=lambda m: print(m, flush=True))
        project.save(p)


def cmd_sheets(a):
    ids = _ids(a)

    def one(i):
        try:
            return str(index.sheet(i, force=a.force))
        except Exception as e:
            return f"FAILED {i}: {e}"
    with ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(one, ids):
            print(r, flush=True)


def cmd_find(a):
    rows = index.find(a.date, a.session, a.kind, a.text, a.untagged, a.min_dur)
    print(json.dumps(rows, indent=1, ensure_ascii=False))
    print(f"# {len(rows)} clips", file=sys.stderr)


def cmd_tag(a):
    seg = json.loads(a.segments) if a.segments else None
    lst = lambda s: [x.strip() for x in s.split(",") if x.strip()] if s else None
    print(json.dumps(index.save_tag(Path(a.id).stem, summary=a.summary, tags=lst(a.tags), people=lst(a.people),
                                    location=a.location, rating=a.rating, segments=seg), ensure_ascii=False))


def cmd_still(a):
    import cv2
    cam = None if a.equirect else {"yaw": a.yaw, "pitch": a.pitch, "roll": a.roll, "fov": a.fov}
    img = render.still(Path(a.id).stem, a.t, cam, a.width, a.width // 2 if a.equirect else a.width * 9 // 16, "insv" if a.hq else "lrv")
    out = paths.out(a.out or paths.CACHE / "stills" / f"{Path(a.id).stem}_{a.t:.1f}_{'eq' if a.equirect else f'{a.yaw:.0f}_{a.pitch:.0f}_{a.fov:.0f}'}.jpg")
    cv2.imwrite(str(out), img)
    print(out)


def cmd_proxy(a):
    for i in a.ids:
        print(render.make_proxy(Path(i).stem, force=a.force), flush=True)


def cmd_new(a):
    p = project.new(a.slug, a.brief, a.width, a.height, a.fps)
    print(project.pdir(p["slug"]) / "project.json")


def cmd_add(a):
    p = project.load(a.slug)
    s = project.add_shot(p, a.clip, a.t_in, a.t_out, a.why, a.action, a.ask, a.yaw, a.pitch, a.fov, a.speed)
    if a.dewarp:
        s["dewarp"] = "auto" if a.dewarp == "auto" else float(a.dewarp)
    project.save(p)
    print(json.dumps(s))


def cmd_prepare(a):
    p = project.load(a.slug)
    project.prepare(p)
    if a.message is not None:
        p["agent_message"] = a.message
    p["status"] = "needs_user"
    project.save(p)
    print(f"ready for review: http://127.0.0.1:8360/?project={p['slug']}  (start the UI with: python aim.py serve)")


def cmd_status(a):
    p = project.load(a.slug)
    print(f"project {p['slug']}  status={p['status']}  output={p['output']}  xfade={p.get('xfade')}  music={p.get('music')}")
    print(f"brief: {p['brief']}")
    if p.get("user_message"):
        print(f"USER MESSAGE: {p['user_message']}")
    for s in p["shots"]:
        print(f" {s['id']} {s['clip']} {s['in']:.2f}-{s['out']:.2f}s x{s.get('speed', 1)} action={s['action']} "
              f"decision={s.get('decision')} keys={len(s['keyframes'])} note={s.get('user_note', '')!r}")


def cmd_track(a):
    p = project.load(a.slug)
    s = next(x for x in p["shots"] if x["id"] == a.shot)
    t0 = a.t if a.t is not None else s["in"]
    res = tracker.track(s["clip"], t0, s["out"], a.yaw, a.pitch, a.size)
    base = next((k for k in s["keyframes"]), {"roll": 0.0, "fov": 95.0})
    s["keyframes"] = [k for k in s["keyframes"] if k["t"] < t0 - 1e-3] + [
        {"t": k["t"], "yaw": k["yaw"], "pitch": k["pitch"], "roll": base.get("roll", 0.0), "fov": a.fov or base.get("fov", 95.0)}
        for k in res["keys"]]
    project.save(p)
    print(json.dumps({"keys": len(res["keys"]), "lost_at": res["lost_at"]}))


def cmd_render(a):
    p = project.load(a.slug)
    only = set(a.only.split(",")) if a.only else None
    for f in project.render_all(p, draft=a.draft, only=only):
        print(f, flush=True)
    if not a.no_assemble:
        print("REEL:", project.assemble(p, draft=a.draft))
        if not a.draft:
            p["status"] = "rendered"
            project.save(p)


def cmd_assemble(a):
    p = project.load(a.slug)
    if a.music is not None:
        p["music"] = {"file": a.music, "volume": a.volume, "original_volume": a.orig_volume, "start": a.music_start} if a.music else None
    if a.xfade is not None:
        p["xfade"] = a.xfade
    project.save(p)
    print("REEL:", project.assemble(p, draft=a.draft))


def cmd_serve(a):
    from aimlater import server
    server.serve(a.port)


def main():
    ap = argparse.ArgumentParser(prog="aim", description="AimLater360 - code-driven 360 video editing",
                                 epilog="--library FOLDER (anywhere on the line) picks the folder that holds your Camera01, Camera02 ... folders")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def flt(s):
        s.add_argument("--date")
        s.add_argument("--session")
    s = sub.add_parser("demo", help="try everything on a computer-made 360 clip (use an empty --library folder)"); s.set_defaults(f=cmd_demo)
    s = sub.add_parser("scan", help="list all footage and group it into sessions"); s.add_argument("--gap", type=float, default=60, help="minutes of pause that start a new session")
    s.set_defaults(f=cmd_scan)
    s = sub.add_parser("sync", help="measure the gyro/video time offset of a clip (do this if the picture wobbles)"); s.add_argument("ids", nargs="+")
    s.add_argument("--t", type=float, help="a moment with visible shake (default: the middle)"); s.set_defaults(f=cmd_sync)
    s = sub.add_parser("spin", help="follow -> spin -> follow: turn the view round on top of the shot's own path"); s.add_argument("slug"); s.add_argument("shot")
    s.add_argument("--start", type=float, help="clip time in seconds (default: centred)"); s.add_argument("--dur", type=float, default=5); s.add_argument("--turn", type=float, default=360)
    s.add_argument("--tilt", type=float, default=0); s.add_argument("--fov", type=float); s.set_defaults(f=cmd_spin)
    s = sub.add_parser("stabilise", help="remove the walking jiggle the gyro leaves (run after the framing is final)"); s.add_argument("slug"); s.add_argument("--only")
    s.set_defaults(f=cmd_stabilise)
    s = sub.add_parser("sheets", help="make contact sheets (look at them to understand content)")
    s.add_argument("ids", nargs="*"); flt(s); s.add_argument("--force", action="store_true"); s.add_argument("--workers", type=int, default=3)
    s.set_defaults(f=cmd_sheets)
    s = sub.add_parser("find", help="query catalog + content tags (JSON)")
    flt(s); s.add_argument("--kind"); s.add_argument("--text"); s.add_argument("--untagged", action="store_true"); s.add_argument("--min-dur", type=float)
    s.set_defaults(f=cmd_find)
    s = sub.add_parser("tag", help="store what a clip contains")
    s.add_argument("id"); s.add_argument("--summary"); s.add_argument("--tags"); s.add_argument("--people"); s.add_argument("--location")
    s.add_argument("--rating", type=int); s.add_argument("--segments", help='JSON [[t0,t1,"desc"],...]')
    s.set_defaults(f=cmd_tag)
    s = sub.add_parser("still", help="render one frame (reframed view, or --equirect panorama)")
    s.add_argument("id"); s.add_argument("t", type=float); s.add_argument("--yaw", type=float, default=0); s.add_argument("--pitch", type=float, default=0)
    s.add_argument("--roll", type=float, default=0); s.add_argument("--fov", type=float, default=95); s.add_argument("--equirect", action="store_true")
    s.add_argument("--hq", action="store_true"); s.add_argument("--width", type=int, default=1280); s.add_argument("--out")
    s.set_defaults(f=cmd_still)
    s = sub.add_parser("proxy", help="build levelled equirect proxies"); s.add_argument("ids", nargs="+"); s.add_argument("--force", action="store_true")
    s.set_defaults(f=cmd_proxy)
    s = sub.add_parser("new", help="create a project"); s.add_argument("slug"); s.add_argument("--brief", required=True)
    s.add_argument("--width", type=int, default=1920); s.add_argument("--height", type=int, default=1080); s.add_argument("--fps", type=float, default=30)
    s.set_defaults(f=cmd_new)
    s = sub.add_parser("add", help="add a candidate shot"); s.add_argument("slug"); s.add_argument("--clip", required=True)
    s.add_argument("--in", dest="t_in", type=float, required=True); s.add_argument("--out", dest="t_out", type=float, required=True)
    s.add_argument("--why", default=""); s.add_argument("--action", default="approve", choices=["approve", "aim", "track", "trim"])
    s.add_argument("--ask", default=""); s.add_argument("--yaw", type=float, default=0); s.add_argument("--pitch", type=float, default=0)
    s.add_argument("--fov", type=float, default=95); s.add_argument("--speed", type=float, default=1.0)
    s.add_argument("--dewarp", help="auto, or 0..1: keep the edges of wide views from stretching"); s.set_defaults(f=cmd_add)
    s = sub.add_parser("prepare", help="build proxies and mark the project ready for user review"); s.add_argument("slug"); s.add_argument("--message")
    s.set_defaults(f=cmd_prepare)
    s = sub.add_parser("status", help="show project + user decisions"); s.add_argument("slug"); s.set_defaults(f=cmd_status)
    s = sub.add_parser("track", help="auto-track a subject for a shot"); s.add_argument("slug"); s.add_argument("shot")
    s.add_argument("--t", type=float); s.add_argument("--yaw", type=float, required=True); s.add_argument("--pitch", type=float, required=True)
    s.add_argument("--size", type=float, default=14); s.add_argument("--fov", type=float)
    s.set_defaults(f=cmd_track)
    s = sub.add_parser("render", help="render shots (+assemble)"); s.add_argument("slug"); s.add_argument("--draft", action="store_true")
    s.add_argument("--only"); s.add_argument("--no-assemble", action="store_true"); s.set_defaults(f=cmd_render)
    s = sub.add_parser("assemble", help="join rendered shots, optional music"); s.add_argument("slug"); s.add_argument("--draft", action="store_true")
    s.add_argument("--music"); s.add_argument("--volume", type=float, default=0.8); s.add_argument("--orig-volume", type=float, default=0.4)
    s.add_argument("--music-start", type=float, default=0); s.add_argument("--xfade", type=float)
    s.set_defaults(f=cmd_assemble)
    s = sub.add_parser("serve", help="start the review UI"); s.add_argument("--port", type=int, default=8360); s.set_defaults(f=cmd_serve)
    a = ap.parse_args()
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            raise SystemExit(f"{tool} was not found. Install FFmpeg and make sure it is on your PATH.")
    if a.cmd != "demo" and not paths.camera_dirs():
        raise SystemExit(f"No Camera folder in {paths.ROOT}. Put your footage in <library>/Camera01 and pass --library <library>.")
    try:
        a.f(a)
    except (FileNotFoundError, FileExistsError, PermissionError, ValueError, RuntimeError) as e:
        raise SystemExit(f"Error: {e}")


if __name__ == "__main__":
    main()
