#!/usr/bin/env python3
"""Install, update, or launch OpenMontageInc Video for EmTroLy."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile


EXCLUDED_TOP_DIRS = {
    ".git",
    ".github",
    ".venv",
    "__pycache__",
    "node_modules",
    "projects",
}
PRESERVED_ROOT_FILES = {
    ".env",
    ".env.local",
    "openmontage-video.runtime.json",
}
GITHUB_REPO_SLUG = "OpenMontageInc/OpenMontage"
GITHUB_RELEASES_URL = f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/releases?per_page=20"
GITHUB_COMMIT_URL_TMPL = f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/commits/{{branch}}"

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def app_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "EmTroLy" / "Apps" / "openmontage-video"
    return Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "openmontage-video"


def module_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _win_fs_path(path: Path) -> str:
    resolved = str(path.resolve())
    if os.name != "nt" or resolved.startswith("\\\\?\\"):
        return resolved
    if resolved.startswith("\\\\"):
        return "\\\\?\\UNC\\" + resolved[2:]
    return "\\\\?\\" + resolved


def read_lock() -> dict:
    path = module_root() / "openmontage-video.lock.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        data.get("product") != "openmontage-video"
        or not data.get("archive_url")
        or not re.fullmatch(r"[a-f0-9]{64}", str(data.get("archive_sha256") or ""))
    ):
        raise RuntimeError(f"Manifest OpenMontageInc Video không hợp lệ: {path}")
    return data


def _http_json(url: str) -> object:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "EmTroLy-OpenMontageVideo/1.0",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def fetch_latest_upstream(lock: dict) -> dict:
    """Resolve the newest release or main-branch commit from OpenMontageInc/OpenMontage."""
    try:
        releases = _http_json(GITHUB_RELEASES_URL)
    except Exception:
        releases = []
    if isinstance(releases, list):
        for rel in releases:
            if not isinstance(rel, dict) or rel.get("draft") or rel.get("prerelease"):
                continue
            tag = str(rel.get("tag_name") or "").strip()
            zipball = str(rel.get("zipball_url") or "").strip()
            if tag and zipball.startswith(f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/zipball/"):
                target_sha = str(rel.get("target_commitish") or "").strip().lower()
                return {
                    **lock,
                    "version": tag.lstrip("vV") or lock.get("version", "0.1.0"),
                    "source_tag": tag,
                    "source_ref": target_sha if re.fullmatch(r"[a-f0-9]{40}", target_sha) else tag,
                    "archive_url": zipball,
                    "archive_sha256": "",
                }

    branch = str(lock.get("source_branch") or "main").strip() or "main"
    commit_data = _http_json(GITHUB_COMMIT_URL_TMPL.format(branch=branch))
    if not isinstance(commit_data, dict):
        raise RuntimeError("Không đọc được thông tin commit mới nhất từ GitHub OpenMontage.")
    sha = str(commit_data.get("sha") or "").strip().lower()
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise RuntimeError("Commit SHA từ GitHub OpenMontage không hợp lệ.")
    return {
        **lock,
        "source_ref": sha,
        "archive_url": f"https://github.com/{GITHUB_REPO_SLUG}/archive/{sha}.zip",
        "archive_sha256": lock["archive_sha256"] if sha == lock.get("source_ref") else "",
    }


def run(command: list[str], cwd: Path | None = None, timeout: int = 1200) -> None:
    print("$ " + " ".join(command), flush=True)
    result = subprocess.run(
        command,
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"Lệnh cài OpenMontageInc Video thất bại ({result.returncode}): {detail[-1500:]}")
    if result.stdout.strip():
        print(result.stdout.strip()[-1200:], flush=True)


def _should_skip_rel_parts(parts: tuple[str, ...]) -> bool:
    if not parts:
        return True
    if parts[0] in EXCLUDED_TOP_DIRS:
        return True
    if len(parts) == 1 and parts[0] in PRESERVED_ROOT_FILES:
        return True
    if any(part in {"__pycache__", "node_modules"} for part in parts):
        return True
    return False


def extract_zip_to_target(archive_path: Path, target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    target_resolved = target.resolve()
    with zipfile.ZipFile(archive_path) as bundle:
        infos = bundle.infolist()
        if not infos:
            raise RuntimeError("Gói nén OpenMontage rỗng.")
        first_parts = PurePosixPath(infos[0].filename).parts
        strip_prefix = first_parts[0] if len(first_parts) >= 1 else ""
        found_marker = False

        for item in infos:
            rel_posix = PurePosixPath(item.filename)
            parts = rel_posix.parts
            if not parts:
                continue
            if strip_prefix and parts[0] == strip_prefix:
                parts = parts[1:]
            if not parts:
                continue
            if any(p in ("..", ".") or ":" in p for p in parts):
                raise RuntimeError("Archive OpenMontage chứa đường dẫn không an toàn.")
            if parts == ("render_demo.py",):
                found_marker = True
            if _should_skip_rel_parts(parts):
                continue

            dest = target_resolved.joinpath(*parts)
            if not dest.resolve().is_relative_to(target_resolved):
                raise RuntimeError("Archive OpenMontage vượt ngoài thư mục đích.")

            if item.is_dir() or item.filename.endswith("/"):
                os.makedirs(_win_fs_path(dest), exist_ok=True)
                continue

            os.makedirs(_win_fs_path(dest.parent), exist_ok=True)
            with bundle.open(item, "r") as src_fp, open(_win_fs_path(dest), "wb") as dst_fp:
                shutil.copyfileobj(src_fp, dst_fp)

        if not found_marker and not (target_resolved / "render_demo.py").is_file():
            raise RuntimeError("Không tìm thấy render_demo.py trong gói nguồn OpenMontage.")


def copy_directory_to_target(source_dir: Path, target: Path) -> None:
    if not (source_dir / "render_demo.py").is_file():
        raise RuntimeError("OPENMONTAGE_SOURCE_DIR phải trỏ tới thư mục gốc hoặc file .zip của OpenMontage.")
    target.mkdir(parents=True, exist_ok=True)
    source_resolved = source_dir.resolve()
    target_resolved = target.resolve()
    for src_root, dir_names, file_names in os.walk(_win_fs_path(source_resolved)):
        clean_root = src_root[4:] if src_root.startswith("\\\\?\\") and not src_root.startswith("\\\\?\\UNC\\") else src_root
        rel_root = Path(clean_root).resolve().relative_to(source_resolved)
        rel_parts = rel_root.parts

        dir_names[:] = [
            d for d in dir_names
            if not _should_skip_rel_parts(rel_parts + (d,))
        ]
        for fname in file_names:
            parts = rel_parts + (fname,)
            if _should_skip_rel_parts(parts):
                continue
            src_file = Path(clean_root) / fname
            dst_file = target_resolved.joinpath(*parts)
            os.makedirs(_win_fs_path(dst_file.parent), exist_ok=True)
            shutil.copy2(_win_fs_path(src_file), _win_fs_path(dst_file))


def stage_source_into_target(lock: dict, target: Path, allow_local_override: bool = True) -> None:
    raw_override = os.environ.get("OPENMONTAGE_SOURCE_DIR", "").strip() if allow_local_override else ""
    if raw_override:
        override_path = Path(raw_override).expanduser().resolve()
        if override_path.is_file() and override_path.suffix.lower() == ".zip":
            print(f"Đang giải nén OpenMontageInc Video từ gói cục bộ {override_path}...", flush=True)
            extract_zip_to_target(override_path, target)
            return
        if override_path.is_dir():
            print(f"Đang sao chép OpenMontageInc Video từ thư mục cục bộ {override_path}...", flush=True)
            copy_directory_to_target(override_path, target)
            return
        raise RuntimeError(f"OPENMONTAGE_SOURCE_DIR không tồn tại: {override_path}")

    with tempfile.TemporaryDirectory(prefix="openmontage-dl-") as temp_dir:
        archive = Path(temp_dir) / "openmontage.zip"
        print(f"Đang tải OpenMontageInc Video ({lock.get('version', '0.1.0')}) từ GitHub...", flush=True)
        request = urllib.request.Request(
            lock["archive_url"],
            headers={"User-Agent": "EmTroLy-OpenMontageVideo/1.0"},
        )
        with urllib.request.urlopen(request, timeout=300) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        expected = str(lock.get("archive_sha256") or "").strip().lower()
        actual = hashlib.sha256(archive.read_bytes()).hexdigest().lower()
        if expected and actual != expected:
            raise RuntimeError(f"Checksum OpenMontageInc Video không khớp: {actual} != {expected}")
        extract_zip_to_target(archive, target)


def find_compatible_python() -> str:
    candidates: list[list[str]] = []
    if os.name == "nt":
        candidates.extend([
            ["py", "-3.12", "-c", "import sys; print(sys.executable)"],
            ["py", "-3", "-c", "import sys; assert sys.version_info >= (3, 10); print(sys.executable)"],
        ])
    candidates.extend([
        ["python3.12", "-c", "import sys; print(sys.executable)"],
        ["python3", "-c", "import sys; assert sys.version_info >= (3, 10); print(sys.executable)"],
    ])
    for command in candidates:
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            continue
        path = result.stdout.strip()
        if result.returncode == 0 and path and Path(path).is_file():
            return path
    if sys.version_info >= (3, 10) and Path(sys.executable).is_file():
        return str(Path(sys.executable))
    raise RuntimeError("OpenMontageInc Video cần Python 3.10 trở lên.")


def venv_python_path(target: Path) -> Path:
    return target / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def install_dependencies(target: Path) -> None:
    if os.environ.get("OPENMONTAGE_SKIP_DEPENDENCIES", "").strip() == "1":
        print("Bỏ qua cài dependency vì OPENMONTAGE_SKIP_DEPENDENCIES=1.", flush=True)
        return

    py_bin = venv_python_path(target)
    if not py_bin.is_file():
        base_python = find_compatible_python()
        run([base_python, "-m", "venv", str(target / ".venv")], cwd=target, timeout=180)
        if not py_bin.is_file():
            raise RuntimeError(f"Không tạo được môi trường Python tại {py_bin}")

    run([str(py_bin), "-m", "pip", "install", "--upgrade", "pip>=26.2.2"], cwd=target, timeout=300)
    requirements = target / "requirements.txt"
    if requirements.is_file():
        run([str(py_bin), "-m", "pip", "install", "-r", str(requirements)], cwd=target, timeout=900)

    try:
        run([str(py_bin), "-m", "pip", "install", "piper-tts"], cwd=target, timeout=600)
    except Exception as exc:
        print(f"[Tùy chọn] Bỏ qua piper-tts offline ({exc}); có thể dùng TTS khác.", flush=True)

    composer_dir = target / "remotion-composer"
    remotion_cli = composer_dir / "node_modules" / "@remotion" / "cli"
    if composer_dir.is_dir() and not remotion_cli.exists():
        npm_cmd = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
        if not npm_cmd:
            raise RuntimeError("Cần cài Node.js (npm) để kết xuất video Remotion trong OpenMontageInc Video.")
        run([npm_cmd, "install", "--no-audit", "--no-fund"], cwd=composer_dir, timeout=900)


def sync_openclaw_skill() -> None:
    skill_src = module_root() / "skills" / "openmontage-video" / "SKILL.md"
    if not skill_src.is_file():
        return
    candidates: list[Path] = []
    configured = os.environ.get("OPENCLAW_CONFIG_PATH", "").strip()
    if configured:
        cfg = Path(configured).expanduser()
        if cfg.is_file():
            candidates.append(cfg.parent)
    else:
        raw_home = os.environ.get("USERPROFILE" if os.name == "nt" else "HOME", "").strip()
        home = Path(raw_home) if raw_home else Path.home()
        for root in [home / "openclaw", home / ".openclaw", *sorted(home.glob(".openclaw-member-*"))]:
            if (root / "openclaw.json").is_file() or (root / "workspace").is_dir():
                candidates.append(root)

    seen: set[Path] = set()
    for inst_root in candidates:
        resolved = inst_root.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        dest = resolved / "workspace" / "skills" / "openmontage-video" / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(skill_src, dest)
        print(f"Đã đồng bộ skill openmontage-video vào {dest}", flush=True)


def open_backlot(target: Path, port: int = 4750) -> None:
    py_bin = venv_python_path(target)
    runner = str(py_bin) if py_bin.is_file() else sys.executable
    env = os.environ.copy()
    env["BACKLOT_PORT"] = str(port)
    try:
        subprocess.run(
            [runner, "-m", "backlot", "open"],
            cwd=str(target),
            env=env,
            stdin=subprocess.DEVNULL,
            timeout=25,
            check=False,
        )
    except Exception as exc:
        print(f"Không thể mở tự động Backlot ({exc}). Có thể mở thủ công tại http://127.0.0.1:{port}/", flush=True)


def is_already_installed(target: Path) -> bool:
    if not (target / "render_demo.py").is_file():
        return False
    if os.environ.get("OPENMONTAGE_SKIP_DEPENDENCIES", "").strip() == "1":
        return True
    return venv_python_path(target).is_file()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", default=True)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--open-only", action="store_true", help="Mở nhanh Backlot nếu ứng dụng đã cài")
    parser.add_argument("--update", action="store_true", help="Cập nhật bản mới nhất từ GitHub OpenMontageInc/OpenMontage")
    parser.add_argument("--reinstall", action="store_true", help="Cài đặt lại toàn bộ mã nguồn và gói phụ thuộc")
    args = parser.parse_args()

    lock = read_lock()
    target = app_root()
    port = int(lock.get("backlot_port") or 4750)

    if args.open_only and is_already_installed(target):
        open_backlot(target, port=port)
        return 0

    if not args.update and not args.reinstall and is_already_installed(target):
        sync_openclaw_skill()
        if args.open and not args.no_open:
            open_backlot(target, port=port)
        return 0

    if args.update:
        latest = fetch_latest_upstream(lock)
        runtime_meta_path = target / "openmontage-video.runtime.json"
        current_ref = ""
        if runtime_meta_path.is_file():
            try:
                current_ref = str(json.loads(runtime_meta_path.read_text(encoding="utf-8")).get("source_ref") or "")
            except (OSError, ValueError):
                current_ref = ""
        if current_ref and latest.get("source_ref") == current_ref and is_already_installed(target):
            print(f"OpenMontageInc Video đang ở bản mới nhất ({current_ref[:10]}).", flush=True)
            if args.open and not args.no_open:
                open_backlot(target, port=port)
            return 0
        lock = latest
        print(f"Đang cập nhật OpenMontageInc Video từ {lock['source_repo']} ({lock.get('source_ref', '')[:10]})...", flush=True)

    stage_source_into_target(lock, target, allow_local_override=not args.update)
    install_dependencies(target)
    sync_openclaw_skill()

    (target / "openmontage-video.runtime.json").write_text(
        json.dumps(
            {
                "product": "openmontage-video",
                "version": lock.get("version", "0.1.0"),
                "source_ref": lock.get("source_ref", ""),
                "source_branch": lock.get("source_branch", "main"),
                "source_repo": lock.get("source_repo", f"https://github.com/{GITHUB_REPO_SLUG}"),
                "backlot_url": f"http://127.0.0.1:{port}/",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"OpenMontageInc Video đã cài đặt hoàn tất tại {target}", flush=True)
    if args.open and not args.no_open:
        open_backlot(target, port=port)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"OpenMontageInc Video lỗi: {exc}", file=sys.stderr)
        raise SystemExit(1)
