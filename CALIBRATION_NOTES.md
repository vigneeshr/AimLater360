# Calibration notes (Insta360 X5, 5.7K)

These values were fitted on real clips.

## .insv file
- Two HEVC streams 2880x2880 (stream 0 = front lens, stream 1 = back/selfie-side lens), upright, not mirrored.
- `.lrv` proxy: 1664x832, the same two circles stored as [back | front].
- Trailer (end of file, magic `8db42d69...`): index of 30 ten-byte slots (id u16, length u32, offset u32 from trailer start).
  - record 1: protobuf metadata (model, lens offset string, **first video frame timestamp** as a microsecond varint)
  - record 3: IMU, 20 bytes/sample @1000 Hz: u64 time (µs), 6 × u16 centred on 32768: accel xyz (1024 LSB/g), gyro xyz (2000 dps full scale)
  - record 4: frame timestamps (u64 µs + double exposure). **Starts ~0.5–1 s before the first encoded frame** – do not
    index it by video frame number; use the first-frame timestamp from record 1 + n/fps (verified: fitted offsets 0.764 s
    and 0.921 s vs stored 0.767 s and 0.920 s).

## Lens model (render.py)
Equidistant fisheye, `LENS_FOV = 193°` across the full frame width, centre at the frame centre, roll 0. Found by
minimising the image difference in the seam band (cost 21.6 at 193° vs 34 at 190° and 36 at 196°). Seam blend 3°.

## IMU → camera axes (orient.py)
`d_body = M · d_sensor`, body = X right, Y camera-top, Z front lens:
`M = [[0,0,1],[-1,0,0],[0,1,0]]` (accelerometer reads +1 g along "up"; body Y = −sensor x; body X = +sensor z; body Z = +sensor y).
Chosen by (a) horizon levelling on a tilted indoor frame, (b) frame-to-frame stability of the stabilised image
(mean abs diff 5.2 stabilised vs 13.5 unstabilised; the wrong Z sign gave 17). Gyro scale 1.0 (flat optimum 0.97–1.0).

## How to re-fit for another camera
1. Lens: stitch a still for several `LENS_FOV` values and pick the one where the seam band matches best.
2. Axes: try the signed permutations of M; the right one gives a level horizon on a tilted clip AND the lowest
   frame-to-frame difference on a shaky clip in "lock" mode (`orient.frame_matrices(..., heading_smooth="lock")`).
3. Timing: if stabilisation wobbles, sweep `time_offset` in `orient.DEFAULT_CAL`.
4. Per clip: `python aim.py sync <clip>` finds the small gyro/video time offset (about -0.04 s on the test clips).
