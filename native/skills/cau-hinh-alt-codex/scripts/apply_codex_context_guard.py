#!/usr/bin/env python3
"""Inspect and apply Codex context-window overflow guards across Windows, macOS, Linux, isolated profiles, and SSH servers."""

from __future__ import annotations

import argparse
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - fallback for Python 3.8-3.10 on older servers
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]


PRESETS: Dict[str, Dict[str, int]] = {
    "universal": {
        "model_context_window": 272000,
        "model_auto_compact_token_limit": 180000,
        "tool_output_token_limit": 10000,
        "project_doc_max_bytes": 65536,
    },
    "high-500k": {
        "model_context_window": 400000,
        "model_auto_compact_token_limit": 240000,
        "tool_output_token_limit": 12000,
        "project_doc_max_bytes": 65536,
    },
}

MANAGED_KEYS: Tuple[str, ...] = (
    "model_context_window",
    "model_auto_compact_token_limit",
    "tool_output_token_limit",
    "project_doc_max_bytes",
)

INT_ASSIGNMENT_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<key>[A-Za-z0-9_-]+)[ \t]*=[ \t]*(?P<val>[+-]?[0-9_]+)(?P<suffix>[ \t]*(?:#.*)?)$"
)
STR_ASSIGNMENT_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<key>[A-Za-z0-9_-]+)[ \t]*=[ \t]*(?:\"(?P<dq>(?:[^\"\\]|\\.)*)\"|'(?P<sq>[^']*)')(?P<suffix>[ \t]*(?:#.*)?)$"
)
SECTION_HEADER_RE = re.compile(r"^[ \t]*\[")


def default_codex_home() -> Path:
    env_home = os.environ.get("CODEX_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".codex"


def discover_user_configs() -> List[Path]:
    """Discover existing .codex/config.toml paths across OS user directories and isolated ALT Codex profiles."""
    candidates: List[Path] = []
    seen = set()

    def add_codex_dir(codex_dir: Path, require_existing_dir: bool = True) -> None:
        try:
            if require_existing_dir and not codex_dir.is_dir():
                return
            cfg = codex_dir / "config.toml"
            key = os.path.normcase(str(cfg.resolve(strict=False)))
            if key not in seen:
                seen.add(key)
                candidates.append(cfg)
        except OSError:
            return

    def add_isolated_profiles_under(state_parent: Path) -> None:
        try:
            if not state_parent.is_dir():
                return
            for prod_dir in sorted(state_parent.iterdir()):
                profiles_dir = prod_dir / "codex-profiles"
                if profiles_dir.is_dir():
                    for prof in sorted(profiles_dir.iterdir()):
                        add_codex_dir(prof / ".codex")
        except OSError:
            return

    add_codex_dir(default_codex_home(), require_existing_dir=False)

    alt_root = os.environ.get("ALT_CODEX_PROFILE_ROOT", "").strip()
    if alt_root:
        try:
            alt_root_path = Path(alt_root).expanduser()
            if alt_root_path.is_dir():
                for prof in sorted(alt_root_path.iterdir()):
                    add_codex_dir(prof / ".codex")
        except OSError:
            pass

    xdg_state = os.environ.get("XDG_STATE_HOME", "").strip()
    if xdg_state:
        add_isolated_profiles_under(Path(xdg_state).expanduser())

    local_appdata = os.environ.get("LOCALAPPDATA", "").strip()
    if local_appdata:
        la_path = Path(local_appdata).expanduser()
        add_codex_dir(la_path / "EmTroLy" / "Codex")
        add_isolated_profiles_under(la_path)

    sys_name = platform.system().lower()
    if sys_name == "linux":
        add_codex_dir(Path("/root/.codex"))
        add_codex_dir(Path("/root/.local/share/installer_emtroly/codex-home"))
        add_isolated_profiles_under(Path("/root/.local/state"))
        home_root = Path("/home")
        if home_root.is_dir():
            for child in sorted(home_root.iterdir()):
                add_codex_dir(child / ".codex")
                add_codex_dir(child / ".local/share/installer_emtroly/codex-home")
                add_isolated_profiles_under(child / ".local/state")
    elif sys_name == "darwin":
        add_codex_dir(Path("/var/root/.codex"))
        add_codex_dir(Path("/var/root/.local/share/installer_emtroly/codex-home"))
        add_isolated_profiles_under(Path("/var/root/.local/state"))
        users_root = Path("/Users")
        if users_root.is_dir():
            for child in sorted(users_root.iterdir()):
                if child.name.lower() != "shared":
                    add_codex_dir(child / ".codex")
                    add_codex_dir(child / ".local/share/installer_emtroly/codex-home")
                    add_isolated_profiles_under(child / ".local/state")
    elif sys_name == "windows":
        users_root = Path(os.environ.get("SystemDrive", "C:") + "\\Users")
        if users_root.is_dir():
            skip = {"public", "default", "default user", "all users"}
            for child in sorted(users_root.iterdir()):
                if child.name.lower() not in skip:
                    add_codex_dir(child / ".codex")
                    add_codex_dir(child / "AppData" / "Local" / "EmTroLy" / "Codex")
                    add_isolated_profiles_under(child / "AppData" / "Local")

    return candidates


def validate_limits(desired: Dict[str, int]) -> None:
    ctx = desired["model_context_window"]
    compact = desired["model_auto_compact_token_limit"]
    tool_limit = desired["tool_output_token_limit"]
    doc_bytes = desired["project_doc_max_bytes"]

    if ctx < 32000:
        raise ValueError(f"model_context_window quá nhỏ ({ctx} < 32000)")
    if compact < 16000:
        raise ValueError(f"model_auto_compact_token_limit quá nhỏ ({compact} < 16000)")
    max_safe_compact = int(ctx * 0.85)
    if compact > max_safe_compact:
        raise ValueError(
            f"model_auto_compact_token_limit ({compact}) phải <= 85% model_context_window ({max_safe_compact}) "
            "để chừa vùng đệm cho ảnh độ phân giải gốc và nhiều tool chạy song song"
        )
    if not (1000 <= tool_limit <= 50000):
        raise ValueError(f"tool_output_token_limit ({tool_limit}) phải nằm trong khoảng 1000..50000")
    if tool_limit > compact // 3:
        raise ValueError(
            f"tool_output_token_limit ({tool_limit}) quá lớn so với ngưỡng nén ({compact})"
        )
    if not (4096 <= doc_bytes <= 524288):
        raise ValueError(f"project_doc_max_bytes ({doc_bytes}) phải nằm trong khoảng 4096..524288")


def parse_header_snapshot(raw: str) -> Dict[str, Any]:
    """Extract safe non-secret metadata from top-level TOML without exposing credentials."""
    if tomllib is not None:
        parsed = tomllib.loads(raw)
        snap: Dict[str, Any] = {
            "model": parsed.get("model"),
            "model_provider": parsed.get("model_provider"),
            "current": {k: parsed.get(k) for k in MANAGED_KEYS},
            "profiles_with_overrides": [],
        }
        profiles = parsed.get("profiles")
        if isinstance(profiles, dict):
            for prof_name, prof_cfg in profiles.items():
                if isinstance(prof_cfg, dict) and any(k in prof_cfg for k in MANAGED_KEYS):
                    snap["profiles_with_overrides"].append(str(prof_name))
        return snap

    lines = raw.splitlines()
    first_section = next((i for i, line in enumerate(lines) if SECTION_HEADER_RE.match(line)), len(lines))
    current: Dict[str, Any] = {k: None for k in MANAGED_KEYS}
    model: Optional[str] = None
    provider: Optional[str] = None
    for idx in range(first_section):
        line = lines[idx].strip()
        m_int = INT_ASSIGNMENT_RE.fullmatch(line)
        if m_int and m_int.group("key") in current:
            current[m_int.group("key")] = int(m_int.group("val").replace("_", ""))
            continue
        m_str = STR_ASSIGNMENT_RE.fullmatch(line)
        if m_str:
            val = m_str.group("dq") if m_str.group("dq") is not None else m_str.group("sq")
            if m_str.group("key") == "model":
                model = val
            elif m_str.group("key") == "model_provider":
                provider = val
    return {
        "model": model,
        "model_provider": provider,
        "current": current,
        "profiles_with_overrides": [],
    }


def read_catalog_window(codex_dir: Path, model_slug: Optional[str]) -> Optional[int]:
    if not model_slug:
        return None
    cache_file = codex_dir / "models_cache.json"
    if not cache_file.is_file():
        return None
    try:
        payload = json.loads(cache_file.read_text(encoding="utf-8"))
        models = payload.get("models", payload) if isinstance(payload, dict) else payload
        if not isinstance(models, list):
            return None
        target = model_slug.strip().lower()
        for entry in models:
            if isinstance(entry, dict) and str(entry.get("slug", "")).strip().lower() == target:
                cw = entry.get("context_window")
                return int(cw) if isinstance(cw, int) else None
    except (OSError, ValueError, TypeError):
        return None
    return None


def build_updated_toml(original: str, desired: Dict[str, int]) -> str:
    clean_original = original.lstrip("\ufeff")
    parsed_before: Optional[Dict[str, Any]] = None
    if tomllib is not None:
        parsed_before = tomllib.loads(clean_original)

    newline = "\r\n" if "\r\n" in clean_original else ("\r\n" if os.name == "nt" and not clean_original else "\n")
    lines = clean_original.splitlines(keepends=True)
    section_idx = next((i for i, line in enumerate(lines) if SECTION_HEADER_RE.match(line)), len(lines))

    found = set()
    for idx in range(section_idx):
        body = lines[idx].rstrip("\r\n")
        match = INT_ASSIGNMENT_RE.fullmatch(body)
        if not match:
            any_assign = re.match(r"^[ \t]*([A-Za-z0-9_-]+)[ \t]*=", body)
            if any_assign and any_assign.group(1) in desired:
                raise ValueError(f"Khóa {any_assign.group(1)} hiện có không phải kiểu số nguyên đơn dòng")
            continue
        key = match.group("key")
        if key not in desired:
            continue
        if key in found:
            raise ValueError(f"Phát hiện khóa trùng lặp ở đầu file TOML: {key}")
        found.add(key)
        ending = lines[idx][len(body):] or newline
        lines[idx] = f'{match.group("indent")}{key} = {desired[key]}{match.group("suffix")}{ending}'

    missing = [k for k in MANAGED_KEYS if k in desired and k not in found]
    if parsed_before is not None:
        for key in missing:
            if key in parsed_before:
                raise ValueError(f"Không thể sửa an toàn khóa TOML hiện có ở dạng phức tạp: {key}")

    if missing:
        insertion_lines = [f"{key} = {desired[key]}{newline}" for key in missing]
        insert_pos = section_idx
        while insert_pos > 0 and lines[insert_pos - 1].strip() == "":
            insert_pos -= 1
        if insert_pos > 0 and not lines[insert_pos - 1].endswith(("\n", "\r")):
            lines[insert_pos - 1] += newline
        block = "".join(insertion_lines)
        if insert_pos < len(lines) and lines[insert_pos].strip() != "":
            block += newline
        lines.insert(insert_pos, block)

    updated = "".join(lines)
    if updated and not updated.endswith(("\n", "\r")):
        updated += newline

    if tomllib is not None and parsed_before is not None:
        parsed_after = tomllib.loads(updated)
        expected = dict(parsed_before)
        expected.update(desired)
        if parsed_after != expected:
            raise ValueError("Kiểm tra toàn vẹn TOML thất bại: phát hiện sai lệch cấu trúc ngoài các khóa cho phép")

    return updated


def process_single_config(
    config_path: Path,
    desired: Dict[str, int],
    preset_name: str,
    apply_changes: bool,
    follow_symlinks: bool,
) -> Dict[str, Any]:
    target = config_path.expanduser()
    if target.is_symlink():
        if not follow_symlinks:
            raise ValueError(
                f"{target} là symlink; dùng --follow-symlinks hoặc trỏ trực tiếp vào file đích thực"
            )
        target = target.resolve()

    exists = target.exists()
    if exists and not target.is_file():
        raise ValueError(f"Đường dẫn cấu hình không phải là file: {target}")

    original = target.read_text(encoding="utf-8") if exists else ""
    snapshot = parse_header_snapshot(original.lstrip("\ufeff")) if exists else {
        "model": None,
        "model_provider": None,
        "current": {k: None for k in MANAGED_KEYS},
        "profiles_with_overrides": [],
    }
    updated = build_updated_toml(original, desired)
    changed = updated != original

    catalog_window = read_catalog_window(target.parent, snapshot.get("model"))
    warnings: List[str] = []
    if catalog_window is not None and desired["model_context_window"] > catalog_window:
        warnings.append(
            f"Model '{snapshot.get('model')}' trong models_cache.json có context_window={catalog_window} "
            f"< model_context_window={desired['model_context_window']}. Nên dùng --preset universal (272000/180000)."
        )
    if snapshot.get("profiles_with_overrides"):
        profs = ", ".join(snapshot["profiles_with_overrides"])
        warnings.append(
            f"Phát hiện profile [{profs}] có ghi đè ngưỡng context riêng; kiểm tra nếu chạy Codex kèm --profile."
        )

    backup_path: Optional[str] = None
    if apply_changes and changed:
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if exists:
            ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            b_path = target.with_name(f"{target.name}.bak-{ts}")
            fd_bak = os.open(b_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd_bak, "w", encoding="utf-8", newline="") as f_bak:
                f_bak.write(original)
            backup_path = str(b_path)

        fd_tmp, tmp_name = tempfile.mkstemp(prefix=".codex-ctx-guard-", dir=str(target.parent))
        try:
            if os.name == "posix":
                mode = stat.S_IMODE(target.stat().st_mode) if exists else 0o600
                os.chmod(tmp_name, mode)
            with os.fdopen(fd_tmp, "w", encoding="utf-8", newline="") as f_tmp:
                f_tmp.write(updated)
                f_tmp.flush()
                os.fsync(f_tmp.fileno())
            os.replace(tmp_name, target)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    return {
        "host": "local",
        "os": f"{platform.system()} ({platform.release()})",
        "python": platform.python_version(),
        "toml_validator": "tomllib" if tomllib is not None else "regex-fallback",
        "config_path": str(target),
        "existed": exists,
        "mode": "apply" if apply_changes else "dry-run",
        "preset": preset_name,
        "changed": changed,
        "applied": bool(apply_changes and changed),
        "backup_path": backup_path,
        "model": snapshot.get("model"),
        "model_provider": snapshot.get("model_provider"),
        "catalog_context_window": catalog_window,
        "before": snapshot.get("current"),
        "after": desired,
        "warnings": warnings,
    }


def build_remote_args(args: argparse.Namespace) -> List[str]:
    forwarded: List[str] = ["--preset", args.preset, "--json"]
    if args.apply:
        forwarded.append("--apply")
    else:
        forwarded.append("--dry-run")
    if args.config is not None:
        forwarded.extend(["--config", str(args.config)])
    if args.all_users:
        forwarded.append("--all-users")
    if args.follow_symlinks:
        forwarded.append("--follow-symlinks")
    if args.context_window is not None:
        forwarded.extend(["--context-window", str(args.context_window)])
    if args.auto_compact_limit is not None:
        forwarded.extend(["--auto-compact-limit", str(args.auto_compact_limit)])
    if args.tool_output_limit is not None:
        forwarded.extend(["--tool-output-limit", str(args.tool_output_limit)])
    if args.project_doc_max_bytes is not None:
        forwarded.extend(["--project-doc-max-bytes", str(args.project_doc_max_bytes)])
    return forwarded


def run_over_ssh(target_host: str, args: argparse.Namespace) -> List[Dict[str, Any]]:
    script_source = Path(__file__).resolve().read_text(encoding="utf-8")
    remote_args = build_remote_args(args)

    ssh_cmd: List[str] = ["ssh", "-T"]
    if args.ssh_port:
        ssh_cmd.extend(["-p", str(args.ssh_port)])
    for opt in args.ssh_option or []:
        ssh_cmd.extend(["-o", opt])
    ssh_cmd.append(target_host)

    if args.remote_os == "windows":
        ps_args = " ".join(f"'{a}'" for a in remote_args)
        ssh_cmd.append(f"powershell -NoProfile -Command \"$input | python - {ps_args}\"")
    else:
        quoted = " ".join(shlex.quote(a) for a in remote_args)
        remote_sh = (
            "if command -v python3 >/dev/null 2>&1; then exec python3 - "
            + quoted
            + "; elif command -v python >/dev/null 2>&1; then exec python - "
            + quoted
            + "; else echo 'Missing python3/python on remote host' >&2; exit 127; fi"
        )
        ssh_cmd.append(remote_sh)

    proc = subprocess.run(
        ssh_cmd,
        input=script_source,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=args.ssh_timeout,
    )
    if proc.returncode != 0:
        err_msg = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"SSH {target_host} thất bại (exit {proc.returncode}): {err_msg}")

    stdout = proc.stdout.strip()
    payload = json.loads(stdout)
    results = payload.get("results", []) if isinstance(payload, dict) else []
    for item in results:
        if isinstance(item, dict):
            item["host"] = target_host
    return results


def print_human_report(results: List[Dict[str, Any]]) -> None:
    for item in results:
        status_tag = (
            "ĐÃ CẬP NHẬT"
            if item.get("applied")
            else ("CẦN CẬP NHẬT (DRY-RUN)" if item.get("changed") else "ĐÃ CHUẨN (KHÔNG ĐỔI)")
        )
        print(f"[{status_tag}] Host: {item.get('host')} | OS: {item.get('os')}")
        print(f"  Config : {item.get('config_path')}")
        if item.get("model") or item.get("model_provider"):
            cw_note = (
                f" (catalog window: {item['catalog_context_window']})"
                if item.get("catalog_context_window")
                else ""
            )
            print(f"  Model  : {item.get('model') or '(mặc định)'}{cw_note} | Provider: {item.get('model_provider') or '(mặc định)'}")
        before = item.get("before") or {}
        after = item.get("after") or {}
        for key in MANAGED_KEYS:
            b_val = before.get(key)
            a_val = after.get(key)
            marker = " -> " if b_val != a_val else " == "
            print(f"  {key}: {b_val}{marker}{a_val}")
        if item.get("backup_path"):
            print(f"  Backup : {item['backup_path']}")
        for warn in item.get("warnings") or []:
            print(f"  [CẢNH BÁO] {warn}")
        print()

    print(
        "Bước tiếp theo: Trong Antigravity IDE / VS Code nhấn Ctrl+Shift+P (macOS: Cmd+Shift+P) "
        "-> 'Developer: Reload Window' (hoặc khởi động lại Codex Desktop/CLI) để nạp cấu hình mới."
    )


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Kiểm tra và áp dụng cấu hình chống tràn context window cho Codex trên Client, Isolated Profile & Server."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ kiểm tra và xem trước thay đổi, không ghi file (mặc định nếu không truyền --apply)",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Sao lưu config.toml và ghi nguyên tử các ngưỡng chống tràn context",
    )

    parser.add_argument(
        "--preset",
        choices=sorted(PRESETS.keys()),
        default="universal",
        help="Bộ ngưỡng chuẩn: 'universal' (272k/180k - an toàn cho mọi model Sol/Terra/Astra) hoặc 'high-500k' (400k/240k - chỉ cho model >=500k)",
    )
    parser.add_argument("--config", type=Path, help="Đường dẫn tới config.toml cụ thể (mặc định: $CODEX_HOME/config.toml hoặc ~/.codex/config.toml)")
    parser.add_argument("--all-users", action="store_true", help="Quét và áp dụng cho mọi user (.codex) và mọi isolated profile (codex-profiles/*/.codex) trên máy")
    parser.add_argument("--follow-symlinks", action="store_true", help="Cho phép cập nhật file đích thực nếu config.toml là symlink")

    parser.add_argument("--context-window", type=int, help="Ghi đè model_context_window")
    parser.add_argument("--auto-compact-limit", type=int, help="Ghi đè model_auto_compact_token_limit")
    parser.add_argument("--tool-output-limit", type=int, help="Ghi đè tool_output_token_limit")
    parser.add_argument("--project-doc-max-bytes", type=int, help="Ghi đè project_doc_max_bytes")

    parser.add_argument("--ssh", action="append", metavar="USER@HOST", help="Thực thi trực tiếp trên máy chủ từ xa qua OpenSSH (có thể lặp lại nhiều lần)")
    parser.add_argument("--ssh-port", type=int, help="Cổng SSH tùy chỉnh (mặc định theo ~/.ssh/config hoặc 22)")
    parser.add_argument("--ssh-option", action="append", metavar="KEY=VAL", help="Tùy chọn -o truyền thêm cho ssh")
    parser.add_argument("--ssh-timeout", type=int, default=45, help="Thời gian chờ tối đa mỗi host SSH (giây)")
    parser.add_argument("--remote-os", choices=("posix", "windows"), default="posix", help="Hệ điều hành của máy chủ SSH đích (mặc định: posix cho Linux/macOS)")
    parser.add_argument("--include-local", action="store_true", help="Khi dùng --ssh, áp dụng đồng thời cho cả máy khách hiện tại lẫn danh sách máy chủ SSH")
    parser.add_argument("--json", action="store_true", help="Xuất kết quả dạng JSON sạch (không chứa secret)")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    args = parse_args(argv)
    desired = dict(PRESETS[args.preset])
    if args.context_window is not None:
        desired["model_context_window"] = args.context_window
    if args.auto_compact_limit is not None:
        desired["model_auto_compact_token_limit"] = args.auto_compact_limit
    if args.tool_output_limit is not None:
        desired["tool_output_token_limit"] = args.tool_output_limit
    if args.project_doc_max_bytes is not None:
        desired["project_doc_max_bytes"] = args.project_doc_max_bytes

    try:
        validate_limits(desired)
    except ValueError as err:
        if args.json:
            print(json.dumps({"ok": False, "error": str(err)}, ensure_ascii=False))
        else:
            print(f"Lỗi tham số cấu hình: {err}", file=sys.stderr)
        return 2

    results: List[Dict[str, Any]] = []
    errors: List[str] = []

    run_local = not args.ssh or args.include_local
    if run_local:
        if args.config is not None:
            targets = [args.config]
        elif args.all_users:
            targets = discover_user_configs()
        else:
            targets = [default_codex_home() / "config.toml"]

        for cfg in targets:
            try:
                results.append(
                    process_single_config(
                        config_path=cfg,
                        desired=desired,
                        preset_name=args.preset,
                        apply_changes=bool(args.apply),
                        follow_symlinks=bool(args.follow_symlinks),
                    )
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"local ({cfg}): {exc}")

    for host in args.ssh or []:
        try:
            results.extend(run_over_ssh(host, args))
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))

    if args.json:
        print(
            json.dumps(
                {
                    "ok": len(errors) == 0,
                    "results": results,
                    "errors": errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        if results:
            print_human_report(results)
        for err in errors:
            print(f"[LỖI] {err}", file=sys.stderr)

    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
