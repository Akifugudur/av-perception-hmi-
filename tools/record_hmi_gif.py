#!/usr/bin/env python3
"""Record the HMI replaying a demo file, frame by frame, into a GIF.

Opens ``<url>&frame=N&pause`` in headless Chrome for every N, so each screenshot
shows exactly frame N (no timing jitter), then encodes the PNGs with ffmpeg
(two-pass palette). Needs Chrome/Chromium and ffmpeg; runs anywhere the HMI is
reachable (``npm run preview`` / ``npx vite``).

  python tools/record_hmi_gif.py \
      --url "http://localhost:5173/?demo=replay/scene-0553.json&sat=3" \
      --frames 84 237 --step 2 --fps 6 --out docs/hmi-replay-nuscenes.gif
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CHROMES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "google-chrome", "chromium", "chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]


def find_chrome() -> str:
    for c in CHROMES:
        if Path(c).exists() or shutil.which(c):
            return c
    sys.exit("Chrome/Chromium not found; pass --chrome")


def frame_url(url: str, n: int) -> str:
    return f"{url}{'&' if '?' in url else '?'}frame={n}&pause"


def shoot(chrome: str, url: str, png: Path, size: str, profile: Path) -> None:
    subprocess.run([
        chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
        f"--user-data-dir={profile}", f"--window-size={size}",
        "--virtual-time-budget=5000",  # let the replay JSON and the camera JPEG load
        f"--screenshot={png}", url,
    ], check=True, capture_output=True, timeout=60)
    if not png.exists():
        raise RuntimeError(f"no screenshot for {url}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", required=True, help="HMI URL with ?demo=...; frame/pause are added")
    p.add_argument("--frames", type=int, nargs=2, required=True, metavar=("FIRST", "END"))
    p.add_argument("--step", type=int, default=1, help="record every STEP-th frame")
    p.add_argument("--fps", type=float, required=True, help="GIF frame rate")
    p.add_argument("--size", default="1280,720", help="browser window W,H")
    p.add_argument("--width", type=int, default=960, help="GIF width in px")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--chrome", default=None)
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args(argv)

    chrome = a.chrome or find_chrome()
    ffmpeg = shutil.which("ffmpeg") or sys.exit("ffmpeg not found")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        idx = list(range(a.frames[0], a.frames[1], a.step))
        with ThreadPoolExecutor(a.jobs) as ex:
            jobs = [ex.submit(shoot, chrome, frame_url(a.url, n), tmp / f"{i:04d}.png", a.size,
                              tmp / f"profile{i % a.jobs}") for i, n in enumerate(idx)]
            for k, j in enumerate(jobs):
                j.result()
                print(f"\r{k + 1}/{len(idx)} frames", end="", flush=True)
        print()
        a.out.parent.mkdir(parents=True, exist_ok=True)
        vf = (f"scale={a.width}:-1:flags=lanczos,split[s0][s1];"
              "[s0]palettegen=max_colors=128:stats_mode=diff[p];"
              "[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-framerate", str(a.fps),
                        "-i", str(tmp / "%04d.png"), "-vf", vf, "-loop", "0", str(a.out)], check=True)
    print(f"wrote {a.out} ({a.out.stat().st_size / 1e6:.1f} MB, {len(idx)} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
