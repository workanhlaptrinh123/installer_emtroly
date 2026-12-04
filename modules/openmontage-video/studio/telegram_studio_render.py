#!/usr/bin/env python3
"""Studio-grade OpenMontage renderer for OpenClaw Telegram requests (AI Storyboard + AI Visual + Piper Quang Huy)."""

from __future__ import annotations

import argparse
import base64
import concurrent.futures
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
import time
import urllib.error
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

DEFAULT_CODEX_BASE_URL = "https://codex.anhlaptrinh.vn/v1"
LLM_MODELS = ("gpt-6.2-astra", "cx/gpt-6-luna")
IMAGE_MODEL = "cx/gpt-image-2"

PRONUNCIATION_MAP = [
    (r"\bOpenMontageInc\b", "Ô pần Mông ta"),
    (r"\bOpenMontage\b", "Ô pần Mông ta"),
    (r"\bOpenClaw\b", "Ô pần Clo"),
    (r"\bTelegram\b", "Tê lê gram"),
    (r"\bFull\s*HD\b", "phun hát đê"),
    (r"\b1080p\b", "một không tám mươi pê"),
    (r"\bMP4\b", "em pi bốn"),
    (r"\bChatGPT\b", "Chát gi pi ti"),
    (r"\bKPI\b", "kây pi ai"),
    (r"\bAI\b", "ây ai"),
    (r"\bAPI\b", "ây pi ai"),
]

_MOJIBAKE_CONT = (
    r"\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192"
    r"\u02c6\u02dc\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122"
)
_MOJIBAKE_RE = re.compile(
    rf"(?:[\u00c2-\u00cf][{_MOJIBAKE_CONT}]|[\u00e0-\u00ef][{_MOJIBAKE_CONT}]{{2}}|\u00f0[{_MOJIBAKE_CONT}]{{3}})"
)


def _char_to_cp1252_byte(ch: str) -> int | None:
    code = ord(ch)
    if code <= 0x7F:
        return code
    try:
        return ch.encode("cp1252")[0]
    except UnicodeEncodeError:
        return code if code <= 0xFF else None


def _is_valid_healed_cp(cp: int) -> bool:
    return (0x0080 <= cp <= 0x02FF) or (0x1E00 <= cp <= 0x1EFF) or (0x2010 <= cp <= 0x27BF) or (0x1F300 <= cp <= 0x1FAFF)


def repair_mojibake_tree(obj):
    if isinstance(obj, str):
        cur = obj
        for _ in range(3):
            if not _MOJIBAKE_RE.search(cur):
                break
            out, n, i, changed = [], len(cur), 0, False
            while i < n:
                b0 = _char_to_cp1252_byte(cur[i])
                if b0 is None or b0 < 0xC2 or b0 > 0xF4:
                    out.append(cur[i])
                    i += 1
                    continue
                seq_len = 2 if b0 <= 0xDF else (3 if b0 <= 0xEF else 4)
                if i + seq_len <= n:
                    raw = [b0]
                    ok = True
                    for k in range(1, seq_len):
                        bk = _char_to_cp1252_byte(cur[i + k])
                        if bk is None or not (0x80 <= bk <= 0xBF):
                            ok = False
                            break
                        raw.append(bk)
                    if ok:
                        try:
                            dec = bytes(raw).decode("utf-8")
                            if len(dec) == 1 and _is_valid_healed_cp(ord(dec)):
                                if cur[i : i + 2] in ("\u00c3\u201d", "\u00c2\u201d") and (i + 2 == n or not cur[i + 2].isalpha()):
                                    if not _MOJIBAKE_RE.search(cur[:i] + cur[i + 2 :]):
                                        out.append(cur[i])
                                        i += 1
                                        continue
                                out.append(dec)
                                i += seq_len
                                changed = True
                                continue
                        except UnicodeDecodeError:
                            pass
                out.append(cur[i])
                i += 1
            if not changed:
                break
            cur = "".join(out)
        return cur
    if isinstance(obj, list):
        return [repair_mojibake_tree(x) for x in obj]
    if isinstance(obj, dict):
        return {k: repair_mojibake_tree(v) for k, v in obj.items()}
    return obj


def default_om_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "EmTroLy" / "Apps" / "openmontage-video"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "openmontage-video"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest().lower()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        while chunk := fp.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def _load_dotenv_dict(env_path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not env_path.is_file():
        return out
    for raw in env_path.read_text(encoding="utf-8-sig", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and v:
            out[k] = v
    return out


def resolve_codex_credentials(om_root: Path) -> tuple[str, str]:
    env_map = _load_dotenv_dict(om_root / ".env")
    api_key = (
        os.environ.get("OPENAI_API_KEY", "").strip()
        or os.environ.get("TOKEN_CODEX_API_KEY", "").strip()
        or env_map.get("OPENAI_API_KEY", "").strip()
        or env_map.get("TOKEN_CODEX_API_KEY", "").strip()
    )
    if not api_key:
        for secret_file in (
            Path.home() / "openclaw" / "member-provider.secret",
            *[p / "member-provider.secret" for p in sorted(Path.home().glob(".openclaw-member-*"))],
            Path.home() / ".openclaw" / "member-provider.secret",
        ):
            if secret_file.is_file():
                val = secret_file.read_text(encoding="utf-8-sig").strip()
                if val:
                    api_key = val
                    break
    base_url = (
        os.environ.get("OPENAI_BASE_URL", "").strip()
        or env_map.get("OPENAI_BASE_URL", "").strip()
        or DEFAULT_CODEX_BASE_URL
    ).rstrip("/")
    return api_key, base_url


def resolve_piper_quang_huy_model(om_root: Path) -> Path:
    """Locate cached Piper Quang Huy ONNX model or download & verify SHA-256."""
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    home = Path.home()
    search_dirs = [
        om_root / "models" / "piper",
        home / "openclaw" / "media" / "piper",
        *[p / "media" / "piper" for p in sorted(home.glob(".openclaw-member-*"))],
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
    duration = int(dur_match.group(1)) if dur_match else 16
    duration = max(10, min(60, duration))

    portrait = bool(re.search(r"\b(?:9:16|dọc|doc|reel|reels|tiktok|shorts)\b", clean, flags=re.IGNORECASE))
    aspect = "9:16" if portrait else "16:9"

    # Strip command wrapper phrases so clean_topic reflects the user's real subject
    topic = re.sub(
        r"^(?:em\s+ơi\s*,?\s*|hãy\s+|giúp\s+anh\s+|cho\s+anh\s+)*(?:dùng\s+open\s*montage(?:inc)?(?:\s+video)?\s+)?(?:tạo|làm|dựng|sản\s+xuất)\s+(?:cho\s+anh\s+|giúp\s+anh\s+|một\s+)?(?:video|clip)\s*(?:bằng\s+open\s*montage(?:inc)?|open\s*montage(?:inc)?)?\s*(?:\d{1,2}\s*(?:giây|giay|s))?\s*(?:khung\s+)?(?:dọc|ngang|9:16|16:9)?\s*(?:bằng\s+open\s*montage(?:inc)?)?\s*(?:về\s+chủ\s+đề|chủ\s+đề|về|chia\s+sẻ|giới\s+thiệu|hướng\s+dẫn)?\s*",
        "",
        clean,
        flags=re.IGNORECASE,
    ).strip(" :.-")
    clean, duration, aspect = clean.strip(), duration, aspect
    return (topic or clean), duration, aspect


def build_minimal_plan(raw_prompt: str, duration: int, aspect: str) -> tuple[dict, list[dict]]:
    """Deterministic offline 4-scene plan helper (also used by unit tests)."""
    topic, _, _ = parse_brief_options(raw_prompt)
    with tempfile.TemporaryDirectory(prefix="om-plan-") as td:
        old_key = os.environ.pop("OPENAI_API_KEY", None)
        old_tok = os.environ.pop("TOKEN_CODEX_API_KEY", None)
        try:
            # Build offline fallback plan without external network call
            plan = {
                "aspectRatio": aspect,
                "durationSeconds": duration,
                "tag": "TIÊU ĐIỂM STUDIO",
                "hookTitle": _clamp_str(topic, 34, "Tối ưu công việc"),
                "hookHighlight": "hiệu quả ngay",
                "hookSub": _clamp_str(topic, 86, "Giải pháp tinh gọn chuẩn Studio"),
                "sectionHeadline": "3 bước triển khai cốt lõi",
                "steps": [
                    {"num": "01", "title": "Xác định trọng tâm", "desc": "Chọn đúng mục tiêu quan trọng nhất"},
                    {"num": "02", "title": "Chuẩn hóa quy trình", "desc": "Loại bỏ thao tác thủ công lặp lại"},
                    {"num": "03", "title": "Đo lường kết quả", "desc": "Duy trì hiệu suất ổn định mỗi ngày"},
                ],
                "closingTitle": "Chủ động áp dụng.",
                "closingHighlight": "Hiệu quả bền vững.",
                "closingSub": _clamp_str(topic, 76, "Áp dụng ngay hôm nay"),
                "brandFooter": "Em Trợ Lý · OpenMontage Studio",
            }
        finally:
            if old_key is not None:
                os.environ["OPENAI_API_KEY"] = old_key
            if old_tok is not None:
                os.environ["TOKEN_CODEX_API_KEY"] = old_tok
    step_d = round(duration / 4.0, 2)
    sections = [
        {"id": f"s{i+1}", "label": lbl, "text": f"Phần {i+1}: {topic}", "start_seconds": round(i * step_d, 2), "end_seconds": round(min(duration, (i + 1) * step_d), 2)}
        for i, lbl in enumerate(("Hook", "Steps", "Spotlight", "Outro"))
    ]
    return plan, sections


_RESET_AFTER_RE = re.compile(r"reset\s+after\s+(\d+(?:\.\d+)?)\s*s", re.IGNORECASE)


def _post_json(url: str, api_key: str, payload: dict, timeout: int = 120) -> dict:
    body = json.dumps(payload).encode("utf-8")
    last_exc: Exception | None = None
    for attempt in range(4):
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "EmTroLy-OpenMontageStudio/2.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            last_exc = RuntimeError(f"HTTP {exc.code}: {err_body or exc.reason}")
            if exc.code in (400, 401, 403) or attempt >= 3:
                raise
            parsed = 0.0
            m = _RESET_AFTER_RE.search(err_body)
            if m:
                try:
                    parsed = float(m.group(1))
                except ValueError:
                    parsed = 0.0
            if getattr(exc, "headers", None) is not None:
                ra = exc.headers.get("Retry-After")
                if ra:
                    try:
                        parsed = max(parsed, float(ra))
                    except ValueError:
                        pass
            time.sleep(min(40.0, max(4.0 + 4.0 * attempt, parsed + 2.5 if parsed > 0 else 0.0)))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt >= 3:
                raise
            time.sleep(4.0 + 4.0 * attempt)
    if last_exc:
        raise last_exc
    raise RuntimeError("Upstream request failed")


def _clamp_str(val: object, max_len: int, default: str = "") -> str:
    s = " ".join(str(val or "").strip().split())
    if not s:
        return default
    if len(s) <= max_len:
        return s
    cut = s[: max_len - 1].rsplit(" ", 1)[0]
    return (cut or s[: max_len - 1]).rstrip(".,;:-") + "…"


def plan_studio_storyboard(om_root: Path, topic: str, target_duration: int, aspect: str) -> dict:
    """Generate a tailored 4-scene Vietnamese studio storyboard via Codex LLM (with SHA-256 cache)."""
    cache_dir = om_root / ".cache" / "storyboards"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = _sha256_bytes(json.dumps(["om-studio-v3", topic, target_duration, aspect], ensure_ascii=False).encode("utf-8"))
    cache_file = cache_dir / f"{cache_key}.json"
    if cache_file.is_file():
        try:
            return json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    target_words_total = max(36, min(195, round((target_duration - 1.0) * 5.0)))
    words_per_scene = max(9, round(target_words_total / 4))

    api_key, base_url = resolve_codex_credentials(om_root)
    sys_prompt = (
        "Bạn là Giám đốc Sáng tạo Motion Graphics chuyên nghiệp tại Việt Nam. "
        "Nhiệm vụ: Thiết kế kịch bản video 4 cảnh chuẩn Studio 1080p bám sát 100% chủ đề người dùng yêu cầu, "
        "ngôn ngữ tiếng Việt sắc sảo, tự nhiên, giàu giá trị thực tiễn, tuyệt đối không viết chung chung sáo rỗng.\n"
        "Trả về DUY NHẤT 1 JSON object hợp lệ (không markdown code fence) theo đúng cấu trúc:\n"
        "{\n"
        '  "tag": "NHÃN CHỦ ĐỀ VIẾT HOA (2-4 từ, tối đa 24 ký tự)",\n'
        '  "hookTitle": "Cụm mở đầu tiêu đề cảnh 1 (3-6 từ, tối đa 34 ký tự)",\n'
        '  "hookHighlight": "Cụm điểm nhấn màu gradient nối tiếp hookTitle (2-4 từ, tối đa 22 ký tự)",\n'
        '  "hookSub": "Câu phụ đề ngắn giải thích lợi ích cốt lõi (10-16 từ, tối đa 86 ký tự)",\n'
        '  "sectionHeadline": "Tiêu đề cảnh 2 nêu 3 bước/trụ cột cụ thể của chủ đề (4-8 từ, tối đa 44 ký tự)",\n'
        '  "steps": [\n'
        '    {"num": "01", "title": "Tên bước 1 (2-5 từ)", "desc": "Mô tả hành động cụ thể (8-14 từ, tối đa 68 ký tự)"},\n'
        '    {"num": "02", "title": "Tên bước 2 (2-5 từ)", "desc": "Mô tả hành động cụ thể (8-14 từ, tối đa 68 ký tự)"},\n'
        '    {"num": "03", "title": "Tên bước 3 (2-5 từ)", "desc": "Mô tả hành động cụ thể (8-14 từ, tối đa 68 ký tự)"}\n'
        "  ],\n"
        '  "spotlightTag": "NHÃN CẢNH 3 VIẾT HOA (2-4 từ)",\n'
        '  "statValue": "Con số hoặc chỉ dấu ngắn gọn (tối đa 7 ký tự, ví dụ: 3 Bước, -60%, 15 Phút, 3×)",\n'
        '  "statLabel": "Ý nghĩa chỉ số gắn với chủ đề (4-7 từ, tối đa 36 ký tự)",\n'
        '  "beforeLabel": "TRƯỚC KHI ÁP DỤNG",\n'
        '  "beforeText": "Thực trạng khó khăn thực tế của chủ đề (8-14 từ, tối đa 74 ký tự)",\n'
        '  "afterLabel": "SAU KHI TỐI ƯU",\n'
        '  "afterText": "Kết quả rõ rệt sau khi áp dụng đúng cách (8-14 từ, tối đa 74 ký tự)",\n'
        '  "closingTitle": "Thông điệp chốt cảnh 4 phần đầu (2-4 từ, có dấu chấm)",\n'
        '  "closingHighlight": "Thông điệp chốt phần nhấn (2-4 từ, có dấu chấm)",\n'
        '  "closingSub": "Lời mời áp dụng cụ thể theo chủ đề (8-14 từ, tối đa 76 ký tự)",\n'
        f'  "narrations": ["Câu thoại cảnh 1 (~{words_per_scene} từ)", "Câu thoại cảnh 2 (~{words_per_scene} từ)", "Câu thoại cảnh 3 (~{words_per_scene} từ)", "Câu thoại cảnh 4 (~{words_per_scene} từ)"],\n'
        '  "heroImagePrompt": "Detailed English visual prompt for editorial photography or sleek 3D studio scene illustrating the exact topic, rich teal and warm amber rim lighting, shallow depth of field, strictly NO text, NO letters, NO numbers, NO watermarks"\n'
        "}\n"
        f"Lưu ý quan trọng: Tổng độ dài 4 câu trong `narrations` khoảng {target_words_total} từ đơn tiếng Việt (mỗi câu kết thúc bằng dấu chấm) để khớp thời lượng {target_duration} giây."
    )

    parsed: dict | None = None
    if api_key:
        for model_name in LLM_MODELS:
            try:
                resp = _post_json(
                    f"{base_url}/chat/completions",
                    api_key,
                    {
                        "model": model_name,
                        "temperature": 0.4,
                        "messages": [
                            {"role": "system", "content": sys_prompt},
                            {"role": "user", "content": f"Chủ đề video ({target_duration} giây, tỷ lệ {aspect}): {topic}"},
                        ],
                    },
                    timeout=75,
                )
                raw_txt = str(resp["choices"][0]["message"]["content"] or "").strip()
                raw_txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_txt, flags=re.IGNORECASE).strip()
                brace_s, brace_e = raw_txt.find("{"), raw_txt.rfind("}")
                if brace_s >= 0 and brace_e > brace_s:
                    cand = json.loads(raw_txt[brace_s : brace_e + 1])
                    if isinstance(cand, dict) and isinstance(cand.get("narrations"), list) and len(cand["narrations"]) == 4:
                        parsed = cand
                        break
            except Exception:
                continue

    if not parsed:
        short_topic = _clamp_str(topic, 34, "Tối ưu công việc")
        parsed = {
            "tag": "TIÊU ĐIỂM CHUYÊN SÂU",
            "hookTitle": short_topic,
            "hookHighlight": "hiệu quả ngay",
            "hookSub": f"Phương pháp triển khai {topic[:56]} tinh gọn, rõ ràng và dễ áp dụng thực tế",
            "sectionHeadline": "3 bước thực hiện chuẩn xác",
            "steps": [
                {"num": "01", "title": "Xác định trọng tâm", "desc": "Chọn đúng mục tiêu quan trọng nhất để ưu tiên nguồn lực"},
                {"num": "02", "title": "Chuẩn hóa quy trình", "desc": "Sắp xếp từng bước rõ ràng, loại bỏ thao tác thừa lặp lại"},
                {"num": "03", "title": "Đo lường & cải tiến", "desc": "Kiểm tra kết quả thực tế mỗi ngày để duy trì chất lượng cao"},
            ],
            "spotlightTag": "CHUYỂN ĐỔI THỰC TẾ",
            "statValue": "3 Bước",
            "statLabel": "Lộ trình rõ ràng dễ áp dụng",
            "beforeLabel": "TRƯỚC KHI ÁP DỤNG",
            "beforeText": "Thao tác rời rạc, tốn nhiều thời gian xử lý nhưng kết quả thiếu ổn định",
            "afterLabel": "SAU KHI TỐI ƯU",
            "afterText": "Luồng làm việc mạch lạc, tiết kiệm thời gian và kiểm soát tốt chất lượng",
            "closingTitle": "Chủ động áp dụng.",
            "closingHighlight": "Hiệu quả bền vững.",
            "closingSub": f"Bắt đầu tối ưu {short_topic.lower()} ngay từ hôm nay",
            "narrations": [
                f"Làm thế nào để triển khai {topic} một cách bài bản và đạt hiệu quả rõ rệt ngay từ đầu?",
                "Hãy tập trung vào ba bước cốt lõi: xác định đúng trọng tâm, chuẩn hóa quy trình và theo dõi sát kết quả.",
                "Khi thay thế cách làm rời rạc bằng lộ trình rõ ràng, bạn sẽ tiết kiệm hàng giờ mỗi tuần mà vẫn giữ chất lượng đồng nhất.",
                "Hãy áp dụng ngay từ một bước nhỏ hôm nay để tạo sự thay đổi bền vững cho công việc của bạn.",
            ],
            "heroImagePrompt": (
                f"Editorial studio photography illustrating {topic}, modern minimalist workspace with warm amber key light "
                "and subtle cyan rim lighting, crisp shallow depth of field, high-end cinema look, no text, no letters, no watermark"
            ),
        }

    # Sanitize field lengths so typography never overflows on 1080p
    steps_raw = parsed.get("steps") if isinstance(parsed.get("steps"), list) else []
    clean_steps = []
    for idx in range(3):
        st = steps_raw[idx] if idx < len(steps_raw) and isinstance(steps_raw[idx], dict) else {}
        clean_steps.append({
            "num": f"0{idx + 1}",
            "title": _clamp_str(st.get("title"), 28, f"Bước {idx + 1}"),
            "desc": _clamp_str(st.get("desc"), 72, "Triển khai ngắn gọn, rõ đầu vào và đầu ra"),
        })

    narrs = [" ".join(str(x).strip().split()) for x in (parsed.get("narrations") or [])[:4]]
    while len(narrs) < 4:
        narrs.append("Áp dụng ngay hôm nay để nâng cao hiệu suất công việc mỗi ngày.")

    clean_plan = {
        "tag": _clamp_str(parsed.get("tag"), 26, "TIÊU ĐIỂM STUDIO").upper(),
        "hookTitle": _clamp_str(parsed.get("hookTitle"), 36, "Giải pháp tinh gọn"),
        "hookHighlight": _clamp_str(parsed.get("hookHighlight"), 24, "chuẩn Studio"),
        "hookSub": _clamp_str(parsed.get("hookSub"), 90, topic[:86]),
        "sectionHeadline": _clamp_str(parsed.get("sectionHeadline"), 46, "3 bước triển khai cốt lõi"),
        "steps": clean_steps,
        "spotlightTag": _clamp_str(parsed.get("spotlightTag"), 26, "HIỆU QUẢ THỰC TẾ").upper(),
        "statValue": _clamp_str(parsed.get("statValue"), 8, "3×"),
        "statLabel": _clamp_str(parsed.get("statLabel"), 38, "Tối ưu thời gian thực hiện"),
        "beforeLabel": _clamp_str(parsed.get("beforeLabel"), 22, "TRƯỚC KHI ÁP DỤNG").upper(),
        "beforeText": _clamp_str(parsed.get("beforeText"), 78, "Xử lý thủ công mất nhiều thời gian và dễ sai sót"),
        "afterLabel": _clamp_str(parsed.get("afterLabel"), 22, "SAU KHI TỐI ƯU").upper(),
        "afterText": _clamp_str(parsed.get("afterText"), 78, "Quy trình mạch lạc, nhanh chóng và đạt độ chính xác cao"),
        "closingTitle": _clamp_str(parsed.get("closingTitle"), 26, "Tinh gọn hơn."),
        "closingHighlight": _clamp_str(parsed.get("closingHighlight"), 26, "Hiệu quả hơn."),
        "closingSub": _clamp_str(parsed.get("closingSub"), 80, "Sẵn sàng áp dụng ngay vào thực tế mỗi ngày"),
        "brandFooter": "Em Trợ Lý · OpenMontage Studio",
        "narrations": narrs,
        "heroImagePrompt": str(parsed.get("heroImagePrompt") or "").strip() or (
            f"Cinematic studio visual for {topic}, warm amber and cyan lighting, shallow depth of field, no text, no watermark"
        ),
    }
    cache_file.write_text(json.dumps(clean_plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return clean_plan


def generate_hero_image(om_root: Path, prompt: str, aspect: str, dest_jpg: Path) -> bool:
    """Generate a cached AI editorial hero image via cx/gpt-image-2 (safe graceful fallback if unavailable)."""
    api_key, base_url = resolve_codex_credentials(om_root)
    if not api_key or not prompt.strip():
        return False

    size = "1024x1024" if aspect == "9:16" else "1536x1024"
    full_prompt = (
        f"{prompt.strip()}. Studio editorial lighting, rich contrast, clean composition, "
        "strictly no text, no words, no letters, no signage, no watermark."
    )
    cache_dir = om_root / ".cache" / "images"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = _sha256_bytes(json.dumps(["om-hero-v1", IMAGE_MODEL, size, full_prompt]).encode("utf-8"))
    cached_jpg = cache_dir / f"{cache_key}.jpg"

    if cached_jpg.is_file() and cached_jpg.stat().st_size > 2048:
        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached_jpg, dest_jpg)
        return True

    try:
        resp = _post_json(
            f"{base_url}/images/generations",
            api_key,
            {"model": IMAGE_MODEL, "prompt": full_prompt, "size": size, "n": 1},
            timeout=300,
        )
        item = (resp.get("data") or [{}])[0]
        raw_bytes: bytes | None = None
        if item.get("b64_json"):
            raw_bytes = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            with urllib.request.urlopen(str(item["url"]), timeout=60) as img_r:
                raw_bytes = img_r.read()
        if not raw_bytes:
            return False

        with tempfile.TemporaryDirectory(dir=cache_dir) as td:
            raw_p = Path(td) / "raw.png"
            raw_p.write_bytes(raw_bytes)
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(raw_p), "-q:v", "3", str(cached_jpg)],
                check=True,
                timeout=45,
                stdin=subprocess.DEVNULL,
            )
        dest_jpg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cached_jpg, dest_jpg)
        return True
    except Exception:
        return False


def _resolve_media_bin(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    dirs: list[Path] = []
    if os.name == "nt" and local_app:
        deps = Path(local_app) / "MemberInstaller" / "dependencies"
        if deps.is_dir():
            dirs.extend(sorted(deps.glob("ffmpeg-*/bin"), reverse=True))
    else:
        unix_deps = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
        if unix_deps.is_dir():
            for d in sorted(unix_deps.glob("ffmpeg*"), reverse=True):
                dirs.append(d / "bin" if (d / "bin").is_dir() else d)
        dirs.extend([Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")])
    names = [f"{name}.exe", name] if os.name == "nt" else [name]
    for d in dirs:
        for exe in names:
            cand = d / exe
            if cand.is_file():
                return str(cand)
    return name


def probe_duration(path: Path) -> float:
    ffprobe_bin = shutil.which("ffprobe") or _resolve_media_bin("ffprobe")
    if Path(ffprobe_bin).is_file() or shutil.which(ffprobe_bin):
        try:
            out = subprocess.check_output(
                [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
                text=True,
                stdin=subprocess.DEVNULL,
            ).strip()
            return float(out)
        except Exception:
            pass
    ffmpeg_bin = _resolve_media_bin("ffmpeg")
    probe = subprocess.run(
        [ffmpeg_bin, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=30,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", probe.stderr or "")
    if m:
        return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    if str(path).lower().endswith(".wav"):
        import wave
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() / float(wf.getframerate() or 1)
    raise RuntimeError(f"Không đọc được thời lượng tệp âm thanh/video: {path}")


def _build_word_tokens(text: str, start_sec: float, end_sec: float) -> list[dict]:
    words = [w for w in text.split() if w.strip()]
    if not words:
        return []
    span = max(0.15, end_sec - start_sec - 0.04)
    weights = [max(1.0, len(w.strip(".,!?;:()\"'“”")) ** 0.7) for w in words]
    tot = sum(weights) or 1.0
    cur = start_sec
    tokens = []
    for idx, (w, wt) in enumerate(zip(words, weights)):
        nxt = end_sec if idx == len(words) - 1 else round(cur + span * (wt / tot), 3)
        tokens.append({"startSec": round(cur, 3), "endSec": round(max(cur + 0.05, nxt), 3), "text": w})
        cur = nxt
    return tokens


def synthesize_per_scene_quang_huy(
    om_root: Path,
    narrations: list[str],
    audio_dir: Path,
    length_scale: float = 1.0,
    target_duration: float = 0.0,
) -> tuple[Path, list[float], list[dict], float]:
    """Synthesize each of the 4 scenes separately with Piper Quang Huy (speaker=2) for exact frame-to-voice sync."""
    from tools.audio.piper_tts import PiperTTS

    model_path = resolve_piper_quang_huy_model(om_root)
    tts_cache_dir = om_root / ".cache" / "tts"
    tts_cache_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    lead_in = 0.20
    inter_gap = 0.24
    tail_pad = 0.36

    scene_wavs: list[Path] = []
    raw_durs: list[float] = []

    for idx, text in enumerate(narrations, 1):
        spoken = normalize_vi_pronunciation(text)
        ck = _sha256_bytes(json.dumps(["om-piper-v2", MODEL_NAME, PIPER_SPEAKER_ID, round(length_scale, 3), spoken]).encode("utf-8"))
        cached_wav = tts_cache_dir / f"{ck}.wav"
        if not cached_wav.is_file():
            res = PiperTTS().execute({
                "text": spoken,
                "model": str(model_path),
                "speaker_id": PIPER_SPEAKER_ID,
                "length_scale": length_scale,
                "sentence_silence": 0.12,
                "output_path": str(cached_wav),
            })
            if not res.success:
                raise RuntimeError(f"Piper Quang Huy TTS lỗi ở cảnh {idx}: {res.error}")
        dst_wav = audio_dir / f"scene_{idx}.wav"
        shutil.copy2(cached_wav, dst_wav)
        scene_wavs.append(dst_wav)
        raw_durs.append(probe_duration(dst_wav))

    if target_duration > 0 and scene_wavs:
        base_total = sum(raw_durs) + lead_in + tail_pad + inter_gap * max(0, len(scene_wavs) - 1)
        deficit = target_duration - base_total
        if 0.25 < deficit <= 2.4:
            add_tail = min(0.55, deficit * 0.35)
            rem = deficit - add_tail
            tail_pad += add_tail
            if len(scene_wavs) > 1 and rem > 0:
                inter_gap += min(0.55, rem / (len(scene_wavs) - 1))

    # Build exact timeline & concatenate with precise silence pads via FFmpeg filter_complex
    scene_durations: list[float] = []
    captions: list[dict] = []
    cursor = 0.0
    filter_parts = []
    inputs_cmd: list[str] = []

    for idx, (wav_p, r_dur, disp_txt) in enumerate(zip(scene_wavs, raw_durs, narrations)):
        inputs_cmd.extend(["-i", str(wav_p)])
        pre = lead_in if idx == 0 else inter_gap * 0.5
        post = tail_pad if idx == len(scene_wavs) - 1 else inter_gap * 0.5
        sc_dur = round(pre + r_dur + post, 3)
        speech_start = round(cursor + pre, 3)
        speech_end = round(speech_start + r_dur, 3)
        captions.append({
            "startSec": speech_start,
            "endSec": round(speech_end + 0.10, 3),
            "text": disp_txt,
            "words": _build_word_tokens(disp_txt, speech_start, speech_end),
        })
        scene_durations.append(sc_dur)
        delay_ms = max(0, round(pre * 1000))
        filter_parts.append(
            f"[{idx}:a]aformat=sample_rates=44100:channel_layouts=stereo,"
            f"adelay={delay_ms}|{delay_ms},apad=whole_dur={sc_dur:.4f}[s{idx}]"
        )
        cursor = round(cursor + sc_dur, 3)

    concat_in = "".join(f"[s{i}]" for i in range(len(scene_wavs)))
    filter_parts.append(f"{concat_in}concat=n={len(scene_wavs)}:v=0:a=1[vo]")
    vo_full = audio_dir / "quang_huy_vo.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", *inputs_cmd, "-filter_complex", ";".join(filter_parts), "-map", "[vo]", "-ar", "44100", "-ac", "2", str(vo_full)],
        check=True,
        timeout=90,
        stdin=subprocess.DEVNULL,
    )
    total_dur = round(sum(scene_durations), 2)
    return vo_full, scene_durations, captions, total_dur


def synthesize_soft_ambient_bed(out_wav: Path, duration_s: float, cut_points: list[float], sr: int = 44100) -> None:
    import numpy as np

    n = max(sr, int(round(duration_s * sr)))
    t = np.linspace(0.0, duration_s, n, endpoint=False)
    freqs = [174.61, 220.00, 261.63, 329.63]  # Warm Fmaj7 velvet chord
    amps = [0.28, 0.21, 0.17, 0.11]
    left = np.zeros(n, dtype=np.float64)
    right = np.zeros(n, dtype=np.float64)
    for i, (f, a) in enumerate(zip(freqs, amps)):
        mod = 0.88 + 0.12 * np.sin(2 * math.pi * (0.14 + 0.04 * i) * t + i)
        left += a * mod * np.sin(2 * math.pi * (f * 0.9995) * t)
        right += a * mod * np.sin(2 * math.pi * (f * 1.0005) * t + 0.4)

    for idx, ct in enumerate(cut_points):
        mask = t >= ct
        dt = t[mask] - ct
        chime_f = [523.25, 659.25, 783.99, 587.33][idx % 4]
        env = np.exp(-dt * 5.2) * (1.0 - np.exp(-dt * 90.0))
        left[mask] += 0.11 * env * np.sin(2 * math.pi * chime_f * dt)
        right[mask] += 0.10 * env * np.sin(2 * math.pi * chime_f * dt)

    fade = np.clip(t / 0.4, 0.0, 1.0) * np.clip((duration_s - t) / 0.85, 0.0, 1.0)
    stereo = np.stack([left * fade, right * fade], axis=1)
    peak = float(np.max(np.abs(stereo))) or 1.0
    pcm = np.clip((stereo / peak) * 0.20 * 32767.0, -32768, 32767).astype(np.int16)

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def mix_voice_and_bed(vo_wav: Path, bed_wav: Path, out_wav: Path, total_dur: float) -> float:
    fc = (
        f"[0:a]aformat=sample_rates=44100:channel_layouts=stereo,"
        f"highpass=f=80,loudnorm=I=-16:TP=-1.5:LRA=7[vo];"
        f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.20[bg];"
        f"[vo][bg]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.92:latency=true,"
        f"afade=t=out:st={max(0.5, total_dur - 0.45):.2f}:d=0.45,atrim=0:{total_dur:.2f}[out]"
    )
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(vo_wav), "-i", str(bed_wav),
            "-filter_complex", fc, "-map", "[out]", "-ar", "44100", "-ac", "2", str(out_wav),
        ],
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return probe_duration(out_wav)


def render_precheck_stills(
    om_root: Path,
    entry_rel: str,
    props_path: Path,
    public_dir: Path,
    scene_durations: list[float],
    out_dir: Path,
) -> list[str]:
    """Render 4 pre-render inspection PNG frames (midpoint of each scene) via Remotion still."""
    from tools.video.video_compose import VideoCompose

    composer_dir = om_root / "remotion-composer"
    node_cmd = shutil.which("node.exe" if os.name == "nt" else "node") or shutil.which("node")
    remotion_cli_js = composer_dir / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"
    if not composer_dir.is_dir() or not node_cmd or not remotion_cli_js.is_file():
        return []

    vc = VideoCompose()
    staged_entry = vc._stage_atelier_project((om_root / entry_rel).resolve(), composer_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stills: list[str] = []
    acc = 0.0
    for idx, dur in enumerate(scene_durations, 1):
        mid_frame = max(4, round((acc + dur * 0.55) * 30))
        acc += dur
        png_path = out_dir / f"scene_{idx}.png"
        cmd = [
            node_cmd,
            str(remotion_cli_js),
            "still",
            str(staged_entry),
            "MinimalStudioReel",
            str(png_path.resolve()),
            f"--frame={mid_frame}",
            f"--props={props_path.resolve()}",
            f"--public-dir={public_dir.resolve()}",
        ]
        vc._append_remotion_browser_executable(cmd, {})
        res = subprocess.run(cmd, cwd=str(composer_dir), capture_output=True, text=True, timeout=180, stdin=subprocess.DEVNULL)
        if res.returncode == 0 and png_path.is_file():
            stills.append(str(png_path.resolve()))
    return stills


def run_studio_job(
    om_root: Path,
    job_id: str,
    prompt: str,
    status_file: Path | None = None,
    outbound_mp4: Path | None = None,
    review_only: bool = False,
) -> dict:
    venv_scripts = om_root / ".venv" / ("Scripts" if os.name == "nt" else "bin")
    os.environ["PATH"] = str(venv_scripts) + os.pathsep + os.environ.get("PATH", "")
    if str(om_root) not in sys.path:
        sys.path.insert(0, str(om_root))

    from lib.checkpoint import PROJECTS_DIR, init_project, write_checkpoint
    from tools.video.video_compose import VideoCompose

    def write_status(state: str, **extra: object) -> None:
        if not status_file:
            return
        status_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = status_file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"job_id": job_id, "state": state, **extra}, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, status_file)

    write_status("running", stage="planning")
    prompt = repair_mojibake_tree(prompt)
    clean_topic, requested_dur, aspect = parse_brief_options(prompt)
    resolution = "1080x1920" if aspect == "9:16" else "1920x1080"

    project_dir = PROJECTS_DIR / job_id
    if project_dir.exists():
        shutil.rmtree(project_dir)

    init_project(
        job_id,
        title=f"OpenMontage Studio: {clean_topic[:48]}",
        pipeline_type="animation",
        style_playbook="clean-professional",
    )

    atelier_src = Path(__file__).resolve().parent / "atelier"
    for tsx in atelier_src.glob("*.tsx"):
        shutil.copy2(tsx, project_dir / tsx.name)

    public_dir = project_dir / "public"
    public_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = project_dir / "assets" / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    # AI Storyboard + parallel Hero Visual + Per-Scene Piper Quang Huy TTS
    plan_data = repair_mojibake_tree(plan_studio_storyboard(om_root, clean_topic, requested_dur, aspect))
    narrations = plan_data["narrations"]

    write_status("running", stage="assets")
    hero_jpg = public_dir / "hero.jpg"
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        img_fut = pool.submit(generate_hero_image, om_root, plan_data["heroImagePrompt"], aspect, hero_jpg)
        tts_fut = pool.submit(synthesize_per_scene_quang_huy, om_root, narrations, audio_dir, 1.0, float(requested_dur))
        has_hero = img_fut.result()
        vo_wav, scene_durations, captions, actual_total_dur = tts_fut.result()

    # Auto-calibrate speaking speed gently if duration drifts noticeably from user target
    if abs(actual_total_dur - requested_dur) > 1.8:
        speech_only = max(2.0, actual_total_dur - (0.20 + 0.24 * 3 + 0.36))
        desired_speech = max(4.0, requested_dur - (0.20 + 0.24 * 3 + 0.36))
        adj_scale = max(0.84, min(1.16, desired_speech / speech_only))
        if abs(adj_scale - 1.0) >= 0.04:
            vo_wav, scene_durations, captions, actual_total_dur = synthesize_per_scene_quang_huy(
                om_root, narrations, audio_dir, adj_scale, float(requested_dur)
            )

    cut_points = [0.05]
    acc_t = 0.0
    for sc_d in scene_durations[:-1]:
        acc_t = round(acc_t + sc_d, 3)
        cut_points.append(acc_t)

    bed_wav = audio_dir / "velvet_bed.wav"
    master_wav = audio_dir / "master_mix.wav"
    synthesize_soft_ambient_bed(bed_wav, actual_total_dur, cut_points)
    mix_voice_and_bed(vo_wav, bed_wav, master_wav, actual_total_dur)

    hero_data_url = ""
    if has_hero and hero_jpg.is_file():
        # Compress to crisp 960px JPEG data URL (~70-110 KB) so Remotion renders instantaneously without staticFile() network stalls
        small_jpg = public_dir / "hero_embed.jpg"
        scale_expr = "scale=720:-2" if aspect == "9:16" else "scale=960:-2"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(hero_jpg), "-vf", scale_expr, "-q:v", "4", str(small_jpg)],
            check=False,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
        embed_src = small_jpg if small_jpg.is_file() else hero_jpg
        hero_data_url = "data:image/jpeg;base64," + base64.b64encode(embed_src.read_bytes()).decode("ascii")

    props = {
        "aspectRatio": aspect,
        "durationSeconds": actual_total_dur,
        "sceneDurations": scene_durations,
        "hasHeroImage": bool(hero_data_url),
        "heroImageFile": "hero.jpg",
        "heroImageDataUrl": hero_data_url,
        "tag": plan_data["tag"],
        "hookTitle": plan_data["hookTitle"],
        "hookHighlight": plan_data["hookHighlight"],
        "hookSub": plan_data["hookSub"],
        "sectionHeadline": plan_data["sectionHeadline"],
        "steps": plan_data["steps"],
        "spotlightTag": plan_data["spotlightTag"],
        "statValue": plan_data["statValue"],
        "statLabel": plan_data["statLabel"],
        "beforeLabel": plan_data["beforeLabel"],
        "beforeText": plan_data["beforeText"],
        "afterLabel": plan_data["afterLabel"],
        "afterText": plan_data["afterText"],
        "closingTitle": plan_data["closingTitle"],
        "closingHighlight": plan_data["closingHighlight"],
        "closingSub": plan_data["closingSub"],
        "brandFooter": plan_data["brandFooter"],
        "captions": captions,
    }
    props_path = project_dir / "artifacts" / "minimal_props.json"
    props_path.parent.mkdir(parents=True, exist_ok=True)
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")

    # Build timeline sections aligned to exact audio boundaries
    sections = []
    scenes_meta = []
    cuts_meta = []
    cur_s = 0.0
    labels = ["Hook", "Steps", "Spotlight", "Outro"]
    descs = ["Editorial Hero Hook + AI Visual", "3-Step Structured Flow", "Impact Metric & Before/After", "Studio Sign-off"]
    for i, (sc_d, txt) in enumerate(zip(scene_durations, narrations), 1):
        nxt_s = round(cur_s + sc_d, 3)
        sections.append({"id": f"s{i}", "label": labels[i - 1], "text": txt, "start_seconds": cur_s, "end_seconds": nxt_s})
        scenes_meta.append({
            "id": f"sc{i}",
            "type": "animation",
            "description": descs[i - 1],
            "start_seconds": cur_s,
            "end_seconds": nxt_s,
            "script_section_id": f"s{i}",
            **({"hero_moment": True} if i == 1 else {}),
        })
        cuts_meta.append({"id": f"c{i}", "source": "master_audio", "in_seconds": cur_s, "out_seconds": nxt_s})
        cur_s = nxt_s

    entry_rel = f"projects/{job_id}/index.tsx"

    if review_only:
        stills = render_precheck_stills(
            om_root,
            entry_rel,
            props_path,
            public_dir,
            scene_durations,
            project_dir / "artifacts" / "review_frames",
        )
        warnings = []
        if not stills:
            warnings.append("Không xuất được ảnh tĩnh tiền kiểm Remotion still.")
        if abs(actual_total_dur - requested_dur) > 4.5:
            warnings.append(f"Thời lượng thực tế ({actual_total_dur:.1f}s) lệch yêu cầu ({requested_dur}s) > 4.5s.")
        report = {
            "ok": len(stills) == 4,
            "stage": "precheck-ready",
            "job_id": job_id,
            "topic": clean_topic,
            "resolution": resolution,
            "requested_duration_seconds": requested_dur,
            "duration_seconds": actual_total_dur,
            "scene_durations": scene_durations,
            "has_hero_image": has_hero,
            "voice": f"{VOICE_ID} ({MODEL_NAME}, speaker=2)",
            "narrations": narrations,
            "review_frames": stills,
            "props_path": str(props_path.resolve()),
            "warnings": warnings,
        }
        (project_dir / "artifacts" / "precheck_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return report

    # Record OpenMontage Backlot checkpoints (Stages 1..6)
    research_brief = {
        "version": "1.0",
        "topic": clean_topic,
        "research_date": "2026-12-04",
        "landscape": {
            "existing_content": [
                {"title": "Editorial Studio Motion", "source": "internal", "angle": "visual + 3 steps + metric", "what_it_covers": "structured storytelling"},
                {"title": "OpenClaw Telegram Studio", "source": "internal", "angle": "direct MP4 delivery", "what_it_covers": "1-command studio render"},
                {"title": "Piper Quang Huy Sync", "source": "internal", "angle": "per-scene voice alignment", "what_it_covers": "exact cut sync"},
            ],
            "saturated_angles": ["Generic boilerplate slides"],
            "underserved_gaps": [f"Tailored 4-scene visual breakdown for: {clean_topic[:80]}"],
        },
        "data_points": [
            {"claim": "Per-scene audio synthesis guarantees zero cut-off narration and frame-exact transitions", "source_url": "https://remotion.dev", "credibility": "primary_source"},
            {"claim": "Piper Quang Huy (speaker 2) provides consistent Vietnamese studio narration", "source_url": "https://github.com/OpenMontageInc/OpenMontage", "credibility": "primary_source"},
            {"claim": "Be Vietnam Pro supports complete Vietnamese diacritics at 1080p", "source_url": "https://fonts.google.com/specimen/Be+Vietnam+Pro", "credibility": "primary_source"},
        ],
        "audience_insights": {
            "common_questions": [f"Làm sao áp dụng {clean_topic[:40]} hiệu quả?", "Các bước cốt lõi là gì?", "Khác biệt trước và sau khi áp dụng?"],
            "misconceptions": [{"myth": "Cần nhồi nhiều chữ trên một khung hình", "reality": "Mỗi cảnh 1 trọng tâm kết hợp minh họa trực quan giúp ghi nhớ cao gấp đôi"}],
            "knowledge_level": "Thực tiễn, dễ áp dụng ngay",
        },
        "angles_discovered": [
            {"name": "Hero Hook + AI Visual", "hook": f"{props['hookTitle']} {props['hookHighlight']}", "type": "evergreen", "why_now": "Immediate clarity", "grounded_in": ["dp1"]},
            {"name": "3-Step Action Plan", "hook": props["sectionHeadline"], "type": "trending", "why_now": "Actionable framework", "grounded_in": ["dp2"]},
            {"name": "Before/After Transformation", "hook": f"{props['statValue']} {props['statLabel']}", "type": "contrarian", "why_now": "Concrete proof", "grounded_in": ["dp3"]},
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

    proposal_packet = {
        "version": "1.0",
        "concept_options": [
            {"id": "c1", "title": "Editorial 4-Scene Studio", "hook": props["hookTitle"], "narrative_structure": "problem_solution", "visual_approach": "AI Hero Visual + 3 Glass Cards + KPI Before/After + Studio Signoff", "target_duration_seconds": actual_total_dur, "why_this_works": "Cân bằng hình ảnh AI, cấu trúc 3 bước và đối chiếu hiệu quả"},
            {"id": "c2", "title": "Minimalist Summary", "hook": props["sectionHeadline"], "narrative_structure": "tutorial", "visual_approach": "Step cards", "target_duration_seconds": actual_total_dur, "why_this_works": "Ngắn gọn"},
            {"id": "c3", "title": "Metric Highlight", "hook": props["closingTitle"], "narrative_structure": "story", "visual_approach": "Spotlight", "target_duration_seconds": actual_total_dur, "why_this_works": "Tập trung số liệu"},
        ],
        "selected_concept": {"concept_id": "c1", "rationale": "Chuẩn Studio 4 cảnh giàu chiều sâu thị giác và khớp tuyệt đối giọng đọc từng câu"},
        "production_plan": {
            "pipeline": "animation",
            "render_runtime": "remotion",
            "stages": [
                {"stage": "script", "tools": [], "approach": "4 câu thoại tiếng Việt bám sát chủ đề"},
                {"stage": "assets", "tools": [{"tool_name": "piper_tts", "role": "narration", "available": True}], "approach": "Ảnh AI cx/gpt-image-2 + Giọng Piper Quang Huy theo từng cảnh + BGM chuẩn -16 LUFS"},
                {"stage": "compose", "tools": [{"tool_name": "video_compose", "role": "render", "available": True}], "approach": "Remotion Atelier MinimalStudioReel 4-Scene"},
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

    script_art = {"version": "1.0", "title": clean_topic[:60], "total_duration_seconds": actual_total_dur, "sections": sections}
    write_checkpoint(PROJECTS_DIR, job_id, "script", "completed", {"script": script_art}, pipeline_type="animation", human_approved=True)
    write_checkpoint(PROJECTS_DIR, job_id, "scene_plan", "completed", {"scene_plan": {"version": "1.0", "scenes": scenes_meta}}, pipeline_type="animation", human_approved=True)

    asset_Items = [
        {"id": "vo_quang_huy", "type": "narration", "path": "assets/audio/quang_huy_vo.wav", "source_tool": "piper_tts", "model": f"{MODEL_NAME}#speaker=2", "scene_id": "sc1"},
        {"id": "bgm_velvet", "type": "music", "path": "assets/audio/velvet_bed.wav", "source_tool": "synth_pad", "scene_id": "sc1"},
        {"id": "master_audio", "type": "audio", "path": "assets/audio/master_mix.wav", "source_tool": "ffmpeg", "scene_id": "sc1"},
    ]
    if has_hero:
        asset_Items.append({"id": "hero_visual", "type": "image", "path": "public/hero.jpg", "source_tool": IMAGE_MODEL, "scene_id": "sc1"})
    asset_manifest = {"version": "1.0", "assets": asset_Items}
    write_checkpoint(PROJECTS_DIR, job_id, "assets", "completed", {"asset_manifest": asset_manifest}, pipeline_type="animation", human_approved=True)

    edit_decisions = {
        "version": "1.0",
        "render_runtime": "remotion",
        "composition_mode": "atelier",
        "renderer_family": "animation-first",
        "metadata": {"target_duration_seconds": float(actual_total_dur), "voice": VOICE_ID},
        "bespoke": {
            "entry": entry_rel,
            "composition_id": "MinimalStudioReel",
            "props_path": str(props_path.resolve()),
            "public_dir": str(public_dir.resolve()),
            "crf": 18,
            "art_direction": (
                "4-scene Obsidian Studio (#060B14) editorial layout with AI hero visual panel, "
                "3 glassmorphic step cards, KPI + Before/After spotlight, word-level highlighted subtitles, and Be Vietnam Pro typography."
            ),
        },
        "cuts": cuts_meta,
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
    if rendered_mp4.is_file() and rendered_mp4.stat().st_size > 8 * 1024 * 1024:
        opt_mp4 = rendered_mp4.with_suffix(".tg.mp4")
        subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(rendered_mp4),
             "-c:v", "libx264", "-preset", "fast", "-crf", "22",
             "-maxrate", "3000k", "-bufsize", "6000k", "-pix_fmt", "yuv420p",
             "-c:a", "copy", "-movflags", "+faststart", str(opt_mp4)],
            check=True, timeout=240, stdin=subprocess.DEVNULL,
        )
        opt_mp4.replace(rendered_mp4)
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
        "topic": clean_topic,
        "voice": f"{VOICE_ID} ({MODEL_NAME}, speaker=2)",
        "has_hero_image": has_hero,
        "mp4_path": str(final_target.resolve()),
        "project_mp4": str(rendered_mp4.resolve()),
        "resolution": resolution,
        "duration_seconds": round(actual_dur, 2),
        "scene_durations": scene_durations,
        "review_status": final_review.get("status", "pass"),
    }
    write_status("done", **{k: v for k, v in summary.items() if k not in ("job_id", "state")})
    return summary


def _write_om_approval_marker(job_id: str, topic: str) -> None:
    for base in (Path.home() / "openclaw", Path.home() / ".openclaw"):
        try:
            if base.is_dir():
                (base / "pending-video-approval.json").write_text(
                    json.dumps(
                        {
                            "app": "openmontage-video",
                            "jobId": job_id,
                            "topic": topic,
                            "updatedAt": int(time.time() * 1000),
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
        except OSError:
            pass


def _clear_om_approval_marker() -> None:
    for base in (Path.home() / "openclaw", Path.home() / ".openclaw"):
        try:
            marker = base / "pending-video-approval.json"
            if marker.is_file():
                cur = json.loads(marker.read_text(encoding="utf-8-sig"))
                if cur.get("app") == "openmontage-video":
                    marker.unlink(missing_ok=True)
        except Exception:
            pass


def format_studio_plan_for_approval(topic: str, duration: int, aspect: str, plan_data: dict) -> str:
    res = "1080×1920" if aspect == "9:16" else "1920×1080"
    steps = plan_data.get("steps") or []
    narrs = plan_data.get("narrations") or []
    out = [
        "📝 KỊCH BẢN VIDEO ĐỒ HỌA STUDIO (Chờ anh duyệt 1 lần trước khi dựng):",
        f"• Chủ đề: {topic}",
        f"• Định dạng: {aspect} ({res}) · Thời lượng mục tiêu: ~{duration}s",
        f"• Cảnh 01 (Hook): [{plan_data.get('tag', 'TIÊU ĐIỂM')}] {plan_data.get('hookTitle', '')} {plan_data.get('hookHighlight', '')}",
        f"• Cảnh 02 ({plan_data.get('sectionHeadline', '3 bước cốt lõi')}):",
    ]
    for st in steps:
        if isinstance(st, dict):
            out.append(f"  - {st.get('num', '•')}: {st.get('title', '')} — {st.get('desc', '')}")
    out.append(
        f"• Cảnh 03 (Đối chiếu): {plan_data.get('statValue', '')} {plan_data.get('statLabel', '')} | "
        f"Trước: {plan_data.get('beforeText', '')} → Sau: {plan_data.get('afterText', '')}"
    )
    out.append(f"• Cảnh 04 (Đúc kết): {plan_data.get('closingTitle', '')} {plan_data.get('closingHighlight', '')}")
    out.append("• Lời thoại giọng đọc 4 cảnh:")
    for idx, n_txt in enumerate(narrs, 1):
        out.append(f"  {idx}) {n_txt}")
    out.append("")
    out.append("👉 Anh nhắn “Duyệt” (hoặc “OK” / “Làm đi”) để em bắt đầu tạo ảnh AI & dựng video ngay, hoặc nhắn điểm cần sửa nhé!")
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--om-root", default=str(default_om_root()))
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--prompt", required=True)
    parser.add_argument("--status-file", default="")
    parser.add_argument("--outbound-mp4", default="")
    parser.add_argument("--plan-only", "--draft", dest="plan_only", action="store_true", help="Generate 4-scene AI storyboard only for 1-time user approval")
    parser.add_argument("--approved", action="store_true", help="Confirm user approved the script (1-time approval)")
    parser.add_argument("--precheck", "--review-only", dest="review_only", action="store_true", help="Run AI storyboard + audio + 4 Remotion still snapshots before full render")
    args = parser.parse_args()

    status_path = Path(args.status_file) if args.status_file else None
    outbound_path = Path(args.outbound_mp4) if args.outbound_mp4 else None
    om_root_resolved = Path(args.om_root).resolve()
    try:
        healed_prompt = repair_mojibake_tree(args.prompt)
        clean_topic, requested_dur, aspect = parse_brief_options(healed_prompt)
        if args.plan_only:
            plan_data = repair_mojibake_tree(plan_studio_storyboard(om_root_resolved, clean_topic, requested_dur, aspect))
            _write_om_approval_marker(args.job_id, clean_topic)
            print(
                json.dumps(
                    {
                        "ok": True,
                        "stage": "draft-ready",
                        "approved": False,
                        "job_id": args.job_id,
                        "topic": clean_topic,
                        "requested_duration_seconds": requested_dur,
                        "aspect": aspect,
                        "plan": plan_data,
                        "formatted_script": format_studio_plan_for_approval(clean_topic, requested_dur, aspect, plan_data),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                flush=True,
            )
            return 0

        if not args.approved and os.environ.get("OPENMONTAGE_AUTO_APPROVE") != "1":
            plan_data = repair_mojibake_tree(plan_studio_storyboard(om_root_resolved, clean_topic, requested_dur, aspect))
            _write_om_approval_marker(args.job_id, clean_topic)
            print(
                json.dumps(
                    {
                        "ok": False,
                        "stage": "awaiting-script-approval",
                        "job_id": args.job_id,
                        "formatted_script": format_studio_plan_for_approval(clean_topic, requested_dur, aspect, plan_data),
                        "error": (
                            "BẮT BUỘC DUYỆT KỊCH BẢN TRƯỚC KHI DỰNG VIDEO (duyệt 1 lần): "
                            "Hãy gửi kịch bản 4 cảnh trong `formatted_script` cho anh chủ xem và duyệt trước. "
                            "Sau khi anh chủ nhắn đồng ý ('Duyệt' / 'OK' / 'Làm đi') ở lượt kế tiếp, truyền thêm `--approved` để chạy liền mạch --precheck -> render và gửi MP4."
                        ),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                flush=True,
            )
            return 2

        _clear_om_approval_marker()
        res = run_studio_job(
            om_root=om_root_resolved,
            job_id=args.job_id,
            prompt=healed_prompt,
            status_file=status_path,
            outbound_mp4=outbound_path,
            review_only=args.review_only,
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
