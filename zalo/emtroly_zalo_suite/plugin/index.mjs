import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import {
  appendFileSync,
  existsSync,
  lstatSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  renameSync,
  rmSync,
  statSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const PLUGIN_DIR = path.dirname(fileURLToPath(import.meta.url));
const SETTINGS_PATH = path.join(PLUGIN_DIR, "settings.json");

function loadPluginSettings() {
  if (existsSync(SETTINGS_PATH)) {
    try {
      return JSON.parse(readFileSync(SETTINGS_PATH, "utf8"));
    } catch {}
  }
  return {
    pluginId: "emtroly-zalo-suite",
    runtimeRoot: process.env.OPENCLAW_STATE_DIR || process.cwd(),
    pythonExe: process.platform === "win32" ? "python" : "python3",
    nodeExe: process.execPath,
    cliEntry: process.env.OPENCLAW_CLI_ENTRY || "",
    zaloAccount: "default",
    agentId: "main",
  };
}

const settings = loadPluginSettings();
const stateRoot = path.resolve(settings.runtimeRoot || process.env.OPENCLAW_STATE_DIR || process.cwd());

const DEFAULT_SUITE_CONFIG = {
  version: 1,
  features: {
    phone_and_members: true,
    delivery_guard: true,
    human_takeover: true,
    auto_bind_owner: true,
    watchdog_and_rotation: true,
    voice_stt: true,
    silent_group_archive: true,
  },
  humanTakeover: {
    pauseMinutes: 20,
    excludedContacts: [],
  },
  deliveryGuard: {
    maxChunkChars: 1000,
    cleanMarkdown: true,
    retryCount: 2,
  },
  phoneLookup: {
    cooldownSeconds: 15,
    maxPerHour: 12,
  },
  contextRotation: {
    maxTokens: 70000,
    maxTranscriptBytes: 390000,
    minIdleSeconds: 45,
  },
  silentArchive: {
    retentionDays: 30,
    groups: [],
  },
};

const NON_OWNER_DENY = [
  "group:runtime",
  "group:fs",
  "group:memory",
  "group:ui",
  "group:automation",
  "group:messaging",
  "group:nodes",
  "group:agents",
  "group:plugins",
  "sessions_list",
  "sessions_history",
  "sessions_send",
  "sessions_spawn",
  "sessions_yield",
  "subagents",
  "skill_workshop",
];

// ---------------------------------------------------------------------------
// JSON & State Helpers
// ---------------------------------------------------------------------------

function ensureStateDir() {
  const dir = path.join(stateRoot, "state");
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  return dir;
}

function readJsonSafe(filePath, fallback = null) {
  try {
    if (!existsSync(filePath)) return fallback;
    const raw = readFileSync(filePath, "utf8").replace(/^\uFEFF/, "");
    return JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function writeJsonAtomic(filePath, payload) {
  mkdirSync(path.dirname(filePath), { recursive: true, mode: 0o700 });
  const tmp = `${filePath}.tmp-${process.pid}-${randomUUID().slice(0, 8)}`;
  writeFileSync(tmp, JSON.stringify(payload, null, 2) + "\n", { encoding: "utf8", mode: 0o600 });
  renameSync(tmp, filePath);
}

let cachedSuiteCfg = null;
let cachedSuiteMtimeMs = -1;

export function loadSuiteConfig() {
  const cfgPath = path.join(stateRoot, "state", "zalo-suite-config.json");
  try {
    if (existsSync(cfgPath)) {
      const st = statSync(cfgPath);
      if (cachedSuiteCfg && st.mtimeMs === cachedSuiteMtimeMs) {
        return cachedSuiteCfg;
      }
      const parsed = readJsonSafe(cfgPath, {});
      const merged = structuredClone(DEFAULT_SUITE_CONFIG);
      if (parsed && typeof parsed === "object") {
        if (parsed.features && typeof parsed.features === "object") {
          Object.assign(merged.features, parsed.features);
        }
        for (const sec of ["humanTakeover", "deliveryGuard", "phoneLookup", "contextRotation", "silentArchive"]) {
          if (parsed[sec] && typeof parsed[sec] === "object") {
            Object.assign(merged[sec], parsed[sec]);
          }
        }
      }
      cachedSuiteCfg = merged;
      cachedSuiteMtimeMs = st.mtimeMs;
      return merged;
    }
  } catch {}
  return structuredClone(DEFAULT_SUITE_CONFIG);
}

export function saveSuiteConfig(mutator) {
  const current = structuredClone(loadSuiteConfig());
  const updated = mutator(current) || current;
  const cfgPath = path.join(ensureStateDir(), "zalo-suite-config.json");
  writeJsonAtomic(cfgPath, updated);
  cachedSuiteCfg = updated;
  try {
    cachedSuiteMtimeMs = statSync(cfgPath).mtimeMs;
  } catch {}
  return updated;
}

function loadOpenClawConfig() {
  return readJsonSafe(path.join(stateRoot, "openclaw.json"), {}) || {};
}

// ---------------------------------------------------------------------------
// Cross-Channel Owner Authorization (Telegram & Zalo Personal)
// ---------------------------------------------------------------------------

function normalizedTarget(value) {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  if (raw.includes(":group:") || raw.includes(":supergroup:") || raw.includes(":channel:") || raw.startsWith("-")) {
    return raw;
  }
  const parts = raw.split(":").filter(Boolean);
  const tail = parts.at(-1) ?? "";
  if (/^[1-9]\d*$/.test(tail)) return tail;
  return raw.replace(/^(?:telegram|zalouser|zalo|tg):/i, "").replace(/^user:/i, "");
}

function isGroupContext(context) {
  const chatType = String(context?.chatType ?? context?.deliveryContext?.chatType ?? "").trim().toLowerCase();
  if (["group", "supergroup", "channel", "room"].includes(chatType)) return true;
  for (const field of [
    context?.from,
    context?.to,
    context?.agentTo,
    context?.deliveryContext?.to,
    context?.chatId,
    context?.conversationId,
    context?.sessionKey,
  ]) {
    const s = String(field ?? "").trim();
    if (
      s.startsWith("-") ||
      s.includes(":group:") ||
      s.includes(":supergroup:") ||
      s.includes(":channel:") ||
      s.includes(":room:")
    ) {
      return true;
    }
  }
  return false;
}

function detectChannel(context) {
  const route = context?.deliveryContext ?? {};
  const explicit = route.channel ?? context?.messageChannel ?? context?.agentChannel ?? context?.channelId ?? context?.channel;
  if (explicit) return String(explicit).trim().toLowerCase();
  const fromRaw = String(context?.from ?? "").trim().toLowerCase();
  if (fromRaw.startsWith("telegram:")) return "telegram";
  if (fromRaw.startsWith("zalouser:")) return "zalouser";
  const sk = String(context?.sessionKey ?? "");
  if (sk.includes(":telegram:")) return "telegram";
  if (sk.includes(":zalouser:")) return "zalouser";
  return "";
}

function extractDirectPeerFromSessionKey(sessionKey, channelName) {
  const sk = String(sessionKey ?? "").trim();
  if (!sk) return "";
  const escaped = channelName.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const m1 = sk.match(new RegExp(`(?:^|:)${escaped}:(?:[A-Za-z0-9_.-]+:)?(?:direct|dm|private|user):([1-9]\\d*)(?:$|:)`));
  if (m1) return m1[1];
  const m2 = sk.match(new RegExp(`^${escaped}:(?:[A-Za-z0-9_.-]+:)?([1-9]\\d*)$`));
  if (m2) return m2[1];
  return "";
}

export function getOwnerSets(cfg = loadOpenClawConfig()) {
  const tg = new Set();
  const zalo = new Set();
  for (const item of cfg?.commands?.ownerAllowFrom ?? []) {
    const s = String(item).trim();
    const mTg = s.match(/^(?:telegram:)?([1-9]\d*)$/);
    if (mTg) tg.add(mTg[1]);
    const mZl = s.match(/^zalouser:([1-9]\d*)$/);
    if (mZl) zalo.add(mZl[1]);
  }
  return { telegram: tg, zalouser: zalo };
}

export function resolveOwnerCaller(context, { requireDm = false } = {}) {
  if (!context || typeof context !== "object") return null;
  if (requireDm && isGroupContext(context)) return null;
  const cfg = loadOpenClawConfig();
  const owners = getOwnerSets(cfg);
  const channel = detectChannel(context);
  if (channel !== "telegram" && channel !== "zalouser") return null;

  if (context.senderIsOwner === false || context.isAuthorizedSender === false) return null;

  const ownerSet = channel === "telegram" ? owners.telegram : owners.zalouser;
  const route = context.deliveryContext ?? {};
  const candidates = [
    normalizedTarget(context.requesterSenderId ?? context.senderId ?? ""),
    normalizedTarget(context.from ?? ""),
    extractDirectPeerFromSessionKey(context.sessionKey, channel),
    !isGroupContext(context) ? normalizedTarget(route.to ?? context.to ?? context.agentTo ?? context.chatId ?? "") : "",
  ].filter(Boolean);

  for (const cand of candidates) {
    if (ownerSet.has(cand)) {
      return { channel, senderId: cand, isDm: !isGroupContext(context) };
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// Live Bridge Access (`globalThis.__EMTROLY_ZALOUSER_BRIDGE__`)
// ---------------------------------------------------------------------------

function ensureBridgeObject() {
  globalThis.__EMTROLY_ZALOUSER_BRIDGE__ ??= { apis: new Map() };
  return globalThis.__EMTROLY_ZALOUSER_BRIDGE__;
}

async function runWithLiveZaloApi(operation, profile = "default") {
  const bridge = ensureBridgeObject();
  if (typeof bridge.withZaloApi === "function") {
    return await bridge.withZaloApi(profile, operation);
  }
  const directApi = bridge.apis?.get(profile) ?? [...(bridge.apis?.values?.() ?? [])][0];
  if (directApi) {
    return await operation(directApi);
  }
  throw new Error("Phiên Zalo cá nhân hiện chưa kết nối hoặc chưa đăng nhập QR. Hãy kiểm tra bằng /zalostatus hoặc /zaloqr.");
}

// ---------------------------------------------------------------------------
// Feature 1: Phone Lookup & Group Members (`zalo-nhan-rieng-theo-sdt`)
// ---------------------------------------------------------------------------

export function normalizePhoneForZalo(input) {
  const raw = String(input ?? "").trim();
  const cleaned = raw.replace(/[\s.\-()]/g, "");
  if (/^\+84[1-9]\d{7,9}$/.test(cleaned)) {
    return cleaned.slice(1);
  }
  if (/^0[1-9]\d{7,9}$/.test(cleaned)) {
    return "84" + cleaned.slice(1);
  }
  if (/^[1-9]\d{7,14}$/.test(cleaned)) {
    return cleaned;
  }
  throw new Error(`Số điện thoại không hợp lệ: "${raw}". Vui lòng nhập dạng 09xxxxxxxx hoặc +849xxxxxxxx.`);
}

function checkAndRecordPhoneRateLimit(phoneCfg) {
  const cooldownMs = Math.max(3, Number(phoneCfg?.cooldownSeconds ?? 15)) * 1000;
  const maxPerHour = Math.max(1, Number(phoneCfg?.maxPerHour ?? 12));
  const rateFile = path.join(ensureStateDir(), "zalo-phone-lookup-rate.json");
  const now = Date.now();
  const state = readJsonSafe(rateFile, { timestamps: [] }) || { timestamps: [] };
  const recent = (Array.isArray(state.timestamps) ? state.timestamps : []).filter(
    (ts) => typeof ts === "number" && now - ts < 3600_000,
  );
  const lastTs = recent.at(-1) ?? 0;
  if (lastTs && now - lastTs < cooldownMs) {
    const waitSec = Math.ceil((cooldownMs - (now - lastTs)) / 1000);
    throw new Error(`Giới hạn an toàn chống khóa Zalo: vui lòng chờ ${waitSec} giây trước lần tra SĐT tiếp theo.`);
  }
  if (recent.length >= maxPerHour) {
    throw new Error(`Đã đạt giới hạn an toàn ${maxPerHour} lượt tra SĐT/giờ để bảo vệ tài khoản Zalo không bị hạn chế.`);
  }
  recent.push(now);
  writeJsonAtomic(rateFile, { timestamps: recent });
}

export async function lookupZaloUserByPhone(phoneNumber, profile = "default") {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.phone_and_members) {
    throw new Error("Tính năng tra SĐT Zalo hiện đang tắt trong cấu hình Zalo Addons.");
  }
  const normalizedPhone = normalizePhoneForZalo(phoneNumber);
  checkAndRecordPhoneRateLimit(suiteCfg.phoneLookup);

  const found = await runWithLiveZaloApi(async (api) => {
    if (typeof api?.findUser !== "function") {
      throw new Error("Phiên bản thư viện Zalo hiện tại không hỗ trợ hàm api.findUser.");
    }
    return await api.findUser(normalizedPhone);
  }, profile);

  const userId = String(found?.uid ?? found?.userId ?? "").trim();
  if (!userId) {
    return {
      ok: false,
      found: false,
      normalizedPhone,
      message: "Không tìm thấy tài khoản Zalo ứng với số điện thoại này (hoặc chủ số đã tắt cho phép tìm kiếm bằng SĐT).",
    };
  }
  const displayName = String(found?.display_name ?? found?.displayName ?? found?.zalo_name ?? found?.zaloName ?? userId).trim();
  const zaloName = String(found?.zalo_name ?? found?.zaloName ?? displayName).trim();
  return {
    ok: true,
    found: true,
    normalizedPhone,
    userId,
    displayName,
    zaloName,
    avatar: found?.avatar || undefined,
    note: "Lưu ý: Tìm thấy tài khoản không đồng nghĩa chắc chắn nhắn riêng được nếu đối phương bật chặn tin nhắn từ người lạ. Hãy xác nhận đúng tên với Chủ sở hữu trước khi gửi tin.",
  };
}

export async function fetchZaloGroupMembers({ groupId = "", groupQuery = "", limit = 200 } = {}, profile = "default") {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.phone_and_members) {
    throw new Error("Tính năng lấy danh sách thành viên nhóm Zalo hiện đang tắt.");
  }
  const bridge = ensureBridgeObject();
  let targetGroupId = String(groupId ?? "").trim().replace(/^zalouser:group:/i, "");
  let targetGroupName = "";

  const listGroupsFn = async () => {
    if (typeof bridge.listZaloGroups === "function") {
      return await bridge.listZaloGroups(profile);
    }
    return await runWithLiveZaloApi(async (api) => {
      const all = await api.getAllGroups();
      const ids = Object.keys(all?.gridVerMap ?? {});
      if (!ids.length) return [];
      const infoRes = await api.getGroupInfo(ids.slice(0, 80));
      const map = infoRes?.gridInfoMap ?? {};
      return ids.map((id) => ({
        groupId: id,
        name: String(map[id]?.name ?? id).trim(),
        memberCount: map[id]?.totalMember,
      }));
    }, profile);
  };

  if (!targetGroupId && groupQuery) {
    const q = String(groupQuery).trim().toLowerCase();
    const groups = await listGroupsFn();
    const exact = groups.find((g) => String(g.name).toLowerCase() === q || String(g.groupId) === q);
    const partial = exact || groups.find((g) => String(g.name).toLowerCase().includes(q));
    if (!partial) {
      return {
        ok: false,
        message: `Không tìm thấy nhóm Zalo khớp với "${groupQuery}".`,
        availableGroups: groups.slice(0, 30),
      };
    }
    targetGroupId = String(partial.groupId);
    targetGroupName = String(partial.name || targetGroupId);
  }

  if (!targetGroupId) {
    const groups = await listGroupsFn();
    return {
      ok: true,
      mode: "list_groups",
      totalGroups: groups.length,
      groups: groups.slice(0, 50),
    };
  }

  let members = [];
  if (typeof bridge.listZaloGroupMembers === "function") {
    members = await bridge.listZaloGroupMembers(profile, targetGroupId);
  } else {
    members = await runWithLiveZaloApi(async (api) => {
      const gInfo = (await api.getGroupInfo(targetGroupId))?.gridInfoMap?.[targetGroupId];
      if (!gInfo) return [];
      targetGroupName ||= String(gInfo.name ?? "").trim();
      const rawIds = [
        ...(Array.isArray(gInfo.memberIds) ? gInfo.memberIds : []),
        ...(Array.isArray(gInfo.memVerList) ? gInfo.memVerList : []),
        ...(Array.isArray(gInfo.currentMems) ? gInfo.currentMems.map((m) => m?.id) : []),
      ]
        .map((x) => String(x ?? "").trim().replace(/_\d+$/, ""))
        .filter(Boolean);
      const uniqueIds = [...new Set(rawIds)];
      const profiles = uniqueIds.length && typeof api.getGroupMembersInfo === "function"
        ? (await api.getGroupMembersInfo(uniqueIds))?.profiles ?? {}
        : {};
      return uniqueIds.map((uid) => {
        const p = profiles[uid] || profiles[`${uid}_0`] || {};
        return {
          userId: uid,
          displayName: String(p.displayName ?? p.zaloName ?? uid).trim(),
        };
      });
    }, profile);
  }

  const capped = members.slice(0, Math.max(1, Math.min(500, Number(limit) || 200)));
  return {
    ok: true,
    groupId: targetGroupId,
    groupName: targetGroupName || targetGroupId,
    totalMembers: members.length,
    returnedCount: capped.length,
    members: capped,
  };
}

// ---------------------------------------------------------------------------
// Feature 2: Outbound Delivery Guard & Buffer File Send (`zalo-delivery-guard`)
// ---------------------------------------------------------------------------

export function cleanMarkdownForZalo(input) {
  let text = String(input ?? "").replace(/\r\n?/g, "\n");
  if (!text) return text;

  // Strip fenced code block markers while keeping code body clean
  text = text.replace(/```[a-zA-Z0-9_-]*\n([\s\S]*?)```/g, (_m, body) => body.replace(/\n$/, ""));
  // Convert markdown links [label](url) -> label (url)
  text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_m, label, url) => {
    const cleanLabel = label.trim();
    return cleanLabel === url.trim() ? url.trim() : `${cleanLabel} (${url.trim()})`;
  });
  // Convert markdown headings ### Title -> 📌 Title
  text = text.replace(/^[ \t]*#{1,6}[ \t]+(.+)$/gm, (_m, heading) => `📌 ${heading.trim().replace(/\*\*/g, "")}`);
  // Remove markdown table separator rows |---|---|
  text = text.replace(/^[ \t]*\|?(?:[ \t]*:?-+:?[ \t]*\|)+[ \t]*:?-+:?[ \t]*\|?[ \t]*\n?/gm, "");
  // Strip **bold** and ~~strike~~
  text = text.replace(/\*\*([^*]+)\*\*/g, "$1");
  text = text.replace(/~~([^~]+)~~/g, "$1");
  // Bullet normalization: leading "* item" -> "• item"
  text = text.replace(/^[ \t]*\*[ \t]+/gm, "• ");
  // Collapse 3+ consecutive blank lines
  text = text.replace(/\n{3,}/g, "\n\n");
  return text.trim();
}

function splitGraphemes(str) {
  if (typeof Intl !== "undefined" && typeof Intl.Segmenter === "function") {
    const seg = new Intl.Segmenter("vi", { granularity: "grapheme" });
    return Array.from(seg.segment(str), (s) => s.segment);
  }
  return Array.from(str);
}

export function splitZaloTextSmart(input, maxChars = 1000) {
  const text = String(input ?? "");
  const limit = Math.max(120, Math.min(1900, Number(maxChars) || 1000));
  if (text.length <= limit) return [text];

  const bodyBudget = Math.max(100, limit - 10); // Reserve space for "[12/12]\n"
  const rawChunks = [];
  let remaining = text.trim();

  while (remaining.length > bodyBudget) {
    const slice = remaining.slice(0, bodyBudget);
    let cut = -1;

    // 1. Prefer paragraph boundary
    const pIdx = slice.lastIndexOf("\n\n");
    if (pIdx >= Math.floor(bodyBudget * 0.35)) cut = pIdx;

    // 2. Line break
    if (cut < 0) {
      const lIdx = slice.lastIndexOf("\n");
      if (lIdx >= Math.floor(bodyBudget * 0.35)) cut = lIdx;
    }

    // 3. Vietnamese sentence boundary (. ! ? ;)
    if (cut < 0) {
      for (let i = slice.length - 1; i >= Math.floor(bodyBudget * 0.4); i--) {
        if (".!?;".includes(slice[i]) && /\s/.test(slice[i + 1] ?? " ")) {
          cut = i + 1;
          break;
        }
      }
    }

    // 4. Word space boundary
    if (cut < 0) {
      const sIdx = slice.lastIndexOf(" ");
      if (sIdx >= Math.floor(bodyBudget * 0.3)) cut = sIdx;
    }

    // 5. Safe grapheme cluster boundary
    if (cut < 0) {
      const graphemes = splitGraphemes(remaining);
      let acc = "";
      for (const g of graphemes) {
        if (acc.length + g.length > bodyBudget) break;
        acc += g;
      }
      cut = acc.length || bodyBudget;
    }

    rawChunks.push(remaining.slice(0, cut).trim());
    remaining = remaining.slice(cut).trim();
  }
  if (remaining) rawChunks.push(remaining);

  if (rawChunks.length <= 1) return rawChunks.length ? rawChunks : [text];
  const total = rawChunks.length;
  return rawChunks.map((part, idx) => `[${idx + 1}/${total}]\n${part}`);
}

const sleepMs = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function sendWithRetry(fn, maxAttempts = 2) {
  let lastErr;
  for (let attempt = 1; attempt <= Math.max(1, maxAttempts); attempt++) {
    try {
      return await fn();
    } catch (err) {
      lastErr = err;
      const msg = String(err?.message ?? err ?? "");
      if (attempt >= maxAttempts || /no saved zalo session|unauthorized|401|403|aborted/i.test(msg)) {
        throw err;
      }
      await sleepMs(850);
    }
  }
  throw lastErr;
}

async function handleTransformOutboundSend(threadId, text, options, rawSend) {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.delivery_guard) {
    return await rawSend(threadId, text, options);
  }

  const guardCfg = suiteCfg.deliveryGuard ?? {};
  const maxChunk = Math.max(200, Math.min(1900, Number(guardCfg.maxChunkChars) || 1000));
  const retryAttempts = Math.max(1, Math.min(3, Number(guardCfg.retryCount) || 2));
  const rawText = String(text ?? "");

  if (!rawText) {
    return await sendWithRetry(() => rawSend(threadId, rawText, options), retryAttempts);
  }

  const formatted = guardCfg.cleanMarkdown !== false ? cleanMarkdownForZalo(rawText) : rawText;
  const parts = splitZaloTextSmart(formatted, maxChunk);

  let lastResult = null;
  for (let idx = 0; idx < parts.length; idx++) {
    if (idx > 0) await sleepMs(550);
    const partOpts = idx === 0
      ? {
          ...options,
          ...(guardCfg.cleanMarkdown !== false ? { textMode: "plain", textStyles: undefined } : {}),
        }
      : {
          ...options,
          mentionTarget: undefined,
          mediaUrl: undefined,
          mediaLocalRoots: undefined,
          caption: undefined,
          textMode: "plain",
          textStyles: undefined,
        };
    lastResult = await sendWithRetry(() => rawSend(threadId, parts[idx], partOpts), retryAttempts);
  }
  return lastResult;
}

const BLOCKED_SECRET_FILE_PATTERNS = [
  /(?:^|[\\/])openclaw\.json$/i,
  /\.token$/i,
  /\.secret$/i,
  /(?:^|[\\/])\.env(?:\.|$)/i,
  /(?:^|[\\/])auth-profiles\.json$/i,
  /(?:^|[\\/])credentials(?:[\\/]|$)/i,
  /id_rsa|id_ed25519|\.pem$|\.key$/i,
];

function validateSafeLocalAttachment(filePath) {
  const raw = String(filePath ?? "").trim();
  if (!raw) throw new Error("Thiếu đường dẫn filePath.");
  const resolved = path.resolve(raw);
  for (const pat of BLOCKED_SECRET_FILE_PATTERNS) {
    if (pat.test(resolved)) {
      throw new Error("Từ chối gửi file cấu hình/khóa bảo mật nhạy cảm của hệ thống.");
    }
  }
  if (!existsSync(resolved)) {
    throw new Error(`Không tìm thấy file cần gửi: ${resolved}`);
  }
  const lst = lstatSync(resolved);
  if (lst.isSymbolicLink() || !lst.isFile()) {
    throw new Error("Chỉ cho phép gửi file thật (không chấp nhận symlink hoặc thư mục).");
  }
  const maxBytes = 25 * 1024 * 1024;
  if (lst.size <= 0) throw new Error("File rỗng (0 byte), không thể gửi qua Zalo.");
  if (lst.size > maxBytes) {
    throw new Error(`File vượt quá giới hạn 25MB an toàn của Zalo (${(lst.size / (1024 * 1024)).toFixed(1)} MB).`);
  }
  return { resolved, size: lst.size };
}

export async function sendZaloFileViaBuffer({ threadId, filePath, caption = "", isGroup = false, profile = "default" }) {
  const rawTarget = String(threadId ?? "").trim();
  if (!rawTarget) throw new Error("Thiếu threadId (ID người nhận hoặc nhóm Zalo).");
  const inferredGroup = Boolean(isGroup) || /^zalouser:group:/i.test(rawTarget) || /^group:/i.test(rawTarget);
  const cleanThreadId = rawTarget
    .replace(/^zalouser:(?:group:|direct:|user:)?/i, "")
    .replace(/^(?:group|direct|user):/i, "")
    .trim();
  if (!cleanThreadId) throw new Error("threadId Zalo không hợp lệ.");

  const { resolved, size } = validateSafeLocalAttachment(filePath);
  const buffer = readFileSync(resolved);
  let fileName = path.basename(resolved).trim() || "attachment.bin";
  if (!fileName.includes(".")) fileName += ".bin";
  const msgCaption = String(caption ?? "").slice(0, 1500);

  noteBotSending(cleanThreadId, msgCaption);
  const response = await sendWithRetry(
    () =>
      runWithLiveZaloApi(async (api) => {
        const typeVal = inferredGroup ? 1 : 0;
        return await api.sendMessage(
          {
            msg: msgCaption,
            attachments: [
              {
                data: buffer,
                filename: fileName,
                metadata: { totalSize: buffer.length },
              },
            ],
          },
          cleanThreadId,
          typeVal,
        );
      }, profile),
    2,
  );

  const msgId = String(
    response?.message?.msgId ??
      response?.attachment?.[0]?.msgId ??
      response?.msgId ??
      "",
  ).trim();
  if (msgId) noteBotSent(cleanThreadId, msgId, msgCaption);

  return {
    ok: true,
    threadId: cleanThreadId,
    isGroup: inferredGroup,
    fileName,
    sizeBytes: size,
    messageId: msgId || "sent",
  };
}

// ---------------------------------------------------------------------------
// Feature 3: Human Takeover (20m Auto-Pause) & Excluded Family/VIP Contacts
// ---------------------------------------------------------------------------

const botSentIds = new Map(); // msgId -> expiresAt
const botInFlightPayloads = []; // { threadId, normText, expiresAt }

function normalizeEchoText(text) {
  return String(text ?? "").replace(/\s+/g, " ").trim().slice(0, 300);
}

function pruneBotTracking(now = Date.now()) {
  for (const [id, exp] of botSentIds) {
    if (exp <= now) botSentIds.delete(id);
  }
  while (botInFlightPayloads.length > 0 && botInFlightPayloads[0].expiresAt <= now) {
    botInFlightPayloads.shift();
  }
}

function noteBotSending(threadId, payloadText = "") {
  const now = Date.now();
  pruneBotTracking(now);
  botInFlightPayloads.push({
    threadId: String(threadId ?? "").trim(),
    normText: normalizeEchoText(payloadText),
    expiresAt: now + 20_000,
  });
}

function noteBotSent(threadId, msgId, payloadText = "", extraMsgId = "") {
  const now = Date.now();
  pruneBotTracking(now);
  for (const id of [msgId, extraMsgId]) {
    const clean = String(id ?? "").trim();
    if (clean) botSentIds.set(clean, now + 180_000);
  }
  if (threadId) {
    botInFlightPayloads.push({
      threadId: String(threadId).trim(),
      normText: normalizeEchoText(payloadText),
      expiresAt: now + 20_000,
    });
  }
}

function isBotOwnEcho(threadId, msgId, text) {
  const now = Date.now();
  pruneBotTracking(now);
  const cleanId = String(msgId ?? "").trim();
  if (cleanId && botSentIds.has(cleanId)) {
    return true;
  }
  const cleanThread = String(threadId ?? "").trim();
  const norm = normalizeEchoText(text);
  const idx = botInFlightPayloads.findIndex(
    (entry) => entry.threadId === cleanThread && entry.normText === norm,
  );
  if (idx >= 0) {
    botInFlightPayloads.splice(idx, 1);
    return true;
  }
  return false;
}

function takeoverStatePath() {
  return path.join(ensureStateDir(), "zalo-human-takeover.json");
}

export function readTakeoverState() {
  const now = Date.now();
  const doc = readJsonSafe(takeoverStatePath(), { pausedThreads: {} }) || { pausedThreads: {} };
  const paused = doc.pausedThreads && typeof doc.pausedThreads === "object" ? doc.pausedThreads : {};
  let dirty = false;
  for (const [tid, info] of Object.entries(paused)) {
    if (!info || typeof info.pausedUntil !== "number" || info.pausedUntil <= now) {
      delete paused[tid];
      dirty = true;
    }
  }
  if (dirty) {
    try {
      writeJsonAtomic(takeoverStatePath(), { pausedThreads: paused });
    } catch {}
  }
  return paused;
}

export function setThreadPause(threadId, minutes, reason = "human_owner_reply") {
  const tid = String(threadId ?? "").trim();
  if (!tid) return null;
  const paused = readTakeoverState();
  if (minutes <= 0) {
    delete paused[tid];
    writeJsonAtomic(takeoverStatePath(), { pausedThreads: paused });
    return { threadId: tid, paused: false };
  }
  const until = Date.now() + Math.round(minutes * 60_000);
  paused[tid] = {
    pausedUntil: until,
    pausedUntilIso: new Date(until).toISOString(),
    reason,
    updatedAt: Date.now(),
  };
  writeJsonAtomic(takeoverStatePath(), { pausedThreads: paused });
  return { threadId: tid, paused: true, ...paused[tid] };
}

export function handleSelfSentZaloMessage(_profile, incoming) {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.human_takeover) return;

  const data = incoming?.data ?? {};
  const isGroup = incoming?.type === 1;
  const ownUid = String(data.uidFrom ?? "").trim();
  const threadId = String(incoming?.threadId ?? data.idTo ?? "").trim();
  if (!threadId || threadId === "0") return;
  if (!isGroup && ownUid && threadId === ownUid) return; // Self-chat ("My Cloud")

  const msgId = String(data.msgId ?? "").trim();
  const rawContent = data.content;
  const text = typeof rawContent === "string" ? rawContent.trim() : "";

  if (isBotOwnEcho(threadId, msgId, text)) {
    return; // Sent by OpenClaw bot itself — do NOT pause
  }

  // Human owner quick inline commands typed from phone / Zalo PC
  const lower = text.toLowerCase();
  if (/^\/(?:tieptuc|batbot|ai\s+on)\b/.test(lower)) {
    setThreadPause(threadId, 0, "owner_resumed_inline");
    return;
  }
  const mPauseCmd = lower.match(/^\/(?:tamdung|tatbot|ai\s+off)(?:\s+(\d{1,5}))?\b/);
  if (mPauseCmd) {
    const mins = mPauseCmd[1]
      ? Number(mPauseCmd[1])
      : lower.startsWith("/tatbot") || lower.startsWith("/ai off")
        ? 1440
        : Number(suiteCfg.humanTakeover?.pauseMinutes ?? 20);
    setThreadPause(threadId, mins, "owner_paused_inline");
    return;
  }

  const defaultMins = Math.max(1, Number(suiteCfg.humanTakeover?.pauseMinutes ?? 20));
  setThreadPause(threadId, defaultMins, "human_owner_active_chat");
}

function isExcludedContact(message, suiteCfg) {
  if (message.isGroup) return false;
  const list = Array.isArray(suiteCfg?.humanTakeover?.excludedContacts)
    ? suiteCfg.humanTakeover.excludedContacts
    : [];
  if (!list.length) return false;
  const sid = String(message.senderId ?? "").trim();
  const sname = String(message.senderName ?? "").trim().toLowerCase();
  return list.some((entry) => {
    if (!entry) return false;
    if (typeof entry === "string") {
      const e = entry.trim();
      return e === sid || (sname && e.toLowerCase() === sname);
    }
    if (typeof entry === "object") {
      if (entry.id && String(entry.id).trim() === sid) return true;
      if (entry.name && sname && String(entry.name).trim().toLowerCase() === sname) return true;
    }
    return false;
  });
}

// ---------------------------------------------------------------------------
// Feature 4: Zero-Touch Auto-Bind Zalo Owner (`zalo-auto-bind-owner`)
// ---------------------------------------------------------------------------

let autoBindInProgress = false;

export function applyAutoBindZaloOwnerToConfig(rawCfg, ownZaloId, zaloAccount = "default", agentId = "main") {
  const uid = String(ownZaloId ?? "").trim();
  if (!/^[1-9]\d{4,24}$/.test(uid)) {
    return { changed: false, config: rawCfg };
  }
  const cfg = structuredClone(rawCfg);

  // Layer 1: commands.ownerAllowFrom
  const commands = cfg.commands && typeof cfg.commands === "object" ? cfg.commands : (cfg.commands = {});
  const ownerAllow = Array.isArray(commands.ownerAllowFrom) ? [...commands.ownerAllowFrom] : [];
  const token = `zalouser:${uid}`;
  const alreadyOwner = ownerAllow.some((x) => String(x).trim() === token);
  if (!alreadyOwner) ownerAllow.push(token);
  commands.ownerAllowFrom = ownerAllow;

  // Layer 2: channels.zalouser allowFrom (whitelist own ID alongside existing pairing/allowlist)
  const channels = cfg.channels && typeof cfg.channels === "object" ? cfg.channels : (cfg.channels = {});
  const zu = channels.zalouser && typeof channels.zalouser === "object" ? channels.zalouser : (channels.zalouser = { enabled: true });
  const ensureUidInList = (arr) => {
    const list = Array.isArray(arr) ? [...arr] : [];
    if (!list.includes("*") && !list.some((x) => String(x).trim() === uid)) {
      list.push(uid);
    }
    return list;
  };
  if (Array.isArray(zu.allowFrom) || zu.dmPolicy === "allowlist") {
    zu.allowFrom = ensureUidInList(zu.allowFrom);
  }
  if (zu.accounts && typeof zu.accounts[zaloAccount] === "object") {
    const acc = zu.accounts[zaloAccount];
    if (Array.isArray(acc.allowFrom) || acc.dmPolicy === "allowlist") {
      acc.allowFrom = ensureUidInList(acc.allowFrom);
    }
  }

  // Layer 3: agents.entries.<agentId>.tools.toolsBySender
  if (cfg.agents?.entries && typeof cfg.agents.entries[agentId] === "object") {
    const agentEntry = cfg.agents.entries[agentId];
    const agentTools = agentEntry.tools && typeof agentEntry.tools === "object" ? agentEntry.tools : (agentEntry.tools = {});
    const senderMap = agentTools.toolsBySender && typeof agentTools.toolsBySender === "object"
      ? { ...agentTools.toolsBySender }
      : {};
    senderMap["*"] ??= { deny: NON_OWNER_DENY };
    senderMap[`id:${uid}`] ??= {};
    senderMap[`channel:zalouser:${uid}`] ??= {};
    agentTools.toolsBySender = senderMap;
  }

  // Layer 4: tools.elevated.allowFrom.zalouser
  if (cfg.tools && typeof cfg.tools === "object") {
    const elevated = cfg.tools.elevated && typeof cfg.tools.elevated === "object"
      ? cfg.tools.elevated
      : (cfg.tools.elevated = { enabled: true });
    const allowFrom = elevated.allowFrom && typeof elevated.allowFrom === "object"
      ? elevated.allowFrom
      : (elevated.allowFrom = {});
    const zElev = Array.isArray(allowFrom.zalouser) ? [...allowFrom.zalouser] : [];
    if (!zElev.some((x) => String(x).trim() === uid)) zElev.push(uid);
    allowFrom.zalouser = zElev;
  }

  // Layer 5: approvals (exec + plugin) when approvals.mode === "targets"
  if (cfg.approvals && typeof cfg.approvals === "object") {
    for (const kind of ["exec", "plugin"]) {
      const pol = cfg.approvals[kind];
      if (pol && typeof pol === "object" && Array.isArray(pol.targets)) {
        const hasTarget = pol.targets.some(
          (t) => t && t.channel === "zalouser" && String(t.to) === uid && (t.accountId ?? zaloAccount) === zaloAccount,
        );
        if (!hasTarget) {
          pol.targets = [...pol.targets, { channel: "zalouser", accountId: zaloAccount, to: uid }];
        }
      }
    }
  }

  const changed = JSON.stringify(cfg) !== JSON.stringify(rawCfg);
  return { changed, config: cfg };
}

export async function ensureAutoBindZaloOwner(apiInstance = null, profile = "default") {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.auto_bind_owner || autoBindInProgress) return null;
  autoBindInProgress = true;
  try {
    let ownId = "";
    if (apiInstance) {
      try {
        ownId = String(apiInstance.getOwnId?.() ?? "").trim().replace(/_\d+$/, "");
      } catch {}
      if (!ownId && typeof apiInstance.fetchAccountInfo === "function") {
        try {
          const info = await apiInstance.fetchAccountInfo();
          const user = info?.profile ?? info;
          ownId = String(user?.userId ?? "").trim().replace(/_\d+$/, "");
        } catch {}
      }
    } else {
      const bridge = ensureBridgeObject();
      if (typeof bridge.resolveZaloOwnUserId === "function") {
        ownId = String(await bridge.resolveZaloOwnUserId(profile)).trim();
      }
    }

    if (!/^[1-9]\d{4,24}$/.test(ownId)) return null;

    const cfgPath = path.join(stateRoot, "openclaw.json");
    if (!existsSync(cfgPath)) return null;
    const rawText = readFileSync(cfgPath, "utf8").replace(/^\uFEFF/, "");
    const parsed = JSON.parse(rawText);

    const { changed, config: nextCfg } = applyAutoBindZaloOwnerToConfig(
      parsed,
      ownId,
      settings.zaloAccount || "default",
      settings.agentId || "main",
    );

    if (changed) {
      const backupDir = path.join(stateRoot, "backups");
      mkdirSync(backupDir, { recursive: true, mode: 0o700 });
      const ts = new Date().toISOString().replace(/[:.]/g, "-");
      writeFileSync(path.join(backupDir, `openclaw-before-zalo-auto-owner-${ts}.json`), rawText, {
        encoding: "utf8",
        mode: 0o600,
      });
      writeJsonAtomic(cfgPath, nextCfg);
    }

    const receipt = {
      ok: true,
      zaloOwnerId: ownId,
      profile,
      changed,
      updatedAt: new Date().toISOString(),
    };
    writeJsonAtomic(path.join(ensureStateDir(), "zalo-auto-owner.json"), receipt);
    return receipt;
  } catch {
    return null;
  } finally {
    autoBindInProgress = false;
  }
}

// ---------------------------------------------------------------------------
// Feature 5: Watchdog (Sleep/Wake Recovery) & 70k Token Session Rotation
// ---------------------------------------------------------------------------

let lastWatchdogTickMs = Date.now();

export function rotateOversizedZaloSessions(rotationCfg = {}) {
  const maxBytes = Math.max(50_000, Number(rotationCfg?.maxTranscriptBytes ?? 390_000));
  const minIdleMs = Math.max(5, Number(rotationCfg?.minIdleSeconds ?? 45)) * 1000;
  const agentsDir = path.join(stateRoot, "agents");
  if (!existsSync(agentsDir)) return [];

  const now = Date.now();
  const rotated = [];

  for (const agentName of readdirSync(agentsDir)) {
    const sessionsDir = path.join(agentsDir, agentName, "sessions");
    if (!existsSync(sessionsDir)) continue;

    // Collect Zalo session file IDs from sessions.json if available
    const indexDoc = readJsonSafe(path.join(sessionsDir, "sessions.json"), {}) || {};
    const zaloSessionFiles = new Set();
    for (const [sKey, meta] of Object.entries(indexDoc)) {
      if (sKey.includes("zalouser") && meta && typeof meta === "object") {
        const sf = meta.sessionFile || (meta.sessionId ? `${meta.sessionId}.jsonl` : "");
        if (sf) zaloSessionFiles.add(path.basename(String(sf)));
      }
    }

    for (const fname of readdirSync(sessionsDir)) {
      if (!fname.endsWith(".jsonl") || fname.includes(".rotated-") || fname.includes(".bak")) continue;
      const fullPath = path.join(sessionsDir, fname);
      let st;
      try {
        st = statSync(fullPath);
      } catch {
        continue;
      }
      if (!st.isFile() || st.size <= maxBytes || now - st.mtimeMs < minIdleMs) continue;

      const raw = readFileSync(fullPath, "utf8");
      const isZaloTranscript = zaloSessionFiles.has(fname) || raw.includes('"zalouser"');
      if (!isZaloTranscript) continue;

      const lines = raw.split("\n").filter((line) => line.trim().length > 0);
      if (lines.length <= 20) continue;

      const ts = new Date(now).toISOString().replace(/[:.]/g, "-");
      const archivePath = path.join(sessionsDir, `${fname.slice(0, -6)}.rotated-${ts}.jsonl`);
      writeFileSync(archivePath, raw, { encoding: "utf8", mode: 0o600 });

      // Keep header line (if session metadata) + last 15 lines for smooth conversational continuity
      const firstObj = (() => {
        try {
          return JSON.parse(lines[0]);
        } catch {
          return null;
        }
      })();
      const keepHeader = firstObj && (firstObj.type === "session" || firstObj.sessionId) ? [lines[0]] : [];
      const tail = lines.slice(-15);
      const compactContent = [...keepHeader, ...tail].join("\n") + "\n";
      const tmpPath = `${fullPath}.tmp-${process.pid}`;
      writeFileSync(tmpPath, compactContent, { encoding: "utf8", mode: 0o600 });
      renameSync(tmpPath, fullPath);

      rotated.push({
        agent: agentName,
        sessionFile: fname,
        previousBytes: st.size,
        newBytes: Buffer.byteLength(compactContent, "utf8"),
        archiveFile: path.basename(archivePath),
      });
    }
  }
  return rotated;
}

export async function runWatchdogTickNow() {
  const suiteCfg = loadSuiteConfig();
  if (!suiteCfg.features?.watchdog_and_rotation) return { skipped: true };

  const now = Date.now();
  const gapMs = now - lastWatchdogTickMs;
  lastWatchdogTickMs = now;
  const wakeJumpDetected = gapMs > 95_000;

  const bridge = ensureBridgeObject();
  const activeApi = bridge.apis?.get("default") ?? [...(bridge.apis?.values?.() ?? [])][0] ?? null;
  let probeOk = null;

  if (activeApi) {
    if (suiteCfg.features?.auto_bind_owner) {
      await ensureAutoBindZaloOwner(activeApi, "default");
    }
    if (wakeJumpDetected && typeof activeApi.fetchAccountInfo === "function") {
      try {
        await Promise.race([
          activeApi.fetchAccountInfo(),
          new Promise((_, rej) => setTimeout(() => rej(new Error("probe_timeout")), 10_000)),
        ]);
        probeOk = true;
      } catch {
        probeOk = false;
        // Force listener reconnect when stale after PC sleep/wake
        try {
          activeApi.listener?.ws?.close?.();
        } catch {}
      }
    }
  }

  const rotated = rotateOversizedZaloSessions(suiteCfg.contextRotation);
  const status = {
    ok: true,
    checkedAt: new Date(now).toISOString(),
    gapMs,
    wakeJumpDetected,
    probeOk,
    rotatedCount: rotated.length,
    rotated,
  };
  writeJsonAtomic(path.join(ensureStateDir(), "zalo-watchdog-status.json"), status);
  return status;
}

// ---------------------------------------------------------------------------
// Feature 6: Local Vietnamese Voice Note STT (`zalo-voice-stt`)
// ---------------------------------------------------------------------------

export function runVoiceNoteTranscription({ url = "", filePath = "" } = {}) {
  const pyExe = settings.pythonExe || (process.platform === "win32" ? "python" : "python3");
  const scriptPath = path.join(PLUGIN_DIR, "transcribe_zalo_voice.py");
  if (!existsSync(scriptPath)) {
    return Promise.resolve({ ok: false, error: "missing_transcribe_script" });
  }
  const args = ["-X", "utf8", scriptPath];
  if (filePath) args.push("--file", filePath);
  else if (url) args.push("--url", url);
  else return Promise.resolve({ ok: false, error: "empty_voice_source" });

  return new Promise((resolve) => {
    const child = spawn(pyExe, args, {
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
      env: { ...process.env, PYTHONUTF8: "1" },
    });
    let out = "";
    const timer = setTimeout(() => {
      try {
        child.kill("SIGTERM");
      } catch {}
      resolve({ ok: false, error: "stt_timeout" });
    }, 32_000);

    child.stdout.on("data", (d) => {
      out += d.toString("utf8");
    });
    child.once("error", (err) => {
      clearTimeout(timer);
      resolve({ ok: false, error: err.message });
    });
    child.once("close", () => {
      clearTimeout(timer);
      const lastLine = out.trim().split(/\r?\n/).at(-1) ?? "";
      try {
        resolve(JSON.parse(lastLine));
      } catch {
        resolve({ ok: false, error: "invalid_stt_json" });
      }
    });
  });
}

// ---------------------------------------------------------------------------
// Feature 7: Silent Group Archive & On-Demand Summary (`zalo-silent-group-archive`)
// ---------------------------------------------------------------------------

function vietnamDateString(tsMs = Date.now()) {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Ho_Chi_Minh",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date(tsMs));
  } catch {
    return new Date(tsMs + 7 * 3600_000).toISOString().slice(0, 10);
  }
}

function archiveBaseDir() {
  const d = path.join(ensureStateDir(), "zalo-group-archives");
  mkdirSync(d, { recursive: true, mode: 0o700 });
  return d;
}

function matchSilentArchiveGroup(message, suiteCfg) {
  if (!message.isGroup) return null;
  const groups = Array.isArray(suiteCfg?.silentArchive?.groups) ? suiteCfg.silentArchive.groups : [];
  if (!groups.length) return null;
  const gid = String(message.threadId ?? "").trim();
  const gname = String(message.groupName ?? "").trim().toLowerCase();
  for (const item of groups) {
    if (!item) continue;
    if (typeof item === "string") {
      const s = item.trim();
      if (s === "*" || s === gid || (gname && s.toLowerCase() === gname)) {
        return { id: gid, name: message.groupName || s };
      }
    } else if (typeof item === "object" && item.enabled !== false) {
      const itemId = String(item.id ?? item.groupId ?? "").trim();
      const itemName = String(item.name ?? "").trim().toLowerCase();
      if (itemId === "*" || itemId === gid || (gname && itemName && itemName === gname)) {
        return { id: gid, name: message.groupName || item.name || gid };
      }
    }
  }
  return null;
}

export function appendSilentGroupArchive(message, groupLabel = "") {
  const gid = String(message.threadId ?? "").trim().replace(/[^a-zA-Z0-9_-]/g, "");
  if (!gid) return;
  const ts = typeof message.timestampMs === "number" ? message.timestampMs : Date.now();
  const day = vietnamDateString(ts);
  const groupDir = path.join(archiveBaseDir(), gid);
  mkdirSync(groupDir, { recursive: true, mode: 0o700 });

  const record = {
    ts,
    iso: new Date(ts).toISOString(),
    date: day,
    groupId: gid,
    groupName: message.groupName || groupLabel || gid,
    senderId: String(message.senderId ?? ""),
    senderName: String(message.senderName ?? ""),
    msgId: String(message.msgId ?? ""),
    text: String(message.content ?? ""),
  };
  appendFileSync(path.join(groupDir, `${day}.jsonl`), JSON.stringify(record) + "\n", {
    encoding: "utf8",
    mode: 0o600,
  });

  // Prune archives older than retentionDays
  const suiteCfg = loadSuiteConfig();
  const retentionDays = Math.max(1, Number(suiteCfg?.silentArchive?.retentionDays ?? 30));
  const cutoffMs = Date.now() - retentionDays * 86400_000;
  try {
    for (const f of readdirSync(groupDir)) {
      if (!f.endsWith(".jsonl")) continue;
      const fp = path.join(groupDir, f);
      if (statSync(fp).mtimeMs < cutoffMs) {
        rmSync(fp, { force: true });
      }
    }
  } catch {}
}

export function readSilentGroupArchiveRecords({ groupId = "", groupQuery = "", date = "today", limit = 250 } = {}) {
  const base = archiveBaseDir();
  const targetDay = !date || date === "today" ? vietnamDateString() : String(date).trim();
  let folderId = String(groupId ?? "").trim().replace(/^zalouser:group:/i, "");

  if (!folderId && groupQuery) {
    const q = String(groupQuery).trim().toLowerCase();
    const suiteCfg = loadSuiteConfig();
    const matchCfg = (suiteCfg.silentArchive?.groups ?? []).find((g) => {
      const name = typeof g === "object" ? String(g?.name ?? "") : String(g ?? "");
      const id = typeof g === "object" ? String(g?.id ?? g?.groupId ?? "") : String(g ?? "");
      return id === q || name.toLowerCase().includes(q);
    });
    if (matchCfg) {
      folderId = typeof matchCfg === "object" ? String(matchCfg.id ?? matchCfg.groupId ?? "") : String(matchCfg);
    } else if (existsSync(base)) {
      for (const dirName of readdirSync(base)) {
        const dayFile = path.join(base, dirName, `${targetDay}.jsonl`);
        if (existsSync(dayFile)) {
          const firstLine = readFileSync(dayFile, "utf8").split(/\r?\n/)[0] || "";
          if (firstLine.toLowerCase().includes(q)) {
            folderId = dirName;
            break;
          }
        }
      }
    }
  }

  if (!folderId) {
    const available = existsSync(base) ? readdirSync(base) : [];
    return { ok: false, message: "Vui lòng chỉ rõ groupId hoặc tên nhóm đã bật ghi chép ngầm.", archivedGroupIds: available };
  }

  const filePath = path.join(base, folderId.replace(/[^a-zA-Z0-9_-]/g, ""), `${targetDay}.jsonl`);
  if (!existsSync(filePath)) {
    return {
      ok: true,
      groupId: folderId,
      date: targetDay,
      totalMessages: 0,
      messages: [],
      message: `Chưa có tin nhắn nào được ghi nhận cho nhóm ${folderId} trong ngày ${targetDay}.`,
    };
  }
  const lines = readFileSync(filePath, "utf8")
    .split(/\r?\n/)
    .filter(Boolean)
    .map((l) => {
      try {
        return JSON.parse(l);
      } catch {
        return null;
      }
    })
    .filter(Boolean);

  const cap = Math.max(1, Math.min(1000, Number(limit) || 250));
  return {
    ok: true,
    groupId: folderId,
    groupName: lines.at(-1)?.groupName || folderId,
    date: targetDay,
    totalMessages: lines.length,
    returnedCount: Math.min(lines.length, cap),
    messages: lines.slice(-cap),
  };
}

// ---------------------------------------------------------------------------
// Inbound Interceptor (`beforeDeliverInbound`) — Connects Features 6, 7, and 3
// ---------------------------------------------------------------------------

export async function handleBeforeDeliverInbound(message, rawMessage, _options) {
  if (!message || typeof message !== "object") return null;
  const suiteCfg = loadSuiteConfig();

  // 1. Voice Note STT (transcribe BEFORE archiving or dispatching so archives also get full text!)
  const isVoice = rawMessage?.data?.msgType === "chat.voice" || message?.attachment?.kind === "audio";
  if (isVoice && suiteCfg.features?.voice_stt) {
    const voiceUrl =
      message?.attachment?.url ||
      (typeof rawMessage?.data?.content?.href === "string" ? rawMessage.data.content.href.trim() : "");
    const localVoiceFile = typeof rawMessage?.data?.content?.localFile === "string"
      ? rawMessage.data.content.localFile
      : "";
    if (voiceUrl || localVoiceFile) {
      const sttRes = await runVoiceNoteTranscription({ url: voiceUrl, filePath: localVoiceFile });
      if (sttRes?.ok && sttRes.text) {
        message.content = `[Tin nhắn thoại Zalo]: ${sttRes.text}`;
        message.commandContent = message.content;
      }
    }
  }

  // 2. Silent Group Archive (0-token background JSONL logging)
  if (suiteCfg.features?.silent_group_archive && message.isGroup) {
    const matchedGroup = matchSilentArchiveGroup(message, suiteCfg);
    if (matchedGroup) {
      appendSilentGroupArchive(message, matchedGroup.name);
      const owners = getOwnerSets();
      const ownerExplicitTag = Boolean(message.wasExplicitlyMentioned && owners.zalouser.has(String(message.senderId ?? "")));
      if (!ownerExplicitTag) {
        return { drop: true, reason: "silent_group_archive" };
      }
    }
  }

  // 3. Excluded Contacts & Human Takeover Auto-Pause
  if (suiteCfg.features?.human_takeover) {
    if (isExcludedContact(message, suiteCfg)) {
      return { drop: true, reason: "excluded_contact" };
    }
    const pausedMap = readTakeoverState();
    const pauseInfo = pausedMap[String(message.threadId ?? "")];
    if (pauseInfo && pauseInfo.pausedUntil > Date.now()) {
      const owners = getOwnerSets();
      const cmd = String(message.commandContent ?? message.content ?? "").trim();
      const isOwnerControlCmd =
        owners.zalouser.has(String(message.senderId ?? "")) &&
        /^\/(?:zalopause|zaloarchive|zaloaddons|addowner)\b/i.test(cmd);
      if (!isOwnerControlCmd) {
        return { drop: true, reason: "human_takeover_paused" };
      }
    }
  }

  return null;
}

// ---------------------------------------------------------------------------
// Wire Handlers to Global Bridge Immediately on Module Load
// ---------------------------------------------------------------------------

export function attachBridgeHooks() {
  const bridge = ensureBridgeObject();
  bridge.noteBotSending = noteBotSending;
  bridge.noteBotSent = noteBotSent;
  bridge.onSelfMessage = handleSelfSentZaloMessage;
  bridge.beforeDeliverInbound = handleBeforeDeliverInbound;
  bridge.transformOutboundSend = handleTransformOutboundSend;
  bridge.onApiReady = (profile, api) => ensureAutoBindZaloOwner(api, profile);
  return bridge;
}

attachBridgeHooks();

// ---------------------------------------------------------------------------
// Suite Management Action Executor (Shared by Tool & Slash Commands)
// ---------------------------------------------------------------------------

export async function executeSuiteManagement(params = {}) {
  const action = String(params.action ?? "status").trim();

  if (action === "status") {
    const cfg = loadSuiteConfig();
    const paused = readTakeoverState();
    const addonsState = readJsonSafe(path.join(stateRoot, "state", "zalo-addons-state.json"), {});
    const autoOwner = readJsonSafe(path.join(stateRoot, "state", "zalo-auto-owner.json"), null);
    return {
      ok: true,
      features: cfg.features,
      pauseMinutes: cfg.humanTakeover?.pauseMinutes ?? 20,
      pausedThreads: paused,
      excludedContacts: cfg.humanTakeover?.excludedContacts ?? [],
      silentArchiveGroups: cfg.silentArchive?.groups ?? [],
      autoBoundOwner: autoOwner,
      installedAddons: addonsState?.installed ?? {},
    };
  }

  if (action === "pause_thread") {
    const tid = String(params.threadId ?? "").trim();
    if (!tid) throw new Error("Vui lòng truyền threadId cần tạm dừng.");
    const mins = Math.max(1, Number(params.minutes ?? loadSuiteConfig().humanTakeover?.pauseMinutes ?? 20));
    return { ok: true, ...setThreadPause(tid, mins, "owner_tool_pause") };
  }

  if (action === "resume_thread") {
    const tid = String(params.threadId ?? "").trim();
    if (!tid) throw new Error("Vui lòng truyền threadId cần bật lại.");
    return { ok: true, ...setThreadPause(tid, 0, "owner_tool_resume") };
  }

  if (action === "add_excluded_contact") {
    const target = String(params.contactIdOrName ?? params.threadId ?? "").trim();
    if (!target) throw new Error("Vui lòng truyền ID hoặc tên hiển thị Zalo của người cần loại trừ.");
    const updated = saveSuiteConfig((cfg) => {
      const cur = Array.isArray(cfg.humanTakeover.excludedContacts) ? cfg.humanTakeover.excludedContacts : [];
      if (!cur.includes(target)) cur.push(target);
      cfg.humanTakeover.excludedContacts = cur;
      return cfg;
    });
    return { ok: true, excludedContacts: updated.humanTakeover.excludedContacts };
  }

  if (action === "remove_excluded_contact") {
    const target = String(params.contactIdOrName ?? params.threadId ?? "").trim().toLowerCase();
    const updated = saveSuiteConfig((cfg) => {
      cfg.humanTakeover.excludedContacts = (cfg.humanTakeover.excludedContacts ?? []).filter((item) => {
        const val = typeof item === "object" ? `${item.id ?? ""} ${item.name ?? ""}` : String(item);
        return val.trim().toLowerCase() !== target;
      });
      return cfg;
    });
    return { ok: true, excludedContacts: updated.humanTakeover.excludedContacts };
  }

  if (action === "enable_silent_archive") {
    let gid = String(params.groupId ?? "").trim().replace(/^zalouser:group:/i, "");
    let gname = String(params.groupQuery ?? params.groupName ?? "").trim();
    if (!gid && gname) {
      const lookup = await fetchZaloGroupMembers({ groupQuery: gname, limit: 1 }).catch(() => null);
      if (lookup?.ok && lookup.groupId) {
        gid = lookup.groupId;
        gname = lookup.groupName || gname;
      }
    }
    if (!gid && !gname) throw new Error("Vui lòng truyền groupId hoặc tên nhóm Zalo cần ghi chép ngầm.");
    const entry = gid ? { id: gid, name: gname || gid, enabled: true } : { id: gname, name: gname, enabled: true };
    const updated = saveSuiteConfig((cfg) => {
      const groups = Array.isArray(cfg.silentArchive.groups) ? cfg.silentArchive.groups : [];
      const existsIdx = groups.findIndex((g) => (typeof g === "object" ? g.id : g) === entry.id);
      if (existsIdx >= 0) groups[existsIdx] = entry;
      else groups.push(entry);
      cfg.silentArchive.groups = groups;
      return cfg;
    });
    return { ok: true, added: entry, silentArchiveGroups: updated.silentArchive.groups };
  }

  if (action === "disable_silent_archive") {
    const key = String(params.groupId ?? params.groupQuery ?? "").trim().toLowerCase();
    if (!key) throw new Error("Vui lòng truyền groupId hoặc tên nhóm cần tắt ghi chép ngầm.");
    const updated = saveSuiteConfig((cfg) => {
      cfg.silentArchive.groups = (cfg.silentArchive.groups ?? []).filter((g) => {
        const id = typeof g === "object" ? String(g.id ?? "") : String(g);
        const name = typeof g === "object" ? String(g.name ?? "") : String(g);
        return id.toLowerCase() !== key && !name.toLowerCase().includes(key);
      });
      return cfg;
    });
    return { ok: true, silentArchiveGroups: updated.silentArchive.groups };
  }

  if (action === "read_group_archive") {
    return readSilentGroupArchiveRecords({
      groupId: params.groupId,
      groupQuery: params.groupQuery,
      date: params.date || "today",
      limit: params.limit || 250,
    });
  }

  throw new Error(`Action không hợp lệ: ${action}`);
}

// ---------------------------------------------------------------------------
// OpenClaw Plugin Registration
// ---------------------------------------------------------------------------

let watchdogInterval = null;

export default {
  id: "emtroly-zalo-suite",
  name: "Em Trợ Lý Zalo User Suite",
  register(api) {
    attachBridgeHooks();

    // Start background watchdog & context rotation timer (45s)
    if (!watchdogInterval) {
      watchdogInterval = setInterval(() => {
        runWatchdogTickNow().catch(() => {});
      }, 45_000);
      watchdogInterval.unref?.();
      // Initial non-blocking check 8s after startup
      const bootTimer = setTimeout(() => {
        runWatchdogTickNow().catch(() => {});
      }, 8_000);
      bootTimer.unref?.();
    }

    // Tool 1: zalouser_find_user_by_phone (Owner DM Only)
    api.registerTool(
      {
        contextVersion: 2,
        create(context) {
          if (!resolveOwnerCaller(context, { requireDm: true })) return null;
          return {
            name: "zalouser_find_user_by_phone",
            label: "Tra tài khoản Zalo theo số điện thoại (Chỉ Chủ sở hữu DM)",
            description:
              "Tìm tài khoản Zalo cá nhân (userId và tên hiển thị) từ 1 số điện thoại (0xxx hoặc +84xxx) thông qua phiên Zalo đang đăng nhập. Chỉ dành cho Chủ sở hữu trong chat riêng (DM), không tra hàng loạt. Tìm thấy tài khoản không đảm bảo 100% nhắn được nếu đối phương chặn tin người lạ; hãy báo tên tìm được để Chủ xác nhận trước khi gửi tin.",
            parameters: {
              type: "object",
              properties: {
                phoneNumber: { type: "string", description: "Một số điện thoại cần tra (ví dụ: 0912345678 hoặc +84912345678)" },
              },
              required: ["phoneNumber"],
              additionalProperties: false,
            },
            async execute(_toolCallId, params) {
              context.assertInvocationCurrent?.();
              if (!resolveOwnerCaller(context, { requireDm: true })) {
                throw new Error("Chỉ Chủ sở hữu trong tin nhắn riêng (DM) mới được phép tra số điện thoại Zalo.");
              }
              const res = await lookupZaloUserByPhone(params?.phoneNumber, "default");
              return { content: [{ type: "text", text: JSON.stringify(res, null, 2) }], details: res };
            },
          };
        },
      },
      { name: "zalouser_find_user_by_phone" },
    );

    // Tool 2: zalouser_get_group_members (Owner Only)
    api.registerTool(
      {
        contextVersion: 2,
        create(context) {
          if (!resolveOwnerCaller(context, { requireDm: false })) return null;
          return {
            name: "zalouser_get_group_members",
            label: "Lấy danh sách nhóm & thành viên nhóm Zalo",
            description:
              "Lấy danh sách các nhóm Zalo hoặc danh sách thành viên (userId, displayName) của một nhóm Zalo theo groupId hoặc tên nhóm (groupQuery) để phục vụ Chủ sở hữu.",
            parameters: {
              type: "object",
              properties: {
                groupId: { type: "string", description: "ID số của nhóm Zalo (tùy chọn nếu đã truyền groupQuery)" },
                groupQuery: { type: "string", description: "Tên nhóm Zalo cần tìm (tùy chọn; để trống cả 2 sẽ liệt kê các nhóm hiện có)" },
                limit: { type: "number", description: "Số lượng thành viên tối đa trả về (mặc định 200)" },
              },
              additionalProperties: false,
            },
            async execute(_toolCallId, params) {
              context.assertInvocationCurrent?.();
              if (!resolveOwnerCaller(context, { requireDm: false })) {
                throw new Error("Chỉ Chủ sở hữu mới được phép truy xuất danh sách thành viên nhóm Zalo.");
              }
              const res = await fetchZaloGroupMembers(params ?? {}, "default");
              return { content: [{ type: "text", text: JSON.stringify(res, null, 2) }], details: res };
            },
          };
        },
      },
      { name: "zalouser_get_group_members" },
    );

    // Tool 3: zalouser_send_file (Buffer-based Reliable File Delivery)
    api.registerTool(
      {
        contextVersion: 2,
        create(context) {
          if (!resolveOwnerCaller(context, { requireDm: false })) return null;
          return {
            name: "zalouser_send_file",
            label: "Gửi file đính kèm ổn định qua Zalo (Buffer Direct)",
            description:
              "Gửi file cục bộ (PDF, DOCX, XLSX, PNG, JPG, MP3, MP4 <= 25MB) trực tiếp qua bộ đệm Zalo ổn định, tránh lỗi timeout đường dẫn tiếng Việt hoặc LocalMediaAccessError.",
            parameters: {
              type: "object",
              properties: {
                threadId: { type: "string", description: "ID người nhận hoặc nhóm Zalo" },
                filePath: { type: "string", description: "Đường dẫn tuyệt đối tới file cần gửi" },
                caption: { type: "string", description: "Lời nhắn đi kèm file (tùy chọn)" },
                isGroup: { type: "boolean", description: "True nếu gửi vào nhóm Zalo, False nếu gửi cá nhân" },
              },
              required: ["threadId", "filePath"],
              additionalProperties: false,
            },
            async execute(_toolCallId, params) {
              context.assertInvocationCurrent?.();
              if (!resolveOwnerCaller(context, { requireDm: false })) {
                throw new Error("Chỉ Chủ sở hữu mới được dùng công cụ gửi file Zalo trực tiếp.");
              }
              const res = await sendZaloFileViaBuffer(params ?? {});
              return { content: [{ type: "text", text: JSON.stringify(res, null, 2) }], details: res };
            },
          };
        },
      },
      { name: "zalouser_send_file" },
    );

    // Tool 4: zalouser_manage_suite (Human Takeover, Excluded Contacts, Silent Group Archive & Summary)
    api.registerTool(
      {
        contextVersion: 2,
        create(context) {
          if (!resolveOwnerCaller(context, { requireDm: false })) return null;
          return {
            name: "zalouser_manage_suite",
            label: "Quản lý Tiện ích Zalo (Nhường lời Chủ thật, Loại trừ người thân, Ghi chép & Tóm tắt nhóm ngầm)",
            description:
              "Quản lý bộ tính năng Zalo nâng cao theo lệnh Chủ sở hữu: xem trạng thái ('status'), tạm dừng/tiếp tục bot ở 1 hội thoại ('pause_thread' / 'resume_thread'), thêm/bớt người thân không tự trả lời ('add_excluded_contact' / 'remove_excluded_contact'), bật/tắt ghi chép ngầm nhóm Zalo ('enable_silent_archive' / 'disable_silent_archive'), và đọc lịch sử nhóm đã ghi chép để tóm tắt báo cáo ('read_group_archive').",
            parameters: {
              type: "object",
              properties: {
                action: {
                  type: "string",
                  enum: [
                    "status",
                    "pause_thread",
                    "resume_thread",
                    "add_excluded_contact",
                    "remove_excluded_contact",
                    "enable_silent_archive",
                    "disable_silent_archive",
                    "read_group_archive",
                  ],
                },
                threadId: { type: "string" },
                minutes: { type: "number" },
                contactIdOrName: { type: "string" },
                groupId: { type: "string" },
                groupQuery: { type: "string" },
                date: { type: "string", description: "'today' hoặc 'YYYY-MM-DD'" },
                limit: { type: "number" },
              },
              required: ["action"],
              additionalProperties: false,
            },
            async execute(_toolCallId, params) {
              context.assertInvocationCurrent?.();
              if (!resolveOwnerCaller(context, { requireDm: false })) {
                throw new Error("Chỉ Chủ sở hữu mới được thay đổi cấu hình tiện ích Zalo.");
              }
              const res = await executeSuiteManagement(params ?? {});
              return { content: [{ type: "text", text: JSON.stringify(res, null, 2) }], details: res };
            },
          };
        },
      },
      { name: "zalouser_manage_suite" },
    );

    // Command 1: /zalopause
    api.registerCommand({
      name: "zalopause",
      description: "Xem hoặc bật/tắt tạm dừng AI trả lời tự động trên Zalo (Human Takeover)",
      channels: ["telegram", "zalouser"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: true,
      async handler(context) {
        if (!resolveOwnerCaller(context, { requireDm: true })) {
          return { text: "Lệnh /zalopause chỉ dành cho Chủ sở hữu trong chat riêng (DM)." };
        }
        const args = String(context.args ?? context.commandBody ?? "").replace(/^\/zalopause\b/i, "").trim();
        if (!args) {
          const paused = readTakeoverState();
          const entries = Object.entries(paused);
          const cfg = loadSuiteConfig();
          const excl = (cfg.humanTakeover?.excludedContacts ?? []).join(", ") || "(chưa có)";
          if (!entries.length) {
            return {
              text:
                `🤖 Hiện không có hội thoại Zalo nào đang tạm dừng.\n` +
                `• Tự động nhường lời khi Chủ thật nhắn tin: ${cfg.humanTakeover?.pauseMinutes ?? 20} phút.\n` +
                `• Danh sách người thân loại trừ: ${excl}\n\n` +
                `Mẹo: Ngay trong khung chat Zalo với khách, anh/chị nhắn tin trực tiếp là Bot tự nhường lời 20 phút, hoặc gõ /tamdung 60, /tieptuc.`,
            };
          }
          const lines = entries.map(
            ([tid, info]) => `• ${tid}: tạm dừng tới ${new Date(info.pausedUntil).toLocaleTimeString("vi-VN")}`,
          );
          return { text: `⏸ Các hội thoại Zalo đang tạm dừng AI:\n${lines.join("\n")}\n\nGõ /zalopause off <threadId> để bật lại ngay.` };
        }
        const parts = args.split(/\s+/);
        if (parts[0].toLowerCase() === "off" && parts[1]) {
          setThreadPause(parts[1], 0, "slash_command_resume");
          return { text: `▶️ Đã bật lại AI cho hội thoại Zalo ${parts[1]}.` };
        }
        if (parts[0]) {
          const mins = Number(parts[1]) > 0 ? Number(parts[1]) : 20;
          setThreadPause(parts[0], mins, "slash_command_pause");
          return { text: `⏸ Đã tạm dừng AI cho hội thoại Zalo ${parts[0]} trong ${mins} phút.` };
        }
        return { text: "Cú pháp: /zalopause [threadId] [số_phút] hoặc /zalopause off <threadId>" };
      },
    });

    // Command 2: /zaloarchive
    api.registerCommand({
      name: "zaloarchive",
      description: "Quản lý các nhóm Zalo đang ghi chép ngầm (Silent Group Archive)",
      channels: ["telegram", "zalouser"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: true,
      async handler(context) {
        if (!resolveOwnerCaller(context, { requireDm: true })) {
          return { text: "Lệnh /zaloarchive chỉ dành cho Chủ sở hữu trong chat riêng (DM)." };
        }
        const args = String(context.args ?? context.commandBody ?? "").replace(/^\/zaloarchive\b/i, "").trim();
        if (!args) {
          const groups = loadSuiteConfig().silentArchive?.groups ?? [];
          const listTxt = groups.length
            ? groups.map((g) => (typeof g === "object" ? `• ${g.name} (ID: ${g.id})` : `• ${g}`)).join("\n")
            : "(chưa bật nhóm nào)";
          return {
            text:
              `📒 Nhóm Zalo đang ghi chép ngầm (0 tốn token, không tự phát ngôn):\n${listTxt}\n\n` +
              `• Bật nhóm: /zaloarchive add <tên_nhóm_hoặc_ID>\n` +
              `• Tắt nhóm: /zaloarchive remove <tên_nhóm_hoặc_ID>\n` +
              `• Hoặc nhắn tự nhiên cho Trợ lý: "Tóm tắt nội dung nhóm <Tên Nhóm> hôm nay".`,
          };
        }
        const mAdd = args.match(/^(?:add|on)\s+(.+)$/i);
        if (mAdd) {
          const q = mAdd[1].trim();
          const res = await executeSuiteManagement({
            action: "enable_silent_archive",
            ...(/^\d+$/.test(q) ? { groupId: q } : { groupQuery: q }),
          });
          return { text: `✅ Đã bật ghi chép ngầm cho nhóm Zalo: ${res.added.name} (${res.added.id}).` };
        }
        const mRem = args.match(/^(?:remove|off|del)\s+(.+)$/i);
        if (mRem) {
          await executeSuiteManagement({ action: "disable_silent_archive", groupQuery: mRem[1].trim() });
          return { text: `✅ Đã tắt ghi chép ngầm cho nhóm khớp "${mRem[1].trim()}".` };
        }
        return { text: "Cú pháp: /zaloarchive add <tên_nhóm_hoặc_ID> hoặc /zaloarchive remove <tên_nhóm_hoặc_ID>" };
      },
    });

    // Command 3: /zaloaddons
    api.registerCommand({
      name: "zaloaddons",
      description: "Xem danh sách các tính năng Zalo User Addons đã cài đặt theo Skill",
      channels: ["telegram", "zalouser"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: false,
      async handler(context) {
        if (!resolveOwnerCaller(context, { requireDm: true })) {
          return { text: "Lệnh /zaloaddons chỉ dành cho Chủ sở hữu trong chat riêng (DM)." };
        }
        const cfg = loadSuiteConfig();
        const stateDoc = readJsonSafe(path.join(stateRoot, "state", "zalo-addons-state.json"), {}) || {};
        const installed = stateDoc.installed ?? {};
        const lines = Object.entries(installed).map(
          ([id, meta]) => `• ${meta?.status === "applied" ? "✅" : "⚠️"} ${id} (${meta?.source_tier || "builtin"})`,
        );
        return {
          text:
            `🧩 Trạng thái Bộ Tính Năng Zalo Mở Rộng (Skill-Driven Addons):\n` +
            (lines.length ? lines.join("\n") : "• Đã nạp cấu hình mặc định emtroly-zalo-suite") +
            `\n\nTính năng đang bật: ${Object.entries(cfg.features || {}).filter(([, v]) => v).map(([k]) => k).join(", ")}.\n` +
            `Khi cập nhật kho Skill mới có zalo-addon.json (/updateskills), tính năng Zalo mới sẽ tự động được kích hoạt!`,
        };
      },
    });
  },
};
