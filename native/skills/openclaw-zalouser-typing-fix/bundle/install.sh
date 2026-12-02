#!/usr/bin/env bash
# Version-adaptive installer: Zalo Personal (zalouser) "dang go" typing fix.
# - NO version gate, NO hash gate (hashes are informational only).
# - Finds the file that defines sendZaloTypingEvent by CONTENT, patches by code anchors (zalouser_typing_patch.py),
#   skips builds that are already patched / not affected / fixed upstream, stops with a diagnostic when anchors
#   are missing or ambiguous (never forces).
# - Always backs up (.bak-typingfix-<STAMP>), runs `node --check`, restores on any failure.
# - NEVER restarts the gateway. NEVER touches credentials / state / openclaw.json.
#
# Usage: ./install.sh [--container NAME] [--pkg DIR] [--check-only] [--with-delivery-guard]
#                     [--rollback [STAMP]] [--rollback-typing]
#   --container NAME        copy this bundle into docker container NAME and run there (default: run locally)
#   --pkg DIR               zalouser package dir (or any dir to scan) - skips auto-detection
#   --check-only            report only, change nothing
#   --with-delivery-guard   OPTIONAL: also apply the text-delivery-guard port (exact-anchor, written for
#                           @openclaw/zalouser 2026.11.10 only; port.py aborts atomically if anything differs)
#   --rollback [STAMP]      restore files from backup .bak-typingfix-STAMP (no STAMP = list stamps)
#   --rollback-typing       undo only the typing patch (restores the original function text embedded in the patch)
# Env: OPENCLAW_HOME (default $HOME/.openclaw)
set -Eeuo pipefail
BUNDLE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PATCHER="$BUNDLE/zalouser_typing_patch.py"
PORT_DIR="$BUNDLE/oc1110-port-20261126-1141"
CONTAINER=""; PKG=""; CHECK_ONLY=0; GUARD=0; ROLLBACK=0; ROLLBACK_STAMP=""; ROLLBACK_TYPING=0; INNER=0
while [ $# -gt 0 ]; do
  case "$1" in
    --container) CONTAINER="$2"; shift 2;;
    --pkg) PKG="$2"; shift 2;;
    --check-only) CHECK_ONLY=1; shift;;
    --with-delivery-guard) GUARD=1; shift;;
    --rollback) ROLLBACK=1; if [ $# -gt 1 ] && [[ "$2" != --* ]]; then ROLLBACK_STAMP="$2"; shift; fi; shift;;
    --rollback-typing) ROLLBACK_TYPING=1; shift;;
    --inner) INNER=1; shift;;
    -h|--help) sed -n 2,22p "$0"; exit 0;;
    *) echo "unknown arg: $1" >&2; exit 64;;
  esac
done
say() { printf '%s\n' "$*"; }
ARMED=0; TS=""; MODIFIED=()
restore() { ARMED=0; trap - ERR; say "!! failure -> restoring backups (stamp $TS)"; for f in "${MODIFIED[@]}"; do [ -f "$f.bak-typingfix-$TS" ] && cp -a "$f.bak-typingfix-$TS" "$f"; done; }
die() { printf 'ERROR: %s\n' "$*" >&2; [ "$ARMED" = 1 ] && restore; exit "${2:-1}"; }

# ---------- container wrapper ----------
if [ -n "$CONTAINER" ] && [ "$INNER" = 0 ]; then
  command -v docker >/dev/null || die "docker not found on this host"
  [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null)" = true ] || die "container '$CONTAINER' is not running"
  say "== host: $(hostname) | container: $CONTAINER"
  REMOTE=/tmp/zalo-typing-fix-bundle
  docker exec "$CONTAINER" rm -rf "$REMOTE"
  docker cp "$BUNDLE" "$CONTAINER:$REMOTE"
  args=(--inner)
  [ "$CHECK_ONLY" = 1 ] && args+=(--check-only)
  [ "$GUARD" = 1 ] && args+=(--with-delivery-guard)
  [ -n "$PKG" ] && args+=(--pkg "$PKG")
  [ "$ROLLBACK" = 1 ] && { args+=(--rollback); [ -n "$ROLLBACK_STAMP" ] && args+=("$ROLLBACK_STAMP"); }
  [ "$ROLLBACK_TYPING" = 1 ] && args+=(--rollback-typing)
  rc=0; docker exec -e HOME=/root -e ZTF_CONTAINER="$CONTAINER" "$CONTAINER" bash "$REMOTE/install.sh" "${args[@]}" || rc=$?
  docker exec "$CONTAINER" rm -rf "$REMOTE"; exit $rc
fi

# ---------- inner ----------
for t in python3 node; do command -v "$t" >/dev/null || die "missing tool: $t"; done
OH="${OPENCLAW_HOME:-$HOME/.openclaw}"
say "== hostname: $(hostname) | OPENCLAW_HOME=$OH"
if command -v openclaw >/dev/null; then say "openclaw --version: $(timeout 90 openclaw --version 2>&1 | head -1)"; else say "openclaw CLI: not found (continuing; detection falls back to globs)"; fi

# node --check that also works for .js in non-module packages: check a temporary .mjs copy
nodecheck() { local t out rc=0; t="$(mktemp --suffix=.mjs)"; cp "$1" "$t"; out="$(node --check "$t" 2>&1)" || rc=$?; rm -f "$t"; [ "$rc" = 0 ] || echo "${out//$t/$1}"; return $rc; }

# ---------- locate target ----------
if [ -z "$PKG" ] && command -v openclaw >/dev/null; then
  P="$(timeout 90 openclaw plugins inspect zalouser 2>/dev/null | sed -n 's/^Install path: *//p' | head -1)" || true; P="${P/#\~/$HOME}"
  if [ -z "$P" ]; then P="$(timeout 90 openclaw plugins inspect zalouser 2>/dev/null | sed -n 's/^Source: *//p' | head -1)" || true; P="${P/#\~/$HOME}"; P="${P%/dist/*}"; fi
  [ -n "$P" ] && [ -d "$P" ] && { PKG="$P"; say "active plugin dir (openclaw plugins inspect): $PKG"; }
fi
if [ -z "$PKG" ]; then
  shopt -s nullglob
  cands=("$OH"/npm/projects/openclaw-zalouser-*/node_modules/@openclaw/zalouser "$OH"/extensions/zalouser* "$OH"/extensions/*/node_modules/@openclaw/zalouser)
  GROOT="$(npm root -g 2>/dev/null || true)"; [ -n "$GROOT" ] && cands+=("$GROOT"/openclaw/dist/extensions/zalouser)
  shopt -u nullglob
  real=()
  for c in "${cands[@]}"; do [ -d "$c" ] && python3 "$PATCHER" --check "$c" >/dev/null 2>&1; [ $? -ne 4 ] && [ -d "$c" ] && real+=("$c"); done
  if [ "${#real[@]}" -eq 1 ]; then PKG="${real[0]}"; say "plugin dir (only candidate): $PKG"
  elif [ "${#real[@]}" -gt 1 ]; then printf 'candidates:\n'; printf '  %s\n' "${real[@]}"; die "several zalouser generations found and the active one could not be determined; pass --pkg DIR (never patch all generations)" 4
  else
    [ -n "$GROOT" ] && [ -d "$GROOT/openclaw/dist" ] && { say "no plugin dir found; scanning bundled core dist (info only):"; python3 "$PATCHER" --check "$GROOT/openclaw/dist" || true; }
    die "no zalouser plugin containing sendZaloTypingEvent found; pass --pkg DIR" 4
  fi
fi
[ -d "$PKG" ] || die "not a directory: $PKG"
[ -f "$PKG/package.json" ] && say "plugin package: $(python3 -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d.get("name"),d.get("version"))' "$PKG/package.json" 2>/dev/null)"

# ---------- rollback modes ----------
if [ "$ROLLBACK_TYPING" = 1 ]; then
  rc=0; python3 "$PATCHER" --revert "$PKG" || rc=$?
  [ $rc = 0 ] || die "revert failed (rc=$rc); use --rollback STAMP" 5
  while IFS= read -r f; do nodecheck "$f" || die "node --check failed after revert: $f" 5; done < <(grep -rIl --include='*.mjs' --include='*.js' --include='*.cjs' 'sendZaloTypingEvent' "$PKG" 2>/dev/null | grep -v '\.bak')
  say "typing patch removed. Restart gateway to take effect (needs owner confirmation)."; exit 0
fi
if [ "$ROLLBACK" = 1 ]; then
  if [ -z "$ROLLBACK_STAMP" ]; then say "available backup stamps:"; find "$PKG" -name '*.bak-typingfix-*' -not -path '*/node_modules/*' | sed 's/.*bak-typingfix-//' | sort -u | sed 's/^/  /'; exit 0; fi
  n=0; while IFS= read -r b; do cp -a "$b" "${b%.bak-typingfix-*}"; say "restored ${b%.bak-typingfix-*}"; n=$((n+1)); done < <(find "$PKG" -name "*.bak-typingfix-$ROLLBACK_STAMP" -not -path '*/node_modules/*')
  [ "$n" -gt 0 ] || die "no backups with stamp $ROLLBACK_STAMP under $PKG" 5
  say "restored $n file(s). Restart gateway to take effect (needs owner confirmation)."; exit 0
fi

# ---------- analyse ----------
say "== analysis (code anchors; hashes below are informational only)"
rc=0; REPORT="$(python3 "$PATCHER" --check "$PKG" 2>&1)" || rc=$?
say "$REPORT"
TARGETS=(); while IFS= read -r l; do TARGETS+=("${l#WOULD-PATCH }"); done < <(echo "$REPORT" | grep '^WOULD-PATCH ' | sed 's/^\(WOULD-PATCH [^:]*\):.*/\1/')
if [ $rc = 4 ]; then die "no file defining sendZaloTypingEvent under $PKG" 4; fi
if [ $rc = 2 ]; then die "anchors missing/ambiguous in this build -> STOPPED, nothing was changed. Send the diagnostic above to the maintainer; do not force." 2; fi
if [ ${#TARGETS[@]} -gt 0 ]; then
  for f in "${TARGETS[@]}"; do say "  sha256(info) $(sha256sum "$f" | cut -c1-16)  $f"; done
fi
if [ ${#TARGETS[@]} -eq 0 ] && [ "$GUARD" = 0 ]; then
  say "== nothing to patch (already patched / not affected / fixed upstream). If the log still shows 'No saved Zalo session', see SKILL.md section 'Khong ap duoc'."
  exit 0
fi
[ "$CHECK_ONLY" = 1 ] && { say "== check-only: would patch ${#TARGETS[@]} file(s)$( [ $GUARD = 1 ] && echo ' + delivery-guard port')"; exit 0; }

# ---------- optional delivery guard port (exact anchors, atomic) ----------
GFILES=(dist/.setup/send-pZM09l4B.mjs dist/.setup/monitor-CgiEZlTh.mjs dist/.setup/zalo-js-CarmVXWA.mjs dist/.setup/channel-B4uMhrLj.mjs dist/index.js dist/api.js openclaw.plugin.json)
WORK=""
if [ "$GUARD" = 1 ]; then
  for f in "${GFILES[@]}"; do [ -f "$PKG/$f" ] || die "delivery-guard port is written for the 2026.11.10 file layout: missing $f. Skip --with-delivery-guard (typing fix does not need it)." 3; done
  GUARD_DIR="$OH/tools/zalo-text-delivery-guard"
  if [ -e "$GUARD_DIR/guard.mjs" ] && ! cmp -s "$GUARD_DIR/guard.mjs" "$BUNDLE/zalo-text-delivery-guard/guard.mjs"; then die "$GUARD_DIR/guard.mjs exists and differs from the bundled one -> STOP (review manually)" 3; fi
  WORK="$(mktemp -d)"; mkdir -p "$WORK/dist/.setup"; PORT_PY="$PORT_DIR/port.py"
  if [ "$OH" != "/root/.openclaw" ]; then sed "s#/root/.openclaw/tools/#$OH/tools/#g" "$PORT_DIR/port.py" > "$WORK/port.py"; PORT_PY="$WORK/port.py"; fi
  python3 "$PORT_PY" "$PKG" "$WORK" "$PORT_DIR/tools-api.patch" || { rm -rf "$WORK"; die "delivery-guard port: anchors do not match this build (nothing written). Continue without --with-delivery-guard." 2; }
  for f in "${GFILES[@]}"; do case "$f" in *.json) python3 -m json.tool "$WORK/$f" >/dev/null;; *) nodecheck "$WORK/$f";; esac; done
  for f in "${GFILES[@]}"; do MODIFIED+=("$PKG/$f"); done
fi
for f in "${TARGETS[@]}"; do case " ${MODIFIED[*]:-} " in *" $f "*) ;; *) MODIFIED+=("$f");; esac; done

# ---------- backup + apply ----------
TS="$(date +%Y%m%d-%H%M%S)-$$"
for f in "${MODIFIED[@]}"; do cp -a "$f" "$f.bak-typingfix-$TS"; done
say "== backup stamp: $TS (${#MODIFIED[@]} file(s), *.bak-typingfix-$TS)"
trap 'restore' ERR; ARMED=1
if [ "$GUARD" = 1 ]; then
  mkdir -p "$GUARD_DIR"; [ -e "$GUARD_DIR/guard.mjs" ] || cp "$BUNDLE/zalo-text-delivery-guard/"{guard.mjs,README.md,test_guard.mjs} "$GUARD_DIR/"
  for f in "${GFILES[@]}"; do cp "$WORK/$f" "$PKG/$f"; done; rm -rf "$WORK"
  say "step 1: delivery-guard port applied (optional component)"
fi
rc=0; python3 "$PATCHER" --apply "$PKG" || rc=$?
[ $rc = 0 ] || die "typing patch refused/failed (rc=$rc); restored from backup"
for f in "${MODIFIED[@]}"; do case "$f" in *.json) python3 -m json.tool "$f" >/dev/null || die "invalid JSON $f";; *) nodecheck "$f" || die "node --check failed: $f";; esac; done
say "step 2: typing patch applied; node --check OK on ${#MODIFIED[@]} file(s)"
python3 "$PATCHER" --check "$PKG" | grep -q 'SKIP-ALREADY' || die "post-check: marker not detected after apply"
trap - ERR; ARMED=0
say ""
say "DONE. Gateway NOT restarted. Next (needs owner confirmation):"
say "  docker exec ${CONTAINER:-${ZTF_CONTAINER:-<container>}} supervisorctl restart openclaw-gateway   (or: openclaw gateway restart)"
say "Rollback: ./install.sh [--container NAME] --rollback $TS      (or --rollback-typing for the typing patch only)"
