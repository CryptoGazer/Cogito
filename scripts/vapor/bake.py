"""Bake the hub's vapour video from a master of fields (scripts/vapor/record.mjs): the two fields on top, and below
them a strip of four small maps of the vapour already blurred as the glass column blurs it - so the hub can show the
blurred vapour under the glass straight from the video and drop the browser's per-frame backdrop blur.

Frame layout (W x H fields, here 1600 x 800):  [ density/1.2 | deep mix ]  2W x H
                                               [ B0 | B1 | B2 | B3 | 0 ]  2W x H/4, each tile W/4 x H/4
The vapour's premultiplied colour is linear in the theme's three colours:
    colour = fog * a(1-s) + mid * a s (1-m) + deep * a s m,  alpha = a
(a: opacity from density with the grain averaged out, s = smoothstep(0.1, 0.6, density), m: deep mix), so the
blurred tiles B0..B3 = blur(a), blur(a(1-s)), blur(a s (1-m)), blur(a s m) serve both themes.
usage: python -I bake.py master.mkv out.mp4 W H SIGMA_FIELD_PX CRF   (FFMPEG: path to ffmpeg)"""
import os, subprocess, sys
import numpy as np

src, out = sys.argv[1], sys.argv[2]
W, H = int(sys.argv[3]), int(sys.argv[4])
sigma, crf = float(sys.argv[5]), int(sys.argv[6])
FF = os.environ.get("FFMPEG", "ffmpeg")
K = 4                                   # tile downscale
tw, th = W // K, H // K

def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)

# opacity a(density) with the grain g ~ U(0,1) averaged: the same formula as Dampf's vapour
d = np.linspace(0, 1.2, 256, dtype=np.float64)[:, None]
g = (np.arange(256) + 0.5)[None, :] / 256
A = (np.clip(d * 1.25 + (g - 0.5) * 0.7 * smooth(0.02, 0.5, d), 0, 1) * smooth(0.03, 0.12, d)).mean(axis=1).astype(np.float32)
S = smooth(0.1, 0.6, d[:, 0]).astype(np.float32)

s_tile = sigma / K
r = int(np.ceil(3 * s_tile))
kern = np.exp(-0.5 * (np.arange(-r, r + 1) / s_tile) ** 2).astype(np.float32); kern /= kern.sum()

def blur(x):
    x = np.pad(x, ((r, r), (0, 0)), mode="reflect"); x = sum(kern[i] * x[i:i + x.shape[0] - 2 * r] for i in range(2 * r + 1))
    x = np.pad(x, ((0, 0), (r, r)), mode="reflect"); return sum(kern[i] * x[:, i:i + x.shape[1] - 2 * r] for i in range(2 * r + 1))

dec = subprocess.Popen([FF, "-v", "error", "-i", src, "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen([FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{2 * W}x{H + th}", "-r", "30",
                        "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-g", "30", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", out], stdin=subprocess.PIPE)
frame = np.zeros((H + th, 2 * W), np.uint8)
n = 0
while True:
    buf = dec.stdout.read(2 * W * H)
    if len(buf) < 2 * W * H:
        break
    f = np.frombuffer(buf, np.uint8).reshape(H, 2 * W)
    dens_i, m = f[:, :W], f[:, W:].astype(np.float32) / 255
    a, s = A[dens_i], S[dens_i]
    maps = (a, a * (1 - s), a * s * (1 - m), a * s * m)
    frame[:H] = f
    for i, x in enumerate(maps):
        small = x.reshape(th, K, tw, K).mean(axis=(1, 3))
        frame[H:, i * tw:(i + 1) * tw] = np.clip(np.rint(blur(small) * 255), 0, 255).astype(np.uint8)
    enc.stdin.write(frame.tobytes()); n += 1
    if n % 1500 == 0:
        print(f"baked {n} frames", flush=True)
enc.stdin.close(); enc.wait(); dec.wait()
print(f"done: {n} frames -> {out}")
