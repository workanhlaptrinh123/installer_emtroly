"""Check only the zalouser package selected by the native installer."""

import json
import os
from pathlib import Path
import subprocess
import sys


def main() -> None:
    source = Path(sys.argv[1]).resolve(strict=True)
    root = Path(sys.argv[2]).resolve(strict=True)
    source.relative_to(root)
    for candidate in (source, *source.parents):
        if candidate == root:
            break
        manifest = candidate / "package.json"
        if manifest.is_file() and json.loads(manifest.read_text(encoding="utf-8")).get(
            "name"
        ) == "@openclaw/zalouser":
            break
    else:
        raise SystemExit("Could not locate the active zalouser package")
    if candidate == root:
        raise SystemExit("Could not locate the active zalouser package")

    patcher = Path(__file__).with_name("zalouser_typing_patch.py")
    result = subprocess.run(
        [sys.executable, str(patcher), "--check", str(candidate)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if result.returncode == 0:
        needs_review = any(line.startswith("WOULD-PATCH ") for line in result.stdout.splitlines())
        status = "needs-live-confirmation" if needs_review else "no-patch-needed"
    elif result.returncode in (2, 4):
        status = "unsupported-plugin-layout"
    else:
        raise SystemExit("Zalo typing check failed")
    print("zalo_typing=" + status)


if __name__ == "__main__":
    main()
