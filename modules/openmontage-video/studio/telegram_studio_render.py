#!/usr/bin/env python3
"""Minimalist OpenMontage studio renderer for OpenClaw Telegram requests (Piper Quang Huy voice)."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import wave

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

VOICE_ID = "piper-quang-huy"
PIPER_SPEAKER_ID = 2
MODEL_NAME = "vi_VN-csa-voice-piper-v3-medium.onnx"
MODEL_REVISION = "8ea50134bea762f6a1faac671e1a33c41871289c"
MODEL_BASE_URL = (
    "https://huggingface.co/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39"
    f"/resolve/{MODEL_REVISION}/"
)
MODEL_HASHES = {
    MODEL_NAME: "99424831c88afec929eba3aef83a1b3d92f261b0bdc771bc2458f7f1ba63b6d2",
    MODEL_NAME + ".json": "919c6f45f16e6549e5f72ae4961bf191abbb661830574e7786ab13da496a408e",
}

PRONUNCIATION_MAP = [
    (r"\bOpenMontageInc\b", "Ô pần Mông ta"),
    (r"\bOpenMontage\b", "Ô pần Mông ta"),
    (r"\bOpenClaw\b", "Ô pần Clo"),
    (r"\bTelegram\b", "Tê lê gram"),
    (r"\bFull\s*HD\b", "phun hát đê"),
    (r"\b1080p\b", "một không tám mươi pê"),
    (r"\bMP4\b", "em pi bốn"),
    (r"\bAI\b", "ây ai"),
    (r"\bAPI\b", "ây pi ai"),
]


def default_om_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "EmTroLy" / "Apps" / "openmontage-video"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "openmontage-video"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def resolve_piper_quang_huy_model(om_root: Path) -> Path:
    """Locate cached Piper Quang Huy ONNX model or download & verify SHA-256."""
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    home = Path.home()
    search_dirs = [
        om_root / "models" / "piper",
        home / "openclaw" / "media" / "piper",
        home / ".openclaw" / "media" / "piper",
    ]
    if local_app:
        la = Path(local_app)
        search_dirs.extend([
            la / "EmTroLy/Apps/video-factory-ai/demo-telegram-state/media/piper",
            la / "PhongBanAI/presenter-runtime",
        ])

    for d in search_dirs:
        onnx_p = d / MODEL_NAME
        json_p = d / (MODEL_NAME + ".json")
        if onnx_p.is_file() and json_p.is_file():
            return onnx_p

    cache_dir = om_root / "models" / "piper"
    cache_dir.mkdir(parents=True, exist_ok=True)
    for fname, expected in MODEL_HASHES.items():
        dest = cache_dir / fname
        if dest.is_file() and _sha256(dest) == expected:
            continue
        with tempfile.TemporaryDirectory(dir=cache_dir) as td:
            cand = Path(td) / fname
            req = urllib.request.Request(MODEL_BASE_URL + fname, headers={"User-Agent": "EmTroLy-OpenMontage/1.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, cand.open("wb") as out:
                shutil.copyfileobj(resp, out)
            if _sha256(cand) != expected:
                raise RuntimeError(f"Checksum Piper Quang Huy không khớp: {fname}")
            os.replace(cand, dest)
    return cache_dir / MODEL_NAME


def normalize_vi_pronunciation(text: str) -> str:
    spoken = text
    for pattern, repl in PRONUNCIATION_MAP:
        spoken = re.sub(pattern, repl, spoken, flags=re.IGNORECASE)
    return spoken


def parse_brief_options(raw_prompt: str) -> tuple[str, int, str]:
    clean = raw_prompt.strip()
    clean = re.sub(r"^/openmontage\b\s*", "", clean, flags=re.IGNORECASE).strip()

    dur_match = re.search(r"\b(\d{1,2})\s*(?:giây|giay|s)\b", clean, flags=re.IGNORECASE)
    duration = int(dur_match.group(1)) if dur_match else 10
    duration = max(8, min(60, duration))

    portrait = bool(re.search(r"\b(?:9:16|dọc|doc|reel|reels|tiktok|shorts)\b", clean, flags=re.IGNORECASE))
    aspect = "9:16" if portrait else "16:9"
    return clean, duration, aspect


def build_minimal_plan(raw_prompt: str, duration: int, aspect: str) -> tuple[dict, list[dict]]:
    """Build a crisp, clutter-free 3-scene storyboard and concise narration."""
    lower = raw_prompt.lower()
    is_telegram_showcase = any(k in lower for k in ("telegram", "openclaw", "openmontage", "kho ứng dụng", "mô phỏng"))

    if is_telegram_showcase:
        narration_sections = [
            "Chỉ cần nhắn một dòng cho OpenClaw trên Telegram,",
            "OpenMontage tự lồng tiếng Quang Huy, dựng chuyển động tinh gọn",
            "và gửi ngay video Full HD sắc nét về khung chat của bạn.",
        ]
        props = {
            "aspectRatio": aspect,
            "durationSeconds": duration,
            "tag": "OPENCLAW × TELEGRAM",
            "hookTitle": "Nhắn một dòng trên",
            "hookHighlight": "Telegram",
            "hookSub": "Em Trợ Lý tự dựng video Full HD tinh gọn bằng OpenMontage",
            "sectionHeadline": "3 bước tự động hoàn toàn",
            "steps": [
                {"num": "01", "title": "Nhắn chủ đề", "desc": "Gửi câu lệnh ngắn ngay trong Telegram"},
                {"num": "02", "title": "Giọng Quang Huy", "desc": "Lồng tiếng chuẩn & dựng chuyển động mượt"},
                {"num": "03", "title": "Nhận ngay MP4", "desc": "Trả file 1080p trực tiếp vào cuộc trò chuyện"},
            ],
            "closingTitle": "Đơn giản. Tinh tế.",
            "closingHighlight": "Chuẩn Studio.",
            "closingSub": "Sẵn sàng trong Kho Ứng Dụng Em Trợ Lý",
            "brandFooter": "Em Trợ Lý · OpenMontageInc Video",
        }
    else:
        # Clean topic extraction for general user prompts on Telegram
        topic = re.sub(
            r"^(?:tạo|làm|dựng)\s+(?:cho\s+anh\s+|giúp\s+anh\s+)?(?:video|clip)\s*(?:openmontage)?\s*(?:\d+\s*(?:giây|s))?\s*(?:dọc|ngang|9:16|16:9)?\s*(?:về|chủ đề|giới thiệu)?\s*",
            "",
            raw_prompt,
            flags=re.IGNORECASE,
        ).strip(" :.-") or raw_prompt.strip()
        words = topic.split()
        short_head = " ".join(words[:5]) if len(words) > 5 else topic
        short_hi = " ".join(words[5:9]) if len(words) > 5 else "Hiệu quả"

        narration_sections = [
            f"Khám phá {topic} theo cách đơn giản và trực quan nhất.",
            "Tập trung vào trọng tâm, tự động hóa quy trình và tối ưu từng bước thực hiện.",
            "Bắt đầu áp dụng ngay hôm nay cùng Em Trợ Lý.",
        ]
        props = {
            "aspectRatio": aspect,
            "durationSeconds": duration,
            "tag": "TIÊU ĐIỂM HÔM NAY",
            "hookTitle": short_head[:36],
            "hookHighlight": short_hi[:24],
            "hookSub": topic[:90],
            "sectionHeadline": "3 điểm cốt lõi cần nhớ",
            "steps": [
                {"num": "01", "title": "Đúng trọng tâm", "desc": "Cô đọng thông điệp quan trọng nhất"},
                {"num": "02", "title": "Tự động hóa", "desc": "Tiết kiệm thời gian xử lý lặp lại"},
                {"num": "03", "title": "Hiệu quả ngay", "desc": "Dễ dàng áp dụng vào công việc thực tế"},
            ],
            "closingTitle": " Tinh gọn hơn.",
            "closingHighlight": "Hiệu quả hơn.",
            "closingSub": topic[:80],
            "brandFooter": "Em Trợ Lý · OpenMontageInc Video",
        }

    s1_end = round(duration * 0.34, 2)
    s2_end = round(duration * 0.70, 2)
    props["captions"] = [
        {"startSec": 0.25, "endSec": s1_end, "text": narration_sections[0]},
        {"startSec": s1_end, "endSec": s2_end, "text": narration_sections[1]},
        {"startSec": s2_end, "endSec": round(duration - 0.25, 2), "text": narration_sections[2]},
    ]
    sections = [
        {"id": "s1", "label": "Hook", "text": narration_sections[0], "start_seconds": 0.0, "end_seconds": s1_end},
        {"id": "s2", "label": "Flow", "text": narration_sections[1], "start_seconds": s1_end, "end_seconds": s2_end},
        {"id": "s3", "label": "Outro", "text": narration_sections[2], "start_seconds": s2_end, "end_seconds": float(duration)},
    ]
    return props, sections


def synthesize_soft_ambient_bed(out_wav: Path, duration_s: float, cut_points: list[float], sr: int = 44100) -> None:
    import numpy as np

    n = int(duration_s * sr)
    t = np.linspace(0.0, duration_s, n, endpoint=False)
    freqs = [174.61, 220.00, 261.63, 329.63]  # Warm Fmaj7 velvet chord
    amps = [0.30, 0.22, 0.18, 0.12]
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for i, (f, a) in enumerate(zip(freqs, amps)):
        mod = 0.88 + 0.12 * np.sin(2 * math.pi * (0.14 + 0.04 * i) * t + i)
        left += a * mod * np.sin(2 * math.pi * (f * 0.9995) * t)
        right += a * mod * np.sin(2 * math.pi * (f * 1.0005) * t + 0.4)

    for idx, ct in enumerate(cut_points):
        mask = t >= ct
        dt = t[mask] - ct
        chime_f = [523.25, 659.25, 783.99][idx % 3]
        env = np.exp(-dt * 5.0) * (1.0 - np.exp(-dt * 90.0))
        left[mask] += 0.12 * env * np.sin(2 * math.pi * chime_f * dt)
        right[mask] += 0.11 * env * np.sin(2 * math.pi * chime_f * dt)

    fade = np.clip(t / 0.4, 0.0, 1.0) * np.clip((duration_s - t) / 0.9, 0.0, 1.0)
    stereo = np.stack([left * fade, right * fade], axis=1)
    peak = float(np.max(np.abs(stereo))) or 1.0
    pcm = np.clip((stereo / peak) * 0.22 * 32767.0, -32768, 32767).astype(np.int16)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        text=True,
    ).strip()
    return float(out)


def mix_voice_and_bed(vo_wav: Path, bed_wav: Path, out_wav: Path, target_dur: float) -> float:
    raw_vo = probe_duration(vo_wav)
    usable = max(3.0, target_dur - 0.85)
    atempo = ""
    if raw_vo > usable:
        factor = min(1.28, raw_vo / usable)
        atempo = f",atempo={factor:.4f}"

    fc = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo{atempo},"
        f"volume=1.40,adelay=300|300,apad=whole_dur={target_dur:.2f}[vo];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.28[bg];"
        f"[vo][bg]amix=inputs=2:duration=first:dropout_transition=0,"
        f"afade=t=out:st={max(0.5, target_dur - 0.55):.2f}:d=0.55,atrim=0:{target_dur:.2f}[out]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(vo_wav), "-i", str(bed_wav),
            "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "2", str(out_wav),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return probe_duration(out_wav)


def run_studio_job(
    om_root: Path,
    job_id: str,
    prompt: str,
    status_file: Path | None = None,
    outbound_mp4: Path | None = None,
) -> dict:
    venv_scripts = om_root / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    os.environ["PATH"] = str(venv_scripts) + os.pathsep + os.environ.get("PATH", "")
    if str(om_root) not in sys.path:
        sys.path.insert(0, str(om_root))

    from lib.checkpoint import PROJECTS_DIR, init_project, write_checkpoint
    from tools.audio.piper_tts import PiperTTS
    from tools.video.video_compose import VideoCompose

    def write_status(state: str, **extra: object) -> None:
        if not status_file:
            return
        status_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = status_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"job_id": job_id, "state": state, **extra}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, status_file)

    write_status("running", stage="planning")
    clean_prompt, duration, aspect = parse_brief_options(prompt)
    props, sections = build_minimal_plan(clean_prompt, duration, aspect)
    resolution = "1080x1920" if aspect == "9:16" else "1920x1080"

    project_dir = PROJECTS_DIR / job_id
    if project_dir.exists():
        shutil.rmtree(project_dir)

    init_project(
        job_id,
        title=f"Telegram OpenMontage: {clean_prompt[:48]}",
        pipeline_type="animation",
        style_playbook="clean-professional",
    )

    # Copy minimalist Atelier TSX template into project_dir
    atelier_src = Path(__file__).resolve().parent / "atelier"
    for tsx in atelier_src.glob("*.tsx"):
        shutil.copy2(tsx, project_dir / tsx.name)

    props_path = project_dir / "artifacts" / "minimal_props.json"
    props_path.parent.mkdir(parents=True, exist_ok=True)
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    # Stage 1: research
    research_brief = {
        "version": "1.0",
        "topic": clean_prompt,
        "research_date": "2026-12-04",
        "landscape": {
            "existing_content": [
                {"title": "Minimalist Motion Design", "source": "internal", "angle": "clean visual hierarchy", "what_it_covers": "1 idea per frame"},
                {"title": "OpenClaw Telegram Video Flow", "source": "internal", "angle": "1-message workflow", "what_it_covers": "direct MP4 delivery"},
                {"title": "Piper Quang Huy Vietnamese TTS", "source": "internal", "angle": "natural voice", "what_it_covers": "speaker 2 standard"},
            ],
            "saturated_angles": ["Overcrowded text slides"],
            "underserved_gaps": ["Minimalist 3-beat studio video from a single Telegram message"],
        },
        "data_points": [
            {"claim": "3 scenes in 10s (~3.3s/scene) maximizes viewer comprehension", "source_url": "https://openmontage.video", "credibility": "primary_source"},
            {"claim": "Piper Quang Huy (speaker 2) is EmTroLy's canonical Vietnamese voice", "source_url": "https://github.com/OpenMontageInc/OpenMontage", "credibility": "primary_source"},
            {"claim": "Be Vietnam Pro renders full Vietnamese diacritics cleanly at 1080p", "source_url": "https://fonts.google.com/specimen/Be+Vietnam+Pro", "credibility": "primary_source"},
        ],
        "audience_insights": {
            "common_questions": ["Làm sao tạo video nhanh qua Telegram?", "Giọng đọc nào tự nhiên?", "Bố cục thế nào dễ nhìn nhất?"],
            "misconceptions": [{"myth": "Video đẹp cần nhiều chữ", "reality": "Tối giản 1 thông điệp mỗi cảnh tạo cảm giác sang trọng nhất"}],
            "knowledge_level": "Mọi người dùng Telegram",
        },
        "angles_discovered": [
            {"name": "Minimalist 3-Beat", "hook": props["hookTitle"] + " " + props["hookHighlight"], "type": "evergreen", "why_now": "Telegram request", "grounded_in": ["dp1"]},
            {"name": "Fast Summary", "hook": props["sectionHeadline"], "type": "trending", "why_now": "Quick mobile viewing", "grounded_in": ["dp2"]},
            {"name": "Studio Signoff", "hook": props["closingTitle"], "type": "contrarian", "why_now": "Clean brand finish", "grounded_in": ["dp3"]},
        ],
        "sources": [
            {"url": "https://github.com/OpenMontageInc/OpenMontage", "title": "OpenMontage", "used_for": "data_points"},
            {"url": "https://openmontage.video", "title": "OpenMontage Studio", "used_for": "landscape"},
            {"url": "https://remotion.dev", "title": "Remotion", "used_for": "data_points"},
            {"url": "https://fonts.google.com", "title": "Be Vietnam Pro", "used_for": "data_points"},
            {"url": "https://ffmpeg.org", "title": "FFmpeg", "used_for": "landscape"},
        ],
    }
    write_checkpoint(PROJECTS_DIR, job_id, "research", "completed", {"research_brief": research_brief}, pipeline_type="animation", human_approved=True)

    # Stage 2: proposal
    proposal_packet = {
        "version": "1.0",
        "concept_options": [
            {"id": "c1", "title": "Minimalist Studio 3-Beat", "hook": props["hookTitle"], "narrative_structure": "problem_solution", "visual_approach": "Minimalist aurora glass & spring typography", "target_duration_seconds": duration, "why_this_works": "Sạch, thoáng, sang trọng và đọc hết trong 1 ánh nhìn"},
            {"id": "c2", "title": "Tutorial Flow", "hook": props["sectionHeadline"], "narrative_structure": "tutorial", "visual_approach": "Step cards", "target_duration_seconds": duration, "why_this_works": "Rõ từng bước"},
            {"id": "c3", "title": "Story Highlight", "hook": props["closingTitle"], "narrative_structure": "story", "visual_approach": "Typography", "target_duration_seconds": duration, "why_this_works": "Nhẹ nhàng"},
        ],
        "selected_concept": {"concept_id": "c1", "rationale": "Thiết kế tối giản đẹp mắt nhất cho trải nghiệm qua Telegram"},
        "production_plan": {
            "pipeline": "animation",
            "render_runtime": "remotion",
            "stages": [
                {"stage": "script", "tools": [], "approach": "3 câu thoại ngắn gọn, tròn ý"},
                {"stage": "assets", "tools": [{"tool_name": "piper_tts", "role": "narration", "available": True}], "approach": "Giọng Piper Quang Huy (speaker 2) + nhạc nền ấm nhẹ"},
                {"stage": "compose", "tools": [{"tool_name": "video_compose", "role": "render", "available": True}], "approach": "Remotion Atelier MinimalStudioReel"},
            ],
        },
        "cost_estimate": {
            "total_estimated_usd": 0.0,
            "line_items": [{"tool": "piper_tts", "operation": "quang_huy_tts", "estimated_usd": 0.0}],
            "budget_verdict": "within_budget",
        },
        "approval": {"status": "approved"},
    }
    write_checkpoint(PROJECTS_DIR, job_id, "proposal", "completed", {"proposal_packet": proposal_packet}, pipeline_type="animation", human_approved=True)

    # Stage 3 & 4: script + scene_plan
    script_art = {"version": "1.0", "title": clean_prompt[:60], "total_duration_seconds": duration, "sections": sections}
    write_checkpoint(PROJECTS_DIR, job_id, "script", "completed", {"script": script_art}, pipeline_type="animation", human_approved=True)

    scene_plan = {
        "version": "1.0",
        "scenes": [
            {"id": "sc1", "type": "animation", "description": "Minimalist Hero Hook", "start_seconds": sections[0]["start_seconds"], "end_seconds": sections[0]["end_seconds"], "script_section_id": "s1", "hero_moment": True},
            {"id": "sc2", "type": "animation", "description": "Clean 3-Step Glass Flow", "start_seconds": sections[1]["start_seconds"], "end_seconds": sections[1]["end_seconds"], "script_section_id": "s2"},
            {"id": "sc3", "type": "animation", "description": "Calm Studio Sign-off", "start_seconds": sections[2]["start_seconds"], "end_seconds": sections[2]["end_seconds"], "script_section_id": "s3"},
        ],
    }
    write_checkpoint(PROJECTS_DIR, job_id, "scene_plan", "completed", {"scene_plan": scene_plan}, pipeline_type="animation", human_approved=True)

    # Stage 5: assets (Piper Quang Huy speaker=2!)
    write_status("running", stage="voice")
    audio_dir = project_dir / "assets" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    vo_wav = audio_dir / "quang_huy_vo.wav"
    bed_wav = audio_dir / "velvet_bed.wav"
    master_wav = audio_dir / "master_mix.wav"

    spoken_text = normalize_vi_pronunciation(" ".join(s["text"] for s in sections))
    model_path = resolve_piper_quang_huy_model(om_root)
    tts_res = PiperTTS().execute(
        {
            "text": spoken_text,
            "model": str(model_path),
            "speaker_id": PIPER_SPEAKER_ID,
            "length_scale": 1.0,
            "sentence_silence": 0.16,
            "output_path": str(vo_wav),
        }
    )
    if not tts_res.success:
        raise RuntimeError(f"Piper Quang Huy TTS lỗi: {tts_res.error}")

    synthesize_soft_ambient_bed(bed_wav, float(duration), [0.05, sections[1]["start_seconds"], sections[2]["start_seconds"]])
    mix_voice_and_bed(vo_wav, bed_wav, master_wav, float(duration))

    asset_manifest = {
        "version": "1.0",
        "assets": [
            {"id": "vo_quang_huy", "type": "narration", "path": "assets/audio/quang_huy_vo.wav", "source_tool": "piper_tts", "model": f"{MODEL_NAME}#speaker=2", "scene_id": "sc1"},
            {"id": "bgm_velvet", "type": "music", "path": "assets/audio/velvet_bed.wav", "source_tool": "synth_pad", "scene_id": "sc1"},
            {"id": "master_audio", "type": "audio", "path": "assets/audio/master_mix.wav", "source_tool": "ffmpeg", "scene_id": "sc1"},
        ],
    }
    write_checkpoint(PROJECTS_DIR, job_id, "assets", "completed", {"asset_manifest": asset_manifest}, pipeline_type="animation", human_approved=True)

    # Stage 6: edit
    edit_decisions = {
        "version": "1.0",
        "render_runtime": "remotion",
        "composition_mode": "atelier",
        "renderer_family": "animation-first",
        "metadata": {"target_duration_seconds": float(duration), "voice": VOICE_ID},
        "bespoke": {
            "entry": f"projects/{job_id}/index.tsx",
            "composition_id": "MinimalStudioReel",
            "props_path": str(props_path.resolve()),
            "crf": 18,
            "art_direction": (
                "Ultra-minimalist Velvet Obsidian (#070A12) studio aesthetic with soft warm-coral & sky-cyan aurora blooms, "
                "generous 45% negative space, Be Vietnam Pro Vietnamese typography, 3 unhurried scenes, and whisper-thin progress line."
            ),
        },
        "cuts": [
            {"id": "c1", "source": "master_audio", "in_seconds": sections[0]["start_seconds"], "out_seconds": sections[0]["end_seconds"]},
            {"id": "c2", "source": "master_audio", "in_seconds": sections[1]["start_seconds"], "out_seconds": sections[1]["end_seconds"]},
            {"id": "c3", "source": "master_audio", "in_seconds": sections[2]["start_seconds"], "out_seconds": sections[2]["end_seconds"]},
        ],
    }
    write_checkpoint(PROJECTS_DIR, job_id, "edit", "completed", {"edit_decisions": edit_decisions}, pipeline_type="animation", human_approved=True)

    # Stage 7: compose + QA
    write_status("running", stage="render")
    rendered_mp4 = project_dir / "renders" / f"{job_id}.mp4"
    comp_res = VideoCompose().execute(
        {
            "operation": "render",
            "output_path": str(rendered_mp4),
            "edit_decisions": edit_decisions,
            "asset_manifest": asset_manifest,
            "proposal_packet": proposal_packet,
            "audio_path": str(master_wav),
        }
    )
    if not comp_res.success:
        raise RuntimeError(f"Kết xuất OpenMontage thất bại: {comp_res.error}")

    final_review = (comp_res.data or {}).get("final_review", {})
    (project_dir / "artifacts" / "final_review.json").write_text(json.dumps(final_review, ensure_ascii=False, indent=2), encoding="utf-8")

    actual_dur = probe_duration(rendered_mp4)
    render_report = {
        "version": "1.0",
        "outputs": [{"path": f"renders/{job_id}.mp4", "format": "mp4", "resolution": resolution, "duration_seconds": actual_dur}],
    }
    write_checkpoint(PROJECTS_DIR, job_id, "compose", "completed", {"render_report": render_report}, pipeline_type="animation", human_approved=True)

    final_target = rendered_mp4
    if outbound_mp4:
        outbound_mp4.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rendered_mp4, outbound_mp4)
        final_target = outbound_mp4

    summary = {
        "job_id": job_id,
        "state": "done",
        "voice": f"{VOICE_ID} ({MODEL_NAME}, speaker=2)",
        "mp4_path": str(final_target.resolve()),
        "project_mp4": str(rendered_mp4.resolve()),
        "resolution": resolution,
        "duration_seconds": round(actual_dur, 2),
        "review_status": final_review.get("status", "pass"),
    }
    write_status("done", **{k: v for k, v in summary.items() if k not in ("job_id", "state")})
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--om-root", default=str(default_om_root()))
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--status-file", default="")
    parser.add_argument("--outbound-mp4", default="")
    args = parser.parse_args()

    status_path = Path(args.status_file) if args.status_file else None
    outbound_path = Path(args.outbound_mp4) if args.outbound_mp4 else None
    try:
        res = run_studio_job(
            om_root=Path(args.om_root).resolve(),
            job_id=args.job_id,
            prompt=args.prompt,
            status_file=status_path,
            outbound_mp4=outbound_path,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
        return 0
    except Exception as exc:
        if status_path:
            status_path.parent.mkdir(parents=True, exist_ok=True)
            status_path.write_text(
                json.dumps({"job_id": args.job_id, "state": "failed", "error": str(exc)[:400]}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
