"""Unit & integration tests for Video Đồ Họa Studio Pro installer, audio/SFX, raw video editor, and studio renderer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[3]
INSTALLER_DIR = Path(__file__).resolve().parent
STUDIO_DIR = Path(__file__).resolve().parents[1] / "studio"
sys.path.insert(0, str(INSTALLER_DIR))
sys.path.insert(0, str(STUDIO_DIR))

import audio_studio  # noqa: E402
import brand_kit  # noqa: E402
import install_openmontage_video as om_installer  # noqa: E402
import raw_video_editor  # noqa: E402
import telegram_studio_render as om_studio  # noqa: E402


class OpenMontageVideoModuleTests(unittest.TestCase):
    def test_catalog_lock_plugin_and_skill_entries_are_valid(self):
        catalog = json.loads((ROOT / "profiles/apps-catalog.json").read_text(encoding="utf-8"))
        matches = [a for a in catalog["apps"] if a.get("id") == "openmontage-video"]
        self.assertEqual(len(matches), 1)
        app = matches[0]
        self.assertEqual(app["name"], "Video Đồ Họa Studio")
        self.assertEqual(app["category"], "media")
        self.assertEqual(app["action_type"], "script")
        self.assertEqual(app["update_source_repo"], "https://github.com/OpenMontageInc/OpenMontage")
        self.assertEqual(len(app["api_keys"]), 6)
        self.assertEqual(len(app["base_urls"]), 6)

        lock = om_installer.read_lock()
        self.assertEqual(lock["product"], "openmontage-video")
        self.assertEqual(lock["source_repo"], "https://github.com/OpenMontageInc/OpenMontage")

        plugin_manifest = json.loads(
            (ROOT / "modules/openmontage-video/openclaw-plugin/openclaw.plugin.json").read_text(encoding="utf-8")
        )
        self.assertEqual(plugin_manifest["id"], "openmontage-video")
        self.assertEqual(plugin_manifest["commandAliases"][0]["name"], "openmontage")

        registry = json.loads((ROOT / "modules/registry.json").read_text(encoding="utf-8"))
        self.assertIn("openmontage-video", registry["optional_modules"])

        skill_map = json.loads((ROOT / "native/module-skills.json").read_text(encoding="utf-8"))
        self.assertEqual(skill_map.get("openmontage-video"), ["openmontage-video"])
        self.assertTrue((ROOT / "native/skills/openmontage-video/SKILL.md").is_file())
        self.assertTrue((ROOT / "modules/openmontage-video/skills/openmontage-video/SKILL.md").is_file())
        self.assertTrue((STUDIO_DIR / "ui/studio_pro.html").is_file())
        self.assertTrue((STUDIO_DIR / "atelier/StudioProReel.tsx").is_file())
        self.assertTrue((STUDIO_DIR / "atelier/StudioFootageReel.tsx").is_file())

    def test_piper_quang_huy_defaults_and_minimal_plan(self):
        self.assertEqual(om_studio.VOICE_ID, "piper-quang-huy")
        self.assertEqual(om_studio.PIPER_SPEAKER_ID, 2)
        spoken = om_studio.normalize_vi_pronunciation("Dùng OpenClaw và OpenMontage xuất MP4 Full HD")
        self.assertIn("Ô pần Clo", spoken)
        self.assertIn("Ô pần Mông ta", spoken)
        self.assertIn("em pi bốn", spoken)

        clean, dur, aspect = om_studio.parse_brief_options("/openmontage Tạo video 15s dọc về 3 mẹo tiết kiệm điện")
        self.assertEqual(dur, 15)
        self.assertEqual(aspect, "9:16")
        self.assertIn("tiết kiệm điện", clean)
        props, sections = om_studio.build_minimal_plan(clean, dur, aspect)
        self.assertEqual(len(sections), 4)
        self.assertEqual(len(props["steps"]), 3)

    def test_pro_storyboard_presets_and_brand_kit(self):
        self.assertEqual(om_studio.infer_style_preset("Tự động hóa Excel bằng Python và AI"), "tech_explainer")
        self.assertEqual(om_studio.infer_style_preset("Ưu đãi đăng ký khóa học mới"), "course_promo")
        self.assertEqual(om_studio.infer_style_preset("Báo cáo doanh thu và KPI quý 4"), "data_infographic")

        plan = om_studio.build_fallback_pro_storyboard("Tự động hóa quy trình làm việc", 24, "16:9", "tech_explainer")
        self.assertGreaterEqual(len(plan["scenes"]), 5)
        self.assertEqual(plan["scenes"][0]["kind"], "hero_cinematic")
        self.assertEqual(plan["scenes"][-1]["kind"], "cta_outro")

        with tempfile.TemporaryDirectory(prefix="om-bk-") as td:
            om_root = Path(td)
            saved = brand_kit.save_brand_kit(om_root, {"brandName": "Anh Lập Trình", "themeId": "editorial_vox"})
            self.assertEqual(saved["brandName"], "Anh Lập Trình")
            brand_kit.save_brand_asset(om_root, "logo1.png", b"\x89PNG\r\n\x1a\nfake", kind="logo")
            loaded = brand_kit.load_brand_kit(om_root)
            self.assertEqual(loaded["logoFile"], "brand_logo.png")
            pub_dir = om_root / "public"
            staged_name = brand_kit.stage_brand_logo_to_public(om_root, loaded, pub_dir)
            self.assertEqual(staged_name, "brand_logo.png")
            self.assertTrue((pub_dir / "brand_logo.png").is_file())

    def test_retake_deduplication_and_prompt_clip_extraction(self):
        segs = [
            {"text": "Hôm nay anh chia sẻ ba cách tự động", "enabled": True},
            {"text": "Hôm nay anh chia sẻ ba cách tự động hóa công việc cực nhanh", "enabled": True},
            {"text": "Bước đầu tiên là chuẩn hóa dữ liệu nguồn sạch sẽ", "enabled": True},
        ]
        cleaned = raw_video_editor._flag_retake_duplicates(segs)
        self.assertFalse(cleaned[0]["enabled"])
        self.assertTrue(cleaned[1]["enabled"])
        self.assertTrue(cleaned[2]["enabled"])

        with tempfile.TemporaryDirectory(prefix="om-clips-") as td:
            c1 = Path(td) / "quay 1.mp4"
            c2 = Path(td) / "demo.mov"
            c1.write_bytes(b"0000")
            c2.write_bytes(b"0000")
            prompt = f'/videodohoa Ghép video "{c1}" và "{c2}" dọc 9:16'
            extracted = om_studio.extract_clips_from_prompt(prompt)
            self.assertEqual(len(extracted), 2)

            img1 = Path(td) / "ban be 3 nguoi.jpg"
            img1.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 600)
            img_prompt = f'Tạo video nói về tình bạn giữa 3 người nhé. dùng ảnh này "{img1}"'
            extracted_imgs = om_studio.extract_images_from_prompt(img_prompt)
            self.assertEqual(len(extracted_imgs), 1)
            clean_t, _, _ = om_studio.parse_brief_options("tạo video nói về tình bạn giữ 3 người nhé. dùng ảnh này")
            self.assertIn("tình bạn", clean_t)
            self.assertNotIn("dùng ảnh này", clean_t.lower())

            plan_sample = om_studio.build_fallback_pro_storyboard(clean_t, 20, "16:9", "cinematic_broll")
            formatted_txt = om_studio.format_studio_plan_for_approval(clean_t, 20, "16:9", plan_sample, image_count=1)
            self.assertIn("Đã gắn 1 ảnh đính kèm", formatted_txt)

            import media_harvester
            pub = Path(td) / "pub_imgs"
            enriched = media_harvester.harvest_scene_visuals(
                plan_sample["scenes"],
                [4.0] * len(plan_sample["scenes"]),
                "16:9",
                pub,
                ai_cfg=None,
                env_vars={},
                user_images=[img1],
            )
            self.assertEqual(enriched[0].get("imageFile"), "user_photo_1.jpg")
            self.assertEqual(enriched[-1].get("imageFile"), "user_photo_1.jpg")

    def test_bgm_and_sfx_audio_synthesis(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory(prefix="om-audio-") as td:
            out_dir = Path(td)
            bgm = audio_studio.compose_studio_bgm(out_dir / "bgm.wav", duration_sec=4.0, mood="tech_pulse")
            self.assertIsNotNone(bgm)
            self.assertTrue(bgm.is_file())
            self.assertGreater(bgm.stat().st_size, 50_000)

            sfx = audio_studio.render_sfx_track(
                out_dir / "sfx.wav",
                duration_sec=4.0,
                events=[
                    {"timeSec": 0.15, "kind": "riser_hit", "volume": 0.9},
                    {"timeSec": 1.2, "kind": "whoosh", "volume": 0.9},
                    {"timeSec": 2.0, "kind": "pop", "volume": 0.8},
                ],
            )
            self.assertIsNotNone(sfx)
            self.assertTrue(sfx.is_file())

    def test_zip_staging_preserves_env_and_studio_config_and_registers_plugin(self):
        with tempfile.TemporaryDirectory(prefix="om-test-") as td:
            tmp = Path(td)
            fake_zip = tmp / "OpenMontage-mock.zip"
            deep_rel = (
                "OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/"
                ".agents/skills/music-to-video/references/templates/"
                "held-text-strobe-burst/assets/texture-mask-text/masks/sample.txt"
            )
            with zipfile.ZipFile(fake_zip, "w") as zf:
                zf.writestr("OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/render_demo.py", "print('ok')\n")
                zf.writestr("OpenMontage-ba0f204eabf9e9e7ecbc7ad2f14a0c4988e39745/.env", "SHOULD_NOT_OVERWRITE=1\n")
                zf.writestr(deep_rel, "deep-ok\n")

            local_appdata = tmp / "LocalAppData"
            oc_home = tmp / "openclaw"
            (oc_home / "workspace").mkdir(parents=True)
            (oc_home / "openclaw.json").write_text(
                json.dumps({"channels": {"telegram": {"defaultAccount": "emtroly"}}}),
                encoding="utf-8",
            )

            target = local_appdata / "EmTroLy" / "Apps" / "openmontage-video"
            target.mkdir(parents=True)
            (target / ".env").write_text("OPENAI_API_KEY=keep-user-secret\n", encoding="utf-8")
            (target / ".studio_config").mkdir(parents=True)
            (target / ".studio_config/brand_kit.json").write_text('{"brandName":"Anh Lap Trinh"}\n', encoding="utf-8")

            old_env = os.environ.copy()
            try:
                os.environ["LOCALAPPDATA"] = str(local_appdata)
                os.environ["OPENMONTAGE_SOURCE_DIR"] = str(fake_zip)
                os.environ["OPENMONTAGE_SKIP_DEPENDENCIES"] = "1"
                os.environ["OPENCLAW_CONFIG_PATH"] = str(oc_home / "openclaw.json")
                sys.argv = ["install_openmontage_video.py", "--no-open", "--reinstall"]
                rc = om_installer.main()
                self.assertEqual(rc, 0)
            finally:
                os.environ.clear()
                os.environ.update(old_env)

            self.assertTrue((target / "render_demo.py").is_file())
            self.assertTrue((target / "studio/telegram_studio_render.py").is_file())
            self.assertTrue((target / "studio/studio_server.py").is_file())
            self.assertTrue((target / "studio/ui/studio_pro.html").is_file())
            self.assertTrue((target / "openclaw-plugin/index.mjs").is_file())
            self.assertEqual((target / ".env").read_text(encoding="utf-8"), "OPENAI_API_KEY=keep-user-secret\n")
            self.assertIn("Anh Lap Trinh", (target / ".studio_config/brand_kit.json").read_text(encoding="utf-8"))
            self.assertTrue((oc_home / "workspace/skills/openmontage-video/SKILL.md").is_file())

            oc_cfg = json.loads((oc_home / "openclaw.json").read_text(encoding="utf-8"))
            self.assertTrue(oc_cfg["plugins"]["entries"]["openmontage-video"]["enabled"])
            self.assertNotIn("allowPromptInjection", oc_cfg["plugins"]["entries"]["openmontage-video"].get("hooks", {}))
            self.assertFalse(oc_cfg["plugins"]["entries"]["openmontage-video"]["hooks"]["allowPromptModification"])
            self.assertEqual(oc_cfg["plugins"]["entries"]["openmontage-video"]["config"]["accountId"], "emtroly")
            self.assertTrue((target / "openclaw-plugin/ai-context-router.mjs").is_file())

    def test_ai_context_router_unified_session_and_llm_intents(self):
        import subprocess

        om_router = ROOT / "modules/openmontage-video/openclaw-plugin/ai-context-router.mjs"
        mc_router = ROOT / "modules/mc-video/overlays/openclaw-video/ai-context-router.mjs"
        self.assertTrue(om_router.is_file())
        self.assertTrue(mc_router.is_file())
        self.assertEqual(om_router.read_bytes(), mc_router.read_bytes(), "Shared AI Context Router must stay identical across plugins")

        node_bin = shutil.which("node.exe" if os.name == "nt" else "node") or shutil.which("node")
        if not node_bin:
            self.skipTest("node not installed")

        with tempfile.TemporaryDirectory(prefix="om-ai-router-") as td:
            state_dir = Path(td)
            (state_dir / "member-provider.secret").write_text("sk-fake-test-secret", encoding="utf-8")
            (state_dir / "openclaw.json").write_text(
                json.dumps(
                    {
                        "models": {
                            "providers": {
                                "customer": {
                                    "baseUrl": "https://mock.ai.local/v1",
                                    "apiKey": "${MEMBER_SECRET}",
                                    "models": [{"id": "gpt-6.2-astra"}],
                                }
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            router_url = om_router.resolve().as_uri()
            js_test = f"""
import assert from "node:assert/strict";
import {{
  classifyContextualIntent,
  readUnifiedSession,
  recordInboundTurn,
  shouldConsultAiRouter,
  stripReplyAndMediaTags,
  updateUnifiedSession,
}} from {json.dumps(router_url)};

const stateRoot = {json.dumps(str(state_dir))};
assert.equal(stripReplyAndMediaTags("[Replying to bot]\\n> 📝 KỊCH BẢN...\\nA DUYỆT NHÉ"), "A DUYỆT NHÉ");

// 1. Multi-plugin inbound media deduplication
await recordInboundTurn(stateRoot, "emtroly", "1001", {{ text: "tạo video tình bạn 3 người", images: ["a.jpg"] }});
await recordInboundTurn(stateRoot, "emtroly", "1001", {{ text: "tạo video tình bạn 3 người", images: ["a.jpg"] }});
await recordInboundTurn(stateRoot, "emtroly", "1001", {{ text: "dùng ảnh này" }});
let sess = await readUnifiedSession(stateRoot, "emtroly", "1001");
assert.equal(sess.images.length, 1);
assert.equal(sess.recentMessages.length, 2);

// 2. Idle unrelated message does NOT invoke AI router (0ms overhead)
const idleSess = await readUnifiedSession(stateRoot, "emtroly", "2002");
assert.equal(shouldConsultAiRouter("Hôm nay giá vàng bao nhiêu em?", idleSess), false);

// 3. Active awaiting_approval + natural slang + compound edit_and_approve + cross-plugin single-call cache
sess = await updateUnifiedSession(stateRoot, "emtroly", "1001", {{
  activeApp: "mc-video",
  stage: "awaiting_approval",
  storyboardId: "abcdef0123456789abcdef0123456789",
  topic: "tình bạn giữa 3 người",
  draftSummary: "Câu 1: Tình bạn... Câu 2: Lắng nghe...",
}});

let apiCalls = 0;
globalThis.__EMTROLY_AI_FETCH = async (_url, init) => {{
  apiCalls += 1;
  const body = JSON.parse(init.body);
  const usr = body.messages[1].content;
  let replyObj;
  if (usr.includes("A DUYỆT NHÉ")) {{
    replyObj = {{ intent: "approve", target_app: "mc-video" }};
  }} else if (usr.includes("rút gọn câu 2 rồi làm luôn")) {{
    replyObj = {{ intent: "edit_and_approve", target_app: "mc-video", edit_instructions: "Rút gọn câu 2 ngắn hơn" }};
  }} else if (usr.includes("chuyển qua làm Video Đồ Họa")) {{
    replyObj = {{ intent: "switch_app", target_app: "openmontage-video", merged_topic: "tình bạn giữa 3 người" }};
  }} else {{
    replyObj = {{ intent: "general_chat", target_app: "other" }};
  }}
  return {{
    ok: true,
    async json() {{
      return {{ choices: [{{ message: {{ content: JSON.stringify(replyObj) }} }}] }};
    }},
  }};
}};

const d1 = await classifyContextualIntent({{
  stateRoot,
  accountId: "emtroly",
  sender: "1001",
  userMessage: "> 📝 KỊCH BẢN\\nA DUYỆT NHÉ",
  unifiedSession: sess,
}});
// Second call simulating the 2nd plugin inspecting the exact same message in before_dispatch!
const d1Cached = await classifyContextualIntent({{
  stateRoot,
  accountId: "emtroly",
  sender: "1001",
  userMessage: "> 📝 KỊCH BẢN\\nA DUYỆT NHÉ",
  unifiedSession: sess,
}});
assert.equal(d1.intent, "approve");
assert.equal(d1Cached.intent, "approve");
assert.equal(apiCalls, 1, "Both plugins must share 1 single AI call per message");

const d2 = await classifyContextualIntent({{
  stateRoot,
  accountId: "emtroly",
  sender: "1001",
  userMessage: "Câu 2 hơi dài, rút gọn câu 2 rồi làm luôn cho anh nhé",
  unifiedSession: sess,
}});
assert.equal(d2.intent, "edit_and_approve");
assert.equal(d2.edit_instructions, "Rút gọn câu 2 ngắn hơn");

const d3 = await classifyContextualIntent({{
  stateRoot,
  accountId: "emtroly",
  sender: "1001",
  userMessage: "Thôi đừng làm MC nữa, chuyển qua làm Video Đồ Họa đi em",
  unifiedSession: sess,
}});
assert.equal(d3.intent, "switch_app");
assert.equal(d3.target_app, "openmontage-video");
console.log("AI_ROUTER_SUITE_OK");
"""
            res = subprocess.run(
                [node_bin, "--input-type=module", "-e", js_test],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=20,
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("AI_ROUTER_SUITE_OK", res.stdout)

    def test_cross_machine_offline_fonts_portable_ffmpeg_ai_visual_fallback_and_mc_video_autonomy(self):
        from unittest import mock
        import media_harvester

        # 1. Bundled offline Vietnamese fonts in OpenMontage Studio (no @remotion/google-fonts runtime dependency)
        self.assertTrue((STUDIO_DIR / "fonts/BeVietnamPro-Regular.ttf").is_file())
        self.assertTrue((STUDIO_DIR / "fonts/BeVietnamPro-Bold.ttf").is_file())
        shared_tsx = (STUDIO_DIR / "atelier/StudioShared.tsx").read_text(encoding="utf-8")
        minimal_tsx = (STUDIO_DIR / "atelier/MinimalStudioReel.tsx").read_text(encoding="utf-8")
        self.assertNotIn("@remotion/google-fonts", shared_tsx)
        self.assertNotIn("@remotion/google-fonts", minimal_tsx)
        self.assertIn("_fonts/BeVietnamPro-Regular.ttf", shared_tsx)
        self.assertIn("_fonts/BeVietnamPro-Bold.ttf", shared_tsx)

        # 2. Portable FFmpeg resolution when system PATH lacks ffmpeg on a fresh Windows PC
        with tempfile.TemporaryDirectory(prefix="om-port-ff-") as td:
            tmp_p = Path(td)
            ff_dir = tmp_p / "MemberInstaller/dependencies/ffmpeg-9.1/bin"
            ff_dir.mkdir(parents=True)
            fake_ff = ff_dir / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
            fake_ff.write_bytes(b"")
            with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(tmp_p), "PATH": ""}, clear=False):
                audio_studio.ensure_studio_toolchain_path()
                if os.name == "nt":
                    self.assertIn(str(ff_dir).lower(), os.environ["PATH"].lower())

            # 3. AI visual fallback synthesizes prompts from brollQuery when Pexels/Pixabay keys are absent
            captured_prompts: list[str] = []

            def fake_gen_img(prompt_en, fallback_query, aspect, out_jpg, ai_cfg, env_vars, used_ids):
                captured_prompts.append(prompt_en)
                out_jpg.parent.mkdir(parents=True, exist_ok=True)
                out_jpg.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 3000)
                return True

            scenes_no_img_prompt = [
                {"kind": "hero_cinematic", "headline": "Tự động hóa AI", "brollQuery": "vietnamese team collaborating office"},
                {"kind": "broll_quote_focus", "headline": "Tiết kiệm 3 giờ", "brollQuery": "modern laptop analytics dashboard"},
            ]
            with mock.patch.object(media_harvester, "generate_scene_image", side_effect=fake_gen_img):
                enriched = media_harvester.harvest_scene_visuals(
                    scenes_no_img_prompt,
                    [4.0, 4.0],
                    "9:16",
                    tmp_p / "pub_ai_fallback",
                    ai_cfg={"api_key": "sk-test", "base_url": "https://codex.anhlaptrinh.vn/v1", "image_model": "cx/gpt-image-2"},
                    env_vars={},
                    user_images=[],
                )
            self.assertEqual(len(captured_prompts), 2)
            self.assertEqual(enriched[0].get("imageFile"), "visual_1.jpg")
            self.assertEqual(enriched[1].get("imageFile"), "visual_2.jpg")

        # 4. MC Video overlay includes portable generate_voice.py and Ditto-free Presenter fallback
        mc_overlay = ROOT / "modules/mc-video/overlays/raw-editor"
        self.assertTrue((mc_overlay / "generate_voice.py").is_file())
        gen_vid_txt = (mc_overlay / "generate_video.py").read_text(encoding="utf-8")
        self.assertIn("def has_ditto_runtime(", gen_vid_txt)
        self.assertIn("def _render_cinematic_presenter_fallback(", gen_vid_txt)
        self.assertNotIn('raise ValueError("Máy chưa cài bộ tạo người dẫn Ditto', gen_vid_txt)

    def test_font_loading_lifecycle_and_error_summarizer_guards(self):
        # 1. Regression guard: StudioShared.tsx must NEVER call delayRender() at top-level module scope
        # (top-level delayRender collides with @remotion/bundler CJS initialization and leaves a 28s timeout bomb).
        shared_tsx = (STUDIO_DIR / "atelier/StudioShared.tsx").read_text(encoding="utf-8")
        before_hook = shared_tsx.split("export function useStudioFonts", 1)[0]
        self.assertNotIn("delayRender(", before_hook)
        self.assertIn("useDelayRender", shared_tsx)
        self.assertIn("export function useStudioFonts()", shared_tsx)

        for comp_name in ("StudioProReel.tsx", "StudioFootageReel.tsx", "MinimalStudioReel.tsx"):
            comp_src = (STUDIO_DIR / "atelier" / comp_name).read_text(encoding="utf-8")
            self.assertIn("useStudioFonts()", comp_src, f"{comp_name} must invoke useStudioFonts() inside React")

        # 2. Error summarizer extracts actual Remotion failure detail and scrubs Windows backslashes (`\n` in `\nodejs\npx.CMD`)
        sample_exc = RuntimeError(
            "Kết xuất Video Đồ Họa Studio thất bại: Atelier (bespoke) Remotion render failed: "
            "Command '['C:\\\\Program Files\\\\nodejs\\\\npx.CMD', 'remotion', 'render', "
            "'C:\\\\Users\\\\AnhLapTrinh\\\\AppData\\\\Local\\\\EmTroLy\\\\Apps\\\\openmontage-video\\\\remotion-composer\\\\projects\\\\om-1\\\\index.tsx']' "
            "returned non-zero exit status 1.\n"
            "Bundling 100%\n"
            "Rendered 120/625, time remaining: 22s\n"
            "Error: A delayRender() \"Loading bundled Vietnamese BeVietnamPro fonts\" was called but not cleared after 28000ms."
        )
        summary = om_studio.summarize_studio_error(sample_exc, max_len=240)
        self.assertNotIn("npx.CMD", summary)
        self.assertNotIn("\\n", summary)
        self.assertNotIn("\\", summary)
        self.assertIn("delayRender()", summary)
        self.assertLessEqual(len(summary), 240)


if __name__ == "__main__":
    unittest.main()
