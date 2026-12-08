#!/usr/bin/env python3
"""Local Vietnamese Speech-to-Text helper for Zalo Voice Notes (`zalo-voice-stt`).

Auto-discovers any local Python environment containing `faster_whisper` (e.g. bundled EmTroLy
video/audio venvs or user Python) so zero paid STT API keys are required.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def has_faster_whisper() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def discover_whisper_python() -> str | None:
    if has_faster_whisper():
        return sys.executable

    candidates: list[Path] = []
    home = Path.home()
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        apps_dir = local_app / "EmTroLy" / "Apps"
        candidates.extend([
            apps_dir / "mc-video" / "raw-editor" / ".venv" / "Scripts" / "python.exe",
            apps_dir / "openmontage-video" / ".venv" / "Scripts" / "python.exe",
            apps_dir / "video-factory" / ".venv" / "Scripts" / "python.exe",
        ])
    else:
        for base in (
            home / ".local" / "share" / "installer_emtroly" / "apps",
            Path("/opt/emtroly/apps"),
            Path("/root/Apps"),
        ):
            candidates.extend([
                base / "mc-video" / "raw-editor" / ".venv" / "bin" / "python",
                base / "openmontage-video" / ".venv" / "bin" / "python",
                base / "video-factory" / ".venv" / "bin" / "python",
                Path("/opt/shared-stt/.venv/bin/python"),
            ])

    for cand in candidates:
        if not cand.is_file():
            continue
        try:
            probe = subprocess.run(
                [str(cand), "-c", "import faster_whisper; print('OK')"],
                capture_output=True,
                text=True,
                timeout=8,
            )
            if probe.returncode == 0 and "OK" in (probe.stdout or ""):
                return str(cand)
        except Exception:
            continue
    return None


def ensure_ffmpeg_in_path() -> None:
    if os.name != "nt":
        dep_root = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
        if dep_root.is_dir():
            for ff_dir in sorted(dep_root.glob("ffmpeg*"), reverse=True):
                for bin_cand in (ff_dir / "bin", ff_dir):
                    if (bin_cand / "ffmpeg").is_file():
                        os.environ["PATH"] = str(bin_cand) + os.pathsep + os.environ.get("PATH", "")
                        return
        return
    local_app = os.environ.get("LOCALAPPDATA", "")
    if not local_app:
        return
    winget_pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
    if winget_pkgs.is_dir():
        for ff in sorted(winget_pkgs.glob("Gyan.FFmpeg*/ffmpeg-*/bin"), reverse=True):
            if (ff / "ffmpeg.exe").is_file():
                os.environ["PATH"] = str(ff) + os.pathsep + os.environ.get("PATH", "")
                break


def download_audio(url: str, dst: Path) -> None:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://chat.zalo.me/",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = resp.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("Voice note vượt quá giới hạn 20MB.")
    if len(data) < 32:
        raise ValueError("Dữ liệu voice note rỗng.")
    dst.write_bytes(data)


def convert_to_wav_if_needed(src: Path, dst_wav: Path) -> Path:
    ensure_ffmpeg_in_path()
    try:
        proc = subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ar", "16000", "-ac", "1", str(dst_wav)],
            capture_output=True,
            timeout=15,
        )
        if proc.returncode == 0 and dst_wav.is_file() and dst_wav.stat().st_size > 64:
            return dst_wav
    except Exception:
        pass
    return src


def transcribe_with_faster_whisper(audio_path: Path, model_name: str, language: str) -> str:
    from faster_whisper import WhisperModel  # type: ignore

    cache_root = Path(os.environ.get("EMTROLY_WHISPER_CACHE") or (Path.home() / ".cache" / "emtroly-whisper"))
    cache_root.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(model_name, device="cpu", compute_type="int8", download_root=str(cache_root))
    segments, _ = model.transcribe(
        str(audio_path),
        language=language or "vi",
        beam_size=2,
        vad_filter=True,
    )
    parts = [seg.text.strip() for seg in segments if seg.text and seg.text.strip()]
    return " ".join(parts).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Transcribe Zalo voice note locally with faster-whisper.")
    parser.add_argument("--url", default="")
    parser.add_argument("--file", default="")
    parser.add_argument("--model", default=os.environ.get("EMTROLY_ZALO_WHISPER_MODEL", "base"))
    parser.add_argument("--language", default="vi")
    parser.add_argument("--delegated", action="store_true")
    args = parser.parse_args()

    # Optional test stub hook for deterministic offline unit tests
    stub_text = os.environ.get("EMTROLY_ZALO_STT_STUB_TEXT", "").strip()
    if stub_text:
        print(json.dumps({"ok": True, "text": stub_text, "engine": "stub"}, ensure_ascii=False))
        return 0

    if not args.delegated and not has_faster_whisper():
        alt_py = discover_whisper_python()
        if not alt_py:
            print(json.dumps({"ok": False, "error": "faster_whisper_not_installed"}, ensure_ascii=False))
            return 0
        cmd = [alt_py, "-X", "utf8", str(Path(__file__).resolve()), "--delegated", "--model", args.model, "--language", args.language]
        if args.url:
            cmd.extend(["--url", args.url])
        if args.file:
            cmd.extend(["--file", args.file])
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=40)
        out = (proc.stdout or "").strip()
        if out:
            print(out.splitlines()[-1])
            return 0
        print(json.dumps({"ok": False, "error": (proc.stderr or "delegated_stt_failed").strip()[:240]}, ensure_ascii=False))
        return 0

    with tempfile.TemporaryDirectory(prefix="zalo-voice-stt-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        try:
            if args.file:
                raw_audio = Path(args.file).resolve()
                if not raw_audio.is_file():
                    raise FileNotFoundError("Không tìm thấy file voice cục bộ.")
            elif args.url:
                if not args.url.startswith(("https://", "http://")):
                    raise ValueError("URL voice không hợp lệ.")
                raw_audio = tmp_dir / "voice.aac"
                download_audio(args.url, raw_audio)
            else:
                raise ValueError("Thiếu --url hoặc --file.")

            ready_audio = convert_to_wav_if_needed(raw_audio, tmp_dir / "voice_16k.wav")
            text = transcribe_with_faster_whisper(ready_audio, args.model, args.language)
            print(json.dumps({"ok": bool(text), "text": text, "engine": f"faster-whisper:{args.model}"}, ensure_ascii=False))
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)[:240]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
