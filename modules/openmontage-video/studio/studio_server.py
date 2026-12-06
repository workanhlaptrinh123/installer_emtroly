"""Interactive Vietnamese Web Studio Server for Video Đồ Họa Studio Pro (Port 4750).

Provides:
- Interactive AI Storyboard Designer (5 Style Presets, 8 Scene Archetypes, live scene editing)
- Drag-and-Drop Multi-Clip Raw Video Editor (STT transcription, silence jump-cut, retake cleanup, text-based cut & reorder)
- Brand Kit Manager (Logo upload with aspect-ratio lock, custom colors, voice & BGM preview, safe .env key saver)
- Project Gallery & HTML5 MP4 Player
- Full coexistence with OpenMontage Backlot (`/backlot` and `/api/health`)
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import time
from typing import Any
import urllib.request
import webbrowser

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

STUDIO_DIR = Path(__file__).resolve().parent
OM_ROOT = STUDIO_DIR.parent.resolve()
for p in (str(STUDIO_DIR), str(OM_ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from audio_studio import BGM_MOODS, VOICE_CATALOG, compose_studio_bgm, probe_duration  # noqa: E402
from brand_kit import (  # noqa: E402
    STUDIO_STYLE_PRESETS,
    THEME_PRESETS,
    load_brand_kit,
    save_brand_asset,
    save_brand_kit,
    studio_config_dir,
)
from raw_video_editor import FOOTAGE_LAYOUTS, analyze_raw_clips  # noqa: E402
from telegram_studio_render import load_studio_env, plan_pro_storyboard  # noqa: E402

UI_HTML_PATH = STUDIO_DIR / "ui" / "studio_pro.html"
JOBS_DIR = studio_config_dir(OM_ROOT) / "jobs"
UPLOADS_DIR = studio_config_dir(OM_ROOT) / "uploads"
BGM_PREVIEW_DIR = studio_config_dir(OM_ROOT) / "bgm_previews"

TRACKED_ENV_KEYS = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "PEXELS_API_KEY",
    "PIXABAY_API_KEY",
    "ELEVENLABS_API_KEY",
    "FAL_KEY",
    "GOOGLE_API_KEY",
)


def _create_app() -> FastAPI:
    # Mount onto Backlot's FastAPI app if present so `/api/health` and `/p/...` keep working seamlessly
    base_app: FastAPI | None = None
    try:
        from backlot.server import app as backlot_app

        base_app = backlot_app
        # Expose classic Backlot UI at /backlot while `/` serves Vietnamese Studio Pro
        for idx, route in enumerate(list(base_app.routes)):
            if getattr(route, "path", None) == "/":
                base_app.routes.pop(idx)
                break
    except Exception:
        pass

    app = base_app or FastAPI(title="Video Đồ Họa Studio Pro")

    @app.get("/", response_class=HTMLResponse)
    async def studio_index() -> HTMLResponse:
        if not UI_HTML_PATH.is_file():
            raise HTTPException(status_code=404, detail="Studio UI file missing")
        return HTMLResponse(UI_HTML_PATH.read_text(encoding="utf-8"))

    @app.get("/backlot", response_class=HTMLResponse)
    async def classic_backlot() -> HTMLResponse:
        classic = OM_ROOT / "backlot" / "ui" / "index.html"
        if classic.is_file():
            return HTMLResponse(classic.read_text(encoding="utf-8"))
        return HTMLResponse("<p>Backlot UI not available.</p>")

    @app.get("/api/health")
    async def studio_health() -> dict[str, Any]:
        return {"ok": True, "studio_pro": True}

    @app.get("/api/studio/meta")
    async def studio_meta() -> dict[str, Any]:
        env = load_studio_env(OM_ROOT)
        bk = load_brand_kit(OM_ROOT)
        configured = {
            k: bool((env.get(k) or "").strip() and not str(env.get(k)).startswith("sk-your"))
            for k in TRACKED_ENV_KEYS
        }
        return {
            "ok": True,
            "studio_pro": True,
            "brandKit": bk,
            "styles": list(STUDIO_STYLE_PRESETS.values()),
            "themes": list(THEME_PRESETS.values()),
            "voices": VOICE_CATALOG,
            "bgmMoods": BGM_MOODS,
            "footageLayouts": FOOTAGE_LAYOUTS,
            "configuredKeys": configured,
            "baseUrls": {
                "OPENAI_BASE_URL": env.get("OPENAI_BASE_URL", ""),
            },
        }

    @app.get("/api/studio/brand-logo")
    async def get_brand_logo() -> FileResponse:
        bk = load_brand_kit(OM_ROOT)
        rel = str(bk.get("logoFile") or "").strip()
        if not rel:
            raise HTTPException(status_code=404, detail="No logo uploaded")
        p = studio_config_dir(OM_ROOT) / rel
        if not p.is_file():
            raise HTTPException(status_code=404, detail="Logo file not found")
        return FileResponse(p)

    @app.post("/api/studio/brand-upload")
    async def upload_brand_file(
        kind: str = Form("logo"),
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        raw = await file.read()
        if not raw or len(raw) > 40 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="File rỗng hoặc vượt quá 40 MB.")
        saved = save_brand_asset(OM_ROOT, file.filename or "asset.bin", raw, kind="bgm" if kind == "bgm" else "logo")
        return {"ok": True, "savedFile": saved, "brandKit": load_brand_kit(OM_ROOT)}

    @app.post("/api/studio/brand-kit")
    async def update_brand_kit(req: Request) -> dict[str, Any]:
        body = await req.json()
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid JSON")
        api_updates = body.pop("apiKeys", None)
        updated = save_brand_kit(OM_ROOT, body)

        if isinstance(api_updates, dict) and api_updates:
            _update_dotenv_keys(OM_ROOT / ".env", api_updates)

        env = load_studio_env(OM_ROOT)
        configured = {
            k: bool((env.get(k) or "").strip() and not str(env.get(k)).startswith("sk-your"))
            for k in TRACKED_ENV_KEYS
        }
        return {"ok": True, "brandKit": updated, "configuredKeys": configured}

    @app.get("/api/studio/bgm-preview/{mood}")
    async def preview_bgm(mood: str) -> FileResponse:
        BGM_PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
        bk = load_brand_kit(OM_ROOT)
        custom_p = None
        if mood == "custom" and bk.get("customBgmFile"):
            cand = studio_config_dir(OM_ROOT) / str(bk["customBgmFile"])
            if cand.is_file():
                custom_p = cand
        out = BGM_PREVIEW_DIR / f"preview_{re.sub(r'[^a-z0-9_]+', '', mood.lower())}.wav"
        if mood == "custom" or not out.is_file():
            res = compose_studio_bgm(out, duration_sec=6.5, mood=mood, custom_bgm_path=custom_p)
            if not res or not res.is_file():
                raise HTTPException(status_code=404, detail="Cannot preview mood=none")
        return FileResponse(out, media_type="audio/wav")

    @app.post("/api/studio/plan")
    async def create_storyboard_plan(req: Request) -> dict[str, Any]:
        body = await req.json()
        topic = str(body.get("topic") or "").strip()
        if not topic:
            raise HTTPException(status_code=400, detail="Vui lòng nhập chủ đề hoặc nội dung kịch bản.")
        duration = max(8, min(180, int(body.get("duration") or 20)))
        aspect = str(body.get("aspectRatio") or "16:9")
        style_preset = str(body.get("stylePreset") or "auto")
        env = load_studio_env(OM_ROOT)
        plan = plan_pro_storyboard(OM_ROOT, topic, duration, aspect, style_preset=style_preset, env_vars=env)
        return {"ok": True, "topic": topic, "duration": duration, "aspectRatio": aspect, "plan": plan}

    @app.post("/api/studio/upload-clips")
    async def upload_and_analyze_clips(
        trimSilence: str = Form("true"),
        removeRetakes: str = Form("true"),
        localPaths: str = Form(""),
        files: list[UploadFile] = File(default=[]),
    ) -> dict[str, Any]:
        batch_id = f"batch_{int(time.time())}_{secrets.token_hex(3)}"
        batch_dir = UPLOADS_DIR / batch_id
        batch_dir.mkdir(parents=True, exist_ok=True)

        clip_paths: list[Path] = []
        for idx, up in enumerate(files or [], 1):
            if not up.filename:
                continue
            safe_ext = Path(up.filename).suffix.lower() or ".mp4"
            safe_stem = re.sub(r"[^\w\-]+", "_", Path(up.filename).stem)[:40] or f"clip_{idx}"
            dst = batch_dir / f"{idx:02d}_{safe_stem}{safe_ext}"
            with dst.open("wb") as fp:
                shutil.copyfileobj(up.file, fp)
            if dst.stat().st_size > 1000:
                clip_paths.append(dst)

        if localPaths.strip():
            for raw_ln in re.split(r"[\r\n;]+", localPaths):
                cand_s = raw_ln.strip().strip('"').strip("'")
                if cand_s:
                    cp = Path(cand_s).expanduser()
                    if cp.is_file():
                        clip_paths.append(cp.resolve())

        if not clip_paths:
            raise HTTPException(status_code=400, detail="Chưa có file video hợp lệ nào được tải lên hoặc tìm thấy.")

        do_trim = trimSilence.lower() != "false"
        do_retakes = removeRetakes.lower() != "false"
        analysis = analyze_raw_clips(clip_paths, batch_dir / "_stt", trim_silence=do_trim, remove_retakes=do_retakes)
        shutil.rmtree(batch_dir / "_stt", ignore_errors=True)
        return {"ok": True, "batchId": batch_id, "analysis": analysis}

    @app.post("/api/studio/render")
    async def start_studio_render(req: Request) -> dict[str, Any]:
        body = await req.json()
        JOBS_DIR.mkdir(parents=True, exist_ok=True)
        job_id = f"om-{int(time.time())}-{secrets.token_hex(3)}"
        plan_file = JOBS_DIR / f"{job_id}.plan.json"
        status_file = JOBS_DIR / f"{job_id}.status.json"

        plan_file.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
        status_file.write_text(
            json.dumps({"job_id": job_id, "state": "running", "stage": "starting"}, ensure_ascii=False),
            encoding="utf-8",
        )

        py_bin = OM_ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        runner = str(py_bin) if py_bin.is_file() else sys.executable
        script = str(STUDIO_DIR / "telegram_studio_render.py")
        topic = str(body.get("topic") or "Video Studio Pro")

        cmd = [
            runner, "-X", "utf8", script,
            "--om-root", str(OM_ROOT),
            "--job-id", job_id,
            "--prompt", topic,
            "--plan-json", str(plan_file),
            "--status-file", str(status_file),
            "--approved",
        ]
        kwargs: dict[str, Any] = {
            "cwd": str(OM_ROOT),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)
        return {"ok": True, "jobId": job_id}

    @app.get("/api/studio/job/{job_id}")
    async def get_studio_job_status(job_id: str) -> dict[str, Any]:
        safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", job_id)
        status_file = JOBS_DIR / f"{safe_id}.status.json"
        if not status_file.is_file():
            raise HTTPException(status_code=404, detail="Job not found")
        data = json.loads(status_file.read_text(encoding="utf-8-sig"))
        if data.get("state") == "done":
            data["videoUrl"] = f"/api/studio/video/{safe_id}"
        return data

    @app.get("/api/studio/projects")
    async def list_rendered_projects() -> dict[str, Any]:
        projects_dir = OM_ROOT / "projects"
        items: list[dict[str, Any]] = []
        if projects_dir.is_dir():
            for p_dir in projects_dir.iterdir():
                if not p_dir.is_dir() or p_dir.name.startswith("."):
                    continue
                renders = list((p_dir / "renders").glob("*.mp4")) if (p_dir / "renders").is_dir() else []
                mp4s = [r for r in renders if not r.name.endswith(".tg.mp4")]
                if not mp4s:
                    continue
                mp4 = max(mp4s, key=lambda f: f.stat().st_mtime)
                title = p_dir.name
                proj_json = p_dir / "project.json"
                if proj_json.is_file():
                    try:
                        title = json.loads(proj_json.read_text(encoding="utf-8")).get("title") or title
                    except Exception:
                        pass
                items.append(
                    {
                        "jobId": p_dir.name,
                        "title": title,
                        "mtime": int(mp4.stat().st_mtime),
                        "sizeMb": round(mp4.stat().st_size / (1024 * 1024), 2),
                        "durationSec": probe_duration(mp4),
                        "videoUrl": f"/api/studio/video/{p_dir.name}",
                    }
                )
        items.sort(key=lambda x: x["mtime"], reverse=True)
        return {"ok": True, "projects": items[:30]}

    @app.get("/api/studio/video/{job_id}")
    async def stream_rendered_video(job_id: str, download: int = 0) -> FileResponse:
        safe_id = re.sub(r"[^a-zA-Z0-9_\-]", "", job_id)
        renders_dir = OM_ROOT / "projects" / safe_id / "renders"
        mp4 = renders_dir / f"{safe_id}.mp4"
        if not mp4.is_file() and renders_dir.is_dir():
            cands = list(renders_dir.glob("*.mp4"))
            if cands:
                mp4 = cands[0]
        if not mp4.is_file():
            raise HTTPException(status_code=404, detail="Rendered MP4 not found")
        headers = {"Content-Disposition": f'attachment; filename="{mp4.name}"'} if download else {}
        return FileResponse(mp4, media_type="video/mp4", headers=headers)

    return app


def _update_dotenv_keys(env_path: Path, updates: dict[str, Any]) -> None:
    existing_lines = env_path.read_text(encoding="utf-8", errors="ignore").splitlines() if env_path.is_file() else []
    clean_updates = {
        str(k).strip(): str(v).strip()
        for k, v in updates.items()
        if str(k).strip() in TRACKED_ENV_KEYS and str(v).strip()
    }
    if not clean_updates:
        return
    out_lines: list[str] = []
    seen: set[str] = set()
    for ln in existing_lines:
        stripped = ln.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            k = stripped.split("=", 1)[0].strip()
            if k in clean_updates:
                out_lines.append(f"{k}={clean_updates[k]}")
                seen.add(k)
                continue
        out_lines.append(ln)
    for k, v in clean_updates.items():
        if k not in seen:
            out_lines.append(f"{k}={v}")
    env_path.write_text("\n".join(out_lines).rstrip() + "\n", encoding="utf-8")


app = _create_app()


def _studio_pro_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/studio/meta", timeout=1.5) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            return bool(data.get("studio_pro"))
    except Exception:
        return False


def _free_stale_port_listener(port: int) -> None:
    """If an older read-only Backlot process is occupying port 4750 without Studio Pro routes, stop it cleanly."""
    if _studio_pro_alive(port):
        return
    try:
        if os.name == "nt":
            res = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=8, stdin=subprocess.DEVNULL)
            for ln in (res.stdout or "").splitlines():
                if f"127.0.0.1:{port}" in ln and "LISTENING" in ln:
                    parts = ln.split()
                    pid = int(parts[-1])
                    if pid > 4 and pid != os.getpid():
                        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
        elif sys.platform == "darwin":
            import signal
            res = subprocess.run(["lsof", "-ti", f"tcp:{port}"], capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
            for tok in (res.stdout or "").split():
                try:
                    pid = int(tok)
                    if pid > 1 and pid != os.getpid():
                        os.kill(pid, signal.SIGTERM)
                except (ValueError, OSError):
                    pass
        else:
            subprocess.run(["fuser", "-k", f"{port}/tcp"], capture_output=True, timeout=5, stdin=subprocess.DEVNULL)
    except Exception:
        pass


def open_studio(port: int = 4750, open_browser: bool = True) -> int:
    if not _studio_pro_alive(port):
        _free_stale_port_listener(port)
        cmd = [sys.executable, str(Path(__file__).resolve()), "serve", "--port", str(port)]
        kwargs: dict[str, Any] = {
            "cwd": str(OM_ROOT),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)

        deadline = time.time() + 16.0
        while time.time() < deadline:
            if _studio_pro_alive(port):
                break
            time.sleep(0.35)

    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    print(f"Video Đồ Họa Studio Pro: {url}", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Video Đồ Họa Studio Pro Web Server")
    sub = parser.add_subparsers(dest="command")

    p_open = sub.add_parser("open")
    p_open.add_argument("--port", type=int, default=int(os.environ.get("BACKLOT_PORT", "4750")))
    p_open.add_argument("--no-browser", action="store_true")

    p_serve = sub.add_parser("serve")
    p_serve.add_argument("--port", type=int, default=int(os.environ.get("BACKLOT_PORT", "4750")))

    args = parser.parse_args(argv)
    if args.command == "serve":
        import uvicorn

        uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
        return 0
    return open_studio(port=getattr(args, "port", 4750), open_browser=not getattr(args, "no_browser", False))


if __name__ == "__main__":
    raise SystemExit(main())
