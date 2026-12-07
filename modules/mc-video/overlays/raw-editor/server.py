"""Local browser editor and automation entry point for PhongBanAI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import sys
from threading import RLock, Thread
from urllib.parse import parse_qs, unquote, urlsplit
import uuid
import webbrowser

import pipeline as edit
import commands
import avatar
import generate_video
from renderer import render, SOCIAL_CSS
from social_video import script_text, use_original
from typography import FONT_CSS, FONT_FILE, ILLUSTRATION_FILE, embed_illustration_font

TASKS = {}
LOCK = RLock()
POOL = ThreadPoolExecutor(max_workers=1)
STORYBOARD_POOL = ThreadPoolExecutor(max_workers=1)
STORYBOARDS = edit.HERE / "storyboards"
STATIC = {
    "": "index.html", "editor.js": "editor.js", "style.css": "style.css",
    SOCIAL_CSS.name: SOCIAL_CSS,
    **{f"fonts/{file.name}": file for file in (FONT_CSS, FONT_FILE)},
}


def create(name, receive):
    suffix = Path(name).suffix.lower()
    if suffix not in edit.VIDEO:
        raise ValueError("Chọn video MP4, MOV, WebM hoặc MKV.")
    edit.JOBS.mkdir(parents=True, exist_ok=True)
    job = uuid.uuid4().hex
    d = edit.JOBS / job
    d.mkdir()
    raw = d / ("original" + suffix)
    try:
        receive(raw)
        edit.import_video(d, raw, name)
    except Exception:
        shutil.rmtree(d)
        raise
    return job, d


def status(d):
    p = edit.load(d)
    word_file = d / "transcript.json"
    export_file = d / "export.json"
    result = json.loads(export_file.read_text(encoding="utf-8")) if export_file.exists() else None
    if result and (not (d/"export.mp4").is_file() or result["revision"] != p["revision"]):
        result = None
    return {"id": d.name, "project": p, "transcript": json.loads(word_file.read_text(encoding="utf-8")) if word_file.exists() else None,
            "task": TASKS.get(d.name), "export": result, "hasScript": (d/"Kich-ban-dung.txt").is_file()}


def idle(d):
    if TASKS.get(d.name, {}).get("state") in ("queued", "running"):
        raise ValueError("Dự án đang xử lý. Đợi xong rồi thử lại.")


def save(d, incoming):
    old = edit.load(d)
    if incoming.get("revision") != old["revision"]:
        raise ValueError("Bản project đã thay đổi. Tải lại trước khi lưu.")
    p = edit.validate(incoming, old)
    if p != old:
        p["revision"] = old["revision"] + 1
        edit.write_json(d / "project.json", p)
    return p


def submit(d, kind, fn, *args, pool=POOL, meta=None):
    idle(d)
    extra = dict(meta or {})
    TASKS[d.name] = {"kind": kind, "state": "queued", **extra}

    def task():
        with LOCK:
            TASKS[d.name] = {"kind": kind, "state": "running", **extra}
        try:
            fn(d, *args)
        except Exception as e:
            result = {"kind": kind, "state": "failed", "error": str(e), **extra}
        else:
            result = {"kind": kind, "state": "done", **extra}
        with LOCK:
            TASKS[d.name] = result
    pool.submit(task)
    return TASKS[d.name]


def storyboard_path(job):
    if not isinstance(job, str) or not re.fullmatch(r"[a-f0-9]{32}", job):
        raise ValueError("Mã kịch bản không hợp lệ.")
    return STORYBOARDS/job


def _resolve_project_sources(payload: dict) -> list[Path]:
    ids = []
    src = payload.get("sourceProject")
    if src is not None:
        if not isinstance(src, str):
            raise ValueError("Mã dự án video thô không hợp lệ.")
        ids.append(src)
    extras = payload.get("extraProjects")
    if isinstance(extras, list):
        for item in extras[:6]:
            if isinstance(item, str) and item not in ids:
                ids.append(item)
    return [edit.job_dir(pid) / "source.mp4" for pid in ids]


def queue_storyboard(brief, *, source_clips=None):
    valid_clips = [Path(c) for c in (source_clips or []) if c and Path(c).is_file()]
    brief = edit.clean_text(brief or ("Hậu kỳ chuyên nghiệp video tự quay" if valid_clips else ""), generate_video.MAX_BRIEF)
    if not brief:
        raise ValueError("Nhập chủ đề cho kịch bản.")
    seconds = generate_video.requested_seconds(brief)
    key = generate_video.configured_key()
    use_self_rec = bool(valid_clips and not generate_video.wants_ai_presenter_replacement(brief))
    if not key and not use_self_rec:
        raise ValueError("Chưa có khóa Codex trên máy để viết kịch bản.")
    STORYBOARDS.mkdir(exist_ok=True)
    with LOCK:
        if any(t["kind"] == "storyboard" and t["state"] in ("queued", "running") for t in TASKS.values()):
            raise ValueError("Đang có kịch bản được viết. Anh chờ xong rồi thử lại.")
        d = storyboard_path(uuid.uuid4().hex)
        fn = partial(generate_video.prepare_storyboard, source_clips=valid_clips) if valid_clips else generate_video.prepare_storyboard
        submit(d, "storyboard", fn, key, brief, seconds, pool=STORYBOARD_POOL)
    return {"storyboardId": d.name}


def queue_generation(brief, source=None, *, extra_sources=None, script="", image=None, storyboard=None):
    brief = edit.clean_text(brief or "", generate_video.MAX_BRIEF)
    all_sources = [Path(s) for s in [source, *(extra_sources or [])] if s is not None and Path(s).is_file()]
    gen_mode = "ai_presenter"
    if storyboard is not None:
        location = storyboard_path(storyboard)
        if not location.is_file():
            raise ValueError("Kịch bản chưa sẵn sàng. Anh đợi bot gửi bản dựng rồi thử lại nhé.")
        draft = json.loads(location.read_text(encoding="utf-8"))
        eff_brief = brief or draft.get("brief", "")
        if all_sources and not generate_video.wants_ai_presenter_replacement(eff_brief) and draft.get("mode") != "self_recorded_broll":
            gen_mode = "self_recorded_speaker"
            build_fn = partial(generate_video.build_original, extra_clips=all_sources[1:], storyboard=draft)
            args = (all_sources[0], eff_brief)
        else:
            gen_mode = draft.get("mode") or ("self_recorded_broll" if all_sources else "ai_presenter")
            config = generate_video.settings(draft["brief"], "\n".join(draft["lines"]), image)
            build_fn = partial(generate_video.build, storyboard=draft, extra_clips=all_sources[1:])
            args = (replace(config, seconds=draft["seconds"]), all_sources[0] if all_sources else None)
    elif (all_sources and not generate_video.wants_ai_presenter_replacement(brief) and not script and image is None) or use_original(brief):
        if not all_sources:
            raise ValueError("Gửi video tự quay trước khi yêu cầu giữ giọng gốc.")
        gen_mode = "self_recorded_speaker"
        build_fn = partial(generate_video.build_original, extra_clips=all_sources[1:])
        args = (all_sources[0], brief or "Hậu kỳ chuyên nghiệp video tự quay")
    else:
        config = generate_video.settings(brief, script, image)
        build_fn = partial(generate_video.build, extra_clips=all_sources[1:])
        args = (config, all_sources[0] if all_sources else None)
    edit.JOBS.mkdir(parents=True, exist_ok=True)
    with LOCK:
        if any(t["kind"] == "generate" and t["state"] in ("queued", "running") for t in TASKS.values()):
            raise ValueError("Đang có video được tạo. Chờ video đó hoàn thành rồi thử lại.")
        destination = edit.JOBS / uuid.uuid4().hex

        def progress(stage):
            with LOCK:
                TASKS[destination.name]["stage"] = stage

        submit(destination, "generate", build_fn, *args, progress, meta={"mode": gen_mode})
    return {"generationId": destination.name, "mode": gen_mode}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def body(self, limit):
        size = int(self.headers.get("Content-Length", "0"))
        if self.headers.get("Transfer-Encoding") or not 0 < size <= limit:
            raise ValueError("Kích thước dữ liệu không hợp lệ.")
        remaining = size
        while remaining:
            chunk = self.rfile.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("File truyền chưa đủ dữ liệu.")
            remaining -= len(chunk)
            yield chunk

    def receive(self, dst, limit):
        with dst.open("xb") as f:
            for chunk in self.body(limit):
                f.write(chunk)

    def read_json(self, limit=4 * 1024 * 1024):
        value = json.loads(b"".join(self.body(limit)))
        if not isinstance(value, dict):
            raise ValueError("Cần dữ liệu JSON dạng object.")
        return value

    def json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def serve(self, file, data=None):
        size = len(data) if data is not None else file.stat().st_size
        a, b = 0, size - 1
        val = self.headers.get("Range")
        if val:
            m = re.fullmatch(r"bytes=(\d*)-(\d*)", val)
            if m and m[1]:
                a, b = int(m[1]), min(b, int(m[2])) if m[2] else b
            elif m and m[2]:
                a = max(0, size-int(m[2]))
            else:
                a = size
            if not 0 <= a <= b:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(206 if val else 200)
        mime = {".js": "application/javascript", ".html": "text/html", ".css": "text/css"}.get(file.suffix)
        self.send_header("Content-Type", (mime + "; charset=utf-8") if mime else (mimetypes.guess_type(file)[0] or "application/octet-stream"))
        self.send_header("Content-Length", str(b-a+1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if val:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        if data is not None:
            self.wfile.write(data[a:b+1])
            return
        with file.open("rb") as f:
            f.seek(a)
            remain = b-a+1
            while remain:
                chunk = f.read(min(remain, 1024*1024))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remain -= len(chunk)

    def dispatch(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = self.headers.get("Host")
        origin = self.headers.get("Origin")
        write = self.command == "POST"
        if (host not in hosts or self.headers.get("Sec-Fetch-Site") == "cross-site"
                or (origin and origin != f"http://{host}")
                or (write and self.headers.get("X-PBAI-Editor") != "1")):
            return self.json({"error": "Chỉ cho phép editor trên máy này."}, 403)
        url = urlsplit(self.path)
        path = url.path.strip("/")
        q = parse_qs(url.query)
        name = q.get("name", [""])[0]
        if not write and path in STATIC:
            return self.serve(edit.HERE / STATIC[path])
        if not write and path == "api/health":
            with LOCK:
                busy = any(t.get("state") in ("queued", "running") for t in TASKS.values())
            return self.json({"service": "phongbanai-raw-editor", "generation": True, "editFlow": True, "socialTemplate": True, "storyboards": True, "selfRecordedPriority": True, "busy": busy})
        if write and path == "api/shutdown":
            with LOCK:
                if any(t.get("state") in ("queued", "running") for t in TASKS.values()):
                    return self.json({"ok": False, "busy": True}, 409)
            Thread(target=self.server.shutdown, daemon=True).start()
            return self.json({"ok": True, "stopping": True})
        if write and path == "api/storyboards":
            payload = self.read_json(64*1024)
            sources = _resolve_project_sources(payload)
            return self.json(queue_storyboard(payload.get("brief", ""), source_clips=sources), 202)
        if not write and path.startswith("api/storyboards/"):
            d = storyboard_path(path.removeprefix("api/storyboards/"))
            if d.is_file():
                draft = json.loads(d.read_text(encoding="utf-8"))
                body_text = (
                    generate_video.format_storyboard_body(draft)
                    if hasattr(generate_video, "format_storyboard_body")
                    else script_text(draft["title"], draft["lines"], draft["beats"], draft["visual"])
                )
                return self.json({"state": "done", "mode": draft.get("mode", "ai_presenter"), "text": body_text})
            with LOCK:
                task = TASKS.get(d.name)
                if task and task["kind"] == "storyboard":
                    return self.json(task)
            return self.json({"error": "Không tìm thấy kịch bản."}, 404)
        if path == "api/generations" and write:
            payload = self.read_json(16*1024**2)
            sources = _resolve_project_sources(payload)
            return self.json(queue_generation(payload.get("brief", ""), sources[0] if sources else None,
                                              extra_sources=sources[1:], script=payload.get("script", ""),
                                              image=payload.get("image"), storyboard=payload.get("storyboardId")), 202)
        if not write and path.startswith("api/generations/"):
            job = path.removeprefix("api/generations/")
            with LOCK:
                task = TASKS.get(job)
                if task and task["kind"] == "generate":
                    return self.json(task)
                if re.fullmatch(r"[a-f0-9]{32}", job) and (edit.JOBS/job/"project.json").is_file():
                    if edit.load(edit.JOBS/job).get("generated") is True:
                        has_avatar = (edit.JOBS/job/"Nguoi-Dan.png").is_file()
                        return self.json({"kind": "generate", "state": "done", "mode": "ai_presenter" if has_avatar else "self_recorded_speaker"})
            return self.json({"error": "Không tìm thấy yêu cầu tạo video. Có thể trình dựng đã khởi động lại."}, 404)
        if path == "api/projects":
            if write:
                job, d = create(name, lambda f: self.receive(f, 2*1024**3))
                return self.json({"id": job, "project": edit.load(d)}, 201)
            projects = []
            if edit.JOBS.exists():
                for f in sorted(edit.JOBS.glob("*/project.json"), key=lambda x: x.stat().st_mtime, reverse=True):
                    if re.fullmatch(r"[a-f0-9]{32}", f.parent.name):
                        project = edit.load(f.parent)
                        projects.append({"id": f.parent.name, "title": project["title"],
                                         "featuredSample": project.get("featuredSample") is True})
            return self.json(projects)
        parts = path.split("/")
        if len(parts) >= 3 and parts[:2] == ["api", "projects"]:
            d = edit.job_dir(parts[2])
            if len(parts) == 3 and not write:
                with LOCK:
                    return self.json(status(d))
            if len(parts) == 5 and parts[3] == "media" and not write:
                fn = unquote(parts[4])
                allowed = {"source.mp4", "export.mp4", "Kich-ban-dung.txt",
                           *(f for x in edit.load(d)["assets"] for f in (x["file"], x.get("matte")) if f)}
                if fn in allowed and (d/fn).is_file():
                    if fn == ILLUSTRATION_FILE:
                        return self.serve(d/fn, embed_illustration_font((d/fn).read_bytes()))
                    return self.serve(d/fn)
            if len(parts) == 4 and write:
                action = parts[3]
                if action == "assets":
                    suffix = Path(name).suffix.lower()
                    if suffix not in edit.VIDEO | edit.IMAGES:
                        raise ValueError("Chọn video hoặc ảnh PNG, JPG, WebP.")
                    raw = d / ("incoming-" + uuid.uuid4().hex + suffix)
                    try:
                        self.receive(raw, 512*1024**2)
                        with LOCK:
                            idle(d)
                            asset = edit.add_asset(d, raw, name, suffix, presenter=q.get("presenter", ["0"])[0] == "1")
                        return self.json(asset, 201)
                    finally:
                        raw.unlink(missing_ok=True)
                b = self.read_json(avatar.BODY_LIMIT) if action == "avatar" else self.read_json()
                with LOCK:
                    idle(d)
                    if action == "avatar":
                        args = avatar.inputs(b)
                        incoming = b.get("project")
                        if not isinstance(incoming, dict):
                            raise ValueError("Thiếu bản dựng hiện tại.")
                        save(d, incoming)
                        return self.json(submit(d, action, avatar.generate, *args), 202)
                    if action == "save":
                        return self.json(save(d, b))
                    if action == "analyze":
                        return self.json(submit(d, action, edit.analyze, b.get("language", "vi")), 202)
                    if action == "command":
                        if generate_video.is_request(b.get("command")):
                            return self.json(queue_generation(b["command"], d/"source.mp4"), 202)
                        old = edit.load(d)
                        incoming = b.get("project")
                        if not isinstance(incoming, dict) or incoming.get("revision") != old["revision"]:
                            raise ValueError("Bản project đã thay đổi. Tải lại trước khi gửi lệnh.")
                        draft = edit.validate(incoming, old)
                        kind, result = commands.parse(draft, b.get("command", ""))
                        if kind == "save":
                            p, message = result
                            p = save(d, p)
                            return self.json({"project": p, "message": message})
                        save(d, draft)
                        if kind == "analyze":
                            return self.json(submit(d, kind, edit.analyze, b.get("language", "vi"), result), 202)
                        if kind == "render":
                            return self.json(submit(d, kind, render), 202)
                        if kind == "matte":
                            return self.json(submit(d, kind, edit.remove_background, result), 202)
                    if action == "render":
                        save(d, b)
                        return self.json(submit(d, action, render), 202)
        return self.json({"error": "Không tìm thấy."}, 404)

    def handle_request(self):
        try:
            self.dispatch()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, OSError, TimeoutError) as e:
            self.json({"error": str(e)}, 400)
        except Exception as e:
            self.log_error("%s", e)
            self.json({"error": "Lỗi xử lý. Kiểm tra nhật ký của editor."}, 500)

    do_GET = do_POST = handle_request


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8183)
    s.add_argument("--open", action="store_true", help="Mở trình duyệt khi editor sẵn sàng")
    c = sub.add_parser("prepare")
    c.add_argument("--video", type=Path, required=True)
    c.add_argument("--language", default="vi")
    c.add_argument("--broll", type=Path, action="append", default=[])
    for name in ("status", "render", "plan"):
        c = sub.add_parser(name)
        c.add_argument("--project", required=True)
        if name == "plan":
            c.add_argument("--file", type=Path, required=True)
    args = ap.parse_args()
    if args.command == "serve":
        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/"
            print(f"PhongBanAI Raw Editor: {url}", flush=True)
            if args.open:
                webbrowser.open(url)
            server.serve_forever()
        return
    if args.command == "prepare":
        job, d = create(args.video.name, lambda f: shutil.copyfile(args.video, f))
        try:
            for src in args.broll:
                suffix = src.suffix.lower()
                if suffix not in edit.VIDEO | edit.IMAGES:
                    raise ValueError("Định dạng cảnh trám không hợp lệ.")
                edit.add_asset(d, src.resolve(), src.name, suffix)
            edit.analyze(d, args.language)
        except Exception as e:
            print(json.dumps({"ok": False, "id": job, "error": str(e)}, ensure_ascii=False))
            raise SystemExit(1)
    else:
        d = edit.job_dir(args.project)
        if args.command == "render":
            print(json.dumps({"ok": True, **render(d), "path": str(d/"export.mp4")}, ensure_ascii=False))
            return
        if args.command == "plan":
            old = edit.load(d)
            patch = json.loads(args.file.read_text(encoding="utf-8-sig"))
            if not isinstance(patch, dict):
                raise ValueError("Kế hoạch phải là JSON object.")
            save(d, {**old, **patch})
    print(json.dumps({"ok": True, "id": d.name, "project": str(d/"project.json"),
                      "transcript": str(d/"transcript.json") if (d/"transcript.json").is_file() else None,
                      "editor": f"http://127.0.0.1:8183/?project={d.name}"}, ensure_ascii=False))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        raise SystemExit(1)
