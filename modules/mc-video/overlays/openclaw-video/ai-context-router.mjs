import { randomUUID } from "node:crypto";
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import path from "node:path";

const SESSION_TTL_MS = 2 * 60 * 60 * 1000;
const ATTACH_TTL_MS = 45 * 60 * 1000;
const MSG_TTL_MS = 25 * 60 * 1000;
const HANDOFF_TTL_MS = 3 * 60 * 1000;
const INTENT_CACHE_TTL_MS = 15_000;
const DEFAULT_BASE_URL = "https://codex.anhlaptrinh.vn/v1";
const FAST_MODELS = ["gpt-6.2-astra", "cx/gpt-5.4", "gpt-5.4", "gpt-4o-mini", "gpt-4o"];

const VIDEO_DOMAIN_HINT_RE =
  /\b(?:video|clip|thuoc phim|reel|reels|tiktok|shorts|kich ban|ban nhap|ban dung|render|ket xuat|xuat mp4|mp4|do hoa|motion|studio|open\s*montage|mc|nguoi dan|avatar|khau hinh|long tieng|ghep video|cat khoang lang|b-roll|broll)\b/;

const SHORT_FOLLOWUP_HINT_RE =
  /\b(?:duyet|ok|oke|okay|oki|dong y|chot|trien|quat|lam|dung|xuat|sua|doi|thay|them|bo|rut gon|ngan|dai|xong chua|den dau|tien do|lau vay|sap xong|gui lai|xin lai|huy|thoi|khoan|doi anh|cho anh|anh nay|hinh nay|clip nay)\b/;

export function plainVi(input) {
  return String(input ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();
}

export function stripReplyAndMediaTags(rawText) {
  let text = String(rawText ?? "").replace(/<media:[^>]+>/gi, "").trim();
  // Strip leading quoted blocks (> ...) or [Replying to ...] wrappers if present
  text = text.replace(/^\[(?:replying to|tra loi)[^\]]*\]\s*/i, "");
  const lines = text.split(/\r?\n/);
  const nonQuoteLines = lines.filter((line) => !/^\s*>/.test(line));
  if (nonQuoteLines.length > 0 && nonQuoteLines.join("\n").trim()) {
    text = nonQuoteLines.join("\n").trim();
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

let stateQueue = Promise.resolve();
function serializeStateOp(fn) {
  const next = stateQueue.then(fn, fn);
  stateQueue = next.catch(() => {});
  return next;
}

function pruneSession(sess, now = Date.now()) {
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
      updatedAt: 0,
    };
  }
  const expired = now - Number(sess.updatedAt || 0) > SESSION_TTL_MS;
  const images = Array.isArray(sess.images)
    ? sess.images.filter((x) => x?.path && Number(x.expires || 0) > now)
    : [];
  const clips = Array.isArray(sess.clips)
    ? sess.clips.filter((x) => x?.path && Number(x.expires || 0) > now)
    : [];
  const recentMessages = Array.isArray(sess.recentMessages)
    ? sess.recentMessages.filter((m) => m?.text && now - Number(m.ts || 0) < MSG_TTL_MS).slice(-6)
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
    updatedAt: Number(sess.updatedAt || 0),
  };
}

export async function readUnifiedSession(stateRoot, accountId, sender) {
  const doc = (await readJsonSafe(unifiedFilePath(stateRoot))) ?? {};
  const key = sessionId(accountId, sender);
  const sess = pruneSession(doc?.sessions?.[key]);
  // Hydrate from legacy pending-video-approval.json if written by Python CLI (e.g. Video Ngắn AI make_reel.py)
  const legacy = await readJsonSafe(legacyPendingPath(stateRoot));
  if (
    legacy?.app &&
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
}

export function updateUnifiedSession(stateRoot, accountId, sender, updater) {
  return serializeStateOp(async () => {
    const file = unifiedFilePath(stateRoot);
    const doc = (await readJsonSafe(file)) ?? { version: 1, sessions: {} };
    if (!doc.sessions || typeof doc.sessions !== "object") doc.sessions = {};
    const key = sessionId(accountId, sender);
    const now = Date.now();
    const cur = pruneSession(doc.sessions[key], now);
    const patch = typeof updater === "function" ? updater(cur, now) : updater;
    const merged = pruneSession({ ...cur, ...patch, updatedAt: now }, now);
    doc.sessions[key] = merged;
    await writeJsonAtomic(file, doc);

    if (merged.stage === "awaiting_approval" && merged.activeApp) {
      await writeJsonAtomic(legacyPendingPath(stateRoot), {
        app: merged.activeApp,
        sender: String(sender),
        jobId: merged.jobId || merged.storyboardId || "",
        topic: merged.topic || "",
        updatedAt: now,
      }).catch(() => {});
    } else if (merged.stage !== "awaiting_approval") {
      const leg = await readJsonSafe(legacyPendingPath(stateRoot));
      if (leg && (!merged.activeApp || leg.app === merged.activeApp)) {
        await rm(legacyPendingPath(stateRoot), { force: true }).catch(() => {});
      }
    }
    return merged;
  });
}

export function recordInboundTurn(stateRoot, accountId, sender, { text = "", images = [], clips = [] } = {}) {
  const cleanText = stripReplyAndMediaTags(text);
  return updateUnifiedSession(stateRoot, accountId, sender, (cur, now) => {
    const mergeUniqueMedia = (existing, incoming) => {
      if (!incoming.length) return existing;
      const byPath = new Map(existing.map((x) => [x.path, x]));
      for (const rawP of incoming) {
        const p = String(rawP);
        byPath.set(p, { path: p, expires: now + ATTACH_TTL_MS });
      }
      return [...byPath.values()].slice(-8);
    };
    const nextImages = mergeUniqueMedia(cur.images, images);
    const nextClips = mergeUniqueMedia(cur.clips, clips);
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

export async function resolveAiEndpoint(stateRoot, appEnvDir = "") {
  if (appEnvDir) {
    const envVars = await parseDotEnv(path.join(appEnvDir, ".env"));
    const envKey = envVars.OPENAI_API_KEY || envVars.PBAI_CODEX_API_KEY || envVars.TOKEN_CODEX_API_KEY || "";
    const envBase = envVars.OPENAI_BASE_URL || envVars.PBAI_CODEX_BASE_URL || "";
    if (envKey && !envKey.startsWith("sk-your") && !envKey.startsWith("${")) {
      return {
        baseUrl: (envBase || DEFAULT_BASE_URL).replace(/\/+$/, ""),
        apiKey: envKey,
        model: envVars.OPENAI_CHAT_MODEL || FAST_MODELS[0],
      };
    }
  }

  let secretKey = "";
  try {
    secretKey = (await readFile(path.join(stateRoot, "member-provider.secret"), "utf8"))
      .replace(/^\uFEFF/, "")
      .trim();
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
    if (!apiKey) continue;
    const models = Array.isArray(prov.models)
      ? prov.models
          .map((m) => String(m?.id || ""))
          .filter((id) => id && !id.toLowerCase().includes("image"))
      : [];
    return {
      baseUrl: String(prov.baseUrl).replace(/\/+$/, ""),
      apiKey,
      model: models[0] || FAST_MODELS[0],
    };
  }

  if (secretKey) {
    return { baseUrl: DEFAULT_BASE_URL, apiKey: secretKey, model: FAST_MODELS[0] };
  }
  return null;
}

export function shouldConsultAiRouter(rawText, unifiedSession) {
  const clean = stripReplyAndMediaTags(rawText);
  if (!clean || clean.startsWith("/")) return false;
  const norm = plainVi(clean);

  if (unifiedSession?.handoff?.targetApp) return true;
  if (unifiedSession?.stage === "awaiting_approval" && unifiedSession?.activeApp) return true;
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
    /\b(?:open\s*montage(?:inc)?|(?:video|clip|thuoc phim)\s+do\s+hoa|do\s+hoa\s+(?:studio|chuyen\s+dong|video|remotion)|motion\s+graphics?|studio\s+pro|ghep\s+(?:nhieu\s+)?(?:video|clip)|cat\s+khoang\s+lang)\b/.test(
      norm
    )
  ) {
    return "openmontage-video";
  }
  if (
    /\b(?:video\s+nguoi\s+dan|nguoi\s+dan\s+ai|mc[\s-]*video|video\s+mc|\bmc\b|nguoi\s+dan|nguoi\s+ao|avatar|khau\s+hinh|video\s+tho|clip\s+tho|giu\s+(?:nguyen\s+)?giong\s+goc)\b/.test(
      norm
    )
  ) {
    return "mc-video";
  }
  if (/\b(?:video\s+ngan(?:\s+ai)?|xuong\s+video|video[\s-]*factory|tao-video-reel|nhan\s+vat\s+ai)\b/.test(norm)) {
    return "video-factory-ai";
  }
  return fallbackApp;
}

export function heuristicFallbackClassify(cleanText, unifiedSession) {
  const norm = plainVi(cleanText);
  const activeApp = unifiedSession?.activeApp || null;
  const stage = unifiedSession?.stage || "idle";
  const explicitApp = inferTargetAppFromText(norm, null);

  if (/^(?:xoa|bo)\s+(?:tep|anh|hinh|video|clip)\b/.test(norm)) {
    return { intent: "clear_attachments", target_app: activeApp || explicitApp };
  }

  if (stage === "awaiting_approval" && activeApp) {
    if (explicitApp && explicitApp !== activeApp && /\b(?:doi|chuyen|lam\s+bang|dung|sang|qua)\b/.test(norm)) {
      return {
        intent: "switch_app",
        target_app: explicitApp,
        merged_topic: unifiedSession.topic || cleanText,
      };
    }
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
  if (activeApp && /\b(?:gui\s+lai|xin\s+lai)\b/.test(norm)) {
    return { intent: "resend_video", target_app: activeApp };
  }
  if (explicitApp && VIDEO_DOMAIN_HINT_RE.test(norm) && !norm.endsWith("?")) {
    return { intent: "create_new", target_app: explicitApp, merged_topic: cleanText };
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

  // Check active cross-plugin handoff first (0ms)
  if (unifiedSession?.handoff?.targetApp && Date.now() - Number(unifiedSession.handoff.ts || 0) < HANDOFF_TTL_MS) {
    return {
      intent: "create_new",
      target_app: unifiedSession.handoff.targetApp,
      merged_topic: unifiedSession.handoff.prompt || unifiedSession.topic || clean,
      from_handoff: true,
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
      "3 ứng dụng Video trong hệ thống:\n" +
      '- "openmontage-video": Video Đồ Họa Studio (Motion graphics đa cảnh Remotion, infographic, B-Roll điện ảnh, hoặc ghép nối/cắt khoảng lặng video quay sẵn).\n' +
      '- "mc-video": Video Người Dẫn AI (MC ảo / avatar khẩu hình thuyết trình kèm thẻ minh họa, hoặc dựng clip thô giữ giọng gốc).\n' +
      '- "video-factory-ai": Video Ngắn AI (Video Reels/TikTok kể chuyện có nhân vật AI xuyên suốt các cảnh — mặc định khi khách chỉ nói "tạo video ngắn/reel" chung chung không nêu đồ họa hay MC).\n\n' +
      "Các `intent` hợp lệ:\n" +
      '- "approve": Người dùng đồng ý/duyệt bản nháp đang chờ để bắt đầu dựng video (VD: "A duyệt nhé", "ok triển đi e", "ổn đó xuất luôn", "chốt nha", "làm đi em").\n' +
      '- "edit_draft": Người dùng góp ý sửa nội dung kịch bản đang chờ duyệt và muốn xem lại bản nháp mới trước khi dựng (điền rõ yêu cầu sửa vào `edit_instructions`).\n' +
      '- "edit_and_approve": Người dùng VỪA dặn chỉnh sửa nhẹ VỪA bảo làm/xuất video luôn trong cùng 1 câu (VD: "câu 2 hơi dài rút gọn chút rồi làm luôn cho anh nhé", "đổi sang khung dọc rồi xuất luôn đi e"). Điền yêu cầu sửa vào `edit_instructions`.\n' +
      '- "check_status": Hỏi tiến độ bản dựng (VD: "xong chưa e?", "ủa lâu vậy?", "đến đâu rồi?", "sắp có video chưa?").\n' +
      '- "resend_video": Yêu cầu gửi lại file video MP4 vừa làm xong.\n' +
      '- "clear_attachments": Yêu cầu xóa/bỏ ảnh hoặc video đính kèm trước đó.\n' +
      '- "hold_for_media": Báo chờ/tạm hoãn để gửi thêm ảnh hoặc clip (VD: "khoan từ từ để a gửi thêm tấm ảnh"). Viết câu đáp lịch sự vào `reply_text`.\n' +
      '- "switch_app": Đang ở 1 app nhưng muốn chuyển chủ đề/kịch bản/ảnh hiện tại sang app video khác (VD: "thôi đừng làm MC nữa, lấy kịch bản này qua làm Video Đồ Họa đi"). Đặt `target_app` là app đích và `merged_topic` là chủ đề đầy đủ.\n' +
      '- "cancel": Hủy bỏ bản nháp hiện tại, không làm nữa. Viết câu đáp lịch sự vào `reply_text`.\n' +
      '- "create_new": Yêu cầu tạo một video mới (không phải sửa bản nháp cũ). Đặt `target_app` đúng 1 trong 3 app trên và gộp ngữ cảnh tin nhắn gần nhất vào `merged_topic`.\n' +
      '- "general_chat": Câu hỏi hoặc trò chuyện khác không phải thao tác trên ứng dụng video (VD: hỏi thời tiết, code, đăng bài, Zalo, tài liệu...). Đặt `target_app`: "other".\n\n' +
      "Chỉ trả về JSON:\n" +
      '{"intent":"...","target_app":"openmontage-video|mc-video|video-factory-ai|other","edit_instructions":"","merged_topic":"","reply_text":""}';

    const userContextPayload =
      `[TRẠNG THÁI HIỆN TẠI]\n` +
      `- activeApp: ${unifiedSession?.activeApp || "none"}\n` +
      `- stage: ${unifiedSession?.stage || "idle"}\n` +
      `- topic hiện tại: ${unifiedSession?.topic || "(trống)"}\n` +
      `- tóm tắt kịch bản nháp: ${(unifiedSession?.draftSummary || "(trống)").slice(0, 600)}\n` +
      `- số ảnh vừa đính kèm: ${unifiedSession?.images?.length || 0}\n` +
      `- số video clip vừa đính kèm: ${unifiedSession?.clips?.length || 0}\n` +
      `- các tin nhắn gần đây:\n${recentTextSummary || "(không có)"}\n\n` +
      `[TIN NHẮN MỚI CỦA NGƯỜI DÙNG]\n"${clean}"`;

    const fetchFn = globalThis.__EMTROLY_AI_FETCH || globalThis.fetch;
    const modelsToTry = [endpoint.model, ...FAST_MODELS.filter((m) => m !== endpoint.model)].slice(0, 2);

    for (const model of modelsToTry) {
      try {
        const res = await fetchFn(`${endpoint.baseUrl}/chat/completions`, {
          method: "POST",
          headers: {
            Authorization: `Bearer ${endpoint.apiKey}`,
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
            return { ...parsed, source: "ai" };
          }
        }
      } catch {
        // try next model or fallback
      }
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
