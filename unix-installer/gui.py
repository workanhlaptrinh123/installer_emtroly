"""Desktop entry point for the official macOS and Linux installer (Em Trợ Lý)."""

import json
import os
from pathlib import Path
import queue
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import python_exec
import store_env


def run_helper():
    from python_exec import restore_library_path

    restore_library_path(os.environ)
    script = Path(sys.argv[2]).resolve(strict=True)
    sys.argv = [str(script), *sys.argv[3:]]
    sys.path.insert(0, str(script.parent))
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[1] == "--run-python-script":
    run_helper()
    raise SystemExit(0)


ANSI_PATTERN = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]|\x1B\][^\x07]*(\x07|\x1B\\)")


def strip_ansi(text, secret=""):
    cleaned = ANSI_PATTERN.sub("", text or "")
    if secret and len(secret) >= 6:
        cleaned = cleaned.replace(secret, "[ĐÃ ẨN KHÓA BÍ MẬT]")
    return cleaned


def find_codex_binary():
    try:
        import codex_setup

        found = codex_setup.find_codex_binary()
        if found:
            return found
    except Exception:
        pass
    binary = shutil.which("codex")
    if binary:
        return Path(binary)
    home = Path.home()
    for base in (
        home / ".antigravity/extensions",
        home / ".vscode/extensions",
    ):
        if not base.is_dir():
            continue
        for candidate in sorted(base.glob("openai.chatgpt-*/bin/*/codex"), reverse=True):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return candidate
    return None


def find_installed_instance_root(preferred_member="emtroly"):
    home = Path.home()
    preferred = home / f".openclaw-member-{preferred_member}"
    if (preferred / "openclaw.json").is_file():
        return preferred
    for candidate in sorted(home.glob(".openclaw-member-*")):
        if (candidate / "openclaw.json").is_file():
            return candidate
    if (home / "openclaw/openclaw.json").is_file():
        return home / "openclaw"
    if (home / ".openclaw/openclaw.json").is_file():
        return home / ".openclaw"
    return None


def find_node_binary():
    home = Path.home()
    dep_root = home / ".local/share/installer_emtroly/dependencies"
    if dep_root.is_dir():
        for cand in sorted(dep_root.glob("node-v*/bin/node"), reverse=True):
            if cand.is_file() and os.access(cand, os.X_OK):
                return cand
    which_node = shutil.which("node")
    return Path(which_node) if which_node else None


def default_workspace_dir():
    inst = find_installed_instance_root()
    if inst:
        return str(inst)
    home = Path.home()
    for candidate in sorted(home.glob(".openclaw-member-*")):
        if candidate.is_dir():
            return str(candidate)
    if (home / "openclaw").is_dir():
        return str(home / "openclaw")
    return str(home)


def pick_uniform_font_family(available_families):
    available = {name.lower(): name for name in available_families}
    for preferred in ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "Inter", "DejaVu Sans", "Arial"):
        match = available.get(preferred.lower())
        if match:
            return match
    return "TkDefaultFont"


def read_installer_version(source: Path) -> str:
    manifest = source / "MANIFEST.txt"
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("installer_version="):
                return line.split("=", 1)[1].strip()
    return "2026.11.22"


def main():
    import tkinter as tk
    from tkinter import filedialog, font as tkfont, messagebox, ttk

    import codex_setup
    import license_gate
    import provider
    import runner
    import settings
    import telegram
    import uninstaller
    import updater
    import webbrowser

    source = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)).resolve()
    app_ver = read_installer_version(source)
    events = queue.Queue()
    codex_events = queue.Queue()
    qr_events = queue.Queue()
    update_events = queue.Queue()

    window = tk.Tk()
    window.title(f"Em Trợ Lý v{app_ver} - Cài đặt, Zalo QR & Codex CLI")
    window.geometry("980x740")
    window.minsize(900, 710)
    window.configure(bg="#F1F5F9")

    family = pick_uniform_font_family(tkfont.families(window))
    font_title = (family, 15, "bold")
    font_section = (family, 11, "bold")
    font_bold = (family, 10, "bold")
    font_regular = (family, 10)
    font_hint = (family, 9)

    window.option_add("*Font", font_regular)
    style = ttk.Style(window)
    if "clam" in style.theme_names():
        style.theme_use("clam")

    style.configure(".", font=font_regular, foreground="#0F172A", background="#FFFFFF")
    style.configure("App.TFrame", background="#F1F5F9")
    style.configure("Card.TFrame", background="#FFFFFF")
    style.configure("Header.TFrame", background="#FFFFFF")
    style.configure("HeaderTitle.TLabel", font=font_title, foreground="#0F172A", background="#FFFFFF")
    style.configure("HeaderSub.TLabel", font=font_hint, foreground="#64748B", background="#FFFFFF")
    style.configure("Section.TLabel", font=font_section, foreground="#0F172A", background="#FFFFFF")
    style.configure("Hint.TLabel", font=font_hint, foreground="#475569", background="#F8FAFC")
    style.configure("BannerOk.TLabel", font=font_bold, foreground="#065F46", background="#ECFDF5")
    style.configure("StatusOk.TLabel", font=font_bold, foreground="#059669", background="#FFFFFF")
    style.configure("StatusWarn.TLabel", font=font_bold, foreground="#B45309", background="#FFFFFF")
    style.configure("TEntry", padding=(8, 6), fieldbackground="#FFFFFF", bordercolor="#CBD5E1")
    style.configure("TCombobox", padding=(8, 6), fieldbackground="#FFFFFF", bordercolor="#CBD5E1")
    style.configure("TNotebook", background="#F1F5F9", borderwidth=0)
    style.configure("TNotebook.Tab", font=font_bold, padding=(16, 9), background="#E2E8F0", foreground="#475569")
    style.map(
        "TNotebook.Tab",
        background=[("selected", "#FFFFFF"), ("active", "#EFF6FF")],
        foreground=[("selected", "#2563EB"), ("active", "#1D4ED8")],
    )
    style.configure("Primary.TButton", font=font_bold, foreground="#FFFFFF", background="#2563EB", padding=(16, 8))
    style.map("Primary.TButton", background=[("active", "#1D4ED8"), ("disabled", "#94A3B8")])
    style.configure("Secondary.TButton", font=font_regular, foreground="#1E293B", background="#F8FAFC", padding=(14, 7))

    window.columnconfigure(0, weight=1)
    window.rowconfigure(2, weight=1)

    header = ttk.Frame(window, style="Header.TFrame", padding=(22, 14))
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(1, weight=1)
    logo_img = None
    logo_file = source / "alt.png"
    if logo_file.is_file():
        try:
            raw_logo = tk.PhotoImage(file=str(logo_file))
            scale = max(1, round(raw_logo.height() / 46))
            logo_img = raw_logo.subsample(scale, scale)
            logo_lbl = tk.Label(header, image=logo_img, bg="#FFFFFF", bd=0, highlightthickness=0)
            logo_lbl.image = logo_img
            logo_lbl.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 16))
            window.iconphoto(True, logo_img)
        except tk.TclError:
            logo_img = None

    ttk.Label(header, text="Em Trợ Lý", style="HeaderTitle.TLabel").grid(row=0, column=1, sticky="w")
    subtitle_var = tk.StringVar(
        value=f"v{app_ver} (macOS & Linux) · Ưu tiên cài Codex CLI → Antigravity → OpenClaw & Zalo"
    )
    ttk.Label(header, textvariable=subtitle_var, style="HeaderSub.TLabel").grid(row=1, column=1, sticky="w", pady=(2, 0))

    update_banner = tk.Frame(window, bg="#EFF6FF", bd=1, relief="solid", padx=18, pady=8)
    update_banner.grid(row=1, column=0, sticky="ew", padx=16, pady=(10, 0))
    update_banner.columnconfigure(0, weight=1)
    update_banner_var = tk.StringVar(value="")
    tk.Label(
        update_banner,
        textvariable=update_banner_var,
        font=font_bold,
        fg="#1E3A8A",
        bg="#EFF6FF",
        anchor="w",
        justify="left",
        wraplength=640,
    ).grid(row=0, column=0, sticky="w")
    update_banner_btns = tk.Frame(update_banner, bg="#EFF6FF")
    update_banner_btns.grid(row=0, column=1, sticky="e", padx=(12, 0))
    update_banner.grid_remove()

    notebook = ttk.Notebook(window)
    notebook.grid(row=2, column=0, sticky="nsew", padx=16, pady=(12, 16))

    tab_dashboard = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_connect = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_profile = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_modular = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_store = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_zalo_qr = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    tab_codex = ttk.Frame(notebook, style="Card.TFrame", padding=20)
    notebook.add(tab_dashboard, text="Tổng quan (Đã cài)")
    notebook.add(tab_connect, text="1. Kết nối & Bảo mật")
    notebook.add(tab_profile, text="2. Cài trọn gói A–Z")
    notebook.add(tab_modular, text="Cài từng phần (Lõi)")
    notebook.add(tab_store, text="Kho ứng dụng")
    notebook.add(tab_zalo_qr, text="Quét QR Zalo")
    notebook.add(tab_codex, text="Codex CLI")

    header_actions = ttk.Frame(header, style="Header.TFrame")
    header_actions.grid(row=0, column=2, rowspan=2, sticky="e")

    update_state = {"info": None, "checking": False, "downloading": False}

    def open_release_page():
        info = update_state.get("info") or {}
        url = str(info.get("release_url") or "https://github.com/workanhlaptrinh123/installer_emtroly/releases/latest")
        if updater.is_trusted_github_url(url):
            webbrowser.open(url)

    def start_self_update():
        if busy or codex_busy:
            messagebox.showwarning("Đang bận", "Hãy đợi tác vụ đang chạy hoàn tất trước khi cập nhật phiên bản ứng dụng.")
            return
        info = update_state.get("info")
        if update_state["downloading"] or not info or not info.get("has_update"):
            return
        update_state["downloading"] = True
        update_banner.grid()
        update_banner_var.set(f"Đang kết nối GitHub tải bản cập nhật Em Trợ Lý v{info['latest_version']}...")
        update_now_btn.state(["disabled"])
        update_dismiss_btn.state(["disabled"])
        update_hdr_btn.state(["disabled"])
        update_hdr_btn.configure(text="Đang cập nhật...")

        def _upd_worker():
            try:
                dl_res = updater.download_and_verify_update(
                    info,
                    progress=lambda msg, _pct: update_events.put(("dl_progress", msg)),
                )
                apply_res = updater.apply_and_relaunch_update(
                    dl_res["archive_path"],
                    info,
                    progress=lambda msg, _pct: update_events.put(("dl_progress", msg)),
                )
                update_events.put(("apply_done", {**dl_res, **apply_res}))
            except Exception as exc:
                update_events.put(("apply_error", str(exc)))

        threading.Thread(target=_upd_worker, daemon=True).start()

    def start_update_check(interactive=False):
        if update_state["checking"] or update_state["downloading"]:
            return
        update_state["checking"] = True
        update_hdr_btn.state(["disabled"])
        update_hdr_btn.configure(text="Đang kiểm tra...")

        def _chk_worker():
            res = updater.check_for_updates(app_ver)
            update_events.put(("check_done", (res, interactive)))

        threading.Thread(target=_chk_worker, daemon=True).start()

    def _get_openclaw_update_state():
        try:
            member_val = variables["member"].get().strip() or "emtroly"
        except Exception:
            member_val = "emtroly"
        inst_root = find_installed_instance_root(member_val)
        if not inst_root:
            return None, {}
        return inst_root, runner.get_openclaw_version_info(inst_root, source)

    def sync_openclaw_update_indicators():
        info = update_state.get("info")
        if info and info.get("has_update"):
            return
        if update_state.get("checking") or update_state.get("downloading"):
            return
        inst_root, oc_ver = _get_openclaw_update_state()
        if inst_root and oc_ver.get("installed") and oc_ver.get("needs_upgrade"):
            t_ver = str(oc_ver.get("target_version") or "")
            c_ver = str(oc_ver.get("installed_version") or "")
            update_hdr_btn.configure(text=f"↑ Cập nhật OpenClaw v{t_ver}", style="Primary.TButton")
            update_banner_var.set(
                f"Đã có OpenClaw mới v{t_ver} (máy đang chạy v{c_ver}) — bấm để cập nhật tự động, giữ nguyên 100% cấu hình."
            )
            update_now_btn.configure(text="↑ Cập nhật OpenClaw")
            if not busy:
                update_now_btn.state(["!disabled"])
            update_dismiss_btn.state(["!disabled"])
            update_banner.grid()
        else:
            update_hdr_btn.configure(text="↻ Kiểm tra cập nhật", style="Secondary.TButton")
            update_now_btn.configure(text="↑ Cập nhật ngay")
            update_banner.grid_remove()

    def start_openclaw_upgrade(interactive: bool = False):
        nonlocal busy
        if busy or codex_busy or update_state["downloading"]:
            if interactive:
                messagebox.showwarning("Đang bận", "Hãy đợi tác vụ đang chạy hoàn tất trước khi cập nhật OpenClaw.")
            return
        inst_root, oc_ver = _get_openclaw_update_state()
        if not inst_root or not oc_ver.get("installed"):
            if interactive:
                messagebox.showinfo("Chưa cài OpenClaw", "Không tìm thấy OpenClaw đã cài trên máy này.")
            return
        if not oc_ver.get("needs_upgrade"):
            if interactive:
                messagebox.showinfo(
                    "Đã ở phiên bản mới nhất",
                    f"OpenClaw trên máy đã ở phiên bản mới nhất (v{oc_ver.get('installed_version') or oc_ver.get('target_version')}).",
                )
            return
        t_ver = str(oc_ver.get("target_version") or runner.runtime.OPENCLAW_VERSION)
        c_ver = str(oc_ver.get("installed_version") or "?")
        updater.mark_openclaw_auto_upgrade_attempted(t_ver, "started")
        busy = True
        button.state(["disabled"])
        mod_run_selected_btn.state(["disabled"])
        for b_ref in mod_single_btns.values():
            b_ref.state(["disabled"])
        update_hdr_btn.state(["disabled"])
        update_now_btn.state(["disabled"])
        exit_btn.configure(text="Dừng & Thoát")
        update_banner_var.set(f"Đang tự động nâng cấp OpenClaw từ v{c_ver} lên v{t_ver} (giữ nguyên dữ liệu & cấu hình)...")
        update_banner.grid()
        status.set(f"Đang nâng cấp OpenClaw từ v{c_ver} lên v{t_ver}...")
        try:
            mod_progress_bar.configure(mode="indeterminate")
            mod_progress_bar.start(14)
            mod_progress_var.set(f"Đang nâng cấp OpenClaw từ v{c_ver} lên v{t_ver}...")
        except Exception:
            pass

        def _oc_worker():
            try:
                res = runner.upgrade_openclaw_runtime(
                    inst_root,
                    Path.home().resolve(strict=True),
                    source,
                    progress=lambda msg: events.put(("oc_upg_progress", msg)),
                )
                events.put(("oc_upg_done", res))
            except Exception as exc:
                events.put(("oc_upg_error", str(exc)))

        threading.Thread(target=_oc_worker, daemon=True).start()

    def on_banner_update_clicked():
        info = update_state.get("info")
        if info and info.get("has_update"):
            start_self_update()
            return
        inst_root, oc_ver = _get_openclaw_update_state()
        if inst_root and oc_ver.get("installed") and oc_ver.get("needs_upgrade"):
            start_openclaw_upgrade(interactive=True)
        else:
            start_self_update()

    def on_header_update_clicked():
        if busy or update_state["checking"] or update_state["downloading"]:
            return
        info = update_state.get("info")
        if info and info.get("has_update"):
            notes_txt = f"\n\nĐiểm mới:\n{info['release_notes']}" if info.get("release_notes") else ""
            if messagebox.askyesno(
                f"Cập nhật Em Trợ Lý v{info['latest_version']}",
                f"Cập nhật Em Trợ Lý từ v{info['current_version']} lên phiên bản mới v{info['latest_version']} ngay bây giờ?{notes_txt}\n\n"
                "Ứng dụng sẽ tự động tải gói chính thức từ GitHub, xác thực SHA-256 và cập nhật an toàn (giữ nguyên toàn bộ dữ liệu & bản quyền).",
            ):
                start_self_update()
            return
        inst_root, oc_ver = _get_openclaw_update_state()
        if inst_root and oc_ver.get("installed") and oc_ver.get("needs_upgrade"):
            t_ver = str(oc_ver.get("target_version") or "")
            c_ver = str(oc_ver.get("installed_version") or "?")
            if messagebox.askyesno(
                f"Cập nhật OpenClaw v{t_ver}",
                f"Cập nhật OpenClaw trên máy từ v{c_ver} lên v{t_ver} ngay bây giờ?\n\n"
                "Quá trình sẽ nâng cấp runtime, đồng bộ kỹ năng & plugin Zalo (nếu có) và giữ nguyên 100% dữ liệu & cấu hình.",
            ):
                start_openclaw_upgrade(interactive=True)
        else:
            start_update_check(interactive=True)

    update_notes_btn = ttk.Button(
        update_banner_btns,
        text="Xem GitHub",
        style="Secondary.TButton",
        command=open_release_page,
    )
    update_notes_btn.pack(side="left", padx=(0, 6))
    update_now_btn = ttk.Button(
        update_banner_btns,
        text="↑ Cập nhật ngay",
        style="Primary.TButton",
        command=on_banner_update_clicked,
    )
    update_now_btn.pack(side="left", padx=(0, 6))
    update_dismiss_btn = ttk.Button(
        update_banner_btns,
        text="Để sau",
        style="Secondary.TButton",
        command=update_banner.grid_remove,
    )
    update_dismiss_btn.pack(side="left")

    already_installed_hdr_btn = ttk.Button(
        header_actions,
        text="✓ Đã Cài Em Trợ Lý",
        style="Primary.TButton",
        command=lambda: enter_installed_mode(),
    )
    already_installed_hdr_btn.pack(side="left", padx=(0, 8))

    update_hdr_btn = ttk.Button(
        header_actions,
        text="↻ Kiểm tra cập nhật",
        style="Secondary.TButton",
        command=on_header_update_clicked,
    )
    update_hdr_btn.pack(side="left", padx=(0, 8))

    quick_btn = ttk.Button(
        header_actions,
        text="Mở Codex CLI",
        style="Secondary.TButton",
        command=lambda: notebook.select(
            (tab_dashboard if (find_installed_instance_root() or license_gate.is_assumed_installed()) else tab_connect)
            if notebook.select() == str(tab_codex)
            else tab_codex
        ),
    )
    quick_btn.pack(side="left", padx=(0, 8))

    variables = {}
    secret_entries = []

    def add_fields(parent, title_text, field_specs):
        parent.columnconfigure(1, weight=1)
        ttk.Label(parent, text=title_text, style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 10)
        )
        for idx, (key, label, default, secret) in enumerate(field_specs, start=1):
            ttk.Label(parent, text=label).grid(row=idx, column=0, sticky="w", pady=4, padx=(0, 12))
            variable = tk.StringVar(value=default)
            variables[key] = variable
            if key == "model":
                widget = ttk.Combobox(
                    parent,
                    textvariable=variable,
                    state="readonly",
                    values=("gpt-6.2-sol", "GPT-6.1-terra", "gpt-6.2-astra"),
                )
            else:
                if label_key == "gateway_token":
                    widget = ttk.Entry(parent, textvariable=variable, state="readonly")
                else:
                    widget = ttk.Entry(parent, textvariable=variable, show="*" if secret else "")
                    if secret:
                        secret_entries.append(widget)
            widget.grid(row=idx, column=1, sticky="ew", pady=4)
        return len(field_specs) + 1

    connect_fields = [
        ("member", "Tên định danh (chữ thường/số)", "emtroly", False),
        ("assistant_name", "Tên hiển thị trợ lý", "Em Trợ Lý", False),
        ("telegram_token", "Telegram Bot Token (tùy chọn — bỏ trống được)", "", True),
        ("ai_api_key", "Provider API Key", "", True),
        ("owner_ids", "Telegram Owner IDs (tùy chọn khi không dùng Telegram)", "", False),
        ("qr_owner_id", "Owner ID nhận QR Zalo (tùy chọn)", "", False),
        ("group_id", "Telegram Group IDs (tùy chọn, số âm, cách bởi dấu phẩy — không cần tag/mention)", "", False),
        ("base_url", "Địa chỉ Provider (HTTPS)", "https://codex.anhlaptrinh.vn/v1", False),
        ("model", "Mô hình AI (Model)", "gpt-6.2-sol", False),
        ("gateway_port", "Cổng Gateway (0 = tự động)", "0", False),
        ("gateway_token", "OpenClaw Gateway Token (mặc định cố định)", "emtroly", False),
    ]
    next_row = add_fields(tab_connect, "1. Thông tin kết nối & mã bảo mật", connect_fields)

    live_banner_var = tk.StringVar(value="")

    def do_auto_fetch_ids():
        tok = telegram.normalize_token(variables["telegram_token"].get())
        if not tok:
            messagebox.showwarning("Thiếu Bot Token", "Hãy dán Telegram Bot Token trước rồi bấm Lấy ID tự động.")
            return
        variables["telegram_token"].set(tok)
        fetch_btn.state(["disabled"])
        live_banner_var.set("Đang đọc tin nhắn gần nhất từ Telegram Bot để lấy Owner ID & Group ID...")

        def _bg():
            try:
                info = telegram.fetch_ids_from_updates(tok)

                def _ok():
                    fetch_btn.state(["!disabled"])
                    if info["owner_id"]:
                        variables["owner_ids"].set(info["owner_id"])
                        if not variables["qr_owner_id"].get().strip():
                            variables["qr_owner_id"].set(info["owner_id"])
                    if info["group_id"]:
                        variables["group_id"].set(info["group_id"])
                    priv_note = (" " + info["privacy_warning"]) if info.get("privacy_warning") else ""
                    if info["owner_id"] or info["group_id"]:
                        grp_note = info["group_id"] or "bỏ qua (tùy chọn)"
                        live_banner_var.set(
                            f"✓ Bot {info['bot_username']}: Đã điền Owner={info['owner_id'] or '—'}, Group={grp_note}.{priv_note}"
                        )
                    else:
                        live_banner_var.set(
                            f"Bot {info['bot_username']} hợp lệ nhưng chưa có tin nhắn mới — hãy nhắn /start cho bot rồi bấm lại.{priv_note}"
                        )

                window.after(0, _ok)
            except Exception as exc:
                window.after(
                    0,
                    lambda: (
                        fetch_btn.state(["!disabled"]),
                        live_banner_var.set("Không lấy được ID từ Telegram: " + strip_ansi(str(exc), tok)),
                    ),
                )

        threading.Thread(target=_bg, daemon=True).start()

    def do_test_connection():
        norm = settings.normalize({key: variable.get() for key, variable in variables.items()})
        tok = norm.get("telegram_token", "")
        key = norm.get("ai_api_key", "")
        url = norm.get("base_url", "")
        mdl = norm.get("model", "")
        if tok:
            variables["telegram_token"].set(tok)
        test_btn.state(["disabled"])
        live_banner_var.set("Đang kiểm tra kết nối Telegram Bot và máy chủ AI...")

        def _bg():
            try:
                resolved_model = provider.verify(url, key, mdl)
                if tok:
                    me = telegram.verify_bot(tok)
                    bot_u = ("@" + me["username"]) if isinstance(me, dict) and me.get("username") else "Bot hợp lệ"
                    priv_note = telegram.privacy_warning(me)
                    extra = f" · {priv_note}" if priv_note else ""
                    ok_msg = f"✓ Kết nối tốt! Telegram ({bot_u}) & Model ({resolved_model}) đều sẵn sàng.{extra}"
                else:
                    ok_msg = f"✓ Kết nối tốt! Model ({resolved_model}) sẵn sàng · Telegram bỏ qua (tùy chọn) · Gateway Token: emtroly."
                window.after(
                    0,
                    lambda: (
                        test_btn.state(["!disabled"]),
                        live_banner_var.set(ok_msg),
                    ),
                )
            except Exception as exc:
                msg = codex_setup.scrub_secrets(str(exc), (tok, key))
                window.after(0, lambda: (test_btn.state(["!disabled"]), live_banner_var.set("! Kiểm tra chưa đạt: " + msg)))

        threading.Thread(target=_bg, daemon=True).start()

    fetch_btn = ttk.Button(tab_connect, text="Lấy ID tự động", style="Secondary.TButton", command=do_auto_fetch_ids)
    fetch_btn.grid(row=3, column=2, padx=(8, 0), pady=4, sticky="ew")
    test_btn = ttk.Button(tab_connect, text="Kiểm tra kết nối", style="Secondary.TButton", command=do_test_connection)
    test_btn.grid(row=4, column=2, padx=(8, 0), pady=4, sticky="ew")

    show_secret_var = tk.BooleanVar(value=False)

    def toggle_secrets():
        ch = "" if show_secret_var.get() else "*"
        for ent in secret_entries:
            ent.configure(show=ch)

    ctrl_bar = ttk.Frame(tab_connect, style="Card.TFrame")
    ctrl_bar.grid(row=next_row, column=0, columnspan=3, sticky="ew", pady=(8, 4))
    ttk.Checkbutton(ctrl_bar, text="Hiện mã bí mật", variable=show_secret_var, command=toggle_secrets).pack(side="left")

    def clear_saved_draft():
        license_gate.clear_saved_setup_draft()
        for k in ("telegram_token", "owner_ids", "qr_owner_id", "group_id", "audience", "addressing", "style"):
            variables[k].set("")
        live_banner_var.set("Đã xóa các thông số lưu nháp trên máy.")

    ttk.Button(ctrl_bar, text="Xóa thông số đã lưu", style="Secondary.TButton", command=clear_saved_draft).pack(
        side="left", padx=(12, 0)
    )
    # =========================================================================
    # TAB 0: INSTALLED ASSISTANT DASHBOARD ("Đã Cài Em Trợ Lý")
    # =========================================================================
    tab_dashboard.columnconfigure(0, weight=1)
    dash_hero = tk.Frame(tab_dashboard, bg="#EFF6FF", bd=1, relief="solid", padx=18, pady=14)
    dash_hero.grid(row=0, column=0, sticky="ew", pady=(0, 14))
    dash_hero.columnconfigure(0, weight=1)
    dash_title_var = tk.StringVar(value="Em Trợ Lý đã sẵn sàng trên máy")
    dash_sub_var = tk.StringVar(value="Quản lý nhanh trợ lý, Kho ứng dụng mở rộng, Quét QR Zalo và Codex CLI.")
    tk.Label(dash_hero, textvariable=dash_title_var, font=font_section, fg="#1E3A8A", bg="#EFF6FF", anchor="w").grid(
        row=0, column=0, sticky="w"
    )
    tk.Label(dash_hero, textvariable=dash_sub_var, font=font_hint, fg="#2563EB", bg="#EFF6FF", anchor="w", wraplength=560, justify="left").grid(
        row=1, column=0, sticky="w", pady=(3, 0)
    )
    dash_hero_btns = tk.Frame(dash_hero, bg="#EFF6FF")
    dash_hero_btns.grid(row=0, column=1, rowspan=2, sticky="e", padx=(12, 0))

    def _resolve_unix_gateway_url() -> str:
        inst = find_installed_instance_root(variables.get("member", tk.StringVar(value="emtroly")).get().strip() or "emtroly")
        port_num = 18789
        if inst and (inst / "openclaw.json").is_file():
            try:
                cfg_obj = json.loads((inst / "openclaw.json").read_text(encoding="utf-8"))
                p_val = int((cfg_obj.get("gateway") or {}).get("port") or 0)
                if p_val >= 1024:
                    port_num = p_val
            except Exception:
                pass
        return f"http://127.0.0.1:{port_num}/?token=emtroly"

    def open_unix_gateway_web():
        webbrowser.open(_resolve_unix_gateway_url())

    def refresh_unix_dashboard():
        inst = find_installed_instance_root(variables.get("member", tk.StringVar(value="emtroly")).get().strip() or "emtroly")
        assumed = license_gate.is_assumed_installed()
        if inst:
            dash_title_var.set(f"✓ Em Trợ Lý đang sẵn sàng trên máy ({inst.name})")
            dash_sub_var.set(f"Thư mục: {inst} · Dashboard Web: {_resolve_unix_gateway_url()}")
        elif assumed:
            dash_title_var.set("✓ Chế độ Đã Cài Em Trợ Lý (sử dụng bản trợ lý cài sẵn trên máy)")
            dash_sub_var.set(f"Bạn có thể truy cập thẳng Kho ứng dụng, Codex CLI hoặc mở Dashboard Web ({_resolve_unix_gateway_url()}).")
        else:
            dash_title_var.set("Bảng điều khiển Em Trợ Lý")
            dash_sub_var.set("Chọn 'Đã Cài Em Trợ Lý' nếu máy đã cài sẵn, hoặc chuyển sang tab '1. Kết nối & Bảo mật' để cài mới.")
        if inst or assumed:
            already_installed_hdr_btn.pack_forget()
        else:
            already_installed_hdr_btn.pack(side="left", padx=(0, 8), before=update_hdr_btn)

    def enter_installed_mode():
        if not unlocked_state.get("ok"):
            license_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
            license_overlay.lift()
            lic_msg.set("Vui lòng kích hoạt bản quyền trước khi truy cập giao diện Em Trợ Lý.")
            return
        try:
            license_gate.set_assumed_installed()
        except OSError:
            pass
        codex_dir_var.set(default_workspace_dir())
        refresh_unix_dashboard()
        refresh_modular_status()
        refresh_store_view()
        notebook.select(tab_dashboard)

    def exit_installed_mode_to_setup():
        license_gate.clear_assumed_installed()
        refresh_unix_dashboard()
        notebook.select(tab_connect)

    ttk.Button(dash_hero_btns, text="← Cài đặt mới", style="Secondary.TButton", command=exit_installed_mode_to_setup).pack(
        side="left", padx=(0, 6)
    )
    ttk.Button(dash_hero_btns, text="Mở Dashboard Web", style="Primary.TButton", command=open_unix_gateway_web).pack(
        side="left", padx=(0, 6)
    )
    ttk.Button(dash_hero_btns, text="Làm mới", style="Secondary.TButton", command=refresh_unix_dashboard).pack(side="left")

    dash_grid = ttk.Frame(tab_dashboard, style="Card.TFrame")
    dash_grid.grid(row=1, column=0, sticky="nsew")
    dash_grid.columnconfigure(0, weight=1)
    dash_grid.columnconfigure(1, weight=1)
    dash_QuickCards = [
        (
            "Kho ứng dụng mở rộng",
            "Cài đặt & mở nhanh Xưởng Video AI, Video Người Dẫn AI, OpenMontage, Đăng Bài Đa Kênh và quản lý .env.",
            "Mở Kho ứng dụng →",
            lambda: notebook.select(tab_store),
        ),
        (
            "Kết nối Zalo cá nhân (/zaloqr)",
            "Quét mã QR Zalo trực tiếp trên màn hình và gửi đồng thời vào Telegram Chủ sở hữu.",
            "Quét QR Zalo →",
            lambda: notebook.select(tab_zalo_qr),
        ),
        (
            "Công cụ Codex CLI",
            "Ra lệnh bằng tiếng Việt để Codex CLI tự đọc, chỉnh sửa cấu hình, kỹ năng hoặc tự sửa lỗi.",
            "Mở Codex CLI →",
            lambda: notebook.select(tab_codex),
        ),
        (
            "Cài đặt & Cập nhật từng phần (Lõi)",
            "Kiểm tra hoặc nâng cấp riêng Codex CLI, Antigravity IDE, Codex Extension và OpenClaw.",
            "Mở Cài từng phần →",
            lambda: notebook.select(tab_modular),
        ),
    ]
    for idx_dc, (dc_title, dc_desc, dc_btn, dc_cmd) in enumerate(dash_QuickCards):
        r_dc, c_dc = divmod(idx_dc, 2)
        dc_card = tk.Frame(dash_grid, bg="#F8FAFC", bd=1, relief="solid", padx=16, pady=14)
        dc_card.grid(row=r_dc, column=c_dc, sticky="nsew", padx=(0, 8) if c_dc == 0 else (8, 0), pady=6)
        dc_card.columnconfigure(0, weight=1)
        tk.Label(dc_card, text=dc_title, font=font_bold, fg="#0F172A", bg="#F8FAFC", anchor="w").grid(row=0, column=0, sticky="w")
        tk.Label(dc_card, text=dc_desc, font=font_hint, fg="#475569", bg="#F8FAFC", anchor="w", justify="left", wraplength=360).grid(
            row=1, column=0, sticky="w", pady=(4, 10)
        )
        ttk.Button(dc_card, text=dc_btn, style="Secondary.TButton", command=dc_cmd).grid(row=2, column=0, sticky="w")

    ttk.Button(
        ctrl_bar,
        text="✓ Đã Cài Em Trợ Lý →",
        style="Secondary.TButton",
        command=enter_installed_mode,
    ).pack(side="left", padx=(8, 0))
    ttk.Button(
        ctrl_bar,
        text="Tiếp theo →",
        style="Primary.TButton",
        command=lambda: notebook.select(tab_profile),
    ).pack(side="right")

    ttk.Label(tab_connect, textvariable=live_banner_var, style="Hint.TLabel", wraplength=740, padding=8).grid(
        row=next_row + 1, column=0, columnspan=3, sticky="ew", pady=(6, 0)
    )

    profile_fields = [
        ("audience", "Đối tượng phục vụ (tùy chọn)", "", False),
        ("addressing", "Cách xưng hô (tùy chọn)", "", False),
        ("style", "Phong cách trả lời (tùy chọn)", "", False),
    ]
    p_row = add_fields(tab_profile, "2. Tùy chọn cài đặt trọn gói A–Z & Bảo vệ tự sửa lỗi", profile_fields)

    ttk.Label(
        tab_profile,
        text="✓ Ưu tiên cài đặt Codex CLI → Antigravity IDE & Codex Extension trước tiên: nếu phát sinh sự cố khi cài môi trường hay OpenClaw/Zalo, Codex CLI sẽ tự động chẩn đoán và khắc phục ngay!",
        style="BannerOk.TLabel",
        wraplength=740,
        padding=10,
    ).grid(row=p_row, column=0, columnspan=3, sticky="ew", pady=(10, 6))

    zalo_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(
        tab_profile,
        text="Cài đặt Zalo cá nhân & lệnh quét mã /zaloqr, /zalostatus (bỏ tích nếu không dùng Zalo).",
        variable=zalo_var,
    ).grid(row=p_row + 1, column=0, columnspan=3, sticky="w", pady=(4, 4))

    skip_editor_var = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        tab_profile,
        text="Bỏ qua cấu hình Antigravity IDE (vẫn luôn cài đặt Codex CLI để tự sửa lỗi cài đặt).",
        variable=skip_editor_var,
    ).grid(row=p_row + 2, column=0, columnspan=3, sticky="w", pady=(2, 4))

    consent = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        tab_profile,
        text="Tôi đồng ý cấp quyền Full Exec: Owner và nhóm Telegram đã chọn có thể đọc/sửa tệp và chạy lệnh.",
        variable=consent,
    ).grid(row=p_row + 3, column=0, columnspan=3, sticky="w", pady=(4, 8))

    status = tk.StringVar(
        value="Sẵn sàng cài đặt trọn gói từ A–Z (Codex CLI → Antigravity → OpenClaw & Zalo). Không cần quét QR trong lúc cài."
    )
    status_box = ttk.Label(tab_profile, textvariable=status, style="Hint.TLabel", wraplength=740, padding=12)
    status_box.grid(row=p_row + 4, column=0, columnspan=3, sticky="ew", pady=(6, 14))

    busy = False
    codex_busy = False
    codex_proc = None
    qr_proc = None
    qr_temp_dir = None
    qr_photo_ref = {"img": None, "mtime": 0.0}

    # =========================================================================
    # TAB 3: LIVE ZALO QR LOGIN (GUI + Simultaneous Telegram Owner Delivery)
    # =========================================================================
    tab_zalo_qr.columnconfigure(1, weight=1)
    ttk.Label(tab_zalo_qr, text="Quét mã QR đăng nhập Zalo cá nhân", style="Section.TLabel").grid(
        row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
    )
    qr_canvas_lbl = tk.Label(
        tab_zalo_qr,
        text="Bấm 'Tạo & Gửi mã QR Zalo'\nđể hiển thị mã QR tại đây\nvà gửi đồng thời qua Telegram",
        width=32,
        height=14,
        bg="#F8FAFC",
        fg="#475569",
        relief="solid",
        bd=1,
    )
    qr_canvas_lbl.grid(row=1, column=0, padx=(0, 18), pady=6, sticky="nw")

    qr_right = ttk.Frame(tab_zalo_qr, style="Card.TFrame")
    qr_right.grid(row=1, column=1, sticky="nsew", pady=6)
    qr_status_var = tk.StringVar(value="Chưa khởi tạo phiên quét mã QR.")
    qr_tg_var = tk.StringVar(value="Mã QR sẽ được tạo trực tiếp qua Gateway RPC (~5 giây) và gửi thẳng vào Telegram Owner.")
    ttk.Label(qr_right, textvariable=qr_status_var, font=font_bold, wraplength=440).pack(anchor="w", pady=(0, 8))
    ttk.Label(qr_right, textvariable=qr_tg_var, style="Hint.TLabel", wraplength=440, padding=10).pack(
        fill="x", pady=(0, 12)
    )
    ttk.Label(
        qr_right,
        text=(
            "Hướng dẫn:\n"
            "1. Mở ứng dụng Zalo trên điện thoại (hoặc mở ảnh gửi trong Telegram).\n"
            "2. Chọn biểu tượng Quét mã QR và bấm Đăng nhập.\n"
            "3. Phần mềm sẽ tự động xác nhận ngay khi kết nối thành công!"
        ),
        wraplength=440,
    ).pack(anchor="w", pady=(0, 14))

    def stop_qr_session():
        nonlocal qr_proc, qr_temp_dir
        if qr_proc and qr_proc.poll() is None:
            try:
                qr_proc.terminate()
            except OSError:
                pass
        qr_proc = None
        if qr_temp_dir and qr_temp_dir.exists():
            shutil.rmtree(qr_temp_dir, ignore_errors=True)
        qr_temp_dir = None

    def start_qr_session():
        nonlocal qr_proc, qr_temp_dir
        stop_qr_session()
        inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
        if not inst_root:
            messagebox.showwarning("Chưa cài đặt", "Hãy hoàn tất cài đặt Em Trợ Lý trước khi quét QR Zalo.")
            return
        node_bin = find_node_binary()
        bridge_mjs = source / "windows-installer/zalo-qr-session.mjs"
        if not node_bin or not bridge_mjs.is_file():
            messagebox.showwarning("Thiếu thành phần", "Không tìm thấy Node.js hoặc công cụ tạo mã QR (zalo-qr-session.mjs).")
            return
        qr_temp_dir = Path(tempfile.mkdtemp(prefix="emtroly-unix-zaloqr-"))
        os.chmod(qr_temp_dir, 0o700)
        state_file = qr_temp_dir / "state.json"
        png_file = qr_temp_dir / "qr.png"
        qr_photo_ref["mtime"] = 0.0
        qr_canvas_lbl.configure(image="", text="Đang tạo mã QR Zalo (~5 giây)...")
        qr_status_var.set("Đang khởi tạo mã QR từ Gateway và gửi vào Telegram Owner...")

        owner_target = variables["qr_owner_id"].get().strip() or (
            variables["owner_ids"].get().split(",")[0].strip() if variables["owner_ids"].get().strip() else ""
        )
        cmd = [
            str(node_bin),
            str(bridge_mjs),
            "--root",
            str(inst_root),
            "--state-file",
            str(state_file),
            "--qr-out",
            str(png_file),
            "--force",
            "--timeout-seconds",
            "160",
        ]
        if re.fullmatch(r"[1-9][0-9]*", owner_target):
            cmd.extend(["--owner-id", owner_target])
        qr_env = python_exec.restore_library_path(os.environ.copy())
        qr_proc = subprocess.Popen(cmd, cwd=str(inst_root), env=qr_env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def _watch_qr(local_dir: Path, st_path: Path, img_path: Path, proc_ref: subprocess.Popen):
            while proc_ref.poll() is None and local_dir.exists():
                if st_path.is_file():
                    try:
                        st = json.loads(st_path.read_text(encoding="utf-8"))
                        qr_events.put(("state", (st, img_path)))
                        if st.get("connected") is True:
                            break
                    except Exception:
                        pass
                time.sleep(0.5)
            if st_path.is_file():
                try:
                    qr_events.put(("state", (json.loads(st_path.read_text(encoding="utf-8")), img_path)))
                except Exception:
                    pass
            qr_events.put(("done", proc_ref.returncode))

        threading.Thread(target=_watch_qr, args=(qr_temp_dir, state_file, png_file, qr_proc), daemon=True).start()

    qr_btns = ttk.Frame(qr_right, style="Card.TFrame")
    qr_btns.pack(anchor="w")
    ttk.Button(qr_btns, text="Tạo & Gửi mã QR Zalo", style="Primary.TButton", command=start_qr_session).pack(
        side="left", padx=(0, 8)
    )
    ttk.Button(qr_btns, text="Dừng phiên QR", style="Secondary.TButton", command=stop_qr_session).pack(side="left")

    # =========================================================================
    # TAB 4: CODEX CLI WORKSPACE & MANUAL AUTO-HEAL
    # =========================================================================
    tab_codex.columnconfigure(1, weight=1)
    tab_codex.rowconfigure(6, weight=1)

    ttk.Label(tab_codex, text="Ra lệnh & chỉnh sửa nhanh bằng Codex CLI", style="Section.TLabel").grid(
        row=0, column=0, sticky="w", pady=(0, 10)
    )
    codex_status_var = tk.StringVar()
    codex_status_lbl = ttk.Label(tab_codex, textvariable=codex_status_var, style="StatusOk.TLabel")
    codex_status_lbl.grid(row=0, column=1, columnspan=2, sticky="e", pady=(0, 10))

    ttk.Label(tab_codex, text="Thư mục cần sửa:").grid(row=1, column=0, sticky="w", padx=(0, 10), pady=4)
    codex_dir_var = tk.StringVar(value=default_workspace_dir())
    ttk.Entry(tab_codex, textvariable=codex_dir_var).grid(row=1, column=1, sticky="ew", pady=4)

    def choose_codex_dir():
        chosen = filedialog.askdirectory(initialdir=codex_dir_var.get() or str(Path.home()))
        if chosen:
            codex_dir_var.set(chosen)

    ttk.Button(tab_codex, text="Chọn thư mục...", style="Secondary.TButton", command=choose_codex_dir).grid(
        row=1, column=2, sticky="e", padx=(8, 0), pady=4
    )

    preset_frame = ttk.Frame(tab_codex, style="Card.TFrame")
    preset_frame.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 6))
    ttk.Label(preset_frame, text="Gợi ý nhanh:").pack(side="left", padx=(0, 8))

    prompt_text = tk.Text(
        tab_codex,
        height=4,
        font=font_regular,
        bg="#FFFFFF",
        fg="#0F172A",
        relief="solid",
        bd=1,
        padx=8,
        pady=6,
        wrap="word",
    )

    def set_preset(template):
        prompt_text.delete("1.0", "end")
        prompt_text.insert("1.0", template)
        prompt_text.focus_set()

    ttk.Button(
        preset_frame,
        text="Sửa cấu hình trợ lý",
        style="Secondary.TButton",
        command=lambda: set_preset("Hãy kiểm tra và chỉnh sửa cấu hình trong thư mục này theo yêu cầu: "),
    ).pack(side="left", padx=(0, 6))
    ttk.Button(
        preset_frame,
        text="Sửa nội dung / kỹ năng",
        style="Secondary.TButton",
        command=lambda: set_preset("Hãy chỉnh sửa nội dung hướng dẫn / kỹ năng theo yêu cầu sau: "),
    ).pack(side="left", padx=(0, 6))
    ttk.Button(
        preset_frame,
        text="Tự tìm & sửa lỗi",
        style="Secondary.TButton",
        command=lambda: set_preset(
            "Hãy kiểm tra toàn bộ cấu hình, trạng thái Gateway và plugin Zalo trong thư mục này; nếu có lỗi thì sửa trực tiếp và tóm tắt dễ hiểu."
        ),
    ).pack(side="left")

    ttk.Label(tab_codex, text="Nhập yêu cầu chỉnh sửa (bằng tiếng Việt tự nhiên):", font=font_bold).grid(
        row=3, column=0, columnspan=3, sticky="w", pady=(6, 4)
    )
    prompt_text.grid(row=4, column=0, columnspan=3, sticky="ew")

    action_bar = ttk.Frame(tab_codex, style="Card.TFrame")
    action_bar.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(10, 8))
    allow_write_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(
        action_bar,
        text="Cho phép Codex tự động sửa tệp trong thư mục này",
        variable=allow_write_var,
    ).pack(side="left")

    output_text = tk.Text(
        tab_codex,
        height=9,
        font=font_regular,
        bg="#F8FAFC",
        fg="#0F172A",
        relief="solid",
        bd=1,
        padx=10,
        pady=8,
        wrap="word",
        state="normal",
    )
    guide_message = (
        "Hướng dẫn sử dụng đơn giản:\n"
        "1. Chọn thư mục bạn muốn chỉnh sửa.\n"
        "2. Nhập yêu cầu bằng tiếng Việt ở ô phía trên.\n"
        "3. Bấm 'Thực hiện bằng Codex' để Codex CLI tự động đọc và sửa tệp giúp bạn.\n"
    )
    output_text.insert("1.0", guide_message)
    output_text.configure(state="disabled")
    output_text.grid(row=6, column=0, columnspan=3, sticky="nsew", pady=(4, 0))

    def append_codex_output(text):
        output_text.configure(state="normal")
        output_text.insert("end", text)
        output_text.see("end")
        output_text.configure(state="disabled")

    def clear_codex_output(initial=""):
        output_text.configure(state="normal")
        output_text.delete("1.0", "end")
        if initial:
            output_text.insert("1.0", initial)
        output_text.configure(state="disabled")

    def refresh_codex_state():
        found = find_codex_binary()
        if found:
            codex_status_var.set("● Sẵn sàng · Codex CLI")
            codex_status_lbl.configure(style="StatusOk.TLabel")
            if not codex_busy:
                run_codex_btn.state(["!disabled"])
        else:
            codex_status_var.set("○ Sẽ tự động cài Codex CLI ở Bước 2 khi bắt đầu cài đặt")
            codex_status_lbl.configure(style="StatusWarn.TLabel")
            run_codex_btn.state(["disabled"])
        stop_codex_btn.state(["!disabled"] if codex_busy else ["disabled"])
        return found

    def stop_codex():
        nonlocal codex_proc
        if codex_proc and codex_proc.poll() is None:
            try:
                codex_proc.terminate()
            except OSError:
                pass

    def run_codex():
        nonlocal codex_busy, codex_proc
        if codex_busy:
            return
        binary = refresh_codex_state()
        if not binary:
            messagebox.showwarning("Thiếu Codex CLI", "Chưa tìm thấy Codex CLI trên máy.")
            return
        workspace = Path(codex_dir_var.get().strip()).expanduser()
        if not workspace.is_dir():
            messagebox.showwarning("Thư mục không hợp lệ", "Hãy chọn thư mục cần chỉnh sửa hợp lệ.")
            return
        prompt_value = prompt_text.get("1.0", "end").strip()
        if not prompt_value:
            messagebox.showwarning("Thiếu yêu cầu", "Hãy nhập nội dung bạn muốn Codex thực hiện.")
            return

        codex_busy = True
        clear_codex_output(f"Đang gửi yêu cầu tới Codex CLI...\nThư mục: {workspace}\n" + "-" * 56 + "\n")
        refresh_codex_state()
        allow_write = allow_write_var.get()
        api_key = variables["ai_api_key"].get().strip() or license_gate.get_saved_license_key()
        selected_model = variables["model"].get().strip()
        selected_url = variables["base_url"].get().strip().rstrip("/")

        def worker():
            nonlocal codex_proc
            temp_home = None
            try:
                env = dict(os.environ, NO_COLOR="1", PYTHONUTF8="1")
                node_b = find_node_binary()
                if node_b:
                    env["PATH"] = str(node_b.parent) + os.pathsep + env.get("PATH", "")
                for key in ("ELECTRON_RUN_AS_NODE", "VSCODE_IPC_HOOK_CLI", "NODE_OPTIONS", "VSCODE_DEV"):
                    env.pop(key, None)
                em_codex_home = codex_setup.codex_home_dir()
                if (em_codex_home / "auth.json").is_file() and (em_codex_home / "config.toml").is_file():
                    env["CODEX_HOME"] = str(em_codex_home)
                    env.pop("OPENAI_API_KEY", None)
                elif api_key:
                    temp_home = Path(tempfile.mkdtemp(prefix="emtroly-codex-"))
                    os.chmod(temp_home, 0o700)
                    (temp_home / "config.toml").write_text(
                        f'model_provider = "router"\nmodel = "{selected_model or "gpt-6.2-sol"}"\n'
                        'model_context_window = 272000\nmodel_auto_compact_token_limit = 200000\n'
                        'cli_auth_credentials_store = "file"\n\n'
                        '[model_providers.router]\nname = "router"\n'
                        f'base_url = "{selected_url or "https://codex.anhlaptrinh.vn/v1"}"\n'
                        'wire_api = "responses"\nrequires_openai_auth = true\n',
                        encoding="utf-8",
                    )
                    (temp_home / "auth.json").write_text(
                        json.dumps({"OPENAI_API_KEY": api_key}),
                        encoding="utf-8",
                    )
                    env["CODEX_HOME"] = str(temp_home)
                    env.pop("OPENAI_API_KEY", None)

                sandbox = "workspace-write" if allow_write else "read-only"
                cmd = [
                    str(binary),
                    "exec",
                    "--skip-git-repo-check",
                    "--color",
                    "never",
                    "--sandbox",
                    sandbox,
                    "-C",
                    str(workspace),
                    "-",
                ]
                env = python_exec.restore_library_path(env)
                codex_proc = subprocess.Popen(
                    cmd,
                    cwd=str(workspace),
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
                assert codex_proc.stdin is not None
                codex_proc.stdin.write(prompt_value + "\n")
                codex_proc.stdin.close()
                assert codex_proc.stdout is not None
                for line in codex_proc.stdout:
                    codex_events.put(("line", strip_ansi(line, api_key)))
                code = codex_proc.wait()
                codex_events.put(("done", code))
            except Exception as exc:
                codex_events.put(("line", f"\nKhông thể chạy Codex CLI: {strip_ansi(str(exc), api_key)}\n"))
                codex_events.put(("done", 1))
            finally:
                codex_proc = None
                if temp_home and temp_home.exists():
                    shutil.rmtree(temp_home, ignore_errors=True)

        threading.Thread(target=worker, daemon=True).start()

    ttk.Button(
        action_bar,
        text="Xóa kết quả",
        style="Secondary.TButton",
        command=lambda: clear_codex_output(guide_message),
    ).pack(side="right")
    stop_codex_btn = ttk.Button(action_bar, text="Dừng", style="Secondary.TButton", command=stop_codex)
    stop_codex_btn.pack(side="right", padx=(6, 6))
    run_codex_btn = ttk.Button(action_bar, text="Thực hiện bằng Codex", style="Primary.TButton", command=run_codex)
    run_codex_btn.pack(side="right")

    def on_tab_changed(_event=None):
        cur_tab = notebook.select()
        on_codex = cur_tab == str(tab_codex)
        has_inst = bool(find_installed_instance_root() or license_gate.is_assumed_installed())
        back_lbl = "← Về Tổng quan" if has_inst else "← Về phần Cài đặt"
        quick_btn.configure(text=back_lbl if on_codex else "Mở Codex CLI")
        if cur_tab == str(tab_dashboard):
            refresh_unix_dashboard()
        if on_codex:
            refresh_codex_state()
        if cur_tab == str(tab_modular):
            refresh_modular_status()
        if cur_tab == str(tab_store):
            refresh_store_view()

    notebook.bind("<<NotebookTabChanged>>", on_tab_changed)

    # =========================================================================
    # TAB MODULAR: MANUAL STEP-BY-STEP COMPONENT INSTALLATION
    # =========================================================================
    tab_modular.columnconfigure(1, weight=1)
    ttk.Label(
        tab_modular,
        text="Cài đặt từng phần thủ công (Chọn lẻ từng công cụ hoặc tích nhiều phần)",
        style="Section.TLabel",
    ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))
    ttk.Label(
        tab_modular,
        text="Phần 1, 2, 3 dùng trực tiếp Khóa bản quyền codex.anhlaptrinh.vn (không cần nhập Telegram). Phần 4 sử dụng thông tin Telegram ở Tab 1.",
        style="HeaderSub.TLabel",
        wraplength=760,
    ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 10))

    mod_checks = {
        "codex-cli": tk.BooleanVar(value=True),
        "antigravity-ide": tk.BooleanVar(value=False),
        "codex-extension": tk.BooleanVar(value=False),
        "openclaw": tk.BooleanVar(value=False),
    }
    mod_status_vars = {
        "codex-cli": tk.StringVar(value="Đang kiểm tra..."),
        "antigravity-ide": tk.StringVar(value="Đang kiểm tra..."),
        "codex-extension": tk.StringVar(value="Đang kiểm tra..."),
        "openclaw": tk.StringVar(value="Đang kiểm tra..."),
    }
    mod_specs = [
        ("codex-cli", "1. Codex CLI chuẩn (codex)", "Cài đặt và cấu hình lệnh codex chuẩn codex.anhlaptrinh.vn/v1 (~20 giây, không cần Telegram)."),
        ("antigravity-ide", "2. Antigravity IDE chuẩn trên máy", "Kiểm tra Antigravity IDE chuẩn hệ điều hành, gỡ quarantine macOS (không cô lập riêng)."),
        ("codex-extension", "3. Codex Extension trong Antigravity", "Cài tiện ích openai.chatgpt trực tiếp vào Antigravity IDE chuẩn trên máy."),
        ("openclaw", "4. Em Trợ Lý (OpenClaw & Zalo tùy chọn)", f"Cài Node.js, Python, FFmpeg, OpenClaw {runner.runtime.OPENCLAW_VERSION} & Gateway (cần điền Telegram ở Tab 1)."),
    ]
    mod_single_btns = {}
    mod_installed_flags = {}

    def refresh_modular_status():
        try:
            member_val = variables["member"].get().strip() or "emtroly"
            st_map = codex_setup.get_modular_status(preferred_member=member_val)
            inst_root = find_installed_instance_root(member_val)
            oc_ver = runner.get_openclaw_version_info(inst_root, source) if inst_root else {}
            oc_btn_lbl = (
                f"Cập nhật v{oc_ver.get('target_version', '')}"
                if oc_ver.get("needs_upgrade")
                else "Cập nhật"
            )
            mapping = {
                "codex-cli": (st_map["codex_cli"], "Cập nhật"),
                "antigravity-ide": (st_map["antigravity_ide"], "Cập nhật"),
                "codex-extension": (st_map["codex_extension"], "Cập nhật"),
                "openclaw": (st_map["openclaw"], oc_btn_lbl),
            }
            for comp_id, (info, installed_lbl) in mapping.items():
                mod_installed_flags[comp_id] = bool(info["installed"])
                prefix = "✓ " if info["installed"] else "○ "
                detail_txt = info["detail"]
                if comp_id == "openclaw" and oc_ver.get("needs_upgrade"):
                    detail_txt = f"Đang dùng v{oc_ver.get('installed_version')} · Có bản mới v{oc_ver.get('target_version')}"
                mod_status_vars[comp_id].set(prefix + detail_txt)
                if comp_id in mod_single_btns:
                    mod_single_btns[comp_id].configure(text=installed_lbl if info["installed"] else "Cài đặt")
        except Exception:
            pass

    def start_modular_components(selected_list, force_reinstall: bool = False):
        nonlocal busy
        if busy:
            return
        if not selected_list:
            messagebox.showwarning("Chưa chọn thành phần", "Hãy tích chọn ít nhất 1 thành phần để cài đặt / cập nhật.")
            return
        if "codex-extension" in selected_list and "antigravity-ide" not in selected_list:
            st_now = codex_setup.get_modular_status()
            if not st_now["antigravity_ide"]["installed"]:
                if messagebox.askyesno(
                    "Cần Antigravity IDE trước",
                    "Máy chưa cấu hình Antigravity IDE (Phần 2). Bạn có muốn kiểm tra/chuẩn bị Phần 2 trước rồi cài luôn Codex Extension không?",
                ):
                    selected_list = ["antigravity-ide", *selected_list]
                else:
                    return
        vals = collect_form_values()
        if not vals.get("ai_api_key"):
            vals["ai_api_key"] = license_gate.get_saved_license_key()
        if "openclaw" in selected_list and not consent.get():
            if not messagebox.askyesno(
                "Xác nhận Full Exec cho OpenClaw",
                "Cài đặt Phần 4 (OpenClaw — Gateway Token mặc định: emtroly, Telegram tùy chọn) sẽ cấp quyền Full Exec cho trợ lý. Bạn đồng ý tiếp tục?",
            ):
                return
            consent.set(True)
            vals["accept_full_access"] = True

        busy = True
        button.state(["disabled"])
        mod_run_selected_btn.state(["disabled"])
        for b_ref in mod_single_btns.values():
            b_ref.state(["disabled"])
        exit_btn.configure(text="Dừng & Thoát")
        friendly_mod = {
            "codex-cli": "1. Codex CLI",
            "antigravity-ide": "2. Antigravity IDE",
            "codex-extension": "3. Codex Extension",
            "openclaw": "4. OpenClaw",
        }
        active_titles = [friendly_mod.get(c, c) for c in selected_list]
        for ck, s_btn in mod_single_btns.items():
            if ck in selected_list:
                mod_status_vars[ck].set("⟳ Đang chờ xử lý...")
                s_btn.configure(text="Đang chạy...")
        mod_progress_bar.configure(mode="indeterminate")
        mod_progress_bar.start(14)
        mod_progress_var.set("Đang xử lý riêng: " + " · ".join(active_titles) + "...")

        def _mod_worker():
            try:
                res = runner.install_components(
                    selected_list,
                    vals,
                    source,
                    progress=lambda msg: events.put(("mod_progress", msg)),
                    force_reinstall=force_reinstall,
                )
                events.put(("mod_success", res))
            except Exception as exc:
                err_txt = codex_setup.scrub_secrets(str(exc), (vals.get("telegram_token"), vals.get("ai_api_key")))
                events.put(("mod_failure", err_txt))

        threading.Thread(target=_mod_worker, daemon=True).start()

    for idx_m, (comp_key, comp_title, comp_desc) in enumerate(mod_specs, start=2):
        row_frame = tk.Frame(tab_modular, bg="#F8FAFC", bd=1, relief="solid", padx=12, pady=9)
        row_frame.grid(row=idx_m, column=0, columnspan=3, sticky="ew", pady=4)
        row_frame.columnconfigure(1, weight=1)
        ttk.Checkbutton(row_frame, variable=mod_checks[comp_key]).grid(row=0, column=0, rowspan=2, padx=(0, 10), sticky="nw")
        ttk.Label(row_frame, text=comp_title, font=font_bold, background="#F8FAFC").grid(row=0, column=1, sticky="w")
        ttk.Label(row_frame, textvariable=mod_status_vars[comp_key], font=font_hint, foreground="#1D4ED8", background="#F8FAFC").grid(
            row=0, column=2, padx=(8, 10), sticky="e"
        )
        ttk.Label(row_frame, text=comp_desc, font=font_hint, foreground="#475569", background="#F8FAFC", wraplength=540).grid(
            row=1, column=1, columnspan=2, sticky="w", pady=(2, 0)
        )
        single_b = ttk.Button(
            row_frame,
            text="Cài phần này",
            width=18,
            style="Secondary.TButton",
            command=lambda k=comp_key: start_modular_components([k], force_reinstall=bool(mod_installed_flags.get(k))),
        )
        single_b.grid(row=0, column=3, rowspan=2, sticky="e")
        mod_single_btns[comp_key] = single_b

    mod_progress_var = tk.StringVar(value="Mẹo: Tích chọn các phần bạn cần hoặc bấm 'Cài đặt' / 'Cập nhật' ở từng dòng.")
    ttk.Label(tab_modular, textvariable=mod_progress_var, style="Hint.TLabel", wraplength=760, padding=(10, 8, 10, 2)).grid(
        row=6, column=0, columnspan=3, sticky="ew", pady=(8, 2)
    )
    mod_progress_bar = ttk.Progressbar(tab_modular, orient="horizontal", mode="determinate", maximum=100, value=0)
    mod_progress_bar.grid(row=7, column=0, columnspan=3, sticky="ew", padx=10, pady=(2, 8))
    mod_footer = ttk.Frame(tab_modular, style="Card.TFrame")
    mod_footer.grid(row=8, column=0, columnspan=3, sticky="ew")
    ttk.Button(mod_footer, text="Làm mới trạng thái", style="Secondary.TButton", command=refresh_modular_status).pack(side="left")
    mod_run_selected_btn = ttk.Button(
        mod_footer,
        text="Cài / Cập nhật các phần đã chọn",
        style="Primary.TButton",
        command=lambda: (
            lambda picked_list: start_modular_components(
                picked_list,
                force_reinstall=bool(picked_list and all(mod_installed_flags.get(x) for x in picked_list)),
            )
        )([k for k, v in mod_checks.items() if v.get()]),
    )
    mod_run_selected_btn.pack(side="right")

    # =========================================================================
    # TAB STORE: EXTENSIBLE APP CATALOG (Driven by profiles/apps-catalog.json)
    # =========================================================================
    tab_store.columnconfigure(0, weight=1)
    tab_store.rowconfigure(3, weight=1)

    store_hdr = ttk.Frame(tab_store, style="Card.TFrame")
    store_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 8))
    store_hdr.columnconfigure(0, weight=1)
    ttk.Label(store_hdr, text="Kho ứng dụng mở rộng", style="Section.TLabel").grid(row=0, column=0, sticky="w")
    ttk.Button(
        store_hdr,
        text="⚡ Kho Skill (1 chạm)",
        style="Primary.TButton",
        command=lambda: (store_active_cat.__setitem__("id", "skills"), refresh_store_view()),
    ).grid(row=0, column=1, sticky="e", padx=(8, 4))
    store_sync_gh_btn = ttk.Button(
        store_hdr,
        text="↻ Cập nhật Skill từ GitHub",
        style="Secondary.TButton",
        command=lambda: _sync_unix_skills_from_github(),
    )
    store_sync_gh_btn.grid(row=0, column=2, sticky="e", padx=(0, 4))
    store_search_var = tk.StringVar(value="")
    store_search_entry = ttk.Entry(store_hdr, textvariable=store_search_var, width=22)
    store_search_entry.grid(row=0, column=3, sticky="e", padx=(4, 6))
    ttk.Button(store_hdr, text="Làm mới", style="Secondary.TButton", command=lambda: refresh_store_view()).grid(
        row=0, column=4, sticky="e"
    )

    store_filter_bar = ttk.Frame(tab_store, style="Card.TFrame")
    store_filter_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
    store_combo_frame = tk.Frame(tab_store, bg="#EFF6FF", bd=1, relief="solid", padx=14, pady=10)
    store_combo_frame.grid(row=2, column=0, sticky="ew", pady=(0, 10))
    store_combo_frame.columnconfigure(0, weight=1)

    store_scroll_wrap = ttk.Frame(tab_store, style="Card.TFrame")
    store_scroll_wrap.grid(row=3, column=0, sticky="nsew")
    store_scroll_wrap.columnconfigure(0, weight=1)
    store_scroll_wrap.rowconfigure(0, weight=1)
    store_canvas = tk.Canvas(store_scroll_wrap, bg="#FFFFFF", highlightthickness=0, bd=0)
    store_scrollbar = ttk.Scrollbar(store_scroll_wrap, orient="vertical", command=store_canvas.yview)
    store_canvas.configure(yscrollcommand=store_scrollbar.set)
    store_canvas.grid(row=0, column=0, sticky="nsew")
    store_scrollbar.grid(row=0, column=1, sticky="ns")
    store_inner = ttk.Frame(store_canvas, style="Card.TFrame")
    store_inner.columnconfigure(0, weight=1)
    store_canvas_win = store_canvas.create_window((0, 0), window=store_inner, anchor="nw")
    store_inner.bind("<Configure>", lambda _e: store_canvas.configure(scrollregion=store_canvas.bbox("all")))
    store_canvas.bind("<Configure>", lambda e: store_canvas.itemconfigure(store_canvas_win, width=e.width))

    store_env_frame = tk.Frame(store_inner, bg="#FFFFFF", bd=1, relief="solid", padx=14, pady=12)
    store_env_frame.grid(row=0, column=0, sticky="ew", pady=(0, 10))
    store_env_frame.columnconfigure(0, weight=1)
    store_env_frame.grid_remove()

    store_cards_frame = ttk.Frame(store_inner, style="Card.TFrame")
    store_cards_frame.grid(row=1, column=0, sticky="nsew")
    store_cards_frame.columnconfigure(0, weight=1)
    store_cards_frame.columnconfigure(1, weight=1)

    store_active_cat = {"id": "all"}
    store_env_ctx = {"app": None, "loaded_names": [], "loaded_url_names": []}
    store_env_title_var = tk.StringVar(value="API Key & Base URL (.env)")
    store_env_path_var = tk.StringVar(value="")
    store_env_status_var = tk.StringVar(value="")
    store_env_show_var = tk.BooleanVar(value=False)
    store_env_name_vars = [tk.StringVar(value="") for _ in range(store_env.SLOT_COUNT)]
    store_env_val_vars = [tk.StringVar(value="") for _ in range(store_env.SLOT_COUNT)]
    store_env_hint_vars = [tk.StringVar(value=f"API Key {i + 1}") for i in range(store_env.SLOT_COUNT)]
    store_env_url_name_vars = [tk.StringVar(value="") for _ in range(store_env.SLOT_COUNT)]
    store_env_url_val_vars = [tk.StringVar(value="") for _ in range(store_env.SLOT_COUNT)]
    store_env_url_hint_vars = [tk.StringVar(value=f"Base URL {i + 1}") for i in range(store_env.SLOT_COUNT)]
    store_env_val_entries = []

    def _current_store_member():
        return variables["member"].get().strip() or "emtroly"

    def _open_store_env_folder():
        raw_p = store_env_path_var.get().strip()
        if not raw_p:
            return
        folder = Path(raw_p).parent
        try:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            elif sys.platform.startswith("win"):
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as exc:
            messagebox.showerror("Không thể mở thư mục", f"Không mở được {folder}: {exc}")

    def _toggle_store_env_reveal(*_args):
        mask = "" if store_env_show_var.get() else "*"
        for ent in store_env_val_entries:
            ent.configure(show=mask)

    def _close_store_env_editor():
        store_env_ctx["app"] = None
        store_env_ctx["loaded_names"] = []
        store_env_ctx["loaded_url_names"] = []
        store_env_frame.grid_remove()

    def open_store_env_editor(app_item):
        if not app_item:
            return
        store_env_ctx["app"] = app_item
        state = store_env.read_app_env_state(app_item, preferred_member=_current_store_member())
        store_env_ctx["loaded_names"] = list(state["loaded_slot_names"])
        store_env_ctx["loaded_url_names"] = list(state["loaded_url_slot_names"])
        store_env_title_var.set(f"API Key & Base URL (.env) · {app_item.get('name', app_item.get('id', ''))}")
        store_env_path_var.set(str(state["env_path"]))
        for idx, slot in enumerate(state["slots"]):
            store_env_hint_vars[idx].set(str(slot["label"]))
            store_env_name_vars[idx].set(str(slot["key_name"]))
            store_env_val_vars[idx].set(str(slot["key_value"]))
        for idx, uslot in enumerate(state["url_slots"]):
            store_env_url_hint_vars[idx].set(str(uslot["label"]))
            store_env_url_name_vars[idx].set(str(uslot["key_name"]))
            store_env_url_val_vars[idx].set(str(uslot["key_value"]))
        _toggle_store_env_reveal()
        if state["exists"]:
            store_env_status_var.set(
                f"Đã nạp từ .env ({state['configured_count']}/6 API Key, {state['configured_url_count']}/6 Base URL). Có thể sửa tên biến hoặc thay đổi giá trị rồi bấm Lưu."
            )
            store_env_status_lbl.configure(foreground="#047857")
        else:
            store_env_status_var.set(
                "Chưa có tệp .env. Nhập API Key hoặc Base URL cần dùng (không bắt buộc điền đủ) rồi bấm Lưu để tự động tạo tệp .env."
            )
            store_env_status_lbl.configure(foreground="#2563EB")
        store_env_frame.grid()
        try:
            store_canvas.yview_moveto(0.0)
        except Exception:
            pass

    def _clear_store_env_slot(slot_idx, is_url=False):
        target_vars = store_env_url_val_vars if is_url else store_env_val_vars
        kind_lbl = "Base URL" if is_url else "API Key"
        if 0 <= slot_idx < len(target_vars):
            target_vars[slot_idx].set("")
            store_env_status_lbl.configure(foreground="#B45309")
            store_env_status_var.set(f"Đã xóa {kind_lbl} dòng số {slot_idx + 1}. Bấm 'Lưu & Cập nhật (.env)' để ghi vào tệp .env.")

    def _save_store_env_slots():
        app_item = store_env_ctx.get("app")
        if not app_item:
            return
        payload = [
            {"key_name": store_env_name_vars[i].get(), "key_value": store_env_val_vars[i].get()}
            for i in range(store_env.SLOT_COUNT)
        ]
        url_payload = [
            {"key_name": store_env_url_name_vars[i].get(), "key_value": store_env_url_val_vars[i].get()}
            for i in range(store_env.SLOT_COUNT)
        ]
        try:
            saved = store_env.save_app_env_slots(
                app_item,
                payload,
                previous_slot_names=store_env_ctx.get("loaded_names") or [],
                url_slots=url_payload,
                previous_url_slot_names=store_env_ctx.get("loaded_url_names") or [],
                preferred_member=_current_store_member(),
            )
        except ValueError as exc:
            store_env_status_lbl.configure(foreground="#B91C1C")
            store_env_status_var.set(f"Không thể lưu: {exc}")
            messagebox.showerror("Dữ liệu .env chưa hợp lệ", str(exc))
            return
        except Exception as exc:
            store_env_status_lbl.configure(foreground="#B91C1C")
            store_env_status_var.set(f"Lỗi khi ghi .env: {exc}")
            messagebox.showerror("Không thể lưu .env", str(exc))
            return

        store_env_ctx["loaded_names"] = list(saved["loaded_slot_names"])
        store_env_ctx["loaded_url_names"] = list(saved["loaded_url_slot_names"])
        store_env_path_var.set(str(saved["env_path"]))
        for idx, slot in enumerate(saved["slots"]):
            store_env_name_vars[idx].set(str(slot["key_name"]))
            store_env_val_vars[idx].set(str(slot["key_value"]))
        for idx, uslot in enumerate(saved["url_slots"]):
            store_env_url_name_vars[idx].set(str(uslot["key_name"]))
            store_env_url_val_vars[idx].set(str(uslot["key_value"]))
        store_env_status_lbl.configure(foreground="#047857")
        store_env_status_var.set(
            f"✓ Đã lưu {saved['configured_count']}/6 API Key và {saved['configured_url_count']}/6 Base URL vào {saved['env_path']}."
        )
        refresh_store_view()

    env_top = ttk.Frame(store_env_frame)
    env_top.grid(row=0, column=0, sticky="ew")
    env_top.columnconfigure(0, weight=1)
    ttk.Label(env_top, textvariable=store_env_title_var, font=font_bold, foreground="#0F172A", background="#FFFFFF").grid(
        row=0, column=0, sticky="w"
    )
    ttk.Button(env_top, text="Đóng", style="Secondary.TButton", command=_close_store_env_editor).grid(row=0, column=1, sticky="e")

    env_path_row = ttk.Frame(store_env_frame)
    env_path_row.grid(row=1, column=0, sticky="ew", pady=(6, 4))
    env_path_row.columnconfigure(1, weight=1)
    ttk.Label(env_path_row, text="Tệp .env:", font=font_hint, foreground="#475569", background="#FFFFFF").grid(
        row=0, column=0, sticky="w", padx=(0, 6)
    )
    ttk.Entry(env_path_row, textvariable=store_env_path_var, state="readonly").grid(row=0, column=1, sticky="ew", padx=(0, 6))
    ttk.Button(env_path_row, text="Mở thư mục", style="Secondary.TButton", command=_open_store_env_folder).grid(row=0, column=2, sticky="e")

    store_env_status_lbl = ttk.Label(store_env_frame, textvariable=store_env_status_var, font=font_hint, foreground="#2563EB", background="#FFFFFF", wraplength=640)
    store_env_status_lbl.grid(row=2, column=0, sticky="w", pady=(2, 6))

    env_hdr_row = ttk.Frame(store_env_frame)
    env_hdr_row.grid(row=3, column=0, sticky="ew", pady=(0, 4))
    env_hdr_row.columnconfigure(0, weight=1)
    ttk.Label(env_hdr_row, text="6 cặp Tên API Key & Mã API Key (lưu vào .env):", font=font_bold, foreground="#334155", background="#FFFFFF").grid(
        row=0, column=0, sticky="w"
    )
    ttk.Checkbutton(env_hdr_row, text="Hiện mã API Key", variable=store_env_show_var, command=_toggle_store_env_reveal).grid(
        row=0, column=1, sticky="e"
    )

    env_rows_frame = ttk.Frame(store_env_frame)
    env_rows_frame.grid(row=4, column=0, sticky="ew")
    env_rows_frame.columnconfigure(1, weight=1)
    for idx in range(store_env.SLOT_COUNT):
        base_r = idx * 2
        ttk.Label(env_rows_frame, textvariable=store_env_hint_vars[idx], font=font_hint, foreground="#64748B", background="#FFFFFF").grid(
            row=base_r, column=0, columnspan=3, sticky="w", pady=(4 if idx > 0 else 0, 1)
        )
        ttk.Entry(env_rows_frame, textvariable=store_env_name_vars[idx], width=24).grid(row=base_r + 1, column=0, sticky="ew", padx=(0, 6))
        val_ent = ttk.Entry(env_rows_frame, textvariable=store_env_val_vars[idx], show="*")
        val_ent.grid(row=base_r + 1, column=1, sticky="ew", padx=(0, 6))
        store_env_val_entries.append(val_ent)
        ttk.Button(env_rows_frame, text="Xóa", style="Secondary.TButton", command=lambda i=idx: _clear_store_env_slot(i, False)).grid(
            row=base_r + 1, column=2, sticky="e"
        )

    ttk.Separator(store_env_frame, orient="horizontal").grid(row=5, column=0, sticky="ew", pady=(10, 6))
    ttk.Label(store_env_frame, text="6 cặp Tên Base URL & Địa chỉ Endpoint (http:// hoặc https://):", font=font_bold, foreground="#334155", background="#FFFFFF").grid(
        row=6, column=0, sticky="w", pady=(0, 4)
    )
    env_url_rows_frame = ttk.Frame(store_env_frame)
    env_url_rows_frame.grid(row=7, column=0, sticky="ew")
    env_url_rows_frame.columnconfigure(1, weight=1)
    for idx in range(store_env.SLOT_COUNT):
        base_r = idx * 2
        ttk.Label(env_url_rows_frame, textvariable=store_env_url_hint_vars[idx], font=font_hint, foreground="#64748B", background="#FFFFFF").grid(
            row=base_r, column=0, columnspan=3, sticky="w", pady=(4 if idx > 0 else 0, 1)
        )
        ttk.Entry(env_url_rows_frame, textvariable=store_env_url_name_vars[idx], width=24).grid(row=base_r + 1, column=0, sticky="ew", padx=(0, 6))
        ttk.Entry(env_url_rows_frame, textvariable=store_env_url_val_vars[idx]).grid(row=base_r + 1, column=1, sticky="ew", padx=(0, 6))
        ttk.Button(env_url_rows_frame, text="Xóa", style="Secondary.TButton", command=lambda i=idx: _clear_store_env_slot(i, True)).grid(
            row=base_r + 1, column=2, sticky="e"
        )

    env_act_row = ttk.Frame(store_env_frame)
    env_act_row.grid(row=8, column=0, sticky="ew", pady=(10, 0))
    env_act_row.columnconfigure(1, weight=1)
    ttk.Button(
        env_act_row,
        text="Tải lại từ .env",
        style="Secondary.TButton",
        command=lambda: open_store_env_editor(store_env_ctx.get("app")),
    ).grid(row=0, column=0, sticky="w")
    ttk.Button(env_act_row, text="Lưu & Cập nhật (.env)", style="Primary.TButton", command=_save_store_env_slots).grid(
        row=0, column=2, sticky="e"
    )

    def load_store_catalog():
        for cand in (source / "profiles/apps-catalog.json", source / "apps-catalog.json"):
            if cand.is_file():
                try:
                    return json.loads(cand.read_text(encoding="utf-8"))
                except Exception:
                    return {}
        return {}

    def is_catalog_app_installed(app_item, st_map):
        act_type = (app_item.get("action_type") or "").strip().lower()
        if act_type == "modular":
            comps = [c.strip().lower() for c in (app_item.get("components") or []) if c]
            key_map = {
                "codex-cli": "codex_cli",
                "antigravity-ide": "antigravity_ide",
                "codex-extension": "codex_extension",
                "openclaw": "openclaw",
            }
            return bool(comps) and all(st_map.get(key_map.get(c, ""), {}).get("installed") for c in comps)
        if act_type in ("zalo-plugin",):
            inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
            return bool(inst_root and (inst_root / "workspace/skills/telegram-zalo-owner-login/SKILL.md").is_file())
        if act_type == "video-factory":
            inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
            if inst_root and (inst_root / "video-factory/make_reel.py").is_file():
                return True
            standalone_vf = Path.home() / ".local/share/installer_emtroly/apps/video-factory-ai/video-factory/make_reel.py"
            if standalone_vf.is_file():
                return True
        if act_type == "skill-pack":
            pack_id = (app_item.get("skill_pack_id") or app_item.get("id") or "").strip()
            return _is_unix_skill_pack_installed(pack_id)
        detect_path = (app_item.get("unix_detect_path") or app_item.get("detect_path") or "").strip()
        if detect_path:
            dp_norm = detect_path.replace("%USERPROFILE%", str(Path.home())).replace("\\", "/")
            if Path(os.path.expanduser(dp_norm)).exists():
                return True
        detect_cmd = (app_item.get("detect_command") or "").strip()
        if detect_cmd and shutil.which(detect_cmd):
            return True
        return False

    def _resolve_unix_store_python() -> list[str]:
        dep_root = Path.home() / ".local/share/installer_emtroly/dependencies"
        if dep_root.is_dir():
            for d in sorted(dep_root.glob("python*"), reverse=True):
                for py_cand in (d / "bin/python3.12", d / "bin/python3"):
                    if py_cand.is_file():
                        return [str(py_cand)]
        if not getattr(sys, "frozen", False) and Path(sys.executable).is_file():
            return [str(sys.executable)]
        for sys_py in ("python3.12", "python3"):
            found = shutil.which(sys_py)
            if found:
                if platform.system() == "Darwin" and found == "/usr/bin/python3":
                    try:
                        clt = subprocess.run(["xcode-select", "-p"], stdin=subprocess.DEVNULL, capture_output=True, timeout=4)
                        if clt.returncode != 0:
                            continue
                    except (OSError, subprocess.SubprocessError):
                        continue
                return [found]
        try:
            installed_py = python_runtime.install(dep_root.resolve())
            if installed_py and Path(installed_py).is_file():
                return [str(installed_py)]
        except Exception:
            pass
        return python_exec.command("")[:-1]

    def _build_unix_store_env(extra_pythonpath: str = "") -> dict[str, str]:
        env_copy = python_exec.restore_library_path(os.environ.copy())
        dep_root = Path.home() / ".local/share/installer_emtroly/dependencies"
        extra_bins: list[str] = []
        if dep_root.is_dir():
            for d in sorted(dep_root.iterdir(), reverse=True):
                if d.is_dir():
                    extra_bins.append(str(d / "bin" if (d / "bin").is_dir() else d))
        for p in (Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
            if p.is_dir():
                extra_bins.append(str(p))
        cur_path = env_copy.get("PATH", "")
        env_copy["PATH"] = os.pathsep.join([*extra_bins, *([cur_path] if cur_path else [])])
        env_copy["PYTHONUTF8"] = "1"
        if extra_pythonpath:
            env_copy["PYTHONPATH"] = extra_pythonpath
        return env_copy

    def _load_skill_packs_catalog() -> dict:
        for cand in (source / "profiles/customer-skill-packs.json", source / "customer-skill-packs.json"):
            if cand.is_file():
                try:
                    return json.loads(cand.read_text(encoding="utf-8-sig"))
                except Exception:
                    return {}
        return {}

    def _resolve_unix_skill_pack_skills(pack_id: str) -> tuple[dict, list[str]]:
        doc = _load_skill_packs_catalog()
        pack_map = {str(p.get("id")): p for p in (doc.get("packs") or []) if p.get("id")}
        if pack_id not in pack_map:
            return {}, []
        excluded = {str(x).strip() for x in (doc.get("internal_exclude") or []) if x}
        visited: set[str] = set()
        ordered: list[str] = []

        def _visit(pid: str) -> None:
            if pid not in pack_map or pid in visited:
                return
            visited.add(pid)
            for child in pack_map[pid].get("includes_packs") or []:
                _visit(str(child).strip())
            ordered.append(pid)

        _visit(pack_id)
        skills: list[str] = []
        for pid in ordered:
            for sk in pack_map[pid].get("skills") or []:
                s_name = str(sk).strip()
                if s_name and s_name not in excluded and s_name not in skills:
                    skills.append(s_name)
        return pack_map[pack_id], skills

    def _is_unix_skill_pack_installed(pack_id: str) -> bool:
        if not pack_id:
            return False
        _, skills = _resolve_unix_skill_pack_skills(pack_id)
        if not skills:
            return False
        inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
        if inst_root and (inst_root / "openclaw.json").is_file():
            ws = inst_root / "workspace/skills"
            return all((ws / sk / "SKILL.md").is_file() for sk in skills)
        receipt = Path.home() / ".local/share/installer_emtroly/skill-packs" / f"{pack_id}.json"
        if not receipt.is_file():
            return False
        codex_s = Path.home() / ".codex/skills"
        agy_s = Path.home() / ".agents/skills"
        return all((codex_s / sk / "SKILL.md").is_file() or (agy_s / sk / "SKILL.md").is_file() for sk in skills)

    def _show_unix_skill_pack_summary(pack_id: str, fallback_title: str = "") -> None:
        meta, skills = _resolve_unix_skill_pack_skills(pack_id)
        if not skills:
            messagebox.showinfo("Kho Skill", "Không đọc được danh sách kỹ năng của gói này.")
            return
        preview = ", ".join(skills[:18])
        if len(skills) > 18:
            preview += f", ... (+{len(skills) - 18} kỹ năng khác)"
        title = fallback_title or meta.get("name", pack_id)
        messagebox.showinfo(
            title,
            f"{meta.get('description', '')}\n\n"
            f"• Tổng cộng: {len(skills)} kỹ năng sạch\n"
            "• Đồng bộ tự động vào: Em Trợ Lý (workspace/skills), Codex CLI (~/.codex/skills) & Antigravity IDE (~/.agents/skills)\n\n"
            f"Danh sách tiêu biểu:\n{preview}",
        )

    def _apply_unix_skill_pack(pack_id: str, display_name: str = "") -> None:
        applier = source / "native/apply_skill_pack.py"
        if not applier.is_file():
            messagebox.showerror("Kho Skill", "Không tìm thấy tệp thực thi native/apply_skill_pack.py.")
            return
        inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
        py_prefix = _resolve_unix_store_python()
        extra_args = ["apply", "--pack", pack_id, "--json"]
        if inst_root:
            extra_args.extend(["--openclaw-root", str(inst_root)])
        if py_prefix == [sys.executable] and getattr(sys, "frozen", False):
            cmd = python_exec.command(applier, *extra_args)
        else:
            cmd = [*py_prefix, str(applier), *extra_args]
        try:
            proc = subprocess.run(cmd, env=_build_unix_store_env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            if proc.returncode != 0:
                raise RuntimeError((proc.stderr or proc.stdout or "").strip()[-400:])
            out = (proc.stdout or "").strip()
            data = json.loads(out[out.find("{"):]) if "{" in out else {}
            cnt = int(data.get("skill_count") or 0)
            refresh_store_view()
            messagebox.showinfo(
                "Đã áp dụng Kho Skill",
                f"✓ Đã áp dụng thành công {cnt} kỹ năng từ '{display_name or pack_id}' vào Em Trợ Lý, Codex CLI và Antigravity IDE!",
            )
        except Exception as exc:
            messagebox.showerror("Lỗi áp dụng Kho Skill", f"Không thể áp dụng gói '{pack_id}':\n{exc}")

    def _sync_unix_skills_from_github() -> None:
        applier = source / "native/apply_skill_pack.py"
        if not applier.is_file():
            messagebox.showerror("Kho Skill", "Không tìm thấy tệp thực thi native/apply_skill_pack.py.")
            return
        inst_root = find_installed_instance_root(variables["member"].get().strip() or "emtroly")
        py_prefix = _resolve_unix_store_python()
        extra_args = ["sync-github", "--apply-all", "--json"]
        if inst_root:
            extra_args.extend(["--openclaw-root", str(inst_root)])
        if py_prefix == [sys.executable] and getattr(sys, "frozen", False):
            cmd = python_exec.command(applier, *extra_args)
        else:
            cmd = [*py_prefix, str(applier), *extra_args]
        store_sync_gh_btn.configure(state="disabled", text="Đang tải từ GitHub...")

        def _worker() -> None:
            try:
                proc = subprocess.run(cmd, env=_build_unix_store_env(), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
                if proc.returncode != 0:
                    raise RuntimeError((proc.stderr or proc.stdout or "").strip()[-400:])
                out = (proc.stdout or "").strip()
                data = json.loads(out[out.find("{"):]) if "{" in out else {}
                ok, err_msg = True, ""
            except Exception as exc:
                data, ok, err_msg = {}, False, str(exc)

            def _done() -> None:
                store_sync_gh_btn.configure(state="normal", text="↻ Cập nhật Skill từ GitHub")
                refresh_store_view()
                if ok:
                    fetched = int(data.get("fetched_customer_skills") or 0)
                    total = int(data.get("skill_count") or 0)
                    new_list = list(data.get("new_discovered_skills") or [])
                    new_note = f"\n• Kỹ năng mới phát hiện ({len(new_list)}): {', '.join(new_list[:10])}" if new_list else ""
                    messagebox.showinfo(
                        "Cập nhật từ GitHub thành công",
                        f"✓ Đã kéo bản mới nhất từ GitHub (nhuanlaptrinh/skills)!\n\n"
                        f"• Đã tải & lọc sạch: {fetched} kỹ năng\n"
                        f"• Đang kích hoạt: {total} kỹ năng{new_note}\n"
                        "• Đã đồng bộ vào: Em Trợ Lý, Codex CLI & Antigravity IDE!",
                    )
                else:
                    messagebox.showerror("Không thể cập nhật từ GitHub", f"Kiểm tra kết nối mạng rồi thử lại:\n{err_msg}")

            window.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def open_video_app_telegram_dialog(app_item, installed, force_reinstall=False):
        app_id_val = str(app_item.get("id") or "")
        app_title = app_item.get("name", "Ứng dụng Video")
        rel_script = (app_item.get("unix_script") or app_item.get("install_script") or "").strip().replace("\\", "/")
        script_path = source / rel_script if rel_script else None
        if not (script_path and script_path.is_file()):
            messagebox.showerror("Không tìm thấy module", f"Không tìm thấy tệp khởi chạy: {rel_script}")
            return

        inst_root = store_env._find_existing_instance_root(Path.home(), preferred_member=_current_store_member())
        tg_rel = "phongbanai-video/telegram.json" if app_id_val == "mc-video" else "openmontage-video/telegram.json"
        saved_tg = {}
        if inst_root and (inst_root / tg_rel).is_file():
            try:
                saved_tg = json.loads((inst_root / tg_rel).read_text(encoding="utf-8-sig"))
            except Exception:
                saved_tg = {}

        dlg = tk.Toplevel(window)
        dlg.title(f"Cấu hình Telegram · {app_title}")
        dlg.configure(bg="#FFFFFF")
        dlg.transient(window)
        dlg.grab_set()
        dlg.geometry("620x420")

        mode_var = tk.StringVar(value=str(saved_tg.get("mode") or "existing_bot"))
        tok_var = tk.StringVar(value="")
        inherit_ids = bool(saved_tg.get("inherit_emtroly_ids", True))
        init_owners = "" if inherit_ids else ",".join(saved_tg.get("custom_owner_ids") or saved_tg.get("owner_ids") or [])
        init_groups = "" if inherit_ids else ",".join(saved_tg.get("custom_group_ids") or saved_tg.get("group_ids") or [])
        owner_var = tk.StringVar(value=init_owners)
        group_var = tk.StringVar(value=init_groups)

        frm = ttk.Frame(dlg, padding=18)
        frm.pack(fill="both", expand=True)
        frm.columnconfigure(0, weight=1)

        ttk.Label(frm, text=f"{'Cấu hình' if installed and not force_reinstall else 'Cài đặt'} {app_title}", font=font_bold).grid(row=0, column=0, sticky="w")
        ttk.Label(
            frm,
            text="Đặt Bot Telegram riêng, Owner ID riêng hoặc Group ID riêng (thành viên trong Group toàn quyền). Nếu để trống sẽ mặc định dùng của Em Trợ Lý.",
            style="Hint.TLabel",
            wraplength=570,
        ).grid(row=1, column=0, sticky="w", pady=(2, 12))

        m_frame = ttk.Frame(frm)
        m_frame.grid(row=2, column=0, sticky="w", pady=(0, 8))
        ttk.Radiobutton(m_frame, text="Mặc định dùng Bot Em Trợ Lý", variable=mode_var, value="existing_bot").pack(side="left", padx=(0, 14))
        ttk.Radiobutton(m_frame, text="Dùng Bot Telegram riêng", variable=mode_var, value="separate_bot").pack(side="left")

        ttk.Label(frm, text="Telegram Bot Token riêng (bỏ trống sẽ mặc định dùng Bot Em Trợ Lý):").grid(row=3, column=0, sticky="w")
        ttk.Entry(frm, textvariable=tok_var, show="*").grid(row=4, column=0, sticky="ew", pady=(2, 8))

        ttk.Label(frm, text="Telegram Owner ID riêng (tùy chọn — cách nhau dấu phẩy; bỏ trống dùng của Em Trợ Lý):").grid(row=5, column=0, sticky="w")
        ttk.Entry(frm, textvariable=owner_var).grid(row=6, column=0, sticky="ew", pady=(2, 8))

        ttk.Label(frm, text="Telegram Group ID riêng (tùy chọn, VD -1001234567890 — thành viên trong nhóm toàn quyền):").grid(row=7, column=0, sticky="w")
        ttk.Entry(frm, textvariable=group_var).grid(row=8, column=0, sticky="ew", pady=(2, 14))

        btn_row = ttk.Frame(frm)
        btn_row.grid(row=9, column=0, sticky="e")

        def _submit():
            raw_owners = [x.strip() for x in owner_var.get().replace(";", ",").split(",") if x.strip()]
            raw_groups = [x.strip() for x in group_var.get().replace(";", ",").split(",") if x.strip()]
            if any(not x.isdigit() or x.startswith("0") for x in raw_owners):
                messagebox.showerror("Owner ID không hợp lệ", "Telegram Owner ID phải là số nguyên dương.", parent=dlg)
                return
            if any(not (x.startswith("-") and x[1:].isdigit() and not x.startswith("-0")) for x in raw_groups):
                messagebox.showerror("Group ID không hợp lệ", "Telegram Group ID phải bắt đầu bằng dấu trừ, ví dụ -1001234567890.", parent=dlg)
                return

            import tempfile as _tf
            cfg_payload = {
                "mode": mode_var.get(),
                "bot_token": tok_var.get().strip(),
                "owner_ids": ",".join(raw_owners),
                "group_ids": ",".join(raw_groups),
            }
            fd, tmp_cfg = _tf.mkstemp(prefix="emtroly-vid-tg-", suffix=".json")
            os.close(fd)
            Path(tmp_cfg).write_text(json.dumps(cfg_payload, ensure_ascii=False), encoding="utf-8")
            try:
                os.chmod(tmp_cfg, 0o600)
            except OSError:
                pass
            dlg.destroy()

            extra_args = ["--no-open", "--telegram-config", tmp_cfg]
            if installed and force_reinstall:
                extra_args.append("--update")
            elif installed:
                extra_args.append("--configure-only")

            env_copy = _build_unix_store_env(str(script_path.parent))
            env_copy["EMTROLY_CALLER_SENDS_TG_NOTICE"] = "1"
            py_prefix = _resolve_unix_store_python()
            if py_prefix == [sys.executable] and getattr(sys, "frozen", False):
                command = python_exec.command(script_path, *extra_args)
            else:
                command = [*py_prefix, str(script_path), *extra_args]
            member_snap = _current_store_member()

            def _bg():
                try:
                    proc = subprocess.run(
                        command,
                        cwd=str(script_path.parent.parent),
                        env=env_copy,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=3600,
                    )
                    ok = proc.returncode == 0
                    detail = (proc.stderr or proc.stdout or "").strip()[-700:]
                except Exception as exc:
                    ok = False
                    detail = str(exc)
                finally:
                    Path(tmp_cfg).unlink(missing_ok=True)
                if ok:
                    try:
                        telegram.send_owner_install_notice(
                            target_type="app",
                            app_id=app_id_val,
                            app_name=app_title,
                            is_update=bool(installed),
                            preferred_member=member_snap,
                        )
                    except Exception:
                        pass

                def _done():
                    refresh_store_view()
                    if ok:
                        messagebox.showinfo(f"{app_title} · Hoàn tất", f"✓ Đã lưu cấu hình Telegram & cập nhật {app_title}!")
                    else:
                        messagebox.showerror(f"Lỗi {app_title}", f"Không thể hoàn tất {app_title}:\n\n{detail}")

                window.after(0, _done)

            threading.Thread(target=_bg, daemon=True).start()
            messagebox.showinfo(app_title, f"Đang áp dụng cấu hình cho {app_title} ở chế độ nền...")

        ttk.Button(btn_row, text="Đóng", style="Secondary.TButton", command=dlg.destroy).pack(side="right", padx=(6, 0))
        ttk.Button(
            btn_row,
            text="Lưu cấu hình & cập nhật" if installed else f"Cài {app_title}",
            style="Primary.TButton",
            command=_submit,
        ).pack(side="right")

    def invoke_store_app(app_item, installed, force_reinstall=False, configure_telegram=False):
        act_type = (app_item.get("action_type") or "coming_soon").strip().lower()
        if app_item.get("id") in ("mc-video", "openmontage-video") and (configure_telegram or not installed or force_reinstall):
            open_video_app_telegram_dialog(app_item, installed, force_reinstall=force_reinstall)
            return
        if act_type == "skill-pack":
            pack_id = (app_item.get("skill_pack_id") or app_item.get("id") or "").strip()
            if installed and not force_reinstall:
                _show_unix_skill_pack_summary(pack_id, app_item.get("name", ""))
            else:
                _apply_unix_skill_pack(pack_id, app_item.get("name", ""))
            return
        if act_type == "coming_soon":
            messagebox.showinfo(
                f"{app_item.get('name', 'Ứng dụng')} · Sắp ra mắt",
                app_item.get("note") or "Ứng dụng này đang được chuẩn bị cho bản cập nhật tiếp theo.",
            )
            return
        if installed and not force_reinstall:
            if app_item.get("open_view") in ("store-env", "social-publisher"):
                open_store_env_editor(app_item)
                return
            if app_item.get("open_view") == "codex":
                notebook.select(tab_codex)
                return
            if act_type == "zalo-plugin":
                notebook.select(tab_zalo_qr)
                return
        if act_type == "video-factory":
            vf_gui = source / "modules/video-factory-member/installer/app_gui.py"
            if vf_gui.is_file():
                py_prefix = _resolve_unix_store_python()
                env_vf = _build_unix_store_env(str(vf_gui.parent))
                if py_prefix == [sys.executable] and getattr(sys, "frozen", False):
                    cmd_vf = python_exec.command(vf_gui)
                else:
                    cmd_vf = [*py_prefix, str(vf_gui)]
                subprocess.Popen(cmd_vf, cwd=str(vf_gui.parent), env=env_vf)
            else:
                messagebox.showinfo(
                    "Xưởng Video AI",
                    "Hãy cấu hình API Key (.env) của Xưởng Video AI tại nút 'API Key & URL' bên cạnh.",
                )
            return
        if act_type == "modular":
            comps = [c for c in (app_item.get("components") or []) if c]
            if comps:
                notebook.select(tab_modular)
                start_modular_components(comps, force_reinstall=force_reinstall)
            return
        if act_type == "zalo-plugin":
            notebook.select(tab_zalo_qr)
            start_qr_session()
            return
        if act_type == "script":
            rel_script = (app_item.get("unix_script") or app_item.get("install_script") or "").strip().replace("\\", "/")
            script_path = source / rel_script if rel_script else None
            if script_path and script_path.is_file():
                env_copy = _build_unix_store_env(str(script_path.parent))
                supports_gh_update = app_item.get("id") in ("mc-video", "openmontage-video", "social-auto-publisher") or bool(app_item.get("update_source_repo"))
                extra_args: list[str] = []
                is_open_only = installed and not force_reinstall and app_item.get("id") in ("openmontage-video", "mc-video")
                if installed and force_reinstall and supports_gh_update:
                    extra_args.append("--update")
                elif is_open_only:
                    extra_args.append("--open-only")

                py_prefix = _resolve_unix_store_python()
                if py_prefix == [sys.executable] and getattr(sys, "frozen", False):
                    command = python_exec.command(script_path, *extra_args)
                else:
                    command = [*py_prefix, str(script_path), *extra_args]

                if is_open_only:
                    subprocess.Popen(command, cwd=str(script_path.parent.parent), env=env_copy)
                    return

                app_title = app_item.get("name", "Ứng dụng")
                app_id_val = str(app_item.get("id") or "")
                is_store_update = bool(installed and force_reinstall)
                env_copy["EMTROLY_CALLER_SENDS_TG_NOTICE"] = "1"
                member_snap = _current_store_member()

                def _run_store_script_bg():
                    try:
                        proc = subprocess.run(
                            command,
                            cwd=str(script_path.parent.parent),
                            env=env_copy,
                            stdin=subprocess.DEVNULL,
                            capture_output=True,
                            text=True,
                            encoding="utf-8",
                            errors="replace",
                            timeout=3600,
                        )
                        ok = proc.returncode == 0
                        detail = (proc.stderr or proc.stdout or "").strip()[-700:]
                    except Exception as exc:
                        ok = False
                        detail = str(exc)

                    if ok:
                        try:
                            telegram.send_owner_install_notice(
                                target_type="app",
                                app_id=app_id_val,
                                app_name=app_title,
                                is_update=is_store_update,
                                preferred_member=member_snap,
                            )
                        except Exception:
                            pass

                    def _on_done():
                        refresh_store_view()
                        if ok:
                            messagebox.showinfo(f"{app_title} · Hoàn tất", f"✓ Đã cài đặt / cập nhật hoàn tất {app_title}!")
                            if app_item.get("open_view") in ("store-env", "social-publisher") and not force_reinstall:
                                open_store_env_editor(app_item)
                        else:
                            messagebox.showerror(f"Lỗi cài đặt {app_title}", f"Không thể hoàn tất {app_title}:\n\n{detail}")

                    window.after(0, _on_done)

                threading.Thread(target=_run_store_script_bg, daemon=True).start()
                messagebox.showinfo(app_title, f"Đang cài đặt/cập nhật {app_title} ở chế độ nền. Hệ thống sẽ thông báo ngay khi hoàn tất!")
            else:
                messagebox.showerror("Không tìm thấy module", f"Không tìm thấy tệp khởi chạy: {rel_script}")

    def refresh_store_view(*_args):
        catalog = load_store_catalog()
        try:
            st_map = codex_setup.get_modular_status(preferred_member=variables["member"].get().strip() or "emtroly")
        except Exception:
            st_map = {}

        for w in store_filter_bar.winfo_children():
            w.destroy()
        apps = list(catalog.get("apps") or [])
        inst_states = {a.get("id"): is_catalog_app_installed(a, st_map) for a in apps}
        inst_total = sum(1 for v in inst_states.values() if v)
        for cat in catalog.get("categories") or [{"id": "all", "label": "Tất cả"}]:
            cid = cat.get("id", "all")
            lbl = cat.get("label", cid)
            if cid == "all":
                lbl = f"{lbl} ({len(apps)})"
            elif cid == "installed":
                lbl = f"{lbl} ({inst_total})"
            st_btn = "Primary.TButton" if store_active_cat["id"] == cid else "Secondary.TButton"
            ttk.Button(
                store_filter_bar,
                text=lbl,
                style=st_btn,
                command=lambda c=cid: (store_active_cat.__setitem__("id", c), refresh_store_view()),
            ).pack(side="left", padx=(0, 6))

        for w in store_combo_frame.winfo_children():
            w.destroy()
        combos = list(catalog.get("combos") or [])
        if combos:
            matched_cb = [c for c in combos if (c.get("category") == "skills") == (store_active_cat["id"] == "skills")]
            cb = matched_cb[0] if matched_cb else combos[0]
            cb_done = is_catalog_app_installed(cb, st_map)
            is_skill_cb = (cb.get("action_type") or "").strip().lower() == "skill-pack"
            ttk.Label(store_combo_frame, text=cb.get("name", "Gói Combo"), font=font_bold, foreground="#1E3A8A", background="#EFF6FF").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(store_combo_frame, text=cb.get("description", ""), font=font_hint, foreground="#2563EB", background="#EFF6FF", wraplength=580).grid(
                row=1, column=0, sticky="w", pady=(2, 0)
            )
            done_txt = "✓ Đã áp dụng trọn bộ" if is_skill_cb else "✓ Đã cài cả gói"
            ttk.Button(
                store_combo_frame,
                text=done_txt if cb_done else (cb.get("button_label") or "Cài cả gói"),
                style="Primary.TButton",
                command=(
                    (lambda item=cb: _apply_unix_skill_pack(item.get("skill_pack_id") or "skill-pack-all-customer", item.get("name", "")))
                    if is_skill_cb
                    else (lambda item=cb: (notebook.select(tab_modular), start_modular_components(list(item.get("components") or []))))
                ),
            ).grid(row=0, column=1, rowspan=2, sticky="e", padx=(12, 0))

        for w in store_cards_frame.winfo_children():
            w.destroy()
        q = store_search_var.get().strip().lower()
        shown = 0
        for app_item in apps:
            installed = bool(inst_states.get(app_item.get("id")))
            cid = store_active_cat["id"]
            if cid == "installed" and not installed:
                continue
            if cid not in ("all", "installed") and app_item.get("category") != cid:
                continue
            hay = f"{app_item.get('name', '')} {app_item.get('description', '')}".lower()
            if q and q not in hay:
                continue
            r_idx, c_idx = divmod(shown, 2)
            card = tk.Frame(store_cards_frame, bg="#F8FAFC", bd=1, relief="solid", padx=12, pady=10)
            card.grid(row=r_idx, column=c_idx, sticky="nsew", padx=(0, 6) if c_idx == 0 else (6, 0), pady=4)
            card.columnconfigure(0, weight=1)
            env_state = store_env.read_app_env_state(app_item, preferred_member=_current_store_member())
            key_cnt = int(env_state.get("configured_count", 0))
            url_cnt = int(env_state.get("configured_url_count", 0))
            is_skill_item = (app_item.get("action_type") or "").strip().lower() == "skill-pack"
            badges = []
            if installed:
                badges.append("Đã áp dụng" if is_skill_item else "Đã cài")
            if key_cnt > 0:
                badges.append(f"{key_cnt}/6 Key")
            if url_cnt > 0:
                badges.append(f"{url_cnt}/6 URL")
            title_txt = app_item.get("name", "") + (f" · {' · '.join(badges)}" if badges else "")
            ttk.Label(card, text=title_txt, font=font_bold, foreground="#065F46" if installed else "#0F172A", background="#F8FAFC").grid(
                row=0, column=0, sticky="w"
            )
            ttk.Label(card, text=app_item.get("description", ""), font=font_hint, foreground="#64748B", background="#F8FAFC", wraplength=320).grid(
                row=1, column=0, sticky="w", pady=(2, 8)
            )
            act_wrap = ttk.Frame(card)
            act_wrap.grid(row=2, column=0, sticky="e")
            if installed:
                ttk.Button(
                    act_wrap,
                    text="Xem kỹ năng" if is_skill_item else ("Cấu hình" if app_item.get("id") == "video-factory-ai" else "Mở"),
                    style="Secondary.TButton",
                    command=lambda item=app_item: invoke_store_app(item, True),
                ).pack(side="left", padx=(0, 4))
                if app_item.get("id") in ("mc-video", "openmontage-video"):
                    ttk.Button(
                        act_wrap,
                        text="Cấu hình",
                        style="Secondary.TButton",
                        command=lambda item=app_item: invoke_store_app(item, True, configure_telegram=True),
                    ).pack(side="left", padx=(0, 4))
                ttk.Button(
                    act_wrap,
                    text="↻ Đồng bộ lại" if is_skill_item else ("Cập nhật từ GitHub" if (app_item.get("id") in ("mc-video", "openmontage-video") or app_item.get("update_source_repo")) else "Cập nhật"),
                    style="Secondary.TButton",
                    command=lambda item=app_item: invoke_store_app(item, True, force_reinstall=True),
                ).pack(side="left", padx=(0, 0 if is_skill_item else 4))
            else:
                if is_skill_item:
                    ttk.Button(
                        act_wrap,
                        text="Xem kỹ năng",
                        style="Secondary.TButton",
                        command=lambda item=app_item: _show_unix_skill_pack_summary(item.get("skill_pack_id") or item.get("id", ""), item.get("name", "")),
                    ).pack(side="left", padx=(0, 4))
                btn_lbl = "Chi tiết" if app_item.get("action_type") == "coming_soon" else ("⚡ Áp dụng ngay" if is_skill_item else "Cài đặt")
                ttk.Button(
                    act_wrap,
                    text=btn_lbl,
                    style="Primary.TButton" if is_skill_item else "Secondary.TButton",
                    command=lambda item=app_item: invoke_store_app(item, False),
                ).pack(side="left", padx=(0, 0 if is_skill_item else 4))
            if not is_skill_item:
                ttk.Button(
                    act_wrap,
                    text="API Key & URL" if (key_cnt > 0 or url_cnt > 0) else "API Key & URL (.env)",
                    style="Secondary.TButton",
                    command=lambda item=app_item: open_store_env_editor(item),
                ).pack(side="left")
            shown += 1
        if shown == 0:
            ttk.Label(store_cards_frame, text="Không tìm thấy ứng dụng phù hợp.", style="Hint.TLabel", padding=14).grid(
                row=0, column=0, columnspan=2, sticky="ew"
            )

    store_search_var.trace_add("write", refresh_store_view)
    refresh_store_view()

    def collect_form_values():
        vals = {key: variable.get() for key, variable in variables.items()}
        vals["accept_full_access"] = consent.get()
        vals["configure_zalo"] = zalo_var.get()
        vals["skip_editor"] = skip_editor_var.get()
        vals = settings.normalize(vals)
        for key in ("member", "owner_ids", "group_id", "qr_owner_id", "gateway_port", "telegram_token"):
            if key in variables and isinstance(vals.get(key), str):
                variables[key].set(vals[key])
        return vals

    def persist_unix_draft():
        vals = collect_form_values()
        if any(
            vals.get(k, "").strip()
            for k in ("telegram_token", "owner_ids", "group_id", "qr_owner_id", "audience", "addressing", "style")
        ):
            try:
                license_gate.save_setup_draft(vals)
            except OSError:
                pass

    def close():
        persist_unix_draft()
        stop_qr_session()
        if busy:
            if not messagebox.askyesno(
                "Xác nhận dừng và thoát",
                "Tiến trình đang chạy. Bạn có muốn dừng ngay tiến trình này và thoát giao diện không?",
            ):
                return
            stop_codex()
            window.destroy()
            os._exit(2)
        if codex_busy:
            if not messagebox.askyesno(
                "Xác nhận dừng và thoát",
                "Codex CLI đang thực hiện yêu cầu. Bạn có muốn dừng lệnh và thoát giao diện không?",
            ):
                return
            stop_codex()
        window.destroy()

    def start():
        nonlocal busy
        if busy:
            return
        values = collect_form_values()
        try:
            license_gate.save_setup_draft(values)
        except OSError:
            pass
        busy = True
        button.state(["disabled"])
        exit_btn.configure(text="Dừng & Thoát")

        def work():
            try:
                result = runner.install(values, source, progress=lambda text: events.put(("progress", text)))
                events.put(("success", result))
            except Exception as error:
                messages = {
                    "invalid-member": "Tên instance phải gồm chữ thường, số, dấu gạch ngang hoặc gạch dưới.",
                    "missing-assistant-name": "Vui lòng nhập tên trợ lý.",
                    "invalid-owners": "Telegram owner ID phải là số dương, cách nhau bằng dấu phẩy.",
                    "duplicate-owners": "Không nhập trùng Telegram owner ID.",
                    "invalid-group": "Telegram group ID phải là số âm (hoặc để trống nếu không dùng nhóm).",
                    "invalid-telegram-token": "Telegram bot token không đúng định dạng.",
                    "missing-api-key": "Vui lòng nhập provider API key.",
                    "invalid-model": "Model không được hỗ trợ.",
                    "invalid-base-url": "Provider URL phải là HTTPS và không chứa thông tin đăng nhập.",
                    "invalid-port": "Port phải là 0 hoặc nằm trong khoảng 1024–65000.",
                    "full-access-consent-required": "Cần xác nhận quyền Full Exec trước khi cài.",
                    "invalid-qr-owner": "Owner nhận QR phải nằm trong danh sách owner ID.",
                    "linux-user-service-unavailable": "Không kết nối được dịch vụ systemd của người dùng. Hãy đăng nhập vào Ubuntu Desktop bằng tài khoản người dùng và thử lại; không chạy bằng sudo.",
                }
                message = (
                    messages.get(str(error), str(error))
                    if isinstance(error, (ValueError, RuntimeError, FileExistsError))
                    else "Lỗi không xác định. Kiểm tra môi trường và thử lại."
                )
                events.put(("failure", codex_setup.scrub_secrets(message, (values.get("telegram_token"), values.get("ai_api_key")))))

        threading.Thread(target=work, daemon=True).start()

    def poll():
        nonlocal busy, codex_busy
        while True:
            try:
                kind, value = events.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                status.set(value)
                refresh_codex_state()
            elif kind == "mod_progress":
                mod_progress_var.set(value)
                status.set(value)
                refresh_codex_state()
            elif kind == "oc_upg_progress":
                update_banner_var.set(value)
                mod_progress_var.set(value)
                status.set(value)
            elif kind in ("oc_upg_done", "oc_upg_error"):
                busy = False
                button.state(["!disabled"])
                mod_run_selected_btn.state(["!disabled"])
                for b_ref in mod_single_btns.values():
                    b_ref.state(["!disabled"])
                update_hdr_btn.state(["!disabled"])
                update_now_btn.state(["!disabled"])
                exit_btn.configure(text="Thoát")
                try:
                    mod_progress_bar.stop()
                    mod_progress_bar.configure(mode="determinate", value=(100 if kind == "oc_upg_done" else 20))
                except Exception:
                    pass
                refresh_codex_state()
                refresh_modular_status()
                if kind == "oc_upg_done":
                    t_ver = str(value.get("target_version") or runner.runtime.OPENCLAW_VERSION)
                    updater.mark_openclaw_auto_upgrade_attempted(t_ver, "completed")
                    sync_openclaw_update_indicators()
                    msg = f"✓ Đã nâng cấp OpenClaw lên v{t_ver} thành công (giữ nguyên cấu hình, Telegram & Zalo)!"
                    status.set(msg)
                    mod_progress_var.set(msg)
                    messagebox.showinfo("Nâng cấp OpenClaw hoàn tất", msg)
                else:
                    sync_openclaw_update_indicators()
                    err_msg = "Nâng cấp OpenClaw chưa hoàn tất: " + str(value)
                    status.set(err_msg)
                    mod_progress_var.set(err_msg)
                    messagebox.showerror("Không thể nâng cấp OpenClaw", str(value))
            elif kind in ("mod_success", "mod_failure"):
                busy = False
                button.state(["!disabled"])
                mod_run_selected_btn.state(["!disabled"])
                for b_ref in mod_single_btns.values():
                    b_ref.state(["!disabled"])
                exit_btn.configure(text="Thoát")
                try:
                    mod_progress_bar.stop()
                    mod_progress_bar.configure(mode="determinate", value=(100 if kind == "mod_success" else 20))
                except Exception:
                    pass
                refresh_codex_state()
                refresh_modular_status()
                if kind == "mod_success":
                    comps_done = list(value.get("components", []))
                    skipped_set = set(value.get("skipped", []))
                    done_names = ", ".join(comps_done)
                    if comps_done and all(c in skipped_set for c in comps_done):
                        mod_progress_var.set(f"✓ Tất cả thành phần đã chọn đã ở phiên bản mới nhất ({done_names}) — không cần tải lại!")
                        messagebox.showinfo("Đã ở phiên bản mới nhất", f"Các thành phần đã chọn ({done_names}) đều đang ở phiên bản mới nhất — không cần tải lại.")
                    else:
                        mod_progress_var.set(f"✓ Hoàn tất cài đặt thành phần: {done_names}!")
                        messagebox.showinfo("Hoàn tất cài từng phần", f"Đã cài đặt thành công: {done_names}!")
                else:
                    mod_progress_var.set("Chưa hoàn tất: " + value)
                    messagebox.showerror("Chưa hoàn tất", value)
            else:
                busy = False
                button.state(["!disabled"])
                mod_run_selected_btn.state(["!disabled"])
                for b_ref in mod_single_btns.values():
                    b_ref.state(["!disabled"])
                exit_btn.configure(text="Thoát")
                refresh_codex_state()
                if kind == "success":
                    variables["telegram_token"].set("")
                    command = value["cli"]["command"]
                    shell = value["cli"].get("shell_path", {})
                    if value["cli"]["path_present"]:
                        extra = ""
                    elif shell.get("updated") or shell.get("reason") == "already-configured":
                        extra = "\nMở terminal mới trước khi dùng lệnh."
                    else:
                        extra = "\nThêm thư mục " + value["cli"]["directory"] + " vào PATH trước khi dùng lệnh."
                    codex_dir_var.set(value["root"])
                    status.set("Hoàn tất cài đặt trọn gói! Chuyển sang tab 'Quét QR Zalo' nếu muốn kết nối Zalo ngay.")
                    messagebox.showinfo(
                        "Cài đặt hoàn tất",
                        "Đã cài đặt thành công Codex CLI, OpenClaw và Gateway!\nThư mục: "
                        + value["root"]
                        + "\nLệnh: "
                        + command
                        + " status"
                        + extra,
                    )
                    if zalo_var.get():
                        notebook.select(tab_zalo_qr)
                        start_qr_session()
                else:
                    status.set("Cài đặt chưa hoàn tất: " + value)
                    messagebox.showerror(
                        "Chưa hoàn tất",
                        value + "\nBạn có thể mở tab 'Codex CLI' để cho Codex kiểm tra và sửa tiếp.",
                    )

        while True:
            try:
                ckind, cval = codex_events.get_nowait()
            except queue.Empty:
                break
            if ckind == "line":
                append_codex_output(cval)
            elif ckind == "done":
                codex_busy = False
                append_codex_output(
                    "\n"
                    + "-" * 56
                    + "\n"
                    + ("Hoàn tất yêu cầu Codex CLI thành công.\n" if cval == 0 else f"Codex CLI kết thúc với mã {cval}.\n")
                )
                refresh_codex_state()

        while True:
            try:
                qkind, qval = qr_events.get_nowait()
            except queue.Empty:
                break
            if qkind == "state":
                st, img_path = qval
                if st.get("message"):
                    qr_status_var.set(st["message"])
                if st.get("telegramNote"):
                    qr_tg_var.set(st["telegramNote"])
                if img_path.is_file():
                    try:
                        mt = img_path.stat().st_mtime
                        if mt != qr_photo_ref["mtime"] and img_path.stat().st_size > 64:
                            photo = tk.PhotoImage(file=str(img_path))
                            qr_photo_ref["img"] = photo
                            qr_photo_ref["mtime"] = mt
                            qr_canvas_lbl.configure(image=photo, text="", width=240, height=240)
                    except tk.TclError:
                        pass
                if st.get("connected") is True:
                    qr_canvas_lbl.configure(image="", text="✓ ĐÃ KẾT NỐI ZALO\nTRỰC TUYẾN!", fg="#065F46", bg="#ECFDF5")
                    stop_qr_session()
                    messagebox.showinfo("Đăng nhập Zalo thành công", "Em Trợ Lý đã kết nối Zalo cá nhân thành công!")
            elif qkind == "done":
                if qval not in (0, None) and qr_photo_ref["mtime"] == 0.0:
                    qr_canvas_lbl.configure(image="", text="Chưa tạo được mã QR\nBấm Tạo lại để thử")
                    qr_status_var.set("Không tạo được mã QR Zalo (hãy kiểm tra Gateway đang chạy rồi bấm Tạo & Gửi mã QR Zalo).")

        while True:
            try:
                ukind, uval = update_events.get_nowait()
            except queue.Empty:
                break
            if ukind == "check_done":
                res, interactive = uval
                update_state["checking"] = False
                update_hdr_btn.state(["!disabled"])
                if not res.get("ok"):
                    update_hdr_btn.configure(text="↻ Kiểm tra cập nhật", style="Secondary.TButton")
                    if interactive:
                        messagebox.showwarning("Kiểm tra cập nhật", res.get("message") or "Không thể kết nối GitHub.")
                elif res.get("has_update"):
                    update_state["info"] = res
                    update_hdr_btn.configure(text=f"↑ Cập nhật v{res['latest_version']}", style="Primary.TButton")
                    update_banner_var.set(
                        f"Đã có phiên bản mới Em Trợ Lý v{res['latest_version']} trên GitHub (đang dùng v{res['current_version']}) — giữ nguyên dữ liệu & bản quyền."
                    )
                    update_now_btn.state(["!disabled"])
                    update_dismiss_btn.state(["!disabled"])
                    update_banner.grid()
                    if interactive:
                        notes_txt = f"\n\nĐiểm mới:\n{res['release_notes']}" if res.get("release_notes") else ""
                        if messagebox.askyesno(
                            "Có phiên bản mới trên GitHub",
                            f"Đã có phiên bản mới Em Trợ Lý v{res['latest_version']} (phiên bản hiện tại: v{res['current_version']}).{notes_txt}\n\n"
                            "Bạn có muốn tải về và cập nhật ngay bây giờ không?",
                        ):
                            start_self_update()
                else:
                    update_state["info"] = res
                    update_hdr_btn.configure(text="↻ Kiểm tra cập nhật", style="Secondary.TButton")
                    sync_openclaw_update_indicators()
                    if interactive:
                        inst_root, oc_ver = _get_openclaw_update_state()
                        if inst_root and oc_ver.get("installed") and oc_ver.get("needs_upgrade") and not busy:
                            t_ver = str(oc_ver.get("target_version") or "")
                            c_ver = str(oc_ver.get("installed_version") or "?")
                            if messagebox.askyesno(
                                f"Cập nhật OpenClaw v{t_ver}",
                                f"Ứng dụng Em Trợ Lý đã là bản mới nhất (v{app_ver}), nhưng OpenClaw trên máy đang chạy v{c_ver}.\n\n"
                                f"Bạn có muốn tự động cập nhật OpenClaw lên v{t_ver} ngay bây giờ không?",
                            ):
                                start_openclaw_upgrade(interactive=True)
                        else:
                            messagebox.showinfo("Đã là phiên bản mới nhất", res.get("message") or f"Đang dùng bản mới nhất v{app_ver}.")
            elif ukind == "dl_progress":
                update_banner_var.set(uval)
            elif ukind == "apply_done":
                update_state["downloading"] = False
                if uval.get("relaunched"):
                    persist_unix_draft()
                    stop_qr_session()
                    window.destroy()
                    return
                update_now_btn.state(["!disabled"])
                update_dismiss_btn.state(["!disabled"])
                update_hdr_btn.state(["!disabled"])
                update_hdr_btn.configure(text=f"✓ Đã tải v{uval.get('version', '')}", style="Secondary.TButton")
                saved_to = uval.get("installed_path", "")
                manual_cmd = uval.get("manual_command", "")
                extra_cmd = f"\n\nChạy lệnh để cài gói hệ thống:\n{manual_cmd}" if manual_cmd else ""
                update_banner_var.set(f"✓ Đã tải và xác minh SHA-256 bản v{uval.get('version', '')} tại: {saved_to}")
                messagebox.showinfo(
                    "Đã tải xong bản cập nhật",
                    f"Đã tải và xác minh an toàn SHA-256 bản v{uval.get('version', '')} tại:\n{saved_to}{extra_cmd}",
                )
            elif ukind == "apply_error":
                update_state["downloading"] = False
                info = update_state.get("info") or {}
                ver_lbl = info.get("latest_version", "")
                update_now_btn.state(["!disabled"])
                update_now_btn.configure(text="↑ Thử cập nhật lại")
                update_dismiss_btn.state(["!disabled"])
                update_hdr_btn.state(["!disabled"])
                update_hdr_btn.configure(
                    text=f"↑ Cập nhật v{ver_lbl}" if ver_lbl else "↻ Kiểm tra cập nhật",
                    style="Primary.TButton" if ver_lbl else "Secondary.TButton",
                )
                update_banner_var.set(f"Cập nhật chưa hoàn tất: {uval}")
                messagebox.showerror("Không thể cập nhật", uval)

        window.after(200, poll)

    def do_uninstall():
        if busy:
            return
        member_val = settings.clean_text(variables["member"].get()).lower() or "emtroly"
        if not messagebox.askyesno(
            "Xác nhận gỡ trợ lý cũ",
            f"Bạn có muốn dừng dịch vụ nền, sao lưu cấu hình và gỡ bỏ trợ lý '{member_val}' để cài lại từ đầu không?",
        ):
            return
        license_gate.clear_assumed_installed()
        try:
            res = uninstaller.uninstall_instance(member_val)
            refresh_unix_dashboard()
            status.set(f"✓ Đã gỡ bỏ trợ lý '{member_val}' (đã sao lưu cấu hình tại {res['backup']}). Sẵn sàng cài mới!")
            messagebox.showinfo(
                "Đã gỡ cài đặt",
                f"Đã dừng dịch vụ và gỡ bỏ trợ lý '{member_val}' thành công.\nBản sao lưu cấu hình: {res['backup']}",
            )
        except FileNotFoundError:
            messagebox.showinfo("Chưa có trợ lý", f"Chưa tìm thấy trợ lý '{member_val}' trên máy — bạn có thể bấm Cài đặt ngay.")
        except Exception as exc:
            messagebox.showerror("Không thể gỡ cài đặt", str(exc))

    def do_factory_reset():
        if busy or codex_busy:
            messagebox.showwarning("Đang bận", "Hãy đợi tác vụ đang chạy hoàn tất trước khi Reset cài lại từ đầu.")
            return
        if not messagebox.askyesno(
            "Xác nhận Reset cài lại từ đầu (Như máy mới)",
            "Bạn có chắc chắn muốn RESET CÀI LẠI TỪ ĐẦU toàn bộ ứng dụng Em Trợ Lý không?\n\n"
            "Thao tác này sẽ đưa máy về trạng thái trắng tinh 100% như người mới chưa từng cài đặt:\n"
            "• Dừng dịch vụ nền và xóa toàn bộ Em Trợ Lý (OpenClaw), Telegram & Zalo\n"
            "• Xóa sạch Codex CLI, cấu hình Antigravity & Extension riêng, gói môi trường tải riêng và lối tắt\n"
            "• Xóa toàn bộ thông số lưu nháp và khóa kích hoạt bản quyền trên máy",
        ):
            return
        stop_qr_session()
        try:
            uninstaller.factory_reset_emtroly()
            license_gate.clear_assumed_installed()
            defaults = {
                "member": "emtroly",
                "assistant_name": "Em Trợ Lý",
                "telegram_token": "",
                "ai_api_key": "",
                "owner_ids": "",
                "qr_owner_id": "",
                "group_id": "",
                "base_url": "https://codex.anhlaptrinh.vn/v1",
                "model": "gpt-6.2-sol",
                "gateway_port": "0",
                "audience": "",
                "addressing": "",
                "style": "",
            }
            for k, v in defaults.items():
                if k in variables:
                    variables[k].set(v)
            zalo_var.set(True)
            skip_editor_var.set(False)
            consent.set(False)
            live_banner_var.set("")
            codex_dir_var.set(str(Path.home()))
            clear_codex_output(guide_message)
            status.set("Sẵn sàng cài đặt trọn gói từ A–Z (Codex CLI → Antigravity → OpenClaw & Zalo). Không cần quét QR trong lúc cài.")
            refresh_modular_status()
            refresh_store_view()
            refresh_codex_state()
            notebook.select(tab_connect)
            messagebox.showinfo(
                "Đã reset cài lại từ đầu",
                "Đã xóa sạch toàn bộ dữ liệu, môi trường riêng và bản quyền — máy đã trở về trạng thái ban đầu như người mới lần đầu mở Em Trợ Lý!",
            )
            lic_var.set("")
            lic_msg.set("")
            signout_lic_btn.pack_forget()
            license_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
            license_overlay.lift()
            lic_entry.focus_set()
        except Exception as exc:
            messagebox.showerror("Không thể reset", str(exc))

    install_actions = ttk.Frame(tab_profile, style="Card.TFrame")
    install_actions.grid(row=p_row + 5, column=0, columnspan=3, sticky="ew")
    ttk.Button(
        install_actions,
        text="← Quay lại",
        style="Secondary.TButton",
        command=lambda: notebook.select(tab_connect),
    ).pack(side="left")
    exit_btn = ttk.Button(install_actions, text="Thoát", style="Secondary.TButton", command=close)
    exit_btn.pack(side="left", padx=(8, 0))
    ttk.Button(
        install_actions,
        text="Gỡ trợ lý cũ",
        style="Secondary.TButton",
        command=do_uninstall,
    ).pack(side="left", padx=(8, 0))
    ttk.Button(
        install_actions,
        text="↺ Reset cài lại từ đầu",
        style="Secondary.TButton",
        command=do_factory_reset,
    ).pack(side="left", padx=(8, 0))
    button = ttk.Button(install_actions, text="Cài đặt trọn gói A–Z", style="Primary.TButton", command=start)
    button.pack(side="right")

    # Restore previously entered form parameters (encrypted per-machine draft)
    saved_unix_draft = license_gate.get_saved_setup_draft()
    if isinstance(saved_unix_draft, dict):
        for key, variable in variables.items():
            val = saved_unix_draft.get(key)
            if isinstance(val, str) and val.strip():
                variable.set(val.strip())
        if "configure_zalo" in saved_unix_draft:
            zalo_var.set(bool(saved_unix_draft["configure_zalo"]))
        if "skip_editor" in saved_unix_draft:
            skip_editor_var.set(bool(saved_unix_draft["skip_editor"]))
        if "accept_full_access" in saved_unix_draft:
            consent.set(bool(saved_unix_draft["accept_full_access"]))
        status.set("✓ Đã tự động điền lại các thông số bạn đã nhập ở lần trước (lưu mã hóa an toàn trên máy).")

    # One-time per-machine license activation gate + Sign-out lock (matches Windows codex.anhlaptrinh.vn lock)
    saved_unix_key = license_gate.get_saved_license_key()
    license_overlay = tk.Frame(window, bg="#F3F6FB")
    card = tk.Frame(license_overlay, bg="#FFFFFF", bd=1, relief="solid", padx=28, pady=24)
    card.place(relx=0.5, rely=0.5, anchor="center", width=460)
    ttk.Label(card, text="Kích hoạt Em Trợ Lý", style="HeaderTitle.TLabel").pack(pady=(0, 6))
    ttk.Label(
        card,
        text="Nhập Provider API Key trên codex.anhlaptrinh.vn để mở khóa ứng dụng.",
        style="HeaderSub.TLabel",
        wraplength=400,
        justify="center",
    ).pack(pady=(0, 14))
    lic_var = tk.StringVar()
    lic_entry = ttk.Entry(card, textvariable=lic_var, show="*")
    lic_entry.pack(fill="x", pady=(0, 8))
    lic_msg = tk.StringVar(value="")
    ttk.Label(card, textvariable=lic_msg, foreground="#B91C1C", background="#FFFFFF", wraplength=400).pack(pady=(0, 10))
    lic_btns = ttk.Frame(card, style="Card.TFrame")
    lic_btns.pack(fill="x")

    unlocked_state = {"ok": bool(saved_unix_key)}
    auto_oc_state = {"checked": False}

    def maybe_auto_upgrade_openclaw():
        if auto_oc_state["checked"] or not unlocked_state["ok"] or busy or codex_busy:
            return
        if os.environ.get("TEST_MODE"):
            return
        auto_oc_state["checked"] = True
        inst_root, oc_ver = _get_openclaw_update_state()
        if updater.evaluate_auto_openclaw_upgrade(
            bool(inst_root and oc_ver.get("installed")),
            bool(oc_ver.get("needs_upgrade")),
            str(oc_ver.get("target_version") or ""),
        ):
            start_openclaw_upgrade(interactive=False)

    def unlock_unix_app(verified_key: str, *, persist: bool = True):
        clean_k = (verified_key or "").strip()
        if clean_k:
            if persist:
                try:
                    license_gate.save_license_key(clean_k)
                except OSError:
                    pass
            if not variables["ai_api_key"].get().strip():
                variables["ai_api_key"].set(clean_k)
        lic_var.set("")
        lic_msg.set("")
        license_overlay.place_forget()
        unlocked_state["ok"] = True
        signout_lic_btn.pack(side="left")
        if persist:
            window.after(250, maybe_auto_upgrade_openclaw)

    def lock_and_sign_out_unix_license():
        if busy or codex_busy:
            messagebox.showwarning("Đang bận", "Hãy đợi tác vụ đang chạy hoàn tất trước khi thoát bản quyền.")
            return
        if not messagebox.askyesno(
            "Xác nhận thoát bản quyền",
            "Bạn có muốn thoát bản quyền trên giao diện ứng dụng không?\n\n"
            "(Các dịch vụ Em Trợ Lý / CLI đã cài trước đó vẫn chạy bình thường, nhưng bạn sẽ bắt buộc phải nhập lại Token codex.anhlaptrinh.vn để mở lại ứng dụng này.)",
        ):
            return
        license_gate.sign_out_license()
        unlocked_state["ok"] = False
        variables["ai_api_key"].set("")
        lic_var.set("")
        lic_msg.set("Đã thoát bản quyền ứng dụng. Vui lòng nhập lại API Key trên codex.anhlaptrinh.vn để tiếp tục.")
        signout_lic_btn.pack_forget()
        license_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        license_overlay.lift()
        lic_entry.focus_set()

    reset_hdr_btn = ttk.Button(
        header_actions,
        text="↺ Reset cài lại từ đầu",
        style="Secondary.TButton",
        command=do_factory_reset,
    )
    reset_hdr_btn.pack(side="left", padx=(0, 8))

    signout_lic_btn = ttk.Button(
        header_actions,
        text="Thoát bản quyền",
        style="Secondary.TButton",
        command=lock_and_sign_out_unix_license,
    )

    def do_activate():
        key_val = lic_var.get().strip()
        act_btn.state(["disabled"])
        lic_msg.set("Đang xác thực bản quyền với codex.anhlaptrinh.vn...")

        def _check():
            res = license_gate.verify_license_key(key_val)

            def _finish():
                act_btn.state(["!disabled"])
                if res["valid"]:
                    unlock_unix_app(key_val, persist=True)
                else:
                    lic_msg.set(res["message"])

            window.after(0, _finish)

        threading.Thread(target=_check, daemon=True).start()

    ttk.Button(lic_btns, text="Thoát", style="Secondary.TButton", command=window.destroy).pack(side="left")
    act_btn = ttk.Button(lic_btns, text="Kích hoạt & Mở khóa", style="Primary.TButton", command=do_activate)
    act_btn.pack(side="right")
    lic_entry.bind("<Return>", lambda _e: do_activate())

    if saved_unix_key:
        unlock_unix_app(saved_unix_key, persist=False)
    else:
        license_overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        license_overlay.lift()
        lic_entry.focus_set()

    refresh_unix_dashboard()
    refresh_modular_status()
    sync_openclaw_update_indicators()
    if find_installed_instance_root() or license_gate.is_assumed_installed():
        notebook.select(tab_dashboard)
    else:
        notebook.select(tab_connect)

    refresh_codex_state()
    if os.environ.get("EMTROLY_DISABLE_AUTO_UPDATE_CHECK") != "1":
        window.after(450, lambda: start_update_check(interactive=False))
    window.after(600, maybe_auto_upgrade_openclaw)
    window.protocol("WM_DELETE_WINDOW", close)
    window.after(200, poll)
    window.mainloop()


if __name__ == "__main__":
    main()
