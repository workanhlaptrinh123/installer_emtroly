"""Studio Media Harvester: Parallel HD Stock B-Roll (Pexels / Pixabay) & Multi-Scene AI Visual Generator."""

from __future__ import annotations

import base64
import concurrent.futures
import hashlib
import json
import shutil
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from audio_studio import find_media_bin


def _normalize_broll_clip(raw_mp4: Path, out_mp4: Path, aspect: str, duration_sec: float) -> bool:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    w, h = (720, 1280) if aspect == "9:16" else ((1080, 1080) if aspect == "1:1" else (1280, 720))
    clip_len = max(2.5, min(14.0, float(duration_sec) + 1.2))
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=30"
    try:
        res = subprocess.run(
            [
                find_media_bin("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
                "-i", str(raw_mp4),
                "-t", f"{clip_len:.2f}",
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p", "-r", "30", "-g", "30", "-keyint_min", "30",
                "-movflags", "+faststart", "-an",
                str(out_mp4),
            ],
            capture_output=True,
            timeout=90,
            stdin=subprocess.DEVNULL,
        )
        if res.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 12_000:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        shutil.copy2(raw_mp4, out_mp4)
        return out_mp4.is_file() and out_mp4.stat().st_size > 1_000
    except OSError:
        return False


def _search_pexels_video(query: str, api_key: str, aspect: str, used_ids: set[str]) -> str:
    if not api_key or not query.strip():
        return ""
    orientation = "portrait" if aspect == "9:16" else ("square" if aspect == "1:1" else "landscape")
    qs = urllib.parse.urlencode({"query": query.strip(), "per_page": 8, "orientation": orientation, "size": "medium"})
    req = urllib.request.Request(
        f"https://api.pexels.com/videos/search?{qs}",
        headers={"Authorization": api_key.strip(), "User-Agent": "EmTroLy-StudioPro/2.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for vid in data.get("videos") or []:
            vid_id = f"pexels:{vid.get('id')}"
            if vid_id in used_ids:
                continue
            files = [
                f for f in (vid.get("video_files") or [])
                if str(f.get("file_type") or "").startswith("video/mp4") and f.get("link")
            ]
            if not files:
                continue
            # Prefer ~720p-1080p MP4 for crisp quality without slow 4K downloads
            files.sort(key=lambda f: abs(max(int(f.get("width") or 0), int(f.get("height") or 0)) - 1280))
            used_ids.add(vid_id)
            return str(files[0]["link"])
    except Exception:
        pass
    return ""


def _search_pixabay_video(query: str, api_key: str, used_ids: set[str]) -> str:
    if not api_key or not query.strip():
        return ""
    qs = urllib.parse.urlencode({"key": api_key.strip(), "q": query.strip()[:90], "per_page": 8, "safesearch": "true"})
    req = urllib.request.Request(
        f"https://pixabay.com/api/videos/?{qs}",
        headers={"User-Agent": "EmTroLy-StudioPro/2.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for hit in data.get("hits") or []:
            hid = f"pixabay:{hit.get('id')}"
            if hid in used_ids:
                continue
            vids = hit.get("videos") or {}
            chosen = (vids.get("medium") or vids.get("large") or vids.get("small") or {}).get("url")
            if chosen:
                used_ids.add(hid)
                return str(chosen)
    except Exception:
        pass
    return ""


def _search_pexels_photo(query: str, api_key: str, aspect: str, used_ids: set[str]) -> str:
    if not api_key or not query.strip():
        return ""
    orientation = "portrait" if aspect == "9:16" else ("square" if aspect == "1:1" else "landscape")
    qs = urllib.parse.urlencode({"query": query.strip(), "per_page": 6, "orientation": orientation})
    req = urllib.request.Request(
        f"https://api.pexels.com/v1/search?{qs}",
        headers={"Authorization": api_key.strip(), "User-Agent": "EmTroLy-StudioPro/2.0"},
    )
    try:
        with urllib.request.urlopen(req, timeout=18) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        for ph in data.get("photos") or []:
            pid = f"pexels-img:{ph.get('id')}"
            if pid in used_ids:
                continue
            src = ph.get("src") or {}
            url = src.get("large2x") or src.get("large") or src.get("original")
            if url:
                used_ids.add(pid)
                return str(url)
    except Exception:
        pass
    return ""


def fetch_broll_clip(
    query: str,
    aspect: str,
    duration_sec: float,
    out_mp4: Path,
    env_vars: dict[str, str],
    used_ids: set[str],
) -> bool:
    pexels_key = (env_vars.get("PEXELS_API_KEY") or "").strip()
    pixabay_key = (env_vars.get("PIXABAY_API_KEY") or "").strip()
    url = _search_pexels_video(query, pexels_key, aspect, used_ids)
    if not url and pixabay_key:
        url = _search_pixabay_video(query, pixabay_key, used_ids)
    if not url:
        return False

    raw_tmp = out_mp4.with_suffix(".raw.mp4")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "EmTroLy-StudioPro/2.0"})
        with urllib.request.urlopen(req, timeout=45) as resp:
            raw_tmp.parent.mkdir(parents=True, exist_ok=True)
            raw_tmp.write_bytes(resp.read())
        ok = _normalize_broll_clip(raw_tmp, out_mp4, aspect, duration_sec)
        raw_tmp.unlink(missing_ok=True)
        return ok
    except Exception:
        raw_tmp.unlink(missing_ok=True)
        return False


def generate_scene_image(
    prompt_en: str,
    fallback_query: str,
    aspect: str,
    out_jpg: Path,
    ai_cfg: dict[str, str] | None,
    env_vars: dict[str, str],
    used_ids: set[str],
) -> bool:
    """Generate crisp scene illustration via AI Image API, falling back to Pexels HD photo if needed."""
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    # 1. Try AI Image API (Codex / 9Router / OpenAI) with SHA-256 disk cache
    if ai_cfg and ai_cfg.get("api_key") and prompt_en.strip():
        size = "1024x1024" if aspect in ("9:16", "1:1") else "1536x1024"
        base_url = ai_cfg["base_url"].rstrip("/")
        full_prompt = (
            f"{prompt_en.strip()}. Studio editorial lighting, rich contrast, clean composition, "
            "strictly no text, no words, no letters, no watermark."
        )
        cache_dir = out_jpg.parent.parent.parent.parent / ".cache" / "images"
        cache_dir.mkdir(parents=True, exist_ok=True)
        ck = hashlib.sha256(json.dumps(["studio-pro-v2", size, full_prompt]).encode("utf-8")).hexdigest()[:24]
        cached_jpg = cache_dir / f"{ck}.jpg"
        if cached_jpg.is_file() and cached_jpg.stat().st_size > 2500:
            shutil.copy2(cached_jpg, out_jpg)
            return True

        keys_to_try = [ai_cfg["api_key"], *[k for k in (ai_cfg.get("fallback_keys") or []) if k and k != ai_cfg["api_key"]]]
        for cand_key in keys_to_try:
            auth_rejected = False
            for model in (ai_cfg.get("image_model") or "cx/gpt-image-2", "gpt-image-1"):
                payload = {"model": model, "prompt": full_prompt, "n": 1, "size": size}
                req = urllib.request.Request(
                    f"{base_url}/images/generations",
                    data=json.dumps(payload).encode("utf-8"),
                    headers={
                        "Authorization": f"Bearer {cand_key}",
                        "Content-Type": "application/json",
                        "User-Agent": "EmTroLy-OpenMontageStudio/2.0",
                    },
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=180) as resp:
                        body = json.loads(resp.read().decode("utf-8", errors="replace"))
                    item = ((body.get("data") or [{}])[0]) or {}
                    raw: bytes | None = None
                    if item.get("b64_json"):
                        raw = base64.b64decode(item["b64_json"])
                    elif item.get("url"):
                        img_req = urllib.request.Request(str(item["url"]), headers={"User-Agent": "EmTroLy-OpenMontageStudio/2.0"})
                        with urllib.request.urlopen(img_req, timeout=60) as img_resp:
                            raw = img_resp.read()
                    if raw and len(raw) > 2000:
                        tmp_img = out_jpg.with_suffix(".rawimg")
                        tmp_img.write_bytes(raw)
                        scale_expr = "scale=960:-2" if aspect in ("9:16", "1:1") else "scale=1280:-2"
                        subprocess.run(
                            [find_media_bin("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(tmp_img), "-vf", scale_expr, "-q:v", "3", str(out_jpg)],
                            check=False,
                            timeout=30,
                            stdin=subprocess.DEVNULL,
                        )
                        if not (out_jpg.is_file() and out_jpg.stat().st_size > 2000):
                            shutil.copy2(tmp_img, out_jpg)
                        tmp_img.unlink(missing_ok=True)
                        if out_jpg.is_file() and out_jpg.stat().st_size > 2000:
                            shutil.copy2(out_jpg, cached_jpg)
                            return True
                except urllib.error.HTTPError as exc:
                    if exc.code in (401, 403):
                        auth_rejected = True
                        break
                    continue
                except Exception:
                    continue
            if not auth_rejected:
                break

    # 2. Fallback to Pexels high-res photography if configured
    pexels_key = (env_vars.get("PEXELS_API_KEY") or "").strip()
    if pexels_key and fallback_query.strip():
        photo_url = _search_pexels_photo(fallback_query, pexels_key, aspect, used_ids)
        if photo_url:
            try:
                req = urllib.request.Request(photo_url, headers={"User-Agent": "EmTroLy-StudioPro/2.0"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    tmp_img = out_jpg.with_suffix(".pximg")
                    tmp_img.write_bytes(resp.read())
                scale_expr = "scale=900:-2" if aspect == "9:16" else "scale=1280:-2"
                subprocess.run(
                    [find_media_bin("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(tmp_img), "-vf", scale_expr, "-q:v", "3", str(out_jpg)],
                    check=False,
                    timeout=30,
                    stdin=subprocess.DEVNULL,
                )
                tmp_img.unlink(missing_ok=True)
                return out_jpg.is_file() and out_jpg.stat().st_size > 2000
            except Exception:
                pass
    return False


def _stage_user_image(src_img: Path, out_jpg: Path, aspect: str) -> bool:
    """Normalize a user-uploaded photo (JPEG/PNG/WebP/HEIC) into crisp RGB JPEG for Remotion."""
    if not src_img.is_file():
        return False
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    scale_expr = "scale=1080:-2" if aspect in ("9:16", "1:1") else "scale=1440:-2"
    try:
        res = subprocess.run(
            [
                find_media_bin("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
                "-i", str(src_img),
                "-frames:v", "1",
                "-vf", scale_expr,
                "-q:v", "2",
                str(out_jpg),
            ],
            capture_output=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
        if res.returncode == 0 and out_jpg.is_file() and out_jpg.stat().st_size > 1500:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        shutil.copy2(src_img, out_jpg)
        return out_jpg.is_file() and out_jpg.stat().st_size > 500
    except OSError:
        return False


def _probe_clip_duration(src_clip: Path) -> float:
    try:
        res = subprocess.run(
            [
                find_media_bin("ffprobe"), "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
                str(src_clip),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            stdin=subprocess.DEVNULL,
        )
        return max(0.0, float((res.stdout or "").strip()))
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0.0


def _stage_user_video_segment(
    src_clip: Path,
    out_mp4: Path,
    aspect: str,
    duration_sec: float,
    start_sec: float = 0.0,
) -> bool:
    if not src_clip.is_file():
        return False
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    w, h = (1080, 1920) if aspect == "9:16" else ((1080, 1080) if aspect == "1:1" else (1920, 1080))
    clip_len = max(2.5, min(18.0, float(duration_sec) + 1.2))
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1,fps=30"
    cmd = [
        find_media_bin("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
        "-stream_loop", "-1",
    ]
    if start_sec > 0.05:
        cmd.extend(["-ss", f"{start_sec:.2f}"])
    cmd.extend([
        "-i", str(src_clip),
        "-t", f"{clip_len:.2f}",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-r", "30", "-g", "30", "-keyint_min", "30",
        "-movflags", "+faststart", "-an",
        str(out_mp4),
    ])
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
        if res.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 12_000:
            return True
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        shutil.copy2(src_clip, out_mp4)
        return out_mp4.is_file() and out_mp4.stat().st_size > 500
    except OSError:
        return False


def harvest_scene_visuals(
    scenes: list[dict[str, Any]],
    scene_durations: list[float],
    aspect: str,
    public_dir: Path,
    ai_cfg: dict[str, str] | None,
    env_vars: dict[str, str],
    user_images: list[Path] | None = None,
    user_clips: list[Path] | None = None,
) -> list[dict[str, Any]]:
    """Harvest User B-Roll Clips, User Photos, Stock B-Roll MP4s, and/or AI Scene Images across scenes in parallel."""
    public_dir.mkdir(parents=True, exist_ok=True)
    used_ids: set[str] = set()
    has_stock_keys = bool((env_vars.get("PEXELS_API_KEY") or "").strip() or (env_vars.get("PIXABAY_API_KEY") or "").strip())

    valid_user_clips = [Path(c) for c in (user_clips or []) if Path(c).is_file()]
    clip_durations = [_probe_clip_duration(c) for c in valid_user_clips]

    # Stage any user-supplied photos
    staged_user_photos: list[str] = []
    for u_idx, u_path in enumerate(user_images or [], 1):
        fname = f"user_photo_{u_idx}.jpg"
        if _stage_user_image(Path(u_path), public_dir / fname, aspect):
            staged_user_photos.append(fname)

    pinned_video_by_scene: dict[int, str] = {}
    pinned_photo_by_scene: dict[int, str] = {}

    if valid_user_clips and scenes:
        # Slice sequential real-footage segments across Studio Pro scenes so the user's attached video leads the visual story
        optional_photo_slot = 1 if (staged_user_photos and len(scenes) >= 4) else -1
        if optional_photo_slot >= 0:
            pinned_photo_by_scene[optional_photo_slot] = staged_user_photos[0]

        clip_scene_indices = [i for i in range(len(scenes)) if i not in pinned_photo_by_scene]
        n_assign = max(1, len(clip_scene_indices))
        for order_idx, sc_idx in enumerate(clip_scene_indices):
            c_i = order_idx % len(valid_user_clips)
            src_clip = valid_user_clips[c_i]
            src_dur = clip_durations[c_i]
            sc_dur = scene_durations[sc_idx] if sc_idx < len(scene_durations) else 4.0
            start_offset = 0.0
            if len(valid_user_clips) == 1 and src_dur > sc_dur + 1.0 and n_assign > 1:
                usable_span = max(0.0, src_dur - min(src_dur * 0.35, sc_dur))
                start_offset = round((order_idx / float(n_assign)) * usable_span, 2)
            elif len(valid_user_clips) > 1 and order_idx >= len(valid_user_clips) and src_dur > sc_dur + 1.5:
                start_offset = round((src_dur * 0.45) % max(0.5, src_dur - 1.0), 2)

            v_fname = f"user_broll_{sc_idx + 1}.mp4"
            if _stage_user_video_segment(src_clip, public_dir / v_fname, aspect, sc_dur, start_sec=start_offset):
                pinned_video_by_scene[sc_idx] = v_fname

    elif staged_user_photos and scenes:
        if len(staged_user_photos) == 1:
            pinned_photo_by_scene[0] = staged_user_photos[0]
            if len(scenes) >= 3:
                pinned_photo_by_scene[len(scenes) - 1] = staged_user_photos[0]
        else:
            for s_i in range(min(len(scenes), len(staged_user_photos))):
                pinned_photo_by_scene[s_i] = staged_user_photos[s_i]
            if (len(scenes) - 1) not in pinned_photo_by_scene:
                pinned_photo_by_scene[len(scenes) - 1] = staged_user_photos[0]

    # Pre-assign media tasks so stock B-roll IDs don't collide across threads.
    # When a new machine has no Pexels/Pixabay keys configured yet, synthesize rich AI prompts from brollQuery
    # so every visual scene still receives a crisp Studio AI illustration via member-provider.secret.
    tasks: list[tuple[int, str, str, str, float]] = []
    ai_img_budget = 4 if has_stock_keys else max(6, len(scenes))
    ai_used = 0

    for idx, sc in enumerate(scenes):
        if idx in pinned_video_by_scene or idx in pinned_photo_by_scene:
            continue
        dur = scene_durations[idx] if idx < len(scene_durations) else 4.0
        archetype = str(sc.get("kind") or "split_showcase")
        query_en = str(sc.get("brollQuery") or sc.get("visualQuery") or "modern technology workspace").strip()
        img_prompt = str(sc.get("imagePrompt") or "").strip()
        if not img_prompt and not has_stock_keys and query_en and archetype not in ("metric_chart", "terminal_ui"):
            headline_hint = str(sc.get("headline") or "").strip()
            img_prompt = (
                f"Photorealistic modern editorial photography illustrating {query_en}"
                + (f" ({headline_hint})" if headline_hint else "")
                + ", natural warm studio lighting, crisp depth of field"
            )

        # Decide optimal visual layer per scene
        prefer_broll = has_stock_keys and (
            sc.get("preferBroll") is True
            or archetype in ("hero_cinematic", "broll_quote_focus", "before_after")
            or (idx % 2 == 1)
        )
        if prefer_broll:
            tasks.append((idx, "broll_then_img", query_en, img_prompt, dur))
        elif ai_used < ai_img_budget and img_prompt:
            ai_used += 1
            tasks.append((idx, "img_then_broll", query_en, img_prompt, dur))
        elif has_stock_keys:
            tasks.append((idx, "broll_only", query_en, img_prompt, dur))
        elif ai_used < ai_img_budget + 2 and img_prompt:
            ai_used += 1
            tasks.append((idx, "img_only", query_en, img_prompt, dur))

    def _worker(item: tuple[int, str, str, str, float]) -> tuple[int, str, str]:
        idx, mode, q_en, p_en, dur = item
        vid_name = f"broll_{idx + 1}.mp4"
        img_name = f"visual_{idx + 1}.jpg"
        vid_path = public_dir / vid_name
        img_path = public_dir / img_name

        if mode in ("broll_then_img", "broll_only"):
            if fetch_broll_clip(q_en, aspect, dur, vid_path, env_vars, used_ids):
                return idx, "video", vid_name
            if mode == "broll_then_img" and p_en:
                if generate_scene_image(p_en, q_en, aspect, img_path, ai_cfg, env_vars, used_ids):
                    return idx, "image", img_name
        elif mode in ("img_then_broll", "img_only"):
            if generate_scene_image(p_en, q_en, aspect, img_path, ai_cfg, env_vars, used_ids):
                return idx, "image", img_name
            if mode == "img_then_broll" and has_stock_keys:
                if fetch_broll_clip(q_en, aspect, dur, vid_path, env_vars, used_ids):
                    return idx, "video", vid_name
        return idx, "none", ""

    enriched = [dict(s) for s in scenes]
    for v_idx, v_fname in pinned_video_by_scene.items():
        enriched[v_idx].pop("imageFile", None)
        enriched[v_idx].pop("imageDataUrl", None)
        enriched[v_idx]["videoFile"] = v_fname
        enriched[v_idx]["isUserVideo"] = True

    for p_idx, p_fname in pinned_photo_by_scene.items():
        enriched[p_idx].pop("videoFile", None)
        enriched[p_idx]["imageFile"] = p_fname
        p_file = public_dir / p_fname
        if p_file.is_file() and p_file.stat().st_size < 650_000:
            enriched[p_idx]["imageDataUrl"] = "data:image/jpeg;base64," + base64.b64encode(p_file.read_bytes()).decode("ascii")

    if tasks:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for idx, media_kind, fname in pool.map(_worker, tasks):
                if media_kind == "video":
                    enriched[idx]["videoFile"] = fname
                elif media_kind == "image":
                    enriched[idx]["imageFile"] = fname
                    img_file = public_dir / fname
                    if img_file.is_file() and img_file.stat().st_size < 450_000:
                        enriched[idx]["imageDataUrl"] = "data:image/jpeg;base64," + base64.b64encode(img_file.read_bytes()).decode("ascii")
    return enriched
