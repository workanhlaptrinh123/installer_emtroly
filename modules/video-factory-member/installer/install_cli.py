# -*- coding: utf-8 -*-
"""Headless installer bridge used by the EmTroLy application store."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from codex_healer import redact_secrets
from install_engine import STEPS, InstallOptions, run_install
from openclaw_detect import detect_openclaw


def _read_config(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("Installer configuration must be a JSON object")
    return data


def _list_value(data: dict, key: str) -> list[str]:
    value = data.get(key) or []
    if isinstance(value, str):
        value = value.replace(";", ",").split(",")
    return [str(item).strip() for item in value if str(item).strip()]


def _append_log_line(log_file: Path | None, line: str) -> None:
    if not log_file:
        return
    try:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(line.rstrip("\r\n") + "\n")
    except OSError:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Install Video Factory from the EmTroLy app store")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-file", default="")
    args = parser.parse_args()

    ext_log_file = Path(args.log_file) if str(args.log_file or "").strip() else None

    if args.state_dir:
        sd_arg = Path(args.state_dir)
        os.environ["OPENCLAW_STATE_DIR"] = str(sd_arg)
        if (sd_arg / "openclaw.json").is_file():
            os.environ.setdefault("OPENCLAW_CONFIG_PATH", str(sd_arg / "openclaw.json"))

    config = _read_config(args.config)
    env = detect_openclaw()

    selected = {
        "video": bool(config.get("install_video_core", True)),
        "google": bool(config.get("install_google")),
        "facebook": bool(config.get("install_facebook")),
        "youtube": bool(config.get("install_youtube")),
    }
    if not any(selected.values()):
        raise ValueError("Vui lòng chọn ít nhất một module để cài đặt.")

    # The app-store field is optional. Reuse the key already detected from the
    # existing OpenClaw installation when the user leaves it blank.
    api_key = str(config.get("api_key") or "").strip() or str(env.existing_api_key or "").strip()
    secrets = [
        str(config.get("bot_token") or ""),
        api_key,
        str(config.get("pixabay_key") or ""),
        str(config.get("fb_page_token") or ""),
        str(config.get("yt_client_secret") or ""),
    ]
    if isinstance(config.get("api_keys"), list):
        for item in config["api_keys"]:
            if isinstance(item, dict) and item.get("value"):
                secrets.append(str(item["value"]))

    last_step_error = {"value": ""}

    def on_step(index: int, state: str, message: str) -> None:
        clean_msg = redact_secrets(str(message or ""), secrets)
        step_title = STEPS[index] if 0 <= index < len(STEPS) else f"Bước {index + 1}"
        if state == "error" and clean_msg:
            last_step_error["value"] = f"Bước {index + 1}/{len(STEPS)} ({step_title}): {clean_msg}"
        _append_log_line(ext_log_file, f"[{time.strftime('%H:%M:%S')}] [Bước {index + 1}/{len(STEPS)} · {state}] {step_title} — {clean_msg}")
        print(json.dumps({"type": "step", "index": index, "state": state, "message": clean_msg}, ensure_ascii=False), flush=True)

    def on_log(message: str) -> None:
        clean_msg = redact_secrets(str(message or ""), secrets)
        _append_log_line(ext_log_file, f"[{time.strftime('%H:%M:%S')}] {clean_msg}")
        print(json.dumps({"type": "log", "message": clean_msg[-1200:]}, ensure_ascii=False), flush=True)

    options = InstallOptions(
        env=env,
        mode=str(config.get("mode") or "existing_bot"),
        bot_token=str(config.get("bot_token") or ""),
        owner_ids=_list_value(config, "owner_ids"),
        group_ids=_list_value(config, "group_ids"),
        api_key=api_key,
        pixabay_key=str(config.get("pixabay_key") or ""),
        enable_codex_heal=bool(config.get("enable_codex_heal", True)),
        brand_logo_enabled=bool(config.get("brand_logo_enabled")),
        brand_logo_path=str(config.get("brand_logo_path") or ""),
        preserve_existing_brand=("brand_logo_enabled" not in config),
        install_video_core=selected["video"],
        install_google=selected["google"],
        install_facebook=selected["facebook"],
        install_youtube=selected["youtube"],
        google_sheet_url=str(config.get("google_sheet_url") or ""),
        google_cred_json=str(config.get("google_cred_json") or ""),
        google_drive_url=str(config.get("google_drive_url") or ""),
        fb_page_id=str(config.get("fb_page_id") or ""),
        fb_page_token=str(config.get("fb_page_token") or ""),
        fb_enabled=selected["facebook"],
        yt_channel_url=str(config.get("yt_channel_url") or ""),
        yt_client_id=str(config.get("yt_client_id") or ""),
        yt_client_secret=str(config.get("yt_client_secret") or ""),
        yt_enabled=selected["youtube"],
        update_only=bool(config.get("update_only")),
        api_keys=config.get("api_keys") if isinstance(config.get("api_keys"), list) else None,
    )
    ok = run_install(options, on_step, on_log)
    err_out = "" if ok else (options.last_error or last_step_error["value"])
    vf_log = Path(options.env.state_dir) / "video-factory" / "logs" / "install-latest.log" if options.env.state_dir else None
    resolved_log = str(ext_log_file) if (ext_log_file and ext_log_file.is_file()) else (str(vf_log) if (vf_log and vf_log.is_file()) else "")
    res_payload = {
        "type": "result",
        "ok": bool(ok),
        "standalone": not bool(options.env.found),
        "state_dir": str(options.env.state_dir or ""),
    }
    if err_out:
        res_payload["error"] = err_out
    if resolved_log:
        res_payload["log_path"] = resolved_log
    print(json.dumps(res_payload, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        clean_exc = redact_secrets(str(exc))
        print(json.dumps({"type": "result", "ok": False, "error": clean_exc}, ensure_ascii=False), flush=True)
        raise SystemExit(1)
