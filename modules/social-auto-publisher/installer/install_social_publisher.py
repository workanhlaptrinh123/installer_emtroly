#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Install and configure Social Auto Publisher skills, SQLite queue, and Gateway reload."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys


def _load_shared_telegram_access():
    mod_name = "_emtroly_video_telegram_access"
    if mod_name in sys.modules:
        return sys.modules[mod_name]
    cand = Path(__file__).resolve().parents[2] / "video_telegram_access.py"
    if cand.is_file():
        spec = importlib.util.spec_from_file_location(mod_name, str(cand))
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = mod
            spec.loader.exec_module(mod)
            return mod
    return None


for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


DEFAULT_SKILLS = [
    "core-social-publishing",
    "facebook-youtube-auto-publisher",
    "tiktok-auto-publisher",
    "schedule-task-cron",
    "shared-watchdog-center",
]


def app_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if os.name == "nt" and local_app:
        return Path(local_app) / "EmTroLy" / "Apps" / "social-auto-publisher"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "social-auto-publisher"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def find_openclaw_roots() -> list[Path]:
    configured = os.environ.get("OPENCLAW_CONFIG_PATH", "").strip()
    if configured:
        cfg = Path(configured).expanduser()
        if cfg.is_file():
            return [cfg.parent.resolve()]

    raw_home = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", "").strip()
    home = Path(raw_home).expanduser() if raw_home else Path.home()
    candidates = [
        home / "openclaw",
        *sorted(home.glob(".openclaw-member-*")),
        home / ".openclaw",
    ]
    roots: list[Path] = []
    seen: set[Path] = set()
    for cand in candidates:
        if (cand / "openclaw.json").is_file():
            resolved = cand.resolve()
            if resolved not in seen:
                seen.add(resolved)
                roots.append(resolved)
    return roots


def resolve_skills_source(oc_root: Path) -> Path:
    base = repo_root()
    for cand in (
        base / "native" / "skills",
        oc_root / "module-catalog" / "skills",
    ):
        if (cand / "core-social-publishing" / "SKILL.md").is_file():
            return cand
    raise RuntimeError("Không tìm thấy thư mục nguồn skill của Đăng Bài Tự Động (native/skills).")


def resolve_skill_names(oc_root: Path) -> list[str]:
    base = repo_root()
    for map_path in (
        base / "native" / "module-skills.json",
        oc_root / "module-catalog" / "module-skills.json",
    ):
        if map_path.is_file():
            try:
                data = json.loads(map_path.read_text(encoding="utf-8"))
                names = [str(s).strip() for s in (data.get("social-auto-publisher") or []) if str(s).strip()]
                if names:
                    return names
            except (OSError, ValueError):
                pass
    return list(DEFAULT_SKILLS)


def init_sqlite_queue(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS scheduled_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sheet_row_id TEXT NOT NULL UNIQUE,
                title TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                media_path TEXT NOT NULL DEFAULT '',
                scheduled_at TEXT NOT NULL DEFAULT '',
                approval_state TEXT NOT NULL DEFAULT 'NHAP',
                facebook_enabled INTEGER NOT NULL DEFAULT 0,
                youtube_enabled INTEGER NOT NULL DEFAULT 0,
                tiktok_enabled INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS channel_deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                channel TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'PENDING',
                published_url TEXT NOT NULL DEFAULT '',
                error_code TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                UNIQUE(post_id, channel),
                FOREIGN KEY(post_id) REFERENCES scheduled_posts(id) ON DELETE CASCADE
            )
            """
        )
        conn.commit()
    try:
        os.chmod(db_path, 0o600)
    except OSError:
        pass


def ensure_env_placeholder(target: Path) -> Path:
    env_file = target / ".env"
    target.mkdir(parents=True, exist_ok=True)
    if not env_file.is_file():
        env_file.write_text(
            "# Chỉ điền nhóm key của nền tảng sẽ dùng; kênh không dùng để trống.\n"
            "\n# Facebook\n"
            "META_APP_ID=\n"
            "META_APP_SECRET=\n"
            "\n# Google Sheet & YouTube\n"
            "GOOGLE_OAUTH_CLIENT_ID=\n"
            "GOOGLE_OAUTH_CLIENT_SECRET=\n"
            "\n# TikTok\n"
            "TIKTOK_CLIENT_KEY=\n"
            "TIKTOK_CLIENT_SECRET=\n"
            "\n# Các biến dưới đây do wizard tự cập nhật sau khi kết nối.\n"
            "META_ACCESS_TOKEN=\n"
            "META_PAGE_ID=\n"
            "GOOGLE_OAUTH_REFRESH_TOKEN=\n"
            "GOOGLE_SHEET_ID=\n"
            "YOUTUBE_CHANNEL_ID=\n"
            "TIKTOK_ACCESS_TOKEN=\n"
            "TIKTOK_REFRESH_TOKEN=\n"
            "TIKTOK_OPEN_ID=\n"
            "\n# Worker an toàn: xem trước/tạm dừng cho đến khi chủ tài khoản bật rõ ràng.\n"
            "DRY_RUN=true\n"
            "PAUSED=true\n"
            "POLL_INTERVAL_SECONDS=300\n"
            "GOOGLE_SHEET_TAB=Lịch đăng\n"
            "PUBLISH_TIMEZONE=Asia/Ho_Chi_Minh\n"
            "MEDIA_DIR=media\n",
            encoding="utf-8",
        )
        try:
            os.chmod(env_file, 0o600)
        except OSError:
            pass
    return env_file


def install_channel_connector(target: Path) -> tuple[Path, Path]:
    """Copy the OAuth wizard and launcher beside the installed application."""
    source_installer = Path(__file__).resolve().parent
    source_module = source_installer.parent
    target_installer = target / "installer"
    target_installer.mkdir(parents=True, exist_ok=True)

    connector_source = source_installer / "connect_channels.py"
    connector_target = target_installer / "connect_channels.py"
    shutil.copy2(connector_source, connector_target)

    launcher_source = source_module / "launch-channel-connector.ps1"
    launcher_target = target / "launch-channel-connector.ps1"
    shutil.copy2(launcher_source, launcher_target)
    return connector_target, launcher_target


def install_runtime(target: Path) -> dict[str, Path]:
    """Install the real worker and its platform process wrappers.

    Keep user state (``.env``, SQLite queue, logs and media) intact on update;
    only source/runtime files are replaced.
    """
    source_module = Path(__file__).resolve().parent.parent
    source_app = source_module / "app"
    if not (source_app / "cli.py").is_file():
        raise RuntimeError("Thiếu runtime app/cli.py của Đăng Bài Tự Động.")
    target_app = target / "app"
    if target_app.exists():
        shutil.rmtree(target_app)
    shutil.copytree(
        source_app,
        target_app,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    paths: dict[str, Path] = {"app": target_app}
    for name in ("manage.sh", "setup_and_start.sh", "manage.ps1", "setup_and_start.ps1"):
        src = source_module / name
        if not src.is_file():
            raise RuntimeError(f"Thiếu tệp runtime {name}.")
        dst = target / name
        shutil.copy2(src, dst)
        paths[name] = dst
        if name.endswith(".sh"):
            try:
                os.chmod(dst, 0o750)
            except OSError:
                pass
    return paths


def register_worker(target: Path) -> bool:
    """Register a dormant-by-default background worker for this user."""
    try:
        if os.name == "nt":
            ps = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
            script = target / "setup_and_start.ps1"
            if ps and script.is_file():
                result = subprocess.run(
                    [ps, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                    cwd=str(target), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                return result.returncode == 0
        script = target / "setup_and_start.sh"
        if script.is_file() and os.name != "nt":
            result = subprocess.run(["bash", str(script)], cwd=str(target), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90)
            return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def sync_instance_skills_and_policy(oc_root: Path, target: Path, env_file: Path) -> list[str]:
    vta = _load_shared_telegram_access()
    skills_src = resolve_skills_source(oc_root)
    skill_names = resolve_skill_names(oc_root)
    ws_skills = oc_root / "workspace" / "skills"
    if vta is not None:
        vta.ensure_real_dir_resilient(ws_skills)
    else:
        ws_skills.mkdir(parents=True, exist_ok=True)

    extra_ws_skills = [
        oc_root / sub / "skills"
        for sub in ("workspace-video", "workspace-mc-video", "workspace-openmontage")
        if (oc_root / sub).is_dir()
    ]

    copied: list[str] = []
    for name in skill_names:
        src = skills_src / name
        if not (src / "SKILL.md").is_file():
            continue
        dst = ws_skills / name
        if vta is not None:
            vta.rmtree_resilient(dst)
            if vta.copy_tree_resilient(src, dst):
                copied.append(name)
            for ded_skills in extra_ws_skills:
                vta.rmtree_resilient(ded_skills / name)
                vta.copy_tree_resilient(src, ded_skills / name)
        else:
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            copied.append(name)

    if not copied:
        raise RuntimeError("Không sao chép được bộ skill Đăng Bài Tự Động vào workspace.")

    state_dir = oc_root / "module-state"
    state_dir.mkdir(parents=True, exist_ok=True)
    state_file = state_dir / "social-auto-publisher.json"
    state_file.write_text(
        json.dumps(
            {
                "id": "social-auto-publisher",
                "version": "1.0.0",
                "tier": "optional",
                "status": "installed",
                "installed_at": datetime.now(timezone.utc).isoformat(),
                "platform": sys.platform,
                "skills": copied,
                "app_root": str(target),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    agents_md = oc_root / "workspace" / "AGENTS.md"
    marker_block = (
        "\n<!-- emtroly-social-auto-publisher:start -->\n"
        "## Đăng Bài Đa Kênh — Vận Hành Bằng AI Hiểu Ngữ Cảnh Tự Nhiên (Google Sheet → Fanpage / YouTube / TikTok)\n"
        f"- Thư mục runtime & hàng đợi SQLite: `{target.as_posix()}` (`queue.sqlite3`).\n"
        f"- Tệp khóa kết nối `.env`: `{env_file.as_posix()}` (gồm `META_ACCESS_TOKEN`, `GOOGLE_OAUTH_REFRESH_TOKEN`, `TIKTOK_ACCESS_TOKEN`).\n"
        "- **Hiểu ngữ cảnh tự nhiên bằng AI**: Tự hiểu cách gọi kênh đời thường (*phở bò / page* = Facebook Fanpage, *tóp tóp* = TikTok, *ytb* = YouTube), tự gom ảnh/video vừa gửi trong phiên chat, và nếu người dùng vừa dặn sửa nhẹ nội dung/tiêu đề vừa chốt đăng/lên lịch trong cùng 1 câu (*“sửa tiêu đề gọn lại rồi đăng lên Fanpage lúc 20h luôn nhé”*) thì cập nhật và thực thi liền mạch.\n"
        "- **Làm video cho bài đăng**: Nếu người dùng yêu cầu tạo video để đăng đa kênh, chỉ dùng Muse Video AI qua `scripts/muse_video_client.py` (model `muse-video-2`). Không dùng HyperFrames, Video Factory, `make_reel.py` hoặc pipeline dựng video cục bộ. Video đã duyệt được ghi vào cột `File video` rồi mới đưa vào lịch đăng.\n"
        "- Mặc định chạy chế độ xem trước an toàn; chỉ đăng thật lên kênh được bật (`BẬT`) khi người dùng xác nhận duyệt tự nhiên hoặc dòng trong Google Sheet có trạng thái `DUYỆT`.\n"
        "<!-- emtroly-social-auto-publisher:end -->\n"
    )
    for ws_sub in ("workspace", "workspace-video", "workspace-mc-video", "workspace-openmontage"):
        ws_dir = oc_root / ws_sub
        if ws_sub != "workspace" and not ws_dir.is_dir():
            continue
        ag_file = ws_dir / "AGENTS.md"
        try:
            import re as _re
            cur_txt = ag_file.read_text(encoding="utf-8") if ag_file.is_file() else ""
            if "emtroly-social-auto-publisher:start" in cur_txt:
                updated_txt = _re.sub(
                    r"\n?<!-- emtroly-social-auto-publisher:start -->.*?<!-- emtroly-social-auto-publisher:end -->\n?",
                    marker_block,
                    cur_txt,
                    flags=_re.DOTALL,
                )
                new_txt = updated_txt.rstrip() + "\n"
            else:
                new_txt = cur_txt.rstrip() + "\n" + marker_block
            if vta is not None:
                vta.write_text_resilient(ag_file, new_txt)
            else:
                ag_file.parent.mkdir(parents=True, exist_ok=True)
                ag_file.write_text(new_txt, encoding="utf-8")
        except OSError:
            pass

    return copied


def restart_gateway_soft(oc_root: Path) -> bool:
    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        if os.name == "nt":
            inst_ps1 = oc_root / "openclaw-instance.ps1"
            ps_exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            if inst_ps1.is_file() and ps_exe.is_file():
                res = subprocess.run(
                    [
                        str(ps_exe),
                        "-NoLogo",
                        "-NoProfile",
                        "-NonInteractive",
                        "-ExecutionPolicy",
                        "Bypass",
                        "-WindowStyle",
                        "Hidden",
                        "-File",
                        str(inst_ps1),
                        "gateway",
                        "restart",
                    ],
                    cwd=str(oc_root),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=90,
                    creationflags=no_win,
                )
                return res.returncode == 0

        oc_bin = shutil.which("openclaw") or str(Path.home() / ".local/bin/openclaw")
        if oc_bin and Path(oc_bin).is_file():
            env = os.environ.copy()
            env["OPENCLAW_STATE_DIR"] = str(oc_root)
            env["OPENCLAW_CONFIG_PATH"] = str(oc_root / "openclaw.json")
            res = subprocess.run(
                [oc_bin, "gateway", "restart"],
                cwd=str(oc_root),
                env=env,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=90,
            )
            return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="Đồng bộ lại bản mới nhất của bộ skill")
    parser.add_argument("--no-restart", action="store_true", help="Bỏ qua khởi động lại Gateway")
    args = parser.parse_args()

    roots = find_openclaw_roots()
    if not roots:
        raise RuntimeError(
            "Chưa tìm thấy Em Trợ Lý (OpenClaw) trên máy. Hãy cài đặt Em Trợ Lý ở mục Cài đặt nhanh trước nhé!"
        )

    target = app_root()
    print(f"Đang chuẩn bị không gian lưu trữ Đăng Bài Tự Động tại {target}...", flush=True)
    env_file = ensure_env_placeholder(target)
    connector_path, launcher_path = install_channel_connector(target)
    runtime_paths = install_runtime(target)
    worker_registered = register_worker(target)
    queue_db = target / "queue.sqlite3"
    init_sqlite_queue(queue_db)

    synced_skills: list[str] = []
    synced_roots: list[Path] = []
    last_sync_err: Exception | None = None
    for oc_root in roots:
        print(f"Đang đồng bộ bộ skill Đăng Bài Tự Động vào {oc_root}...", flush=True)
        try:
            synced_skills = sync_instance_skills_and_policy(oc_root, target, env_file)
            synced_roots.append(oc_root)
        except (OSError, RuntimeError) as exc:
            last_sync_err = exc
            print(f"[Lưu ý] Bỏ qua thư mục OpenClaw cũ bị khóa quyền ({oc_root}): {exc}", flush=True)
            continue
        if not args.no_restart:
            print("Đang khởi động lại nhẹ OpenClaw Gateway để nạp bộ skill mới...", flush=True)
            if restart_gateway_soft(oc_root):
                print("✓ Đã nạp lại OpenClaw Gateway thành công.", flush=True)
            else:
                print("Lưu ý: Bộ skill đã sẵn sàng và sẽ tự áp dụng ở phiên làm việc tiếp theo.", flush=True)
    if not synced_roots:
        raise RuntimeError(str(last_sync_err or "Không sao chép được bộ skill Đăng Bài Tự Động vào workspace."))

    meta_path = target / "social-auto-publisher.runtime.json"
    meta_path.write_text(
        json.dumps(
            {
                "product": "social-auto-publisher",
                "version": "1.0.0",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "queue_db": str(queue_db),
                "env_path": str(env_file),
                "channel_connector": str(connector_path),
                "channel_launcher": str(launcher_path),
                "runtime": {key: str(value) for key, value in runtime_paths.items()},
                "worker": str(target / "app" / "cli.py"),
                "worker_registered": worker_registered,
                "skills": synced_skills,
                "openclaw_roots": [str(r) for r in roots],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    action_label = "cập nhật" if args.update else "cài đặt"
    print(f"✓ Hoàn tất {action_label} Đăng Bài Tự Động ({len(synced_skills)} skill).", flush=True)
    if (
        os.environ.get("EMTROLY_CALLER_SENDS_TG_NOTICE", "").strip() != "1"
        and os.environ.get("EMTROLY_DISABLE_TELEGRAM_NOTICE", "").strip() != "1"
    ):
        _notify_telegram_owners_direct(roots, is_update=bool(args.update))
    return 0


def _notify_telegram_owners_direct(roots: list[Path], *, is_update: bool = False) -> None:
    import re
    import urllib.request

    token = ""
    owners: list[str] = []
    for oc_root in roots:
        tf = oc_root / "telegram.token"
        if not token and tf.is_file():
            try:
                raw = re.sub(r"\s+", "", tf.read_text(encoding="utf-8", errors="ignore").strip())
                m = re.fullmatch(r"(?i)(?:bot)?([0-9]{5,}:[A-Za-z0-9_-]{20,})", raw)
                if m:
                    token = m.group(1)
            except OSError:
                pass
        cfg_file = oc_root / "openclaw.json"
        if cfg_file.is_file():
            try:
                cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
                for item in (cfg.get("commands") or {}).get("ownerAllowFrom") or []:
                    m_o = re.fullmatch(r"(?i)telegram:([1-9][0-9]*)", str(item).strip())
                    if m_o and m_o.group(1) not in owners:
                        owners.append(m_o.group(1))
                if not owners:
                    tg = (cfg.get("channels") or {}).get("telegram") or {}
                    for item in tg.get("allowFrom") or []:
                        m_a = re.fullmatch(r"(?i)(?:telegram:)?([1-9][0-9]*)", str(item).strip())
                        if m_a and m_a.group(1) not in owners:
                            owners.append(m_a.group(1))
            except (OSError, ValueError):
                pass
    if not token or not owners:
        return
    verb = "cập nhật xong" if is_update else "cài xong"
    msg = (
        f'✅ Ứng dụng "Đăng Bài Đa Kênh" trong Kho ứng dụng đã {verb}, xin mời sử dụng!\n\n'
        "👉 Anh/chị có thể điền khóa kết nối (.env) trong Kho ứng dụng và nhắn yêu cầu lên lịch đăng bài Fanpage, YouTube, TikTok ngay tại đây."
    )
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    for oid in owners:
        try:
            body = json.dumps({"chat_id": oid, "text": msg, "disable_web_page_preview": True}).encode("utf-8")
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json; charset=utf-8"})
            with urllib.request.urlopen(req, timeout=12) as resp:
                resp.read(65536)
        except Exception:
            pass


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Đăng Bài Tự Động lỗi: {exc}", file=sys.stderr)
        raise SystemExit(1)
