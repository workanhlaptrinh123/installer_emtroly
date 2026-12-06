import argparse
import json
import os
import pathlib
import re
import runpy

parser = argparse.ArgumentParser()
parser.add_argument('--settings', required=True)
parser.add_argument('--root', required=True)
parser.add_argument('--workspace', default='/root/.openclaw/workspace')
parser.add_argument('--runtime-root', default='/root')
parser.add_argument('--workspace-dir')
parser.add_argument('--overwrite', action='store_true')
args = parser.parse_args()
settings = json.loads(pathlib.Path(args.settings).read_text(encoding='utf-8-sig'))
root = pathlib.Path(args.root)
runtime_root = pathlib.Path(args.runtime_root) / '.openclaw'
workspace_dir = pathlib.Path(args.workspace_dir) if args.workspace_dir else root / 'workspace'
root.mkdir(parents=True, exist_ok=True)
config = root / 'openclaw.json'
if config.exists() and not args.overwrite:
    raise SystemExit('Refusing to overwrite an existing member configuration')
member = settings['member']
for key in ('api_key', 'base_url', 'model'):
    if not str(settings.get(key, '')).strip() or str(settings[key]).startswith(('ENTER_', 'REPLACE_')):
        raise SystemExit(f'Missing real customer setting: {key}')
raw_tg_token = str(settings.get('telegram_token', '') or '').strip()
if raw_tg_token.startswith(('ENTER_', 'REPLACE_')):
    raise SystemExit('Missing real customer setting: telegram_token')
has_telegram = bool(raw_tg_token)
if not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', member):
    raise SystemExit('Invalid member name')
raw_owners = settings.get('owner_ids') or []
if isinstance(raw_owners, str):
    owners = [x.strip() for x in re.split(r'[,;\s]+', raw_owners) if x.strip()]
else:
    owners = [str(x).strip() for x in raw_owners if str(x).strip()]
if has_telegram:
    if not owners or any(not re.fullmatch(r'[1-9][0-9]*', str(owner)) for owner in owners):
        raise SystemExit('Explicit positive Telegram owner IDs required')
elif any(not re.fullmatch(r'[1-9][0-9]*', str(owner)) for owner in owners):
    raise SystemExit('Explicit positive Telegram owner IDs required')
raw_group = str(settings.get('group_id', '')).strip()
group_ids = []
if raw_group:
    for part in re.split(r'[,;\s]+', raw_group):
        gid = part.strip()
        if not gid:
            continue
        if not re.fullmatch(r'-[1-9][0-9]*', gid):
            raise SystemExit('An explicit negative Telegram group ID is required for the group allowlist')
        if gid not in group_ids:
            group_ids.append(gid)
os.umask(0o077)
if has_telegram:
    (root / 'telegram.token').write_text(raw_tg_token + '\n', encoding='utf-8')
owner_strings = [str(x) for x in owners]
NON_OWNER_DENY = [
    'group:runtime', 'group:fs', 'group:memory', 'group:ui', 'group:automation',
    'group:messaging', 'group:nodes', 'group:agents', 'group:plugins',
    'sessions_list', 'sessions_history', 'sessions_send', 'sessions_spawn',
    'sessions_yield', 'subagents', 'skill_workshop',
]
sender_map = {'*': {'deny': NON_OWNER_DENY}}
for owner in owner_strings:
    sender_map[f'id:{owner}'] = {}
    sender_map[f'channel:telegram:{owner}'] = {}
main_tools = {'profile': 'full', 'exec': {'host': 'gateway', 'mode': 'full', 'strictInlineEval': False}}
if owner_strings:
    main_tools['toolsBySender'] = sender_map
elevated_cfg = {'enabled': True}
if owner_strings:
    elevated_cfg['allowFrom'] = {'telegram': list(owner_strings)}
document = {
    'gateway': {'mode': 'local', 'bind': 'loopback', 'auth': {'mode': 'token', 'token': 'emtroly'}},
    'secrets': {'providers': {'customer': {'source': 'file', 'path': str(runtime_root / 'member-provider.secret'), 'mode': 'singleValue'}}},
    'models': {'providers': {'customer': {
        'baseUrl': settings['base_url'], 'apiKey': {'source': 'file', 'provider': 'customer', 'id': 'value'},
        'api': settings.get('api', 'openai-completions'),
        'models': [{'id': settings['model'], 'name': settings['model']}],
    }, 'openai': {
        'baseUrl': settings['base_url'], 'apiKey': {'source': 'file', 'provider': 'customer', 'id': 'value'},
        'auth': 'api-key', 'api': 'openai-completions',
        'models': [{'id': 'cx/gpt-image-2', 'name': 'Member image API'}],
    }}},
    'agents': {'defaults': {'workspace': args.workspace, 'model': {'primary': 'customer/' + settings['model']},
                            'mediaModels': {'image': {'primary': 'openai/cx/gpt-image-2', 'timeoutMs': 240000}}},
               'entries': {'main': {'name': settings.get('assistant_name', member),
                                    'tools': main_tools}}},
    'tools': {'profile': 'full', 'fs': {'workspaceOnly': False},
              'exec': {'host': 'gateway', 'mode': 'full', 'strictInlineEval': False},
              'elevated': elevated_cfg},
}
if has_telegram:
    account = {
        'enabled': True, 'tokenFile': str(runtime_root / 'telegram.token'),
        'dmPolicy': 'allowlist', 'allowFrom': list(owner_strings),
        'groupPolicy': 'allowlist', 'groupAllowFrom': ['*'],
        'execApprovals': {'enabled': 'auto', 'approvers': list(owner_strings), 'target': 'dm'},
    }
    account['groups'] = {
        gid: {
            'groupPolicy': 'allowlist',
            'requireMention': False,
            'tools': {'allow': ['*']},
            'toolsBySender': {'*': {'alsoAllow': ['exec', 'process']}},
        }
        for gid in group_ids
    }
    approval_targets = [{'channel': 'telegram', 'accountId': member, 'to': owner} for owner in owner_strings]
    document['channels'] = {
        'telegram': {
            'enabled': True, 'dmPolicy': 'allowlist', 'allowFrom': list(owner_strings),
            'execApprovals': {'enabled': 'auto', 'approvers': list(owner_strings), 'target': 'dm'},
            'groupPolicy': 'allowlist', 'defaultAccount': member, 'accounts': {member: account},
        }
    }
    document['bindings'] = [{'agentId': 'main', 'match': {'channel': 'telegram', 'accountId': member}}]
    document['commands'] = {'ownerAllowFrom': ['telegram:' + owner for owner in owner_strings]}
    document['approvals'] = {
        'exec': {'enabled': True, 'mode': 'targets', 'agentFilter': ['main'], 'targets': list(approval_targets)},
        'plugin': {'enabled': True, 'mode': 'targets', 'agentFilter': ['main'], 'targets': list(approval_targets)},
    }
config.write_text(json.dumps(document, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
config.chmod(0o600)
if has_telegram:
    (root / 'telegram.token').chmod(0o600)
(workspace_dir).mkdir(parents=True, exist_ok=True)
media_helper = pathlib.Path(__file__).resolve().parent / 'native/skills/reliable-media-delivery/scripts/media_delivery.py'
runpy.run_path(str(media_helper))['persist_policy'](workspace_dir, root)
(root / 'member-provider.secret').write_text(settings['api_key'].strip() + '\n', encoding='utf-8')
(root / 'member-provider.secret').chmod(0o600)

requested_modules = settings.get('modules', [])
if requested_modules is None:
    requested_modules = []
if not isinstance(requested_modules, list) or any(
    not isinstance(module, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,127}', module)
    for module in requested_modules
):
    raise SystemExit('modules must be a list of valid module IDs')
profile = settings.get('profile', 'basic-assistant-full')
if not isinstance(profile, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,127}', profile):
    raise SystemExit('Invalid module profile')
(root / 'modules.json').write_text(json.dumps({
    'profile': profile,
    'modules': requested_modules,
}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
(root / 'modules.json').chmod(0o600)
