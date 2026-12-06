import { execFile, spawn } from "node:child_process";
import { appendFileSync, chmodSync, copyFileSync, existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { randomUUID } from "node:crypto";
import os from "node:os";
import path from "node:path";

const settings = JSON.parse(readFileSync(new URL("./settings.json", import.meta.url), "utf8").replace(/^\uFEFF/, ""));
const stateRoot = settings.runtimeRoot;
let loginActive = false;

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

function normalizedTarget(value) {
  const raw = String(value ?? "").trim();
  if (!raw) return "";
  if (raw.includes(":group:") || raw.includes(":supergroup:") || raw.includes(":channel:") || raw.startsWith("-")) return raw;
  const parts = raw.split(":").filter(Boolean);
  const tail = parts.at(-1) ?? "";
  if (/^[1-9]\d*$/.test(tail)) return tail;
  return raw.replace(/^(?:telegram|zalouser|zalo|tg):/i, "").replace(/^user:/i, "");
}

function isGroupOrChannelRaw(value) {
  const raw = String(value ?? "").trim();
  if (!raw) return false;
  return (
    raw.startsWith("-") ||
    raw.includes(":group:") ||
    raw.includes(":supergroup:") ||
    raw.includes(":channel:") ||
    raw.includes(":room:") ||
    raw.startsWith("telegram:group:") ||
    raw.startsWith("telegram:channel:") ||
    raw.startsWith("zalouser:group:")
  );
}

export function extractDirectPeerFromSessionKey(sessionKey, channelName = "telegram", expectedAccount = "") {
  const sk = String(sessionKey ?? "").trim();
  if (!sk || isGroupOrChannelRaw(sk)) return "";
  const escapedCh = String(channelName).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const reScoped = new RegExp(`(?:^|:)${escapedCh}:(?:([A-Za-z0-9_.-]+):)?(?:direct|dm|private|user):([1-9]\\d*)(?:$|:)`);
  const m1 = sk.match(reScoped);
  if (m1) {
    const acc = m1[1] ?? "";
    if (acc && expectedAccount && acc !== expectedAccount) return "";
    return m1[2];
  }
  const reShort = new RegExp(`^${escapedCh}:(?:([A-Za-z0-9_.-]+):)?([1-9]\\d*)$`);
  const m2 = sk.match(reShort);
  if (m2) {
    const acc = m2[1] ?? "";
    if (acc && expectedAccount && acc !== expectedAccount && !/^(?:direct|dm|private|user)$/.test(acc)) return "";
    return m2[2];
  }
  return "";
}

export function telegramOwners(config) {
  return new Set((config.commands?.ownerAllowFrom ?? []).flatMap((entry) => {
    const match = String(entry).match(/^(?:telegram:)?([1-9]\d*)$/);
    return match ? [match[1]] : [];
  }));
}

export function zaloOwners(config) {
  return new Set((config.commands?.ownerAllowFrom ?? []).flatMap((entry) => {
    const match = String(entry).match(/^zalouser:([1-9]\d*)$/);
    return match ? [match[1]] : [];
  }));
}

function currentConfig() {
  return JSON.parse(readFileSync(path.join(stateRoot, "openclaw.json"), "utf8").replace(/^\uFEFF/, ""));
}

function isDirectChannelContext(context, sender, channelName = "telegram", expectedAccount = settings.telegramAccount) {
  const chatType = String(context.chatType ?? context.deliveryContext?.chatType ?? "").trim().toLowerCase();
  if (chatType === "group" || chatType === "supergroup" || chatType === "channel" || chatType === "room") {
    return false;
  }
  const fromRaw = String(context.from ?? "").trim();
  const toRaw = String(context.to ?? context.agentTo ?? context.deliveryContext?.to ?? "").trim();
  const chatIdRaw = String(context.chatId ?? context.conversationId ?? context.nativeChannelId ?? "").trim();
  const sessionKey = String(context.sessionKey ?? "").trim();
  if (
    isGroupOrChannelRaw(fromRaw) ||
    isGroupOrChannelRaw(toRaw) ||
    isGroupOrChannelRaw(chatIdRaw) ||
    isGroupOrChannelRaw(sessionKey)
  ) {
    return false;
  }
  if (toRaw && normalizedTarget(toRaw) === sender) return true;
  if (fromRaw && normalizedTarget(fromRaw) === sender) return true;
  if (chatIdRaw && normalizedTarget(chatIdRaw) === sender) return true;
  if (extractDirectPeerFromSessionKey(sessionKey, channelName, expectedAccount) === sender) return true;
  const contextSender = normalizedTarget(context.requesterSenderId ?? context.senderId ?? "");
  if (
    (sessionKey === `agent:${settings.agentId}:main` || sessionKey.startsWith(`agent:${settings.agentId}:main:`)) &&
    contextSender === sender
  ) {
    return true;
  }
  if ((chatType === "direct" || chatType === "private") && contextSender === sender) {
    return true;
  }
  return false;
}

export function isDirectTelegramContext(context, sender) {
  return isDirectChannelContext(context, sender, "telegram", settings.telegramAccount);
}

function detectContextChannel(context) {
  const route = context.deliveryContext ?? {};
  const explicit = route.channel ?? context.messageChannel ?? context.agentChannel ?? context.channelId ?? context.channel;
  if (explicit) return String(explicit).trim().toLowerCase();
  const fromRaw = String(context.from ?? "").trim().toLowerCase();
  if (fromRaw.startsWith("telegram:")) return "telegram";
  if (fromRaw.startsWith("zalouser:")) return "zalouser";
  const sk = String(context.sessionKey ?? "");
  if (sk.includes(":telegram:")) return "telegram";
  if (sk.includes(":zalouser:")) return "zalouser";
  return "";
}

export function resolveAuthorizedTelegramOwner(context, config = currentConfig()) {
  const route = context.deliveryContext ?? {};
  const channel = detectContextChannel(context);
  const accountId = route.accountId ?? context.agentAccountId ?? context.accountId;
  if (context.senderIsOwner !== true) return "";
  if (channel !== "telegram") return "";
  if (accountId && accountId !== settings.telegramAccount) return "";
  if (context.agentId && context.agentId !== settings.agentId) return "";
  if (typeof context.assertInvocationCurrent !== "function") return "";
  const owners = telegramOwners(config);
  let sender = normalizedTarget(context.requesterSenderId ?? context.senderId ?? "");
  if ((!sender || sender === "gateway-owner") && (!context.requesterSenderId || context.requesterSenderId === "gateway-owner")) {
    const directPeer = extractDirectPeerFromSessionKey(context.sessionKey, "telegram", settings.telegramAccount);
    const candidate = directPeer || normalizedTarget(route.to ?? context.to ?? context.agentTo ?? context.nativeChannelId ?? "");
    if (candidate && owners.has(candidate)) sender = candidate;
  }
  if (!sender || !owners.has(sender)) return "";
  if (!isDirectTelegramContext(context, sender)) return "";
  return sender;
}

export function resolveAuthorizedCrossChannelOwner(context, config = currentConfig()) {
  const tgOwner = resolveAuthorizedTelegramOwner(context, config);
  if (tgOwner) return { channel: "telegram", sender: tgOwner };
  const route = context.deliveryContext ?? {};
  const channel = detectContextChannel(context);
  const accountId = route.accountId ?? context.agentAccountId ?? context.accountId;
  if (context.senderIsOwner !== true) return null;
  if (channel !== "zalouser") return null;
  if (accountId && accountId !== settings.zaloAccount) return null;
  if (context.agentId && context.agentId !== settings.agentId) return null;
  if (typeof context.assertInvocationCurrent !== "function") return null;
  const zOwners = zaloOwners(config);
  let sender = normalizedTarget(context.requesterSenderId ?? context.senderId ?? "");
  if ((!sender || sender === "gateway-owner") && (!context.requesterSenderId || context.requesterSenderId === "gateway-owner")) {
    const directPeer = extractDirectPeerFromSessionKey(context.sessionKey, "zalouser", settings.zaloAccount);
    const candidate = directPeer || normalizedTarget(route.to ?? context.to ?? context.agentTo ?? context.nativeChannelId ?? "");
    if (candidate && zOwners.has(candidate)) sender = candidate;
  }
  if (!sender || !zOwners.has(sender)) return null;
  if (!isDirectChannelContext(context, sender, "zalouser", settings.zaloAccount)) return null;
  return { channel: "zalouser", sender };
}

export function authorizedToolContext(context, config = currentConfig()) {
  return Boolean(resolveAuthorizedTelegramOwner(context, config));
}

export function authorizedAnyOwnerToolContext(context, config = currentConfig()) {
  return Boolean(resolveAuthorizedCrossChannelOwner(context, config));
}

export function authorizedCommandContext(context, config = currentConfig()) {
  const channel = detectContextChannel(context);
  if (channel !== "telegram") return false;
  const sender =
    normalizedTarget(context.senderId ?? context.requesterSenderId ?? "") ||
    normalizedTarget(context.from ?? "") ||
    extractDirectPeerFromSessionKey(context.sessionKey, "telegram", settings.telegramAccount);
  return context.isAuthorizedSender !== false && context.senderIsOwner !== false && Boolean(sender) && telegramOwners(config).has(sender)
    && (!context.accountId || context.accountId === settings.telegramAccount)
    && isDirectTelegramContext(context, sender)
    && (!context.agentId || context.agentId === settings.agentId);
}

export function authorizedAnyOwnerCommandContext(context, config = currentConfig()) {
  if (authorizedCommandContext(context, config)) return { channel: "telegram" };
  const channel = detectContextChannel(context);
  if (channel !== "zalouser") return null;
  const sender =
    normalizedTarget(context.senderId ?? context.requesterSenderId ?? "") ||
    normalizedTarget(context.from ?? "") ||
    extractDirectPeerFromSessionKey(context.sessionKey, "zalouser", settings.zaloAccount);
  const ok = context.isAuthorizedSender !== false && context.senderIsOwner !== false && Boolean(sender) && zaloOwners(config).has(sender)
    && (!context.accountId || context.accountId === settings.zaloAccount)
    && isDirectChannelContext(context, sender, "zalouser", settings.zaloAccount)
    && (!context.agentId || context.agentId === settings.agentId);
  return ok ? { channel: "zalouser" } : null;
}

export function summarizeZaloHealth(health, accountId) {
  if (health?.ok !== true) return "Không kiểm tra được Gateway; chưa thể xác nhận kết nối Zalo.";
  const account = health.channels?.zalouser?.accounts?.[accountId] ?? health.channels?.zalouser;
  if (!account) return "Không thấy tài khoản Zalo đã cấu hình trong trạng thái Gateway.";
  const linked = account.linked === true ? "đã đăng nhập" : account.linked === false ? "chưa đăng nhập" : "chưa xác định đăng nhập";
  const running = account.running === true ? "đang chạy" : account.running === false ? "chưa chạy" : "chưa xác định hoạt động";
  const connected = account.connected === true ? "đã báo kết nối" : account.connected === false ? "chưa kết nối" : "chưa xác minh kết nối";
  return `Zalo: ${linked}; ${running}; ${connected}. Nếu chưa đăng nhập, dùng /zaloqr.`;
}

function writeGuiZaloStatusCache(payload) {
  try {
    const dir = path.join(stateRoot, "state");
    mkdirSync(dir, { recursive: true, mode: 0o700 });
    const dst = path.join(dir, "emtroly-zalo-status.json");
    const tmp = `${dst}.tmp-${process.pid}`;
    writeFileSync(tmp, JSON.stringify({ updatedAt: Date.now(), ...payload }), { encoding: "utf8", mode: 0o600 });
    renameSync(tmp, dst);
  } catch { }
}

function readLocalTelegramToken() {
  if (typeof existsSync !== "function") return "";
  const tokPath = path.join(stateRoot, "telegram.token");
  if (existsSync(tokPath)) {
    try {
      const v = readFileSync(tokPath, "utf8").trim();
      if (v) return v;
    } catch { }
  }
  try {
    const cfg = currentConfig();
    const accObj = cfg?.channels?.telegram?.accounts?.[settings.telegramAccount] ?? cfg?.channels?.telegram;
    const accTok = accObj?.botToken ?? cfg?.channels?.telegram?.botToken;
    if (typeof accTok === "string" && accTok.trim() && !accTok.includes("${")) return accTok.trim();
    const tokFileRaw = accObj?.tokenFile ?? cfg?.channels?.telegram?.tokenFile;
    if (typeof tokFileRaw === "string" && tokFileRaw.trim()) {
      const cand = path.isAbsolute(tokFileRaw.trim()) ? tokFileRaw.trim() : path.join(stateRoot, tokFileRaw.trim());
      if (existsSync(cand)) {
        const tfVal = readFileSync(cand, "utf8").trim();
        if (tfVal) return tfVal;
      }
    }
  } catch { }
  return "";
}

export function formatTelegramSendFailureHint(rawDetail, ownerId = "") {
  const detail = String(rawDetail ?? "");
  if (/chat not found|peer_id_invalid|bot can't initiate|bot was blocked|user is deactivated/i.test(detail)) {
    const idLabel = ownerId ? ` (Owner ID: ${ownerId})` : "";
    return `Telegram từ chối gửi ảnh QR${idLabel} vì Chủ sở hữu chưa mở Bot bấm START (/start) hoặc đã chặn Bot. Hãy mở chat riêng với Bot bấm /start rồi gõ lại /zaloqr.`;
  }
  return "";
}

async function sendDirectTelegramPhoto(ownerId, pngInput, caption, signal) {
  const token = readLocalTelegramToken();
  if (!token || typeof fetch !== "function") return { messageId: null, fatalHint: "" };
  let bytes = null;
  if (Buffer.isBuffer(pngInput)) {
    bytes = pngInput;
  } else if (typeof pngInput === "string" && typeof existsSync === "function" && existsSync(pngInput)) {
    bytes = readFileSync(pngInput);
  }
  if (!bytes || bytes.length === 0) return { messageId: null, fatalHint: "" };
  const apiBase = ((typeof process !== "undefined" && process.env?.EMTROLY_TELEGRAM_API_BASE) || "https://api.telegram.org").replace(/\/+$/, "");
  const form = new FormData();
  form.append("chat_id", ownerId);
  form.append("caption", caption);
  form.append("photo", new Blob([bytes], { type: "image/png" }), "zalo-login-qr.png");
  const ctrl = new AbortController();
  const onAbort = () => ctrl.abort();
  signal?.addEventListener("abort", onAbort, { once: true });
  const timer = setTimeout(() => ctrl.abort(), 20000);
  try {
    const resp = await fetch(`${apiBase}/bot${token}/sendPhoto`, {
      method: "POST",
      body: form,
      signal: ctrl.signal,
    });
    const data = await resp.json().catch(() => ({}));
    if (resp.ok && data?.ok && data?.result?.message_id) {
      return { messageId: String(data.result.message_id), fatalHint: "" };
    }
    if ((resp.status === 400 || resp.status === 403) && data?.description) {
      return { messageId: null, fatalHint: formatTelegramSendFailureHint(data.description, ownerId) };
    }
  } catch { } finally {
    if (typeof clearTimeout === "function") clearTimeout(timer);
    signal?.removeEventListener("abort", onAbort);
  }
  return { messageId: null, fatalHint: "" };
}

function extractLastJson(output) {
  if (!output) return null;
  const trimmed = output.trim();
  try { return JSON.parse(trimmed); } catch { }
  for (let i = trimmed.lastIndexOf("{"); i >= 0; i = trimmed.lastIndexOf("{", i - 1)) {
    try { return JSON.parse(trimmed.slice(i)); } catch { }
  }
  return null;
}

async function readZaloHealth() {
  const environment = { ...process.env, HOME: settings.runtimeHome, OPENCLAW_STATE_DIR: stateRoot, OPENCLAW_CONFIG_PATH: path.join(stateRoot, "openclaw.json") };
  delete environment.OPENCLAW_PROFILE;
  delete environment.OPENCLAW_HOME;
  return new Promise((resolve) => {
    execFile(settings.cliCommand ?? "/usr/bin/openclaw", [...(settings.cliPrefix ?? []), "gateway", "health", "--json"],
      { env: environment, timeout: 30000, maxBuffer: 1024 * 1024, windowsHide: true }, (error, stdout) => {
        if (error) return resolve(null);
        resolve(extractLastJson(stdout));
      });
  });
}

function parseOwnerTokens(rawItems, defaultChannel = "telegram") {
  const tg = [];
  const zalo = [];
  const list = Array.isArray(rawItems) ? rawItems : [rawItems];
  for (const raw of list) {
    for (const part of String(raw ?? "").split(/[,;\s]+/)) {
      const tok = part.trim();
      if (!tok) continue;
      const low = tok.toLowerCase();
      if (low.startsWith("zalouser:") || low.startsWith("zalo:")) {
        const id = tok.slice(tok.indexOf(":") + 1).trim();
        if (/^[1-9]\d{4,24}$/.test(id)) zalo.push(id);
        else throw new Error(`ID chủ sở hữu Zalo không hợp lệ: ${tok}`);
      } else if (low.startsWith("telegram:") || low.startsWith("tg:") || low.startsWith("id:")) {
        const id = tok.slice(tok.indexOf(":") + 1).trim();
        if (/^[1-9]\d{4,24}$/.test(id)) tg.push(id);
        else throw new Error(`ID chủ sở hữu Telegram không hợp lệ: ${tok}`);
      } else if (/^[1-9]\d{4,24}$/.test(tok)) {
        if (defaultChannel === "zalouser") zalo.push(tok);
        else tg.push(tok);
      } else {
        throw new Error(`ID chủ sở hữu phải là dãy số dương hợp lệ: ${tok}`);
      }
    }
  }
  return { telegramIds: [...new Set(tg)], zaloIds: [...new Set(zalo)] };
}

export function applyFiveLayerOwnersToConfig(rawCfg, { addTelegramIds = [], addZaloIds = [], syncAllowFrom = true } = {}) {
  const cfg = JSON.parse(JSON.stringify(rawCfg ?? {}));
  const tgSet = new Set(telegramOwners(cfg));
  const zaloSet = new Set(zaloOwners(cfg));

  if (syncAllowFrom) {
    const topAllow = cfg?.channels?.telegram?.allowFrom;
    if (Array.isArray(topAllow)) {
      for (const item of topAllow) {
        const s = String(item ?? "").trim();
        if (/^[1-9]\d{4,24}$/.test(s)) tgSet.add(s);
      }
    }
    const accAllow = cfg?.channels?.telegram?.accounts?.[settings.telegramAccount]?.allowFrom;
    if (Array.isArray(accAllow)) {
      for (const item of accAllow) {
        const s = String(item ?? "").trim();
        if (/^[1-9]\d{4,24}$/.test(s)) tgSet.add(s);
      }
    }
  }

  for (const id of addTelegramIds) {
    if (/^[1-9]\d{4,24}$/.test(String(id))) tgSet.add(String(id));
  }
  for (const id of addZaloIds) {
    if (/^[1-9]\d{4,24}$/.test(String(id))) zaloSet.add(String(id));
  }

  const tgList = [...tgSet];
  const zaloList = [...zaloSet];

  const commands = (cfg.commands && typeof cfg.commands === "object") ? cfg.commands : (cfg.commands = {});
  const otherOwners = (Array.isArray(commands.ownerAllowFrom) ? commands.ownerAllowFrom : []).filter((entry) => {
    const s = String(entry ?? "").trim();
    if (!s || s === "*") return false;
    return !/^(?:telegram:)?[1-9]\d*$/.test(s) && !/^zalouser:[1-9]\d*$/.test(s);
  });

  // Layer 1: commands.ownerAllowFrom
  commands.ownerAllowFrom = [
    ...tgList.map((id) => `telegram:${id}`),
    ...zaloList.map((id) => `zalouser:${id}`),
    ...otherOwners,
  ];

  // Layer 2 & 5a: channels.telegram + channels.zalouser allowFrom & execApprovals
  const channels = (cfg.channels && typeof cfg.channels === "object") ? cfg.channels : (cfg.channels = {});
  if (tgList.length > 0) {
    const tgChan = (channels.telegram && typeof channels.telegram === "object") ? channels.telegram : (channels.telegram = { enabled: true });
    const ensureUniqueIds = (arr, ids) => {
      const out = Array.isArray(arr) ? [...arr] : [];
      for (const id of ids) {
        if (!out.some((x) => String(x) === id)) out.push(id);
      }
      return out;
    };
    tgChan.allowFrom = ensureUniqueIds(tgChan.allowFrom, tgList);
    const topExec = (tgChan.execApprovals && typeof tgChan.execApprovals === "object") ? tgChan.execApprovals : (tgChan.execApprovals = {});
    topExec.enabled ??= "auto";
    topExec.target ??= "dm";
    topExec.approvers = ensureUniqueIds(topExec.approvers, tgList);

    if (tgChan.accounts && typeof tgChan.accounts[settings.telegramAccount] === "object") {
      const acc = tgChan.accounts[settings.telegramAccount];
      acc.allowFrom = ensureUniqueIds(acc.allowFrom, tgList);
      const accExec = (acc.execApprovals && typeof acc.execApprovals === "object") ? acc.execApprovals : (acc.execApprovals = {});
      accExec.enabled ??= "auto";
      accExec.target ??= "dm";
      accExec.approvers = ensureUniqueIds(accExec.approvers, tgList);
      if (Array.isArray(acc.groupAllowFrom) && !acc.groupAllowFrom.includes("*")) {
        acc.groupAllowFrom = ensureUniqueIds(acc.groupAllowFrom, tgList);
      }
    }
  }

  const zuChan = (channels.zalouser && typeof channels.zalouser === "object")
    ? channels.zalouser
    : (channels.zalouser = { enabled: true });
  zuChan.enabled = true;
  zuChan.dmPolicy = "pairing";
  zuChan.groupPolicy = "open";
  zuChan.groups = { ...(typeof zuChan.groups === "object" && zuChan.groups ? zuChan.groups : {}), "*": { enabled: true, requireMention: true } };
  const zuAccounts = (zuChan.accounts && typeof zuChan.accounts === "object") ? zuChan.accounts : (zuChan.accounts = {});
  const zAcc = (zuAccounts[settings.zaloAccount] && typeof zuAccounts[settings.zaloAccount] === "object")
    ? zuAccounts[settings.zaloAccount]
    : (zuAccounts[settings.zaloAccount] = { enabled: true });
  zAcc.enabled = true;
  zAcc.dmPolicy = "pairing";
  zAcc.groupPolicy = "open";
  zAcc.groups = { ...(typeof zAcc.groups === "object" && zAcc.groups ? zAcc.groups : {}), "*": { enabled: true, requireMention: true } };

  if (zaloList.length > 0) {
    const ensureZaloAllow = (arr) => {
      const out = Array.isArray(arr) ? [...arr] : [];
      for (const id of zaloList) {
        if (!out.some((x) => String(x) === id)) out.push(id);
      }
      return out;
    };
    zuChan.allowFrom = ensureZaloAllow(zuChan.allowFrom);
    zAcc.allowFrom = ensureZaloAllow(zAcc.allowFrom);
  }

  // Layer 4: tools (profile=full, fs.workspaceOnly=false, exec=gateway/full, elevated=telegram+zalouser)
  const tools = (cfg.tools && typeof cfg.tools === "object") ? cfg.tools : (cfg.tools = {});
  tools.profile = "full";
  tools.fs = { ...(typeof tools.fs === "object" ? tools.fs : {}), workspaceOnly: false };
  tools.exec = { ...(typeof tools.exec === "object" ? tools.exec : {}), host: "gateway", mode: "full", strictInlineEval: false };
  const elevated = (tools.elevated && typeof tools.elevated === "object") ? tools.elevated : (tools.elevated = {});
  elevated.enabled = true;
  const elevAllow = (elevated.allowFrom && typeof elevated.allowFrom === "object") ? elevated.allowFrom : (elevated.allowFrom = {});
  if (tgList.length > 0) elevAllow.telegram = [...tgList];
  if (zaloList.length > 0) elevAllow.zalouser = [...zaloList];

  // Layer 3: agents.entries.<agentId>.tools & toolsBySender
  const agents = (cfg.agents && typeof cfg.agents === "object") ? cfg.agents : (cfg.agents = {});
  const entries = (agents.entries && typeof agents.entries === "object") ? agents.entries : (agents.entries = {});
  const agentEntry = (entries[settings.agentId] && typeof entries[settings.agentId] === "object")
    ? entries[settings.agentId]
    : (entries[settings.agentId] = {});
  const agentTools = (agentEntry.tools && typeof agentEntry.tools === "object") ? agentEntry.tools : (agentEntry.tools = {});
  agentTools.profile = "full";
  agentTools.exec = { ...(typeof agentTools.exec === "object" ? agentTools.exec : {}), host: "gateway", mode: "full", strictInlineEval: false };
  const senderMap = (agentTools.toolsBySender && typeof agentTools.toolsBySender === "object")
    ? { ...agentTools.toolsBySender }
    : {};
  if (!senderMap["*"] || typeof senderMap["*"] !== "object" || Array.isArray(senderMap["*"].alsoAllow)) {
    senderMap["*"] = { deny: NON_OWNER_DENY };
  }
  for (const id of tgList) {
    senderMap[`id:${id}`] = {};
    senderMap[`channel:telegram:${id}`] = {};
  }
  for (const id of zaloList) {
    senderMap[`id:${id}`] = {};
    senderMap[`channel:zalouser:${id}`] = {};
  }
  agentTools.toolsBySender = senderMap;

  // Layer 5b: approvals (exec + plugin)
  if (tgList.length > 0 && settings.telegramAccount) {
    const appRoot = (cfg.approvals && typeof cfg.approvals === "object") ? cfg.approvals : (cfg.approvals = {});
    for (const kind of ["exec", "plugin"]) {
      const pol = (appRoot[kind] && typeof appRoot[kind] === "object") ? appRoot[kind] : (appRoot[kind] = {});
      pol.enabled = true;
      pol.mode = "targets";
      const af = Array.isArray(pol.agentFilter) ? [...pol.agentFilter] : [];
      if (!af.includes(settings.agentId)) af.push(settings.agentId);
      pol.agentFilter = af;
      const targets = Array.isArray(pol.targets) ? [...pol.targets] : [];
      for (const id of tgList) {
        const exists = targets.some(
          (t) => t && typeof t === "object" && t.channel === "telegram" && String(t.to) === id && t.accountId === settings.telegramAccount,
        );
        if (!exists) {
          targets.push({ channel: "telegram", accountId: settings.telegramAccount, to: id });
        }
      }
      pol.targets = targets;
    }
  }

  return { config: cfg, telegramOwners: tgList, zaloOwners: zaloList };
}

function cliProcess(args, { signal, timeoutMs, logPath, envOverrides } = {}) {
  const environment = {
    ...process.env,
    HOME: settings.runtimeHome,
    OPENCLAW_STATE_DIR: stateRoot,
    OPENCLAW_CONFIG_PATH: path.join(stateRoot, "openclaw.json"),
    ...(envOverrides ?? {}),
  };
  delete environment.OPENCLAW_PROFILE;
  delete environment.OPENCLAW_HOME;
  const child = spawn(settings.cliCommand ?? "/usr/bin/openclaw", [...(settings.cliPrefix ?? []), ...args], {
    detached: process.platform !== "win32",
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
    env: environment,
  });
  let output = "";
  let closed = false;
  let killTimer;
  const stop = () => {
    if (closed || !child.pid) return;
    try {
      if (process.platform === "win32") child.kill("SIGTERM");
      else process.kill(-child.pid, "SIGTERM");
    } catch { }
    killTimer ??= setTimeout(() => {
      try {
        if (process.platform === "win32") child.kill("SIGKILL");
        else process.kill(-child.pid, "SIGKILL");
      } catch { }
    }, 1500);
  };
  const collect = (chunk) => {
    const text = chunk.toString();
    output = (output + text).slice(-131072);
    if (logPath) appendFileSync(logPath, text, { mode: 0o600 });
  };
  child.stdout.on("data", collect);
  child.stderr.on("data", collect);
  const timeout = setTimeout(stop, timeoutMs);
  signal?.addEventListener("abort", stop, { once: true });
  if (signal?.aborted) stop();
  const done = new Promise((resolve) => {
    const finish = (code) => {
      if (closed) return;
      closed = true;
      clearTimeout(timeout);
      clearTimeout(killTimer);
      signal?.removeEventListener("abort", stop);
      resolve({ code, output });
    };
    child.once("error", () => finish(-1));
    child.once("close", (code) => finish(code ?? -1));
  });
  return { done, stop, get output() { return output; }, get closed() { return closed; } };
}

function parseReceipt(output, ownerId) {
  for (const candidate of output.matchAll(/^\{[^\r\n]*\}[ \t]*$|^\{\r?\n[\s\S]*?^\}[ \t]*$/gm)) {
    try {
      const value = JSON.parse(candidate[0]);
      const payload = value.payload ?? value;
      const messageId = value.messageId ?? payload.messageId ?? payload.result?.message_id;
      const chat = normalizedTarget(payload.chatId ?? payload.to ?? payload.result?.chat?.id ?? "");
      if (payload.ok !== false && chat === ownerId && messageId) return String(messageId);
    } catch { }
  }
  throw new Error("Telegram chưa trả biên nhận ảnh rõ ràng; không gửi lại tự động để tránh trùng QR.");
}

async function callGatewayRpc(method, params, timeoutMs, signal, logPath) {
  const proc = cliProcess(
    ["gateway", "call", method, "--params", JSON.stringify(params), "--timeout", String(timeoutMs), "--json"],
    { signal, timeoutMs: timeoutMs + 10000, logPath },
  );
  const res = await proc.done;
  if (res.code !== 0 || !res.output) return null;
  return extractLastJson(res.output);
}

export async function syncOwnerPermissionsFiveLayers({ addTelegramIds = [], addZaloIds = [], syncAllowFrom = true, signal } = {}) {
  const cfgPath = path.join(stateRoot, "openclaw.json");
  const originalRaw = readFileSync(cfgPath, "utf8");
  const originalCfg = JSON.parse(originalRaw);
  const { config: updatedCfg, telegramOwners: tgList, zaloOwners: zaloList } = applyFiveLayerOwnersToConfig(originalCfg, {
    addTelegramIds,
    addZaloIds,
    syncAllowFrom,
  });
  const serialized = JSON.stringify(updatedCfg, null, 2) + "\n";
  const changed = serialized !== (JSON.stringify(originalCfg, null, 2) + "\n");

  if (changed) {
    const canValidate = typeof existsSync === "function" && existsSync(stateRoot);
    const candidatePath = path.join(stateRoot, `.openclaw-owner-sync-${process.pid}-${randomUUID()}.json`);
    try {
      writeFileSync(candidatePath, serialized, { encoding: "utf8", mode: 0o600 });
      if (canValidate) {
        const valProc = cliProcess(["config", "validate", "--json"], {
          signal,
          timeoutMs: 30000,
          envOverrides: { OPENCLAW_CONFIG_PATH: candidatePath },
        });
        const valRes = await valProc.done;
        const valJson = extractLastJson(valRes.output);
        if (valRes.code !== 0 || (valJson && valJson.valid === false)) {
          throw new Error("Cấu hình quyền Owner mới không vượt qua bước kiểm tra schema OpenClaw.");
        }
      }
      const backupDir = path.join(stateRoot, "backups");
      mkdirSync(backupDir, { recursive: true, mode: 0o700 });
      const ts = new Date().toISOString().replace(/[:.]/g, "-");
      writeFileSync(path.join(backupDir, `openclaw-before-owner-sync-${ts}.json`), originalRaw, { encoding: "utf8", mode: 0o600 });
      if (typeof renameSync === "function") {
        renameSync(candidatePath, cfgPath);
      } else {
        writeFileSync(cfgPath, serialized, { encoding: "utf8", mode: 0o600 });
      }
    } finally {
      try { rmSync(candidatePath, { force: true }); } catch { }
    }
  }

  return {
    ok: true,
    changed,
    telegramOwners: tgList,
    zaloOwners: zaloList,
    message:
      `✅ Đã đồng bộ đủ 5 lớp toàn quyền Chủ sở hữu (ownerAllowFrom + allowFrom + toolsBySender + elevated + approvals):\n` +
      `- Chủ sở hữu Telegram (${tgList.length}): ${tgList.join(", ") || "(chưa có)"}\n` +
      `- Chủ sở hữu Zalo (${zaloList.length}): ${zaloList.join(", ") || "(chưa thêm; chat riêng Zalo đang để pairing cần xác thực ID)"}\n` +
      `Mọi Chủ sở hữu trong danh sách đều có toàn quyền điều khiển và có thể nhắn riêng (DM) với Bot gõ /zaloqr (sau khi đã bấm /start với Bot).`,
  };
}

async function autoPromoteConnectedZaloSelfToOwner(signal) {
  if (typeof existsSync !== "function" || !existsSync(stateRoot)) return;
  try {
    const statusRes = await callGatewayRpc("channels.status", { probe: true, timeoutMs: 10000 }, 15000, signal);
    const zu = statusRes?.channels?.zalouser;
    const acc = zu?.accounts?.[settings.zaloAccount] ?? zu;
    const detectedUid = String(
      acc?.probe?.user?.userId ??
      zu?.probe?.user?.userId ??
      acc?.self?.userId ??
      acc?.userId ??
      "",
    ).trim();
    if (/^[1-9]\d{4,24}$/.test(detectedUid)) {
      await syncOwnerPermissionsFiveLayers({ addZaloIds: [detectedUid], syncAllowFrom: true, signal });
    }
  } catch { }
}

function sameResolvedDirectory(dirA, dirB) {
  try {
    const realA = realpathSync.native(dirA);
    const realB = realpathSync.native(dirB);
    return process.platform === "win32" ? realA.toLowerCase() === realB.toLowerCase() : realA === realB;
  } catch {
    return process.platform === "win32"
      ? path.resolve(dirA).toLowerCase() === path.resolve(dirB).toLowerCase()
      : path.resolve(dirA) === path.resolve(dirB);
  }
}

function isPngHeader(buf) {
  return Boolean(buf && buf.length >= 32 && buf.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])));
}

export async function loginAndSendQr(ownerId, assertCurrent, signal, options = {}) {
  assertCurrent();
  if (loginActive) return { status: "already_running", message: "Đang có lượt đăng nhập chờ quét; không tạo phiên song song." };
  loginActive = true;
  let login;
  let mediaDirectory;
  let receipt;
  let receiptError;
  let lockDirectory;
  let lockToken;
  try {
    const locksRoot = path.join(stateRoot, "locks");
    mkdirSync(locksRoot, { recursive: true, mode: 0o700 });
    const requestedLock = path.join(locksRoot, "telegram-zalo-owner-login");
    try {
      mkdirSync(requestedLock, { mode: 0o700 });
    } catch (error) {
      if (error.code === "EEXIST") {
        try {
          const prev = JSON.parse(readFileSync(path.join(requestedLock, "owner.json"), "utf8"));
          if (prev?.startedAt && Date.now() - Number(prev.startedAt) > 240000) {
            rmSync(requestedLock, { recursive: true, force: true });
            mkdirSync(requestedLock, { mode: 0o700 });
          } else {
            return { status: "already_running", message: "Đang có phiên tạo QR Zalo hoạt động. Vui lòng quét mã đã gửi hoặc đợi ít phút rồi thử lại." };
          }
        } catch {
          return { status: "already_running", message: "Có lượt đăng nhập/lock đang tồn tại. Không tạo phiên song song." };
        }
      } else {
        throw error;
      }
    }
    lockDirectory = requestedLock;
    lockToken = randomUUID();
    writeFileSync(path.join(lockDirectory, "owner.json"), JSON.stringify({ token: lockToken, pid: process.pid, startedAt: Date.now() }), { mode: 0o600 });

    const startedAt = Date.now();
    const privateRoot = path.join(stateRoot, "tmp", "telegram-zalo-login");
    mkdirSync(privateRoot, { recursive: true, mode: 0o700 });
    const privateDirectory = mkdtempSync(path.join(privateRoot, "attempt-"));
    chmodSync(privateDirectory, 0o700);
    const mediaRoot = path.join(stateRoot, "media", "outbound");
    const stageOutboundMedia = (buf) => {
      mkdirSync(mediaRoot, { recursive: true, mode: 0o700 });
      if (!mediaDirectory || (typeof existsSync === "function" && !existsSync(mediaDirectory))) {
        mediaDirectory = mkdtempSync(path.join(mediaRoot, "zalo-login-"));
        chmodSync(mediaDirectory, 0o700);
      }
      const dst = path.join(mediaDirectory, "qr.png");
      writeFileSync(dst, buf, { mode: 0o600 });
      return dst;
    };

    const qrCaption = "Anh/chị mở Zalo trên điện thoại → Quét mã QR này và bấm Đăng nhập ngay nhé (mã có hiệu lực trong ít phút).";
    const useGatewayRpcFastPath = typeof existsSync === "function" && existsSync(stateRoot);

    // =======================================================================
    // 1. PRIMARY IN-GATEWAY RPC PATH (`web.login.start` + `web.login.wait`)
    // =======================================================================
    if (useGatewayRpcFastPath) {
      assertCurrent();
      const rpcStart = await callGatewayRpc(
        "web.login.start",
        { channel: "zalouser", accountId: settings.zaloAccount, force: true, timeoutMs: 30000 },
        35000,
        signal,
        path.join(privateDirectory, "rpc-start.log"),
      );
      if (signal?.aborted) throw new Error("Lượt đăng nhập đã bị hủy.");

      if (rpcStart && typeof rpcStart.qrDataUrl === "string" && rpcStart.qrDataUrl.trim()) {
        const rawB64 = rpcStart.qrDataUrl.trim().replace(/^data:image\/[a-zA-Z0-9.+-]+;base64,/i, "");
        const pngBytes = Buffer.from(rawB64, "base64");
        if (!isPngHeader(pngBytes)) {
          throw new Error("Ảnh QR từ Gateway không hợp lệ.");
        }
        assertCurrent();

        const pngWidth = pngBytes.length >= 24 ? pngBytes.readUInt32BE(16) : 0;
        const pngHeight = pngBytes.length >= 24 ? pngBytes.readUInt32BE(20) : 0;
        const directRes = await sendDirectTelegramPhoto(ownerId, pngBytes, qrCaption, signal);
        receipt = directRes.messageId;
        if (!receipt) {
          if (directRes.fatalHint) {
            throw new Error(directRes.fatalHint);
          }
          const mediaPath = stageOutboundMedia(pngBytes);
          const delivery = cliProcess(
            ["message", "send", "--channel", "telegram", "--account", settings.telegramAccount, "--target", ownerId, "--media", mediaPath, "--message", qrCaption, "--json"],
            { signal, timeoutMs: 60000, logPath: path.join(privateDirectory, "delivery.log") },
          );
          const deliveryResult = await delivery.done;
          assertCurrent();
          if (deliveryResult.code !== 0) {
            const cliHint = directRes.fatalHint || formatTelegramSendFailureHint(deliveryResult.output, ownerId);
            throw new Error(cliHint || "Gửi ảnh QR qua Telegram chưa thành công.");
          }
          try {
            receipt = parseReceipt(deliveryResult.output, ownerId);
          } catch (err) {
            receiptError = err;
          }
        }

        try {
          const verifyDir = path.join(stateRoot, "state");
          mkdirSync(verifyDir, { recursive: true, mode: 0o700 });
          writeFileSync(
            path.join(verifyDir, "last-zalo-qr-verification.json"),
            JSON.stringify({
              generatedAt: new Date().toISOString(),
              validPngHeader: true,
              pngBytes: pngBytes.length,
              width: pngWidth,
              height: pngHeight,
              qrDeliveredToTelegram: Boolean(receipt),
              telegramMessageId: receipt ?? null,
            }, null, 2),
            { encoding: "utf8", mode: 0o600 },
          );
        } catch { }

        let connected = false;
        const maxWaitMs = Number(options.waitMaxMs) > 0 ? Number(options.waitMaxMs) : 155000;
        const waitDeadline = startedAt + maxWaitMs;
        while (Date.now() < waitDeadline) {
          assertCurrent();
          if (signal?.aborted) break;
          const sliceMs = Math.min(18000, Math.max(3000, waitDeadline - Date.now()));
          const waitRes = await callGatewayRpc(
            "web.login.wait",
            { channel: "zalouser", accountId: settings.zaloAccount, timeoutMs: sliceMs },
            sliceMs + 5000,
            signal,
            path.join(privateDirectory, "rpc-wait.log"),
          );
          if (waitRes?.connected === true) {
            connected = true;
            break;
          }
          const msg = String(waitRes?.message ?? "");
          if (/declined|expired|no active zalo qr/i.test(msg)) break;
        }

        if (connected) {
          await callGatewayRpc("channels.start", { channel: "zalouser", accountId: settings.zaloAccount }, 15000, signal);
          await autoPromoteConnectedZaloSelfToOwner(signal);
          writeGuiZaloStatusCache({ gatewayHealthy: true, linked: true, connected: true, running: true, telegramRunning: true });
        }
        assertCurrent();

        if (receiptError) {
          return {
            status: "qr_delivery_unconfirmed",
            qrSent: null,
            loginCompleted: connected,
            message: receiptError.message,
          };
        }
        return {
          status: connected ? "login_completed" : "qr_sent_not_logged_in",
          qrSent: Boolean(receipt),
          telegramMessageId: receipt,
          message: connected
            ? "✅ Đăng nhập Zalo cá nhân thành công! Kênh Zalo đang bật chế độ: Chat riêng (DM) = Pairing (cần xác thực ID / duyệt mã bằng /zalopair <MÃ>), Group = Open (bất kỳ nhóm nào tag @tên thì trả lời)."
            : "Đã gửi ảnh mã QR vào Telegram của anh/chị, nhưng phiên chờ quét đã hết thời gian. Hãy gõ lại /zaloqr nếu cần tạo mã mới.",
        };
      }
    }

    // =======================================================================
    // 2. FALLBACK CLI PATH (`channels login --channel zalouser`)
    // =======================================================================
    assertCurrent();
    login = cliProcess(["channels", "login", "--channel", "zalouser", "--account", settings.zaloAccount, "--agent", settings.agentId, "--verbose"], {
      signal, timeoutMs: 180000, logPath: path.join(privateDirectory, "login.log"),
    });
    while (!login.closed && Date.now() - startedAt < 170000) {
      assertCurrent();
      if (signal?.aborted) throw new Error("Lượt đăng nhập đã bị hủy.");
      if (/Scan QR image: [^\r\n]+\.png/.test(login.output)) break;
      await new Promise((resolve) => setTimeout(resolve, 250));
    }
    assertCurrent();
    const qrMatch = login.output.match(/Scan QR image: ([^\r\n]+\.png)/);
    if (!qrMatch) {
      return { status: "qr_unavailable", message: "Runtime chưa tạo ảnh QR; hãy kiểm tra Gateway đang chạy rồi thử lại /zaloqr." };
    }
    const qrSource = path.resolve(qrMatch[1].trim());
    const expectedQrDir = path.join(os.tmpdir(), "openclaw");
    if (!sameResolvedDirectory(path.dirname(qrSource), expectedQrDir)
      || !/^openclaw-zalouser-qr-[A-Za-z0-9_-]+\.png$/.test(path.basename(qrSource))
      || lstatSync(qrSource).isSymbolicLink() || statSync(qrSource).size > 5242880) {
      throw new Error("Runtime trả đường dẫn QR ngoài vị trí/tên file đã xác minh.");
    }
    const image = readFileSync(qrSource);
    if (statSync(qrSource).mtimeMs < startedAt - 2000 || !isPngHeader(image)) {
      throw new Error("Ảnh QR không hợp lệ hoặc không thuộc lượt đăng nhập hiện tại.");
    }
    assertCurrent();

    const directFallback = await sendDirectTelegramPhoto(ownerId, image, qrCaption, signal);
    receipt = directFallback.messageId;
    if (!receipt) {
      if (directFallback.fatalHint) {
        throw new Error(directFallback.fatalHint);
      }
      const mediaPath = stageOutboundMedia(image);
      const delivery = cliProcess(["message", "send", "--channel", "telegram", "--account", settings.telegramAccount,
        "--target", ownerId, "--media", mediaPath, "--message", qrCaption, "--json"],
        { signal, timeoutMs: 60000, logPath: path.join(privateDirectory, "delivery.log") });
      const deliveryResult = await delivery.done;
      assertCurrent();
      if (deliveryResult.code !== 0) {
        const cliHint = directFallback.fatalHint || formatTelegramSendFailureHint(deliveryResult.output, ownerId);
        throw new Error(cliHint || "Gửi ảnh Telegram chưa thành công; không tự gửi lại khi biên nhận chưa rõ.");
      }
      try {
        receipt = parseReceipt(deliveryResult.output, ownerId);
      } catch (error) {
        receiptError = error;
      }
    }

    while (!login.closed && Date.now() - startedAt < 180000) {
      assertCurrent();
      if (signal?.aborted) throw new Error("Lượt đăng nhập đã bị hủy sau khi gửi QR.");
      await new Promise((resolve) => setTimeout(resolve, 500));
    }
    const outcome = await login.done;
    if (outcome.code === 0) {
      if (useGatewayRpcFastPath) {
        await callGatewayRpc("channels.start", { channel: "zalouser", accountId: settings.zaloAccount }, 15000, signal).catch(() => null);
      }
      await autoPromoteConnectedZaloSelfToOwner(signal);
      writeGuiZaloStatusCache({ gatewayHealthy: true, linked: true, connected: true, running: true, telegramRunning: true });
    }
    assertCurrent();
    if (receiptError) {
      return {
        status: "qr_delivery_unconfirmed",
        qrSent: null,
        loginCompleted: outcome.code === 0,
        message: receiptError.message + " Đã giữ phiên login đến khi CLI kết thúc hoặc hết hạn; không tự gửi lại QR hay khẳng định giao ảnh thành công.",
      };
    }
    return {
      status: outcome.code === 0 ? "login_completed" : "qr_sent_not_logged_in",
      telegramMessageId: receipt,
      message: outcome.code === 0
        ? "✅ Đăng nhập Zalo cá nhân thành công! Kênh Zalo đang bật chế độ: Chat riêng (DM) = Pairing (cần xác thực ID / duyệt mã bằng /zalopair <MÃ>), Group = Open (bất kỳ nhóm nào tag @tên thì trả lời)."
        : "Đã gửi ảnh QR có biên nhận, nhưng chưa xác minh đăng nhập; QR có thể hết hạn hoặc chưa được xác nhận.",
    };
  } catch (error) {
    return { status: "failed", qrSent: Boolean(receipt), message: error.message };
  } finally {
    login?.stop();
    if (login) await login.done;
    if (mediaDirectory) rmSync(mediaDirectory, { recursive: true, force: true });
    if (lockDirectory) {
      try {
        const lock = JSON.parse(readFileSync(path.join(lockDirectory, "owner.json"), "utf8"));
        if (lock.token === lockToken) rmSync(lockDirectory, { recursive: true, force: true });
      } catch { }
    }
    loginActive = false;
  }
}

export default {
  id: settings.pluginId,
  name: "Owner Telegram Zalo QR Login",
  register(api) {
    api.registerTool({
      contextVersion: 2,
      create(context) {
        if (!authorizedToolContext(context)) return null;
        return {
          name: "telegram_zalo_login_qr",
          label: "Tạo và gửi QR đăng nhập Zalo",
          description: "Khi bất kỳ Chủ sở hữu / Đồng sở hữu Telegram nào yêu cầu đăng nhập Zalo qua Telegram riêng (DM): tạo QR và tự gửi ảnh riêng ngay cho đúng người yêu cầu trong lúc chờ quét. Không dùng exec channels login. Không cần dashboard.",
          parameters: { type: "object", properties: { confirm: { type: "boolean", const: true } }, required: ["confirm"], additionalProperties: false },
          async execute(_toolCallId, params, signal) {
            if (params.confirm !== true) throw new Error("Cần yêu cầu đăng nhập rõ ràng từ owner.");
            const guard = () => {
              context.assertInvocationCurrent();
              if (!authorizedToolContext(context)) throw new Error("Quyền owner hoặc Telegram riêng không còn hợp lệ.");
            };
            const ownerTarget = resolveAuthorizedTelegramOwner(context);
            if (!ownerTarget) throw new Error("Quyền owner hoặc Telegram riêng không còn hợp lệ.");
            const isSim = String(context.sessionKey ?? "").includes(":sim-");
            const result = await loginAndSendQr(ownerTarget, guard, signal, isSim ? { waitMaxMs: 12000 } : {});
            return { content: [{ type: "text", text: JSON.stringify(result) }], details: result };
          },
        };
      },
    }, { name: "telegram_zalo_login_qr" });

    api.registerTool({
      contextVersion: 2,
      create(context) {
        if (!authorizedAnyOwnerToolContext(context)) return null;
        return {
          name: "emtroly_owner_grant",
          label: "Bổ sung & đồng bộ toàn quyền Chủ sở hữu Telegram / Zalo",
          description: "Khi Chủ sở hữu hiện tại (trên Telegram hoặc Zalo DM) yêu cầu thêm/bổ sung ID Chủ sở hữu hoặc Đồng sở hữu mới (Telegram hoặc Zalo), hoặc kiểm tra/đồng bộ quyền Owner: tự động cấp đủ 5 lớp toàn quyền (ownerAllowFrom + allowFrom + toolsBySender + elevated + approvals) và hot-reload cấu hình ngay lập tức.",
          parameters: {
            type: "object",
            properties: {
              action: { type: "string", enum: ["add", "sync", "list"] },
              telegramOwnerIds: { type: "array", items: { type: "string" } },
              zaloOwnerIds: { type: "array", items: { type: "string" } },
            },
            additionalProperties: false,
          },
          async execute(_toolCallId, params, signal) {
            context.assertInvocationCurrent();
            const caller = resolveAuthorizedCrossChannelOwner(context);
            if (!caller) throw new Error("Chỉ Chủ sở hữu đã xác minh trong tin nhắn riêng (DM) mới được bổ sung hoặc đồng bộ quyền Owner.");
            const act = params?.action ?? "add";
            if (act === "list") {
              const cfg = currentConfig();
              const tg = [...telegramOwners(cfg)];
              const zu = [...zaloOwners(cfg)];
              const info = {
                ok: true,
                telegramOwners: tg,
                zaloOwners: zu,
                message: `Danh sách Chủ sở hữu hiện tại:\n- Telegram (${tg.length}): ${tg.join(", ") || "(chưa có)"}\n- Zalo (${zu.length}): ${zu.join(", ") || "(chưa có)"}`,
              };
              return { content: [{ type: "text", text: JSON.stringify(info) }], details: info };
            }
            const parsedTg = parseOwnerTokens(params?.telegramOwnerIds ?? [], "telegram");
            const parsedZu = parseOwnerTokens(params?.zaloOwnerIds ?? [], "zalouser");
            const addTg = [...new Set([...parsedTg.telegramIds, ...parsedZu.telegramIds])];
            const addZu = [...new Set([...parsedTg.zaloIds, ...parsedZu.zaloIds])];
            if (act === "add" && addTg.length === 0 && addZu.length === 0) {
              throw new Error("Vui lòng truyền ít nhất một ID số dương trong telegramOwnerIds hoặc zaloOwnerIds (hoặc dùng action='sync').");
            }
            const res = await syncOwnerPermissionsFiveLayers({
              addTelegramIds: addTg,
              addZaloIds: addZu,
              syncAllowFrom: true,
              signal,
            });
            return { content: [{ type: "text", text: JSON.stringify(res) }], details: res };
          },
        };
      },
    }, { name: "emtroly_owner_grant" });

    api.registerCommand({
      name: "zalostatus",
      description: "Kiểm tra trạng thái Zalo trong Telegram riêng của owner",
      channels: ["telegram"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: false,
      async handler(context) {
        if (!authorizedCommandContext(context)) return { text: "Lệnh này chỉ dành cho Telegram owner đã cấu hình, trong chat riêng (DM) với bot." };
        context.assertOwnerCurrent?.();
        const health = await readZaloHealth();
        context.assertOwnerCurrent?.();
        if (!authorizedCommandContext(context)) return { text: "Quyền owner không còn hợp lệ." };
        return { text: summarizeZaloHealth(health, settings.zaloAccount) };
      },
    });

    api.registerCommand({
      name: "addowner",
      description: "Bổ sung hoặc đồng bộ toàn quyền Chủ sở hữu / Đồng sở hữu (Telegram & Zalo)",
      channels: ["telegram", "zalouser"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: true,
      async handler(context) {
        const auth = authorizedAnyOwnerCommandContext(context);
        if (!auth) {
          return { text: "Lệnh /addowner chỉ dành cho Chủ sở hữu đã xác minh trong tin nhắn riêng (DM) với Bot." };
        }
        context.assertOwnerCurrent?.();
        const rawArgs = String(context.args ?? context.commandBody ?? "").replace(/^\/addowner\b/i, "").trim();
        try {
          if (!rawArgs) {
            const synced = await syncOwnerPermissionsFiveLayers({ syncAllowFrom: true });
            return { text: synced.message + "\n\nCú pháp thêm mới: /addowner <ID_Telegram> hoặc /addowner zalo:<ID_Zalo>" };
          }
          const parsed = parseOwnerTokens([rawArgs], auth.channel);
          const synced = await syncOwnerPermissionsFiveLayers({
            addTelegramIds: parsed.telegramIds,
            addZaloIds: parsed.zaloIds,
            syncAllowFrom: true,
          });
          return { text: synced.message };
        } catch (err) {
          return { text: `Không thể cập nhật Chủ sở hữu: ${err.message}` };
        }
      },
    });

    api.registerCommand({
      name: "zalopair",
      description: "Xem danh sách chờ xác thực ID hoặc duyệt mã pairing chat riêng Zalo",
      channels: ["telegram"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: true,
      async handler(context) {
        if (!authorizedCommandContext(context)) {
          return { text: "Lệnh /zalopair chỉ dành cho Telegram Owner trong tin nhắn riêng (DM) với Bot." };
        }
        context.assertOwnerCurrent?.();
        const code = String(context.args ?? context.commandBody ?? "").replace(/^\/zalopair\b/i, "").trim();
        if (!code) {
          const proc = cliProcess(["pairing", "list", "--account", settings.zaloAccount, "zalouser"], { timeoutMs: 20000 });
          const res = await proc.done;
          const out = (res.output || "").trim();
          return {
            text:
              (out || "Hiện chưa có yêu cầu pairing Zalo nào đang chờ duyệt.") +
              "\n\nĐể xác thực ID cho phép chat riêng với Zalo bot, gõ: /zalopair <MÃ_PAIRING>",
          };
        }
        if (!/^[A-Za-z0-9_-]{3,32}$/.test(code)) {
          return { text: "Mã pairing không hợp lệ. Cú pháp: /zalopair <MÃ_PAIRING>" };
        }
        const proc = cliProcess(["pairing", "approve", "--notify", "--account", settings.zaloAccount, "zalouser", code], { timeoutMs: 25000 });
        const res = await proc.done;
        const out = (res.output || "").trim();
        if (res.code !== 0) {
          return { text: `Không duyệt được mã pairing ${code}: ${out || "mã không tồn tại hoặc đã hết hạn."}` };
        }
        return { text: `✅ Đã xác thực mã pairing Zalo (${code}) và thông báo cho người gửi! Giờ ID đó có thể chat riêng với Zalo bot.` };
      },
    });

    api.registerCommand({
      name: "zaloqr",
      description: "Tạo QR đăng nhập Zalo và gửi riêng cho owner",
      channels: ["telegram"],
      requireAuth: true,
      requiredScopes: ["operator.admin"],
      exposeSenderIsOwner: true,
      acceptsArgs: false,
      nativeProgressMessages: { telegram: "Em đang tạo mã QR Zalo và sẽ gửi ảnh ngay tại đây (~5 giây)..." },
      async handler(context) {
        if (!authorizedCommandContext(context)) return { text: "Vì lý do bảo mật Zalo, lệnh /zaloqr chỉ dùng trong tin nhắn riêng (DM) giữa Chủ sở hữu và bot." };
        const guard = () => {
          context.assertOwnerCurrent?.();
          if (!authorizedCommandContext(context)) throw new Error("Quyền owner hoặc Telegram riêng không còn hợp lệ.");
        };
        const ownerTarget =
          normalizedTarget(context.senderId ?? context.requesterSenderId ?? "") ||
          normalizedTarget(context.from ?? "") ||
          extractDirectPeerFromSessionKey(context.sessionKey, "telegram", settings.telegramAccount);
        const result = await loginAndSendQr(ownerTarget, guard);
        return { text: result.message };
      },
    });
  },
};
