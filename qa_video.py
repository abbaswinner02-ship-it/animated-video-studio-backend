#!/usr/bin/env python3
"""Probe and fully decode a rendered video; write a JSON QA report."""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("video", type=Path)
    ap.add_argument("--report", type=Path, default=Path("qa_report.json"))
    ap.add_argument("--expected-width", type=int, default=1080)
    ap.add_argument("--expected-height", type=int, default=1920)
    ap.add_argument("--expected-fps", type=float, default=30.0)
    args = ap.parse_args()
    checks: dict[str, dict] = {}
    failures: list[str] = []
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        ap.error("FFmpeg and ffprobe must be installed and available on PATH.")
    if not args.video.is_file():
        ap.error(f"Video not found: {args.video}")

    p = run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(args.video)])
    if p.returncode:
        ap.error(f"ffprobe failed: {p.stderr}")
    info = json.loads(p.stdout)
    streams = info.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = info.get("format", {})
    duration = float(fmt.get("duration", 0) or 0)

    def check(name: str, passed: bool, detail: str) -> None:
        checks[name] = {"status": "PASS" if passed else "FAIL", "detail": detail}
        if not passed:
            failures.append(name)

    check("video_stream", v is not None, "Video stream present" if v else "No video stream")
    check("audio_stream", a is not None, "Audio stream present" if a else "No audio stream")
    if v:
        width, height = int(v.get("width", 0)), int(v.get("height", 0))
        codec = v.get("codec_name")
        pix_fmt = v.get("pix_fmt")
        rate = v.get("avg_frame_rate", "0/1")
        try:
            num, den = rate.split("/")
            fps = float(num) / float(den)
        except Exception:
            fps = 0.0
        check("resolution", (width, height) == (args.expected_width, args.expected_height), f"{width}x{height}; expected {args.expected_width}x{args.expected_height}")
        check("frame_rate", abs(fps - args.expected_fps) < 0.05, f"{fps:.3f} fps; expected {args.expected_fps:.3f}")
        check("video_codec", codec == "h264", f"codec={codec}; expected h264")
        check("pixel_format", pix_fmt == "yuv420p", f"pix_fmt={pix_fmt}; expected yuv420p")
    if a:
        check("audio_codec", a.get("codec_name") == "aac", f"codec={a.get('codec_name')}; expected aac")
    check("positive_duration", duration > 0, f"duration={duration:.3f}s")

    decode = run(["ffmpeg", "-v", "error", "-i", str(args.video), "-f", "null", "-"])
    check("full_decode", decode.returncode == 0, "Full decode succeeded" if decode.returncode == 0 else decode.stderr[-3000:])

    report = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file": str(args.video.resolve()),
        "duration_seconds": duration,
        "automated_status": "FAIL" if failures else "PASS",
        "visual_review": "PENDING",
        "checks": checks,
        "failures": failures,
        "limitations": ["This automated check does not inspect visual continuity, black frames, character consistency, subtitle readability, factual accuracy, or subjective audio quality."],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if failures else 0

if __name__ == "__main__":
    raise SystemExit(main())
