"""Make a seamless loop of the vapour fields: frames 0..L-1, where the first F frames are cross-faded with frames
L..L+F-1 (so frame L-1 runs on into frame 0 exactly as frame L would), then encode H.264 for the hub.
usage: python -I loop.py master.mkv out.mp4 W H L F CRF"""
import subprocess, sys
import numpy as np

src, out, W, H, L, F, crf = sys.argv[1], sys.argv[2], *map(int, sys.argv[3:8])
FF = "../tools/ffmpeg/ffmpeg-9.1-essentials_build/bin/ffmpeg.exe"
size = W * H

def frames(start: int, n: int):
    p = subprocess.Popen([FF, "-v", "error", "-i", src, "-vf", f"select=between(n\\,{start}\\,{start + n - 1})",
                          "-fps_mode", "passthrough", "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE)
    for _ in range(n):
        yield np.frombuffer(p.stdout.read(size), np.uint8).reshape(H, W)
    p.stdout.close(); p.wait()

tail = [f.astype(np.float32) for f in frames(L, F)]
enc = subprocess.Popen([FF, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{W}x{H}", "-r", "30", "-i", "-",
                        "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-g", "30", "-pix_fmt", "yuv420p",
                        "-movflags", "+faststart", out], stdin=subprocess.PIPE)
for k, f in enumerate(frames(0, L)):
    if k < F:
        x = (k + 0.5) / F
        w = x * x * (3 - 2 * x)                      # smooth fade: tail -> head
        f = np.clip(np.rint((1 - w) * tail[k] + w * f.astype(np.float32)), 0, 255).astype(np.uint8)
    enc.stdin.write(f.tobytes())
enc.stdin.close(); enc.wait()
print("loop written:", out)
