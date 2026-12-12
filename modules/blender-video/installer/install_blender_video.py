#!/usr/bin/env python3
from pathlib import Path
import argparse, json, os, shutil

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--target'); args=ap.parse_args()
    root=Path(args.target) if args.target else Path(os.environ.get('LOCALAPPDATA', Path.home()))/'EmTroLy'/'Apps'/'blender-video'
    src=Path(__file__).resolve().parents[1]; root.mkdir(parents=True, exist_ok=True)
    for name in ('blender_app','README.md','module.json'):
        source=src/name; dest=root/name
        if source.is_dir(): shutil.copytree(source,dest,dirs_exist_ok=True)
        else: shutil.copy2(source,dest)
    (root/'blender-video.runtime.json').write_text(json.dumps({'product':'blender-video','version':'1.0.0','entrypoint':str(root/'blender_app'/'cli.py')},ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Installed Blender Video to {root}')
if __name__=='__main__': main()
