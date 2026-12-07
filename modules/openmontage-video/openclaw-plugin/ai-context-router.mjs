import { randomUUID } from "node:crypto";
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const SESSION_TTL_MS = 2 * 60 * 60 * 1000;
const ATTACH_TTL_MS = 2 * 60 * 60 * 1000;
const MSG_TTL_MS = 25 * 60 * 1000;
const HANDOFF_TTL_MS = 3 * 60 * 1000;
const INTENT_CACHE_TTL_MS = 15_000;
const TURN_MEDIA_TTL_MS = 5 * 60 * 1000;
const DEFAULT_BASE_URL = "https://codex.anhlaptrinh.vn/v1";
const FAST_MODELS = ["gpt-6.2-astra", "cx/gpt-5.4", "gpt-5.4", "gpt-4o-mini", "gpt-4o"];

const VIDEO_DOMAIN_HINT_RE =
  /\b(?:video|clip|thuoc phim|reel|reels|tiktok|shorts|kich ban|ban nhap|ban dung|render|ket xuat|xuat mp4|mp4|do hoa|dohoa|videodohoa|vdh|omvideo|motion|studio|open\s*montage|mc|mcvideo|vdmc|videomc|nguoi dan|nguoidan|videonguoidan|videongan|vdn|vnai|xuongvideo|videoreel|avatar|khau hinh|long tieng|ghep video|cat khoang lang|b-roll|broll)\b/;

const EXPLICIT_VIDEO_SHORTCUT_RULES = [
  {
    targetApp: "mc-video",
    re: /^\/?(?:mcvideo|mc-video|vdmc|videomc|nguoidan|videonguoidan|mc)(?:$|[\s:,\-]+([\s\S]*))$/i,
  },
  {
    targetApp: "openmontage-video",
    re: /^\/?(?:videodohoa|video-do-hoa|vdh|dohoa|omvideo|om-video|openmontage)(?:$|[\s:,\-]+([\s\S]*))$/i,
  },
  {
    targetApp: "video-factory-ai",
    re: /^\/?(?:videongan|video-ngan|vdn|vnai|xuongvideo|xuong-video|videoreel|tao-video-reel|taovideoreel)(?:$|[\s:,\-]+([\s\S]*))$/i,
  },
];

const EXPLICIT_OTHER_SHORTCUT_RE =
  /^\/?(?:dangbai|dbdk|zaloqr|zalostatus|zalopair|addowner|fanpage|cskh|tudong|lichchay|n8n|codex|codeai|updateskills|khoskill|taoanh|anhai|giongdoc|tts|taoword|ebook|bocsub|transcript|cloneytb|gdrive)(?:$|[\s:,\-]+)/i;

export function parseExplicitAppShortcut(rawText) {
  const clean = stripReplyAndMediaTags(rawText);
  if (!clean) return null;
  const norm = plainVi(clean);
  if (!norm) return null;

  for (const rule of EXPLICIT_VIDEO_SHORTCUT_RULES) {
    if (!rule.re.test(norm)) continue;
    const rawMatch = /^\/?([^\s:,\-]+)(?:[\s:,\-]+([\s\S]*))?$/.exec(clean);
    return {
      kind: "video_app",
      targetApp: rule.targetApp,
      shortcut: (rawMatch?.[1] || norm.split(/[\s:,\-]+/)[0] || "").replace(/^\/+/, "").toLowerCase(),
      remainder: (rawMatch?.[2] || "").trim(),
    };
  }

  if (EXPLICIT_OTHER_SHORTCUT_RE.test(norm)) {
    const rawMatch = /^\/?([^\s:,\-]+)(?:[\s:,\-]+([\s\S]*))?$/.exec(clean);
    return {
      kind: "other_app",
      targetApp: "other",
      shortcut: (rawMatch?.[1] || norm.split(/[\s:,\-]+/)[0] || "").replace(/^\/+/, "").toLowerCase(),
      remainder: (rawMatch?.[2] || "").trim(),
    };
  }

  return null;
}

const SHORT_FOLLOWUP_HINT_RE =
  /\b(?:duyet|ok|oke|okay|oki|dong y|chot|trien|quat|lam|dung|xuat|sua|doi|thay|them|bo|rut gon|ngan|dai|xong chua|den dau|tien do|lau vay|sap xong|gui lai|xin lai|huy|thoi|khoan|doi anh|cho anh|anh nay|hinh nay|clip nay|cac video|cac clip|nhieu video|nhieu clip|may video|may clip|nhan dc|nhan duoc|xem dung|len kich ban)\b/;

export const INPUT_CLIP_VERIFY_RE =
  /\b(?:xem\s+dung|dung\s+(?:video|clip|tep|file|ko|khong|chua)|(?:ko|khong|chua)\s+nhan\s+(?:dc|duoc|du)|nhan\s+(?:dc|duoc|du)\s*(?:chua|ko|khong|may|bao\s+nhieu|video|clip)?|(?:img|vid|dsc|dji|pxl|mvi)_[a-z0-9_-]+|[^\s]+\.(?:mp4|mov|mkv|webm|m4v|avi)\b|video\s+moi\s+nhan|su\s+dung\s+lai\s+(?:video|clip)\s+cu|toan\s+nhan\s+(?:video|clip)\s+cu|dang\s+(?:giu|dung|chon)\s+(?:nhung\s+|may\s+)?(?:video|clip))\b/i;

export function plainVi(input) {
  return String(input ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

export function parseMediaDownloadFailure(rawText) {
  const m = /\[media unavailable:\s*([^\]]+)\]/i.exec(String(rawText ?? ""));
  if (!m) return null;
  const detail = m[1].trim();
  const partialMatch = /(\d+)\s+of\s+(\d+)\s+attachments?\s+could\s+not\s+be\s+downloaded/i.exec(detail);
  if (partialMatch) {
    const failedCount = Number(partialMatch[1]);
    const totalCount = Number(partialMatch[2]);
    return {
      failed: true,
      reason: failedCount < totalCount ? "partial_batch" : "all_batch_failed",
      failedCount,
      totalCount,
      detail,
    };
  }
  const oversizeMatch = /file\s+exceeds\s+([^\s]+(?:\s*[KMGT]?B)?)\s+limit/i.exec(detail);
  if (oversizeMatch) {
    return {
      failed: true,
      reason: "oversize",
      limitLabel: oversizeMatch[1].trim(),
      failedCount: 1,
      totalCount: 1,
      detail,
    };
  }
  return {
    failed: true,
    reason: "timeout",
    failedCount: 1,
    totalCount: 1,
    detail,
  };
}

export function hasMediaDownloadFailure(rawText) {
  return Boolean(parseMediaDownloadFailure(rawText));
}

export const BOT_RENDERED_MEDIA_RE =
  /^(?:om-[a-z0-9_-]{4,}|MC-Video-[a-z0-9_-]{4,}|mc-video-[a-z0-9_-]{4,}|vf-[a-z0-9_-]{4,}|reel-[a-z0-9_-]{4,})(?:---[0-9a-f-]{20,})?\.(?:mp4|mov|m4v|webm|mkv|avi)$/i;

export function isBotRenderedMediaPath(rawPath) {
  const s = String(rawPath ?? "").trim();
  if (!s) return false;
  const base = path.basename(s.replace(/\\/g, "/"));
  return BOT_RENDERED_MEDIA_RE.test(base);
}

export function resolveMediaPath(stateRoot, rawPath) {
  const s = String(rawPath ?? "").trim();
  if (!s) return "";
  if (/^media:\/\//i.test(s)) {
    const rel = s.replace(/^media:\/\/+/i, "").replace(/^\/+/, "");
    if (!rel) return "";
    const parts = rel.split("/").filter(Boolean);
    if (!stateRoot) return s;
    return parts[0]?.toLowerCase() === "media"
      ? path.join(stateRoot, ...parts)
      : path.join(stateRoot, "media", ...parts);
  }
  if (/^file:\/\//i.test(s)) {
    try {
      return fileURLToPath(s);
    } catch {
      return s;
    }
  }
  return s;
}

export function stripReplyAndMediaTags(rawText) {
  let text = String(rawText ?? "")
    .replace(/<media:[^>]+>/gi, "")
    .replace(/\[media (?:attached|unavailable):[^\]]*\]/gi, "")
    .replace(/\[(?:video|image|photo|audio|document|file|media)\s+attachment[^\]]*\]/gi, "")
    .trim();

  // Strip OpenClaw 2026.12+ channel envelope prefix: "[Telegram Name (@user) id:123 ...] Name (@user): ..."
  const envMatch = /^\[(?:Telegram|Zalo|WhatsApp|Discord|Slack)\s+([^\]]+)\]\s*/i.exec(text);
  if (envMatch) {
    const headerInner = envMatch[1];
    text = text.slice(envMatch[0].length).trim();
    const colonIdx = text.indexOf(":");
    if (colonIdx > 0 && colonIdx <= 80) {
      const candidateSpeaker = text.slice(0, colonIdx).trim();
      if (candidateSpeaker && headerInner.includes(candidateSpeaker)) {
        text = text.slice(colonIdx + 1).trim();
      }
    }
  }

  // Strip leading quoted blocks (> ...) or [Replying to ...] wrappers if present
  text = text.replace(/^\[(?:replying to|tra loi)[^\]]*\]\s*/i, "");
  const lines = text.split(/\r?\n/);
  const nonQuoteLines = lines.filter((line) => !/^\s*>/.test(line));
  if (nonQuoteLines.length > 0 && nonQuoteLines.join("\n").trim()) {
    text = nonQuoteLines.join("\n").trim();
  } else if (lines.every((line) => /^\s*>/.test(line) || !line.trim())) {
    text = "";
  }
  return text;
}

function unifiedFilePath(stateRoot) {
  return path.join(stateRoot, "unified-app-context.json");
}

function legacyPendingPath(stateRoot) {
  return path.join(stateRoot, "pending-video-approval.json");
}

function sessionId(accountId, sender) {
  return `${accountId || "emtroly"}:${String(sender).trim()}`;
}

async function readJsonSafe(filePath) {
  try {
    const raw = await readFile(filePath, "utf8");
    return JSON.parse(raw.replace(/^\uFEFF/, ""));
  } catch {
    return null;
  }
}

async function writeJsonAtomic(filePath, data) {
  const dir = path.dirname(filePath);
  await mkdir(dir, { recursive: true });
  const tmp = path.join(dir, `.${path.basename(filePath)}.${process.pid}.${randomUUID().slice(0, 8)}.tmp`);
  try {
    await writeFile(tmp, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 });
    await rename(tmp, filePath);
  } catch {
    await writeFile(filePath, JSON.stringify(data, null, 2) + "\n", { mode: 0o600 }).catch(() => {});
  } finally {
    await rm(tmp, { force: true }).catch(() => {});
  }
}

function serializeStateOp(fn) {
  const prev = globalThis.__emtrolyUnifiedStateQueue ?? Promise.resolve();
  const next = prev.then(fn, fn);
  globalThis.__emtrolyUnifiedStateQueue = next.catch(() => {});
  return next;
}

function getTurnMediaStore() {
  if (!globalThis.__emtrolyTurnMediaStore) {
    globalThis.__emtrolyTurnMediaStore = new Map();
  }
  return globalThis.__emtrolyTurnMediaStore;
}

function normalizeTurnMessageId(messageId) {
  const raw = String(messageId ?? "").trim();
  if (!raw) return "";
  const tailDigits = /(?:^|:)(\d+)$/.exec(raw);
  return tailDigits ? tailDigits[1] : raw;
}

export function noteInstantTurnMedia(stateRoot, accountId, sender, messageId, { images = [], clips = [] } = {}) {
  const resolvedImages = images.map((p) => resolveMediaPath(stateRoot, p)).filter(Boolean);
  const resolvedClips = clips
    .map((p) => resolveMediaPath(stateRoot, p))
    .filter((p) => p && !isBotRenderedMediaPath(p));
  if (!resolvedImages.length && !resolvedClips.length) return;
  const store = getTurnMediaStore();
  const now = Date.now();
  for (const [k, v] of store.entries()) {
    if (now - v.ts > TURN_MEDIA_TTL_MS) store.delete(k);
  }
  const normMsgId = normalizeTurnMessageId(messageId);
  const key = `${sessionId(accountId, sender)}:${normMsgId || "latest"}`;
  const existing = store.get(key);
  const uniq = (arr) => [...new Set(arr)];
  const merged = {
    ts: now,
    images: uniq([...(existing?.images || []), ...resolvedImages]),
    clips: uniq([...(existing?.clips || []), ...resolvedClips]),
  };
  store.set(key, merged);
  if (messageId && String(messageId) !== normMsgId) {
    store.set(`${sessionId(accountId, sender)}:${String(messageId)}`, merged);
  }
  store.set(`${sessionId(accountId, sender)}:latest`, merged);
}

export function getInstantTurnMedia(accountId, sender, messageId) {
  const store = getTurnMediaStore();
  const now = Date.now();
  const baseKey = sessionId(accountId, sender);
  const normMsgId = normalizeTurnMessageId(messageId);
  if (normMsgId) {
    for (const candId of [normMsgId, String(messageId ?? "").trim()].filter(Boolean)) {
      const exact = store.get(`${baseKey}:${candId}`);
      if (exact && now - exact.ts <= TURN_MEDIA_TTL_MS) return exact;
    }
    return { images: [], clips: [] };
  }
  const recent = store.get(`${baseKey}:latest`);
  if (recent && now - recent.ts <= 3_000) return recent;
  return { images: [], clips: [] };
}

function pruneSession(sess, now = Date.now(), stateRoot = "") {
  if (!sess || typeof sess !== "object") {
    return {
      activeApp: null,
      stage: "idle",
      jobId: "",
      storyboardId: "",
      topic: "",
      draftSummary: "",
      images: [],
      clips: [],
      recentMessages: [],
      handoff: null,
      holdForMoreMedia: false,
      lastMediaConsumedAt: 0,
      updatedAt: 0,
    };
  }
  const expired = now - Number(sess.updatedAt || 0) > SESSION_TTL_MS;
  const images = Array.isArray(sess.images)
    ? sess.images
        .filter((x) => x?.path && Number(x.expires || 0) > now)
        .map((x) => ({ ...x, path: resolveMediaPath(stateRoot, x.path), consumed: Boolean(x.consumed) }))
    : [];
  const clips = Array.isArray(sess.clips)
    ? sess.clips
        .filter((x) => x?.path && Number(x.expires || 0) > now)
        .map((x) => ({ ...x, path: resolveMediaPath(stateRoot, x.path), consumed: Boolean(x.consumed) }))
    : [];
  const recentMessages = Array.isArray(sess.recentMessages)
    ? sess.recentMessages
        .map((m) => (m && typeof m.text === "string" ? { ...m, text: stripReplyAndMediaTags(m.text) } : null))
        .filter((m) => m?.text && now - Number(m.ts || 0) < MSG_TTL_MS)
        .slice(-6)
    : [];
  const handoff =
    sess.handoff && now - Number(sess.handoff.ts || 0) < HANDOFF_TTL_MS ? sess.handoff : null;

  return {
    activeApp: expired ? null : sess.activeApp || null,
    stage: expired ? "idle" : sess.stage || "idle",
    jobId: expired ? "" : String(sess.jobId || ""),
    storyboardId: expired ? "" : String(sess.storyboardId || ""),
    topic: expired ? "" : String(sess.topic || ""),
    draftSummary: expired ? "" : String(sess.draftSummary || "").slice(0, 1400),
    images,
    clips,
    recentMessages,
    handoff,
    holdForMoreMedia: expired ? false : Boolean(sess.holdForMoreMedia),
    lastMediaConsumedAt: expired ? 0 : Number(sess.lastMediaConsumedAt || 0),
    updatedAt: Number(sess.updatedAt || 0),
  };
}

export function markMediaEntriesConsumed(entries) {
  return Array.isArray(entries) ? entries.map((x) => ({ ...x, consumed: true })) : [];
}

export function readUnifiedSession(stateRoot, accountId, sender) {
  return serializeStateOp(async () => {
    const doc = (await readJsonSafe(unifiedFilePath(stateRoot))) ?? {};
    const key = sessionId(accountId, sender);
    const sess = pruneSession(doc?.sessions?.[key], Date.now(), stateRoot);
    // Hydrate from legacy pending-video-approval.json if written by Python CLI (e.g. Video Ngắn AI make_reel.py)
    const legacy = await readJsonSafe(legacyPendingPath(stateRoot));
    const legacySenderMatch = !legacy?.sender || String(legacy.sender) === String(sender);
    const legacyAccountMatch = !legacy?.accountId || legacy.accountId === (accountId || "emtroly");
    if (
      legacy?.app &&
      legacySenderMatch &&
      legacyAccountMatch &&
      Date.now() - Number(legacy.updatedAt || 0) < SESSION_TTL_MS &&
      Number(legacy.updatedAt || 0) > Number(sess.updatedAt || 0)
    ) {
      sess.activeApp = legacy.app;
      sess.stage = "awaiting_approval";
      if (legacy.topic) sess.topic = String(legacy.topic);
      if (legacy.jobId) sess.jobId = String(legacy.jobId);
      sess.updatedAt = Number(legacy.updatedAt);
    }
    return sess;
  });
}

export function updateUnifiedSession(stateRoot, accountId, sender, updater) {
  return serializeStateOp(async () => {
    const file = unifiedFilePath(stateRoot);
    const doc = (await readJsonSafe(file)) ?? { version: 1, sessions: {} };
    if (!doc.sessions || typeof doc.sessions !== "object") doc.sessions = {};
    const key = sessionId(accountId, sender);
    const now = Date.now();
    const cur = pruneSession(doc.sessions[key], now, stateRoot);
    const patch = typeof updater === "function" ? updater(cur, now) : updater;
    const merged = pruneSession({ ...cur, ...patch, updatedAt: now }, now, stateRoot);
    doc.sessions[key] = merged;
    await writeJsonAtomic(file, doc);

    if (merged.stage === "awaiting_approval" && merged.activeApp) {
      await writeJsonAtomic(legacyPendingPath(stateRoot), {
        app: merged.activeApp,
        accountId: accountId || "emtroly",
        sender: String(sender),
        jobId: merged.jobId || merged.storyboardId || "",
        topic: merged.topic || "",
        updatedAt: now,
      }).catch(() => {});
    } else if (merged.stage !== "awaiting_approval") {
      const leg = await readJsonSafe(legacyPendingPath(stateRoot));
      if (
        leg &&
        (!leg.sender || String(leg.sender) === String(sender)) &&
        (!leg.accountId || leg.accountId === (accountId || "emtroly"))
      ) {
        await rm(legacyPendingPath(stateRoot), { force: true }).catch(() => {});
      }
    }
    return merged;
  });
}

export function recordInboundTurn(stateRoot, accountId, sender, { text = "", images = [], clips = [] } = {}) {
  const cleanText = stripReplyAndMediaTags(text);
  const normText = plainVi(cleanText);
  const resolvedImages = images.map((p) => resolveMediaPath(stateRoot, p)).filter(Boolean);
  const resolvedClips = clips
    .map((p) => resolveMediaPath(stateRoot, p))
    .filter((p) => p && !isBotRenderedMediaPath(p));
  return updateUnifiedSession(stateRoot, accountId, sender, (cur, now) => {
    // Multi-video batch isolation:
    // - Clips/images already consumed by a previous draft or render (`consumed: true`) are AUTOMATICALLY replaced
    //   when the user uploads a new batch (unless the user explicitly asked to append more clips or triggered `hold_for_media`).
    // - Multiple videos sent together in an album OR sent one-by-one consecutively before drafting (`consumed: false`)
    //   accumulate cleanly in exact chronological upload order (`1 -> 2 -> 3...`) up to 12 files!
    const UNCONSUMED_BATCH_GAP_MS = 20 * 60 * 1000;
    const LEGACY_DONE_STALE_MS = 10 * 60 * 1000;
    const isExplicitAppend =
      Boolean(cur.holdForMoreMedia) ||
      /\b(?:them|bo\s+sung|gop\s+them|ghep\s+them|gui\s+them)\s+(?:may\s+|vai\s+|\d+\s+)?(?:video|clip|anh|hinh|tep)\b/.test(
        normText
      );

    const isItemConsumed = (x) => {
      if (x?.consumed === true) return true;
      if (
        (cur.stage === "done" || cur.stage === "idle") &&
        Number(cur.lastMediaConsumedAt || 0) > 0 &&
        Number(x?.addedAt || 0) <= Number(cur.lastMediaConsumedAt || 0)
      ) {
        return true;
      }
      if (
        (cur.stage === "done" || cur.stage === "idle") &&
        Number(x?.addedAt || 0) > 0 &&
        now - Number(x.addedAt) > LEGACY_DONE_STALE_MS
      ) {
        return true;
      }
      return false;
    };

    const mergeSmartMedia = (existing, incoming) => {
      if (!incoming.length) return existing;
      let baseList;
      if (isExplicitAppend) {
        baseList = existing.map((x) => ({ ...x, consumed: false }));
      } else {
        const unconsumed = existing.filter((x) => !isItemConsumed(x));
        const newestUnconsumedAt = unconsumed.reduce(
          (mx, x) => Math.max(mx, Number(x.addedAt || (Number(x.expires || 0) - ATTACH_TTL_MS) || 0)),
          0
        );
        baseList =
          unconsumed.length > 0 && (newestUnconsumedAt === 0 || now - newestUnconsumedAt <= UNCONSUMED_BATCH_GAP_MS)
            ? unconsumed
            : [];
      }

      const byPath = new Map(baseList.map((x) => [x.path, x]));
      for (const rawP of incoming) {
        const p = String(rawP);
        if (byPath.has(p)) {
          // Preserve relative order on duplicate multi-plugin `message_received` hooks for the same album
          byPath.set(p, { ...byPath.get(p), path: p, addedAt: now, expires: now + ATTACH_TTL_MS, consumed: false });
        } else {
          byPath.set(p, { path: p, addedAt: now, expires: now + ATTACH_TTL_MS, consumed: false });
        }
      }
      return [...byPath.values()].slice(-12);
    };

    const nextImages = mergeSmartMedia(cur.images, resolvedImages);
    const nextClips = mergeSmartMedia(cur.clips, resolvedClips);
    const nextMsgs = [...cur.recentMessages];
    if (cleanText && !cleanText.startsWith("/")) {
      const lastMsg = nextMsgs[nextMsgs.length - 1];
      if (!lastMsg || lastMsg.text !== cleanText || now - lastMsg.ts > 2000) {
        nextMsgs.push({ text: cleanText.slice(0, 600), ts: now });
      }
    }
    return {
      images: nextImages,
      clips: nextClips,
      recentMessages: nextMsgs.slice(-6),
      ...(resolvedClips.length > 0 || resolvedImages.length > 0 ? { holdForMoreMedia: false } : {}),
    };
  });
}

async function parseDotEnv(envFile) {
  const out = {};
  try {
    const raw = await readFile(envFile, "utf8");
    for (const line of raw.split(/\r?\n/)) {
      const trimmed = line.trim();
      if (!trimmed || trimmed.startsWith("#") || !trimmed.includes("=")) continue;
      const idx = trimmed.indexOf("=");
      const k = trimmed.slice(0, idx).trim();
      const v = trimmed.slice(idx + 1).trim().replace(/^['"]|['"]$/g, "");
      if (k && v) out[k] = v;
    }
  } catch {
    // ignore missing .env
  }
  return out;
}

function cleanApiKey(raw) {
  let s = String(raw ?? "")
    .replace(/^\uFEFF/, "")
    .trim()
    .replace(/^['"]+|['"]+$/g, "")
    .trim();
  if (/^bearer\s+/i.test(s)) {
    s = s.replace(/^bearer\s+/i, "").trim().replace(/^['"]+|['"]+$/g, "").trim();
  }
  if (!s || /[\r\n\s]/.test(s)) return "";
  const low = s.toLowerCase();
  if (low === "your_key_here" || low === "none" || low === "null") return "";
  if (low.startsWith("sk-your") || low.startsWith("${") || low.startsWith("{") || low.startsWith("<")) return "";
  return s;
}

export async function resolveAiEndpoint(stateRoot, appEnvDir = "") {
  const candidates = [];
  const addCandidate = (baseUrl, apiKey, model) => {
    const cleanKey = cleanApiKey(apiKey);
    if (!cleanKey) return;
    if (candidates.some((c) => c.apiKey === cleanKey)) return;
    candidates.push({
      baseUrl: String(baseUrl || DEFAULT_BASE_URL).replace(/\/+$/, ""),
      apiKey: cleanKey,
      model: model || FAST_MODELS[0],
    });
  };

  if (appEnvDir) {
    const envVars = await parseDotEnv(path.join(appEnvDir, ".env"));
    const envBase = envVars.OPENAI_BASE_URL || envVars.PBAI_CODEX_BASE_URL || DEFAULT_BASE_URL;
    const envModel = envVars.OPENAI_CHAT_MODEL || FAST_MODELS[0];
    for (const k of [envVars.OPENAI_API_KEY, envVars.PBAI_CODEX_API_KEY, envVars.TOKEN_CODEX_API_KEY]) {
      addCandidate(envBase, k, envModel);
    }
  }

  let secretKey = "";
  try {
    secretKey = cleanApiKey(await readFile(path.join(stateRoot, "member-provider.secret"), "utf8"));
  } catch {
    secretKey = "";
  }

  const ocCfg = await readJsonSafe(path.join(stateRoot, "openclaw.json"));
  const providers = ocCfg?.models?.providers ?? {};
  for (const name of ["customer", "9router", "codex", "openai"]) {
    const prov = providers[name];
    if (!prov || typeof prov !== "object" || !prov.baseUrl) continue;
    const rawKey = typeof prov.apiKey === "string" ? prov.apiKey.trim() : "";
    const apiKey = !rawKey || rawKey.startsWith("${") || rawKey.startsWith("{") ? secretKey : rawKey;
    const models = Array.isArray(prov.models)
      ? prov.models
          .map((m) => String(m?.id || ""))
          .filter((id) => id && !id.toLowerCase().includes("image"))
      : [];
    addCandidate(prov.baseUrl, apiKey, models[0] || FAST_MODELS[0]);
  }

  if (secretKey) {
    addCandidate(DEFAULT_BASE_URL, secretKey, FAST_MODELS[0]);
  }

  if (!candidates.length) return null;
  return {
    ...candidates[0],
    fallbackEndpoints: candidates.slice(1),
  };
}

export function shouldConsultAiRouter(rawText, unifiedSession) {
  const clean = stripReplyAndMediaTags(rawText);
  if (!clean) return false;
  const shortcut = parseExplicitAppShortcut(clean);
  if (shortcut) {
    if (shortcut.kind === "video_app") return true;
    return Boolean(unifiedSession?.activeApp);
  }
  if (clean.startsWith("/")) return false;
  const norm = plainVi(clean);

  if (unifiedSession?.handoff?.targetApp) return true;
  if (unifiedSession?.stage === "awaiting_approval" && unifiedSession?.activeApp) return true;
  if (unifiedSession?.stage === "awaiting_media" && unifiedSession?.activeApp) return true;
  if (unifiedSession?.stage === "rendering" && unifiedSession?.activeApp) return true;
  if ((unifiedSession?.images?.length || 0) > 0 || (unifiedSession?.clips?.length || 0) > 0) {
    if (VIDEO_DOMAIN_HINT_RE.test(norm) || SHORT_FOLLOWUP_HINT_RE.test(norm)) return true;
  }
  if (
    unifiedSession?.stage === "done" &&
    unifiedSession?.activeApp &&
    Date.now() - Number(unifiedSession.updatedAt || 0) < 30 * 60 * 1000 &&
    clean.length <= 90 &&
    SHORT_FOLLOWUP_HINT_RE.test(norm)
  ) {
    return true;
  }
  return VIDEO_DOMAIN_HINT_RE.test(norm);
}

function inferTargetAppFromText(norm, fallbackApp = null) {
  if (
    /\b(?:open\s*montage(?:inc)?|videodohoa|vdh|dohoa|omvideo|(?:video|clip|thuoc phim)\s+do\s+hoa|do\s+hoa\s+(?:studio|chuyen\s+dong|video|remotion)|motion\s+graphics?|studio\s+pro|ghep\s+(?:nhieu\s+)?(?:video|clip)|cat\s+khoang\s+lang)\b/.test(
      norm
    )
  ) {
    return "openmontage-video";
  }
  if (
    /\b(?:video\s+nguoi\s+dan|nguoi\s+dan\s+ai|mc[\s-]*video|vdmc|videomc|nguoidan|videonguoidan|video\s+mc|\bmc\b|nguoi\s+dan|nguoi\s+ao|avatar|khau\s+hinh|video\s+tho|clip\s+tho|giu\s+(?:nguyen\s+)?giong\s+goc)\b/.test(
      norm
    )
  ) {
    return "mc-video";
  }
  if (
    /\b(?:video\s+ngan(?:\s+ai)?|videongan|vdn|vnai|xuongvideo|videoreel|xuong\s+video|video[\s-]*factory|tao-video-reel|taovideoreel|nhan\s+vat\s+ai)\b/.test(
      norm
    )
  ) {
    return "video-factory-ai";
  }
  return fallbackApp;
}

function stripLeadingExplicitAppPrefix(cleanText) {
  let s = String(cleanText ?? "").trim();
  // Strip optional leading cancel-previous-app clause ("Thôi đừng làm MC nữa, ")
  s = s.replace(
    /^(?:thoi\s+)?(?:dung|khong)\s+(?:lam|dung|tao)\s+(?:ung\s+dung\s+)?(?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc|mc|video\s+do\s+hoa(?:\s+studio)?|vdh|videodohoa|video\s+ngan(?:\s+ai)?|vdn|videongan)(?:\s+nua)?[,\s.;-]*/i,
    ""
  );
  // Strip explicit switch/use app prefix ("chuyển qua làm Video Đồ Họa", "dùng video mc...")
  s = s.replace(
    /^(?:(?:em\s+oi|anh\s+muon|cho\s+anh|giup\s+anh|bay\s+gio|gio|tiep\s+theo)[,\s]+)*(?:hay\s+)?(?:dung|su\s+dung|chuyen\s+(?:sang|qua)(?:\s+lam|\s+dung|\s+tao)?|doi\s+(?:sang|qua)(?:\s+lam|\s+dung|\s+tao)?|lam\s+bang|tao\s+bang)\s+(?:ung\s+dung\s+)?(?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc|nguoi\s+dan(?:\s+ai|\s+ao)?|mc(?:\s+ao|\s+ai)?|video\s+do\s+hoa(?:\s+studio)?|open\s*montage|vdh|videodohoa|video\s+ngan(?:\s+ai)?|xuong\s+video(?:\s+ai)?|vdn|videongan)[\s:,\-]*/i,
    ""
  );
  // Strip trailing pure filler particles if nothing substantive remains ("đi em", "nhé", "giúp anh")
  const checkFiller = plainVi(s).replace(
    /^(?:di(?:\s+em)?|em\s+nhe|nhe|nha|giup\s+anh|cho\s+anh|luon(?:\s+di)?(?:\s+em)?)[!.?\s]*$/i,
    ""
  );
  if (!checkFiller.trim()) return "";
  return s.trim();
}

export function heuristicFallbackClassify(cleanText, unifiedSession) {
  const norm = plainVi(cleanText);
  const activeApp = unifiedSession?.activeApp || null;
  const stage = unifiedSession?.stage || "idle";
  const explicitApp = inferTargetAppFromText(norm, null);

  if (/^(?:xoa|bo)\s+(?:tep|anh|hinh|video|clip)\b/.test(norm)) {
    return { intent: "clear_attachments", target_app: activeApp || explicitApp };
  }

  // If user explicitly names a DIFFERENT video app than activeApp:
  if (explicitApp && activeApp && explicitApp !== activeApp && !norm.endsWith("?")) {
    const strippedTopic = stripLeadingExplicitAppPrefix(cleanText);
    const asksCarryCurrentDraft =
      stage === "awaiting_approval" &&
      /\b(?:kich\s+ban\s+nay|chu\s+de\s+nay|noi\s+dung\s+nay|ban\s+nhap\s+nay)\b/.test(norm);
    const mergedTopic =
      asksCarryCurrentDraft || strippedTopic.length < 8
        ? (stage === "awaiting_approval" ? unifiedSession?.topic : "") || cleanText
        : strippedTopic;
    return {
      intent: "switch_app",
      target_app: explicitApp,
      merged_topic: mergedTopic,
    };
  }

  if (stage === "awaiting_approval" && activeApp) {
    if (/\b(?:huy|thoi\s+khong\s+lam|dung\s+lam\s+nua|bo\s+kich\s+ban)\b/.test(norm)) {
      return {
        intent: "cancel",
        target_app: activeApp,
        reply_text: "Dạ em đã hủy bản nháp hiện tại. Khi nào anh cần tạo video mới cứ nhắn em nhé!",
      };
    }
    if (/\b(?:khoan|tu\s+tu|doi\s+(?:anh|a)\s+gui|de\s+(?:anh|a)\s+gui\s+them)\b/.test(norm)) {
      return {
        intent: "hold_for_media",
        target_app: activeApp,
        reply_text: "Dạ vâng anh, anh cứ gửi thêm ảnh hoặc video vào đây nhé, em vẫn giữ sẵn kịch bản chờ anh ạ!",
      };
    }
    const hasEditCue =
      /\b(?:sua|doi|thay|rut\s+gon|ngan\s+hon|dai\s+hon|them|bo|chinh|viet\s+lai|canh\s*\d+|cau\s*\d+|buoc\s*\d+)\b/.test(
        norm
      );
    const hasApproveCue =
      /\b(?:duyet|ok|oke|okay|oki|dong\s+y|chot|trien|quat\s+luon|(?:lam|dung|xuat|render)(?:\s+(?:video|mp4|clip|ban\s+dung))?\s+(?:luon|di|ngay)|on\s+ap|chuan\s+roi|duoc\s+roi)\b/.test(
        norm
      );
    if (hasEditCue && hasApproveCue) {
      return {
        intent: "edit_and_approve",
        target_app: activeApp,
        edit_instructions: cleanText,
      };
    }
    if (hasApproveCue && cleanText.length <= 72) {
      return { intent: "approve", target_app: activeApp };
    }
    if (hasEditCue) {
      return { intent: "edit_draft", target_app: activeApp, edit_instructions: cleanText };
    }
  }

  if (activeApp && /\b(?:xong\s+chua|den\s+dau|tien\s+do|sap\s+xong|lau\s+vay|lau\s+the|co\s+video\s+chua)\b/.test(norm)) {
    return { intent: "check_status", target_app: activeApp };
  }
  const hasUnconsumedClips = (unifiedSession?.clips ?? []).some((c) => !c.consumed);
  if (
    activeApp &&
    /\b(?:gui\s+lai|xin\s+lai)\b/.test(norm) &&
    !INPUT_CLIP_VERIFY_RE.test(norm) &&
    !hasUnconsumedClips
  ) {
    return { intent: "resend_video", target_app: activeApp };
  }
  if (activeApp && /\b(?:lam\s+lai|dung\s+lai|xuat\s+lai|render\s+lai)\b/.test(norm)) {
    return {
      intent: "create_new",
      target_app: explicitApp || activeApp,
      merged_topic: unifiedSession?.topic || cleanText,
    };
  }
  const defaultCreateApp =
    explicitApp || (hasUnconsumedClips ? "openmontage-video" : activeApp === "openmontage-video" ? "openmontage-video" : null);
  if (defaultCreateApp && VIDEO_DOMAIN_HINT_RE.test(norm) && !norm.endsWith("?")) {
    return { intent: "create_new", target_app: defaultCreateApp, merged_topic: cleanText };
  }
  return { intent: "general_chat", target_app: "other" };
}

function getSharedIntentCache() {
  if (!globalThis.__emtrolyAiIntentCache) {
    globalThis.__emtrolyAiIntentCache = new Map();
  }
  return globalThis.__emtrolyAiIntentCache;
}

export async function classifyContextualIntent({
  stateRoot,
  appEnvDir = "",
  accountId = "emtroly",
  sender,
  userMessage,
  unifiedSession,
}) {
  const clean = stripReplyAndMediaTags(userMessage);
  const norm = plainVi(clean);

  // Instant 0ms deterministic routing when user starts message with an explicit app shortcut
  const shortcut = parseExplicitAppShortcut(clean);
  if (shortcut) {
    if (shortcut.kind === "video_app") {
      return {
        intent: "create_new",
        target_app: shortcut.targetApp,
        merged_topic: shortcut.remainder,
        from_shortcut: true,
        shortcut: shortcut.shortcut,
        source: "shortcut",
      };
    }
    return {
      intent: "general_chat",
      target_app: "other",
      from_shortcut: true,
      shortcut: shortcut.shortcut,
      source: "shortcut",
    };
  }

  // Check active cross-plugin handoff first (0ms)
  if (unifiedSession?.handoff?.targetApp && Date.now() - Number(unifiedSession.handoff.ts || 0) < HANDOFF_TTL_MS) {
    return {
      intent: "create_new",
      target_app: unifiedSession.handoff.targetApp,
      merged_topic: unifiedSession.handoff.prompt || unifiedSession.topic || clean,
      from_handoff: true,
    };
  }

  // Deterministic explicit video-app creation/switch guard (0ms, zero old-topic pollution):
  // e.g. after creating Video Đồ Họa, user says "dùng video mc tạo video 15s hướng dẫn chăm sóc vợ bầu" or "Thôi đừng làm MC nữa, chuyển qua làm Video Đồ Họa đi em"
  const explicitApp = !norm.endsWith("?") ? inferTargetAppFromText(norm, null) : null;
  const hasExplicitCreateOrSwitchVerb =
    /\b(?:tao|lam|dung|quay|xuat|soan|viet|chuyen\s+(?:sang|qua)|doi\s+(?:sang|qua)|su\s+dung)\b/.test(norm);
  if (explicitApp && hasExplicitCreateOrSwitchVerb && explicitApp !== unifiedSession?.activeApp) {
    const strippedNewTopic = stripLeadingExplicitAppPrefix(clean);
    if (unifiedSession?.activeApp) {
      const asksCarryDraft =
        unifiedSession?.stage === "awaiting_approval" &&
        /\b(?:kich\s+ban\s+nay|chu\s+de\s+nay|noi\s+dung\s+nay|ban\s+nhap\s+nay)\b/.test(norm);
      const mergedSwitchTopic =
        asksCarryDraft || strippedNewTopic.length < 8
          ? (unifiedSession?.stage === "awaiting_approval" ? unifiedSession?.topic : "") || clean
          : strippedNewTopic;
      return {
        intent: "switch_app",
        target_app: explicitApp,
        merged_topic: mergedSwitchTopic,
        source: "fast_explicit_switch",
      };
    }
    return {
      intent: "create_new",
      target_app: explicitApp,
      merged_topic: strippedNewTopic.length >= 6 ? strippedNewTopic : clean,
      source: "fast_explicit_app",
    };
  }

  // Instant <1ms fast-path for single-word exact approvals when awaiting approval
  if (
    unifiedSession?.stage === "awaiting_approval" &&
    unifiedSession?.activeApp &&
    /^(?:duyet|ok|oke|okay|oki|dong y|chot)[!.?\s]*$/.test(norm)
  ) {
    return { intent: "approve", target_app: unifiedSession.activeApp, source: "fast_exact" };
  }

  // Deduplicate across multiple plugins inspecting the exact same inbound message
  const cache = getSharedIntentCache();
  const cacheKey = `${accountId}:${sender}:${unifiedSession?.activeApp || ""}:${unifiedSession?.stage || ""}:${clean}`;
  const cached = cache.get(cacheKey);
  if (cached && Date.now() - cached.ts < INTENT_CACHE_TTL_MS) {
    return cached.promise;
  }

  const workPromise = (async () => {
    if (process.env.EMTROLY_AI_ROUTER_MOCK_JSON) {
      try {
        return JSON.parse(process.env.EMTROLY_AI_ROUTER_MOCK_JSON);
      } catch {
        // ignore invalid mock
      }
    }

    const endpoint = await resolveAiEndpoint(stateRoot, appEnvDir);
    if (!endpoint) {
      return heuristicFallbackClassify(clean, unifiedSession);
    }

    const recentTextSummary = (unifiedSession?.recentMessages || [])
      .slice(-4)
      .map((m) => `- "${m.text}"`)
      .join("\n");

    const systemPrompt =
      "Bạn là Bộ Điều Phối Ngữ Cảnh AI (AI Context Router) của hệ thống Em Trợ Lý trên Telegram.\n" +
      "Nhiệm vụ: Đọc ngữ cảnh phiên hiện tại và câu người dùng vừa nhắn (hiểu tự nhiên tiếng Việt, từ viết tắt như 'a'='anh', 'e'='em', 'ko'='không', 'dc'='được', khẩu ngữ như 'ổn áp', 'triển thôi', 'quất luôn', câu gộp nhiều ý), sau đó trả về DUY NHẤT 1 JSON hợp lệ.\n\n" +
      "3 ứng dụng Video trong hệ thống (kèm các tên viết tắt chính thức):\n" +
      '- "openmontage-video": Video Đồ Họa Studio — viết tắt: `videodohoa`, `vdh`, `dohoa`, `omvideo`, `openmontage` (Motion graphics đa cảnh Remotion, infographic, B-Roll điện ảnh, lồng giọng đọc thuyết minh trên nền video quay sẵn người dùng gửi, hoặc ghép nối/cắt khoảng lặng video quay sẵn — MẶC ĐỊNH ƯU TIÊN SỐ 1 khi phiên đang có video clip đính kèm `số video clip vừa đính kèm > 0` mà người dùng không nêu rõ MC/nhân vật AI).\n' +
      '- "mc-video": Video Người Dẫn AI — viết tắt: `mcvideo`, `vdmc`, `mc`, `nguoidan` (MC ảo / avatar khẩu hình thuyết trình kèm thẻ minh họa, hoặc dựng clip thô giữ giọng gốc).\n' +
      '- "video-factory-ai": Video Ngắn AI — viết tắt: `videongan`, `vdn`, `vnai`, `xuongvideo` (Video Reels/TikTok kể chuyện tạo bằng ảnh nhân vật AI xuyên suốt các cảnh — chỉ mặc định khi KHÔNG có video clip đính kèm và khách nói "tạo video ngắn/reel" chung chung không nêu đồ họa hay MC).\n\n' +
      "Các `intent` hợp lệ:\n" +
      '- "approve": Người dùng đồng ý/duyệt bản nháp đang chờ để bắt đầu dựng video (VD: "A duyệt nhé", "ok triển đi e", "ổn đó xuất luôn", "chốt nha", "làm đi em").\n' +
      '- "edit_draft": Người dùng góp ý sửa nội dung kịch bản đang chờ duyệt và muốn xem lại bản nháp mới trước khi dựng (điền rõ yêu cầu sửa vào `edit_instructions`).\n' +
      '- "edit_and_approve": Người dùng VỪA dặn chỉnh sửa nhẹ VỪA bảo làm/xuất video luôn trong cùng 1 câu (VD: "câu 2 hơi dài rút gọn chút rồi làm luôn cho anh nhé", "đổi sang khung dọc rồi xuất luôn đi e"). Điền yêu cầu sửa vào `edit_instructions`.\n' +
      '- "check_status": Hỏi tiến độ bản dựng (VD: "xong chưa e?", "ủa lâu vậy?", "đến đâu rồi?", "sắp có video chưa?").\n' +
      '- "resend_video": Yêu cầu gửi lại file video thành phẩm MP4 mà hệ thống vừa kết xuất xong (VD: "gửi lại video thành phẩm vừa làm giúp anh"). TUYỆT ĐỐI KHÔNG chọn resend_video khi người dùng đang hỏi kiểm tra tệp đầu vào vừa tải lên như "gửi lại video IMG_4063.mp4 xem đúng ko", "nhận được mấy video chưa", "vẫn dùng lại video cũ à".\n' +
      '- "clear_attachments": Yêu cầu xóa/bỏ ảnh hoặc video đính kèm trước đó.\n' +
      '- "hold_for_media": Báo chờ/tạm hoãn để gửi thêm ảnh hoặc gửi nhiều video clip (VD: "khoan từ từ để a gửi thêm 2 video nữa"). Viết câu đáp lịch sự vào `reply_text`.\n' +
      '- "switch_app": Đang ở 1 app nhưng muốn chuyển chủ đề/kịch bản/ảnh hiện tại sang app video khác (VD: "thôi đừng làm MC nữa, lấy kịch bản này qua làm Video Đồ Họa đi"). Đặt `target_app` là app đích và `merged_topic` là chủ đề đầy đủ.\n' +
      '- "cancel": Hủy bỏ bản nháp hiện tại, không làm nữa. Viết câu đáp lịch sự vào `reply_text`.\n' +
      '- "create_new": Yêu cầu tạo một video mới (không phải sửa bản nháp cũ). Đặt `target_app` đúng 1 trong 3 app trên và gộp ngữ cảnh tin nhắn gần nhất vào `merged_topic`.\n' +
      '- "general_chat": Câu hỏi hoặc trò chuyện khác không phải thao tác trên ứng dụng video (VD: hỏi thời tiết, code, đăng bài, Zalo, tài liệu...). Đặt `target_app`: "other".\n\n' +
      "Chỉ trả về JSON:\n" +
      '{"intent":"...","target_app":"openmontage-video|mc-video|video-factory-ai|other","edit_instructions":"","merged_topic":"","reply_text":""}';

    const unconsumedClips = (unifiedSession?.clips || []).filter((c) => !c?.consumed);
    const stagedClipNames = unconsumedClips
      .map((c) => path.basename(String(c?.path || "")).replace(/---[0-9a-f-]{20,}(?=\.[^.]+$)/i, ""))
      .filter(Boolean);
    const unconsumedClipCount = unconsumedClips.length;
    const isFinishedStage = unifiedSession?.stage === "done" || unifiedSession?.stage === "idle";

    const userContextPayload =
      `[TRẠNG THÁI HIỆN TẠI]\n` +
      `- activeApp: ${unifiedSession?.activeApp || "none"}\n` +
      `- stage: ${unifiedSession?.stage || "idle"}\n` +
      `- topic hiện tại: ${isFinishedStage ? "(phiên trước đã hoàn tất)" : unifiedSession?.topic || "(trống)"}\n` +
      `- tóm tắt kịch bản nháp: ${isFinishedStage ? "(phiên trước đã hoàn tất)" : (unifiedSession?.draftSummary || "(trống)").slice(0, 600)}\n` +
      `- số ảnh mới chưa dựng: ${(unifiedSession?.images || []).filter((i) => !i?.consumed).length}\n` +
      `- số video clip vừa đính kèm: ${unconsumedClipCount} (tên file mới: ${stagedClipNames.join(", ") || "không có"})\n` +
      `- các tin nhắn gần đây:\n${isFinishedStage ? "(không có)" : recentTextSummary || "(không có)"}\n\n` +
      `[TIN NHẮN MỚI CỦA NGƯỜI DÙNG]\n"${clean}"`;

    const fetchFn = globalThis.__EMTROLY_AI_FETCH || globalThis.fetch;
    const endpointsToTry = [endpoint, ...(endpoint.fallbackEndpoints || [])];

    for (const ep of endpointsToTry) {
      const modelsToTry = [ep.model, ...FAST_MODELS.filter((m) => m !== ep.model)].slice(0, 2);
      let authRejected = false;
      for (const model of modelsToTry) {
        try {
          const res = await fetchFn(`${ep.baseUrl}/chat/completions`, {
            method: "POST",
            headers: {
              Authorization: `Bearer ${ep.apiKey}`,
              "Content-Type": "application/json",
              "User-Agent": "EmTroLy-AIContextRouter/2.0",
            },
            body: JSON.stringify({
              model,
              temperature: 0,
              max_tokens: 280,
              reasoning_effort: "low",
              messages: [
                { role: "system", content: systemPrompt },
                { role: "user", content: userContextPayload },
              ],
            }),
            signal: AbortSignal.timeout(16_000),
          });
          if (res.status === 401 || res.status === 403) {
            authRejected = true;
            break;
          }
          if (!res.ok) continue;
          const body = await res.json();
        let content = String(body?.choices?.[0]?.message?.content ?? "").trim();
        if (content.startsWith("```")) {
          content = content.replace(/^```(?:json)?\s*|\s*```$/gi, "").trim();
        }
        const first = content.indexOf("{");
        const last = content.lastIndexOf("}");
        if (first >= 0 && last > first) {
          const parsed = JSON.parse(content.slice(first, last + 1));
          if (parsed && typeof parsed.intent === "string") {
            if (!parsed.target_app && unifiedSession?.activeApp) {
              parsed.target_app = unifiedSession.activeApp;
            }
            if (parsed.intent === "resend_video" && INPUT_CLIP_VERIFY_RE.test(norm)) {
              parsed.intent = "general_chat";
            }
            // video-factory-ai only generates static AI images and cannot use user-uploaded .mp4/.mov clips.
            // When user attached real video clips and didn't explicitly ask for video-factory-ai or mc-video, route to openmontage-video!
            if (unconsumedClipCount > 0 && !inferTargetAppFromText(norm, null) && unifiedSession?.activeApp !== "mc-video") {
              if (
                (parsed.intent === "create_new" || parsed.intent === "switch_app") &&
                parsed.target_app === "video-factory-ai"
              ) {
                parsed.target_app = "openmontage-video";
              } else if (
                parsed.intent === "general_chat" &&
                !norm.endsWith("?") &&
                /\b(?:tao|lam|dung|ghep|edit|chinh\s+sua|hau\s+ky)\s+(?:cho\s+anh\s+|giup\s+anh\s+|mot\s+|1\s+|\d+\s+)?(?:video|clip)\b/.test(
                  norm
                )
              ) {
                parsed.intent = "create_new";
                parsed.target_app = "openmontage-video";
                parsed.merged_topic = parsed.merged_topic || clean;
              }
            }
            return { ...parsed, source: "ai" };
          }
        }
        } catch {
          // try next model or fallback
        }
      }
      if (!authRejected) break;
    }

    return { ...heuristicFallbackClassify(clean, unifiedSession), source: "fallback" };
  })();

  cache.set(cacheKey, { ts: Date.now(), promise: workPromise });
  if (cache.size > 64) {
    const oldest = cache.keys().next().value;
    if (oldest) cache.delete(oldest);
  }
  return workPromise;
}
