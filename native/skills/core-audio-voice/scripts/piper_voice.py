"""Render one Vietnamese narration with EmTroLy's Piper Quang Huy voice."""

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request
import venv

VOICE = "piper-quang-huy"
PIPER_PACKAGE = "piper-tts==1.8.0"
MODEL = "vi_VN-csa-voice-piper-v3-medium.onnx"
MODEL_REVISION = "8ea50134bea762f6a1faac671e1a33c41871289c"
MODEL_URL = (
    "https://huggingface.co/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39"
    f"/resolve/{MODEL_REVISION}/"
)
MODEL_FILES = {
    MODEL: "99424831c88afec929eba3aef83a1b3d92f261b0bdc771bc2458f7f1ba63b6d2",
    MODEL + ".json": "919c6f45f16e6549e5f72ae4961bf191abbb661830574e7786ab13da496a408e",
}


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_model(cache):
    for name, expected in MODEL_FILES.items():
        path = cache / name
        if path.is_file() and _digest(path) == expected:
            continue
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            candidate = Path(temporary) / name
            with urllib.request.urlopen(MODEL_URL + name, timeout=90) as response, candidate.open("wb") as output:
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
            if _digest(candidate) != expected:
                raise ValueError(f"Piper model checksum mismatch: {name}")
            os.replace(candidate, path)
    return cache / MODEL


def _ensure_runtime(cache):
    if importlib.util.find_spec("piper") is not None:
        return sys.executable
    # Install into a temporary import directory, then publish the completed
    # runtime atomically. A venv cannot be moved safely between paths.
    runtime = cache / f"piper-1.8.0-{sys.implementation.cache_tag}-{sys.platform}"
    if not (runtime / "piper").is_dir():
        with tempfile.TemporaryDirectory(dir=cache) as temporary:
            base = Path(temporary)
            bootstrap = base / "bootstrap"
            venv.EnvBuilder(with_pip=True).create(bootstrap)
            python = bootstrap / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
            staging = base / "packages"
            subprocess.run(
                [str(python), "-m", "pip", "--disable-pip-version-check", "install",
                 "--target", str(staging), PIPER_PACKAGE],
                check=True, timeout=420, stdout=sys.stderr,
            )
            try:
                staging.rename(runtime)
            except OSError:
                if not (runtime / "piper").is_dir():
                    raise
    return runtime


def synthesize(text, output, cache, rate="+5%"):
    output = Path(output).resolve()
    cache = Path(cache).resolve()
    if not text.strip():
        raise ValueError("Piper narration requires text")
    output.parent.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    speed = 1 + float(rate.rstrip("%")) / 100
    if not 0.25 <= speed <= 4:
        raise ValueError("Piper narration rate must be between -75% and +300%")
    model = _ensure_model(cache)
    runtime = _ensure_runtime(cache)
    env = os.environ.copy()
    python = sys.executable
    if isinstance(runtime, Path):
        env["PYTHONPATH"] = str(runtime)
    else:
        python = runtime
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        folder = Path(temporary)
        source = folder / "narration.txt"
        wav = folder / "narration.wav"
        source.write_text(text, encoding="utf-8")
        subprocess.run(
            [python, "-m", "piper", "--model", str(model), "--speaker", "2",
             "--length-scale", str(1 / speed), "--sentence-silence", "0.12",
             "--input-file", str(source), "--output-file", str(wav)],
            env=env, timeout=180, check=True, stdout=sys.stderr,
        )
        if wav.stat().st_size <= 44:
            raise RuntimeError("Piper returned an empty narration")
        os.replace(wav, output)


def persist_policy(workspace):
    path = Path(workspace) / "AGENTS.md"
    if path.is_symlink():
        raise ValueError("Refusing redirected workspace policy")
    start = "<!-- emtroly-voice-default:start -->"
    end = "<!-- emtroly-voice-default:end -->"
    policy = (
        f"{start}\n"
        "## EmTroLy narration default\n"
        "For requested audio, voice notes or video narration, use Piper Quang Huy unless the "
        "user selects another voice. Read `skills/core-audio-voice/SKILL.md` and follow "
        "the channel delivery rules.\n"
        f"{end}"
    )
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    if existing.count(start) != existing.count(end) or existing.count(start) > 1:
        raise ValueError("Invalid EmTroLy voice policy markers")
    before, found, rest = existing.partition(start)
    if found:
        _, separator, after = rest.partition(end)
        if not separator:
            raise ValueError("Invalid EmTroLy voice policy order")
        updated = before + policy + after
    else:
        updated = (existing.rstrip() + "\n\n" if existing.strip() else "") + policy + "\n"
    if updated != existing:
        with tempfile.TemporaryDirectory(dir=path.parent) as temporary:
            staged = Path(temporary) / path.name
            staged.write_text(updated, encoding="utf-8")
            os.replace(staged, path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install-policy", type=Path)
    parser.add_argument("--text-file", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--rate", default="+5%")
    args = parser.parse_args()
    if args.install_policy:
        persist_policy(args.install_policy)
        return
    if not (args.text_file and args.output and args.state_dir):
        parser.error("--text-file, --output and --state-dir are required")
    if args.output.suffix.lower() != ".wav":
        parser.error("--output must be a .wav file")
    synthesize(args.text_file.read_text(encoding="utf-8"), args.output,
               args.state_dir / "media" / "piper", args.rate)
    print(args.output.resolve())


if __name__ == "__main__":
    main()
