"""Generate narration separately so voice dependencies stay portable across machines."""
import asyncio
import io
import json
import math
import os
from pathlib import Path
import shutil
import sys
import wave

import pipeline as edit
from install_male_voice import MALE_MODEL, install as install_male_model

# Use the same API client as the standalone video factory.
sys.path.append(str(edit.HERE.parent / "video-factory" / "scripts"))
import voice_ai_tts as tts

DEFAULT_GENDER = "male"
VOICES = {
    "female": ("vi_VN-vais1000-medium.onnx", None, 1.0),
    "male": (MALE_MODEL, 2, 1.2),  # Quang Huy, northern Vietnamese
}


def cloud_config():
    local = tts.load_env(edit.HERE / ".env")
    provider = tts.env_value(local, "PBAI_TTS_PROVIDER", "piper").lower()
    if provider in ("", "piper"):
        return {}
    if provider != "giongai":
        raise ValueError("Đặt PBAI_TTS_PROVIDER thành piper hoặc giongai.")
    names = ("GIONGAI_API_KEY", "GIONGAI_BASE_URL", "GIONGAI_PROVIDER", "GIONGAI_VOICE_ID",
             "GIONGAI_MODEL_ID", "GIONGAI_LANGUAGE_CODE", "VOICE_API_SPEED")
    config = {name: value for name in names if (value := tts.env_value(local, name))}
    if not config.get("GIONGAI_API_KEY"):
        raise ValueError("Thêm GIONGAI_API_KEY để dùng GiongAI hoặc chọn PBAI_TTS_PROVIDER=piper.")
    return config


def cloud_voice(config, gender):
    options = tts.voice_options(config, giongai=True)
    if gender == "female" and options["provider"] == "elevenlabs" and not config.get("GIONGAI_VOICE_ID"):
        options["voice_id"] = "EXAVITQu4vr4xnSDxMaL"
    return options


def _has_complete_ditto(runtime: Path) -> bool:
    py = runtime / "ditto-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    ditto = runtime / "ditto"
    cfg = ditto / "checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl"
    hubert = ditto / "checkpoints/ditto_pytorch/aux_models/hubert_streaming_fix_kv.onnx"
    decoder = ditto / "checkpoints/ditto_pytorch/models/decoder.pth"
    return (
        py.is_file()
        and (ditto / "inference.py").is_file()
        and cfg.is_file()
        and cfg.stat().st_size >= 8192
        and hubert.is_file()
        and hubert.stat().st_size >= 1_000_000_000
        and decoder.is_file()
        and decoder.stat().st_size >= 100_000_000
    )


def presenter_runtime():
    settings = tts.load_env(edit.HERE / ".env")
    explicit = tts.env_value(settings, "PBAI_PRESENTER_RUNTIME")
    if explicit:
        return Path(explicit).expanduser().resolve()
    portable = (edit.HERE / "models" / "presenter-runtime").resolve()
    if _has_complete_ditto(portable):
        return portable
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        legacy = (Path(local_app) / "PhongBanAI" / "presenter-runtime").resolve()
        if _has_complete_ditto(legacy):
            return legacy
    portable.mkdir(parents=True, exist_ok=True)
    return portable


def _shared_piper_dirs():
    home = Path.home()
    dirs = [
        home / "openclaw" / "media" / "piper",
        *[p / "media" / "piper" for p in sorted(home.glob(".openclaw-member-*"))],
        home / ".openclaw" / "media" / "piper",
    ]
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        la = Path(local_app)
        dirs.extend([
            la / "EmTroLy" / "Apps" / "openmontage-video" / "models" / "piper",
            la / "PhongBanAI" / "presenter-runtime",
        ])
    return dirs


def model_path(runtime, gender):
    return Path(runtime) / VOICES[gender][0]


def model_ready(runtime, gender):
    model = model_path(runtime, gender)
    return model.is_file() and model.with_suffix(".onnx.json").is_file()


def require_model(runtime, gender):
    runtime = Path(runtime)
    runtime.mkdir(parents=True, exist_ok=True)
    if not model_ready(runtime, gender):
        fname = VOICES[gender][0]
        for shared_dir in _shared_piper_dirs():
            src_onnx = shared_dir / fname
            src_json = shared_dir / (fname + ".json")
            if src_onnx.is_file() and src_json.is_file():
                shutil.copy2(src_onnx, runtime / fname)
                shutil.copy2(src_json, runtime / (fname + ".json"))
                break
    if not model_ready(runtime, gender):
        if gender == "male":
            install_male_model(runtime)
        else:
            raise FileNotFoundError("female-piper-missing")
    return model_path(runtime, gender)


def pause_after(line):
    ending = line.rstrip(' ”’"»)')
    if ending.endswith((".", "!", "?", "…")):
        return .20
    if ending.endswith((";", ":")):
        return .15
    return .09


def fit_timing(speech, requested):
    """Keep articulation near its natural rate; finish when the script does."""
    tail = .28
    speed = max(.88, min(1.20, speech/(requested-tail))) if requested else 1.0
    needed = speech/speed + tail
    seconds = requested if requested and abs(needed-requested) < .001 else math.ceil(needed*25)/25
    if seconds > 60:
        raise ValueError("Lời thoại đọc tự nhiên vượt 60 giây. Anh rút ngắn kịch bản rồi thử lại.")
    return speed, max(4.0, seconds)


def giongai_reader(work, config, gender):
    mp3, wav = work / "line.mp3", work / "line.wav"
    options = cloud_voice(config, gender)

    def frames(line):
        tts.synthesize(line, mp3, None, config, **options, poll_interval=2)
        edit.run([edit.tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", str(mp3),
                  "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], timeout=60)
        with wave.open(str(wav), "rb") as source:
            return source.readframes(source.getnframes())
    return 16000, frames


def _edge_female_reader(work):
    import edge_tts

    mp3, wav = work / "edge-line.mp3", work / "edge-line.wav"

    async def _save(text: str):
        comm = edge_tts.Communicate(text=text, voice="vi-VN-HoaiMyNeural", rate="+2%")
        await comm.save(str(mp3))

    def frames(line):
        asyncio.run(_save(line))
        edit.run([edit.tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", str(mp3),
                  "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], timeout=60)
        with wave.open(str(wav), "rb") as source:
            return source.readframes(source.getnframes())
    return 16000, frames


def piper_reader(runtime, gender, work=None):
    runtime = Path(runtime)
    try:
        model = require_model(runtime, gender)
    except FileNotFoundError:
        if gender == "female" and work is not None:
            try:
                import edge_tts  # noqa: F401
                return _edge_female_reader(work)
            except Exception:
                pass
        gender = "male"
        model = require_model(runtime, gender)

    voice_deps = runtime / "voice-deps"
    if voice_deps.is_dir() and str(voice_deps) not in sys.path:
        sys.path.append(str(voice_deps))
    try:
        from piper import PiperVoice, SynthesisConfig
    except ImportError as error:
        raise ValueError("Máy chưa có thư viện Piper. Cài lại Video Người Dẫn AI trong Kho ứng dụng rồi thử lại.") from error

    _, speaker, length_scale = VOICES[gender]
    voice = PiperVoice.load(str(model))
    syn_config = SynthesisConfig(speaker_id=speaker, length_scale=length_scale)

    def frames(line):
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            voice.synthesize_wav(line, wav, syn_config=syn_config)
        buffer.seek(0)
        with wave.open(buffer, "rb") as wav:
            return wav.readframes(wav.getnframes())
    return voice.config.sample_rate, frames


def synthesize(runtime, work, seconds, gender=DEFAULT_GENDER):
    config = cloud_config()
    if config.get("GIONGAI_API_KEY"):
        rate, frames = giongai_reader(work, config, gender)
    else:
        rate, frames = piper_reader(runtime, gender, work=work)
    lines = json.loads((work/"lines.json").read_text(encoding="utf-8-sig"))
    spans = []
    with wave.open(str(work/"voice-raw.wav"), "wb") as dest:
        dest.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        for index, line in enumerate(lines):
            gap = pause_after(lines[index-1]) if index else .06
            dest.writeframes(bytes(round(gap*rate)*2))
            start = dest.tell()
            dest.writeframes(frames(line))
            spans.append((start/rate, dest.tell()/rate))
        speech = dest.tell()/rate
    speed, seconds = fit_timing(speech, seconds)
    edit.run([edit.tool("ffmpeg"), "-y", "-v", "error", "-nostdin", "-i", str(work/"voice-raw.wav"),
              "-af", f"atempo={speed:.8f},apad", "-t", str(seconds), "-ac", "1", "-ar", "16000",
              "-c:a", "pcm_s16le", str(work/"voice.wav")], timeout=60)
    return {"seconds": seconds, "cuts": [[round(a/speed, 3), round(b/speed, 3)] for a,b in spans]}


if __name__ == "__main__":
    try:
        print(json.dumps(synthesize(Path(sys.argv[1]), Path(sys.argv[2]), float(sys.argv[3]),
                                    sys.argv[4] if len(sys.argv) > 4 else DEFAULT_GENDER)))
    except (ImportError, OSError, ValueError, tts.VoiceAPIError) as e:
        raise SystemExit(str(e)) from None
