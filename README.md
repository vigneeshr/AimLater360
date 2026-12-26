# AimLater360

*Shoot first. Aim later.*

**Turn raw Insta360 `.insv` clips into normal videos (vertical 9:16 reels or 16:9) with a virtual camera you aim, track or draw.**
No Insta360 Studio needed. Runs on your own computer; your footage is never uploaded and never changed.

![Follow, spin, follow: frames from the built-in demo](docs/follow-spin-follow.png)

- **Reads `.insv` directly**: stitches the two fisheye streams and levels the horizon with the camera's own gyro.
- **Aim, track, trim** in one local web page.
- **Draw the camera move on a globe** with one stroke, and the camera follows your line.
- **Follow → spin → follow** in one command: stay on your subject, turn round the whole place, come back.
- **Extra stabiliser** for the walking jiggle the gyro leaves, and **dewarping** for wide views.
- **Works with an AI agent.** A [Claude Code](https://claude.com/claude-code) skill is included, so you can describe the reel you want. Everything also works by hand.

| Review page | Draw a camera path |
|---|---|
| ![Review page](docs/review.png) | ![Camera path page](docs/camera-path.png) |

All pictures here show the computer-made demo scene, not real footage.

## Which cameras?

Built for and tested with the **Insta360 X5 at 5.7K** (two 2880×2880 streams). Other Insta360 cameras may open, but need the
lens angle and gyro axes fitted again: see [CALIBRATION_NOTES.md](CALIBRATION_NOTES.md).

## Install

You need [Python 3.10+](https://www.python.org/) and [FFmpeg](https://ffmpeg.org/download.html) (`ffmpeg` and `ffprobe` on your PATH).
It was developed and tested on Windows; macOS and Linux are untested.

```
git clone https://github.com/vigneeshr/AimLater360.git
cd AimLater360
pip install -r requirements.txt
```

## Try it in a minute, without a camera

```
python aim.py --library demo-library demo
python aim.py --library demo-library serve
```

Open <http://127.0.0.1:8360/?project=demo>. To make the video, press Ctrl+C and run:

```
python aim.py --library demo-library render demo
```

The result is `demo-library/Working/Reels/demo.mp4`.

## Use your own footage

Make a folder (the *library*) and **copy** the camera's `Camera01` folder into it. Keep the `.lrv` files: they make previews much faster.

```
my-library/
  Camera01/          your .insv, .lrv and .mp4 files (only ever read)
  classification/    made by AimLater360: the clip list and your tags
  Working/           made by AimLater360: previews, projects and Reels/ with the finished videos
```

Then, with `my-library` replaced by your folder:

```
python aim.py --library my-library scan
python aim.py --library my-library sheets
python aim.py --library my-library new walk --brief "Morning walk" --width 1080 --height 1920
python aim.py --library my-library add walk --clip VID_20200101_120000_00_001 --in 5 --out 18 --action track --dewarp auto
python aim.py --library my-library prepare walk
python aim.py --library my-library serve
```

1. `sheets` makes a contact sheet per clip in `Working/_cache/sheets`, so you can choose.
2. In the review page, press **Track subject** and click the person or thing to follow, or drag the picture to aim.
3. Optional: **Draw the camera path on a globe**, or use the `spin` command.
4. Finish:

```
python aim.py --library my-library spin walk s01 --dur 6 --fov 115
python aim.py --library my-library stabilise walk
python aim.py --library my-library render walk
```

Tip: set the environment variable `AIMLATER_LIBRARY` to your folder and leave out `--library`.

## Commands

| Command | What it does |
|---|---|
| `demo` | makes a synthetic 360 clip and a project to try |
| `scan [--gap 60]` | lists all clips, grouped into sessions |
| `find [--date] [--session] [--text] [--untagged] [--min-dur]` | searches the clip list and your tags |
| `sheets [ids]` | contact sheets: 6 levelled panoramas per clip |
| `tag <clip> --summary --tags --people --location --rating --segments` | remembers what a clip contains |
| `still <clip> <t> [--yaw --pitch --fov] [--equirect] [--hq]` | renders one frame |
| `sync <clip> [--t]` | measures the gyro/video time offset; run it if a clip wobbles |
| `new`, `add` | create a project, add shots |
| `prepare <project>` | builds the previews for the review page |
| `serve [--port 8360]` | starts the review page (this computer only) |
| `track <project> <shot> --yaw --pitch` | tracks a subject without the web page |
| `spin <project> <shot> [--start --dur --turn --tilt --fov]` | adds a turn on top of the shot's own path |
| `stabilise <project> [--only s01]` | removes the remaining shake; run it after the framing is final |
| `render <project> [--draft] [--only s01,s02]` | renders the shots and joins them |
| `assemble <project> [--music file] [--xfade 0.5]` | joins again with music or crossfades |
| `status <project>` | shows the project and your decisions |

Run `python aim.py <command> --help` for every option. Directions: yaw + is right (0 = front lens, 180 = selfie side),
pitch + is up, fov is measured across the longer side of the picture.

## With Claude Code

Open this folder in Claude Code and ask for the video you want, for example *"Make a 30 second vertical reel from yesterday's walk"*.
The skill in [.claude/skills/edit-360](.claude/skills/edit-360/SKILL.md) tells the agent how to find footage, propose shots, wait for
your review and render. The agent looks at frames of your footage to do this, so those frames are sent to the AI service you use.

## Known limits

- Things closer than about 1 m at the stitch line (the sides of the camera) can show ghosting.
- Single-lens `PRO_VID` files get basic flattening only. Flat `.mp4` clips can be trimmed, not re-aimed.
- The tracker can lose a subject that turns away or is hidden; go to that moment and click it again.
- The review page shows the shot without dewarping or extra stabilising; those appear in the render.
- No colour grading or titles.

## Licence

[MIT](LICENSE). Not affiliated with Insta360; the file format was worked out from the files themselves and public research. Built with Claude Code.
