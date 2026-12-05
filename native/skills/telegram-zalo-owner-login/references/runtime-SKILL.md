---
name: telegram-zalo-owner-login
description: Create and privately deliver a Zalo Personal login QR for any configured Telegram owner/co-owner, and synchronize full 5-layer Owner/Co-owner permissions across Telegram and Zalo Personal via emtroly_owner_grant or /addowner.
---

# Zalo login QR & Cross-Channel Full Owner Access

1. **Zalo QR Login for ALL Telegram Owners/Co-owners**:
   - When ANY configured Telegram owner or co-owner explicitly asks for a Zalo Personal login QR in the bot's private chat (DM), call `telegram_zalo_login_qr` with `confirm: true`.
   - It generates the QR via Gateway RPC, sends the QR image immediately to that exact requesting owner, verifies the Telegram `messageId` receipt, keeps login alive up to 180 seconds, and automatically promotes the connected Zalo Personal account to full 5-layer Owner permissions upon scan.
   - Any configured owner may also run `/zaloqr` or `/zalostatus` directly in Telegram DM.
   - Never use generic `exec` for interactive `channels login`, broadcast QR to other owners, or send QR to a group.

2. **Adding or Synchronizing Co-Owners Directly from Telegram or Zalo DM**:
   - Whenever an existing verified Owner/Co-owner (in Telegram DM or Zalo Personal DM) asks to add/grant a new Owner/Co-owner ID (Telegram or Zalo) or fix incomplete owner permissions, call `emtroly_owner_grant` immediately (`action: "add"`, `telegramOwnerIds: [...]`, `zaloOwnerIds: [...]`), or use `/addowner <ID>` / `/addowner zalo:<ID>`.
   - `emtroly_owner_grant` atomically synchronizes **all 5 required layers** (`commands.ownerAllowFrom`, channel & account `allowFrom`, `agents.entries.main.tools.toolsBySender`, `tools.elevated.allowFrom`, and `execApprovals` + `approvals.exec`/`approvals.plugin`), validates the schema, and hot-reloads `openclaw.json` without losing existing owners.
   - Never edit `allowFrom` alone when granting owner/co-owner status; every owner on Telegram or Zalo must receive all 5 layers.
