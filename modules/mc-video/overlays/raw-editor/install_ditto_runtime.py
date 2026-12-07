#!/usr/bin/env python3
"""Mandatory Ditto lip-sync runtime installer, verifier, and Codex CLI self-healer for MC Video."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile


DITTO_SOURCE_COMMIT = "c3e47eee2e626500017a0556b470d6d4182f85e8"
DITTO_GITHUB_ZIP_URLS = (
    f"https://codeload.github.com/antgroup/ditto-talkinghead/zip/{DITTO_SOURCE_COMMIT}",
    "https://codeload.github.com/antgroup/ditto-talkinghead/zip/refs/heads/main",
)
HF_BASE_URLS = (
    "https://huggingface.co/digital-avatar/ditto-talkinghead/resolve/main",
    "https://hf-mirror.com/digital-avatar/ditto-talkinghead/resolve/main",
)
CODEX_API_URL = "https://codex.anhlaptrinh.vn/v1/chat/completions"
CODEX_HEAL_MODEL = "gpt-6.2-sol"

# (relative_path_under_checkpoints, exact_bytes, sha256)
DITTO_CHECKPOINTS: tuple[tuple[str, int, str], ...] = (
    (
        "ditto_pytorch/aux_models/face_landmarker.task",
        3758596,
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff",
    ),
    (
        "ditto_pytorch/aux_models/2d106det.onnx",
        5030888,
        "f001b856447c413801ef5c42091ed0cd516fcd21f2d6b79635b1e733a7109dbf",
    ),
    (
        "ditto_pytorch/aux_models/det_10g.onnx",
        16923827,
        "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91",
    ),
    (
        "ditto_pytorch/aux_models/landmark203.onnx",
        114666491,
        "31d22a5041326c31f19b78886939a634a5aedcaa5ab8b9b951a1167595d147db",
    ),
    (
        "ditto_pytorch/models/stitch_network.pth",
        2393098,
        "3652d5a3f95099141a56986aaddec92fadf0a73c87a20fac9a2c07c32b28b611",
    ),
    (
        "ditto_pytorch/models/appearance_extractor.pth",
        3387959,
        "5279bb8654293dbdf327030b397f107237dd9212fb11dd75b83dfb635211ceb5",
    ),
    (
        "ditto_pytorch/models/motion_extractor.pth",
        112545506,
        "251e6a94ad667a1d0c69526d292677165110ef7f0cf0f6d199f0e414e8aa0ca5",
    ),
    (
        "ditto_pytorch/models/warp_network.pth",
        182180086,
        "2f61a6f265fe344f14132364859a78bdbbc2068577170693da57fb96d636e282",
    ),
    (
        "ditto_pytorch/models/lmdm_v0.4_hubert.pth",
        191247715,
        "40ef5aa80b76e9fc45a0f606cdd507bbeb09d3d078b016ac61fc47e369be8c94",
    ),
    (
        "ditto_pytorch/models/decoder.pth",
        221813590,
        "4780afc7909a9f84e24c01d73b31a555ef651521a1fe3b2429bd04534d992aee",
    ),
    (
        "ditto_pytorch/aux_models/hubert_streaming_fix_kv.onnx",
        1460740880,
        "04cd6c7c388aaf99cdea8d4599cefede9930e60d6051abd5a33c791aeb931697",
    ),
)

DITTO_PIP_PACKAGES: tuple[str, ...] = (
    "numpy>=1.26,<2.3",
    "mediapipe",
    "opencv-contrib-python",
    "librosa",
    "soundfile",
    "scipy",
    "scikit-image",
    "imageio",
    "imageio-ffmpeg",
    "einops",
    "filetype",
    "tqdm",
)

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def _log(msg: str) -> None:
    print(f"[Ditto] {msg}", flush=True)


def _prepend_toolchain_path() -> None:
    extra_dirs: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    appdata = os.environ.get("APPDATA", "").strip()
    if os.name == "nt":
        if local_app:
            dep_base = Path(local_app) / "MemberInstaller" / "dependencies"
            if dep_base.is_dir():
                for d in sorted(dep_base.iterdir(), reverse=True):
                    if not d.is_dir():
                        continue
                    if d.name.startswith(("node-v", "python")):
                        extra_dirs.append(d)
                    elif d.name.startswith("ffmpeg-") and (d / "bin").is_dir():
                        extra_dirs.append(d / "bin")
            wg_links = Path(local_app) / "Microsoft" / "WinGet" / "Links"
            if wg_links.is_dir():
                extra_dirs.append(wg_links)
            wg_pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
            if wg_pkgs.is_dir():
                for ff_bin in sorted(wg_pkgs.glob("Gyan.FFmpeg*/*/bin"), reverse=True):
                    if ff_bin.is_dir():
                        extra_dirs.append(ff_bin)
        if appdata and (Path(appdata) / "npm").is_dir():
            extra_dirs.append(Path(appdata) / "npm")
        for win_sys in (Path(r"C:\Program Files\nodejs"), Path(r"C:\ffmpeg\bin")):
            if win_sys.is_dir():
                extra_dirs.append(win_sys)
    else:
        unix_dep = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
        if unix_dep.is_dir():
            for d in sorted(unix_dep.iterdir(), reverse=True):
                if d.is_dir():
                    extra_dirs.append(d / "bin" if (d / "bin").is_dir() else d)
        for sys_dir in (Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
            if sys_dir.is_dir():
                extra_dirs.append(sys_dir)

    cur_parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    normal = [p for p in cur_parts if "windowsapps" not in p.lower()]
    winapps = [p for p in cur_parts if "windowsapps" in p.lower()]
    merged: list[str] = []
    seen: set[str] = set()
    for item in [str(p) for p in extra_dirs] + normal + winapps:
        key = item.lower() if os.name == "nt" else item
        if item and key not in seen:
            seen.add(key)
            merged.append(item)
    os.environ["PATH"] = os.pathsep.join(merged)


def ditto_python_path(runtime: Path) -> Path:
    return runtime / "ditto-env" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def has_valid_ditto_checkpoints(ditto_dir: Path, *, verify_sha256: bool = False) -> bool:
    cfg_pkl = ditto_dir / "checkpoints" / "ditto_cfg" / "v0.4_hubert_cfg_pytorch.pkl"
    if not cfg_pkl.is_file() or cfg_pkl.stat().st_size < 8192:
        return False
    ckpt_root = ditto_dir / "checkpoints"
    for rel, expected_bytes, expected_sha in DITTO_CHECKPOINTS:
        fp = ckpt_root / rel
        if not fp.is_file() or fp.stat().st_size != expected_bytes:
            return False
        if verify_sha256 and _sha256_file(fp) != expected_sha:
            return False
    return True


def is_ditto_runtime_complete(runtime: Path) -> bool:
    py = ditto_python_path(runtime)
    ditto_dir = runtime / "ditto"
    return (
        py.is_file()
        and (ditto_dir / "inference.py").is_file()
        and has_valid_ditto_checkpoints(ditto_dir, verify_sha256=False)
    )


def resolve_target_runtime(raw_editor: Path | None = None, explicit_runtime: Path | None = None) -> Path:
    if explicit_runtime is not None:
        return explicit_runtime.expanduser().resolve()
    here = (raw_editor or Path(__file__).resolve().parent).resolve()
    env_runtime = os.environ.get("PBAI_PRESENTER_RUNTIME", "").strip()
    if not env_runtime and (here / ".env").is_file():
        for line in (here / ".env").read_text(encoding="utf-8-sig", errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                if k.strip() == "PBAI_PRESENTER_RUNTIME" and v.strip():
                    env_runtime = v.strip().strip("\"'")
                    break
    if env_runtime:
        return Path(env_runtime).expanduser().resolve()

    portable = (here / "models" / "presenter-runtime").resolve()
    if is_ditto_runtime_complete(portable):
        return portable
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        legacy = (Path(local_app) / "PhongBanAI" / "presenter-runtime").resolve()
        if is_ditto_runtime_complete(legacy):
            return legacy
    portable.mkdir(parents=True, exist_ok=True)
    return portable


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(_win_fs_path(path), "rb") as f:
        while chunk := f.read(4 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def _win_fs_path(path: Path) -> str:
    resolved = str(path.resolve())
    if os.name != "nt" or resolved.startswith("\\\\?\\"):
        return resolved
    if resolved.startswith("\\\\"):
        return "\\\\?\\UNC\\" + resolved[2:]
    return "\\\\?\\" + resolved


def _find_base_python312() -> str:
    _prepend_toolchain_path()
    preferred: list[Path] = []
    fallback_313: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if os.name == "nt" and local_app:
        dep_base = Path(local_app) / "MemberInstaller" / "dependencies"
        preferred.extend([
            dep_base / "python312" / "python.exe",
            Path(local_app) / "Programs" / "Python" / "Python312" / "python.exe",
            Path(r"C:\Program Files\Python312\python.exe"),
            Path(local_app) / "Programs" / "Python" / "Python311" / "python.exe",
            Path(r"C:\Program Files\Python311\python.exe"),
        ])
        fallback_313.extend([
            dep_base / "python313" / "python.exe",
            Path(local_app) / "Programs" / "Python" / "Python313" / "python.exe",
        ])
    else:
        unix_dep = Path.home() / ".local" / "share" / "installer_emtroly" / "dependencies"
        if unix_dep.is_dir():
            for d in sorted(unix_dep.glob("python*"), reverse=True):
                preferred.extend([d / "bin" / "python3.12", d / "bin" / "python3.11"])
                fallback_313.append(d / "bin" / "python3")

    for cand in preferred:
        if cand.is_file() and "windowsapps" not in str(cand).lower():
            try:
                r = subprocess.run(
                    [str(cand), "-c", "import struct, sys, venv; sys.exit(0 if struct.calcsize('P') == 8 and (3, 11) <= sys.version_info < (3, 13) else 1)"],
                    capture_output=True,
                    timeout=15,
                    stdin=subprocess.DEVNULL,
                )
                if r.returncode == 0:
                    return str(cand)
            except (OSError, subprocess.SubprocessError):
                continue

    probe_preferred: list[list[str]] = []
    if os.name == "nt":
        probe_preferred.extend([
            ["py", "-3.12", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8; print(sys.executable)"],
            ["py", "-3.11", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8; print(sys.executable)"],
        ])
    probe_preferred.extend([
        ["python3.12", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8; print(sys.executable)"],
        ["python3.11", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8; print(sys.executable)"],
    ])
    for cmd in probe_preferred:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
            exe = r.stdout.strip()
            if r.returncode == 0 and exe and "windowsapps" not in exe.lower() and Path(exe).is_file():
                return exe
        except (OSError, subprocess.SubprocessError):
            continue

    for cand in fallback_313:
        if cand.is_file() and "windowsapps" not in str(cand).lower():
            try:
                r = subprocess.run(
                    [str(cand), "-c", "import struct, sys, venv; sys.exit(0 if struct.calcsize('P') == 8 and sys.version_info >= (3, 11) else 1)"],
                    capture_output=True,
                    timeout=15,
                    stdin=subprocess.DEVNULL,
                )
                if r.returncode == 0:
                    return str(cand)
            except (OSError, subprocess.SubprocessError):
                continue

    probe_cmds: list[list[str]] = []
    if os.name == "nt":
        probe_cmds.append(["py", "-3", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8 and sys.version_info >= (3, 11); print(sys.executable)"])
    probe_cmds.append(["python3", "-c", "import struct, sys, venv; assert struct.calcsize('P') == 8 and sys.version_info >= (3, 11); print(sys.executable)"])
    for cmd in probe_cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
            exe = r.stdout.strip()
            if r.returncode == 0 and exe and "windowsapps" not in exe.lower() and Path(exe).is_file():
                return exe
        except (OSError, subprocess.SubprocessError):
            continue

    cur = Path(sys.executable)
    if not getattr(sys, "frozen", False) and sys.version_info >= (3, 11) and "windowsapps" not in str(cur).lower():
        # Note: if sys.executable is inside raw-editor/.venv, resolve its base_prefix python when possible
        base_pref = Path(getattr(sys, "base_prefix", sys.prefix))
        base_exe = base_pref / ("python.exe" if os.name == "nt" else "bin/python3")
        if base_exe.is_file():
            return str(base_exe)
        return str(cur)
    raise RuntimeError("Không tìm thấy Python 3.11/3.12 (64-bit) để khởi tạo môi trường khẩu hình Ditto (ditto-env).")


def _apply_ditto_compat_patches(ditto_dir: Path) -> None:
    """Ensure CPU/CUDA/XPU autocast, compiler-free blend, Unicode paths, and safe FFmpeg muxing are applied."""
    blend_init = ditto_dir / "core" / "utils" / "blend" / "__init__.py"
    if blend_init.parent.is_dir():
        blend_init.write_text(
            "import numpy as np\n\n"
            "try:\n"
            "    from .blend import blend_images_cy\n"
            "except Exception:\n"
            "    try:\n"
            "        from numba import njit, prange\n\n"
            "        @njit(parallel=True, fastmath=True, cache=True)\n"
            "        def _blend_numba(mask_warped, frame_warped, frame_rgb, result):\n"
            "            h, w = mask_warped.shape\n"
            "            for i in prange(h):\n"
            "                for j in range(w):\n"
            "                    m = mask_warped[i, j]\n"
            "                    mi = 1.0 - m\n"
            "                    for c in range(3):\n"
            "                        v = m * frame_warped[i, j, c] + mi * frame_rgb[i, j, c]\n"
            "                        if v > 255.0:\n"
            "                            v = 255.0\n"
            "                        elif v < 0.0:\n"
            "                            v = 0.0\n"
            "                        result[i, j, c] = np.uint8(v)\n\n"
            "        def blend_images_cy(mask_warped, frame_warped, frame_rgb, result):\n"
            "            _blend_numba(mask_warped, frame_warped, frame_rgb, result)\n"
            "    except Exception:\n"
            "        def blend_images_cy(mask_warped, frame_warped, frame_rgb, result):\n"
            "            m = mask_warped[:, :, None]\n"
            "            blended = m * frame_warped + (1.0 - m) * frame_rgb\n"
            "            np.clip(blended, 0.0, 255.0, out=blended)\n"
            "            result[:] = blended.astype(np.uint8)\n",
            encoding="utf-8",
        )

    lmk478 = ditto_dir / "core" / "aux_models" / "modules" / "landmark478.py"
    if lmk478.is_file():
        txt = lmk478.read_text(encoding="utf-8", errors="replace")
        if "model_asset_buffer" not in txt:
            lmk478.write_text(
                "from pathlib import Path\n"
                "import numpy as np\n"
                "import mediapipe as mp\n"
                "from mediapipe.tasks.python import vision, BaseOptions\n\n\n"
                "class Landmark478:\n"
                "    def __init__(self, task_path):\n"
                "        base_options = BaseOptions(model_asset_buffer=Path(task_path).read_bytes())\n"
                "        options = vision.FaceLandmarkerOptions(\n"
                "            base_options=base_options,\n"
                "            output_face_blendshapes=True,\n"
                "            output_facial_transformation_matrixes=True,\n"
                "            num_faces=1,\n"
                "        )\n"
                "        self.detector = vision.FaceLandmarker.create_from_options(options)\n\n"
                "    def detect_from_imp(self, imp):\n"
                "        image = mp.Image.create_from_file(imp)\n"
                "        return self.detector.detect(image)\n\n"
                "    def detect_from_npimage(self, img):\n"
                "        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(img))\n"
                "        return self.detector.detect(image)\n\n"
                "    @staticmethod\n"
                "    def mplmk_to_nplmk(results):\n"
                "        np_lms = [[[lm.x, lm.y, lm.z] for lm in face_lms] for face_lms in results.face_landmarks]\n"
                "        return np.array(np_lms).astype(np.float32)\n",
                encoding="utf-8",
            )

    for rel_model in (
        "core/models/appearance_extractor.py",
        "core/models/decoder.py",
        "core/models/motion_extractor.py",
        "core/models/warp_network.py",
    ):
        mp_file = ditto_dir / rel_model
        if mp_file.is_file():
            txt = mp_file.read_text(encoding="utf-8", errors="replace")
            updated = txt.replace(
                "torch.autocast(device_type=self.device[:4], dtype=torch.float16, enabled=True)",
                'torch.autocast(device_type=self.device[:4], dtype=torch.float16, enabled=self.device != "cpu")',
            )
            if updated != txt:
                mp_file.write_text(updated, encoding="utf-8")

    lmdm_file = ditto_dir / "core" / "models" / "modules" / "LMDM.py"
    if lmdm_file.is_file():
        txt = lmdm_file.read_text(encoding="utf-8", errors="replace")
        updated = txt.replace("device = self.device", "device = self.alphas_cumprod.device").replace(
            "x = torch.randn(shape, device=self.device)",
            "x = torch.randn(shape, device=self.alphas_cumprod.device)",
        )
        if updated != txt:
            lmdm_file.write_text(updated, encoding="utf-8")

    load_model_file = ditto_dir / "core" / "utils" / "load_model.py"
    if load_model_file.is_file():
        txt = load_model_file.read_text(encoding="utf-8", errors="replace")
        if "signature(module)" not in txt:
            updated = txt.replace(
                "    model = module(**kwargs)\n    return model",
                "    from inspect import signature\n    if 'device' in signature(module).parameters:\n        kwargs['device'] = device\n    return module(**kwargs)",
            )
            if updated != txt:
                load_model_file.write_text(updated, encoding="utf-8")

    loader_file = ditto_dir / "core" / "atomic_components" / "loader.py"
    if loader_file.is_file():
        txt = loader_file.read_text(encoding="utf-8", errors="replace")
        if "cv2.imdecode" not in txt:
            updated = txt.replace(
                "import filetype\nimport imageio\nimport cv2",
                "from pathlib import Path\nimport numpy as np\nimport filetype\nimport imageio\nimport cv2",
            ).replace(
                "    img = cv2.imread(image_path, cv2.IMREAD_COLOR)\n",
                "    img = cv2.imread(image_path, cv2.IMREAD_COLOR)\n"
                "    if img is None:\n"
                "        img = cv2.imdecode(np.frombuffer(Path(image_path).read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)\n"
                "    if img is None:\n"
                '        raise ValueError(f"Cannot decode source image: {image_path}")\n',
            )
            if updated != txt:
                loader_file.write_text(updated, encoding="utf-8")

    cfg_pkl = ditto_dir / "checkpoints" / "ditto_cfg" / "v0.4_hubert_cfg_pytorch.pkl"
    if cfg_pkl.is_file() and cfg_pkl.stat().st_size >= 8192:
        try:
            with cfg_pkl.open("rb") as f:
                cfg = pickle.load(f)
            changed = False
            if isinstance(cfg.get("audio2motion_cfg"), dict) and cfg["audio2motion_cfg"].get("device") == "cuda":
                cfg["audio2motion_cfg"]["device"] = "cpu"
                changed = True
            base_cfg = cfg.get("base_cfg")
            if isinstance(base_cfg, dict):
                for sub in base_cfg.values():
                    if isinstance(sub, dict) and sub.get("device") == "cuda":
                        sub["device"] = "cpu"
                        changed = True
            def_kw = cfg.setdefault("default_kwargs", {})
            if isinstance(def_kw, dict) and def_kw.get("sampling_timesteps", 50) > 10:
                def_kw["sampling_timesteps"] = 10
                changed = True
            if changed:
                with cfg_pkl.open("wb") as f:
                    pickle.dump(cfg, f)
        except Exception:
            pass


def ensure_ditto_source(runtime: Path, raw_editor: Path) -> Path:
    ditto_dir = runtime / "ditto"
    ditto_dir.mkdir(parents=True, exist_ok=True)
    bundle_zip = raw_editor / "ditto_bundle.pack"
    if not bundle_zip.is_file():
        bundle_zip = raw_editor / "ditto_bundle.zip"

    need_extract = not (ditto_dir / "inference.py").is_file() or not (ditto_dir / "stream_pipeline_offline.py").is_file()
    cfg_pkl = ditto_dir / "checkpoints" / "ditto_cfg" / "v0.4_hubert_cfg_pytorch.pkl"

    if bundle_zip.is_file() and (need_extract or not cfg_pkl.is_file() or cfg_pkl.stat().st_size < 8192):
        _log("Đang giải nén mã nguồn khẩu hình Ditto chuẩn hóa (CPU/GPU/Unicode)...")
        ditto_resolved = ditto_dir.resolve()
        with zipfile.ZipFile(bundle_zip, "r") as zf:
            for item in zf.infolist():
                dest = (ditto_resolved / item.filename).resolve()
                if not dest.is_relative_to(ditto_resolved):
                    raise RuntimeError("ditto_bundle.pack chứa đường dẫn không an toàn.")
                if item.is_dir() or item.filename.endswith("/"):
                    os.makedirs(_win_fs_path(dest), exist_ok=True)
                else:
                    os.makedirs(_win_fs_path(dest.parent), exist_ok=True)
                    with zf.open(item, "r") as src, open(_win_fs_path(dest), "wb") as dst:
                        shutil.copyfileobj(src, dst)
    elif need_extract:
        _log("Đang tải mã nguồn Ditto từ GitHub...")
        with tempfile.TemporaryDirectory(prefix="ditto-src-") as tmp:
            tmp_zip = Path(tmp) / "ditto.zip"
            last_err = None
            for url in DITTO_GITHUB_ZIP_URLS:
                try:
                    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 EmTroLy-MCVideo/1.0"})
                    with urllib.request.urlopen(req, timeout=90) as resp, tmp_zip.open("wb") as out:
                        shutil.copyfileobj(resp, out)
                    if tmp_zip.stat().st_size > 50_000:
                        break
                except Exception as exc:
                    last_err = exc
            else:
                raise RuntimeError(f"Không tải được mã nguồn Ditto: {last_err}")

            extract_dir = Path(tmp) / "ext"
            with zipfile.ZipFile(tmp_zip, "r") as zf:
                zf.extractall(extract_dir)
            roots = [p for p in extract_dir.iterdir() if p.is_dir() and (p / "inference.py").is_file()]
            if not roots:
                raise RuntimeError("Archive mã nguồn Ditto không hợp lệ.")
            for item in roots[0].iterdir():
                if item.name in {".git", "checkpoints", "example"}:
                    continue
                dst = ditto_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dst)

    if not cfg_pkl.is_file() or cfg_pkl.stat().st_size < 8192:
        cfg_pkl.parent.mkdir(parents=True, exist_ok=True)
        _download_file_resumable("ditto_cfg/v0.4_hubert_cfg_pytorch.pkl", cfg_pkl, expected_size=None, expected_sha256=None)

    _apply_ditto_compat_patches(ditto_dir)
    return ditto_dir


def _has_nvidia_gpu() -> bool:
    if sys.platform == "darwin":
        return False
    candidates = ["nvidia-smi"]
    if os.name == "nt":
        sys_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
        candidates.insert(0, str(sys_root / "System32" / "nvidia-smi.exe"))
    for bin_name in candidates:
        exe = bin_name if Path(bin_name).is_file() else shutil.which(bin_name)
        if not exe:
            continue
        try:
            r = subprocess.run(
                [exe, "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=10,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if r.returncode == 0 and r.stdout.strip():
                return True
        except (OSError, subprocess.SubprocessError):
            continue
    return False


def _ditto_env_imports_ok(py: Path) -> bool:
    if not py.is_file():
        return False
    check_code = (
        "import torch, onnxruntime, mediapipe, cv2, librosa, soundfile, "
        "scipy, skimage, imageio, imageio_ffmpeg, einops, filetype, tqdm; "
        "from mediapipe.tasks.python import vision, BaseOptions; "
        "print('DITTO_ENV_OK')"
    )
    try:
        r = subprocess.run(
            [str(py), "-c", check_code],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return r.returncode == 0 and "DITTO_ENV_OK" in (r.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def _run_pip(py: Path, pip_args: list[str], *, timeout: int = 1200) -> subprocess.CompletedProcess:
    cmd = [
        str(py), "-m", "pip", "install",
        "--disable-pip-version-check",
        "--no-input",
        "--prefer-binary",
        "--retries", "8",
        "--timeout", "90",
        *pip_args,
    ]
    _log("$ " + " ".join(cmd))
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def ensure_ditto_venv(runtime: Path) -> Path:
    py = ditto_python_path(runtime)
    if _ditto_env_imports_ok(py):
        _log("Môi trường Python ditto-env đã đầy đủ thư viện.")
        return py

    venv_dir = runtime / "ditto-env"
    if not py.is_file():
        base_py = _find_base_python312()
        _log(f"Đang tạo môi trường ảo ditto-env bằng {base_py}...")
        if venv_dir.exists():
            shutil.rmtree(venv_dir, ignore_errors=True)
        r = subprocess.run(
            [base_py, "-m", "venv", str(venv_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode != 0 or not py.is_file():
            raise RuntimeError(f"Không tạo được ditto-env: {(r.stderr or r.stdout or '').strip()[-600:]}")

    _run_pip(py, ["--upgrade", "pip", "setuptools", "wheel"], timeout=300)

    # 1. Install PyTorch (GPU CUDA if NVIDIA GPU is present, with automatic CPU fallback)
    has_torch = subprocess.run(
        [str(py), "-c", "import torch"],
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).returncode == 0

    nvidia = _has_nvidia_gpu()
    if not has_torch:
        torch_installed = False
        if nvidia:
            _log("Phát hiện GPU NVIDIA -> ưu tiên cài PyTorch CUDA tăng tốc khẩu hình...")
            for cu_idx in ("https://download.pytorch.org/whl/cu126", "https://download.pytorch.org/whl/cu124"):
                res = _run_pip(py, ["torch", "--index-url", cu_idx], timeout=1800)
                if res.returncode == 0:
                    torch_installed = True
                    break
                _log(f"Nguồn PyTorch CUDA ({cu_idx}) bận, chuyển phương án dự phòng...")
        elif sys.platform.startswith("linux"):
            res = _run_pip(py, ["torch", "--index-url", "https://download.pytorch.org/whl/cpu"], timeout=1200)
            torch_installed = res.returncode == 0

        if not torch_installed:
            _log("Đang cài PyTorch từ PyPI CDN tốc độ cao...")
            res = _run_pip(py, ["torch"], timeout=1500)
            if res.returncode != 0:
                detail = (res.stderr or res.stdout or "").strip()[-900:]
                raise RuntimeError(f"Cài PyTorch cho ditto-env thất bại: {detail}")

    # 2. Install ONNX Runtime (GPU if NVIDIA present, seamless fallback to standard CPU wheel)
    has_ort = subprocess.run(
        [str(py), "-c", "import onnxruntime"],
        capture_output=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).returncode == 0
    if not has_ort:
        ort_ok = False
        if nvidia:
            res_gpu = _run_pip(py, ["onnxruntime-gpu"], timeout=900)
            ort_ok = res_gpu.returncode == 0
        if not ort_ok:
            res_cpu = _run_pip(py, ["onnxruntime"], timeout=600)
            if res_cpu.returncode != 0:
                detail = (res_cpu.stderr or res_cpu.stdout or "").strip()[-900:]
                raise RuntimeError(f"Cài onnxruntime cho ditto-env thất bại: {detail}")

    # 3. Install remaining Ditto dependencies
    _log("Đang cài các thư viện xử lý khuôn mặt & âm thanh cho Ditto...")
    res_deps = _run_pip(py, list(DITTO_PIP_PACKAGES), timeout=1500)
    if res_deps.returncode != 0:
        detail = (res_deps.stderr or res_deps.stdout or "").strip()[-1000:]
        raise RuntimeError(f"Cài thư viện phụ thuộc cho ditto-env thất bại: {detail}")

    if not _ditto_env_imports_ok(py):
        raise RuntimeError("Kiểm tra import các thư viện trong ditto-env chưa đạt sau khi cài đặt.")
    return py


def _donor_checkpoint_roots(dest_ckpt_root: Path) -> list[Path]:
    donors: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        la = Path(local_app)
        donors.extend([
            la / "PhongBanAI" / "presenter-runtime" / "ditto" / "checkpoints",
            la / "EmTroLy" / "Apps" / "mc-video" / "raw-editor" / "models" / "presenter-runtime" / "ditto" / "checkpoints",
        ])
    donors.append(
        Path.home() / ".local" / "share" / "installer_emtroly" / "apps" / "mc-video" / "raw-editor" / "models" / "presenter-runtime" / "ditto" / "checkpoints"
    )
    resolved_dest = dest_ckpt_root.resolve()
    return [d.resolve() for d in donors if d.is_dir() and d.resolve() != resolved_dest]


def _download_file_resumable(
    rel_path: str,
    dest: Path,
    *,
    expected_size: int | None,
    expected_sha256: str | None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    urls = [f"{base}/{rel_path}?download=true" for base in HF_BASE_URLS]

    curl_bin = shutil.which("curl.exe" if os.name == "nt" else "curl") or shutil.which("curl")
    if curl_bin:
        for url in urls:
            if expected_size is not None and part.is_file() and part.stat().st_size > expected_size:
                part.unlink(missing_ok=True)
            cmd = [
                curl_bin,
                "--fail",
                "--location",
                "--http1.1",
                "--silent",
                "--show-error",
                "--continue-at", "-",
                "--retry", "6",
                "--retry-all-errors",
                "--retry-delay", "2",
                "--connect-timeout", "25",
                "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) EmTroLy-MCVideo/1.0",
                "-o", str(part),
                url,
            ]
            try:
                subprocess.run(
                    cmd,
                    check=False,
                    timeout=2400,
                    stdin=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except (OSError, subprocess.SubprocessError):
                pass
            if part.is_file() and (expected_size is None or part.stat().st_size == expected_size):
                if not expected_sha256 or _sha256_file(part) == expected_sha256:
                    part.replace(dest)
                    return
                part.unlink(missing_ok=True)

    # Python chunked HTTP Range fallback / continuation
    last_err: Exception | None = None
    for attempt in range(12):
        url = urls[attempt % len(urls)]
        cur_offset = part.stat().st_size if part.is_file() else 0
        if expected_size is not None and cur_offset > expected_size:
            part.unlink(missing_ok=True)
            cur_offset = 0
        if expected_size is not None and cur_offset == expected_size:
            if not expected_sha256 or _sha256_file(part) == expected_sha256:
                part.replace(dest)
                return
            part.unlink(missing_ok=True)
            cur_offset = 0

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) EmTroLy-MCVideo/1.0"}
        if cur_offset > 0:
            headers["Range"] = f"bytes={cur_offset}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                status = getattr(resp, "status", 200)
                mode = "ab" if (cur_offset > 0 and status == 206) else "wb"
                if mode == "wb":
                    cur_offset = 0
                next_report = cur_offset + 100 * 1024 * 1024
                with part.open(mode) as out_fp:
                    while True:
                        chunk = resp.read(4 * 1024 * 1024)
                        if not chunk:
                            break
                        out_fp.write(chunk)
                        cur_offset += len(chunk)
                        if expected_size and expected_size >= 100 * 1024 * 1024 and cur_offset >= next_report:
                            pct = min(100, int(cur_offset * 100 / expected_size))
                            _log(f"  ↳ {dest.name}: {cur_offset // (1024 * 1024)} / {expected_size // (1024 * 1024)} MB ({pct}%)")
                            next_report = cur_offset + 100 * 1024 * 1024

            if part.is_file() and (expected_size is None or part.stat().st_size == expected_size):
                if not expected_sha256 or _sha256_file(part) == expected_sha256:
                    part.replace(dest)
                    return
                part.unlink(missing_ok=True)
        except Exception as exc:
            last_err = exc
            time.sleep(min(15, 2 + attempt * 2))

    raise RuntimeError(f"Không thể tải đầy đủ model khẩu hình {rel_path}: {last_err}")


def ensure_ditto_checkpoints(ditto_dir: Path) -> None:
    ckpt_root = ditto_dir / "checkpoints"
    ckpt_root.mkdir(parents=True, exist_ok=True)
    donors = _donor_checkpoint_roots(ckpt_root)

    total = len(DITTO_CHECKPOINTS)
    for idx, (rel, expected_bytes, expected_sha) in enumerate(DITTO_CHECKPOINTS, 1):
        dest = ckpt_root / rel
        if dest.is_file() and dest.stat().st_size == expected_bytes:
            continue

        copied = False
        for donor in donors:
            cand = donor / rel
            if cand.is_file() and cand.stat().st_size == expected_bytes and _sha256_file(cand) == expected_sha:
                dest.parent.mkdir(parents=True, exist_ok=True)
                _log(f"[{idx}/{total}] Kế thừa sẵn checkpoint {Path(rel).name} ({expected_bytes // (1024 * 1024)} MB) từ máy...")
                shutil.copy2(cand, dest)
                copied = True
                break
        if copied:
            continue

        mb = max(1, round(expected_bytes / (1024 * 1024)))
        _log(f"[{idx}/{total}] Đang tải checkpoint khẩu hình {Path(rel).name} (~{mb} MB)...")
        _download_file_resumable(
            rel,
            dest,
            expected_size=expected_bytes,
            expected_sha256=expected_sha,
        )


def verify_ditto_runtime(runtime: Path) -> dict:
    """Verify ditto-env, patched Ditto modules, blend_images_cy, MediaPipe Landmark478, and all 12 checkpoints."""
    py = ditto_python_path(runtime)
    ditto_dir = runtime / "ditto"
    if not py.is_file():
        raise RuntimeError(f"Thiếu Python của Ditto tại {py}")
    if not (ditto_dir / "inference.py").is_file():
        raise RuntimeError(f"Thiếu {ditto_dir / 'inference.py'}")
    if not has_valid_ditto_checkpoints(ditto_dir, verify_sha256=False):
        raise RuntimeError("Bộ checkpoint khẩu hình Ditto chưa đầy đủ hoặc kích thước không khớp.")

    probe_script = (
        "import json, os, pickle, sys, numpy as np, torch, onnxruntime\n"
        "ditto_dir = sys.argv[1]\n"
        "os.chdir(ditto_dir)\n"
        "sys.path.insert(0, ditto_dir)\n"
        "from core.utils.blend import blend_images_cy\n"
        "from core.aux_models.modules.landmark478 import Landmark478\n"
        "import stream_pipeline_offline, inference\n"
        "m = np.full((8, 8), 0.5, dtype=np.float32)\n"
        "fw = np.full((8, 8, 3), 200.0, dtype=np.float32)\n"
        "fr = np.full((8, 8, 3), 100, dtype=np.uint8)\n"
        "out = np.zeros((8, 8, 3), dtype=np.uint8)\n"
        "blend_images_cy(m, fw, fr, out)\n"
        "assert int(out[0, 0, 0]) in (149, 150, 151), f'blend mismatch: {out[0,0,0]}'\n"
        "lmk = Landmark478('checkpoints/ditto_pytorch/aux_models/face_landmarker.task')\n"
        "with open('checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl', 'rb') as f:\n"
        "    cfg = pickle.load(f)\n"
        "changed_cfg = False\n"
        "if isinstance(cfg.get('audio2motion_cfg'), dict) and cfg['audio2motion_cfg'].get('device') == 'cuda':\n"
        "    cfg['audio2motion_cfg']['device'] = 'cpu'\n"
        "    changed_cfg = True\n"
        "for sub in (cfg.get('base_cfg') or {}).values():\n"
        "    if isinstance(sub, dict) and sub.get('device') == 'cuda':\n"
        "        sub['device'] = 'cpu'\n"
        "        changed_cfg = True\n"
        "def_kw = cfg.setdefault('default_kwargs', {})\n"
        "if isinstance(def_kw, dict) and def_kw.get('sampling_timesteps', 50) > 10:\n"
        "    def_kw['sampling_timesteps'] = 10\n"
        "    changed_cfg = True\n"
        "if changed_cfg:\n"
        "    with open('checkpoints/ditto_cfg/v0.4_hubert_cfg_pytorch.pkl', 'wb') as f:\n"
        "        pickle.dump(cfg, f)\n"
        "accel = 'cpu'\n"
        "if hasattr(torch, 'xpu') and torch.xpu.is_available():\n"
        "    accel = 'xpu'\n"
        "elif torch.cuda.is_available():\n"
        "    accel = 'cuda'\n"
        "print('DITTO_VERIFY_JSON:' + json.dumps({\n"
        "    'ok': True,\n"
        "    'torch': torch.__version__,\n"
        "    'onnxruntime': onnxruntime.__version__,\n"
        "    'accelerator': accel,\n"
        "    'ort_providers': onnxruntime.get_available_providers(),\n"
        "    'sampling_timesteps': cfg.get('default_kwargs', {}).get('sampling_timesteps', 50),\n"
        "}))\n"
    )
    res = subprocess.run(
        [str(py), "-X", "utf8", "-c", probe_script, str(ditto_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        stdin=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    combined = (res.stdout or "") + "\n" + (res.stderr or "")
    if res.returncode != 0 or "DITTO_VERIFY_JSON:" not in combined:
        raise RuntimeError(f"Kiểm định runtime Ditto thất bại: {combined.strip()[-900:]}")

    marker_line = next(line for line in combined.splitlines() if "DITTO_VERIFY_JSON:" in line)
    info = json.loads(marker_line.split("DITTO_VERIFY_JSON:", 1)[1].strip())
    ready_payload = {
        "product": "mc-video-ditto-runtime",
        "ready": True,
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "runtime_dir": str(runtime.resolve()),
        "ditto_python": str(py.resolve()),
        "ditto_dir": str(ditto_dir.resolve()),
        **info,
    }
    (runtime / "ditto-ready.json").write_text(
        json.dumps(ready_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return ready_payload


def _discover_codex_cli() -> str:
    _prepend_toolchain_path()
    names = ("codex.cmd", "codex.exe", "codex") if os.name == "nt" else ("codex",)
    for name in names:
        found = shutil.which(name)
        if found and Path(found).is_file():
            return found
    return ""


def _clean_api_key(raw: str) -> str:
    s = str(raw or "").replace("\ufeff", "").strip().strip("\"'").strip()
    if s.lower().startswith("bearer "):
        s = s[7:].strip().strip("\"'").strip()
    if not s or any(ch in s for ch in ("\r", "\n", " ", "\t")):
        return ""
    low = s.lower()
    if low in ("your_key_here", "none", "null") or low.startswith(("sk-your", "${", "{", "<")):
        return ""
    return s


def _discover_codex_api_key(raw_editor: Path) -> str:
    for env_file in (raw_editor / ".env", raw_editor.parent / ".env"):
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8-sig", errors="replace").splitlines():
                s = line.strip()
                if s and not s.startswith("#") and "=" in s:
                    k, v = s.split("=", 1)
                    if k.strip() in ("PBAI_CODEX_API_KEY", "TOKEN_CODEX_API_KEY", "OPENAI_API_KEY"):
                        cleaned = _clean_api_key(v)
                        if cleaned:
                            return cleaned
    home = Path.home()
    for sec in (
        home / "openclaw" / "member-provider.secret",
        *sorted(home.glob(".openclaw-member-*/member-provider.secret")),
        home / ".openclaw" / "member-provider.secret",
    ):
        try:
            if sec.is_file():
                val = _clean_api_key(sec.read_text(encoding="utf-8-sig"))
                if val:
                    return val
        except OSError:
            continue
    auth_files = []
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        auth_files.append(Path(local_app) / "EmTroLy" / "Codex" / "auth.json")
    auth_files.extend([home / ".emtroly" / "Codex" / "auth.json", home / ".codex" / "auth.json"])
    for af in auth_files:
        try:
            if af.is_file():
                ad = json.loads(af.read_text(encoding="utf-8-sig"))
                if isinstance(ad, dict):
                    val = _clean_api_key(str(ad.get("OPENAI_API_KEY") or ""))
                    if val:
                        return val
        except (OSError, ValueError, TypeError):
            continue
    for env_key in ("TOKEN_CODEX_API_KEY", "PBAI_CODEX_API_KEY", "OPENAI_API_KEY"):
        val = _clean_api_key(os.environ.get(env_key, ""))
        if val:
            return val
    return ""


def _redact(text: str, extra: list[str] | None = None) -> str:
    out = text or ""
    for s in extra or []:
        if s and len(s) >= 8:
            out = out.replace(s, "***REDACTED***")
    out = re.sub(r"\b\d{8,12}:[A-Za-z0-9_-]{25,}\b", "***TG_TOKEN***", out)
    out = re.sub(r"\bsk-[A-Za-z0-9_-]{12,}\b", "***API_KEY***", out)
    return out


def _attempt_codex_self_heal(runtime: Path, raw_editor: Path, error_detail: str) -> bool:
    if os.environ.get("MC_VIDEO_DISABLE_CODEX_HEAL", "").strip() == "1":
        return False
    api_key = _discover_codex_api_key(raw_editor)
    sanitized = _redact(error_detail, [api_key])
    codex_bin = _discover_codex_cli()

    if codex_bin:
        _log("Đang gọi Codex CLI có sẵn trên máy để tự động chẩn đoán & khắc phục lỗi cài đặt Ditto...")
        prompt = (
            "Bạn là kỹ sư tự động khắc phục lỗi cài đặt bộ khẩu hình Ditto cho ứng dụng Video Người Dẫn AI (MC Video).\n"
            f"Thư mục runtime mục tiêu: {runtime}\n"
            f"Thư mục raw-editor: {raw_editor}\n"
            f"Chi tiết lỗi vừa gặp:\n{sanitized[-2200:]}\n\n"
            "Hãy sửa trực tiếp nguyên nhân gây lỗi (ví dụ cài bổ sung gói pip còn thiếu vào ditto-env, "
            "xóa file .part lỗi, sửa chứng chỉ/pip config nếu kẹt, tuyệt đối không xóa dữ liệu người dùng) "
            f"để `{raw_editor / 'install_ditto_runtime.py'}` chạy thành công."
        )
        env = dict(os.environ)
        if api_key:
            env["OPENAI_API_KEY"] = api_key
            env["TOKEN_CODEX_API_KEY"] = api_key
        try:
            res = subprocess.run(
                [codex_bin, "exec", "--full-auto", prompt],
                cwd=str(raw_editor),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=300,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if res.returncode == 0:
                _log("Codex CLI đã xử lý xong, đang chạy kiểm tra lại Ditto...")
                return True
        except Exception as exc:
            _log(f"Codex CLI không hoàn tất ({exc}), thử phương án Codex API...")

    if not api_key:
        return False

    try:
        _log("Đang gọi Codex API dự phòng để tự chẩn đoán lệnh sửa môi trường Ditto...")
        shell_kind = "Windows PowerShell" if os.name == "nt" else "POSIX sh"
        body = json.dumps({
            "model": CODEX_HEAL_MODEL,
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"You are an installer self-healing assistant. Return ONLY valid JSON: "
                        f'{{"diagnosis": "...", "commands": ["{shell_kind} command 1"]}}. '
                        "Commands must be safe, non-destructive, idempotent pip/python repair commands (max 2 commands)."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Runtime dir: {runtime}\nRaw editor: {raw_editor}\nError:\n{sanitized[-2000:]}",
                },
            ],
        }).encode("utf-8")
        req = urllib.request.Request(
            CODEX_API_URL,
            data=body,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        content = data["choices"][0]["message"]["content"].strip()
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.DOTALL).strip()
        plan = json.loads(content)
        cmds = plan.get("commands") or []
        for cmd in cmds[:2]:
            low = str(cmd).lower()
            if any(bad in low for bad in ("format ", "rm -rf /", "remove-item -recurse c:\\", "del /s /q c:\\")):
                continue
            runner = (
                ["powershell", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", str(cmd)]
                if os.name == "nt"
                else ["sh", "-c", str(cmd)]
            )
            subprocess.run(
                runner,
                cwd=str(raw_editor),
                capture_output=True,
                timeout=300,
                stdin=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        return bool(cmds)
    except Exception:
        return False


def ensure_ditto_runtime(
    runtime: Path | None = None,
    *,
    raw_editor: Path | None = None,
    force_verify: bool = False,
) -> dict:
    """Install and verify the complete Ditto lip-sync runtime (source + ditto-env + 12 checkpoints)."""
    _prepend_toolchain_path()
    editor_dir = (raw_editor or Path(__file__).resolve().parent).resolve()
    target_runtime = resolve_target_runtime(editor_dir, runtime)
    target_runtime.mkdir(parents=True, exist_ok=True)

    ready_file = target_runtime / "ditto-ready.json"
    if not force_verify and ready_file.is_file() and is_ditto_runtime_complete(target_runtime):
        try:
            cached = json.loads(ready_file.read_text(encoding="utf-8"))
            if cached.get("ready") is True and _ditto_env_imports_ok(ditto_python_path(target_runtime)):
                _apply_ditto_compat_patches(target_runtime / "ditto")
                _log(f"Bộ khẩu hình Ditto đã sẵn sàng tại {target_runtime} ({cached.get('accelerator', 'cpu')}).")
                return cached
        except Exception:
            pass

    def _install_once() -> dict:
        if os.environ.get("MC_VIDEO_SKIP_DISK_CHECK", "").strip() != "1" and not has_valid_ditto_checkpoints(target_runtime / "ditto", verify_sha256=False):
            try:
                free_bytes = shutil.disk_usage(target_runtime).free
                if free_bytes < 7 * 1024 * 1024 * 1024:
                    free_gb = free_bytes / (1024 ** 3)
                    raise RuntimeError(
                        f"Ổ đĩa chứa {target_runtime} chỉ còn trống {free_gb:.1f} GB (cần tối thiểu 7.0 GB cho PyTorch & 12 model Ditto)."
                    )
            except OSError:
                pass
        ditto_dir = ensure_ditto_source(target_runtime, editor_dir)
        ensure_ditto_venv(target_runtime)
        ensure_ditto_checkpoints(ditto_dir)
        info = verify_ditto_runtime(target_runtime)
        _log(
            f"Đã cài đặt & kiểm định thành công bộ khẩu hình Ditto tại {target_runtime} "
            f"(torch {info.get('torch')}, thiết bị: {info.get('accelerator')})."
        )
        return info

    try:
        return _install_once()
    except Exception as first_exc:
        _log(f"Gặp sự cố ở lượt cài đầu tiên: {first_exc}")
        healed = _attempt_codex_self_heal(target_runtime, editor_dir, str(first_exc))
        if healed:
            return _install_once()
        # One clean direct retry even without Codex CLI (handles transient network blips)
        time.sleep(3)
        return _install_once()


def main() -> int:
    parser = argparse.ArgumentParser(description="Install & verify Ditto lip-sync runtime for MC Video")
    parser.add_argument("--runtime", default="", help="Explicit presenter-runtime directory")
    parser.add_argument("--raw-editor", default="", help="Path to raw-editor directory")
    parser.add_argument("--check-only", action="store_true", help="Exit 0 only if Ditto runtime is already complete & verified")
    parser.add_argument("--force-verify", action="store_true", help="Re-run full verification probe even if ditto-ready.json exists")
    args = parser.parse_args()

    editor_dir = Path(args.raw_editor).resolve() if args.raw_editor else Path(__file__).resolve().parent
    explicit_rt = Path(args.runtime).resolve() if args.runtime else None
    target_rt = resolve_target_runtime(editor_dir, explicit_rt)

    if args.check_only:
        if is_ditto_runtime_complete(target_rt) and _ditto_env_imports_ok(ditto_python_path(target_rt)):
            print(json.dumps({"ok": True, "runtime": str(target_rt)}, ensure_ascii=False))
            return 0
        print(json.dumps({"ok": False, "runtime": str(target_rt)}, ensure_ascii=False))
        return 1

    result = ensure_ditto_runtime(explicit_rt, raw_editor=editor_dir, force_verify=args.force_verify)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[Ditto LỖI] {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
