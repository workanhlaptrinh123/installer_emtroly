import { execFile, spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, open, readFile, readdir, realpath, rename, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { setTimeout as wait } from "node:timers/promises";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import { MAX_BRIEF, MAX_SCRIPT, plain, splitGenerationRequest } from "./generation-request.mjs";
import {
  classifyContextualIntent,
  readUnifiedSession,
  recordInboundTurn,
  shouldConsultAiRouter,
  stripReplyAndMediaTags,
  updateUnifiedSession,
} from "./ai-context-router.mjs";

const execFileAsync = promisify(execFile);

const MIB = 1024 ** 2;
const FILE_LIMIT = 49 * MIB;
const ATTACH_TTL = 30 * 60 * 1000;
const DELIVERY_TTL = 2 * 60 * 60 * 1000;
const APPROVAL_TTL = 2 * 60 * 60 * 1000;
const ID = /^[0-9a-f]{32}$/;
const PENDING = /^([0-9a-f]{64})\.([0-9a-f]{32})(\.storyboard)?\.pending$/;
const tgId = (v) => /^(?:telegram:)?(?:user:|direct:)?([1-9]\d*)$/.exec(String(v ?? "").trim())?.[1];
const KEEP_ORIGINAL = /\b(?:giu (?:nguyen )?(?:giong|tieng)(?: noi)? goc|giu (?:nguyen )?nguoi (?:that|dan) trong clip)\b/;

const help =
  "🎙️ Video Người Dẫn AI (AI Hiểu Ngữ Cảnh Tự Nhiên · 1080×1920 Full HD · Giọng Quang Huy)\n" +
  "• Nhắn nhanh: /mcvideo 20s chia sẻ 3 mẹo làm việc hiệu quả với AI\n" +
  "• Hoặc nhắn tự nhiên: Dùng Video Người Dẫn AI tạo video 20 giây chia sẻ 3 mẹo tự học\n" +
  "• Duyệt linh hoạt bằng ngôn ngữ tự nhiên: “A duyệt nhé”, “Rút gọn câu 2 rồi làm luôn”, “Xong chưa em?”, hoặc “Chuyển sang Video Đồ Họa”\n" +
  "• Có thể gửi ảnh người dẫn hoặc clip thô kèm yêu cầu tự nhiên.";

function owner(ctx, config, accountId) {
  if ((ctx.channelId ?? ctx.channel) !== "telegram" || (ctx.accountId && ctx.accountId !== accountId)) return;
  const sender = tgId(ctx.senderId ?? ctx.from);
  if (!sender || !(config.commands?.ownerAllowFrom ?? []).some((entry) => tgId(entry) === sender)) return;
  const { from, to, conversationId, sessionKey } = ctx;
  const routes = [from, to, conversationId].filter(Boolean).map(String);
  if (routes.some((route) => /^(?:-)|:group:|:channel:|:-[0-9]/i.test(route)) || /:telegram:(?:group|channel):/.test(sessionKey ?? "")) return;
  const directSession = /:telegram:direct:([1-9]\d*)(?:$|:)/.exec(sessionKey ?? "")?.[1];
  if (routes.some((route) => tgId(route) === sender) || directSession === sender) return sender;
}

function editorRequest(port, route, init = {}) {
  const { timeout = 8000, ...options } = init;
  return fetch(`http://127.0.0.1:${port}${route}`, { redirect: "error", ...options, signal: AbortSignal.timeout(timeout) });
}

async function jsonRequest(port, route, init) {
  const r = await editorRequest(port, route, init);
  const data = await r.json();
  if (!r.ok) {
    throw Object.assign(
      new Error(typeof data.error === "string" ? data.error.slice(0, 280) : "Trình dựng Video Người Dẫn AI không xử lý được yêu cầu."),
      { status: r.status }
    );
  }
  return data;
}

function post(port, route, body, format = "application/json") {
  return jsonRequest(port, route, {
    method: "POST",
    headers: { "Content-Type": format, "X-PBAI-Editor": "1" },
    body: format === "application/json" ? JSON.stringify(body) : body,
    timeout: format === "application/json" ? 12000 : 120000,
  });
}

function editorStarter(dir, port, logger) {
  let pending;
  async function probe() {
    let res;
    try {
      res = await editorRequest(port, "/api/health", { timeout: 700 });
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
          throw new Error("Chưa tìm thấy bản cài Video Người Dẫn AI trong Kho ứng dụng.");
        });
        const proc = spawn(python, [entry, "serve", "--port", String(port)], {
          cwd: dir,
          stdio: "ignore",
          windowsHide: true,
          detached: true,
        });
        proc.once("error", () => logger.warn("MC Video: could not start the local video service"));
        proc.unref();
        for (let n = 0; n < 25; n++) {
          await wait(200);
          if (await probe()) return;
          if (proc.exitCode !== null) break;
        }
        throw new Error("Không khởi động được trình dựng Video Người Dẫn AI cục bộ.");
      })().finally(() => {
        pending = undefined;
      });
    }
    await pending;
  };
}

async function readAttachment(root, file, limit) {
  const [base, target] = await Promise.all([realpath(root), realpath(file)]).catch(() => []);
  if (!base || !target) throw new Error("Tệp đính kèm đã hết hạn. Anh gửi lại tệp qua Telegram nhé.");
  const relative = path.relative(base, target);
  if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`) || path.isAbsolute(relative)) {
    throw new Error("Tệp không đến từ kho đính kèm Telegram.");
  }
  const handle = await open(target, "r");
  try {
    const meta = await handle.stat();
    if (!meta.isFile() || !meta.size || meta.size > limit) throw new Error(`Tệp phải nhỏ hơn ${limit / MIB} MB.`);
    const buffer = Buffer.alloc(meta.size);
    const read = await handle.read(buffer, 0, buffer.length, 0);
    if (read.bytesRead !== buffer.length) throw new Error("Tệp đã thay đổi. Anh gửi lại tệp qua Telegram nhé.");
    return buffer;
  } finally {
    await handle.close();
  }
}

async function latest(location) {
  const data = await readFile(location, "utf8").catch((e) => {
    if (e.code !== "ENOENT") throw e;
    return "";
  });
  return ID.test(data) ? data : null;
}

async function remember(location, job) {
  await mkdir(path.dirname(location), { recursive: true });
  const temp = `${location}.${randomUUID()}.tmp`;
  const file = await open(temp, "wx");
  try {
    try {
      await file.writeFile(job);
    } finally {
      await file.close();
    }
    await rename(temp, location);
  } finally {
    await rm(temp, { force: true });
  }
}

async function exportBuffer(port, job) {
  const r = await editorRequest(port, `/api/projects/${job}/media/export.mp4`, { timeout: 30000 });
  if (!r.ok || !r.headers.get("content-type")?.startsWith("video/mp4")) {
    throw new Error("Chưa đọc được MP4. Anh nhắn “Gửi lại MC Video” để thử lại.");
  }
  const size = Number(r.headers.get("content-length"));
  if (!Number.isSafeInteger(size) || size < 1) throw new Error("Không đọc được kích thước MP4.");
  if (size > FILE_LIMIT) {
    await r.body?.cancel();
    throw Object.assign(new Error("Video Người Dẫn AI đã xong nhưng vượt giới hạn 49 MB của Telegram."), { status: 413 });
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
    const get = (route) => jsonRequest(port, route);
    const submit = (route, body, format) => post(port, route, body, format);
    const attached = new Map();
    const active = new Set();
    const key = (sender) => createHash("sha256").update(`${accountId}:${sender}`).digest("hex");
    const deliveryDir = path.join(state, "phongbanai-video");
    const omDeliveryDir = path.join(state, "openmontage-video");
    const awaitingFile = (sender) => path.join(deliveryDir, `${key(sender)}.awaiting.json`);
    const pendingFile = (sender, job, storyboard = false) =>
      path.join(deliveryDir, `${key(sender)}.${job}${storyboard ? ".storyboard" : ""}.pending`);

    async function readJsonSafe(file) {
      try {
        return JSON.parse((await readFile(file, "utf8")).replace(/^\uFEFF/, ""));
      } catch {
        return null;
      }
    }

    async function getLocalMcApproval(sender) {
      const local = await readJsonSafe(awaitingFile(sender));
      if (!local || Date.now() - Number(local.createdAt ?? 0) > APPROVAL_TTL) return null;
      return local;
    }

    async function setMcApproval(sender, info, draftSummary = "") {
      await mkdir(deliveryDir, { recursive: true });
      const now = Date.now();
      await writeFile(awaitingFile(sender), JSON.stringify({ ...info, createdAt: now }, null, 2), { mode: 0o600 });
      await updateUnifiedSession(state, accountId, sender, {
        activeApp: "mc-video",
        stage: "awaiting_approval",
        storyboardId: info.storyboardId || "",
        topic: info.brief || "",
        draftSummary: String(draftSummary || info.brief || "").slice(0, 1400),
        handoff: null,
      });
    }

    async function clearMcApproval(sender) {
      await rm(awaitingFile(sender), { force: true }).catch(() => {});
    }

    function currentConfig() {
      const config = api.runtime.config.current();
      const telegram = config.channels?.telegram;
      const entry = config.plugins?.entries?.["phongbanai-video"];
      const account = telegram?.accounts?.[accountId];
      if (
        !telegram ||
        (telegram.accounts && !account) ||
        config.plugins?.enabled === false ||
        entry?.enabled === false ||
        (entry?.config?.accountId ?? accountId) !== accountId ||
        telegram.enabled === false ||
        account?.enabled === false ||
        (account?.dmPolicy ?? telegram.dmPolicy) === "disabled"
      ) {
        return;
      }
      return config;
    }

    function ownerIds(config) {
      const telegram = config?.channels?.telegram;
      const account = telegram?.accounts?.[accountId];
      const allow = account?.allowFrom ?? telegram?.allowFrom ?? [];
      const allowlist = (account?.dmPolicy ?? telegram?.dmPolicy) === "allowlist";
      return (config?.commands?.ownerAllowFrom ?? [])
        .map(tgId)
        .filter((id) => id && (!allowlist || allow.some((value) => value === "*" || tgId(value) === id)));
    }

    async function queueDelivery(sender, job, storyboard = false) {
      await mkdir(deliveryDir, { recursive: true });
      await writeFile(pendingFile(sender, job, storyboard), "", { flag: "wx", mode: 0o600 }).catch((e) => {
        if (e.code !== "EEXIST") throw e;
      });
    }

    function failure(current) {
      return "Không tạo được Video Người Dẫn AI. " + String(current.error ?? "").split("\n", 1)[0].slice(0, 200);
    }

    async function sendViaCliFallback(sender, text, mediaBuffer = null, fileTag = "mc") {
      const outDir = path.join(state, "media", "outbound");
      await mkdir(outDir, { recursive: true });
      let stagedMedia = "";
      if (mediaBuffer) {
        stagedMedia = path.join(outDir, `MC-Video-${fileTag}.mp4`);
        await writeFile(stagedMedia, mediaBuffer);
      }
      const cliArgs = ["message", "send", "--channel", "telegram", "--account", accountId, "--target", String(sender), "--message", text, "--json"];
      if (stagedMedia) cliArgs.push("--media", stagedMedia);
      let stdout = "";
      if (process.platform === "win32") {
        const psExe = path.join(process.env.SystemRoot || "C:\\Windows", "System32\\WindowsPowerShell\\v1.0\\powershell.exe");
        ({ stdout } = await execFileAsync(
          psExe,
          ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", path.join(state, "openclaw-instance.ps1"), ...cliArgs],
          { cwd: state, timeout: 90_000, windowsHide: true, maxBuffer: 4 * MIB }
        ));
      } else {
        const ocBin = path.join(process.env.HOME || "", ".local/bin/openclaw");
        ({ stdout } = await execFileAsync(
          ocBin,
          cliArgs,
          {
            cwd: state,
            env: { ...process.env, OPENCLAW_STATE_DIR: state, OPENCLAW_CONFIG_PATH: path.join(state, "openclaw.json") },
            timeout: 90_000,
            maxBuffer: 4 * MIB,
          }
        ));
      }
      const startIdx = stdout.indexOf("{");
      const parsed = startIdx >= 0 ? JSON.parse(stdout.slice(startIdx)) : {};
      if (!(parsed?.messageId || parsed?.payload?.messageId)) {
        throw new Error("CLI Telegram fallback not confirmed");
      }
      return true;
    }

    async function deliverFinished(sender, job, serviceSignal, storyboard = false) {
      const signal = AbortSignal.any([serviceSignal, AbortSignal.timeout(120_000)]);
      const guard = () => {
        signal.throwIfAborted();
        const config = currentConfig();
        if (!ownerIds(config).includes(sender)) throw new Error("Telegram video delivery is no longer authorized");
        return config;
      };
      guard();
      await ensureEditor();
      const current = await get(`/api/${storyboard ? "storyboards" : "generations"}/${job}`).catch((e) => {
        if (e.status === 404) return { state: "missing" };
        throw e;
      });
      let text;
      let asset;
      let rawVideoBuf = null;
      if (current.state === "failed") {
        text = storyboard
          ? "Chưa viết được kịch bản Video Người Dẫn AI. " + String(current.error ?? "").split("\n", 1)[0].slice(0, 200)
          : failure(current);
      } else if (current.state === "missing") {
        text = "Trình dựng Video Người Dẫn AI đã khởi động lại giữa chừng. Anh gửi lại yêu cầu nhé.";
      } else if (current.state !== "done") {
        return false;
      } else if (storyboard) {
        text =
          "📝 KỊCH BẢN VIDEO NGƯỜI DẪN AI (Chờ anh duyệt 1 lần trước khi dựng):\n\n" +
          current.text +
          "\n\n👉 Anh có thể nhắn duyệt tự nhiên (VD: “A duyệt nhé”, “OK làm đi”, hoặc “Sửa câu 2 ngắn lại rồi xuất luôn”) nhé!";
        await updateUnifiedSession(state, accountId, sender, {
          activeApp: "mc-video",
          stage: "awaiting_approval",
          storyboardId: job,
          draftSummary: String(current.text || "").slice(0, 1400),
        }).catch(() => {});
      } else {
        text = "✅ Video Người Dẫn AI (1080×1920 Full HD · Giọng Piper Quang Huy) của anh đã xong.";
        try {
          rawVideoBuf = await exportBuffer(port, job);
          guard();
          asset = await api.runtime.channel.media.saveMediaBuffer(
            rawVideoBuf,
            "video/mp4",
            "outbound",
            FILE_LIMIT,
            `MC-Video-${job.slice(0, 8)}.mp4`,
            undefined,
            { assertCommitAllowed: guard }
          );
        } catch (e) {
          if (e.status === 413) {
            text = e.message;
            rawVideoBuf = null;
          } else if (!rawVideoBuf) {
            throw e;
          }
        }
      }

      try {
        const adapter = await api.runtime.channel.outbound.loadAdapter("telegram");
        const send = asset ? adapter?.sendMedia : adapter?.sendText;
        if (!send) throw new Error("Telegram outbound adapter unavailable");
        const cfg = guard();
        const confirmed = await send({
          cfg,
          to: `telegram:${sender}`,
          accountId,
          text,
          signal,
          assertDirectAdapterHandoff: guard,
          ...(asset ? { mediaUrl: asset.path, mediaLocalRoots: [path.dirname(asset.path)] } : {}),
        });
        if (!confirmed?.messageId) throw new Error("Telegram video delivery not confirmed");
      } catch (adapterErr) {
        guard();
        await sendViaCliFallback(sender, text, rawVideoBuf, job.slice(0, 8)).catch(() => {
          throw adapterErr;
        });
      }

      if (!storyboard && current.state === "done") {
        await updateUnifiedSession(state, accountId, sender, {
          activeApp: "mc-video",
          stage: "done",
          jobId: job,
        }).catch(() => {});
      }
      return true;
    }

    api.registerService({
      id: "phongbanai-video-delivery",
      apiVersion: 2,
      start({ scheduler }) {
        const retryAfter = new Map();
        scheduler.schedule({
          id: "video-ready",
          delayMs: 5000,
          everyMs: 5000,
          async run() {
            const files = await readdir(deliveryDir, { withFileTypes: true }).catch((e) => {
              if (e.code === "ENOENT") return [];
              throw e;
            });
            const owners = new Map(ownerIds(currentConfig()).map((id) => [key(id), id]));
            for (const file of files) {
              if (scheduler.signal.aborted) return;
              const match = file.isFile() && PENDING.exec(file.name);
              if (!match || Date.now() < (retryAfter.get(file.name) ?? 0)) continue;
              const [name, hash, job, storyboard] = match;
              const sender = owners.get(hash);
              const location = path.join(deliveryDir, name);
              try {
                const meta = await stat(location);
                if (Date.now() - meta.mtimeMs > DELIVERY_TTL || (sender && (await deliverFinished(sender, job, scheduler.signal, !!storyboard)))) {
                  await rm(location, { force: true });
                  retryAfter.delete(name);
                }
              } catch (error) {
                if (error.code === "ENOENT" || scheduler.signal.aborted) continue;
                retryAfter.set(name, Date.now() + 30_000);
                api.logger.warn(`MC Video: automatic video delivery will retry (${error.name})`);
              }
            }
          },
        });
      },
    });

    api.on("message_received", (event, ctx) => {
      if (event.mediaStagingPending) return;
      const sender = owner(
        { ...ctx, senderId: event.senderId ?? ctx.senderId, from: event.from, sessionKey: event.sessionKey ?? ctx.sessionKey },
        api.config,
        accountId
      );
      if (!sender) return;

      const videos = (event.media ?? [])
        .filter((m) => typeof m?.path === "string" && (m.kind === "video" || m.contentType?.startsWith("video/")))
        .map((m) => m.path);
      const images = (event.media ?? [])
        .filter((m) => typeof m?.path === "string" && (m.kind === "image" || m.contentType?.startsWith("image/")))
        .map((m) => m.path);

      recordInboundTurn(state, accountId, sender, {
        text: event.content ?? "",
        images,
        clips: videos,
      }).catch(() => {});

      const tag = plain((event.content ?? "").replace(/<media:[^>]+>/gi, "").replace(/[\[\]]/g, ""));
      const kind = tag === "anh nguoi dan" ? "image" : tag === "video tho" ? "video" : null;
      if (kind) {
        const media = event.media?.find((m) => typeof m.path === "string" && (m.kind === kind || m.contentType?.startsWith(kind + "/")));
        if (media) {
          const k = key(sender);
          const files = attached.get(k) ?? {};
          attached.set(k, { ...files, [kind]: { path: media.path, expires: Date.now() + ATTACH_TTL } });
        }
      }
    });

    async function createStoryboardDraft(sender, briefText, guard) {
      const k = key(sender);
      const draftLocation = path.join(deliveryDir, `${k}.storyboard`);
      const trimmedBrief = String(briefText ?? "").trim().slice(0, MAX_BRIEF);
      if (!trimmedBrief) return { text: help };
      await ensureEditor();
      guard();
      const draft = await submit("/api/storyboards", { brief: trimmedBrief });
      if (!ID.test(draft.storyboardId)) throw new Error("Không nhận được mã kịch bản.");
      await remember(draftLocation, draft.storyboardId);
      await setMcApproval(sender, { storyboardId: draft.storyboardId, brief: trimmedBrief, script: "" });
      guard();
      await queueDelivery(sender, draft.storyboardId, true);
      return { text: "📝 Em đang soạn kịch bản Video Người Dẫn AI và chọn thẻ minh họa để anh duyệt 1 lần trước khi dựng..." };
    }

    async function launchGeneration(sender, { briefText, scriptText = "", storyboardId = null, editNote = "" }, guard) {
      const k = key(sender);
      const location = path.join(deliveryDir, `${k}.job`);
      const last = await latest(location);
      if (last) {
        const current = await get(`/api/generations/${last}`).catch(() => null);
        if (["queued", "running"].includes(current?.state)) {
          return { text: "⏳ Bản dựng Video Người Dẫn AI trước vẫn đang chạy. Xong em gửi MP4 thẳng vào đây nhé!" };
        }
      }

      await ensureEditor();
      guard();
      if (storyboardId && !editNote) {
        const draft = await get(`/api/storyboards/${storyboardId}`).catch((e) => {
          if (e.status === 404) return null;
          throw e;
        });
        if (draft && draft.state === "failed") {
          return { text: "Kịch bản chưa tạo được. Anh gửi lại chủ đề để em viết lại nhé." };
        }
        if (draft && draft.state !== "done") {
          return { text: "⏳ Em vẫn đang hoàn tất bản nháp kịch bản. Ngay khi kịch bản hiện ra trên chat, anh chốt duyệt nhé!" };
        }
      }

      const finalBrief = editNote
        ? `${briefText}\nChỉnh sửa bắt buộc theo yêu cầu của anh trước khi dựng: ${editNote}`.slice(0, MAX_BRIEF)
        : String(briefText ?? "").slice(0, MAX_BRIEF);

      const payload = { brief: finalBrief, script: String(scriptText ?? "").slice(0, MAX_SCRIPT) };
      if (storyboardId && !editNote) {
        payload.storyboardId = storyboardId;
      }

      const staged = attached.get(k) ?? {};
      const unified = await readUnifiedSession(state, accountId, sender);
      const useTagged = (kind) => (staged[kind]?.expires > Date.now() ? staged[kind].path : undefined);
      const photoPath = useTagged("image") || unified.images[0]?.path;
      const videoPath = useTagged("video") || (KEEP_ORIGINAL.test(plain(finalBrief)) ? unified.clips[0]?.path : undefined);

      if (photoPath) {
        const imgBuf = await readAttachment(inbound, photoPath, 8 * MIB).catch(() => null);
        if (imgBuf) payload.image = imgBuf.toString("base64");
      }
      if (videoPath) {
        const vidBuf = await readAttachment(inbound, videoPath, 20 * MIB).catch(() => null);
        if (vidBuf) {
          const suffix = path.extname(videoPath).toLowerCase();
          const name = "Video-tho-Telegram" + ([".mp4", ".mov", ".mkv", ".webm", ".m4v"].includes(suffix) ? suffix : ".mp4");
          guard();
          const raw = await submit("/api/projects?name=" + encodeURIComponent(name), vidBuf, "application/octet-stream");
          if (ID.test(raw.id)) payload.sourceProject = raw.id;
        }
      }

      await clearMcApproval(sender);
      attached.delete(k);
      guard();
      const result = await submit("/api/generations", payload);
      if (!ID.test(result.generationId)) throw new Error("Không nhận được mã bản dựng.");
      await remember(location, result.generationId);
      await updateUnifiedSession(state, accountId, sender, {
        activeApp: "mc-video",
        stage: "rendering",
        jobId: result.generationId,
        topic: finalBrief,
        images: [],
        clips: [],
        recentMessages: [],
        handoff: null,
      });
      guard();
      await queueDelivery(sender, result.generationId);

      if (editNote) {
        return {
          text: "🎙️ Đã ghi nhận chỉnh sửa và chốt duyệt luôn! Em bắt đầu cập nhật lời thoại & dựng ngay Video Người Dẫn AI (Giọng Quang Huy · 1080×1920), xong em gửi MP4 thẳng vào đây nhé.",
        };
      }
      return {
        text: KEEP_ORIGINAL.test(plain(finalBrief))
          ? "🎙️ Em đang dựng clip với người nói và giọng gốc qua Video Người Dẫn AI, xong em gửi MP4 ngay nhé."
          : "🎙️ Đã nhận lệnh duyệt! Em bắt đầu dựng Video Người Dẫn AI (MC Video · Giọng Quang Huy · 1080×1920), xong em gửi MP4 thẳng vào đây nhé.",
      };
    }

    async function handleStatusOrResend(sender, mode, guard) {
      const k = key(sender);
      const location = path.join(deliveryDir, `${k}.job`);
      const job = await latest(location);
      if (!job) return { text: "Chưa có bản dựng Video Người Dẫn AI nào. Anh nhắn: /mcvideo [chủ đề] nhé!" };
      await ensureEditor();
      const current = await get(`/api/generations/${job}`);
      if (current.state === "failed") return { text: failure(current) };
      const scheduled = await access(pendingFile(sender, job)).then(() => true, () => false);
      if (current.state !== "done") {
        if (mode === "resend" && !scheduled) {
          guard();
          await queueDelivery(sender, job);
        }
        return {
          text: `⏳ Video Người Dẫn AI ${progress[current.stage] ?? "đang xử lý"} — hoàn tất em tự động gửi MP4 thẳng vào đây cho anh nhé!`,
        };
      }
      if (mode === "status") {
        return {
          text: scheduled
            ? "✅ Video Người Dẫn AI đã dựng xong, em đang tải MP4 lên khung chat cho anh!"
            : "✅ Video Người Dẫn AI đã hoàn tất rồi anh! Nhắn “Gửi lại video” nếu anh muốn em gửi lại file MP4 nhé.",
        };
      }
      guard();
      await queueDelivery(sender, job);
      return { text: "Em đang gửi lại MP4 Video Người Dẫn AI vào đây cho anh nhé!" };
    }

    async function handleSlashCommand(sender, rawInput, guard) {
      const k = key(sender);
      if (active.has(k)) return { text: "Đang xử lý yêu cầu trước của anh, anh đợi vài giây nhé." };
      active.add(k);
      try {
        const unified = await readUnifiedSession(state, accountId, sender);
        let cleaned = stripReplyAndMediaTags(rawInput);
        if (!cleaned) {
          const combinedRecent = unified.recentMessages.map((m) => m.text).join(". ").trim();
          cleaned = combinedRecent || unified.topic || "";
        }
        if (!cleaned) {
          return { text: help };
        }
        await rm(path.join(omDeliveryDir, `${k}.awaiting.json`), { force: true }).catch(() => {});
        const { brief, script } = splitGenerationRequest(cleaned);
        if (script) {
          // Even when full script is provided, create 1-time approval draft first per mandatory policy
          return await createStoryboardDraft(sender, `${brief}\nLời thoại: ${script}`.trim(), guard);
        }
        return await createStoryboardDraft(sender, brief || cleaned, guard);
      } catch (error) {
        const message = error instanceof Error ? error.message.split("\n", 1)[0].slice(0, 260) : "";
        return { text: message || "Không xử lý được yêu cầu Video Người Dẫn AI." };
      } finally {
        active.delete(k);
      }
    }

    for (const cmdName of ["mcvideo", "taovideo"]) {
      api.registerCommand({
        name: cmdName,
        description: "Tạo video người dẫn AI khẩu hình từ mô tả hoặc kịch bản (Video Người Dẫn AI)",
        channels: ["telegram"],
        requireAuth: true,
        requiredScopes: ["operator.admin"],
        exposeSenderIsOwner: true,
        acceptsArgs: true,
        async handler(ctx) {
          const sender = owner(ctx, ctx.config, accountId);
          if (!sender || ctx.isAuthorizedSender !== true || ctx.senderIsOwner === false) {
            return { text: "Lệnh này dùng trong chat riêng của chủ bot Telegram." };
          }
          return handleSlashCommand(sender, ctx.args ?? "", () => ctx.assertOwnerCurrent?.());
        },
      });
    }

    api.on("before_dispatch", async (event, ctx) => {
      if (ctx.channelId !== "telegram" || ctx.accountId !== accountId || event.isGroup !== false || typeof event.content !== "string") return;
      const currentOwner = () => {
        const config = currentConfig();
        if (!config) return;
        const s = owner(ctx, config, accountId);
        return ownerIds(config).includes(s) ? s : undefined;
      };
      const sender = currentOwner();
      if (!sender) return;
      const guard = () => {
        if (currentOwner() !== sender) throw new Error("Lệnh này dùng trong chat riêng của chủ bot Telegram.");
      };

      const k = key(sender);
      try {
        const unified = await readUnifiedSession(state, accountId, sender);
        if (!shouldConsultAiRouter(event.content, unified)) return;

        const decision = await classifyContextualIntent({
          stateRoot: state,
          appEnvDir: dir,
          accountId,
          sender,
          userMessage: event.content,
          unifiedSession: unified,
        });

        if (decision.intent === "switch_app") {
          const carryTopic = decision.merged_topic || unified.topic || stripReplyAndMediaTags(event.content);
          if (decision.target_app === "mc-video") {
            if (active.has(k)) return { handled: true, text: "Đang xử lý yêu cầu trước của anh, anh đợi vài giây nhé." };
            active.add(k);
            try {
              await rm(path.join(omDeliveryDir, `${k}.awaiting.json`), { force: true }).catch(() => {});
              const reply = await createStoryboardDraft(sender, carryTopic, guard);
              return { handled: true, text: reply.text };
            } finally {
              active.delete(k);
            }
          }
          if (unified.activeApp === "mc-video") {
            await clearMcApproval(sender);
            await updateUnifiedSession(state, accountId, sender, {
              activeApp: decision.target_app === "video-factory-ai" ? "video-factory-ai" : null,
              stage: "idle",
              topic: carryTopic,
              handoff: null,
            });
          }
          return;
        }

        if (decision.intent === "general_chat" || (decision.target_app && decision.target_app !== "mc-video")) {
          return;
        }
        if (!decision.target_app && unified.activeApp !== "mc-video") {
          return;
        }

        if (active.has(k)) return { handled: true, text: "Đang xử lý yêu cầu Video Người Dẫn AI trước của anh, anh đợi vài giây nhé." };
        active.add(k);
        try {
          const localAwaiting = await getLocalMcApproval(sender);
          const draftLocation = path.join(deliveryDir, `${k}.storyboard`);

          switch (decision.intent) {
            case "clear_attachments": {
              attached.delete(k);
              await updateUnifiedSession(state, accountId, sender, { images: [], clips: [], recentMessages: [] });
              return { handled: true, text: "🗑️ Đã bỏ ảnh và video đính kèm." };
            }
            case "hold_for_media": {
              return {
                handled: true,
                text: decision.reply_text || "Dạ vâng anh, anh cứ gửi thêm ảnh người dẫn hoặc clip vào đây nhé, em vẫn giữ sẵn kịch bản chờ anh ạ!",
              };
            }
            case "cancel": {
              await clearMcApproval(sender);
              await updateUnifiedSession(state, accountId, sender, {
                activeApp: null,
                stage: "idle",
                draftSummary: "",
                handoff: null,
              });
              return {
                handled: true,
                text: decision.reply_text || "Dạ em đã hủy bản nháp Video Người Dẫn AI hiện tại. Khi nào cần làm video mới anh cứ nhắn em nhé!",
              };
            }
            case "check_status": {
              const reply = await handleStatusOrResend(sender, "status", guard);
              return { handled: true, text: reply.text };
            }
            case "resend_video": {
              const reply = await handleStatusOrResend(sender, "resend", guard);
              return { handled: true, text: reply.text };
            }
            case "approve": {
              const sbId = localAwaiting?.storyboardId ?? (await latest(draftLocation));
              const briefText = localAwaiting?.brief || unified.topic || stripReplyAndMediaTags(event.content);
              if (!sbId && !briefText) {
                return { handled: true, text: "Chưa có kịch bản Video Người Dẫn AI chờ duyệt. Anh gửi chủ đề trước để em lên kịch bản nhé!" };
              }
              const reply = await launchGeneration(
                sender,
                { briefText, scriptText: localAwaiting?.script ?? "", storyboardId: sbId },
                guard
              );
              return { handled: true, text: reply.text };
            }
            case "edit_and_approve": {
              const editNote = decision.edit_instructions || stripReplyAndMediaTags(event.content);
              const baseBrief = localAwaiting?.brief || unified.topic || "";
              if (!baseBrief) {
                const reply = await createStoryboardDraft(sender, editNote, guard);
                return { handled: true, text: reply.text };
              }
              const reply = await launchGeneration(
                sender,
                { briefText: baseBrief, scriptText: "", storyboardId: null, editNote },
                guard
              );
              return { handled: true, text: reply.text };
            }
            case "edit_draft": {
              const editNote = decision.edit_instructions || stripReplyAndMediaTags(event.content);
              const baseBrief = localAwaiting?.brief || unified.topic || "";
              const updatedBrief = baseBrief
                ? `${baseBrief}\nChỉnh sửa kịch bản theo yêu cầu của anh: ${editNote}`
                : editNote;
              const reply = await createStoryboardDraft(sender, updatedBrief, guard);
              return { handled: true, text: reply.text };
            }
            case "create_new": {
              const combinedRecent = unified.recentMessages
                .slice(0, -1)
                .map((m) => m.text)
                .join(". ");
              const rawClean = stripReplyAndMediaTags(event.content);
              const fullBrief = decision.merged_topic || (combinedRecent ? `${combinedRecent}. ${rawClean}` : rawClean);
              const reply = await createStoryboardDraft(sender, fullBrief, guard);
              return { handled: true, text: reply.text };
            }
            default:
              return;
          }
        } finally {
          active.delete(k);
        }
      } catch (error) {
        api.logger.warn(`MC Video AI router error: ${error?.message || error}`);
        const message = error instanceof Error ? error.message.split("\n", 1)[0].slice(0, 260) : "";
        return {
          handled: true,
          text: /^([A-Z][A-Z0-9_]+:|fetch failed|The operation)/.test(message)
            ? "Không kết nối được trình dựng Video Người Dẫn AI cục bộ. Anh thử lại sau nhé."
            : message || "Không xử lý được yêu cầu Video Người Dẫn AI.",
        };
      }
    });
  },
};
