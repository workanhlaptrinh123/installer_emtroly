import { spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, open, readFile, readdir, realpath, rename, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { setTimeout as wait } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { MAX_BRIEF, MAX_SCRIPT, plain, splitGenerationRequest, startsWithScript } from "./generation-request.mjs";

const MIB = 1024 ** 2;
const FILE_LIMIT = 49 * MIB;
const ATTACH_TTL = 30 * 60 * 1000;
const DELIVERY_TTL = 2 * 60 * 60 * 1000;
const APPROVAL_TTL = 2 * 60 * 60 * 1000;
const ID = /^[0-9a-f]{32}$/;
const PENDING = /^([0-9a-f]{64})\.([0-9a-f]{32})(\.storyboard)?\.pending$/;
const tgId = v => /^(?:telegram:)?(?:user:|direct:)?([1-9]\d*)$/.exec(String(v ?? "").trim())?.[1];
const CREATE = /^(?:(?:toi muon|anh muon|minh muon|toi can|anh can|hay|em oi|bot oi|em|lam on|cho anh|cho toi|cho minh|giup anh|giup toi)[,\s]+)*(?:tao|lam|dung|cho anh|cho toi|cho minh|giup anh|giup toi)\s+(?:(?:cho anh|cho toi|cho minh|giup anh|giup toi|lai|mot|cai|doan)[,\s]+)*(?:video|clip)\b/;
const KEEP_ORIGINAL = /\b(?:giu (?:nguyen )?(?:giong|tieng)(?: noi)? goc|giu (?:nguyen )?nguoi (?:that|dan) trong clip)\b/;
const NO_PRESENTER = /\b(?:chi (?:can|dung) chu|chi (?:anh|hinh) minh hoa|khong (?:can |co |dung |them )?(?:nguoi dan|nguoi ao|avatar|mc)|khong co nguoi)\b/;
const OTHER_VIDEO_APPS = /\b(?:video\s+ngan(?:\s+ai)?|xuong video(?: ai)?|video[\s-]*factory|video\s+do\s+hoa(?:\s+studio)?|open\s*montage(?:inc)?|tao-video-reel)\b/;
const EXPLICIT_MC_INTENT = /\b(?:video\s+nguoi\s+dan(?:\s+ai)?|nguoi\s+dan\s+ai|mc[\s-]*video|video\s+mc|nguoi\s+dan|mc\s+ao|mc\s+ai|nguoi\s+ao|avatar|khau\s+hinh|video\s+tho|clip\s+tho|giu\s+(?:nguyen\s+)?giong\s+goc)\b/;
const BRIEF_QUESTION = /^(?:(?:em oi|bot oi|em)[,\s]+)*(?:vi sao|tai sao|lam sao|co phai|co can|co the)\b/;
const BRIEF_EDIT = /\b(?:video|clip) (?:nay|do|kia|vua (?:tao|dung|gui))\b/;
const STATUS = /^(?:(?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc) (?:xong chua|den dau roi|the nao roi)|(?:xem |kiem tra )?tien do (?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc))[?.!\s]*$/;
const RESEND = /^(?:gui|gui lai|cho anh xin lai) (?:anh |toi )?(?:video\s+nguoi\s+dan(?:\s+ai)?|video\s+mc|mc[\s-]*video|mp4\s+mc)(?: vua tao| vua dung| vua xong)?[?.!\s]*$/;
const CLEAR = /^(?:bo|xoa) (?:tep dinh kem|tep da gui|anh va video da gui)(?:\s+(?:video\s+nguoi\s+dan|mc(?:\s+video)?))?[?.!\s]*$/;
const DRAFT = /^(?:(?:hay|em oi|em|giup anh)[,\s]+)*(?:viet|tao|lap|soan|len) (?:cho anh |giup anh |mot )?(?:kich ban(?: dung)?|ke hoach dung)\s+(?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc|nguoi\s+dan)\b/;
const USE_DRAFT = /^(?:(?:hay|em oi|em)[,\s]+)*(?:dung|tao|lam) (?:video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc) (?:theo|tu|dung) (?:ban )?kich ban (?:nay|vua viet|vua gui|do)[?.!\s]*$/;
const APPROVE_DRAFT = /^(?:(?:anh|toi|minh|uh|uk|u|da|vang)[,\s]+)*(?:duyet|ok|oke|okay|dong y|chot|lam di|dung di|lam luon|dung luon|bat dau(?: lam| dung)?|trien khai|tien hanh)(?:\s+(?:kich ban|video(?:\s+nguoi\s+dan(?:\s+ai)?)?|mc(?:\s*video)?|ngay|luon|di|em|nhe|nha))*[!.?\s]*$/;
const EDIT_DRAFT = /\b(?:sua|doi|thay|rut gon|ngan hon|dai hon|them|bo|chinh|cau\s*[1-9]|buoc\s*[1-9])\b/;
const help =
  "🎙️ Video Người Dẫn AI (Người dẫn khẩu hình · 1080×1920 Full HD · Giọng Quang Huy)\n" +
  "• Nhắn nhanh: /mcvideo 20s chia sẻ 3 mẹo làm việc hiệu quả với AI\n" +
  "• Hoặc nhắn tự nhiên: Dùng Video Người Dẫn AI tạo video 20 giây chia sẻ 3 mẹo tự học\n" +
  "• Quy trình chuẩn: Em sẽ gửi kịch bản để anh duyệt 1 lần trước → anh nhắn “Duyệt” là em dựng MP4 ngay.\n" +
  "• Có thể gửi ảnh chú thích “Ảnh người dẫn”, hoặc clip chú thích “Video thô” rồi nhắn “Dựng clip này, giữ giọng gốc”.\n" +
  "• Hỏi “Tiến độ Video Người Dẫn AI” hoặc “Gửi lại Video Người Dẫn AI” bất kỳ lúc nào.";

function explicitMcVideoRequest(content, hasStagedMedia = false) {
  const {brief} = splitGenerationRequest(content);
  const request = plain(brief);
  if (OTHER_VIDEO_APPS.test(request) || NO_PRESENTER.test(request)) return false;
  if (BRIEF_QUESTION.test(request) || request.endsWith("?") || BRIEF_EDIT.test(request) ||
      /\b(?:khong (?:muon|can) (?:tao|lam|dung)|dung (?:tao|lam|dung) (?:video|clip))\b/.test(request)) return false;
  if (hasStagedMedia && KEEP_ORIGINAL.test(request)) return true;
  if (!EXPLICIT_MC_INTENT.test(request)) return false;
  if (startsWithScript(content)) return true;
  const prefix = CREATE.exec(request);
  if (prefix) {
    const details = request.slice(prefix[0].length).trim();
    return /[a-z0-9]/.test(details);
  }
  return request.length >= 16;
}

function owner(ctx, config, accountId) {
  if ((ctx.channelId ?? ctx.channel) !== "telegram" || (ctx.accountId && ctx.accountId !== accountId)) return;
  const sender = tgId(ctx.senderId ?? ctx.from);
  if (!sender || !(config.commands?.ownerAllowFrom ?? []).some(entry => tgId(entry) === sender)) return;
  const { from, to, conversationId, sessionKey } = ctx;
  const routes = [from, to, conversationId].filter(Boolean).map(String);
  if (routes.some(route => /^(?:-)|:group:|:channel:|:-[0-9]/i.test(route)) || /:telegram:(?:group|channel):/.test(sessionKey ?? "")) return;
  const directSession = /:telegram:direct:([1-9]\d*)(?:$|:)/.exec(sessionKey ?? "")?.[1];
  if (routes.some(route => tgId(route) === sender) || directSession === sender) return sender;
}

function editorRequest(port, route, init = {}) {
  const {timeout = 8000, ...options} = init;
  return fetch(`http://127.0.0.1:${port}${route}`, {redirect: "error", ...options, signal: AbortSignal.timeout(timeout)});
}

async function jsonRequest(port, route, init) {
  const r = await editorRequest(port, route, init);
  const data = await r.json();
  if (!r.ok) throw Object.assign(new Error(typeof data.error === "string" ? data.error.slice(0, 280) : "Trình dựng MC Video không xử lý được yêu cầu."), {status: r.status});
  return data;
}

function post(port, route, body, format = "application/json") {
  return jsonRequest(port, route, {
    method: "POST", headers: {"Content-Type": format, "X-PBAI-Editor": "1"},
    body: format === "application/json" ? JSON.stringify(body) : body, timeout: format === "application/json" ? 12000 : 120000,
  });
}

function editorStarter(dir, port, logger) {
  let pending;
  async function probe() {
    let res;
    try {
      res = await editorRequest(port, "/api/health", {timeout: 700});
    } catch {
      return false;
    }
    const data = await res.json().catch(() => null);
    if (!res.ok || data?.service !== "phongbanai-raw-editor" || data?.generation !== true) {
      throw new Error(`Cổng ${port} đang dùng bởi phiên bản khác.`);
    }
    return true;
  }
  return async () => {
    if (await probe()) return;
    if (!pending) {
      pending = (async () => {
        const python = path.join(dir, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
        const entry = path.join(dir, "server.py");
        await Promise.all([access(python), access(entry)]).catch(() => {
          throw new Error("Chưa tìm thấy bản cài MC Video trong Kho ứng dụng.");
        });
        const proc = spawn(python, [entry, "serve", "--port", String(port)], {cwd: dir, stdio: "ignore", windowsHide: true, detached: true});
        proc.once("error", () => logger.warn("MC Video: could not start the local video service"));
        proc.unref();
        for (let n = 0; n < 25; n++) {
          await wait(200);
          if (await probe()) return;
          if (proc.exitCode !== null) break;
        }
        throw new Error("Không khởi động được trình dựng MC Video cục bộ.");
      })().finally(() => { pending = undefined; });
    }
    await pending;
  };
}

async function readAttachment(root, file, limit) {
  const [base, target] = await Promise.all([realpath(root), realpath(file)]).catch(() => []);
  if (!base || !target) throw new Error("Tệp đính kèm đã hết hạn. Anh gửi lại tệp qua Telegram nhé.");
  const relative = path.relative(base, target);
  if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) throw new Error("Tệp không đến từ kho đính kèm Telegram.");
  const handle = await open(target, "r");
  try {
    const meta = await handle.stat();
    if (!meta.isFile() || !meta.size || meta.size > limit) throw new Error(`Tệp phải nhỏ hơn ${limit/MIB} MB.`);
    const buffer = Buffer.alloc(meta.size);
    const read = await handle.read(buffer, 0, buffer.length, 0);
    if (read.bytesRead !== buffer.length) throw new Error("Tệp đã thay đổi. Anh gửi lại tệp qua Telegram nhé.");
    return buffer;
  } finally {
    await handle.close();
  }
}

async function latest(location) {
  const data = await readFile(location, "utf8").catch(e => { if (e.code !== "ENOENT") throw e; return ""; });
  return ID.test(data) ? data : null;
}

async function remember(location, job) {
  await mkdir(path.dirname(location), {recursive: true});
  const temp = `${location}.${randomUUID()}.tmp`;
  const file = await open(temp, "wx");
  try {
    try { await file.writeFile(job); } finally { await file.close(); }
    await rename(temp, location);
  } finally {
    await rm(temp, {force: true});
  }
}

async function exportBuffer(port, job) {
  const r = await editorRequest(port, `/api/projects/${job}/media/export.mp4`, {timeout: 30000});
  if (!r.ok || !r.headers.get("content-type")?.startsWith("video/mp4")) throw new Error("Chưa đọc được MP4. Anh nhắn “Gửi lại MC Video” để thử lại.");
  const size = Number(r.headers.get("content-length"));
  if (!Number.isSafeInteger(size) || size < 1) throw new Error("Không đọc được kích thước MP4.");
  if (size > FILE_LIMIT) {
    await r.body?.cancel();
    throw Object.assign(new Error("Video MC đã xong nhưng vượt giới hạn 49 MB của Telegram."), {status: 413});
  }
  const chunks = [];
  let length = 0;
  for await (const chunk of r.body) {
    length += chunk.length;
    if (length > size) throw new Error("MP4 trả về không đúng kích thước.");
    chunks.push(chunk);
  }
  if (length !== size) throw new Error("Chưa tải đủ MP4. Anh nhắn “Gửi lại MC Video” để thử lại.");
  return Buffer.concat(chunks, length);
}

const progress = {
  script: "đang viết lời thoại & thẻ minh họa",
  image: "đang chuẩn bị hình người dẫn",
  voice: "đang tổng hợp giọng đọc Quang Huy",
  animate: "đang dựng khẩu hình MC ảo",
  transcribe: "đang nhận lời trong clip gốc",
  render: "đang xuất MP4 Full HD",
};

export default {
  id: "phongbanai-video",
  name: "Video Người Dẫn AI",
  register(api) {
    const accountId = api.pluginConfig?.accountId ?? "emtroly";
    const port = api.pluginConfig?.editorPort ?? 8183;
    const state = api.runtime.state.resolveStateDir();
    const inbound = path.join(state, "media", "inbound");
    const dir = api.pluginConfig?.rawEditorDir ?? fileURLToPath(new URL("../raw-editor/", import.meta.url));
    const ensureEditor = editorStarter(dir, port, api.logger);
    const get = route => jsonRequest(port, route);
    const submit = (route, body, format) => post(port, route, body, format);
    const attached = new Map();
    const active = new Set();
    const key = sender => createHash("sha256").update(`${accountId}:${sender}`).digest("hex");
    const deliveryDir = path.join(state, "phongbanai-video");
    const sharedApprovalFile = path.join(state, "pending-video-approval.json");
    const awaitingFile = sender => path.join(deliveryDir, `${key(sender)}.awaiting.json`);
    const pendingFile = (sender, job, storyboard=false) => path.join(deliveryDir, `${key(sender)}.${job}${storyboard ? ".storyboard" : ""}.pending`);

    async function readJsonSafe(file) {
      try {
        return JSON.parse(await readFile(file, "utf8"));
      } catch {
        return null;
      }
    }

    async function isActiveMcApproval(sender) {
      const [shared, local] = await Promise.all([readJsonSafe(sharedApprovalFile), readJsonSafe(awaitingFile(sender))]);
      if (!local || Date.now() - (local.createdAt ?? 0) > APPROVAL_TTL) return null;
      if (shared && shared.app && shared.app !== "mc-video" && (shared.updatedAt ?? 0) > (local.createdAt ?? 0)) return null;
      return local;
    }

    async function setMcApproval(sender, info) {
      await mkdir(deliveryDir, {recursive: true});
      const now = Date.now();
      await writeFile(awaitingFile(sender), JSON.stringify({...info, createdAt: now}, null, 2), {mode: 0o600});
      await writeFile(sharedApprovalFile, JSON.stringify({app: "mc-video", sender, updatedAt: now}, null, 2), {mode: 0o600}).catch(() => {});
    }

    async function clearMcApproval(sender) {
      await rm(awaitingFile(sender), {force: true}).catch(() => {});
      const shared = await readJsonSafe(sharedApprovalFile);
      if (shared?.app === "mc-video") await rm(sharedApprovalFile, {force: true}).catch(() => {});
    }

    function currentConfig() {
      const config = api.runtime.config.current();
      const telegram = config.channels?.telegram;
      const entry = config.plugins?.entries?.["phongbanai-video"];
      const account = telegram?.accounts?.[accountId];
      if (!telegram || (telegram.accounts && !account) || config.plugins?.enabled === false ||
          entry?.enabled === false || (entry?.config?.accountId ?? accountId) !== accountId ||
          telegram.enabled === false || account?.enabled === false ||
          (account?.dmPolicy ?? telegram.dmPolicy) === "disabled") return;
      return config;
    }

    function ownerIds(config) {
      const telegram = config?.channels?.telegram;
      const account = telegram?.accounts?.[accountId];
      const allow = account?.allowFrom ?? telegram?.allowFrom ?? [];
      const allowlist = (account?.dmPolicy ?? telegram?.dmPolicy) === "allowlist";
      return (config?.commands?.ownerAllowFrom ?? []).map(tgId).filter(id => id &&
        (!allowlist || allow.some(value => value === "*" || tgId(value) === id)));
    }

    async function queueDelivery(sender, job, storyboard=false) {
      await mkdir(deliveryDir, {recursive: true});
      await writeFile(pendingFile(sender, job, storyboard), "", {flag: "wx", mode: 0o600}).catch(e => {
        if (e.code !== "EEXIST") throw e;
      });
    }

    async function saveVideo(job, guard) {
      const buffer = await exportBuffer(port, job);
      guard();
      return api.runtime.channel.media.saveMediaBuffer(buffer, "video/mp4", "outbound", FILE_LIMIT,
        `MC-Video-${job.slice(0, 8)}.mp4`, undefined, {assertCommitAllowed: guard});
    }

    function failure(current) {
      return "Không tạo được MC Video. " + String(current.error ?? "").split("\n", 1)[0].slice(0, 200);
    }

    async function deliverFinished(sender, job, serviceSignal, storyboard=false) {
      const signal = AbortSignal.any([serviceSignal, AbortSignal.timeout(120_000)]);
      const guard = () => {
        signal.throwIfAborted();
        const config = currentConfig();
        if (!ownerIds(config).includes(sender)) throw new Error("Telegram video delivery is no longer authorized");
        return config;
      };
      guard();
      await ensureEditor();
      const current = await get(`/api/${storyboard ? "storyboards" : "generations"}/${job}`).catch(e => {
        if (e.status === 404) return {state: "missing"};
        throw e;
      });
      let text, asset;
      if (current.state === "failed") text = storyboard ? "Chưa viết được kịch bản MC Video. " +
        String(current.error ?? "").split("\n", 1)[0].slice(0, 200) : failure(current);
      else if (current.state === "missing") text = "Trình dựng MC Video đã khởi động lại giữa chừng. Anh gửi lại yêu cầu nhé.";
      else if (current.state !== "done") return false;
      else if (storyboard) text = "📝 KỊCH BẢN VIDEO NGƯỜI DẪN AI (Chờ anh duyệt 1 lần trước khi dựng):\n\n" + current.text + '\n\n👉 Anh nhắn “Duyệt” (hoặc “OK” / “Làm đi”) để em bắt đầu dựng video ngay, hoặc nhắn nội dung muốn chỉnh sửa nhé!';
      else {
        text = "✅ Video Người Dẫn AI (1080×1920 Full HD · Giọng Piper Quang Huy) của anh đã xong.";
        try { asset = await saveVideo(job, guard); }
        catch (e) { if (e.status !== 413) throw e; text = e.message; }
      }
      const adapter = await api.runtime.channel.outbound.loadAdapter("telegram");
      const send = asset ? adapter?.sendMedia : adapter?.sendText;
      if (!send) throw new Error("Telegram outbound adapter unavailable");
      const cfg = guard();
      const confirmed = await send({
        cfg, to: `telegram:${sender}`, accountId, text, signal, assertDirectAdapterHandoff: guard,
        ...(asset ? {mediaUrl: asset.path, mediaLocalRoots: [path.dirname(asset.path)]} : {}),
      });
      if (!confirmed?.messageId) throw new Error("Telegram video delivery not confirmed");
      return true;
    }

    api.registerService({
      id: "phongbanai-video-delivery", apiVersion: 2,
      start({scheduler}) {
        const retryAfter = new Map();
        scheduler.schedule({id: "video-ready", delayMs: 5000, everyMs: 5000, async run() {
          const files = await readdir(deliveryDir, {withFileTypes: true}).catch(e => {
            if (e.code === "ENOENT") return [];
            throw e;
          });
          const owners = new Map(ownerIds(currentConfig()).map(id => [key(id), id]));
          for (const file of files) {
            if (scheduler.signal.aborted) return;
            const match = file.isFile() && PENDING.exec(file.name);
            if (!match || Date.now() < (retryAfter.get(file.name) ?? 0)) continue;
            const [name, hash, job, storyboard] = match;
            const sender = owners.get(hash);
            const location = path.join(deliveryDir, name);
            try {
              const meta = await stat(location);
              if (Date.now() - meta.mtimeMs > DELIVERY_TTL || (sender && await deliverFinished(sender, job, scheduler.signal, !!storyboard))) {
                await rm(location, {force: true});
                retryAfter.delete(name);
              }
            } catch (error) {
              if (error.code === "ENOENT" || scheduler.signal.aborted) continue;
              retryAfter.set(name, Date.now() + 60_000);
              api.logger.warn(`MC Video: automatic video delivery will retry (${error.name})`);
            }
          }
        }});
      },
    });

    api.on("message_received", (event, ctx) => {
      const tag = plain((event.content ?? "").replace(/<media:[^>]+>/gi, "").replace(/[\[\]]/g, ""));
      const kind = tag === "anh nguoi dan" ? "image" : tag === "video tho" ? "video" : null;
      if (!kind || event.mediaStagingPending) return;
      const sender = owner({...ctx, senderId: event.senderId ?? ctx.senderId, from: event.from, sessionKey: event.sessionKey ?? ctx.sessionKey}, api.config, accountId);
      if (!sender) return;
      const media = event.media?.find(m => typeof m.path === "string" && (m.kind === kind || m.contentType?.startsWith(kind+"/")));
      if (!media) return;
      const k = key(sender);
      const files = attached.get(k) ?? {};
      attached.set(k, {...files, [kind]: {path: media.path, expires: Date.now() + ATTACH_TTL}});
    });

    async function handle(sender, input, guard, mode) {
      const k = key(sender), location = path.join(deliveryDir, `${k}.job`);
      const draftLocation = path.join(deliveryDir, `${k}.storyboard`);
      const args = input.trim(), intent = plain(args);
      const staged = attached.get(k) ?? {};
      if (!args) {
        const names = Object.entries(staged).filter(([,f]) => f.expires > Date.now()).map(([kind]) => kind === "image" ? "ảnh người dẫn" : "video thô");
        return {text: help + (names.length ? `\nTệp sẵn dùng: ${names.join(", ")}.` : "")};
      }
      if (intent === "xoa") {
        attached.delete(k);
        return {text: "Đã bỏ ảnh và video đính kèm."};
      }
      if (active.has(k)) return {text: "Đang xử lý yêu cầu MC Video trước của anh. Anh thử lại sau ít giây."};
      active.add(k);
      try {
        if (DRAFT.test(intent) && !startsWithScript(args)) {
          if (args.length > MAX_BRIEF) return {text: "Mô tả chủ đề tối đa 4.096 ký tự."};
          await ensureEditor();
          guard();
          const draft = await submit("/api/storyboards", {brief: args});
          if (!ID.test(draft.storyboardId)) throw new Error("Không nhận được mã kịch bản.");
          await remember(draftLocation, draft.storyboardId);
          await setMcApproval(sender, {storyboardId: draft.storyboardId, brief: args, script: ""});
          guard();
          await queueDelivery(sender, draft.storyboardId, true);
          return {text: "📝 Em đang soạn kịch bản MC Video và chọn thẻ minh họa để anh duyệt 1 lần trước khi dựng..."};
        }
        if (mode || intent === "xem" || intent === "trang thai") {
          const job = await latest(location);
          if (!job) return {text: "Chưa có MC Video nào. Anh nhắn: /mcvideo 20s chia sẻ 3 mẹo tự học nhé."};
          await ensureEditor();
          const current = await get(`/api/generations/${job}`);
          if (current.state === "failed") return {text: failure(current)};
          const scheduled = await access(pendingFile(sender, job)).then(() => true, () => false);
          if (current.state !== "done") {
            if (mode === "resend" && !scheduled) { guard(); await queueDelivery(sender, job); }
            const suffix = scheduled || mode === "resend" ? " Em sẽ tự gửi MP4 khi xong." : " Anh có thể nhắn “Gửi lại MC Video” để nhận khi xong.";
            return {text: `⏳ MC Video ${progress[current.stage] ?? "đang chờ tới lượt"}.${suffix}`};
          }
          if (mode === "status") return {text: scheduled ? "Video MC đã xong, em đang chuẩn bị gửi MP4." : "✅ Video MC đã xong. Nhắn “Gửi lại MC Video” nếu anh cần nhận lại MP4."};
          if (mode === "resend") {
            guard();
            await queueDelivery(sender, job);
            return {text: "Em đang gửi lại MP4 MC Video vào đây nhé."};
          }
          const asset = await saveVideo(job, guard);
          guard();
          return {text: "✅ Video MC AI của anh đã xong.", mediaUrl: asset.path};
        }
        const awaiting = await isActiveMcApproval(sender);
        const isApproveCmd = USE_DRAFT.test(intent) || (!!awaiting && APPROVE_DRAFT.test(intent));
        if (!isApproveCmd && awaiting && EDIT_DRAFT.test(intent) && !OTHER_VIDEO_APPS.test(intent) && !explicitMcVideoRequest(args)) {
          const updatedBrief = `${awaiting.brief}\nChỉnh sửa kịch bản theo yêu cầu của anh: ${args}`.slice(0, MAX_BRIEF);
          await ensureEditor();
          guard();
          const draft = await submit("/api/storyboards", {brief: updatedBrief});
          if (!ID.test(draft.storyboardId)) throw new Error("Không nhận được mã kịch bản.");
          await remember(draftLocation, draft.storyboardId);
          await setMcApproval(sender, {storyboardId: draft.storyboardId, brief: updatedBrief, script: ""});
          guard();
          await queueDelivery(sender, draft.storyboardId, true);
          return {text: "📝 Em đang cập nhật lại kịch bản MC Video theo ý anh để anh duyệt..."};
        }
        const reuse = isApproveCmd;
        const storyboardId = reuse ? (awaiting?.storyboardId ?? await latest(draftLocation)) : null;
        if (reuse && !storyboardId) return {text: "Chưa có kịch bản MC Video chờ duyệt. Anh gửi chủ đề MC Video trước để em lên kịch bản nhé."};
        const parsedReq = reuse && awaiting ? {brief: awaiting.brief ?? "", script: awaiting.script ?? ""} : splitGenerationRequest(args);
        const {brief, script} = parsedReq;
        if (!brief && !script) return {text: "Anh nhập chủ đề hoặc lời thoại muốn dùng cho MC Video nhé."};
        if (brief.length > MAX_BRIEF) return {text: "Mô tả và chỉ dẫn dựng tối đa 4.096 ký tự."};
        if (script.length > MAX_SCRIPT) return {text: "Lời thoại tối đa 3.500 ký tự. Anh rút ngắn lời thoại rồi gửi lại nhé."};
        await ensureEditor();
        const use = kind => staged[kind]?.expires > Date.now() ? staged[kind].path : null;
        const keepOrig = Boolean(use("video") && KEEP_ORIGINAL.test(plain(brief)));
        if (!reuse && !keepOrig) {
          const fullBrief = script ? `${brief}\nLời thoại đề xuất: ${script}`.slice(0, MAX_BRIEF) : brief;
          guard();
          const draft = await submit("/api/storyboards", {brief: fullBrief});
          if (!ID.test(draft.storyboardId)) throw new Error("Không nhận được mã kịch bản.");
          await remember(draftLocation, draft.storyboardId);
          await setMcApproval(sender, {storyboardId: draft.storyboardId, brief, script});
          guard();
          await queueDelivery(sender, draft.storyboardId, true);
          return {text: "📝 Em đang lên kịch bản lời thoại & thẻ minh họa MC Video để gửi anh duyệt 1 lần trước khi dựng..."};
        }
        if (storyboardId) {
          let draft = await get(`/api/storyboards/${storyboardId}`);
          for (let w = 0; w < 15 && draft.state === "running"; w++) {
            await wait(1000);
            draft = await get(`/api/storyboards/${storyboardId}`);
          }
          if (draft.state === "failed") return {text: "Kịch bản chưa tạo được. Anh gửi lại chủ đề để em viết lại."};
          if (draft.state !== "done") return {text: "Em vẫn đang hoàn tất bản nháp kịch bản. Khi nhận được kịch bản trên chat, anh nhắn “Duyệt” nhé."};
        }
        await clearMcApproval(sender);
        const last = await latest(location);
        if (last) {
          const current = await get(`/api/generations/${last}`).catch(() => null);
          if (["queued", "running"].includes(current?.state)) return {text: "⏳ Video MC trước vẫn đang dựng. Anh có thể hỏi “Tiến độ MC Video”."};
        }
        const payload = {brief, script};
        if (storyboardId) payload.storyboardId = storyboardId;
        const photo = use("image"), video = use("video");
        if (photo) payload.image = (await readAttachment(inbound, photo, 8*MIB)).toString("base64");
        if (video) {
          const content = await readAttachment(inbound, video, 20*MIB);
          const suffix = path.extname(video).toLowerCase();
          const name = "Video-tho-Telegram" + ([".mp4", ".mov", ".mkv", ".webm", ".m4v"].includes(suffix) ? suffix : ".mp4");
          guard();
          const raw = await submit("/api/projects?name=" + encodeURIComponent(name), content, "application/octet-stream");
          if (!ID.test(raw.id)) throw new Error("Không nhận được mã video thô.");
          payload.sourceProject = raw.id;
        }
        guard();
        const result = await submit("/api/generations", payload);
        if (!ID.test(result.generationId)) throw new Error("Không nhận được mã bản dựng.");
        await remember(location, result.generationId);
        if (attached.get(k) === staged) attached.delete(k);
        guard();
        await queueDelivery(sender, result.generationId);
        return {text: !reuse && KEEP_ORIGINAL.test(plain(brief))
          ? "🎙️ Em đang dựng clip với người nói và giọng gốc qua MC Video."
          : "🎙️ Đã nhận lệnh duyệt! Em bắt đầu dựng video người dẫn AI (MC Video · Giọng Quang Huy · 1080×1920), xong em gửi MP4 thẳng vào đây nhé."};
      } catch (error) {
        api.logger.warn("MC Video: Telegram video request did not complete");
        const message = error instanceof Error ? error.message.split("\n", 1)[0].slice(0, 260) : "";
        return {text: /^([A-Z][A-Z0-9_]+:|fetch failed|The operation)/.test(message) ? "Không kết nối được trình dựng MC Video cục bộ. Anh thử lại sau." : (message || "Không xử lý được yêu cầu MC Video.")};
      } finally {
        active.delete(k);
      }
    }

    for (const cmdName of ["mcvideo", "taovideo"]) {
      api.registerCommand({
        name: cmdName, description: "Tạo video người dẫn AI khẩu hình từ mô tả hoặc kịch bản (MC Video)", channels: ["telegram"],
        requireAuth: true, requiredScopes: ["operator.admin"], exposeSenderIsOwner: true, acceptsArgs: true,
        async handler(ctx) {
          const sender = owner(ctx, ctx.config, accountId);
          if (!sender || ctx.isAuthorizedSender !== true || ctx.senderIsOwner === false) {
            return {text: "Lệnh này dùng trong chat riêng của chủ bot Telegram."};
          }
          return handle(sender, ctx.args ?? "", () => ctx.assertOwnerCurrent?.());
        },
      });
    }

    api.on("before_dispatch", async (event, ctx) => {
      if (ctx.channelId !== "telegram" || ctx.accountId !== accountId || event.isGroup !== false ||
          typeof event.content !== "string") return;
      const intent = plain(event.content);
      const currentOwner = () => {
        const config = currentConfig();
        if (!config) return;
        const sender = owner(ctx, config, accountId);
        return ownerIds(config).includes(sender) ? sender : undefined;
      };
      const sender = currentOwner();
      if (!sender) return;
      const staged = attached.get(key(sender)) ?? {};
      const hasStagedMedia = Object.values(staged).some(f => f && f.expires > Date.now());
      const mode = STATUS.test(intent) ? "status" : RESEND.test(intent) ? "resend" : undefined;
      const clear = CLEAR.test(intent);
      const awaiting = await isActiveMcApproval(sender);
      const awaitingFollowUp = !!awaiting && !OTHER_VIDEO_APPS.test(intent) && (APPROVE_DRAFT.test(intent) || EDIT_DRAFT.test(intent));
      if (!mode && !clear && !DRAFT.test(intent) && !USE_DRAFT.test(intent) && !awaitingFollowUp && !explicitMcVideoRequest(event.content, hasStagedMedia)) return;
      const guard = () => {
        if (currentOwner() !== sender) throw new Error("Lệnh này dùng trong chat riêng của chủ bot Telegram.");
      };
      const reply = await handle(sender, clear ? "xoa" : event.content, guard, mode);
      return {handled: true, text: reply.text};
    });
  },
};
