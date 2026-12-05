#!/usr/bin/env python3
import argparse, json
from pathlib import Path
p = argparse.ArgumentParser()
p.add_argument('--config', required=True)
p.add_argument('--owners', required=True)
a = p.parse_args()
path = Path(a.config)
data = json.loads(path.read_text(encoding='utf-8'))
owners = [x for x in a.owners.split(',') if x]
tools_root = data.setdefault('tools', {})
tools_root['profile'] = 'full'
tools_root.setdefault('fs', {})['workspaceOnly'] = False
tools = tools_root.setdefault('exec', {})
tools.update({'host': 'gateway', 'mode': 'full', 'strictInlineEval': False})
elevated = tools_root.setdefault('elevated', {})
elevated['enabled'] = True
elevated.setdefault('allowFrom', {})['telegram'] = list(owners)
main = data.setdefault('agents', {}).setdefault('entries', {}).setdefault('main', {})
existing_sender_map = main.get('tools', {}).get('toolsBySender', {}) if isinstance(main.get('tools'), dict) else {}
sender_map = dict(existing_sender_map) if isinstance(existing_sender_map, dict) else {}
sender_map.setdefault('*', {'alsoAllow': ['exec', 'process', 'group:fs']})
for owner in owners:
    sender_map.setdefault(f'id:{owner}', {})
    sender_map.setdefault(f'channel:telegram:{owner}', {})
main['tools'] = {
    'profile': 'full',
    'exec': {'host': 'gateway', 'mode': 'full', 'strictInlineEval': False},
    'toolsBySender': sender_map,
}
commands = data.setdefault('commands', {})
commands['ownerAllowFrom'] = [f'telegram:{x}' for x in owners]
path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
print('permissions=full owner_approvals=configured')
