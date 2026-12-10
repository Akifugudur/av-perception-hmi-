#!/usr/bin/env python3
"""Build a small, replay-ready subset of nuScenes trainval without storing the full download.

trainval is ten blob archives of about 30 GB each. The pipeline only reads CAM_FRONT and
LIDAR_TOP, and of the LiDAR only the sweep nearest to each camera frame and only the
points that project into the image. This tool streams an archive and keeps exactly that,
so one blob part (about 85 scenes) needs a few GB instead of about 60 GB on disk. Every
tool replays the subset with the same results as the full data (the crop keeps all
points in the image plus a margin, in their original order).

  # 1. metadata: keep the .tgz until step 3
  python tools/nuscenes_subset.py meta v1.0-trainval_meta.tgz --out data/nuscenes-trainval
  # 2. a blob part: stream it from its URL (never stored whole) ...
  python tools/nuscenes_subset.py blob $NUSCENES/v1.0-trainval01_blobs.tgz --out data/nuscenes-trainval
  #    ... or, on a flaky connection, download it resumably first and delete it after step 3
  python tools/nuscenes_subset.py fetch $NUSCENES/v1.0-trainval01_blobs.tgz part01.tgz
  python tools/nuscenes_subset.py blob part01.tgz --out data/nuscenes-trainval
  # 3. keep the scenes that are complete, with their annotations
  python tools/nuscenes_subset.py finalize v1.0-trainval_meta.tgz --out data/nuscenes-trainval

Metadata JSON is parsed as a stream (ijson), so the full trainval tables never sit in
memory at once. The data is also on the public AWS Open Data mirror (no account needed;
the nuScenes terms of use still apply):
  NUSCENES=https://d36yt3mvayqw5m.cloudfront.net/public/v1.0
"""
from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np

from calibrate_existence import wxyz_transform
from nuscenes_to_rosbag2 import CAMERA, LIDAR

SMALL = ("scene", "sample", "sensor", "calibrated_sensor", "category", "instance", "log")
MARGIN_PX = 50.0
MIN_DEPTH_M = 0.5  # project_points drops z <= 1 m


class RangeReader(io.RawIOBase):
    """A large HTTP file read in order, fetched as parallel range requests.

    One connection to the mirror gives about 1 MB/s; 16 give 10+ MB/s. Chunks are
    retried on their own, so a dropped connection does not restart the archive.
    """

    def __init__(self, url: str, chunk: int = 32 << 20, workers: int = 16, ahead: int = 24) -> None:
        self.url, self.chunk, self.ahead = url, chunk, ahead
        with urlopen(Request(url, method="HEAD"), timeout=60) as r:
            self.size = int(r.headers["Content-Length"])
        self.pool = ThreadPoolExecutor(workers)
        self.pending: deque = deque()
        self.next = 0
        self.buf = memoryview(b"")
        self._fill()

    def _get(self, start: int) -> bytes:
        end = min(start + self.chunk, self.size) - 1
        err: Exception | None = None
        for attempt in range(40):  # up to ~35 min: rides out DNS or Wi-Fi outages
            try:
                req = Request(self.url, headers={"Range": f"bytes={start}-{end}"})
                with urlopen(req, timeout=120) as r:
                    data = r.read()
                if len(data) == end - start + 1:
                    return data
                err = IOError(f"short read at {start}: {len(data)} bytes")
            except Exception as e:  # noqa: BLE001  (network errors of every kind are retried)
                err = e
            time.sleep(min(60, 2 ** attempt))
        raise IOError(f"range {start}-{end} failed: {err}")

    def _fill(self) -> None:
        while len(self.pending) < self.ahead and self.next < self.size:
            self.pending.append(self.pool.submit(self._get, self.next))
            self.next += self.chunk

    def readable(self) -> bool:
        return True

    def readinto(self, b) -> int:
        if not len(self.buf):
            if not self.pending:
                return 0
            self.buf = memoryview(self.pending.popleft().result())
            self._fill()
        n = min(len(b), len(self.buf))
        b[:n] = self.buf[:n]
        self.buf = self.buf[n:]
        return n

    def close(self) -> None:
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().close()


def fetch(url: str, dest: Path, chunk: int = 32 << 20, workers: int = 16) -> None:
    """Download ``url`` to ``dest`` with parallel range requests; resumable.

    Finished chunks are recorded in ``dest.chunks``, so a rerun after a network
    outage, sleep or reboot only fetches what is missing.
    """
    from concurrent.futures import FIRST_COMPLETED, wait

    with urlopen(Request(url, method="HEAD"), timeout=60) as r:
        size = int(r.headers["Content-Length"])
    if dest.is_file() and dest.stat().st_size == size:
        print(f"{dest} already complete")
        return
    part, log = dest.with_name(dest.name + ".part"), dest.with_name(dest.name + ".chunks")
    done = {int(x) for x in log.read_text().split()} if log.is_file() and part.is_file() else set()
    if not done:
        with open(part, "wb") as f:
            f.truncate(size)
    todo = [i for i in range((size + chunk - 1) // chunk) if i not in done]
    t0, got = time.time(), 0
    print(f"{len(done)} chunks already there, {len(todo)} to fetch ({size / 1e9:.1f} GB total)", flush=True)
    queue = iter(todo)
    k = 0
    tmpdir = Path.home() / ".cache" / f"nuscenes_subset-{os.getpid()}"
    tmpdir.mkdir(parents=True, exist_ok=True)
    with open(part, "r+b") as f, open(log, "a") as lg, ThreadPoolExecutor(workers) as pool:
        running: dict = {}  # a bounded window of chunks in flight

        def get(i: int) -> Path:
            # One curl per chunk into a file: urllib in threads kept ~all downloaded bytes
            # alive (7 GB after 2 min), curl never holds them in this process.
            start, end = i * chunk, min((i + 1) * chunk, size) - 1
            tmp = tmpdir / str(i)
            for attempt in range(40):
                r = subprocess.run(["curl", "-sf", "--max-time", "600", "-r", f"{start}-{end}", "-o", str(tmp), url])
                if r.returncode == 0 and tmp.stat().st_size == end - start + 1:
                    return tmp
                time.sleep(min(60, 2 ** attempt))
            raise IOError(f"chunk {i} failed (curl exit {r.returncode})")

        def submit() -> None:
            i = next(queue, None)
            if i is not None:
                running[pool.submit(get, i)] = i

        for _ in range(2 * workers):
            submit()
        while running:
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for fut in finished:
                i = running.pop(fut)
                tmp = fut.result()
                f.seek(i * chunk)
                with open(tmp, "rb") as src:
                    shutil.copyfileobj(src, f, 1 << 20)
                got += tmp.stat().st_size
                tmp.unlink()
                f.flush()
                lg.write(f"{i}\n")
                lg.flush()
                k += 1
                submit()
                if k % 25 == 0 or k == len(todo):
                    print(f"{len(done) + k}/{len(done) + len(todo)} chunks, "
                          f"{got / (time.time() - t0) / 1e6:.1f} MB/s", flush=True)
    os.replace(part, dest)
    log.unlink()
    tmpdir.rmdir()
    print(f"done -> {dest}")


def iter_table(tgz: Path, table: str, keep=None):
    """Rows of ``<version>/<table>.json`` inside the metadata archive, streamed."""
    import ijson

    with tarfile.open(tgz, "r|*") as tar:
        for m in tar:
            if m.isfile() and Path(m.name).name == f"{table}.json":
                for r in ijson.items(tar.extractfile(m), "item", use_float=True):
                    if keep is None or keep(r):
                        yield r
                return
    raise FileNotFoundError(f"{table}.json not in {tgz}")


def meta_version(tgz: Path) -> str:
    with tarfile.open(tgz, "r|*") as tar:
        for m in tar:
            if m.isfile() and m.name.endswith("/scene.json"):
                return Path(m.name).parent.name
    raise FileNotFoundError(f"no <version>/scene.json in {tgz}")


def nearest_lidar(cam_ts, lidar_ts) -> list[int]:
    """Indices of the LiDAR sweeps the replay pairs with the camera frames (sorted)."""
    lt = np.asarray(lidar_ts)
    return sorted({int(np.argmin(np.abs(lt - t))) for t in cam_ts})


def crop_to_image(pts: np.ndarray, T_cam_lidar: np.ndarray, K: np.ndarray, width: float,
                  height: float, margin: float = MARGIN_PX, min_depth: float = MIN_DEPTH_M) -> np.ndarray:
    """Rows of a raw (N, 5) LiDAR array that project into the image (+ margin); order kept."""
    cam = pts[:, :3].astype(float) @ T_cam_lidar[:3, :3].T + T_cam_lidar[:3, 3]
    z = cam[:, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        uvw = cam @ np.asarray(K, dtype=float).T
        u, v = uvw[:, 0] / z, uvw[:, 1] / z
    keep = ((z > min_depth) & (u >= -margin) & (u <= width + margin)
            & (v >= -margin) & (v <= height + margin))
    return pts[keep]


def dump(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        json.dump(rows, f)


def meta(tgz: Path, out: Path) -> None:
    work = out / ".subset"
    t0 = time.time()
    small = {t: list(iter_table(tgz, t)) for t in SMALL}
    channel = {s["token"]: s["channel"] for s in small["sensor"]}
    cs_channel = {c["token"]: channel[c["sensor_token"]] for c in small["calibrated_sensor"]}
    sds = list(iter_table(tgz, "sample_data",
                          lambda r: cs_channel[r["calibrated_sensor_token"]] in (CAMERA, LIDAR)))
    print(f"{len(sds)} {CAMERA}/{LIDAR} sample_data rows ({time.time() - t0:.0f} s)", flush=True)

    scene_of = {s["token"]: s["scene_token"] for s in small["sample"]}
    by_scene: dict[str, list[dict]] = {}
    for sd in sds:
        by_scene.setdefault(scene_of[sd["sample_token"]], []).append(sd)
    keep, lidar_plan = [], {}
    for rows in by_scene.values():
        rows.sort(key=lambda r: r["timestamp"])
        cams = [r for r in rows if cs_channel[r["calibrated_sensor_token"]] == CAMERA]
        lids = [r for r in rows if cs_channel[r["calibrated_sensor_token"]] == LIDAR]
        if not cams or not lids:
            continue
        near = [lids[i] for i in nearest_lidar([c["timestamp"] for c in cams], [r["timestamp"] for r in lids])]
        keep += cams + near
        # The replay uses the first camera and LiDAR calibration of the scene (static TF).
        geo = {"cam_cs": cams[0]["calibrated_sensor_token"], "lidar_cs": lids[0]["calibrated_sensor_token"],
               "width": cams[0]["width"], "height": cams[0]["height"]}
        lidar_plan.update({r["filename"]: geo for r in near})
    egos = {r["ego_pose_token"] for r in keep}
    ego = list(iter_table(tgz, "ego_pose", lambda r: r["token"] in egos))

    for t, rows in small.items():
        dump(work / f"{t}.json", rows)
    dump(work / "sample_data.json", keep)
    dump(work / "ego_pose.json", ego)
    dump(work / "plan.json", {"version": meta_version(tgz),
                              "camera": [r["filename"] for r in keep if r["filename"] not in lidar_plan],
                              "lidar": lidar_plan})
    print(f"plan: {len(by_scene)} scenes, {len(keep) - len(lidar_plan)} camera + {len(lidar_plan)} LiDAR files "
          f"({time.time() - t0:.0f} s) -> {work}")


def blob(stream, out: Path) -> None:
    work = out / ".subset"
    plan = json.loads((work / "plan.json").read_text())
    cams, lidar = set(plan["camera"]), plan["lidar"]
    cs = {c["token"]: c for c in json.loads((work / "calibrated_sensor.json").read_text())}
    geo_cache: dict[tuple, tuple] = {}
    seen = kept = 0
    raw = stored = 0
    t0 = time.time()
    with tarfile.open(fileobj=stream, mode="r|*") as tar:
        for m in tar:
            seen += 1
            name = m.name.removeprefix("./")
            if not m.isfile() or (name not in cams and name not in lidar):
                continue
            dst = out / name
            data = tar.extractfile(m).read()
            raw += len(data)
            if name in lidar:
                g = lidar[name]
                key = (g["cam_cs"], g["lidar_cs"])
                if key not in geo_cache:
                    c, li = cs[g["cam_cs"]], cs[g["lidar_cs"]]
                    T = (np.linalg.inv(wxyz_transform(c["rotation"], c["translation"]))
                         @ wxyz_transform(li["rotation"], li["translation"]))
                    geo_cache[key] = (T, np.array(c["camera_intrinsic"], dtype=float))
                T, K = geo_cache[key]
                pts = np.frombuffer(data, dtype=np.float32).reshape(-1, 5)
                data = crop_to_image(pts, T, K, g["width"], g["height"]).tobytes()
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_name(dst.name + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, dst)
            stored += len(data)
            kept += 1
            if kept % 2000 == 0:
                print(f"{kept} files kept of {seen} read, {raw / 1e9:.1f} GB -> {stored / 1e9:.1f} GB "
                      f"({time.time() - t0:.0f} s)", flush=True)
    print(f"done: {kept} files kept of {seen} read, {raw / 1e9:.1f} GB -> {stored / 1e9:.1f} GB")


def finalize(tgz: Path, out: Path) -> None:
    work = out / ".subset"
    load = lambda t: json.loads((work / f"{t}.json").read_text())  # noqa: E731
    plan = load("plan")
    small = {t: load(t) for t in SMALL}
    sds = load("sample_data")
    scene_of = {s["token"]: s["scene_token"] for s in small["sample"]}
    missing: set[str] = set()
    for sd in sds:
        if not (out / sd["filename"]).is_file():
            missing.add(scene_of[sd["sample_token"]])
    have = {scene_of[sd["sample_token"]] for sd in sds} - missing
    scenes = [s for s in small["scene"] if s["token"] in have]
    samples = [s for s in small["sample"] if s["scene_token"] in have]
    sample_tokens = {s["token"] for s in samples}
    sds = [sd for sd in sds if sd["sample_token"] in sample_tokens]
    egos = {sd["ego_pose_token"] for sd in sds}
    ann = list(iter_table(tgz, "sample_annotation", lambda r: r["sample_token"] in sample_tokens))
    insts = {a["instance_token"] for a in ann}
    logs = {s["log_token"] for s in scenes}
    meta_dir = out / plan["version"]
    tables = {
        "scene": scenes, "sample": samples, "sample_data": sds,
        "ego_pose": [e for e in load("ego_pose") if e["token"] in egos],
        "sample_annotation": ann,
        "instance": [i for i in small["instance"] if i["token"] in insts],
        "log": [lg for lg in small["log"] if lg["token"] in logs],
        "category": small["category"], "sensor": small["sensor"],
        "calibrated_sensor": small["calibrated_sensor"],
    }
    for t, rows in tables.items():
        dump(meta_dir / f"{t}.json", rows)
    print(f"{len(scenes)} complete scenes ({len(missing)} incomplete or not in the downloaded parts), "
          f"{len(ann)} annotations -> {meta_dir}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download an archive to disk, resumable")
    f.add_argument("url")
    f.add_argument("dest", type=Path)
    for name in ("meta", "blob", "finalize"):
        s = sub.add_parser(name)
        s.add_argument("archive", help="metadata .tgz (meta, finalize) or blob .tgz / '-' for stdin (blob)")
        s.add_argument("--out", type=Path, required=True)
    a = p.parse_args(argv)
    if a.cmd == "fetch":
        fetch(a.url, a.dest)
    elif a.cmd == "meta":
        meta(Path(a.archive), a.out)
    elif a.cmd == "blob":
        if a.archive == "-":
            blob(sys.stdin.buffer, a.out)
        elif a.archive.startswith(("http://", "https://")):
            with io.BufferedReader(RangeReader(a.archive), 1 << 20) as f:
                blob(f, a.out)
        else:
            # tarfile reads in 10 KB pieces; through /mnt/c (9p) that alone is ~3 MB/s.
            with open(a.archive, "rb", buffering=16 << 20) as f:
                blob(f, a.out)
    else:
        finalize(Path(a.archive), a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
