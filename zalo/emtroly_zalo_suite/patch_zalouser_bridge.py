#!/usr/bin/env python3
"""Content-anchored, idempotent runtime bridge patcher for `@openclaw/zalouser`.

Bridges `@openclaw/zalouser`'s internal `zca-js` session runtime (`withZaloApi`, `selfListen`,
inbound voice/archive/takeover interceptor, and outbound delivery guard) to `globalThis.__EMTROLY_ZALOUSER_BRIDGE__`
so `emtroly-zalo-suite` and future Zalo skill addons work seamlessly without re-logging in.

Compatible with both unpatched `@openclaw/zalouser` and `openclaw-zalo-reply-mention` / `typing-fix` patches.
Validates every modified `.mjs` bundle via `node --check` before atomic replacement and stores clean rollback backups.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any

BRIDGE_MARKER = "/* emtroly-zalo-suite-bridge v1 */"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def locate_setup_dir(zalo_pkg_dir: Path) -> Path:
    for rel in ("dist/.setup", "dist"):
        cand = zalo_pkg_dir / rel
        if cand.is_dir() and list(cand.glob("*.mjs")):
            return cand
    raise FileNotFoundError(f"Không tìm thấy thư mục bundle .mjs trong {zalo_pkg_dir}")


def find_target_files(setup_dir: Path) -> dict[str, Path]:
    targets: dict[str, Path] = {}
    for mjs in sorted(setup_dir.glob("*.mjs")):
        text = mjs.read_text(encoding="utf-8", errors="replace")
        if "async function startZaloListener(" in text and "function normalizeZaloInboundMessage(" in text:
            targets["zalo_js"] = mjs
        if "function createZalouserIngressMonitor(" in text and "normalizeZaloInboundMessage(" in text:
            targets["monitor"] = mjs
        if "async function sendMessageZalouser(" in text:
            targets["send"] = mjs

    missing = [k for k in ("zalo_js", "monitor", "send") if k not in targets]
    if missing:
        raise RuntimeError(f"Không định vị đủ bundle zalouser ({missing}) trong {setup_dir}")
    return targets


def _replace_once_or_raise(text: str, pattern: str, replacement: str, label: str, count: int = 1) -> str:
    new_text, n = re.subn(pattern, lambda _: replacement, text, count=count, flags=re.MULTILINE)
    if n < 1:
        raise RuntimeError(f"Không tìm thấy anchor '{label}' khi vá bridge zalouser.")
    return new_text


def patch_zalo_js_text(source: str) -> str:
    if BRIDGE_MARKER in source:
        return source

    text = source

    # 1. Inject bridge singleton after top-level imports
    bridge_header = (
        f"{BRIDGE_MARKER}\n"
        "const __emtrolyZaloBridge = (globalThis.__EMTROLY_ZALOUSER_BRIDGE__ ??= {\n"
        "\tapis: new Map()\n"
        "});\n"
    )
    import_matches = list(re.finditer(r"^import\s+[^\r\n]+;\r?\n", text, flags=re.MULTILINE))
    if import_matches:
        insert_pos = import_matches[-1].end()
        text = text[:insert_pos] + bridge_header + text[insert_pos:]
    else:
        text = bridge_header + text

    # 2. Enable selfListen in createZalo() so zca-js emits isSelf events to startZaloListener's guard
    text = _replace_once_or_raise(
        text,
        r"(async function createZalo\(\)\s*\{[\s\S]{0,240}?logging:\s*false,\s*\r?\n\s*)selfListen:\s*false,",
        "async function createZalo() {\n\tconst { Zalo } = await loadZcaJsRuntime();\n\treturn new Zalo({\n\t\tlogging: false,\n\t\tselfListen: true,"
        if "const { Zalo } = await loadZcaJsRuntime();" in text
        else "",
        label="createZalo.selfListen",
    ) if "const { Zalo } = await loadZcaJsRuntime();" in text else re.sub(
        r"selfListen:\s*false",
        "selfListen: true",
        text,
        count=1,
    )
    if "selfListen: true" not in text:
        raise RuntimeError("Không bật được selfListen: true trong createZalo().")

    # 3. Hook apiByProfile.set(profile, api); (both session restore and QR login)
    api_set_Count = text.count("apiByProfile.set(profile, api);")
    if api_set_Count < 1:
        raise RuntimeError("Không tìm thấy anchor apiByProfile.set(profile, api);")
    text = text.replace(
        "apiByProfile.set(profile, api);",
        "apiByProfile.set(profile, api);\n"
        "\t\t__emtrolyZaloBridge.apis.set(profile, api);\n"
        "\t\ttry { Promise.resolve(__emtrolyZaloBridge.onApiReady?.(profile, api)).catch(() => {}); } catch {}",
    )

    # 4. Track outbound bot messages in sendZaloTextWithApi so Human Takeover never pauses on bot's own sends
    text = _replace_once_or_raise(
        text,
        r"(const payloadText = truncateUtf16Safe\([^\r\n]+;\r?\n)",
        "",  # handled dynamically below to preserve exact line
        label="probe",
    ) if False else text

    m_payload = re.search(r"([ \t]*const payloadText = truncateUtf16Safe\([^\r\n]+;\r?\n)", text)
    if not m_payload:
        raise RuntimeError("Không tìm thấy anchor payloadText trong sendZaloTextWithApi.")
    text = (
        text[: m_payload.end()]
        + "\t\ttry { __emtrolyZaloBridge.noteBotSending?.(trimmedThreadId, payloadText); } catch {}\n"
        + text[m_payload.end() :]
    )

    m_voice_ret = re.search(
        r"([ \t]*)(return \{\s*\r?\n\s*messageId:\s*voiceMessageId\s*\?\?\s*textMessageId,)",
        text,
    )
    if m_voice_ret:
        indent = m_voice_ret.group(1)
        hook = (
            f"{indent}try {{ __emtrolyZaloBridge.noteBotSent?.(trimmedThreadId, voiceMessageId ?? textMessageId, payloadText, textMessageId); }} catch {{}}\n"
        )
        text = text[: m_voice_ret.start()] + hook + text[m_voice_ret.start() :]

    m_msg_ret = re.search(
        r"([ \t]*)(return \{\s*\r?\n\s*messageId,\s*\r?\n\s*receipt:\s*createZalouserSendReceipt\(\{\s*\r?\n\s*messageId,\s*\r?\n\s*threadId:\s*trimmedThreadId,\s*\r?\n\s*kind:\s*media\s*\?\s*\"media\"\s*:\s*\"text\")",
        text,
    )
    if not m_msg_ret:
        raise RuntimeError("Không tìm thấy anchor return messageId trong sendZaloTextWithApi.")
    indent = m_msg_ret.group(1)
    text = (
        text[: m_msg_ret.start()]
        + f"{indent}try {{ __emtrolyZaloBridge.noteBotSent?.(trimmedThreadId, messageId, payloadText); }} catch {{}}\n"
        + text[m_msg_ret.start() :]
    )

    # Track sendZaloLink as well if present
    m_link = re.search(r"([ \t]*const messageId = String\(response\.msgId\);\r?\n)", text)
    if m_link:
        text = (
            text[: m_link.end()]
            + "\t\ttry { __emtrolyZaloBridge.noteBotSent?.(trimmedThreadId, messageId, options.caption || trimmedUrl); } catch {}\n"
            + text[m_link.end() :]
        )

    # 5. Preserve chat.voice attachment metadata in normalizeZaloInboundMessage
    if 'data.msgType === "chat.video.msg" ? "video" : void 0' in text:
        text = text.replace(
            'data.msgType === "chat.video.msg" ? "video" : void 0',
            'data.msgType === "chat.video.msg" ? "video" : data.msgType === "chat.voice" ? "audio" : void 0',
            1,
        )

    # 6. Intercept self-sent messages in startZaloListener before returning
    if "if (incoming.isSelf) return;" not in text:
        raise RuntimeError("Không tìm thấy anchor 'if (incoming.isSelf) return;' trong startZaloListener.")
    text = text.replace(
        "if (incoming.isSelf) return;",
        "if (incoming.isSelf) { try { __emtrolyZaloBridge.onSelfMessage?.(profile, incoming); } catch {} return; }",
        1,
    )

    # 7. Expose zalouser session-safe API helpers right before final export statement
    m_export = re.search(r"^export\s*\{", text, flags=re.MULTILINE)
    if not m_export:
        raise RuntimeError("Không tìm thấy câu lệnh export ở cuối zalo-js bundle.")
    helper_bind = (
        "Object.assign(__emtrolyZaloBridge, {\n"
        "\twithZaloApi,\n"
        "\tgetZaloUserInfo,\n"
        "\tlistZaloGroups,\n"
        "\tlistZaloGroupMembers,\n"
        "\tresolveZaloOwnUserId,\n"
        "\tThreadType\n"
        "});\n"
    )
    text = text[: m_export.start()] + helper_bind + text[m_export.start() :]
    return text


def patch_monitor_text(source: str) -> str:
    if BRIDGE_MARKER in source:
        return source

    anchor = 'if (!message) throw new ZalouserIngressPayloadError("Zalouser message could not be normalized.");'
    if anchor not in source:
        raise RuntimeError("Không tìm thấy anchor normalizeZaloInboundMessage trong monitor bundle.")

    hook = (
        f"{anchor}\n"
        "\t\t\tif (globalThis.__EMTROLY_ZALOUSER_BRIDGE__?.beforeDeliverInbound) {\n"
        "\t\t\t\tconst __emtrolyIntercept = await globalThis.__EMTROLY_ZALOUSER_BRIDGE__.beforeDeliverInbound(message, rawMessage, options);\n"
        "\t\t\t\tif (__emtrolyIntercept && __emtrolyIntercept.drop === true) return;\n"
        "\t\t\t}"
    )
    return f"{BRIDGE_MARKER}\n" + source.replace(anchor, hook, 1)


def patch_send_text(source: str) -> str:
    if BRIDGE_MARKER in source:
        return source

    m_fn = re.search(r"(async function sendMessageZalouser\(threadId,\s*text,\s*options\s*=\s*\{\}\)\s*\{\r?\n)", source)
    if not m_fn:
        raise RuntimeError("Không tìm thấy anchor sendMessageZalouser trong send bundle.")

    guard = (
        "\tif (!options?.__emtrolyBypassGuard && globalThis.__EMTROLY_ZALOUSER_BRIDGE__?.transformOutboundSend) {\n"
        "\t\treturn await globalThis.__EMTROLY_ZALOUSER_BRIDGE__.transformOutboundSend(\n"
        "\t\t\tthreadId,\n"
        "\t\t\ttext,\n"
        "\t\t\toptions,\n"
        "\t\t\t(tid, txt, opts) => sendMessageZalouser(tid, txt, { ...opts, __emtrolyBypassGuard: true })\n"
        "\t\t);\n"
        "\t}\n"
    )
    patched = source[: m_fn.end()] + guard + source[m_fn.end() :]
    return f"{BRIDGE_MARKER}\n" + patched


def verify_mjs_syntax(file_paths: list[Path], node_bin: str = "") -> None:
    resolved_node = node_bin.strip() or shutil.which("node.exe" if os.name == "nt" else "node") or shutil.which("node") or ""
    if not resolved_node:
        return
    for fp in file_paths:
        proc = subprocess.run(
            [resolved_node, "--check", str(fp)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"node --check thất bại cho {fp.name}: {(proc.stderr or proc.stdout).strip()}")


def apply_bridge_patches(
    zalo_pkg_dir: Path,
    openclaw_root: Path,
    node_bin: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    setup_dir = locate_setup_dir(zalo_pkg_dir)
    targets = find_target_files(setup_dir)

    originals = {key: path.read_text(encoding="utf-8") for key, path in targets.items()}
    if all(BRIDGE_MARKER in txt for txt in originals.values()):
        return {
            "status": "already_patched",
            "setup_dir": str(setup_dir),
            "files": [p.name for p in targets.values()],
        }

    patched_texts = {
        "zalo_js": patch_zalo_js_text(originals["zalo_js"]),
        "monitor": patch_monitor_text(originals["monitor"]),
        "send": patch_send_text(originals["send"]),
    }

    with tempfile.TemporaryDirectory(prefix="emtroly-zalo-bridge-") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        staged_files: list[Path] = []
        for key, target_path in targets.items():
            staged = tmp_dir / target_path.name
            staged.write_text(patched_texts[key], encoding="utf-8", newline="\n")
            staged_files.append(staged)
        verify_mjs_syntax(staged_files, node_bin=node_bin)

        if dry_run:
            return {
                "status": "would_patch",
                "setup_dir": str(setup_dir),
                "files": [p.name for p in targets.values()],
            }

        backup_root = openclaw_root / "backups" / "zalo-suite-bridge"
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        snap_dir = backup_root / ts
        snap_dir.mkdir(parents=True, exist_ok=True)

        manifest_entries: list[dict[str, str]] = []
        for key, target_path in targets.items():
            if BRIDGE_MARKER not in originals[key]:
                bak_file = snap_dir / target_path.name
                shutil.copy2(target_path, bak_file)
                manifest_entries.append({
                    "role": key,
                    "target": str(target_path),
                    "backup": str(bak_file),
                    "original_sha256": sha256_bytes(target_path.read_bytes()),
                })

        if manifest_entries:
            (backup_root / "latest-manifest.json").write_text(
                json.dumps({"createdAt": ts, "setupDir": str(setup_dir), "files": manifest_entries}, indent=2),
                encoding="utf-8",
            )

        written_before: list[tuple[Path, str]] = []
        try:
            for key, target_path in targets.items():
                if originals[key] == patched_texts[key]:
                    continue
                fd, tmp_out = tempfile.mkstemp(prefix=f".{target_path.name}.", suffix=".tmp", dir=target_path.parent)
                tmp_out_path = Path(tmp_out)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                        handle.write(patched_texts[key])
                    os.replace(tmp_out_path, target_path)
                    written_before.append((target_path, originals[key]))
                finally:
                    tmp_out_path.unlink(missing_ok=True)
        except Exception:
            for path_done, orig_content in written_before:
                path_done.write_text(orig_content, encoding="utf-8", newline="\n")
            raise

    return {
        "status": "patched",
        "setup_dir": str(setup_dir),
        "files": [p.name for p in targets.values()],
    }


def revert_bridge_patches(openclaw_root: Path) -> dict[str, Any]:
    manifest_path = openclaw_root / "backups" / "zalo-suite-bridge" / "latest-manifest.json"
    if not manifest_path.is_file():
        return {"status": "no_backup_found"}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    restored: list[str] = []
    for item in manifest.get("files") or []:
        target = Path(item["target"])
        backup = Path(item["backup"])
        if backup.is_file() and target.parent.is_dir():
            shutil.copy2(backup, target)
            restored.append(target.name)
    return {"status": "reverted", "files": restored}


def main() -> int:
    parser = argparse.ArgumentParser(description="Patch or revert EmTroLy Zalo User Suite runtime bridge.")
    parser.add_argument("--zalo-pkg-dir", type=Path, required=True)
    parser.add_argument("--openclaw-root", type=Path, required=True)
    parser.add_argument("--node", default="")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--revert", action="store_true")
    args = parser.parse_args()

    if args.revert:
        res = revert_bridge_patches(args.openclaw_root.resolve())
    else:
        res = apply_bridge_patches(
            zalo_pkg_dir=args.zalo_pkg_dir.resolve(),
            openclaw_root=args.openclaw_root.resolve(),
            node_bin=args.node,
            dry_run=args.dry_run,
        )
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
