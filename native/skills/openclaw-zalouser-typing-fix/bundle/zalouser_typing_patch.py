#!/usr/bin/env python3
"""Version-adaptive fix for Zalo Personal (zalouser) "dang go" (typing indicator).

Root cause (OpenClaw/zalouser builds where the session cache lives in a plugin-scoped store, e.g. 2026.11.10):
the core typing keepalive calls the channel's typing.start OUTSIDE the plugin AsyncLocalStorage scope, so
getZaloSessionState()/getZalouserRuntime() resolve to an empty fallback slot -> ensureApi() sees no cached API
and no stored session -> 'No saved Zalo session for profile "default"' (swallowed) every ~3 s.

Fix (self-contained, edits ONLY the file that defines sendZaloTypingEvent):
  1. startZaloListener() (runs INSIDE the plugin scope) remembers the scoped session state in a module variable.
  2. sendZaloTypingEvent() reuses the already-live API from that remembered state (and from
     getConnectedZalouserApi() if some other patch/upstream provides it); it NEVER logs in; no live API -> skip silently.

No hashes, no version numbers and no hashed file names are assumed. Files are found by content; the patch is
applied by code anchors with match-count checks. Anything unexpected -> diagnostic + exit 2, nothing written.

Usage:  zalouser_typing_patch.py (--check | --apply | --revert) PATH [PATH...]
        PATH = a file, or a directory searched recursively (node_modules, *.bak*, backups/captures/patches skipped)
Exit:   0 ok (patched / already patched / not affected / fixed upstream)   2 anchors missing or ambiguous (STOP)
        4 no file defining sendZaloTypingEvent found
Never restarts anything. --apply does NOT make backups itself (install.sh does).
"""
import sys, os, re, base64

MARK = "/* zalouser-typing-fix v2 */"
MARK_ORIG_PREFIX = "/* zalouser-typing-fix v2 orig:"
LISTEN_TAG = "/* zalouser-typing-fix v2 listener */"
LEGACY_MARKS = ["/* zalo-typing-fix-20261127 */"]
SKIP_DIRS = {"node_modules", ".git", ".openclaw-install-backups", "plugin-captures", "patches", "__pycache__"}
EXTS = (".mjs", ".js", ".cjs")

DEF_RE = re.compile(r"(?m)^[ \t]*(?:export\s+)?(async\s+)?function\s+sendZaloTypingEvent\s*\(")
LISTEN_RE = re.compile(r"(?m)^[ \t]*(?:export\s+)?(async\s+)?function\s+startZaloListener\s*\(")


def iter_files(paths):
    for p in paths:
        if os.path.isfile(p):
            yield p
            continue
        for root, dirs, files in os.walk(p):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for f in sorted(files):
                if f.endswith(EXTS) and ".bak" not in f:
                    yield os.path.join(root, f)


def match_brace(s, open_idx):
    """index of the '}' matching s[open_idx]=='{' (skips strings, template literals, comments)."""
    depth, i, n = 0, open_idx, len(s)
    while i < n:
        c = s[i]
        if c in "\"'":
            q = c; i += 1
            while i < n and s[i] != q:
                i += 2 if s[i] == "\\" else 1
        elif c == "`":
            i += 1
            while i < n and s[i] != "`":
                i += 2 if s[i] == "\\" else 1
        elif c == "/" and s[i + 1:i + 2] == "/":
            i = s.find("\n", i)
            if i < 0: return -1
        elif c == "/" and s[i + 1:i + 2] == "*":
            i = s.find("*/", i + 2)
            if i < 0: return -1
            i += 1
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def func_span(s, m):
    """(start, body_open, end_exclusive) of the function whose header regex match is m."""
    # header ends at the first '{' after the parameter list; params may contain '{}' (destructuring/defaults) -> find ')' first
    i, depth = m.end() - 1, 0
    while i < len(s):
        if s[i] == "(": depth += 1
        elif s[i] == ")":
            depth -= 1
            if depth == 0: break
        i += 1
    body_open = s.index("{", i)
    end = match_brace(s, body_open)
    if end < 0: raise ValueError("unbalanced braces")
    return m.start(), body_open, end + 1


def analyse(path, s):
    """-> (status, detail, plan). status in PATCH, ALREADY, NOT_AFFECTED, FIXED_UPSTREAM, STOP"""
    defs = list(DEF_RE.finditer(s))
    if not defs:
        return None, "", None
    if any(m in s for m in LEGACY_MARKS) or MARK in s:
        return "ALREADY", "marker present", None
    if len(defs) != 1:
        return "STOP", f"sendZaloTypingEvent defined {len(defs)} times (expected 1)", None
    m = defs[0]
    try:
        f_start, f_open, f_end = func_span(s, m)
    except Exception as e:
        return "STOP", f"cannot delimit sendZaloTypingEvent ({e})", None
    body = s[f_open:f_end]
    gm = re.search(r"\b(getZaloSessionState[\w$]*)\(", s)
    if not gm:
        return "NOT_AFFECTED", "file keeps the Zalo API cache in a module-level variable (no plugin-scoped getZaloSessionState); " \
                               "typing path is not scope-dependent in this build", None
    getstate = gm.group(1)
    if "withZaloApi(" not in body and "ensureApi(" not in body:
        return "FIXED_UPSTREAM", "sendZaloTypingEvent no longer goes through withZaloApi/ensureApi (session restore) - looks fixed upstream", None
    # ---- anchors for the affected shape ----
    problems = []
    if not re.search(r"\.sendTypingEvent\(", body): problems.append("original body has no api.sendTypingEvent(...) call")
    tm = re.search(r"const\s+type\s*=\s*[^;\n]+;", body)
    if not tm: problems.append("original body has no 'const type = ...;' line (ThreadType expression)")
    if not re.search(r"\bThreadType\b", body): problems.append("ThreadType not used in original body")
    lm = list(LISTEN_RE.finditer(s))
    if len(lm) != 1:
        problems.append(f"startZaloListener defined {len(lm)} times (expected 1)")
    else:
        try:
            l_start, l_open, l_end = func_span(s, lm[0])
        except Exception as e:
            problems.append(f"cannot delimit startZaloListener ({e})"); l_open = None
        if l_open is not None:
            if not re.search(r"\b" + re.escape(getstate) + r"\(\)", s[l_open:l_end]):
                problems.append("startZaloListener does not call getZaloSessionState() (cannot capture scoped state)")
    if not re.search(r"\bapiByProfile\b", s): problems.append("no apiByProfile in file (unknown cache shape)")
    if not re.search(r"\bactiveListeners\b", s): problems.append("no activeListeners in file (unknown listener registry shape)")
    if re.search(r"\bnormalizeZalouserCredentialProfile\b", s):
        norm = "normalizeZalouserCredentialProfile(options.profile)"
    else:
        norm = '(String(options.profile ?? "").trim().toLowerCase() || "default")'
    if problems:
        return "STOP", "; ".join(problems), None
    plan = dict(f_start=f_start, f_end=f_end, f_open=f_open, l_open=l_open, getstate=getstate,
                type_stmt=tm.group(0), norm=norm, orig=s[f_start:f_end], is_async=bool(m.group(1)))
    return "PATCH", f"affected shape: sendZaloTypingEvent -> withZaloApi/ensureApi, session cache via {getstate}()", plan


def build(plan):
    helper = f"""{MARK}
let __zaloTypingScopedState = null;
function __zaloTypingLiveApi(profile) {{
	try {{
		if (typeof getConnectedZalouserApi === "function") {{
			const connectedApi = getConnectedZalouserApi(profile);
			if (connectedApi) return connectedApi;
		}}
	}} catch {{}}
	const st = __zaloTypingScopedState;
	if (!st) return null;
	const api = st.apiByProfile?.get?.(profile) ?? null;
	if (!api) return null;
	const listener = st.activeListeners?.get?.(profile);
	if (listener && listener.connected === false) return null;
	return api;
}}
{MARK_ORIG_PREFIX}{base64.b64encode(plan['orig'].encode()).decode()} */
async function sendZaloTypingEvent(threadId, options = {{}}) {{
	const trimmedThreadId = threadId.trim();
	if (!trimmedThreadId) throw new Error("No threadId provided");
	const profile = {plan['norm']};
	const api = __zaloTypingLiveApi(profile);
	if (!api || typeof api.sendTypingEvent !== "function") return;
	{plan['type_stmt']}
	await api.sendTypingEvent(trimmedThreadId, type);
}}"""
    return helper


def apply_plan(s, plan):
    # edit later offsets first
    new_fn = build(plan)
    ins = f"\n\t__zaloTypingScopedState = {plan['getstate']}(); {LISTEN_TAG}"
    pieces = [(plan["f_start"], plan["f_end"], new_fn), (plan["l_open"] + 1, plan["l_open"] + 1, ins)]
    for a, b, t in sorted(pieces, key=lambda x: -x[0]):
        s = s[:a] + t + s[b:]
    return s


def revert(s):
    om = re.search(re.escape(MARK_ORIG_PREFIX) + r"([A-Za-z0-9+/=]+) \*/", s)
    if not om or MARK not in s:
        return None
    start = s.index(MARK)
    fm = re.compile(r"async function sendZaloTypingEvent\s*\(").search(s, om.end())
    if not fm:
        return None
    _, _, fe = func_span(s, fm)
    orig = base64.b64decode(om.group(1)).decode()
    out = s[:start] + orig + s[fe:]
    return re.sub(r"\n\t__zaloTypingScopedState = [\w$]+\(\); " + re.escape(LISTEN_TAG), "", out)


def main(argv):
    if len(argv) < 3 or argv[1] not in ("--check", "--apply", "--revert"):
        print(__doc__); return 64
    mode, paths = argv[1], argv[2:]
    found = 0; stop = 0; changed = 0
    for f in iter_files(paths):
        try:
            s = open(f, encoding="utf-8").read()
        except Exception:
            continue
        if "sendZaloTypingEvent" not in s:
            continue
        if mode == "--revert":
            if MARK not in s:
                if DEF_RE.search(s): print(f"SKIP   {f}: v2 marker not present (nothing to revert)"); found += 1
                continue
            found += 1
            r = revert(s)
            if r is None: print(f"STOP   {f}: cannot parse v2 block for revert; restore from backup"); stop += 1; continue
            open(f, "w", encoding="utf-8").write(r); changed += 1; print(f"REVERTED {f}"); continue
        st, detail, plan = analyse(f, s)
        if st is None:
            continue
        found += 1
        if st == "PATCH":
            if mode == "--check":
                print(f"WOULD-PATCH {f}: {detail}")
            else:
                n = apply_plan(s, plan)
                if n.count(MARK) != 1 or n.count(LISTEN_TAG) != 1:
                    print(f"STOP   {f}: post-edit self-check failed (marker counts)"); stop += 1; continue
                open(f, "w", encoding="utf-8").write(n); changed += 1
                print(f"PATCHED {f}: {detail}")
        elif st == "STOP":
            stop += 1; print(f"STOP   {f}: {detail}")
        else:
            print(f"SKIP-{st} {f}: {detail}")
    if found == 0:
        print("NOT FOUND: no file defining sendZaloTypingEvent under: " + " ".join(paths)); return 4
    return 2 if stop else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
