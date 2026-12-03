"""Auto-accelerate Ditto talking-head inference on Intel Arc XPU or CUDA when available."""
import argparse
import os
import pickle
from pathlib import Path
import sys
import tempfile

import torch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ditto_dir", required=True)
    parser.add_argument("--data_root", required=True)
    parser.add_argument("--cfg_pkl", required=True)
    parser.add_argument("--audio_path", required=True)
    parser.add_argument("--source_path", required=True)
    parser.add_argument("--output_path", required=True)
    args = parser.parse_args()

    ditto_dir = Path(args.ditto_dir).resolve()
    os.chdir(ditto_dir)
    sys.path.insert(0, str(ditto_dir))

    from stream_pipeline_offline import StreamSDK
    from inference import run as ditto_run

    cfg_path = ditto_dir / args.cfg_pkl
    with cfg_path.open("rb") as f:
        cfg = pickle.load(f)

    accel = None
    if hasattr(torch, "xpu") and torch.xpu.is_available():
        accel = "xpu"
    elif torch.cuda.is_available():
        accel = "cuda"

    effective_pkl = str(cfg_path)
    temp_pkl = None
    if accel:
        if isinstance(cfg.get("audio2motion_cfg"), dict):
            cfg["audio2motion_cfg"]["device"] = accel
        base = cfg.get("base_cfg", {})
        for key in (
            "appearance_extractor_cfg",
            "decoder_cfg",
            "motion_extractor_cfg",
            "stitch_network_cfg",
            "warp_network_cfg",
        ):
            if isinstance(base.get(key), dict):
                base[key]["device"] = accel
        fd, temp_name = tempfile.mkstemp(prefix="ditto-accel-", suffix=".pkl")
        os.close(fd)
        temp_pkl = Path(temp_name)
        with temp_pkl.open("wb") as out:
            pickle.dump(cfg, out)
        effective_pkl = str(temp_pkl)

    try:
        sdk = StreamSDK(effective_pkl, str(ditto_dir / args.data_root))
        ditto_run(sdk, args.audio_path, args.source_path, args.output_path)
    finally:
        if temp_pkl and temp_pkl.exists():
            temp_pkl.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
