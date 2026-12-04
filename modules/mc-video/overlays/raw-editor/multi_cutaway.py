"""Build multi-scene 1080x1920 broadcast cutaway cards and seamless karaoke captions."""
from html import escape
import json
from pathlib import Path
import shutil
import tempfile
import textwrap
import wave

import pipeline as edit
from typography import FONT_CSS, FONT_FILE

BG_DIR = edit.HERE / "assets" / "cutaway_backgrounds"


def short_badge(text: str, max_words: int = 6, max_chars: int = 28) -> str:
    """Keep overlay pills concise so they sit cleanly on one tight line."""
    words = [w for w in str(text or "").strip().rstrip(".!?…").split() if w]
    picked = []
    for w in words[:max_words]:
        candidate = " ".join([*picked, w])
        if len(candidate) > max_chars and picked:
            break
        picked.append(w)
    return " ".join(picked)


def build_seamless_captions(voice_wav: Path, lines: list[str], cuts: list[list[float]], duration: float) -> list[dict]:
    """Split spoken sentences at natural acoustic energy dips and attach wordStarts."""
    try:
        import numpy as np
        with wave.open(str(voice_wav), "rb") as wf:
            sr = wf.getframerate()
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    except Exception:
        sr, pcm = 16000, None

    def find_split(t0: float, t1: float, ratio: float) -> float:
        center = t0 + (t1 - t0) * ratio
        if pcm is None:
            return round(center, 3)
        lo, hi = max(t0 + 0.32, center - 0.30), min(t1 - 0.32, center + 0.30)
        if hi <= lo:
            return round(center, 3)
        win = max(1, int(0.04 * sr))
        step = max(1, int(0.01 * sr))
        best_t, best_e = center, 1e9
        for s in range(int(lo * sr), int(hi * sr), step):
            chunk = pcm[max(0, s - win // 2): min(len(pcm), s + win // 2)]
            e = float((chunk * chunk).mean()) if len(chunk) else 0.0
            if e < best_e:
                best_e, best_t = e, s / sr
        return round(best_t, 3)

    def word_starts(t0: float, t1: float, text: str) -> list[float]:
        words = text.split()
        if not words:
            return []
        weights = [max(1.0, len(w.strip(".,!?;:()\"'“”")) ** 0.65) for w in words]
        total_w = sum(weights)
        span = max(0.04, t1 - t0 - 0.07)
        starts, acc = [], 0.0
        for w in weights:
            starts.append(round(min(max(0.0, t1 - t0 - 0.01), acc), 3))
            acc += span * (w / total_w)
        return starts

    captions = []
    for idx, (line, (raw_a, raw_b)) in enumerate(zip(lines, cuts)):
        a = round(max(0.0, float(raw_a)), 3)
        b = round(min(duration, float(raw_b)), 3)
        if b - a < 0.05:
            continue
        next_a = float(cuts[idx + 1][0]) if idx + 1 < len(cuts) else duration
        b_hold = round(min(duration, max(b, min(next_a - 0.04, b + 0.14))), 3)
        words = line.split()
        if len(words) <= 8 or b_hold - a < 1.35:
            captions.append({"start": a, "end": b_hold, "text": line, "wordStarts": word_starts(a, b_hold, line)})
            continue
        # Split into 2 balanced halves (prefer comma/conjunction near middle)
        mid_idx = len(words) // 2
        best_idx = mid_idx
        for cand in range(max(3, mid_idx - 2), min(len(words) - 2, mid_idx + 3)):
            if words[cand - 1].endswith((",", ";", ":", "?", "!")):
                best_idx = cand
                break
        part1 = " ".join(words[:best_idx]).strip()
        part2 = " ".join(words[best_idx:]).strip()
        mid_t = find_split(a, b_hold, len(words[:best_idx]) / len(words))
        if mid_t - a >= 0.15 and b_hold - mid_t >= 0.15:
            captions.append({"start": a, "end": mid_t, "text": part1, "wordStarts": word_starts(a, mid_t, part1)})
            captions.append({"start": mid_t, "end": b_hold, "text": part2, "wordStarts": word_starts(mid_t, b_hold, part2)})
        else:
            captions.append({"start": a, "end": b_hold, "text": line, "wordStarts": word_starts(a, b_hold, line)})
    return captions


def select_backgrounds(count: int) -> list[Path]:
    # Intentionally exclude bg_lifestyle.jpg so cutaway cards never display a second competing human face.
    order = ["bg_workflow.jpg", "bg_command.jpg", "bg_media.jpg"]
    available = [BG_DIR / name for name in order if (BG_DIR / name).is_file()]
    if not available:
        available = [p for p in (sorted(BG_DIR.glob("*.jpg")) + sorted(BG_DIR.glob("*.png"))) if "lifestyle" not in p.name.lower()]
    if not available:
        return []
    return [available[i % len(available)] for i in range(count)]


def render_cutaway_cards(project_dir: Path, project: dict, specs: list[dict], accent: str = "#7DE7FF") -> list[dict]:
    """Render 1080x1920 glassmorphic cutaway scene PNGs via HyperFrames snapshot."""
    if not specs:
        return []
    bgs = select_backgrounds(len(specs))
    gsap = edit.HERE / "node_modules" / "gsap" / "dist" / "gsap.min.js"
    cli, env = edit.hyperframes()

    with tempfile.TemporaryDirectory(prefix="pbai-cards-", ignore_cleanup_errors=True) as tmp:
        stage = Path(tmp)
        (stage / "fonts").mkdir(parents=True, exist_ok=True)
        for f in (FONT_CSS, FONT_FILE):
            shutil.copyfile(f, stage / "fonts" / f.name)
        shutil.copyfile(gsap, stage / "gsap.min.js")

        slides_html = []
        tl_js = []
        times = []
        for idx, spec in enumerate(specs):
            bg_tag = ""
            if idx < len(bgs):
                bg_name = f"bg_{idx}.jpg"
                shutil.copyfile(bgs[idx], stage / bg_name)
                bg_tag = f'<img class="bg" src="{bg_name}">'
            tag_txt = escape(str(spec.get("tag") or f"ĐIỂM CHÍNH 0{idx + 1}")[:36])
            head_txt = escape(str(spec.get("headline") or "")[:54])
            items = [str(x).strip()[:42] for x in (spec.get("items") or []) if str(x).strip()][:3]
            if len(items) == 2:
                body_html = (
                    f'<div class="flow">'
                    f'<div class="box"><div class="box-val">{escape(items[0])}</div></div>'
                    f'<div class="arrow">→</div>'
                    f'<div class="box active"><div class="box-val">{escape(items[1])}</div></div>'
                    f'</div>'
                )
            else:
                pills = "".join(
                    f'<div class="pill"><div class="pill-top"><span class="ok"></span>{escape(it)}</div></div>'
                    for it in (items or [head_txt])
                )
                body_html = f'<div class="pills">{pills}</div>'

            slides_html.append(
                f'<div id="s{idx}" class="slide clip" data-start="{idx}" data-duration="1" data-track-index="{idx}">'
                f'{bg_tag}<div class="shade"></div>'
                f'<div class="card">'
                f'<div class="tag"><span class="dot"></span>{tag_txt}</div>'
                f'<div class="headline">{head_txt}</div>'
                f'{body_html}'
                f'</div></div>'
            )
            for j in range(len(specs)):
                tl_js.append(f'tl.set("#s{j}",{{opacity:{1 if j == idx else 0}}},{idx});')
            times.append(f"{idx + 0.5:.1f}")

        html = f"""<!doctype html><html lang="vi"><head><meta charset="utf-8">
<link rel="stylesheet" href="fonts/be-vietnam-pro.css">
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{background:#091219;font-family:"Be Vietnam Pro",sans-serif;font-weight:600;font-synthesis:none}}
#stage{{position:relative;width:1080px;height:1920px;overflow:hidden;background:#0D202B;color:#F8FAFC;--acc:{escape(accent)}}}
.slide{{position:absolute;inset:0;width:1080px;height:1920px}}
.bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.shade{{position:absolute;inset:0;background:linear-gradient(180deg,rgba(7,15,24,.86) 0%,rgba(7,15,24,.62) 28%,rgba(7,15,24,.08) 46%,rgba(7,15,24,.12) 72%,rgba(7,15,24,.90) 92%,rgba(7,15,24,.96) 100%)}}
.card{{position:absolute;top:96px;left:68px;right:68px;padding:36px 40px;border-radius:34px;background:rgba(11,24,36,.84);border:2px solid rgba(125,231,255,.36);box-shadow:0 28px 64px rgba(3,9,16,.56)}}
.tag{{display:inline-flex;align-items:center;gap:12px;padding:9px 20px;border-radius:999px;background:rgba(125,231,255,.14);border:1.5px solid rgba(125,231,255,.42);color:var(--acc);font-size:23px;letter-spacing:.04em;margin-bottom:20px}}
.dot{{width:11px;height:11px;border-radius:50%;background:var(--acc);box-shadow:0 0 12px var(--acc)}}
.headline{{font-size:43px;line-height:1.2;color:#FFF;margin-bottom:24px}}
.flow{{display:flex;align-items:center;gap:16px}}
.box{{flex:1;padding:20px 22px;border-radius:20px;background:rgba(255,255,255,.07);border:1.5px solid rgba(255,255,255,.14)}}
.box.active{{background:rgba(125,231,255,.15);border-color:rgba(125,231,255,.55)}}
.box-val{{font-size:27px;line-height:1.28;color:#F8FAFC}}
.arrow{{width:52px;height:52px;border-radius:50%;flex-shrink:0;display:flex;align-items:center;justify-content:center;background:var(--acc);color:#0B1824;font-size:30px}}
.pills{{display:flex;gap:14px;flex-wrap:wrap}}
.pill{{flex:1;min-width:240px;padding:18px 20px;border-radius:20px;background:rgba(255,255,255,.07);border:1.5px solid rgba(110,231,183,.38)}}
.pill-top{{display:flex;align-items:center;gap:10px;font-size:26px;color:#FFF;line-height:1.28}}
.ok{{width:12px;height:12px;border-radius:50%;background:#34D399;flex-shrink:0;box-shadow:0 0 10px #34D399}}
</style></head><body>
<div id="stage" data-composition-id="cards" data-start="0" data-duration="{len(specs)}" data-width="1080" data-height="1920" data-fps="30">
{"".join(slides_html)}
</div>
<script src="gsap.min.js"></script>
<script>
window.__timelines = window.__timelines || {{}};
const tl = gsap.timeline({{paused:true}});
{"".join(tl_js)}
tl.to({{}},{{duration:{len(specs)}}},0);
window.__timelines.cards = tl;
</script></body></html>"""
        (stage / "index.html").write_text(html, encoding="utf-8")
        out_dir = stage / "snaps"
        raw_json = edit.run(
            [*cli, "snapshot", str(stage), "--at", ",".join(times), "--no-end", "--keep", "-o", str(out_dir), "--json"],
            cwd=stage,
            env=env,
            timeout=120,
        )
        # Parse trailing JSON object from hyperframes output
        brace = raw_json.find("{")
        parsed = json.loads(raw_json[brace:]) if brace >= 0 else {}
        frames = parsed.get("frames", [])
        created_assets = []
        for idx, frame_info in enumerate(frames):
            snap_path = Path(frame_info["path"])
            if snap_path.is_file():
                asset = edit.add_asset(project_dir, snap_path, f"Minh họa {idx + 1} · {specs[idx].get('headline', '')[:40]}", ".png")
                project["assets"].append(asset)
                created_assets.append(asset)
        return created_assets


def build_alternating_cutaways(project_dir: Path, project: dict, cues: list[tuple[int, dict]], duration: float, visual: dict) -> tuple[list[dict], list[dict]]:
    """Alternate Presenter <-> Full-frame Cutaway across spoken sentences, with hidden 2-camera zooms."""
    if len(cues) < 3:
        return [], []
    # Pick odd cue indices strictly between opening hook (0) and closing line (len-1)
    cut_indices = [1] if len(cues) == 3 else [i for i in range(1, len(cues) - 1, 2)][:3]
    if not cut_indices:
        return [], []

    raw_cards = visual.get("cutaways") if isinstance(visual.get("cutaways"), list) else []
    specs = []
    for pos, cue_pos in enumerate(cut_indices):
        _, cue = cues[cue_pos]
        card = raw_cards[pos] if pos < len(raw_cards) and isinstance(raw_cards[pos], dict) else {}
        text_clean = cue["text"].strip(" .,!?;:")
        words = text_clean.split()
        default_head = " ".join(words[:7]) if len(words) > 7 else text_clean
        chunks = [c.strip(" .,!?;:") for c in textwrap.wrap(text_clean, 34, break_long_words=False)[:2] if c.strip()]
        specs.append({
            "tag": card.get("tag") or f"ĐIỂM CHÍNH 0{pos + 1}",
            "headline": card.get("headline") or default_head,
            "items": card.get("items") if isinstance(card.get("items"), list) and len(card.get("items")) >= 2 else chunks,
        })

    assets = render_cutaway_cards(project_dir, project, specs, accent=visual.get("accent", "#7DE7FF"))
    if not assets:
        return [], []

    brolls = []
    for asset, cue_pos in zip(assets, cut_indices):
        prev_end = cues[cue_pos - 1][1]["end"]
        cur_start = cues[cue_pos][1]["start"]
        cur_end = cues[cue_pos][1]["end"]
        next_start = cues[cue_pos + 1][1]["start"]
        start = round((prev_end + cur_start) / 2, 3)
        end = round(min(duration - 0.8, (cur_end + next_start) / 2), 3)
        if end - start >= 0.9:
            brolls.append({"asset": asset["id"], "start": start, "end": end})

    # Place hidden 2-camera closeup cuts ("mode": "cut") on alternate MC return shots
    zooms = []
    for idx, pos in enumerate(range(2, len(cues), 4)):
        mc_cue = cues[pos][1]
        prev_broll = next((b for b in reversed(brolls) if b["end"] <= mc_cue["start"] + 0.25), None)
        next_broll = next((b for b in brolls if b["start"] >= mc_cue["end"] - 0.25), None)
        z_start = round(prev_broll["end"] - 0.25, 3) if prev_broll else round(mc_cue["start"], 3)
        z_end = round(next_broll["start"] + 0.25, 3) if next_broll else duration
        if z_end - z_start >= 1.2 and not any(z["end"] > z_start and z["start"] < z_end for z in zooms):
            zooms.append({"start": max(0.0, z_start), "end": min(duration, z_end), "scale": 1.07 if idx == 0 else 1.08, "mode": "cut"})

    return brolls, zooms
