import { execFile, spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { access, mkdir, readFile, readdir, rm, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import { promisify } from "node:util";
import { fileURLToPath } from "node:url";

const execFileAsync = promisify(execFile);

const MIB = 1024 ** 2;
const FILE_LIMIT = 49 * MIB;
const ATTACH_TTL = 45 * 60 * 1000;
const DELIVERY_TTL = 2 * 60 * 60 * 1000;
const APPROVAL_TTL = 2 * 60 * 60 * 1000;
const PENDING_RE = /^([0-9a-f]{64})\.(om-[a-z0-9_-]{4,36})\.pending$/i;
const tgId = (v) => /^(?:telegram:)?(?:user:|direct:)?([1-9]\d*)$/.exec(String(v ?? "").trim())?.[1];

const plain = (s) =>
  String(s ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .replace(/\s+/g, " ")
    .trim();

const MENTIONS_STUDIO_GRAPHICS = /\b(?:open\s*montage(?:inc)?|video\s+do\s+hoa(?:\s+studio)?|do\s+hoa\s+studio)\b/;
const OTHER_VIDEO_APPS = /\b(?:video\s+ngan(?:\s+ai)?|xuong video(?: ai)?|video[\s-]*factory|video\s+nguoi\s+dan(?:\s+ai)?|mc[\s-]*video|video\s+mc|tao-video-reel)\b/;
const STATUS_RE = /\b(?:xong chua|tien do|den dau|trang thai)\b/;
const RESEND_RE = /\b(?:gui lai|xin lai)\b/;
const APPROVE_RE = /^(?:(?:anh|toi|minh|uh|uk|u|da|vang)[,\s]+)*(?:duyet|ok|oke|okay|dong y|chot|lam di|dung di|lam luon|dung luon|bat dau(?: lam| dung)?|trien khai|tien hanh)(?:\s+(?:kich ban|ban dung|video(?:\s+do\s+hoa(?:\s+studio)?)?|open\s*montage(?:inc)?|ngay|luon|di|em|nhe|nha))*[!.?\s]*$/;
const EDIT_DRAFT_RE = /\b(?:sua|doi|thay|rut gon|ngan hon|dai hon|them|bo|chinh|canh\s*\d+|buoc\s*\d+|cau\s*\d+|doan\s*\d+)\b/;

const HELP_TEXT =
  "🎬 Video Đồ Họa Studio Pro (Đa cảnh chuyển động · Giọng Piper Quang Huy mặc định · Hậu Kỳ Video Quay Sẵn)\n" +
  "• Tạo mới từ ý tưởng: /videodohoa Tạo video 24s dọc về 5 cách tự động hóa công việc với AI\n" +
  "• Dựng & ghép video quay sẵn: /videodohoa Ghép video \"D:\\QuaySan\\clip1.mp4\" \"D:\\QuaySan\\clip2.mp4\" dọc (tự cắt khoảng lặng, bỏ câu nói vấp, chèn B-Roll & phụ đề)\n" +
  "• Mở giao diện bàn dựng tiếng Việt trên máy: bấm nút “Mở” trong Kho ứng dụng (http://127.0.0.1:4750)\n" +
  "• Hỏi “Tiến độ Video Đồ Họa Studio” hoặc “Gửi lại Video Đồ Họa Studio” bất kỳ lúc nào.";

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
    const sharedApprovalFile = path.join(stateRoot, "pending-video-approval.json");
    const attachedClips = new Map();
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
        return JSON.parse(await readFile(file, "utf8"));
      } catch {
        return null;
      }
    }

    async function getActiveOmApproval(sender) {
      const [shared, local] = await Promise.all([readJsonSafe(sharedApprovalFile), readJsonSafe(awaitingPath(sender))]);
      if (!local || Date.now() - (local.createdAt ?? 0) > APPROVAL_TTL) return null;
      if (shared && shared.app && shared.app !== "openmontage-video" && (shared.updatedAt ?? 0) > (local.createdAt ?? 0)) return null;
      return local;
    }

    async function setOmApproval(sender, info) {
      await mkdir(deliveryDir, { recursive: true });
      const now = Date.now();
      await writeFile(awaitingPath(sender), JSON.stringify({ ...info, createdAt: now }, null, 2), { mode: 0o600 });
      await writeFile(sharedApprovalFile, JSON.stringify({ app: "openmontage-video", sender, updatedAt: now }, null, 2), { mode: 0o600 }).catch(() => {});
    }

    async function clearOmApproval(sender) {
      await rm(awaitingPath(sender), { force: true }).catch(() => {});
      const shared = await readJsonSafe(sharedApprovalFile);
      if (shared?.app === "openmontage-video") await rm(sharedApprovalFile, { force: true }).catch(() => {});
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
        text = `Không dựng được video Studio Pro: ${String(st.error ?? "Lỗi không xác định").slice(0, 220)}`;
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
        return true;
      } catch (adapterErr) {
        // Fallback for OpenClaw 2026.12+ untrusted local-path plugins: deliver via official instance CLI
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
      const videos = (event.media ?? []).filter(
        (m) => typeof m?.path === "string" && (m.kind === "video" || String(m.contentType ?? "").startsWith("video/"))
      );
      if (!videos.length) return;
      const k = senderKey(sender);
      const prev = (attachedClips.get(k) ?? []).filter((item) => item.expires > Date.now());
      const next = [...prev, ...videos.map((v) => ({ path: v.path, expires: Date.now() + ATTACH_TTL }))].slice(-8);
      attachedClips.set(k, next);
    });

    async function handleRequest(sender, rawText) {
      await mkdir(deliveryDir, { recursive: true });
      const trimmed = String(rawText ?? "").trim();
      if (!trimmed) return { text: HELP_TEXT };

      const norm = plain(trimmed);
      const sKey = senderKey(sender);
      if (/^(?:xoa|bo)\s+(?:video|clip|tep)/.test(norm)) {
        attachedClips.delete(sKey);
        return { text: "🗑️ Đã xóa danh sách các clip quay sẵn đính kèm trước đó." };
      }
      const recentStagedClips = (attachedClips.get(sKey) ?? []).filter((x) => x.expires > Date.now()).map((x) => x.path);
      const lastJob = await readFile(latestPath(sender), "utf8").then((v) => v.trim()).catch(() => "");

      if (STATUS_RE.test(norm)) {
        if (!lastJob) return { text: "Chưa có yêu cầu Video Đồ Họa Studio nào. Anh nhắn: /videodohoa [chủ đề] nhé." };
        const st = await readJsonSafe(statusPath(lastJob));
        if (!st) return { text: "Đang khởi tạo bản dựng Video Đồ Họa Studio..." };
        if (st.state === "running") return { text: `⏳ Video Đồ Họa Studio đang xử lý bước: ${st.stage ?? "kết xuất"} — xong em gửi MP4 ngay.` };
        if (st.state === "failed") return { text: `❌ Bản dựng gặp lỗi: ${st.error ?? ""}` };
        return { text: "✅ Video Đồ Họa Studio đã hoàn tất. Nhắn “Gửi lại Video Đồ Họa Studio” nếu anh muốn nhận lại MP4." };
      }

      if (RESEND_RE.test(norm)) {
        if (!lastJob) return { text: "Chưa có video nào để gửi lại." };
        const st = await readJsonSafe(statusPath(lastJob));
        if (st?.state === "done" && st.mp4_path) {
          deliverJob(sender, lastJob, AbortSignal.timeout(120_000)).catch(() => {});
          return { text: "Em đang gửi lại MP4 Video Đồ Họa Studio vào đây nhé." };
        }
        await writeFile(pendingPath(sender, lastJob), "", { mode: 0o600 });
        return { text: "Em đang gửi lại MP4 Video Đồ Họa Studio vào đây nhé." };
      }

      if (lastJob) {
        const prev = await readJsonSafe(statusPath(lastJob));
        if (prev?.state === "running") {
          return { text: "⏳ Bản dựng trước đang kết xuất. Anh đợi ít giây hoặc hỏi “Tiến độ Video Đồ Họa Studio” nhé." };
        }
      }

      const pyBin = path.join(omDir, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
      const runnerScript = path.join(omDir, "studio", "telegram_studio_render.py");
      await Promise.all([access(pyBin), access(runnerScript)]).catch(() => {
        throw new Error("Chưa cài đặt đầy đủ Video Đồ Họa Studio trong Kho ứng dụng.");
      });

      const awaiting = await getActiveOmApproval(sender);
      const isApprove = !!awaiting && APPROVE_RE.test(norm);

      if (!isApprove) {
        const effectivePrompt =
          awaiting && EDIT_DRAFT_RE.test(norm) && !MENTIONS_STUDIO_GRAPHICS.test(norm)
            ? `${awaiting.prompt}. Chỉnh sửa kịch bản theo yêu cầu của anh: ${trimmed}`
            : trimmed;
        const clipsToUse = awaiting?.clips?.length ? awaiting.clips : recentStagedClips;
        const draftJobId = awaiting?.jobId ?? `om-${randomUUID().replace(/-/g, "").slice(0, 12)}`;
        const args = ["-X", "utf8", runnerScript, "--om-root", omDir, "--job-id", draftJobId, "--prompt", effectivePrompt, "--plan-only"];
        if (clipsToUse.length) args.push("--clips", ...clipsToUse);
        const { stdout } = await execFileAsync(
          pyBin,
          args,
          { cwd: omDir, timeout: 120_000, windowsHide: true, maxBuffer: 6 * MIB }
        );
        const parsed = JSON.parse(stdout);
        await setOmApproval(sender, { jobId: draftJobId, prompt: effectivePrompt, clips: clipsToUse });
        return { text: parsed.formatted_script || "📝 Đã soạn kịch bản Studio Pro. Anh nhắn “Duyệt” để em bắt đầu dựng video nhé!" };
      }

      const jobId = awaiting.jobId || `om-${randomUUID().replace(/-/g, "").slice(0, 12)}`;
      const approvedPrompt = awaiting.prompt;
      const approvedClips = Array.isArray(awaiting.clips) ? awaiting.clips : [];
      await clearOmApproval(sender);
      attachedClips.delete(sKey);
      const stFile = statusPath(jobId);
      await writeFile(stFile, JSON.stringify({ job_id: jobId, state: "running", stage: "starting" }), { mode: 0o600 });
      await writeFile(latestPath(sender), jobId, { mode: 0o600 });
      await writeFile(pendingPath(sender, jobId), "", { mode: 0o600 });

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
      const proc = spawn(pyBin, spawnArgs, {
        cwd: omDir,
        stdio: "ignore",
        windowsHide: true,
        detached: true,
      });
      proc.unref();

      return {
        text: "🎬 Đã nhận lệnh duyệt! Em bắt đầu sản xuất Video Đồ Họa Studio Pro (Đa cảnh chuyển động · Giọng Piper Quang Huy · Ảnh AI / B-Roll · Nhạc nền & SFX Full HD). Hoàn tất em gửi MP4 thẳng vào đây nhé.",
      };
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
          return handleRequest(sender, ctx.args ?? "");
        },
      });
    }

    api.on("before_dispatch", async (event, ctx) => {
      if (ctx.channelId !== "telegram" || ctx.accountId !== accountId || event.isGroup !== false || typeof event.content !== "string") return;
      const cfg = activeConfig();
      const sender = resolveOwner(ctx, cfg, accountId);
      if (!sender || !authorizedOwners(cfg).includes(sender)) return;
      const norm = plain(event.content);
      const awaiting = await getActiveOmApproval(sender);
      const awaitingFollowUp = !!awaiting && !OTHER_VIDEO_APPS.test(norm) && (APPROVE_RE.test(norm) || EDIT_DRAFT_RE.test(norm));
      if (!MENTIONS_STUDIO_GRAPHICS.test(norm) && !awaitingFollowUp) return;
      const reply = await handleRequest(sender, event.content);
      return { handled: true, text: reply.text };
    });
  },
};
