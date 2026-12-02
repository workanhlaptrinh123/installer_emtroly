# bundle: zalouser typing fix ("dang go") - version-adaptive
No credentials / cookies / tokens / state in this bundle.

- install.sh                    installer (container or local): locate by content -> analyse -> backup -> patch -> node --check -> never restarts
- zalouser_typing_patch.py      the patcher (--check / --apply / --revert); self-contained fix, anchors by code, no hashes/versions
- tests/run_tests.sh            self-test on synthetic module shapes (needs only python3 + node)
- oc1110-port-20261126-1141/    OPTIONAL delivery-guard port (exact anchors for @openclaw/zalouser 2026.11.10 only): port.py, tools-api.patch,
                                zalouser-2026.11.10-port.diff (reference), pristine.sha (informational), reference-only-VPS3-specific/phaseA|B.sh (do not run)
- zalo-text-delivery-guard/     guard.mjs (+README, test_guard.mjs) for the optional port
- legacy-2026.11.10/            the original hash-pinned VPS3 typing patch (reference), typing_prereq.py, known-hashes-2026.11.10.txt (informational)
