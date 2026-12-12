"""Measure cold starts to visible text on the default light forum list."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

import numpy as np


def run(*args):
    return subprocess.check_output(list(map(str, args)), timeout=25)


def adb(*args):
    return run("adb", *args).decode("utf8", errors="replace")


def trace_clip(path, start_ms):
    def decode(*args):
        return run("ffmpeg", "-loglevel", "error", "-i", path, "-vsync", "0", *args, "-")

    data = decode("-map", "0:2", "-f", "data")
    if not data.startswith(b"#VV1NSC0PET1ME2#"):
        raise ValueError("Requires Android screenrecord Winscope v2 timestamps")
    offset = np.frombuffer(data[20:28], "<u8")[0]
    times = (np.frombuffer(data[32:], "<u8") + offset) / 1e6 - start_ms
    video = decode("-pix_fmt", "gray", "-f", "rawvideo")
    frames = np.frombuffer(video, np.uint8).reshape(-1, 800, 368)
    if len(frames) != len(times):
        raise ValueError("Frame and timestamp counts differ")

    # Ignore the status bar, title, and left edge of the launch animation.
    region = frames[:, 108:508, 26:83].astype("i")
    contrast = (np.abs(np.diff(region, axis=1)) > 55).sum(axis=(1, 2))
    light = region.mean(axis=(1, 2)) > 212

    def first(count):
        ok = (times > 240) & light & (contrast >= count)
        indices = np.where(ok[:-2] & ok[1:-1] & ok[2:])[0]
        return int(round(times[indices[0]])) if indices.size else None

    return first(600), first(1500)


def measure(activity):
    package = activity.split("/")[0]
    remote = "/data/local/tmp/ox-" + uuid.uuid4().hex + ".mp4"
    with tempfile.TemporaryDirectory() as temp:
        clip = Path(temp) / "screen.mp4"
        try:
            log = adb("shell", f"am force-stop {package}; sleep .5; "
                      f"screenrecord --time-limit 2 --size 368x800 {remote} & "
                      f"sleep .55; date +%s%3N; am start -W -n {activity}; wait")
            if "COLD" not in log:
                raise RuntimeError("Android did not report a cold start")
            t0 = int(re.search(r"(?m)^([0-9]{13})", log)[1])
            total = int(re.search(r"TotalTime: (\d+)", log)[1])
            adb("pull", remote, clip)
        finally:
            adb("shell", "rm", remote)
        visible, readable = trace_clip(clip, t0)

    pid = adb("shell", "pidof", package).strip().split()[0]
    logs = adb("logcat", "-d", "--pid=" + pid, "-v", "epoch")

    def when(keyword):
        for line in logs.splitlines():
            if keyword in line:
                return round(float(line.split()[0]) * 1000) - t0
        return None

    return dict(total=total, visible=visible, readable=readable, init=when("init application."),
                version=when("Version check - old:"), activity=when("StageActivity onCreate called"),
                stage=when("OnWindowStageCreated begin"), reuse="Reusing verified" in logs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("activity", help="Android component (package/activity)")
    parser.add_argument("output", type=Path, help="Append measurements to this JSON Lines file")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.]+/[A-Za-z0-9_.]+", args.activity) or args.runs < 1:
        parser.error("Expected a package/activity and a positive run count")
    with args.output.open("a", encoding="utf-8") as out:
        for _ in range(args.runs):
            result = measure(args.activity)
            print(result, flush=True)
            print(json.dumps(result), file=out, flush=True)
            if result["visible"] is None:
                raise RuntimeError("Check the foreground page, theme and capture area")
            time.sleep(.45)


if __name__ == "__main__":
    main()
