---
name: edit-360
description: Edit 360° (Insta360 .insv) footage into finished videos/reels with the AimLater360 toolkit. Use when the user asks to make, cut or edit a video/reel from their 360 camera footage, find footage of something in the camera folder, reframe 360 video to 16:9 or 9:16, or track a subject in 360 video.
---

# edit-360 — agent workflow for the AimLater360 toolkit

The toolkit is this repository. The *library* is the user's folder that contains `Camera01/` (ask for it if you don't know it).
Run commands as `python aim.py --library "<library>" <command>`. Read `README.md` once for the command reference.

## Hard rules
- `Camera*` folders are READ-ONLY: never write, move, rename or delete there. All outputs go to `Working/`.
- Never claim a shot looks right without LOOKING: read the contact sheet / `still` output images yourself.
- The user decides content. You propose; they approve in the review page.

## Steps
1. **Understand the brief.** Length, format (16:9 default, 9:16 = `--width 1080 --height 1920`), mood, who/what/where, music.
   Ask only if something essential is missing.
2. **Research the footage.**
   - `find --text ...`, `find --date ...`, `find --session ...`. Run `scan` first if there is no clip list yet.
   - For candidate clips without tags: `sheets <ids>` then Read `Working/_cache/sheets/<clip>.jpg` (6 levelled panoramas with
     timestamps; the centre of each panorama is the front-lens direction = yaw 0, edges = yaw ±180 = selfie side).
   - Save what you learn immediately: `tag <clip> --summary ... --tags ... --people ... --location ... --rating ... --segments ...`
     so the next project can find it by text. Tag as you go; don't re-look at tagged clips.
   - Convert panorama position to camera aim: yaw = (x/width − 0.5)·360, pitch = (0.5 − y/height)·180. Check with
     `still <clip> <t> --yaw .. --pitch .. --fov ..` and look at the result before proposing.
3. **Propose.** `new <slug> --brief "..."`, then one `add` per shot in reel order with `--why` (why this portion) and the
   user action: `approve` (framing is fine), `aim` (user should point the camera), `track` (user clicks the subject to
   follow; or do it yourself with `track <slug> <shot> --yaw --pitch`), `trim` (user picks exact in/out). Put the precise
   request in `--ask`. Then `prepare <slug> --message "<summary for the user>"`.
4. **Hand over.** Make sure the UI is running (`serve`, in the background) and tell the user, in chat: the footage chosen,
   the portions (clip + seconds) and why, and the exact actions needed from them, with the link
   `http://127.0.0.1:8360/?project=<slug>`. Then stop and wait.
5. **Finish when the user says they're done.** `status <slug>` → read decisions, notes and the user message; apply
   requested changes by editing `project.json` (re-`prepare` if clips were added). `render <slug> --draft`, extract a few
   frames from the draft and look at them; fix problems. For walking shots run `stabilise <slug>`. Then `render <slug>` (final) and, if music/crossfades were asked,
   `assemble <slug> --music <file> --xfade 0.5`. Report the output path `Working/Reels/<slug>.mp4`, what was done and anything
   not done.

## Good defaults
- Shots 2–6 s for reels; fov 95 normal, 70 for people close-ups, 110–125 for scenery; pitch −5…−10 for selfie-stick shots.
- Signature format: follow the subject, `spin`, follow again. Use `add --dewarp auto` for wide views.
- Camera moves: 2–3 keyframes per shot is plenty; avoid fast pans (> 60°/s).
- If stabilisation or stitching looks wrong on a clip, say so plainly and see `CALIBRATION_NOTES.md`; try `sync <clip>` first.
