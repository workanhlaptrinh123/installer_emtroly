#!/usr/bin/env python3
from pathlib import Path
import argparse, json, os, shutil, importlib.util

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--target'); ap.add_argument('--telegram-config', default=''); ap.add_argument('--telegram-mode', default=''); ap.add_argument('--bot-token', default=''); ap.add_argument('--owner-ids', default=''); ap.add_argument('--group-ids', default=''); args=ap.parse_args()
    root=Path(args.target) if args.target else Path(os.environ.get('LOCALAPPDATA', Path.home()))/'EmTroLy'/'Apps'/'blender-video'
    src=Path(__file__).resolve().parents[1]; root.mkdir(parents=True, exist_ok=True)
    for name in ('blender_app','openclaw-plugin','skills','README.md','module.json'):
        source=src/name; dest=root/name
        if source.is_dir(): shutil.copytree(source,dest,dirs_exist_ok=True)
        else: shutil.copy2(source,dest)
    (root/'blender-video.runtime.json').write_text(json.dumps({'product':'blender-video','version':'1.0.0','entrypoint':str(root/'blender_app'/'cli.py')},ensure_ascii=False,indent=2),encoding='utf-8')
    if args.bot_token:
        token_file = root / 'telegram.token'
        token_file.write_text(args.bot_token.strip() + '\n', encoding='utf-8')
        try: token_file.chmod(0o600)
        except OSError: pass
    if any((args.telegram_config, args.telegram_mode, args.bot_token, args.owner_ids, args.group_ids)):
        access = src.parent / 'video_telegram_access.py'
        if access.is_file():
            spec = importlib.util.spec_from_file_location('emtroly_video_telegram_access', access); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            configured = os.environ.get('OPENCLAW_CONFIG_PATH', '').strip()
            state = Path(configured).expanduser().resolve().parent if configured else Path(os.environ.get('USERPROFILE', Path.home())) / 'openclaw'
            mod.apply_video_app_telegram_config(state_dir=state, app_id='blender-video', requested_mode=args.telegram_mode, bot_token=args.bot_token, owner_ids=args.owner_ids, group_ids=args.group_ids, account_id_override='trolyblendervideo', agent_id_override='blender-video-creator', plugin_dir=root/'openclaw-plugin', plugin_extra_config={'blenderVideoDir': str(root)}, prepend_plugin_path=True, preserve_saved_when_unspecified=False)
    print(f'Installed Blender Video to {root}')
if __name__=='__main__': main()
