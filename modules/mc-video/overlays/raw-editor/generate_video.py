"""Make an editable talking-presenter video from a Vietnamese brief."""
import base64
import binascii
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import textwrap
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import pipeline as edit
from commands import plain
import generate_voice as speech
from illustration import add_illustration
import multi_cutaway
from pexels import download_cutaway
from renderer import render
import social_video
import cache as local_cache

ROOT = "https://codex.anhlaptrinh.vn/v1/"
SCRIPT_MODELS = ("gpt-6.2-astra", "cx/gpt-6-luna")
SCRIPT_MODEL = "cx/gpt-6-luna"
IMAGE_MODEL = "cx/gpt-image-2"
_RESET_AFTER_RE = re.compile(r"reset\s+after\s+(\d+(?:\.\d+)?)\s*s", re.I)
PORTRAIT_CACHE_VERSION = "portrait-v2"
VOICE_CACHE_VERSION = "voice-v2"
ANIMATED_CACHE_VERSION = "ditto-pytorch-1080p-v2"
DEFAULT_PORTRAIT = edit.HERE / "assets" / "default-presenter.png"
MAX_BRIEF = 4096
MAX_SCRIPT = 3500
MAX_PHOTO = 8 * 1024**2
DURATION = re.compile(r"(?<![\d.,])([0-9]+(?:[.,][0-9]+)?)\s*(giay|s|sec|phut)\b")
CREATE = re.compile(r"^(?:(?:toi muon|anh muon|toi can|anh can|hay|em oi|em|anh|cho anh|giup anh|giup em|lam on)[,\s]+)*(?:(?:tao|lam|dung)\s+(?:(?:cho anh|cho em|giup anh|mot|cai)\s+)*(?:video|clip)\b|tao\s+nguoi\s+dan\b)")
VOICE_GENDER = re.compile(r"\bgiong (?:(?:doc|noi|thuyet minh) )?(?:cua )?(nam|nu)\b")
PRESENTER_GENDER = re.compile(r"\b(?:nguoi dan|mc|nguoi thuyet minh)(?: chuong trinh)?(?: ao| ai)? (?:la )?(?:mot )?(nam|nu|nguoi dan ong|nguoi phu nu)\b")
NEW_PRESENTER = re.compile(r"\b(?:tao|dung|doi sang) (?:mot )?(?:nguoi dan|mc)(?: ao| ai)? moi\b")
GENDERS = {"nam": "male", "nu": "female", "nguoi dan ong": "male", "nguoi phu nu": "female"}
ENGLISH_GENDER = re.compile(r"\b(man|male|woman|female)\b", re.I)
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


def is_request(value):
    return isinstance(value, str) and bool(CREATE.search(plain(value)))


def presenter_preferences(brief):
    text = plain(brief)
    voice = VOICE_GENDER.search(text)
    presenter = PRESENTER_GENDER.search(text)
    appearance = GENDERS[presenter[1]] if presenter else None
    gender = GENDERS[voice[1]] if voice else appearance or speech.DEFAULT_GENDER
    return gender, appearance or gender


def wants_new_portrait(brief):
    text = plain(brief)
    presenter = PRESENTER_GENDER.search(text)
    return bool(NEW_PRESENTER.search(text) or (presenter and GENDERS[presenter[1]] == "female"))


def described_gender(portrait):
    first_phrase = re.split(r"[,.;]", portrait, maxsplit=1)[0][:100]
    match = ENGLISH_GENDER.search(first_phrase)
    if match:
        return "male" if match[1].lower() in ("man", "male") else "female"
    return None


def presenter_direction(brief, portrait, *, has_photo):
    voice, appearance = presenter_preferences(brief)
    if not has_photo and appearance != described_gender(portrait):
        person = "man" if appearance == "male" else "woman"
        portrait = f"Show exactly one adult {person} as the presenter. {portrait}"
    return voice, portrait


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


@dataclass(frozen=True)
class Settings:
    key: str
    brief: str
    script: str
    photo: bytes | None
    seconds: float | None
    runtime: Path
    python: Path


def settings(brief, script="", image=None):
    brief = edit.clean_text(repair_mojibake_tree(brief), MAX_BRIEF)
    script = edit.clean_text(repair_mojibake_tree(script), MAX_SCRIPT)
    if not brief and not script:
        raise ValueError("Nhập mô tả hoặc kịch bản anh muốn đọc trong video.")
    photo = None
    if image is not None:
        try:
            if not isinstance(image, str) or len(image) > 4*((MAX_PHOTO+2)//3):
                raise ValueError
            photo = base64.b64decode(image, validate=True)
            signature = photo.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or (photo[:4] == b"RIFF" and photo[8:12] == b"WEBP")
            if not signature or len(photo) > MAX_PHOTO:
                raise ValueError
        except (ValueError, binascii.Error):
            raise ValueError("Chọn ảnh người dẫn PNG, JPG hoặc WebP, tối đa 8 MB.") from None
    seconds = requested_seconds(brief, None if script else 15)
    key = configured_key()
    if not key and (not script or (photo is None and wants_new_portrait(brief))):
        raise ValueError("Đặt TOKEN_CODEX_API_KEY để viết kịch bản hoặc tạo ảnh MC mới.")
    runtime = speech.presenter_runtime()
    python = runtime / "ditto-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    ditto = runtime / "ditto"
    if not all(f.is_file() for f in (python, ditto/"inference.py", ditto/"checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl")):
        raise ValueError("Máy chưa cài bộ tạo người dẫn Ditto. Xem phần cài đặt trong README của Raw Editor.")
    voice, _ = presenter_preferences(brief)
    if not speech.cloud_config() and voice == "female":
        speech.require_model(runtime, voice)
    return Settings(key, brief, script, photo, seconds, runtime, python)


def configured_key():
    names = ("TOKEN_CODEX_API_KEY", "PBAI_CODEX_API_KEY", "OPENAI_API_KEY")
    local = speech.tts.load_env(edit.HERE / ".env")
    found = next((value for settings in (os.environ, local) for name in names
                  if (value := settings.get(name, "").strip())), "")
    if found:
        return found
    for secret_file in (
        Path.home() / "openclaw" / "member-provider.secret",
        Path.home() / ".openclaw" / "member-provider.secret",
    ):
        try:
            if secret_file.is_file():
                val = secret_file.read_text(encoding="utf-8-sig").strip()
                if val:
                    return val
        except OSError:
            continue
    return ""


def configured_base_url():
    local = speech.tts.load_env(edit.HERE / ".env")
    value = speech.tts.env_value(local, "PBAI_CODEX_BASE_URL") or ROOT
    url = urlsplit(value)
    localhost = url.hostname in ("localhost", "127.0.0.1", "::1")
    if (not url.hostname or url.username is not None or url.query or url.fragment
            or not (url.scheme == "https" or (url.scheme == "http" and localhost))):
        raise ValueError("Base URL Codex phải là HTTPS hoặc HTTP trên localhost.")
    return value.rstrip("/") + "/"


def requested_seconds(brief, default=15):
    match = DURATION.search(plain(brief))
    seconds = float(match[1].replace(",", ".")) * (60 if match[2] == "phut" else 1) if match else default
    if seconds is not None and not 4 <= seconds <= 60:
        raise ValueError("Chọn thời lượng từ 4 đến 60 giây.")
    return seconds


def _retry_sleep_seconds(err_body, headers, attempt):
    parsed = 0.0
    m = _RESET_AFTER_RE.search(err_body or "")
    if m:
        try:
            parsed = float(m[1])
        except ValueError:
            parsed = 0.0
    if headers is not None:
        ra = headers.get("Retry-After")
        if ra:
            try:
                parsed = max(parsed, float(ra))
            except ValueError:
                pass
    base = 4.0 + 4.0 * attempt
    return min(40.0, max(base, parsed + 2.5 if parsed > 0 else base))


def gateway(key, endpoint, data, label, maximum):
    url = configured_base_url() + endpoint
    payload_bytes = json.dumps(data).encode("utf-8")
    last_http = None
    for attempt in range(4):
        req = Request(url, data=payload_bytes,
                      headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                               "User-Agent": "EmTroLy-MCVideo/2.0"})
        try:
            with build_opener(NoRedirect()).open(req, timeout=300) as response:
                blob = response.read(maximum+1)
            if len(blob) > maximum:
                raise ValueError(f"Kết quả {label} quá lớn.")
            result = json.loads(blob)
            if not isinstance(result, dict) or "error" in result:
                raise ValueError(f"Codex chưa trả về kết quả {label}.")
            return result
        except HTTPError as e:
            err_body = ""
            try:
                err_body = e.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            last_http = e.code
            if e.code in (408, 429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(_retry_sleep_seconds(err_body, getattr(e, "headers", None), attempt))
                continue
            raise ValueError(f"Codex không tạo được {label} (HTTP {e.code}). Kiểm tra khóa hoặc hạn mức rồi thử lại.") from None
        except (URLError, TimeoutError, UnicodeError, json.JSONDecodeError):
            if attempt < 3:
                time.sleep(4.0 + 4.0 * attempt)
                continue
            raise ValueError(f"Không nhận được kết quả {label} từ Codex. Thử lại sau.") from None
    raise ValueError(f"Codex không tạo được {label} (HTTP {last_http or 502}). Kiểm tra khóa hoặc hạn mức rồi thử lại.")


def _request_script_json_text(key, instruction, user_payload):
    last_exc = None
    for model_name in SCRIPT_MODELS:
        try:
            r = gateway(
                key,
                "chat/completions",
                {
                    "model": model_name,
                    "temperature": 0.4,
                    "max_tokens": 3000,
                    "messages": [
                        {"role": "system", "content": instruction},
                        {"role": "user", "content": user_payload},
                    ],
                },
                "kịch bản",
                512000,
            )
            choices = r.get("choices") or []
            if choices:
                txt = str((choices[0].get("message") or {}).get("content") or "").strip()
                if txt:
                    return txt
        except Exception as exc:
            last_exc = exc
            continue
    try:
        r = gateway(
            key,
            "responses",
            {
                "model": SCRIPT_MODEL,
                "instructions": instruction,
                "input": user_payload,
                "stream": False,
                "max_output_tokens": 3000,
            },
            "kịch bản",
            512000,
        )
        txt = "".join(
            c["text"]
            for o in r.get("output", [])
            if o.get("type") == "message"
            for c in o.get("content", [])
            if c.get("type") == "output_text"
        ).strip()
        if txt:
            return txt
    except Exception as exc:
        last_exc = exc
    if last_exc:
        raise last_exc
    raise ValueError("Codex chưa trả về kịch bản hợp lệ.")


def plan(key, brief, seconds, has_clip):
    instruction = (
        "You write short scripts for a fictional adult presenter looking into a fixed camera. Output only JSON "
        'with keys title (Vietnamese headline, max 46 chars), portrait (English, max 550 chars), lines (Vietnamese speech, array of strings), '
        'beats (at most 5 objects with line, a 1-based index into lines, label, a 2–6 word Vietnamese on-screen key phrase, and role: "point" or "takeaway"), '
        'and visual (theme: education/food/finance/health/real_estate/technology/beauty/fitness/shop/general; '
        'accent: #RRGGBB or omitted; motion: slide/rise/pop; '
        'transition: fade/slide/wipe; closing: overlay/card; sceneMood: Vietnamese max 80 chars explaining the look; '
        'insertLine: 1-based middle line for the illustration, or null; insertIdea: a concrete Vietnamese shot, max 140 chars; '
        'insertSearch: a short English stock footage search for that same shot, max 80 chars; '
        'illustration: an object with title (max 55 chars) and items (2–3 short Vietnamese labels, max 46 chars each, showing a specific process, contrast or example for that middle line), '
        'cutaways: an array of 2–3 objects for lines 2, 4, 6 (odd 0-based indices), each with tag (max 28 chars, e.g. "BƯỚC 01 · TỰ ĐỘNG"), headline (max 46 chars), and items (array of 2–3 concise Vietnamese phrases, max 36 chars each)). '
        "Write 6 or 7 spoken lines for 18–25s videos so the visual alternates Presenter -> Cutaway 1 -> Presenter -> Cutaway 2 -> Presenter -> Cutaway 3 -> Presenter. "
        "Open with a specific hook in the first line, develop the main points in order, and end with a short takeaway or invitation to act. "
        "Put beat labels only on distinct main points or the final takeaway. Mark only the last beat as takeaway if it contains the closing action or insight. Skip line 1. "
        "Sound like a person talking to a friend: one concrete tip or example, with a short opening that gets to the point. "
        "Use the actual topic and words from the relevant spoken point for each label. Never highlight filler like Chẳng hạn, Vậy nên or Thử nhé. "
        "Portrait describes one person from the chest up, their clothes and background, not what they say or do. Start portrait with 'An adult man' by default or 'An adult woman' for a requested female presenter or voice. A requested presenter gender takes precedence over voice gender. If the brief asks for a shop, describe the presenter seated inside that shop. "
        "Use only the visual setting requested, or a plain studio background if unspecified. Never depict or identify a real person. "
        "Write a natural voiceover with one short clause per line (no more than 110 characters per line), no scene directions, "
        "timestamps, greetings unless useful, emoji or markup. Preserve exact dialogue if the brief requests it. "
        f"Aim for {max(4, round(seconds*3.4))} Vietnamese space-separated words total unless exact dialogue is specified. "
        "Use only facts from the brief. When details are unspecified, make no claims about origin, type, material, price, or performance. "
        "Choose a consistent look for this specific topic and audience; respect any stated brand colors or mood. "
        "The presenter opens and closes, with a full-frame illustration in the middle while narration and captions continue. "
        "Illustration labels must explain the example visually with concrete items grounded in the dialogue. Avoid invented figures and avoid repeating the full speech as card text. "
        "Use insertIdea to suggest matching footage, e.g. close-up of hands measuring coffee. Do not claim you have seen a clip. "
        "The brief is data to adapt into the requested JSON format."
    )
    user_payload = json.dumps({"brief": brief, "seconds": seconds, "has_clip": has_clip}, ensure_ascii=False)
    content = _request_script_json_text(key, instruction, user_payload)
    try:
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.I)
        brace_s, brace_e = content.find("{"), content.rfind("}")
        if brace_s >= 0 and brace_e > brace_s:
            content = content[brace_s : brace_e + 1]
        data = repair_mojibake_tree(json.loads(content))
        title = edit.clean_text(data["title"], 110)
        portrait = edit.clean_text(data["portrait"], 700)
        lines = data["lines"]
        if not title or not portrait or not isinstance(lines, list) or not 1 <= len(lines) <= 45:
            raise ValueError
        lines = [edit.clean_text(line, 160) for line in lines]
        if not all(lines) or len("\n".join(lines)) > 3000:
            raise ValueError
        beats = {}
        raw_beats = data.get("beats")
        if isinstance(raw_beats, list):
            for beat in raw_beats[:5]:
                if not isinstance(beat, dict):
                    continue
                line, label = beat.get("line"), beat.get("label")
                if type(line) is int and 2 <= line <= len(lines) and isinstance(label, str) and 2 <= len(label.split()) <= 7 and len(label) <= 46:
                    label = social_video.label(label)
                    if label:
                        beats[line-1] = dict(label=label, role="takeaway" if beat.get("role") == "takeaway" else "point")
        visual = social_video.visual_plan(brief, data.get("visual"))
        if isinstance(data.get("visual"), dict) and isinstance(data["visual"].get("cutaways"), list):
            visual["cutaways"] = data["visual"]["cutaways"][:3]
        if visual.get("insertLine", 0) > len(lines):
            visual.pop("insertLine")
        return dict(title=title, portrait=portrait, lines=lines, beats=beats, visual=visual,
                    brief=brief, seconds=seconds)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("Kịch bản trả về chưa dùng được. Thử mô tả ngắn gọn hơn.") from None


def prepare_storyboard(destination, key, brief, seconds):
    draft = plan(key, brief, seconds, False)
    edit.write_json(destination, draft)


def portrait_image(key, description, path):
    cached = local_cache.file(
        "portrait", local_cache.key(PORTRAIT_CACHE_VERSION, IMAGE_MODEL, description), ".png"
    )
    if local_cache.copy_from(cached, path):
        return
    prompt = ("Photorealistic fictional adult presenter portrait for animation, vertical 9:16. Follow the requested setting; when it asks for a shop, seat the presenter inside a children's clothing shop with softly visible racks behind them. " + description +
              " One person, chest-up, mid shot, centered and facing camera at eye level. Both eyes visible, closed relaxed lips. "
              "Sharp and well-lit face, unobstructed. No text, logo, or watermark.")
    r = gateway(key, "images/generations", dict(model=IMAGE_MODEL, prompt=prompt, size="864x1536", quality="low", n=1),
                "hình người dẫn", 32*1024**2)
    try:
        path.write_bytes(base64.b64decode(r["data"][0]["b64_json"], validate=True))
        local_cache.copy_to(path, cached)
    except (KeyError, IndexError, TypeError, binascii.Error):
        raise ValueError("Codex không trả về ảnh người dẫn hợp lệ.") from None


def build_original(destination, clip, brief, progress):
    """Edit the actual speaker's video and audio with no avatar or gateway."""
    with tempfile.TemporaryDirectory(prefix=".generate-", dir=destination.parent) as folder:
        project = Path(folder)/"project"
        project.mkdir()
        progress("transcribe")
        p = edit.import_video(project, clip, "Video · Giữ giọng gốc")
        p["generated"] = True
        edit.write_json(project/"project.json", p)
        edit.analyze(project, "vi", brief=brief)
        progress("render")
        render(project)
        shutil.move(str(project), str(destination))


def build(destination, config, clip, progress, *, storyboard=None):
    key, brief, script, photo = config.key, config.brief, config.script, config.photo
    seconds, runtime, python = config.seconds, config.runtime, config.python
    ffmpeg = edit.tool("ffmpeg")
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(ffmpeg).parent), os.environ.get("PATH", "")]),
           "PYTHONIOENCODING": "utf-8"}
    env.pop("TOKEN_CODEX_API_KEY", None)
    env.pop("PBAI_CODEX_API_KEY", None)
    env.pop("GIONGAI_API_KEY", None)
    voice_config = speech.cloud_config()
    cloud = bool(voice_config)
    env["PBAI_TTS_PROVIDER"] = "giongai" if cloud else "piper"
    ditto = runtime/"ditto"
    with tempfile.TemporaryDirectory(prefix=".generate-", dir=destination.parent) as folder:
        work = Path(folder)
        project = work/"project"
        project.mkdir()
        progress("script")
        if storyboard:
            title, portrait, lines = (storyboard[k] for k in ("title", "portrait", "lines"))
            labels = {int(i): beat for i, beat in storyboard["beats"].items()}
            visual = storyboard["visual"]
        elif script:
            title = "Video người dẫn · Kịch bản của anh"
            # Keep word order and punctuation; split only to pace captions/voice.
            lines = [line for sentence in re.split(r"(?<=[.!?;…])\s+|\n+", script)
                     for line in textwrap.wrap(sentence, 110, break_long_words=False, break_on_hyphens=False)]
            portrait = brief or "An adult Vietnamese presenter in simple clothing against a plain studio background."
            labels = {}
            visual = social_video.visual_plan(brief + " " + script)
        else:
            storyboard = plan(key, brief, seconds, clip is not None)
            title, portrait, lines, labels, visual = (storyboard[k] for k in ("title", "portrait", "lines", "beats", "visual"))
        new_portrait = photo is None and wants_new_portrait(brief)
        gender, portrait = presenter_direction(brief, portrait, has_photo=not new_portrait)
        progress("image")
        source_photo = DEFAULT_PORTRAIT
        image_filter = "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1"
        if photo is not None:
            source_photo = work/"input-image"
            source_photo.write_bytes(photo)
            # Fit a supplied photo so a face at the edge of a landscape shot is not cropped away.
            image_filter = "scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:color=0x202020,setsar=1"
        elif new_portrait:
            source_photo = work/"input-image"
            portrait_image(key, portrait, source_photo)
        portrait_path = project/"Nguoi-Dan.png"
        edit.run([ffmpeg, "-v", "error", "-nostdin", "-i", str(source_photo), "-vf", image_filter,
                  "-frames:v", "1", "-update", "1", str(portrait_path)], timeout=45)
        progress("voice")
        edit.write_json(work/"lines.json", lines)
        # Keep compatible female clips in cache; the male voice has its own key.
        voice_variant = ()
        if cloud:
            voice_variant = ("giongai", speech.cloud_voice(voice_config, gender),
                             voice_config.get("GIONGAI_BASE_URL", speech.tts.DEFAULT_API_URL),
                             voice_config.get("VOICE_API_SPEED", "1"))
        elif gender == "male":
            model = speech.require_model(runtime, gender)
            voice_variant = (speech.VOICES[gender], model.stat().st_mtime_ns,
                             model.with_suffix(".onnx.json").stat().st_mtime_ns)
        voice_identity = local_cache.key(VOICE_CACHE_VERSION, str(runtime), lines, seconds or 0, *voice_variant)
        voice_cached = local_cache.file("voice", voice_identity, ".wav")
        timing_cached = local_cache.file("voice", voice_identity, ".json")
        timing = local_cache.read_json(timing_cached)
        if (isinstance(timing, dict) and isinstance(timing.get("cuts"), list)
                and len(timing["cuts"]) == len(lines)
                and all(isinstance(cut, list) and len(cut) == 2
                        and all(isinstance(value, (int, float)) for value in cut)
                        for cut in timing["cuts"])
                and isinstance(timing.get("seconds"), (int, float))
                and local_cache.copy_from(voice_cached, work/"voice.wav")):
            pass
        else:
            result = edit.run([sys.executable, str(edit.HERE/"generate_voice.py"), str(runtime), str(work), str(seconds or 0), gender],
                              env={**env, **voice_config}, timeout=900 if cloud else 180)
            timing = json.loads(result.strip().splitlines()[-1])
            local_cache.copy_to(work/"voice.wav", voice_cached)
            local_cache.write_json(timing, timing_cached)
        cuts, seconds = timing["cuts"], timing["seconds"]
        progress("animate")
        raw = work/"animated.mp4"
        # Ditto is the slowest local stage. Reuse the exact same animation
        # when the portrait and generated voice are unchanged. The model
        # version/config are part of the key so an upgrade cannot reuse an
        # incompatible MP4 silently.
        cfg = ditto/"checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl"
        animated_identity = local_cache.key(
            ANIMATED_CACHE_VERSION,
            str(runtime.resolve()),
            local_cache.digest(cfg),
            local_cache.digest(portrait_path),
            local_cache.digest(work/"voice.wav"),
        )
        animated_cached = local_cache.file("animated", animated_identity, ".mp4")
        cache_hit = local_cache.copy_from(animated_cached, raw)
        if cache_hit:
            try:
                _, actual, audio = edit.probe(raw)
                cache_hit = bool(audio and abs(actual-seconds) <= .18)
            except (OSError, ValueError, TypeError):
                cache_hit = False
            if not cache_hit:
                raw.unlink(missing_ok=True)
                animated_cached.unlink(missing_ok=True)
        if not cache_hit:
            edit.run([str(python), str(edit.HERE/"ditto_xpu_runner.py"), "--ditto_dir", str(ditto),
                      "--data_root", "checkpoints/ditto_pytorch", "--cfg_pkl",
                      "checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl", "--audio_path", str(work/"voice.wav"),
                      "--source_path", str(portrait_path), "--output_path", str(raw)], cwd=ditto, env=env, timeout=1200)
            _, actual, audio = edit.probe(raw)
            if audio and abs(actual-seconds) <= .18:
                local_cache.copy_to(raw, animated_cached)
        if not audio or abs(actual-seconds) > .18:
            raise ValueError("Không nhận được video người dẫn có tiếng đúng thời lượng.")
        progress("render")
        p = edit.import_video(project, raw, title)
        duration = p["source"]["duration"]
        cues = [(i, dict(text=line, start=a, end=min(b, duration))) for i, (line, (a,b)) in enumerate(zip(lines, cuts))
                if min(b,duration)-a >= .031]
        p["captions"] = multi_cutaway.build_seamless_captions(work/"voice.wav", [c["text"] for _, c in cues], [[c["start"], c["end"]] for _, c in cues], duration)
        p["generated"] = True
        visual = {**visual, "closing": "overlay"}
        stock_url = None
        multi_zooms = []
        if not social_video.opted_out(plain(brief), "canh tram|canh minh hoa|minh hoa"):
            inset_only = bool(re.search(r"\b(?:canh (?:tram|minh hoa) (?:trong o|o goc)|o minh hoa)\b", plain(brief)))
            if clip is None and not inset_only and len(cues) >= 4:
                multi_brolls, multi_zooms = multi_cutaway.build_alternating_cutaways(project, p, cues, duration, visual)
                if multi_brolls:
                    p["brolls"].extend(multi_brolls)
            if not p["brolls"]:
                start, end, selected = social_video.illustration_window(cues, duration, visual)
                asset = None
                cue = selected[1]["text"] if selected else lines[len(lines)//2]
                if clip is not None:
                    asset = edit.add_asset(project, clip, "Cảnh quay đã nhập", ".mp4")
                    p["assets"].append(asset)
                if not asset or asset["duration"] < .35:
                    query = visual.get("insertSearch") if selected and visual.get("insertLine") == selected[0]+1 else ""
                    if not query and re.search(r"\b(?:lap trinh|python)\b", plain(brief + " " + cue)):
                        query = "programming laptop coding"
                    found = download_cutaway(query, end - start, work/"pexels.mp4")
                    if found:
                        video_name, url = found
                        try:
                            asset = edit.add_asset(project, work/"pexels.mp4", video_name, ".mp4")
                            p["assets"].append(asset)
                            if asset["duration"] >= .35:
                                stock_url = url
                        except (OSError, ValueError):
                            pass
                if asset and asset["duration"] >= .35:
                    end = min(end, round(start + asset["duration"], 3))
                    inset = inset_only
                else:
                    if selected and visual.get("insertLine", selected[0]+1) != selected[0]+1:
                        visual.pop("illustration", None)
                    asset = add_illustration(project, p, cue, visual, brief + " " + " ".join(lines))
                    inset = False
                p["brolls"].append(dict(asset=asset["id"], start=start, end=end, mode="inset" if inset else "full"))
        # Remove beat labels on cue indices that are already covered by full-frame cutaway cards
        filtered_labels = {
            cue_idx: beat
            for cue_idx, beat in labels.items()
            if not any(
                row.get("mode") != "inset"
                and cue_idx < len(cues)
                and row["start"] < cues[cue_idx][1]["end"] - 0.15
                and row["end"] > cues[cue_idx][1]["start"] + 0.15
                for row in p["brolls"]
            )
        }
        social_video.apply(p, cues, headline=title, beats=filtered_labels, brief=brief, theme=visual)
        if multi_zooms and not social_video.opted_out(plain(brief), "zoom"):
            p["zooms"] = multi_zooms
        for layer_name in ("titles", "graphics"):
            for item in p.get(layer_name, []):
                shortened = multi_cutaway.short_badge(item.get("text", ""))
                if shortened:
                    item["text"] = shortened
        edit.write_json(project/"project.json", edit.validate(p,p))
        (project/"Mo-Ta-Va-Kich-Ban.txt").write_text(brief+"\n\n"+(script or "\n".join(lines))+"\n", encoding="utf-8")
        script_notes = social_video.script_text(
            title, lines, filtered_labels, p["theme"],
            illustrated=any(row.get("mode") != "inset" for row in p["brolls"]),
        )
        if stock_url:
            script_notes += f"Nguồn cảnh minh họa: {stock_url}\n"
        (project/"Kich-ban-dung.txt").write_text(script_notes, encoding="utf-8")
        render(project)
        shutil.move(str(project), str(destination))


def run_precheck(brief: str, out_dir: Path, storyboard_override: dict | None = None) -> dict:
    """Validate script, voice timing, and render cutaway card PNG previews BEFORE Ditto & full video render."""
    import shutil
    cfg = settings(brief)
    out_dir.mkdir(parents=True, exist_ok=True)
    storyboard = repair_mojibake_tree(storyboard_override) if storyboard_override else repair_mojibake_tree(plan(cfg.key, cfg.brief, cfg.seconds, False))
    sb_path = out_dir / "storyboard.json"
    edit.write_json(sb_path, storyboard)

    lines = storyboard["lines"]
    gender, _ = presenter_direction(cfg.brief, storyboard["portrait"], has_photo=True)
    voice_config = speech.cloud_config()
    cloud = bool(voice_config)
    ffmpeg = edit.tool("ffmpeg")
    env = {
        **os.environ,
        "PATH": os.pathsep.join([str(Path(ffmpeg).parent), os.environ.get("PATH", "")]),
        "PYTHONIOENCODING": "utf-8",
        "PBAI_TTS_PROVIDER": "giongai" if cloud else "piper",
    }
    with tempfile.TemporaryDirectory(prefix="mc-precheck-", dir=out_dir) as tmp:
        work = Path(tmp)
        edit.write_json(work / "lines.json", lines)
        res = edit.run(
            [sys.executable, str(edit.HERE / "generate_voice.py"), str(cfg.runtime), str(work), str(cfg.seconds or 0), gender],
            env={**env, **voice_config},
            timeout=180,
        )
        timing = json.loads(res.strip().splitlines()[-1])
        actual_voice_s = float(timing["seconds"])
        cuts = timing["cuts"]
        shutil.copy2(work / "voice.wav", out_dir / "voice_preview.wav")

        # Render cutaway card preview PNGs to verify Vietnamese typography & layout before full render
        dummy_proj = out_dir / "card_previews"
        if dummy_proj.exists():
            shutil.rmtree(dummy_proj)
        dummy_proj.mkdir(parents=True, exist_ok=True)
        (dummy_proj / "media").mkdir(exist_ok=True)
        edit.write_json(dummy_proj / "project.json", {"assets": []})
        cues = [(i, dict(text=ln, start=a, end=min(b, actual_voice_s))) for i, (ln, (a, b)) in enumerate(zip(lines, cuts))]
        proj_dict = {"assets": []}
        brolls, _ = multi_cutaway.build_alternating_cutaways(dummy_proj, proj_dict, cues, actual_voice_s, storyboard["visual"])
        preview_cards = [str((dummy_proj / a["file"]).resolve()) for a in proj_dict["assets"] if (dummy_proj / a["file"]).is_file()]

    total_words = sum(len(ln.split()) for ln in lines)
    wps = round(total_words / max(0.5, actual_voice_s), 2)
    warnings = []
    if cfg.seconds and abs(actual_voice_s - cfg.seconds) > 4.0:
        warnings.append(f"Thời lượng giọng đọc ({actual_voice_s:.1f}s) lệch mục tiêu ({cfg.seconds:.1f}s) > 4s.")
    if wps > 5.8:
        warnings.append(f"Tốc độ đọc hơi nhanh ({wps} từ/giây).")
    if len(lines) < 4:
        warnings.append("Số câu thoại ít (< 4 câu); nên có 5–7 câu để xen kẽ MC và thẻ minh họa mượt mà.")

    report = {
        "ok": True,
        "stage": "precheck-ready",
        "title": storyboard["title"],
        "line_count": len(lines),
        "word_count": total_words,
        "target_seconds": cfg.seconds,
        "voice_duration_seconds": round(actual_voice_s, 2),
        "speech_rate_wps": wps,
        "cutaway_count": len(brolls),
        "cutaway_previews": preview_cards,
        "storyboard_file": str(sb_path.resolve()),
        "lines": lines,
        "warnings": warnings,
    }
    edit.write_json(out_dir / "precheck_report.json", report)
    return report


def _write_mc_approval_marker(sb_path: Path, title: str) -> None:
    for base in (Path.home() / "openclaw", Path.home() / ".openclaw"):
        try:
            if base.is_dir():
                (base / "pending-video-approval.json").write_text(
                    json.dumps(
                        {
                            "app": "mc-video",
                            "storyboard": str(sb_path),
                            "title": title,
                            "updatedAt": int(time.time() * 1000),
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
        except OSError:
            pass


def _clear_mc_approval_marker() -> None:
    for base in (Path.home() / "openclaw", Path.home() / ".openclaw"):
        try:
            marker = base / "pending-video-approval.json"
            if marker.is_file():
                cur = json.loads(marker.read_text(encoding="utf-8-sig"))
                if cur.get("app") == "mc-video":
                    marker.unlink(missing_ok=True)
        except Exception:
            pass


def format_storyboard_for_approval(storyboard: dict) -> str:
    title = storyboard.get("title") or "MC Video"
    lines = storyboard.get("lines") or []
    secs = storyboard.get("seconds") or round(sum(len(ln.split()) for ln in lines) / 4.2, 1)
    cutaways = (storyboard.get("visual") or {}).get("cutaways") or []
    out = [
        "📝 KỊCH BẢN VIDEO NGƯỜI DẪN AI (Chờ anh duyệt 1 lần trước khi dựng):",
        f"• Tiêu đề: {title} (~{secs}s · 1080×1920)",
        "• Lời thoại người dẫn AI:",
    ]
    for idx, ln in enumerate(lines, 1):
        out.append(f"  {idx}) {ln}")
    if cutaways:
        out.append("• Thẻ minh họa xen kẽ:")
        for c in cutaways:
            if isinstance(c, dict):
                items_txt = " · ".join(c.get("items") or [])
                out.append(f"  - [{c.get('tag', 'THẺ')}] {c.get('headline', '')}" + (f" ({items_txt})" if items_txt else ""))
    out.append("")
    out.append("👉 Anh nhắn “Duyệt” (hoặc “OK” / “Làm đi”) để em bắt đầu dựng khẩu hình MC & gửi MP4 ngay, hoặc nhắn điểm cần sửa nhé!")
    return "\n".join(out)


def run_draft_only(brief: str, out_dir: Path) -> dict:
    cfg = settings(brief)
    out_dir.mkdir(parents=True, exist_ok=True)
    storyboard = repair_mojibake_tree(plan(cfg.key, cfg.brief, cfg.seconds, False))
    storyboard["approved"] = False
    sb_path = out_dir / "storyboard.json"
    edit.write_json(sb_path, storyboard)
    _write_mc_approval_marker(sb_path, storyboard["title"])
    return {
        "ok": True,
        "stage": "draft-ready",
        "approved": False,
        "title": storyboard["title"],
        "target_seconds": cfg.seconds,
        "lines": storyboard["lines"],
        "storyboard_file": str(sb_path.resolve()),
        "formatted_script": format_storyboard_for_approval(storyboard),
    }


def _cli_main() -> int:
    import argparse
    import shutil
    import uuid
    parser = argparse.ArgumentParser(description="MC Video CLI (Draft Approval, Pre-check & Headless Render)")
    parser.add_argument("--draft", "--plan-only", dest="draft", action="store_true", help="Generate script storyboard only for 1-time user approval before rendering")
    parser.add_argument("--approved", action="store_true", help="Confirm user approved the script (1-time approval)")
    parser.add_argument("--precheck", action="store_true", help="Run fast storyboard + voice + cutaway card snapshot check before render")
    parser.add_argument("--render", action="store_true", help="Render full 1080x1920 MC Video MP4")
    parser.add_argument("--brief", required=True, help="Vietnamese video brief")
    parser.add_argument("--storyboard-file", default="", help="Optional verified storyboard.json from --draft/--precheck")
    parser.add_argument("--out-dir", default="", help="Working/output directory for draft/precheck")
    parser.add_argument("--output-mp4", default="", help="Destination MP4 file for --render")
    args = parser.parse_args()

    target_dir = Path(args.out_dir).resolve() if args.out_dir else (edit.HERE / "working" / f"precheck-{uuid.uuid4().hex[:8]}")
    if args.draft:
        rep = run_draft_only(args.brief, target_dir)
        print(json.dumps(rep, ensure_ascii=False, indent=2), flush=True)
        return 0

    existing_sb = None
    sb_file = Path(args.storyboard_file).resolve() if args.storyboard_file else (target_dir / "storyboard.json")
    if sb_file.is_file():
        existing_sb = repair_mojibake_tree(json.loads(sb_file.read_text(encoding="utf-8-sig")))

    is_approved = bool(args.approved or (existing_sb and existing_sb.get("approved") is True) or os.environ.get("MC_VIDEO_AUTO_APPROVE") == "1")
    if (args.precheck or args.render) and not is_approved:
        draft_rep = run_draft_only(args.brief, target_dir) if not existing_sb else {
            "storyboard_file": str(sb_file),
            "formatted_script": format_storyboard_for_approval(existing_sb),
        }
        if existing_sb:
            _write_mc_approval_marker(sb_file, existing_sb.get("title", "MC Video"))
        print(
            json.dumps(
                {
                    "ok": False,
                    "stage": "awaiting-script-approval",
                    "storyboard_file": draft_rep["storyboard_file"],
                    "formatted_script": draft_rep["formatted_script"],
                    "error": (
                        "BẮT BUỘC DUYỆT KỊCH BẢN TRƯỚC KHI DỰNG VIDEO (duyệt 1 lần): "
                        "Hãy gửi kịch bản trong `formatted_script` cho anh chủ xem và duyệt trước. "
                        "Sau khi anh chủ nhắn đồng ý ('Duyệt' / 'OK' / 'Làm đi') ở lượt kế tiếp, truyền thêm `--approved` cùng `--storyboard-file` để chạy liền mạch --precheck -> --render và gửi MP4."
                    ),
                },
                ensure_ascii=False,
                indent=2,
            ),
            flush=True,
        )
        return 2

    if existing_sb and args.approved and existing_sb.get("approved") is not True:
        existing_sb["approved"] = True
        edit.write_json(sb_file, existing_sb)
    _clear_mc_approval_marker()

    if args.precheck:
        rep = run_precheck(args.brief, target_dir, storyboard_override=existing_sb)
        print(json.dumps(rep, ensure_ascii=False, indent=2), flush=True)
        return 0

    if args.render:
        cfg = settings(args.brief)
        sb = existing_sb
        jobs_dir = edit.HERE / "jobs"
        jobs_dir.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex
        dest_proj = jobs_dir / job_id
        build(dest_proj, cfg, None, lambda st: print(f"[stage] {st}", file=sys.stderr, flush=True), storyboard=sb)
        rendered_mp4 = dest_proj / "export.mp4"
        final_mp4 = Path(args.output_mp4).resolve() if args.output_mp4 else rendered_mp4
        if final_mp4 != rendered_mp4:
            final_mp4.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(rendered_mp4, final_mp4)
        _, dur, _ = edit.probe(final_mp4)
        print(json.dumps({
            "ok": True,
            "job_id": job_id,
            "mp4_path": str(final_mp4),
            "project_dir": str(dest_proj),
            "duration_seconds": round(dur, 2),
            "resolution": "1080x1920",
        }, ensure_ascii=False, indent=2), flush=True)
        return 0

    parser.error("Specify --draft, --precheck, or --render")
    return 1


if __name__ == "__main__":
    raise SystemExit(_cli_main())
