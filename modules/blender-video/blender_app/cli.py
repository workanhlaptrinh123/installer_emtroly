#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def blender_exe() -> str:
    explicit = os.environ.get("BLENDER_EXE", "").strip()
    candidates = [explicit, shutil.which("blender"), shutil.which("blender.exe"),
                  r"C:\Program Files\Blender Foundation\Blender 4.3\blender.exe",
                  r"C:\Program Files\Blender Foundation\Blender 4.2\blender.exe"]
    for value in candidates:
        if value and Path(value).is_file(): return value
    raise RuntimeError("Không tìm thấy Blender. Cài Blender LTS hoặc đặt biến BLENDER_EXE.")

def render(input_video: Path, output: Path, duration: float) -> None:
    if not input_video.is_file(): raise FileNotFoundError(input_video)
    script = ROOT / "renderer.py"
    cmd = [blender_exe(), "--background", "--python", str(script), "--",
           "--input", str(input_video), "--output", str(output), "--duration", str(duration)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if proc.returncode: raise RuntimeError((proc.stdout + "\n" + proc.stderr)[-4000:])
    if not output.is_file() or output.stat().st_size < 1024: raise RuntimeError("Blender không tạo được file MP4.")

def main() -> int:
    p = argparse.ArgumentParser(description="Render video học lập trình bằng Blender")
    p.add_argument("--input-video", required=True)
    p.add_argument("--output", default="blender-video-output.mp4")
    p.add_argument("--duration", type=float, default=10.0)
    args = p.parse_args()
    render(Path(args.input_video).expanduser().resolve(), Path(args.output).expanduser().resolve(), max(1.0, min(args.duration, 120.0)))
    print(json.dumps({"ok": True, "output": str(Path(args.output).resolve()), "duration": args.duration}, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())
