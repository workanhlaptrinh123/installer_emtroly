import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { readFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import vm from "node:vm";

const asset = process.env.OWNER_QR_ASSET ?? new URL("../assets/index.mjs", import.meta.url);
const source = readFileSync(asset, "utf8");
const ownerId = "123456789";
const coOwnerId = "987654321";
const zaloOwnerId = "84901234567";
const receipt = { payload: { ok: true, chatId: ownerId, messageId: "synthetic-receipt" } };
const suffix = "[state/agent-db] agent database clean-close receipt: synthetic";

function fixture(output = JSON.stringify(receipt), outcomeCode = 0, customConfig = null) {
  const settings = { runtimeRoot: "/mock-state", runtimeHome: "/mock-home", pluginId: "telegram-zalo-owner-login",
    telegramAccount: "fixture", zaloAccount: "default", agentId: "main" };
  const files = new Map();
  const cfgPath = path.join("/mock-state", "openclaw.json");
  files.set(
    cfgPath,
    JSON.stringify(
      customConfig ?? {
        commands: { ownerAllowFrom: [`telegram:${ownerId}`, `telegram:${coOwnerId}`, `zalouser:${zaloOwnerId}`] },
        channels: {
          telegram: { defaultAccount: "fixture", accounts: { fixture: { enabled: true, allowFrom: [ownerId] } } },
          zalouser: { enabled: true, accounts: { default: { enabled: true } } },
        },
        agents: { entries: { main: { tools: { toolsBySender: { "*": { deny: ["group:plugins", "group:runtime"] } } } } } },
      },
    ),
  );
  const events = [];
  let clock = 100000;
  let deliveries = 0;
  let deliveryTimeout;
  let finishLogin;
  const login = {
    closed: false,
    output: `Scan QR image: ${path.join(os.tmpdir(), "openclaw", "openclaw-zalouser-qr-mock.png")}`,
    done: new Promise((resolve) => { finishLogin = resolve; }),
    stop() {
      events.push(this.closed ? "stop-after-close" : "stop-before-close");
      if (!this.closed) {
        this.closed = true;
        finishLogin({ code: -1, output: "" });
      }
    },
  };
  const cliStart = source.indexOf("function cliProcess(");
  const parserStart = source.indexOf("function parseReceipt(");
  assert.ok(cliStart >= 0 && parserStart > cliStart);
  const body = (source.slice(0, cliStart) + "const cliProcess = fakeCliProcess;\n" + source.slice(parserStart))
    .replace(/^import .*;\r?\n/gm, "")
    .replace(/^const settings = .*;$/m, "const settings = fixtureSettings;")
    .replace(/export (?=(?:async )?function)/g, "")
    .replace("export default", "const plugin =");
  const plugin = vm.runInNewContext(
    body +
      "\n({ parseReceipt, loginAndSendQr, resolveAuthorizedTelegramOwner, resolveAuthorizedCrossChannelOwner, authorizedCommandContext, authorizedAnyOwnerCommandContext, applyFiveLayerOwnersToConfig, syncOwnerPermissionsFiveLayers, extractDirectPeerFromSessionKey, plugin });",
    {
      fixtureSettings: settings, path, os, Buffer, process: { pid: 101, platform: "linux", env: {} }, randomUUID: () => "mock-lock",
      Date: Object.assign(function (...a) { return new globalThis.Date(...a); }, { now: () => clock }),
      existsSync: () => false,
      mkdirSync() {}, chmodSync() {}, copyFileSync() {}, rmSync() {},
      renameSync: (src, dst) => { if (files.has(src)) { files.set(dst, files.get(src)); files.delete(src); } },
      mkdtempSync: (prefix) => prefix + "mock",
      lstatSync: () => ({ isSymbolicLink: () => false }),
      statSync: () => ({ size: 40, mtimeMs: 100000 }),
      writeFileSync: (destination, value) => files.set(destination, value),
      readFileSync: (destination) => files.get(destination) ?? Buffer.concat([
        Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), Buffer.alloc(32),
      ]),
      fakeCliProcess(argumentsList, options) {
        if (argumentsList[0] === "channels") return login;
        deliveries += 1;
        deliveryTimeout = options.timeoutMs;
        events.push("delivery");
        return { done: Promise.resolve({ code: 0, output }) };
      },
      setTimeout(callback, delay) {
        clock += delay;
        events.push("wait");
        if (clock >= 101000 && !login.closed) {
          events.push("login-close");
          login.closed = true;
          finishLogin({ code: outcomeCode, output: "" });
        }
        queueMicrotask(callback);
      },
    },
    { filename: String(asset), timeout: 1000 },
  );
  return { ...plugin, files, cfgPath, events, get deliveries() { return deliveries; }, get deliveryTimeout() { return deliveryTimeout; } };
}

for (const [name, output] of [
  ["single JSON", JSON.stringify(receipt)],
  ["pretty JSON", JSON.stringify(receipt, null, 2)],
  ["leading log", "startup log\n" + JSON.stringify(receipt)],
  ["trailing clean-close log", JSON.stringify(receipt) + "\n" + suffix],
  ["pretty JSON between logs", "startup\n" + JSON.stringify(receipt, null, 2) + "\n" + suffix],
  ["CRLF logs", "startup\r\n" + JSON.stringify(receipt, null, 2).replace(/\n/g, "\r\n") + "\r\n" + suffix],
  ["unrelated JSON before receipt", "{\"level\":\"info\"}\n" + JSON.stringify(receipt) + "\n" + suffix],
  ["malformed JSON line before receipt", "{not-json}\n" + JSON.stringify(receipt) + "\n" + suffix],
  ["top-level receipt", JSON.stringify(receipt.payload) + "\n" + suffix],
  ["wrong chat followed by valid receipt", JSON.stringify({ payload: { ...receipt.payload, chatId: "987654321" } }) + "\n" + JSON.stringify(receipt)],
]) {
  test("receipt accepts " + name, () => {
    assert.equal(fixture().parseReceipt(output, ownerId), "synthetic-receipt");
  });
}

for (const [name, output] of [
  ["wrong chat", JSON.stringify({ payload: { ...receipt.payload, chatId: "987654321" } })],
  ["missing message ID", JSON.stringify({ payload: { ok: true, chatId: ownerId } })],
  ["negative ack", JSON.stringify({ payload: { ...receipt.payload, ok: false } })],
  ["truncated JSON", JSON.stringify(receipt).slice(0, -1)],
  ["logs only", suffix],
]) {
  test("receipt rejects " + name, () => {
    assert.throws(() => fixture().parseReceipt(output, ownerId), /biên nhận/);
  });
}

test("trailing logs preserve confirmed receipt, 60-second delivery timeout and one send", async () => {
  const mock = fixture(JSON.stringify(receipt) + "\n" + suffix);
  const result = await mock.loginAndSendQr(ownerId, () => {});
  assert.equal(result.status, "login_completed");
  assert.equal(result.telegramMessageId, "synthetic-receipt");
  assert.equal(mock.deliveries, 1);
  assert.equal(mock.deliveryTimeout, 60000);
  assert.ok(mock.events.includes("login-close"));
  assert.ok(!mock.events.includes("stop-before-close"));
});

for (const outcomeCode of [0, 1]) {
  test("unreadable receipt keeps login alive until exit " + outcomeCode + " without retry or delivery claim", async () => {
    const mock = fixture(suffix, outcomeCode);
    const result = await mock.loginAndSendQr(ownerId, () => {});
    assert.equal(result.status, "qr_delivery_unconfirmed");
    assert.equal(result.qrSent, null);
    assert.equal(result.loginCompleted, outcomeCode === 0);
    assert.equal(result.telegramMessageId, undefined);
    assert.equal(mock.deliveries, 1);
    assert.ok(mock.events.indexOf("wait") > mock.events.indexOf("delivery"));
    assert.ok(mock.events.indexOf("stop-after-close") > mock.events.indexOf("login-close"));
    assert.ok(!mock.events.includes("stop-before-close"));
  });
}

test("registration exposes owner-gated QR + owner-grant tools and zaloqr/addowner commands", () => {
  const mock = fixture();
  const tools = [];
  const commands = [];
  mock.plugin.register({
    registerTool(value) { tools.push(value); },
    registerCommand(value) { commands.push(value); },
  });
  const qrTool = tools[0];
  const grantTool = tools[1];
  const zaloQrCmd = commands.find((c) => c.name === "zaloqr");
  const zaloPairCmd = commands.find((c) => c.name === "zalopair");
  const addOwnerCmd = commands.find((c) => c.name === "addowner");
  assert.ok(zaloQrCmd && zaloQrCmd.requireAuth === true);
  assert.ok(zaloPairCmd && zaloPairCmd.requireAuth === true);
  assert.ok(addOwnerCmd && addOwnerCmd.requireAuth === true);
  assert.equal(qrTool.contextVersion, 2);
  assert.equal(grantTool.contextVersion, 2);
  assert.equal(qrTool.create({ senderIsOwner: false, requesterSenderId: ownerId }), null);
  assert.equal(grantTool.create({ senderIsOwner: false, requesterSenderId: ownerId }), null);
  assert.equal(mock.deliveries, 0);
});

test("all configured Telegram co-owners are recognized across every direct sessionKey format while groups are blocked", () => {
  const mock = fixture();
  for (const sk of [
    "agent:main:main",
    `agent:main:telegram:direct:${coOwnerId}`,
    `agent:main:telegram:fixture:direct:${coOwnerId}`,
    `agent:main:telegram:fixture:dm:${coOwnerId}`,
    `agent:main:telegram:fixture:direct:${coOwnerId}:sim-123`,
  ]) {
    const resolved = mock.resolveAuthorizedTelegramOwner({
      senderIsOwner: true,
      agentId: "main",
      agentChannel: "telegram",
      agentAccountId: "fixture",
      requesterSenderId: coOwnerId,
      sessionKey: sk,
      assertInvocationCurrent() {},
    });
    assert.equal(resolved, coOwnerId, `Expected co-owner authorized for sessionKey=${sk}`);

    const cmdOk = mock.authorizedCommandContext({
      isAuthorizedSender: true,
      senderIsOwner: true,
      senderId: coOwnerId,
      channel: "telegram",
      accountId: "fixture",
      agentId: "main",
      sessionKey: sk,
    });
    assert.equal(cmdOk, true, `Expected /zaloqr authorized for sessionKey=${sk}`);
  }

  // Group and wrong-account sessions must be strictly rejected
  for (const bad of [
    { sessionKey: "agent:main:telegram:fixture:group:-100999888", to: "-100999888" },
    { sessionKey: "agent:main:main", chatType: "group", to: "-100999888" },
    { sessionKey: `agent:main:telegram:otheracc:direct:${coOwnerId}`, agentAccountId: "otheracc" },
  ]) {
    const res = mock.resolveAuthorizedTelegramOwner({
      senderIsOwner: true,
      agentId: "main",
      agentChannel: "telegram",
      agentAccountId: bad.agentAccountId ?? "fixture",
      requesterSenderId: coOwnerId,
      sessionKey: bad.sessionKey,
      to: bad.to,
      chatType: bad.chatType,
      assertInvocationCurrent() {},
    });
    assert.equal(res, "");
  }
});

test("Zalo Personal owner is authorized for cross-channel owner grant and 5-layer sync updates both Telegram and Zalo owners", async () => {
  const mock = fixture();
  const zaloCaller = mock.resolveAuthorizedCrossChannelOwner({
    senderIsOwner: true,
    agentId: "main",
    agentChannel: "zalouser",
    agentAccountId: "default",
    requesterSenderId: zaloOwnerId,
    sessionKey: `agent:main:zalouser:default:direct:${zaloOwnerId}`,
    assertInvocationCurrent() {},
  });
  assert.deepEqual(JSON.parse(JSON.stringify(zaloCaller)), { channel: "zalouser", sender: zaloOwnerId });

  const syncRes = await mock.syncOwnerPermissionsFiveLayers({
    addTelegramIds: ["555666777"],
    addZaloIds: ["84999888777"],
    syncAllowFrom: true,
  });
  assert.equal(syncRes.ok, true);
  const updated = JSON.parse(mock.files.get(mock.cfgPath));
  assert.ok(updated.commands.ownerAllowFrom.includes("telegram:555666777"));
  assert.ok(updated.commands.ownerAllowFrom.includes("zalouser:84999888777"));
  assert.ok(updated.channels.telegram.allowFrom.includes("555666777"));
  assert.ok(updated.channels.telegram.accounts.fixture.allowFrom.includes("555666777"));
  assert.ok(updated.channels.zalouser.allowFrom.includes("84999888777"));
  assert.equal(updated.channels.zalouser.dmPolicy, "pairing");
  assert.equal(updated.channels.zalouser.groupPolicy, "open");
  assert.deepEqual(updated.channels.zalouser.groups["*"], { enabled: true, requireMention: true });
  assert.equal(updated.channels.zalouser.accounts.default.dmPolicy, "pairing");
  assert.equal(updated.channels.zalouser.accounts.default.groupPolicy, "open");
  assert.deepEqual(updated.channels.zalouser.accounts.default.groups["*"], { enabled: true, requireMention: true });
  assert.ok(updated.tools.elevated.allowFrom.telegram.includes("555666777"));
  assert.ok(updated.tools.elevated.allowFrom.zalouser.includes("84999888777"));
  assert.deepEqual(updated.agents.entries.main.tools.toolsBySender["id:555666777"], {});
  assert.deepEqual(updated.agents.entries.main.tools.toolsBySender["channel:telegram:555666777"], {});
  assert.deepEqual(updated.agents.entries.main.tools.toolsBySender["id:84999888777"], {});
  assert.deepEqual(updated.agents.entries.main.tools.toolsBySender["channel:zalouser:84999888777"], {});
  assert.ok(updated.approvals.exec.targets.some((t) => t.to === "555666777" && t.accountId === "fixture"));
  assert.ok(updated.approvals.plugin.targets.some((t) => t.to === "555666777" && t.accountId === "fixture"));
});

const helper = process.env.OWNER_QR_HELPER ?? new URL("../../openclaw-zalo-qr-login/scripts/send_zalo_qr_to_telegram_owner.mjs", import.meta.url);
const helperSource = readFileSync(helper, "utf8");
const helperFunctions = helperSource.slice(helperSource.indexOf("function runOfficialZaloLogin("), helperSource.indexOf("function sendTelegram("));

test("fallback helper extracts receipt between noisy log lines", () => {
  const output = "startup\n" + JSON.stringify({ channel: "telegram", payload: receipt.payload }) + "\n" + suffix;
  const parsed = vm.runInNewContext(helperFunctions + "\nparseTelegramReceipt;", {})(output, ownerId);
  assert.equal(parsed.payload.messageId, "synthetic-receipt");
});

test("fallback helper does not kill CLI for unconfirmed receipt and rejects only after login closes", async () => {
  const child = new EventEmitter();
  child.stdout = new EventEmitter();
  child.stderr = new EventEmitter();
  let kills = 0;
  child.kill = () => { kills += 1; };
  const runLogin = vm.runInNewContext(helperFunctions + "\nrunOfficialZaloLogin;", {
    spawn: () => child, process: { env: {} },
    openClawCommand: (argumentsList) => ({ executable: "mock", args: argumentsList }),
    fs: { existsSync: () => true },
    stripAnsi: (value) => value, sanitizeLoginOutput: () => "synthetic",
    setTimeout() { return 1; }, clearTimeout() {},
  });
  let settled = false;
  const error = Object.assign(new Error("unconfirmed"), { deliveryUnconfirmed: true });
  const pending = runLogin("fixture", 180, () => { throw error; });
  const observed = pending.catch((result) => { settled = true; return result; });
  child.stdout.emit("data", "Scan QR image: /offline/mock.png\nLogin successful.\n");
  await Promise.resolve();
  assert.equal(kills, 0);
  assert.equal(settled, false);
  child.emit("close", 0);
  assert.equal(await observed, error);
  assert.equal(kills, 0);
});
