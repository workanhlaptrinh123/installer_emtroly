"""Local talking-head editing, independent of the publishing pipeline."""
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata
import uuid
from itertools import pairwise

HERE = Path(__file__).resolve().parent
JOBS = Path(os.environ.get("PBAI_RAW_JOBS", HERE / "jobs")).resolve()
FPS = 30
VIDEO = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
IMAGES = {".jpg", ".jpeg", ".png", ".webp"}
LAYERS = ("captions", "titles", "zooms", "graphics", "brolls")
POSITIONS = ("bottom-right", "bottom-left", "top-right", "top-left", "center")
MODEL = os.environ.get("PBAI_WHISPER_MODEL", "small")
SCALE = "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,setsar=1"


def tool(name):
    program = shutil.which(name)
    bundled = HERE.parent / "tools" / "ffmpeg" / (name + (".exe" if os.name == "nt" else ""))
    if not program and not bundled.is_file():
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if os.name == "nt" and local_app:
            la = Path(local_app)
            deps = la / "MemberInstaller" / "dependencies"
            if deps.is_dir():
                for ff_bin in sorted(deps.glob("ffmpeg-*/bin"), reverse=True):
                    cand = ff_bin / f"{name}.exe"
                    if cand.is_file():
                        return str(cand)
            wg_pkg_dir = la / "Microsoft" / "WinGet" / "Packages"
            wg_cands = [la / "Microsoft" / "WinGet" / "Links" / f"{name}.exe"]
            if wg_pkg_dir.is_dir():
                wg_cands.extend(p / f"{name}.exe" for p in sorted(wg_pkg_dir.glob("Gyan.FFmpeg*/*/bin"), reverse=True))
            wg_cands.append(Path(r"C:\ffmpeg\bin") / f"{name}.exe")
            for wg_cand in wg_cands:
                if wg_cand.is_file():
                    return str(wg_cand)
        else:
            unix_deps = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
            if unix_deps.is_dir():
                for ff_dir in sorted(unix_deps.glob("ffmpeg*"), reverse=True):
                    cand = (ff_dir / "bin" / name) if (ff_dir / "bin").is_dir() else (ff_dir / name)
                    if cand.is_file():
                        return str(cand)
            for sys_d in (Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/usr/bin")):
                if (sys_d / name).is_file():
                    return str(sys_d / name)
        raise ValueError(f"Không tìm thấy {name}. Cài FFmpeg và thêm vào PATH.")
    return program or str(bundled)


def hyperframes():
    node = shutil.which("node")
    if not node and os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            deps = Path(local_app) / "MemberInstaller" / "dependencies"
            if deps.is_dir():
                for nd in sorted(deps.glob("node-v*"), reverse=True):
                    cand = nd / "node.exe"
                    if cand.is_file():
                        node = str(cand)
                        break
        if not node and Path(r"C:\Program Files\nodejs\node.exe").is_file():
            node = r"C:\Program Files\nodejs\node.exe"
    cli = HERE / "node_modules" / "hyperframes" / "dist" / "cli.js"
    if not node or not cli.is_file():
        raise ValueError("Chưa cài Node.js hoặc HyperFrames. Chạy setup.ps1.")
    env = {**os.environ, "DO_NOT_TRACK": "1", "HYPERFRAMES_TELEMETRY_DISABLED": "1",
           "PATH": os.pathsep.join([str(Path(tool("ffmpeg")).parent), os.environ.get("PATH", "")])}
    for key in ("TOKEN_CODEX_API_KEY", "PBAI_CODEX_API_KEY", "GIONGAI_API_KEY"):
        env.pop(key, None)
    return [node, str(cli)], env


def run(args, *, cwd=None, timeout=3600, env=None):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    if p.returncode:
        raise ValueError((p.stderr or p.stdout).strip()[-1800:] or f"Công cụ thoát với mã {p.returncode}.")
    return p.stdout


def probe(file):
    info = json.loads(run([tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(file)]))
    video = next((s for s in info["streams"] if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ValueError("File không có luồng video.")
    duration = float(video.get("duration") or info["format"].get("duration", 0))
    if not math.isfinite(duration) or duration < 1 / FPS:
        raise ValueError("Không đọc được thời lượng video.")
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    return video, duration, audio


def _effective_dimensions(video_stream: dict) -> tuple[int, int]:
    w = int(video_stream.get("width") or 1080)
    h = int(video_stream.get("height") or 1920)
    rot = 0
    for sd in video_stream.get("side_data_list") or []:
        if isinstance(sd, dict) and "rotation" in sd:
            rot = abs(int(float(sd["rotation"])))
    tags_rot = (video_stream.get("tags") or {}).get("rotate")
    if tags_rot:
        rot = abs(int(float(tags_rot)))
    if rot in (90, 270):
        w, h = h, w
    return w, h


def write_json(file, data):
    tmp = file.with_name(f".{file.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(file)
    finally:
        tmp.unlink(missing_ok=True)


def job_dir(job):
    if not re.fullmatch(r"[a-f0-9]{32}", job):
        raise ValueError("Mã dự án không hợp lệ.")
    d = JOBS / job
    if not (d / "project.json").is_file():
        raise ValueError("Không tìm thấy dự án.")
    return d


def load(d):
    return json.loads((d / "project.json").read_text(encoding="utf-8"))


def clock(value, duration):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("Mốc thời gian phải là số.")
    if value < 0 or value > duration + 0.001:
        raise ValueError("Mốc nằm ngoài thời lượng video.")
    return round(min(value, duration), 3)


def clean_text(value, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"Văn bản không hợp lệ (tối đa {limit} ký tự).")
    return value.strip()


def validate(incoming, saved):
    """Only accept edit fields. Source and asset paths are assigned by the pipeline."""
    d = saved["source"]["duration"]
    p = {**saved, "title": clean_text(incoming.get("title", ""), 160)}
    if isinstance(incoming.get("naturalVideoBrightness"), bool):
        p["naturalVideoBrightness"] = incoming["naturalVideoBrightness"]
    for key in ("segments", *LAYERS):
        rows = incoming.get(key)
        if not isinstance(rows, list) or len(rows) > (500 if key == "segments" else 5000):
            raise ValueError(f"Danh sách {key} không hợp lệ.")
        result = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"Dòng {key} không hợp lệ.")
            a, b = (clock(row.get(k), d) for k in ("start", "end"))
            if round(b - a, 3) < (0.1 if key == "segments" else 0.03):
                raise ValueError(f"Khoảng thời gian {key} quá ngắn hoặc đảo chiều.")
            x = {"start": a, "end": b}
            if key == "segments":
                if not isinstance(row.get("keep"), bool):
                    raise ValueError("Chọn giữ hoặc bỏ cho mỗi đoạn.")
                x.update(keep=row["keep"], reason=clean_text(row.get("reason", ""), 120))
            elif key == "zooms":
                scale = row.get("scale")
                if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not 1 <= scale <= 1.35:
                    raise ValueError("Mức zoom phải từ 1 đến 1.35.")
                x["scale"] = scale
                if row.get("mode") == "cut":
                    x["mode"] = "cut"
            elif key == "brolls":
                if row.get("asset") not in [i["id"] for i in saved["assets"] if i["kind"] != "presenter"]:
                    raise ValueError("Cảnh trám phải chọn tệp đã nhập.")
                x["asset"] = row["asset"]
                if row.get("mode") == "inset":
                    x["mode"] = "inset"
            else:
                x["text"] = clean_text(row.get("text", ""), 220)
                if not x["text"]:
                    raise ValueError("Chữ hoặc phụ đề đang để trống.")
                starts = row.get("wordStarts")
                if (key == "captions" and isinstance(starts, list) and 0 < len(starts) == len(x["text"].split())
                        and all(type(t) in (int, float) and 0 <= t < b-a for t in starts)
                        and all(left <= right for left, right in pairwise(starts))):
                    x["wordStarts"] = starts
                if key == "graphics" and row.get("mode") in ("point", "takeaway", "card"):
                    x["mode"] = row["mode"]
            result.append(x)
        result.sort(key=lambda x: (x["start"], x["end"]))
        if key in ("segments", "captions", "zooms", "brolls") and any(a["end"] > b["start"] for a, b in pairwise(result)):
            raise ValueError(f"Các dòng {key} bị chồng thời gian.")
        p[key] = result
    if not any(s["keep"] for s in p["segments"]):
        raise ValueError("Cần giữ ít nhất một đoạn.")
    speaker = incoming.get("presenter", saved.get("presenter"))
    if speaker is not None:
        if not isinstance(speaker, dict):
            raise ValueError("Lớp người nói không hợp lệ.")
        asset = next((x for x in saved["assets"] if x["kind"] == "presenter" and x["id"] == speaker.get("asset")), None)
        if not asset:
            raise ValueError("Cần nhập và chọn video người nói.")
        a, b = (clock(speaker.get(k), d) for k in ("start", "end"))
        if round(b-a, 3) < .1 or round(b-a, 3) > asset["duration"]+.001:
            raise ValueError("Khoảng đặt người nói phải nằm trong độ dài video người nói.")
        position, voice, transparent = (speaker.get(k) for k in ("position", "voice", "transparent"))
        if (position not in POSITIONS or not isinstance(voice, bool) or not isinstance(transparent, bool)
                or voice and not asset.get("hasAudio") or transparent and not asset.get("matte")):
            raise ValueError("Thiết lập người nói không hợp lệ. Kiểm tra nguồn tiếng hoặc tách nền trước.")
        p["presenter"] = dict(asset=asset["id"], start=a, end=b, position=position, voice=voice, transparent=transparent)
    elif "presenter" in saved:
        p["presenter"] = None
    return p


def _normalize_single_source_clip(file: Path, dst_mp4: Path, *, polish: bool = False) -> bool:
    v_in, _, audio = probe(file)
    eff_w, eff_h = _effective_dimensions(v_in)
    silent_input = [] if audio else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    if polish:
        crop_y = "(ih-1920)*0.34" if eff_w > eff_h * 1.12 else "(ih-1920)/2"
        vf = (
            f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop=1080:1920:(iw-1080)/2:{crop_y},"
            "unsharp=3:3:0.25:3:3:0.0,setsar=1,fps=30"
        )
    else:
        vf = "scale=w='min(1920,iw)':h=-2:force_divisible_by=2,setsar=1,fps=30"
    run([tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(file), *silent_input,
         "-map", "0:V:0", "-map", "0:a:0" if audio else "1:a:0", "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
         "-af", "apad", "-shortest", "-c:a", "aac", "-ar", "48000", "-ac", "2",
         "-movflags", "+faststart", str(dst_mp4)], timeout=1800)
    return bool(audio)


def import_video(d, file, name, *, polish=False):
    has_audio = _normalize_single_source_clip(Path(file), d / "source.mp4", polish=polish)
    v, duration, _ = probe(d / "source.mp4")
    duration = round(duration, 3)
    whole_proxy = (v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p"
                   and v.get("avg_frame_rate") == f"{FPS}/1" and v.get("start_pts") == 0
                   and v.get("nb_frames") == str(round(duration * FPS)))
    p = {"schema": 1, "title": (Path(name).stem or "Video quay thô")[:160],
         "naturalVideoBrightness": True,
         "source": {"file": "source.mp4", "duration": duration, "width": v["width"], "height": v["height"],
                    "hasAudio": has_audio, "wholeProxy": whole_proxy},
         "segments": [{"start": 0, "end": duration, "keep": True, "reason": ""}],
         "assets": [], "revision": 1, **{k: [] for k in LAYERS}}
    write_json(d / "project.json", p)
    return p


def import_videos(d, files, name, *, polish=True):
    """Import 1 or multiple self-recorded clips into one seamless 1080x1920 Studio source.mp4."""
    valid_files = [Path(f) for f in files if f and Path(f).is_file()]
    if not valid_files:
        raise ValueError("Không tìm thấy tệp video tự quay hợp lệ.")
    if len(valid_files) == 1:
        return import_video(d, valid_files[0], name, polish=polish)

    parts_dir = d / "_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    any_audio = False
    part_paths = []
    try:
        for idx, f in enumerate(valid_files):
            part_mp4 = parts_dir / f"part_{idx:02d}.mp4"
            if _normalize_single_source_clip(f, part_mp4, polish=polish):
                any_audio = True
            part_paths.append(part_mp4)
        concat_list = parts_dir / "concat.txt"
        concat_list.write_text(
            "".join(f"file '{p.resolve().as_posix()}'\n" for p in part_paths),
            encoding="utf-8",
        )
        run([tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", "-nostdin",
             "-f", "concat", "-safe", "0", "-i", str(concat_list),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
             "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(d / "source.mp4")], timeout=1800)
    finally:
        shutil.rmtree(parts_dir, ignore_errors=True)

    v, duration, _ = probe(d / "source.mp4")
    duration = round(duration, 3)
    whole_proxy = (v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p"
                   and v.get("avg_frame_rate") == f"{FPS}/1" and v.get("start_pts") == 0
                   and v.get("nb_frames") == str(round(duration * FPS)))
    p = {"schema": 1, "title": (Path(name).stem or "Video tự quay Studio Pro")[:160],
         "naturalVideoBrightness": True,
         "source": {"file": "source.mp4", "duration": duration, "width": v["width"], "height": v["height"],
                    "hasAudio": any_audio, "wholeProxy": whole_proxy},
         "segments": [{"start": 0, "end": duration, "keep": True, "reason": ""}],
         "assets": [], "revision": 1, **{k: [] for k in LAYERS}}
    write_json(d / "project.json", p)
    return p


def words_from_video(d, language, model_name=MODEL, initial_prompt=""):
    try:
        from faster_whisper import WhisperModel
        from faster_whisper.utils import download_model
        from huggingface_hub.errors import LocalEntryNotFoundError
    except ImportError as e:
        raise ValueError("Chưa cài faster-whisper. Chạy setup.ps1 hoặc cài requirements.txt trong môi trường Python của Raw Editor.") from e
    model_path = Path(model_name)
    if not model_path.is_dir():
        options = {"cache_dir": str(HERE / "models"), "use_auth_token": False}
        try:
            model_path = Path(download_model(model_name, local_files_only=True, **options))
            if not all((model_path / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json")):
                raise LocalEntryNotFoundError("Model đã tải chưa đầy đủ.")
        except LocalEntryNotFoundError:
            model_path = Path(download_model(model_name, **options))
    if not (model_path / "tokenizer.json").is_file():
        raise ValueError("Model local thiếu tokenizer.json.")
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8",
                         cpu_threads=min(8, os.cpu_count() or 2), local_files_only=True)
    vocab_hint = ("Trợ lý AI, Anh Lập Trình, Em Trợ Lý, tự động hóa, ChatGPT, API, KPI. " + str(initial_prompt or "")).strip()[:260]
    parts, info = model.transcribe(str(d / "source.mp4"), language=None if language == "auto" else language,
                                   word_timestamps=True, vad_filter=True, condition_on_previous_text=False,
                                   initial_prompt=vocab_hint if language in ("vi", "auto") else None)
    duration = load(d)["source"]["duration"]
    words = []
    for part in parts:
        for w in part.words or []:
            a, b = round(max(0, float(w.start)), 3), round(min(duration, float(w.end)), 3)
            tok = w.word.strip()
            if tok and b > a:
                tok = re.sub(r"^ai([.,!?;:]*)$", r"AI\1", tok, flags=re.IGNORECASE)
                words.append({"word": tok, "start": a, "end": b})
    data = {"engine": "faster-whisper", "language": info.language, "model": model_name, "words": words}
    write_json(d / "transcript.json", data)
    return data


def normalized(word):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFC", word.casefold()))


def speech_plan(words, duration):
    """Smart Studio cuts: trim dead air (>=0.50s), isolated fillers, and immediate phrase retakes."""
    removed = {}
    tokens = [normalized(w["word"]) for w in words]
    cuts = []
    for i, word in enumerate(words):
        prev = words[i-1]["end"] if i else 0
        after = words[i+1]["start"] if i+1 < len(words) else duration
        if (tokens[i] in {"ờ", "ừm", "ờm", "ừ", "um", "uh"} and
                (word["start"] - prev >= .10 or after - word["end"] >= .10)):
            removed[i] = "Từ đệm"
    for i in range(len(words)):
        for n in range(min(6, (len(words)-i)//2), 0, -1):
            if (all(tokens[i:i+n]) and tokens[i:i+n] == tokens[i+n:i+2*n]
                    and words[i+n]["start"] - words[i+n-1]["end"] <= .7
                    and words[i+n-1]["end"] - words[i]["start"] <= 3
                    and not any(re.search(r"[.!?…]$", w["word"]) for w in words[i:i+n])):
                for j in range(i, i+n):
                    removed[j] = "Cụm nói lặp"
                cuts.append((words[i]["start"], words[i+n-1]["end"], "Cụm nói lặp"))
                break
    for i, reason in removed.items():
        cuts.append((words[i]["start"], words[i]["end"], reason))
    if words:
        for left, right in pairwise([{"end": 0}, *words, {"start": duration}]):
            a, b = left["end"], right["start"]
            if b - a >= .50:
                cuts.append((max(0, a+.14) if a else 0,
                             min(duration, b-.12) if b != duration else duration, "Khoảng lặng"))
    merged = []
    for a, b, reason in sorted(cuts):
        if b-a < .10 or a < 0 or b > duration:
            continue
        if merged and a <= merged[-1][1] + .10:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]), merged[-1][2])
        else:
            merged.append((a, b, reason))
    segments, at = [], 0.0
    for a, b, reason in merged:
        if a-at >= .10:
            segments.append(dict(start=round(at,3), end=round(a,3), keep=True, reason=""))
        segments.append(dict(start=round(a,3), end=round(b,3), keep=False, reason=reason))
        at = b
    if duration-at >= .10:
        segments.append(dict(start=round(at,3), end=duration, keep=True, reason=""))
    if not any(s["keep"] for s in segments):
        segments = [dict(start=0, end=duration, keep=True, reason="")]
    captions, group = [], []
    def flush():
        if group:
            start = max(group[0]["start"], captions[-1]["end"] if captions else 0)
            end = group[-1]["end"]
            if end-start >= .03:
                text = " ".join(w["word"] for w in group)[:220]
                row = dict(start=start, end=end, text=text)
                if len(text.split()) == len(group):
                    row["wordStarts"] = [round(max(0, w["start"]-start), 3) for w in group]
                captions.append(row)
            group.clear()

    for i, w in enumerate(words):
        if group and (i in removed or w["start"] - group[-1]["end"] > .42
                      or w["end"] - group[0]["start"] > 2.5 or len(group) >= 6):
            flush()
        if i not in removed:
            group.append(w)
            if re.search(r"[.!?…]$", w["word"]):
                flush()
    flush()
    return {"segments": segments, "captions": captions, "titles": [], "zooms": [], "graphics": []}


def add_broll_plan(p):
    assets = [a for a in p["assets"] if a["kind"] != "presenter"]
    if not assets or p["brolls"]:
        return
    marks = p["captions"][2::4] or p["captions"][:1]
    if not marks:
        marks = [s for s in p["segments"] if s["keep"]]
    end = 0
    for cue, asset in zip(marks, assets):
        a, b = max(cue["start"], end), min(cue["end"], cue["start"] + 2.5)
        if b-a >= .25:
            p["brolls"].append(dict(start=a, end=b, asset=asset["id"]))
            end = b


def analyze(d, language, mode="all", *, brief=""):
    if not isinstance(language, str) or not re.fullmatch(r"auto|[a-z]{2,3}", language):
        raise ValueError("Mã ngôn ngữ không hợp lệ.")
    p = load(d)
    if p["source"].get("hasAudio", True):
        file = d/"transcript.json"
        transcript = json.loads(file.read_text(encoding="utf-8")) if mode != "all" and file.is_file() else None
        if not transcript or (language != "auto" and transcript.get("language") != language):
            transcript = words_from_video(d, language)
    else:
        transcript = {"words": [], "language": language, "engine": "none"}
        write_json(d/"transcript.json", transcript)
    plan = speech_plan(transcript["words"], p["source"]["duration"])
    if mode != "all":
        if not transcript["words"]:
            raise ValueError("Video chính không có lời nói rõ để tạo phụ đề hoặc cắt theo lời.")
        plan = {mode: plan[mode]}
    draft = {**p, **plan, "revision": p["revision"]+1}
    if mode == "all":
        from social_video import apply, opted_out, plain

        add_broll_plan(draft)
        apply(draft, list(enumerate(draft["captions"])), brief=brief)
        draft["audioClean"] = bool(transcript["words"]) and not opted_out(plain(brief), "loc on|khu on")
    draft = validate(draft, draft)
    write_json(d / "project.json", draft)
    return draft


def add_asset(d, raw, name, suffix, *, presenter=False, start_offset=0.0, max_seconds=90.0):
    p = load(d)
    if len(p["assets"]) >= 40:
        raise ValueError("Tối đa 40 tệp đính kèm mỗi dự án.")
    key = "asset-" + uuid.uuid4().hex
    seek_flags = ["-ss", f"{max(0.0, float(start_offset)):.3f}"] if float(start_offset or 0) > 0.02 and suffix in VIDEO else []
    if presenter:
        if suffix not in VIDEO:
            raise ValueError("Chọn một tệp video người nói có hình.")
        file, kind = key + ".mp4", "presenter"
        mapping = ["-map", "0:a:0?", "-c:a", "aac", "-ar", "48000"]
        scale = "scale=720:720:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,fps=30"
        flags = ["-t", f"{float(max_seconds):.3f}", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                 "-movflags", "+faststart"]
    elif suffix in IMAGES:
        file, kind = key + ".jpg", "image"
        flags = ["-frames:v", "1", "-update", "1"]
    else:
        file, kind = key + ".mp4", "video"
        flags = ["-t", f"{float(max_seconds):.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    if not presenter:
        mapping = ["-an"]
        if suffix in VIDEO:
            v_in, _, _ = probe(raw)
            eff_w, eff_h = _effective_dimensions(v_in)
            crop_y = "(ih-1920)*0.34" if eff_w > eff_h * 1.12 else "(ih-1920)/2"
            scale = (
                f"scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop=1080:1920:(iw-1080)/2:{crop_y},"
                "unsharp=3:3:0.25:3:3:0.0,setsar=1,fps=30"
            )
        else:
            scale = SCALE
    try:
        run([tool("ffmpeg"), "-v", "error", "-nostdin", *seek_flags, "-i", str(raw), "-map", "0:V:0", *mapping,
             "-vf", scale, *flags, str(d / file)], timeout=900)
        _, seconds, audio = probe(d / file) if kind != "image" else (None, None, None)
    except Exception:
        (d / file).unlink(missing_ok=True)
        raise
    asset = dict(id=key, name=name[:140], file=file, kind=kind, duration=seconds)
    if presenter:
        asset.update(duration=round(seconds, 3), hasAudio=bool(audio),
                     audioDuration=round(min(seconds, float(audio.get("duration") or seconds)), 3) if audio else 0)
    p["assets"].append(asset)
    write_json(d / "project.json", p)
    return asset


def remove_background(d, asset_id):
    p = load(d)
    asset = next((a for a in p["assets"] if a["id"] == asset_id and a["kind"] == "presenter"), None)
    if not asset:
        raise ValueError("Chưa có video người nói để tách nền.")
    final = d / (asset["id"] + "-alpha.webm")
    if asset.get("matte") != final.name or not final.is_file():
        cli, env = hyperframes()
        temporary = final.with_name(final.stem + "-" + uuid.uuid4().hex + ".webm")
        try:
            run([*cli, "remove-background", str(d/asset["file"]), "-o", str(temporary),
                 "--device", "cpu", "--quality", "fast", "--json"], cwd=d, env=env)
            video, duration, _ = probe(temporary)
            tags = {str(k).casefold(): str(v) for k, v in video.get("tags", {}).items()}
            if tags.get("alpha_mode") != "1" or abs(duration-asset["duration"]) > .15:
                raise ValueError("Lớp tách nền không có alpha hoặc lệch thời lượng video người nói.")
            temporary.replace(final)
        finally:
            temporary.unlink(missing_ok=True)
    asset["matte"] = final.name
    if p.get("presenter") and p["presenter"]["asset"] == asset_id:
        p["presenter"]["transparent"] = True
    p["revision"] += 1
    write_json(d/"project.json", p)
