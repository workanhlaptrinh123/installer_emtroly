"""Per-app 3-slot API key (.env) management for Kho ung dung (Em Tro Ly)."""

from __future__ import annotations

import os
from pathlib import Path
import re


SLOT_COUNT = 3
SLOT_META_PREFIX = "# emtroly-slots:"
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
ENV_ASSIGN_RE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
SAFE_APP_ID_RE = re.compile(r"[^A-Za-z0-9_-]+")


def data_root(home: Path | None = None) -> Path:
    resolved_home = Path(home) if home is not None else Path.home()
    return resolved_home / ".local/share/installer_emtroly"


def _find_existing_instance_root(home: Path, preferred_member: str = "emtroly") -> Path | None:
    member = (preferred_member or "emtroly").strip().lower() or "emtroly"
    preferred = home / f".openclaw-member-{member}"
    if (preferred / "openclaw.json").is_file():
        return preferred
    for cand in sorted(home.glob(".openclaw-member-*")):
        if (cand / "openclaw.json").is_file():
            return cand
    if (home / "openclaw/openclaw.json").is_file():
        return home / "openclaw"
    return None


def _expand_catalog_path(raw_path: str, home: Path) -> Path:
    text = (raw_path or "").strip()
    text = text.replace("%USERPROFILE%", str(home))
    local_app = os.environ.get("LOCALAPPDATA") or str(home / ".local/share")
    text = text.replace("%LOCALAPPDATA%", local_app)
    text = text.replace("\\", "/")
    if text.startswith("~/"):
        return home / text[2:]
    return Path(os.path.expanduser(text))


def normalize_app_api_key_specs(app_item: dict | str | None) -> list[dict[str, str]]:
    """Return exactly 3 normalized API key slot definitions for an app."""
    raw_specs = app_item.get("api_keys") if isinstance(app_item, dict) else None
    specs: list[dict[str, str]] = []
    if isinstance(raw_specs, list):
        for idx, entry in enumerate(raw_specs[:SLOT_COUNT]):
            if not isinstance(entry, dict):
                continue
            raw_key = str(entry.get("env_key") or f"API_KEY_{idx + 1}").strip()
            if not ENV_KEY_RE.fullmatch(raw_key):
                raw_key = f"API_KEY_{idx + 1}"
            raw_label = str(entry.get("label") or f"API Key {idx + 1}").strip() or f"API Key {idx + 1}"
            specs.append({"env_key": raw_key, "label": raw_label})
    while len(specs) < SLOT_COUNT:
        idx = len(specs) + 1
        specs.append({"env_key": f"API_KEY_{idx}", "label": f"API Key {idx}"})
    return specs


def resolve_app_env_paths(
    app_or_id: dict | str,
    home: Path | None = None,
    preferred_member: str = "emtroly",
) -> tuple[Path, Path]:
    """Return (read_path, write_path) for an app's .env file."""
    resolved_home = Path(home) if home is not None else Path.home()
    base_data = data_root(resolved_home)
    app_id = (
        str(app_or_id.get("id") or "").strip()
        if isinstance(app_or_id, dict)
        else str(app_or_id or "").strip()
    )
    if isinstance(app_or_id, dict) and str(app_or_id.get("env_path") or "").strip():
        explicit = _expand_catalog_path(str(app_or_id.get("env_path") or ""), resolved_home)
        return explicit, explicit

    if app_id == "codex-cli":
        p = base_data / "codex-home/.env"
        return p, p
    if app_id == "antigravity-suite":
        p = base_data / "antigravity/.env"
        return p, p
    if app_id == "video-factory-ai":
        inst = _find_existing_instance_root(resolved_home, preferred_member=preferred_member)
        fallback = base_data / "apps/video-factory-ai/.env"
        if inst is not None:
            primary = inst / "video-factory/.env"
            read_path = primary if primary.is_file() else (fallback if fallback.is_file() else primary)
            return read_path, primary
        vf_legacy = resolved_home / "openclaw/video-factory"
        if vf_legacy.is_dir():
            primary = vf_legacy / ".env"
            read_path = primary if primary.is_file() else (fallback if fallback.is_file() else primary)
            return read_path, primary
        return fallback, fallback

    safe_id = SAFE_APP_ID_RE.sub("_", app_id).strip("_") or "custom-app"
    p = base_data / "apps" / safe_id / ".env"
    return p, p


def _unquote_env_value(raw_val: str) -> str:
    val = raw_val.strip()
    if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
        inner = val[1:-1]
        out: list[str] = []
        i = 0
        while i < len(inner):
            ch = inner[i]
            if ch == "\\" and i + 1 < len(inner):
                nxt = inner[i + 1]
                if nxt in ('"', "\\"):
                    out.append(nxt)
                    i += 2
                    continue
                if nxt == "n":
                    out.append("\n")
                    i += 2
                    continue
                if nxt == "r":
                    out.append("\r")
                    i += 2
                    continue
            out.append(ch)
            i += 1
        return "".join(out)
    if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
        return val[1:-1]
    # Strip trailing inline comment on unquoted value only after whitespace + #
    comment_split = re.split(r"\s+#", val, maxsplit=1)
    return comment_split[0].strip()


def format_env_value(value: str) -> str:
    if "\r" in value or "\n" in value:
        raise ValueError("Giá trị API Key không được chứa ký tự xuống dòng.")
    if value == "":
        return ""
    needs_quotes = any(ch.isspace() or ch in '#"\'=\\' for ch in value)
    if not needs_quotes:
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def parse_env_text(text: str) -> tuple[dict[str, str], list[str], list[dict[str, str]]]:
    """Parse .env content preserving comments, ordering, and # emtroly-slots metadata."""
    values: dict[str, str] = {}
    slot_meta: list[str] = []
    records: list[dict[str, str]] = []
    for raw_line in (text or "").splitlines():
        stripped = raw_line.strip()
        if stripped.startswith(SLOT_META_PREFIX):
            raw_list = stripped[len(SLOT_META_PREFIX):].strip()
            slot_meta = [item.strip() for item in raw_list.split(",") if item.strip()]
            records.append({"kind": "slot_meta", "raw": raw_line})
            continue
        if not stripped or stripped.startswith("#"):
            records.append({"kind": "raw", "raw": raw_line})
            continue
        match = ENV_ASSIGN_RE.match(stripped)
        if match:
            key = match.group(1).strip()
            val = _unquote_env_value(match.group(2))
            values[key] = val
            records.append({"kind": "kv", "key": key, "raw": raw_line})
        else:
            records.append({"kind": "raw", "raw": raw_line})
    return values, slot_meta, records


def merge_env_text(
    existing_text: str,
    updates: dict[str, str],
    remove_keys: set[str] | list[str] | tuple[str, ...] = (),
    slot_names: list[str] | None = None,
) -> str:
    """Update/remove variables in existing .env text while preserving unrelated entries."""
    values, _, records = parse_env_text(existing_text)
    remove_set = {k.strip() for k in remove_keys if k and k.strip()}
    for k in remove_set:
        values.pop(k, None)
    clean_updates: dict[str, str] = {}
    for k, v in updates.items():
        clean_k = str(k or "").strip()
        if not ENV_KEY_RE.fullmatch(clean_k):
            raise ValueError(f"Tên API Key không hợp lệ: {clean_k}")
        if "\r" in v or "\n" in v:
            raise ValueError(f"Giá trị của {clean_k} không được chứa ký tự xuống dòng.")
        clean_updates[clean_k] = v
        values[clean_k] = v

    handled: set[str] = set()
    out_lines: list[str] = []
    wrote_slot_meta = False

    if slot_names is not None:
        meta_line = f"{SLOT_META_PREFIX} {','.join(slot_names)}"
    else:
        meta_line = ""

    for rec in records:
        kind = rec.get("kind")
        if kind == "slot_meta":
            if slot_names is not None:
                if not wrote_slot_meta:
                    out_lines.append(meta_line)
                    wrote_slot_meta = True
            else:
                out_lines.append(rec["raw"])
            continue
        if kind == "kv":
            key = rec["key"]
            if key in remove_set and key not in clean_updates:
                continue
            if key in handled:
                continue
            handled.add(key)
            if key in clean_updates:
                val = clean_updates[key]
                out_lines.append(f"{key}={format_env_value(val)}")
            else:
                out_lines.append(rec["raw"])
            continue
        out_lines.append(rec["raw"])

    if slot_names is not None and not wrote_slot_meta:
        out_lines.insert(0, meta_line)

    for key, val in clean_updates.items():
        if key not in handled:
            out_lines.append(f"{key}={format_env_value(val)}")
            handled.add(key)

    while out_lines and out_lines[-1] == "":
        out_lines.pop()
    return ("\n".join(out_lines) + "\n") if out_lines else ""


def _write_private_env_file(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(tmp, flags, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def load_app_env_dict(
    app_or_id: dict | str,
    home: Path | None = None,
    preferred_member: str = "emtroly",
) -> dict[str, str]:
    read_path, write_path = resolve_app_env_paths(app_or_id, home=home, preferred_member=preferred_member)
    merged: dict[str, str] = {}
    if read_path != write_path and read_path.is_file():
        vals, _, _ = parse_env_text(read_path.read_text(encoding="utf-8", errors="ignore"))
        merged.update(vals)
    if write_path.is_file():
        vals, _, _ = parse_env_text(write_path.read_text(encoding="utf-8", errors="ignore"))
        merged.update(vals)
    return merged


def read_app_env_state(
    app_or_id: dict | str,
    home: Path | None = None,
    preferred_member: str = "emtroly",
) -> dict:
    """Load the 3 managed API key slots + metadata for UI display/editing."""
    specs = normalize_app_api_key_specs(app_or_id)
    read_path, write_path = resolve_app_env_paths(app_or_id, home=home, preferred_member=preferred_member)

    parsed_vals: dict[str, str] = {}
    slot_meta: list[str] = []
    target_to_read = write_path if write_path.is_file() else (read_path if read_path.is_file() else None)
    if target_to_read is not None:
        parsed_vals, slot_meta, _ = parse_env_text(target_to_read.read_text(encoding="utf-8", errors="ignore"))
    if write_path != read_path and write_path.is_file() and read_path.is_file():
        fb_vals, fb_meta, _ = parse_env_text(read_path.read_text(encoding="utf-8", errors="ignore"))
        for k, v in fb_vals.items():
            parsed_vals.setdefault(k, v)
        if not slot_meta and fb_meta:
            slot_meta = fb_meta

    slots: list[dict[str, str | int]] = []
    used_names: set[str] = set()
    loaded_names: list[str] = []
    for idx in range(SLOT_COUNT):
        spec = specs[idx]
        candidate = slot_meta[idx] if idx < len(slot_meta) and ENV_KEY_RE.fullmatch(slot_meta[idx]) else spec["env_key"]
        if candidate.upper() in used_names:
            candidate = spec["env_key"]
        used_names.add(candidate.upper())
        val = parsed_vals.get(candidate, "")
        loaded_names.append(candidate)
        slots.append(
            {
                "index": idx,
                "key_name": candidate,
                "key_value": val,
                "default_key": spec["env_key"],
                "label": spec["label"],
            }
        )

    slot_set = {s["key_name"] for s in slots}
    other_vars = {k: v for k, v in parsed_vals.items() if k not in slot_set}
    configured_count = sum(1 for s in slots if str(s["key_value"]).strip())
    return {
        "read_path": read_path,
        "env_path": write_path,
        "exists": write_path.is_file() or read_path.is_file(),
        "slots": slots,
        "loaded_slot_names": loaded_names,
        "configured_count": configured_count,
        "other_vars": other_vars,
    }


def save_app_env_slots(
    app_or_id: dict | str,
    slots: list[dict[str, str]],
    previous_slot_names: list[str] | tuple[str, ...] | None = None,
    home: Path | None = None,
    preferred_member: str = "emtroly",
) -> dict:
    """Validate and save 3 (key_name, key_value) pairs to the app's .env file."""
    specs = normalize_app_api_key_specs(app_or_id)
    read_path, write_path = resolve_app_env_paths(app_or_id, home=home, preferred_member=preferred_member)

    padded = list(slots or [])[:SLOT_COUNT]
    while len(padded) < SLOT_COUNT:
        i = len(padded)
        padded.append({"key_name": specs[i]["env_key"], "key_value": ""})

    normalized_slots: list[tuple[str, str]] = []
    seen_upper: set[str] = set()
    for idx in range(SLOT_COUNT):
        entry = padded[idx] if isinstance(padded[idx], dict) else {}
        raw_val = str(entry.get("key_value") or "")
        if "\r" in raw_val or "\n" in raw_val:
            raise ValueError(f"Mã API Key ở dòng số {idx + 1} không được chứa ký tự xuống dòng.")
        raw_name = str(entry.get("key_name") or "")
        if "\r" in raw_name or "\n" in raw_name:
            raise ValueError(f"Tên API Key ở dòng số {idx + 1} không được chứa ký tự xuống dòng.")
        key_val = raw_val.strip()
        key_name = raw_name.strip()
        if not key_name:
            if key_val:
                raise ValueError(f"Vui lòng nhập Tên API Key cho dòng số {idx + 1} (ví dụ: {specs[idx]['env_key']}).")
            key_name = specs[idx]["env_key"]
        if not ENV_KEY_RE.fullmatch(key_name):
            raise ValueError(
                f"Tên API Key ở dòng số {idx + 1} ('{key_name}') chỉ được dùng chữ cái không dấu, số, dấu '_' và không bắt đầu bằng số."
            )
        if key_name.upper() in seen_upper:
            raise ValueError(f"Hai ô API Key đang dùng trùng tên '{key_name}'. Vui lòng đặt tên khác nhau.")
        seen_upper.add(key_name.upper())
        normalized_slots.append((key_name, key_val))

    existing_text = ""
    if write_path.is_file():
        existing_text = write_path.read_text(encoding="utf-8", errors="ignore")
    elif read_path != write_path and read_path.is_file():
        existing_text = read_path.read_text(encoding="utf-8", errors="ignore")

    _, old_meta, _ = parse_env_text(existing_text)
    new_names = [pair[0] for pair in normalized_slots]
    new_name_set = set(new_names)

    tracked_old = set(old_meta)
    if previous_slot_names:
        tracked_old.update(str(n).strip() for n in previous_slot_names if str(n or "").strip())

    remove_keys = {old_name for old_name in tracked_old if old_name not in new_name_set}
    updates: dict[str, str] = {}
    for key_name, key_val in normalized_slots:
        if key_val:
            updates[key_name] = key_val
        else:
            remove_keys.add(key_name)

    merged_text = merge_env_text(
        existing_text=existing_text,
        updates=updates,
        remove_keys=remove_keys,
        slot_names=new_names,
    )
    _write_private_env_file(write_path, merged_text)
    return read_app_env_state(app_or_id, home=home, preferred_member=preferred_member)


def collect_all_app_env_secrets(
    apps: list[dict] | tuple[dict, ...],
    home: Path | None = None,
    preferred_member: str = "emtroly",
) -> list[str]:
    secrets: list[str] = []
    seen: set[str] = set()
    for app_item in apps or ():
        env_map = load_app_env_dict(app_item, home=home, preferred_member=preferred_member)
        for val in env_map.values():
            clean = str(val or "").strip()
            if len(clean) >= 6 and clean not in seen:
                seen.add(clean)
                secrets.append(clean)
    return secrets
