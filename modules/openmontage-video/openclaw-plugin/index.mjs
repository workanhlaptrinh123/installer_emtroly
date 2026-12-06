import { execFile, spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";
import {
  classifyContextualIntent,
  plainVi,
  readUnifiedSession,
  recordInboundTurn,
  shouldConsultAiRouter,
  stripReplyAndMediaTags,
  updateUnifiedSession,
} from "./ai-context-router.mjs";

const execFileAsync = promisify(execFile);

const MIB = 1024 ** 2;
const FILE_LIMIT = 49 * MIB;
const STALE_RUNNING_TTL = 20 * 60 * 1000;
const DELIVERY_TTL = 2 * 60 * 60 * 1000;
const APPROVAL_TTL = 2 * 60 * 60 * 1000;
const PENDING_RE = /^([0-9a-f]{64})\.(om-[a-z0-9_-]{4,36})\.pending$/i;
const tgId = (v) => /^(?:telegram:)?(?:user:|direct:)?([1-9]\d*)$/.exec(String(v ?? "").trim())?.[1];

const HELP_TEXT =
  "🎬 Video Đồ Họa Studio Pro (AI Hiểu Ngữ Cảnh Tự Nhiên · Giọng Piper Quang Huy mặc định · Hậu Kỳ Video Quay Sẵn)\n" +
  "• Tạo mới từ ý tưởng: /videodohoa Tạo video 24s dọc về 5 cách tự động hóa công việc với AI\n" +
  "• Gửi kèm ảnh hoặc nhiều clip quay sẵn rồi nhắn yêu cầu tự nhiên — AI tự gom ngữ cảnh & lên kịch bản duyệt 1 lần\n" +
  "• Có thể nhắn tự nhiên: “A duyệt nhé”, “Rút gọn câu 2 rồi xuất luôn”, “Xong chưa em?”, hoặc “Chuyển kịch bản sang MC Video”\n" +
  "• Giao diện bàn dựng trên máy: bấm nút “Mở” trong Kho ứng dụng (http://127.0.0.1:4750).";

function resolveOwner(ctx, config, accountId) {
  if ((ctx.channelId ?? ctx.channel) !== "telegram" || (ctx.accountId && ctx.accountId !== accountId)) return;
  const sender = tgId(ctx.senderId ?? ctx.from);
  if (!sender || !(config?.commands?.ownerAllowFrom ?? []).some((e) => tgId(e) === sender)) return;
  const routes = [ctx.from, ctx.to, ctx.conversationId].filter(Boolean).map(String);
  if (routes.some((r) => /^(?:-)|:group:|:channel:|:-[0-9]/i.test(r)) || /:telegram:(?:group|channel):/.test(ctx.sessionKey ?? "")) return;
  const direct = /:telegram:direct:([1-9]\d*)(?:$|:)/.exec(ctx.sessionKey ?? "")?.[1];
  if (routes.some((r) => tgId(r) === sender) || direct === sender) return sender;
}

export default {
  id: "openmontage-video",
  name: "Video Đồ Họa Studio",
  register(api) {
    const accountId = api.pluginConfig?.accountId ?? "emtroly";
    const omDir = api.pluginConfig?.openmontageDir ?? fileURLToPath(new URL("..", import.meta.url));
    const stateRoot = api.runtime.state.resolveStateDir();
    const deliveryDir = path.join(stateRoot, "openmontage-video");
    const mcDeliveryDir = path.join(stateRoot, "phongbanai-video");
    const senderKey = (sender) => createHash("sha256").update(`${accountId}:${sender}`).digest("hex");
    const statusPath = (jobId) => path.join(deliveryDir, `${jobId}.status.json`);
    const latestPath = (sender) => path.join(deliveryDir, `${senderKey(sender)}.latest`);
    const pendingPath = (sender, jobId) => path.join(deliveryDir, `${senderKey(sender)}.${jobId}.pending`);
    const awaitingPath = (sender) => path.join(deliveryDir, `${senderKey(sender)}.awaiting.json`);

    function activeConfig() {
      const cfg = api.runtime.config.current();
      const tg = cfg?.channels?.telegram;
      const entry = cfg?.plugins?.entries?.["openmontage-video"];
      const acc = tg?.accounts?.[accountId];
      if (!tg || (tg.accounts && !acc) || cfg?.plugins?.enabled === false || entry?.enabled === false || tg.enabled === false || acc?.enabled === false) return;
      return cfg;
    }

    function authorizedOwners(cfg) {
      const tg = cfg?.channels?.telegram;
      const acc = tg?.accounts?.[accountId];
      const allow = acc?.allowFrom ?? tg?.allowFrom ?? [];
      const isAllowlist = (acc?.dmPolicy ?? tg?.dmPolicy) === "allowlist";
      return (cfg?.commands?.ownerAllowFrom ?? [])
        .map(tgId)
        .filter((id) => id && (!isAllowlist || allow.some((v) => v === "*" || tgId(v) === id)));
    }

    async function readJsonSafe(file) {
      try {
        return JSON.parse((await readFile(file, "utf8")).replace(/^\uFEFF/, ""));
      } catch {
        return null;
      }
    }

    async function getLocalAwaiting(sender) {
      const local = await readJsonSafe(awaitingPath(sender));
      if (!local || Date.now() - Number(local.createdAt ?? 0) > APPROVAL_TTL) return null;
      return local;
    }

    async function setOmApproval(sender, info, draftSummary = "") {
      await mkdir(deliveryDir, { recursive: true });
      const now = Date.now();
      await writeFile(awaitingPath(sender), JSON.stringify({ ...info, createdAt: now }, null, 2), { mode: 0o600 });
      await updateUnifiedSession(stateRoot, accountId, sender, {
        activeApp: "openmontage-video",
        stage: "awaiting_approval",
        jobId: info.jobId || "",
        topic: info.prompt || "",
        draftSummary: String(draftSummary || "").slice(0, 1400),
        handoff: null,
      });
    }

    async function clearOmApproval(sender) {
      await rm(awaitingPath(sender), { force: true }).catch(() => {});
    }

    async function deliverJob(sender, jobId, serviceSignal) {
      const signal = AbortSignal.any([serviceSignal, AbortSignal.timeout(120_000)]);
      const guard = () => {
        signal.throwIfAborted();
        const cfg = activeConfig();
        if (!authorizedOwners(cfg).includes(sender)) throw new Error("Telegram OpenMontage delivery unauthorized");
        return cfg;
      };
      guard();
      const st = await readJsonSafe(statusPath(jobId));
      if (!st || st.state === "running") return false;

      let text;
      let asset;
      let buf;
      if (st.state === "failed") {
        const cleanErr = String(st.error ?? "Lỗi không xác định").replace(/\\/g, "/").slice(0, 240);
        text = `❌ Không dựng được video Studio Pro: ${cleanErr}`;
      } else if (st.state === "done" && st.mp4_path) {
        const rawBuf = await readFile(st.mp4_path);
        if (rawBuf.length > FILE_LIMIT) {
          text = `Video Đồ Họa Studio đã xong nhưng vượt giới hạn 49 MB của Telegram (${st.mp4_path}).`;
        } else {
          buf = rawBuf;
          const modeLabel = st.mode === "footage_montage" ? "Hậu kỳ Video Quay Sẵn" : `${st.scene_count ?? 5} cảnh Studio Pro`;
          const voiceInfo = st.voice ? ` · ${st.voice}` : "";
          text = `✅ Video Đồ Họa Studio (${modeLabel} · ${st.resolution ?? "1080p"} · ${st.duration_seconds ?? 18}s${voiceInfo}) của anh đã xong.`;
        }
      } else {
        return false;
      }

      try {
        if (st.state === "done" && buf) {
          guard();
          asset = await api.runtime.channel.media.saveMediaBuffer(
            buf,
            "video/mp4",
            "outbound",
            FILE_LIMIT,
            `${jobId}.mp4`,
            undefined,
            { assertCommitAllowed: guard }
          );
        }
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
        if (!confirmed?.messageId) throw new Error("Telegram OpenMontage delivery not confirmed");
        await updateUnifiedSession(stateRoot, accountId, sender, {
          activeApp: "openmontage-video",
          stage: st.state === "done" ? "done" : "idle",
          jobId,
        }).catch(() => {});
        return true;
      } catch (adapterErr) {
        guard();
        const outDir = path.join(stateRoot, "media", "outbound");
        await mkdir(outDir, { recursive: true });
        let stagedMedia = "";
        if (st.state === "done" && buf) {
          stagedMedia = path.join(outDir, `${jobId}.mp4`);
          await writeFile(stagedMedia, buf);
        }
        const cliArgs = ["message", "send", "--channel", "telegram", "--account", accountId, "--target", String(sender), "--message", text, "--json"];
        if (stagedMedia) cliArgs.push("--media", stagedMedia);

        const winLauncher = path.join(stateRoot, "openclaw-instance.ps1");
        let stdout = "";
        if (process.platform === "win32") {
          const psExe = path.join(process.env.SystemRoot || "C:\\Windows", "System32\\WindowsPowerShell\\v1.0\\powershell.exe");
          ({ stdout } = await execFileAsync(
            psExe,
            ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", winLauncher, ...cliArgs],
            { cwd: stateRoot, timeout: 90_000, windowsHide: true, maxBuffer: 4 * MIB }
          ));
        } else {
          const ocBin = path.join(process.env.HOME || "", ".local/bin/openclaw");
          ({ stdout } = await execFileAsync(
            ocBin,
            cliArgs,
            {
              cwd: stateRoot,
              env: { ...process.env, OPENCLAW_STATE_DIR: stateRoot, OPENCLAW_CONFIG_PATH: path.join(stateRoot, "openclaw.json") },
              timeout: 90_000,
              maxBuffer: 4 * MIB,
            }
          ));
        }
        const startIdx = stdout.indexOf("{");
        const parsed = startIdx >= 0 ? JSON.parse(stdout.slice(startIdx)) : {};
        if (!(parsed?.messageId || parsed?.payload?.messageId)) {
          throw adapterErr;
        }
        await updateUnifiedSession(stateRoot, accountId, sender, {
          activeApp: "openmontage-video",
          stage: st.state === "done" ? "done" : "idle",
          jobId,
        }).catch(() => {});
        return true;
      }
    }

    api.registerService({
      id: "openmontage-video-delivery",
      apiVersion: 2,
      start({ scheduler }) {
        const retryAfter = new Map();
        scheduler.schedule({
          id: "openmontage-ready",
          delayMs: 4000,
          everyMs: 5000,
          async run() {
            const entries = await readdir(deliveryDir, { withFileTypes: true }).catch(() => []);
            const ownersMap = new Map(authorizedOwners(activeConfig()).map((id) => [senderKey(id), id]));
            for (const entry of entries) {
              if (scheduler.signal.aborted) return;
              const m = entry.isFile() && PENDING_RE.exec(entry.name);
              if (!m || Date.now() < (retryAfter.get(entry.name) ?? 0)) continue;
              const [fname, hash, jobId] = m;
              const sender = ownersMap.get(hash);
              const fullPath = path.join(deliveryDir, fname);
              try {
                const meta = await stat(fullPath);
                if (Date.now() - meta.mtimeMs > DELIVERY_TTL || (sender && (await deliverJob(sender, jobId, scheduler.signal)))) {
                  await rm(fullPath, { force: true });
                  retryAfter.delete(fname);
                }
              } catch (err) {
                retryAfter.set(fname, Date.now() + 30_000);
                api.logger?.warn?.(`OpenMontage delivery retry (${err?.message || err})`);
              }
            }
          },
        });
      },
    });

    api.on("message_received", (event, ctx) => {
      if (event.mediaStagingPending) return;
      const cfg = activeConfig();
      const sender = resolveOwner(
        { ...ctx, senderId: event.senderId ?? ctx.senderId, from: event.from, sessionKey: event.sessionKey ?? ctx.sessionKey },
        cfg,
        accountId
      );
      if (!sender) return;
      const videos = (event.media ?? [])
        .filter(
          (m) =>
            typeof m?.path === "string" &&
            (m.kind === "video" || String(m.contentType ?? "").startsWith("video/") || /\.(?:mp4|mov|mkv|webm|m4v|avi)$/i.test(m.path))
        )
        .map((m) => m.path);
      const images = (event.media ?? [])
        .filter(
          (m) =>
            typeof m?.path === "string" &&
            (m.kind === "image" || String(m.contentType ?? "").startsWith("image/") || /\.(?:jpe?g|png|webp|bmp)$/i.test(m.path))
        )
        .map((m) => m.path);

      recordInboundTurn(stateRoot, accountId, sender, {
        text: event.content ?? "",
        images,
        clips: videos,
      }).catch(() => {});
    });

    async function ensureRunnerPaths() {
      const pyBin = path.join(omDir, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
      const runnerScript = path.join(omDir, "studio", "telegram_studio_render.py");
      await Promise.all([access(pyBin), access(runnerScript)]).catch(() => {
        throw new Error("Chưa cài đặt đầy đủ Video Đồ Họa Studio trong Kho ứng dụng.");
      });
      return { pyBin, runnerScript };
    }

    async function checkNotBusy(sender) {
      const lastJob = await readFile(latestPath(sender), "utf8").then((v) => v.trim()).catch(() => "");
      if (!lastJob) return null;
      const prevStPath = statusPath(lastJob);
      const prev = await readJsonSafe(prevStPath);
      if (prev?.state === "running") {
        const stMeta = await stat(prevStPath).catch(() => null);
        if (stMeta && Date.now() - stMeta.mtimeMs < STALE_RUNNING_TTL) {
          return `⏳ Bản dựng Video Đồ Họa Studio (${prev.stage ?? "kết xuất"}) vẫn đang chạy. Xong em gửi MP4 thẳng vào đây nhé!`;
        }
      }
      return null;
    }

    async function buildDraftResponse(sender, promptText, clipsToUse, imagesToUse, existingJobId = "") {
      const busyMsg = await checkNotBusy(sender);
      if (busyMsg) return { text: busyMsg };
      const { pyBin, runnerScript } = await ensureRunnerPaths();
      const draftJobId = existingJobId || `om-${randomUUID().replace(/-/g, "").slice(0, 12)}`;
      const args = ["-X", "utf8", runnerScript, "--om-root", omDir, "--job-id", draftJobId, "--prompt", promptText, "--plan-only"];
      if (clipsToUse.length) args.push("--clips", ...clipsToUse);
      if (imagesToUse.length) args.push("--images", ...imagesToUse);
      const { stdout } = await execFileAsync(
        pyBin,
        args,
        { cwd: omDir, timeout: 120_000, windowsHide: true, maxBuffer: 6 * MIB }
      );
      const firstBrace = stdout.indexOf("{");
      const lastBrace = stdout.lastIndexOf("}");
      const jsonSlice = firstBrace >= 0 && lastBrace > firstBrace ? stdout.slice(firstBrace, lastBrace + 1) : stdout;
      const parsed = JSON.parse(jsonSlice);
      const formatted = parsed.formatted_script || "📝 Đã soạn kịch bản Studio Pro. Anh nhắn duyệt tự nhiên để em bắt đầu dựng video nhé!";
      await setOmApproval(
        sender,
        { jobId: draftJobId, prompt: promptText, clips: clipsToUse, images: imagesToUse },
        formatted
      );
      return { text: formatted };
    }

    async function launchApprovedRender(sender, awaitingInfo, editNote = "") {
      const busyMsg = await checkNotBusy(sender);
      if (busyMsg) return { text: busyMsg };
      const { pyBin, runnerScript } = await ensureRunnerPaths();
      const jobId = awaitingInfo?.jobId || `om-${randomUUID().replace(/-/g, "").slice(0, 12)}`;
      const basePrompt = awaitingInfo?.prompt || "Tạo video đồ họa Studio Pro";
      const approvedPrompt = editNote
        ? `${basePrompt}. Chỉnh sửa bắt buộc theo yêu cầu của anh trước khi kết xuất: ${editNote}`
        : basePrompt;
      const approvedClips = Array.isArray(awaitingInfo?.clips) ? awaitingInfo.clips : [];
      const approvedImages = Array.isArray(awaitingInfo?.images) ? awaitingInfo.images : [];

      await clearOmApproval(sender);
      await mkdir(deliveryDir, { recursive: true });
      const stFile = statusPath(jobId);
      await writeFile(stFile, JSON.stringify({ job_id: jobId, state: "running", stage: "starting" }), { mode: 0o600 });
      await writeFile(latestPath(sender), jobId, { mode: 0o600 });
      await writeFile(pendingPath(sender, jobId), "", { mode: 0o600 });
      await updateUnifiedSession(stateRoot, accountId, sender, {
        activeApp: "openmontage-video",
        stage: "rendering",
        jobId,
        topic: approvedPrompt,
        images: [],
        clips: [],
        recentMessages: [],
        handoff: null,
      });

      const spawnArgs = [
        "-X", "utf8", runnerScript,
        "--om-root", omDir,
        "--job-id", jobId,
        "--prompt", approvedPrompt,
        "--status-file", stFile,
        "--telegram-target", String(sender),
        "--telegram-account", accountId,
        "--openclaw-root", stateRoot,
        "--approved",
      ];
      if (approvedClips.length) spawnArgs.push("--clips", ...approvedClips);
      if (approvedImages.length) spawnArgs.push("--images", ...approvedImages);
      const proc = spawn(pyBin, spawnArgs, {
        cwd: omDir,
        stdio: "ignore",
        windowsHide: true,
        detached: true,
      });
      proc.unref();

      if (editNote) {
        return {
          text: "🎬 Đã ghi nhận chỉnh sửa và chốt duyệt luôn! Em đang cập nhật kịch bản & sản xuất ngay Video Đồ Họa Studio Pro (Giọng Piper Quang Huy · Ảnh & B-Roll · Nhạc nền & SFX Full HD), xong em gửi MP4 thẳng vào đây nhé.",
        };
      }
      return {
        text: "🎬 Đã nhận lệnh duyệt! Em bắt đầu sản xuất Video Đồ Họa Studio Pro (Đa cảnh chuyển động · Giọng Piper Quang Huy · Ảnh & B-Roll · Nhạc nền & SFX Full HD). Hoàn tất em gửi MP4 thẳng vào đây nhé.",
      };
    }

    async function buildStatusReply(sender) {
      const lastJob = await readFile(latestPath(sender), "utf8").then((v) => v.trim()).catch(() => "");
      if (!lastJob) return { text: "Chưa có bản dựng Video Đồ Họa Studio nào đang chạy. Anh gửi chủ đề hoặc /videodohoa nhé!" };
      const st = await readJsonSafe(statusPath(lastJob));
      if (!st) return { text: "⏳ Em đang khởi tạo bản dựng Video Đồ Họa Studio..." };
      if (st.state === "running") {
        const stageMap = {
          starting: "khởi tạo dự án",
          planning: "biên tập phân cảnh",
          "analyzing-footage": "phân tích & cắt khoảng lặng clip",
          "stitching-footage": "ghép mượt các clip",
          "enhancing-overlays": "chèn B-Roll & thẻ đồ họa",
          "voice-and-visuals": "thu giọng Quang Huy & chuẩn bị hình ảnh/B-Roll",
          "sound-design": "hòa âm nhạc nền & hiệu ứng SFX",
          render: "kết xuất MP4 Full HD",
        };
        return { text: `⏳ Video Đồ Họa Studio đang xử lý bước: ${stageMap[st.stage] || st.stage || "kết xuất"} — hoàn tất em gửi MP4 ngay cho anh nhé!` };
      }
      if (st.state === "failed") return { text: `❌ Bản dựng gặp lỗi: ${st.error ?? ""}` };
      await updateUnifiedSession(stateRoot, accountId, sender, { activeApp: "openmontage-video", stage: "done", jobId: lastJob }).catch(() => {});
      return { text: "✅ Video Đồ Họa Studio đã hoàn tất rồi anh! Anh nhắn “Gửi lại video” nếu muốn em gửi lại file MP4 nhé." };
    }

    async function buildResendReply(sender) {
      const lastJob = await readFile(latestPath(sender), "utf8").then((v) => v.trim()).catch(() => "");
      if (!lastJob) return { text: "Chưa có video nào để gửi lại anh ạ." };
      const st = await readJsonSafe(statusPath(lastJob));
      if (st?.state === "done" && st.mp4_path) {
        deliverJob(sender, lastJob, AbortSignal.timeout(120_000)).catch(() => {});
        return { text: "Em đang gửi lại MP4 Video Đồ Họa Studio vào đây cho anh nhé!" };
      }
      await writeFile(pendingPath(sender, lastJob), "", { mode: 0o600 });
      return { text: "Em đang gửi lại MP4 Video Đồ Họa Studio vào đây cho anh nhé!" };
    }

    async function handleSlashCommand(sender, rawArgs) {
      try {
        await mkdir(deliveryDir, { recursive: true });
        const unified = await readUnifiedSession(stateRoot, accountId, sender);
        const clips = unified.clips.map((x) => x.path);
        const images = unified.images.map((x) => x.path);
        let prompt = stripReplyAndMediaTags(rawArgs);

        if (!prompt) {
          const combinedRecent = unified.recentMessages.map((m) => m.text).join(". ").trim();
          if (combinedRecent) {
            prompt = combinedRecent;
          } else if (unified.topic) {
            prompt = unified.topic;
          } else if (clips.length > 0) {
            prompt = "Biên tập và ghép nối video quay sẵn chuyên nghiệp";
          } else if (images.length > 0) {
            prompt = "Tạo video kỷ niệm ấn tượng từ hình ảnh đính kèm";
          } else {
            return { text: HELP_TEXT };
          }
        }

        const norm = plainVi(prompt);
        if (/^(?:xoa|bo)\s+(?:video|clip|anh|hinh|tep)/.test(norm)) {
          await updateUnifiedSession(stateRoot, accountId, sender, { images: [], clips: [], recentMessages: [] });
          return { text: "🗑️ Đã xóa danh sách ảnh và clip đính kèm trước đó." };
        }

        const localAwaiting = await getLocalAwaiting(sender);
        if (localAwaiting && /^(?:duyet|ok|oke|okay|dong y|chot)[!.?\s]*$/.test(norm)) {
          return launchApprovedRender(sender, localAwaiting);
        }

        // Clear MC Video awaiting if user explicitly switched via /videodohoa
        await rm(path.join(mcDeliveryDir, `${senderKey(sender)}.awaiting.json`), { force: true }).catch(() => {});
        return await buildDraftResponse(sender, prompt, clips, images);
      } catch (err) {
        api.logger?.error?.(`Video Do Hoa Studio slash error: ${err?.stack || err}`);
        return { text: `❌ Không xử lý được yêu cầu Video Đồ Họa Studio: ${String(err?.stderr || err?.message || err).trim().slice(0, 240)}` };
      }
    }

    for (const cmdName of ["openmontage", "videodohoa"]) {
      api.registerCommand({
        name: cmdName,
        description: "Tạo video đồ họa Studio Pro đa cảnh hoặc biên tập ghép nối video quay sẵn Full HD",
        channels: ["telegram"],
        requireAuth: true,
        requiredScopes: ["operator.admin"],
        exposeSenderIsOwner: true,
        acceptsArgs: true,
        async handler(ctx) {
          const sender = resolveOwner(ctx, ctx.config, accountId);
          if (!sender || ctx.isAuthorizedSender !== true || ctx.senderIsOwner === false) {
            return { text: `Lệnh /${cmdName} chỉ dùng trong chat riêng của chủ bot Telegram.` };
          }
          return handleSlashCommand(sender, ctx.args ?? "");
        },
      });
    }

    api.on("before_dispatch", async (event, ctx) => {
      if (ctx.channelId !== "telegram" || ctx.accountId !== accountId || event.isGroup !== false || typeof event.content !== "string") return;
      const cfg = activeConfig();
      const sender = resolveOwner(ctx, cfg, accountId);
      if (!sender || !authorizedOwners(cfg).includes(sender)) return;

      try {
        const unified = await readUnifiedSession(stateRoot, accountId, sender);
        if (!shouldConsultAiRouter(event.content, unified)) return;

        const decision = await classifyContextualIntent({
          stateRoot,
          appEnvDir: omDir,
          accountId,
          sender,
          userMessage: event.content,
          unifiedSession: unified,
        });

        // 1. Handle cross-app switching cleanly
        if (decision.intent === "switch_app") {
          const carryTopic = decision.merged_topic || unified.topic || stripReplyAndMediaTags(event.content);
          if (decision.target_app === "openmontage-video") {
            await rm(path.join(mcDeliveryDir, `${senderKey(sender)}.awaiting.json`), { force: true }).catch(() => {});
            const reply = await buildDraftResponse(
              sender,
              carryTopic,
              unified.clips.map((x) => x.path),
              unified.images.map((x) => x.path)
            );
            return { handled: true, text: reply.text };
          }
          if (unified.activeApp === "openmontage-video") {
            await clearOmApproval(sender);
            await updateUnifiedSession(stateRoot, accountId, sender, {
              activeApp: decision.target_app === "video-factory-ai" ? "video-factory-ai" : null,
              stage: "idle",
              topic: carryTopic,
              handoff: decision.target_app
                ? { targetApp: decision.target_app, prompt: carryTopic, ts: Date.now() }
                : null,
            });
          }
          return;
        }

        // 2. Pass through if this intent targets another app or unrelated general chat
        if (decision.intent === "general_chat" || (decision.target_app && decision.target_app !== "openmontage-video")) {
          return;
        }
        if (!decision.target_app && unified.activeApp !== "openmontage-video") {
          return;
        }

        const localAwaiting = await getLocalAwaiting(sender);

        switch (decision.intent) {
          case "clear_attachments": {
            await updateUnifiedSession(stateRoot, accountId, sender, { images: [], clips: [], recentMessages: [] });
            return { handled: true, text: "🗑️ Đã xóa danh sách ảnh và clip đính kèm trước đó." };
          }
          case "hold_for_media": {
            return {
              handled: true,
              text: decision.reply_text || "Dạ vâng anh, anh cứ gửi thêm ảnh hoặc video vào đây nhé, em vẫn giữ sẵn kịch bản chờ anh ạ!",
            };
          }
          case "cancel": {
            await clearOmApproval(sender);
            await updateUnifiedSession(stateRoot, accountId, sender, {
              activeApp: null,
              stage: "idle",
              draftSummary: "",
              handoff: null,
            });
            return {
              handled: true,
              text: decision.reply_text || "Dạ em đã hủy bản nháp Video Đồ Họa Studio hiện tại. Khi nào cần làm video mới anh cứ nhắn em nhé!",
            };
          }
          case "check_status": {
            const reply = await buildStatusReply(sender);
            return { handled: true, text: reply.text };
          }
          case "resend_video": {
            const reply = await buildResendReply(sender);
            return { handled: true, text: reply.text };
          }
          case "approve": {
            if (!localAwaiting) {
              const fallbackTopic = unified.topic || stripReplyAndMediaTags(event.content);
              const reply = await buildDraftResponse(
                sender,
                fallbackTopic,
                unified.clips.map((x) => x.path),
                unified.images.map((x) => x.path)
              );
              return { handled: true, text: reply.text };
            }
            const reply = await launchApprovedRender(sender, localAwaiting);
            return { handled: true, text: reply.text };
          }
          case "edit_and_approve": {
            const editNote = decision.edit_instructions || stripReplyAndMediaTags(event.content);
            if (!localAwaiting) {
              const reply = await buildDraftResponse(
                sender,
                editNote,
                unified.clips.map((x) => x.path),
                unified.images.map((x) => x.path)
              );
              return { handled: true, text: reply.text };
            }
            const reply = await launchApprovedRender(sender, localAwaiting, editNote);
            return { handled: true, text: reply.text };
          }
          case "edit_draft": {
            const editNote = decision.edit_instructions || stripReplyAndMediaTags(event.content);
            const basePrompt = localAwaiting?.prompt || unified.topic || "";
            const nextPrompt = basePrompt ? `${basePrompt}. Chỉnh sửa kịch bản theo yêu cầu của anh: ${editNote}` : editNote;
            const clips = localAwaiting?.clips?.length ? localAwaiting.clips : unified.clips.map((x) => x.path);
            const images = localAwaiting?.images?.length ? localAwaiting.images : unified.images.map((x) => x.path);
            const reply = await buildDraftResponse(sender, nextPrompt, clips, images, localAwaiting?.jobId);
            return { handled: true, text: reply.text };
          }
          case "create_new": {
            const combinedRecent = unified.recentMessages
              .slice(0, -1)
              .map((m) => m.text)
              .join(". ");
            const rawClean = stripReplyAndMediaTags(event.content);
            const fullTopic = decision.merged_topic || (combinedRecent ? `${combinedRecent}. ${rawClean}` : rawClean);
            const reply = await buildDraftResponse(
              sender,
              fullTopic,
              unified.clips.map((x) => x.path),
              unified.images.map((x) => x.path)
            );
            return { handled: true, text: reply.text };
          }
          default:
            return;
        }
      } catch (err) {
        api.logger?.error?.(`Video Do Hoa Studio AI router error: ${err?.stack || err}`);
        return {
          handled: true,
          text: `❌ Không xử lý được yêu cầu Video Đồ Họa Studio: ${String(err?.stderr || err?.message || err).trim().slice(0, 240)}`,
        };
      }
    });
  },
};
