#!/usr/bin/env python3
"""Assemble scene clips with narration, optional ducked music and burned captions."""
from __future__ import annotations
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def run(cmd: list[str]) -> None:
    p = subprocess.run(cmd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(f"Command failed ({p.returncode}): {' '.join(cmd)}\n{p.stderr[-6000:]}")


def probe_duration(path: Path) -> float:
    p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode:
        raise RuntimeError(f"ffprobe failed for {path}: {p.stderr}")
    try:
        return float(p.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"Could not read duration for {path}") from exc


def filter_path(path: Path) -> str:
    # Escape characters meaningful to the FFmpeg filter parser.
    return str(path.resolve()).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,").replace("[", "\\[").replace("]", "\\]")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", required=True, type=Path, help="Project JSON conforming to schemas/project.schema.json")
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--keep-intermediates", action="store_true")
    args = ap.parse_args()
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        ap.error("FFmpeg and ffprobe must be installed and available on PATH.")
    if not args.project.is_file():
        ap.error(f"Project JSON not found: {args.project}")
    data = json.loads(args.project.read_text(encoding="utf-8"))
    base = args.project.resolve().parent

    def resolve(value: str) -> Path:
        p = Path(value)
        return p if p.is_absolute() else base / p

    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        ap.error("Project must include at least one scene.")
    voice = resolve(data.get("voiceover", ""))
    if not voice.is_file():
        ap.error(f"Narration audio is missing: {voice}")
    music = resolve(data["music"]) if data.get("music") else None
    if music and not music.is_file():
        ap.error(f"Music file is missing: {music}")
    srt = resolve(data["captions_srt"]) if data.get("captions_srt") else None
    if srt and not srt.is_file():
        ap.error(f"SRT file is missing: {srt}")

    voice_duration = probe_duration(voice)
    total_scene = sum(float(scene["duration"]) for scene in scenes)
    if abs(total_scene - voice_duration) > 1.0:
        ap.error(f"Scene timeline totals {total_scene:.2f}s but narration is {voice_duration:.2f}s. Re-time scenes against the actual narration before rendering.")

    width, height, fps = int(data.get("width", 1080)), int(data.get("height", 1920)), int(data.get("fps", 30))
    if (width, height, fps) != (1080, 1920, 30):
        ap.error("This starter renderer currently targets 1080x1920 at 30 fps.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp_ctx = tempfile.TemporaryDirectory(prefix="animated-video-studio-")
    temp_dir = Path(temp_ctx.name)
    normalized: list[Path] = []
    try:
        for i, scene in enumerate(scenes, start=1):
            src = resolve(scene["file"])
            duration = float(scene["duration"])
            if not src.is_file():
                raise RuntimeError(f"Scene {i} video is missing: {src}")
            out = temp_dir / f"scene_{i:03d}.mp4"
            vf = f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps={fps},format=yuv420p,tpad=stop_mode=clone:stop_duration={duration:.4f}"
            run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-vf", vf, "-an", "-t", f"{duration:.4f}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", str(out)])
            normalized.append(out)

        concat_file = temp_dir / "concat.txt"
        concat_file.write_text("".join(f"file '{p.as_posix()}'\n" for p in normalized), encoding="utf-8")
        silent_video = temp_dir / "picture.mp4"
        run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat_file), "-c", "copy", str(silent_video)])

        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(silent_video), "-i", str(voice)]
        if music:
            cmd += ["-stream_loop", "-1", "-i", str(music)]
            gain = float(data.get("music_gain", 0.18))
            if not 0 <= gain <= 1:
                ap.error("music_gain must be between 0 and 1")
            audio_filter = f"[2:a]volume={gain:.4f}[m];[m][1:a]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=300[duck];[1:a][duck]amix=inputs=2:duration=first:dropout_transition=2,loudnorm=I=-14:TP=-1.0:LRA=11[a]"
        else:
            audio_filter = "[1:a]loudnorm=I=-14:TP=-1.0:LRA=11[a]"
        if srt:
            vf = f"subtitles='{filter_path(srt)}':force_style='FontName=Arial,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H00101010,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=290'"
            cmd += ["-vf", vf]
        cmd += ["-filter_complex", audio_filter, "-map", "0:v:0", "-map", "[a]", "-t", f"{voice_duration:.3f}", "-r", str(fps), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(args.output)]
        run(cmd)
        print(f"Rendered: {args.output.resolve()}")
        print(f"Narration: {voice_duration:.2f}s; scene timeline: {total_scene:.2f}s")
    finally:
        if args.keep_intermediates:
            keep = args.output.parent / (args.output.stem + "_intermediates")
            if keep.exists():
                shutil.rmtree(keep)
            shutil.copytree(temp_dir, keep)
            print(f"Intermediates retained at: {keep}")
        temp_ctx.cleanup()
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, OSError, KeyError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(2)
