"""Patch the exported fire alarm rule chain with real notification UUIDs (offline).

The exported rule chain cannot carry tenant UUIDs, so its Send Notification node keeps
all-zero placeholders. Create the `Fire Alarm Critical Notification` rule-node template
and the `Fire Alarm Operators` platform-users target once in the CoreIOT UI, then pass
their UUIDs here. This script makes no network calls and touches no tenant state: it only
writes a separately named copy of fire_alarm_detection.json that you import under
**Rule chains**.

Usage:
    python3 configure_notifications.py --template-id <uuid> --target-id <uuid>
    python3 configure_notifications.py --print-only --template-id <uuid> --target-id <uuid>
"""

import argparse
import json
import sys
import uuid
from pathlib import Path

CHAIN_FILE = Path(__file__).with_name('fire_alarm_detection.json')
NOTIFICATION_NODE = 'Notify Fire Alarm'
DISCORD_NODE = 'Send Discord Notification'


def uuid_arg(value):
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise argparse.ArgumentTypeError(f'{value!r} is not a UUID') from None


def load_chain():
    chain = json.loads(CHAIN_FILE.read_text(encoding='utf-8'))
    nodes = chain.get('metadata', {}).get('nodes', [])
    node = next((item for item in nodes if item.get('name') == NOTIFICATION_NODE), None)
    if node is None:
        raise ValueError(f'{CHAIN_FILE.name} has no {NOTIFICATION_NODE} rule node')
    return chain, node


def patch_chain(chain, notification_node, template_id=None, target_id=None, discord_webhook=None):
    if template_id and target_id:
        configuration = notification_node.get('configuration')
        if not isinstance(configuration, dict):
            raise ValueError(f'{NOTIFICATION_NODE} has no configuration object')
        configuration['templateId'] = {'entityType': 'NOTIFICATION_TEMPLATE', 'id': template_id}
        configuration['targets'] = [target_id]
        info = notification_node.get('additionalInfo')
        if isinstance(info, dict):
            info['description'] = (
                'Sends one notification per Created alarm using the rule-node template '
                'and tenant notification target provisioned in CoreIOT.'
            )

    if discord_webhook:
        nodes = chain.get('metadata', {}).get('nodes', [])
        discord_node = next((item for item in nodes if item.get('name') == DISCORD_NODE), None)
        if discord_node is None:
            raise ValueError(f'{CHAIN_FILE.name} has no {DISCORD_NODE} rule node')
        d_cfg = discord_node.get('configuration')
        if not isinstance(d_cfg, dict):
            raise ValueError(f'{DISCORD_NODE} has no configuration object')
        d_cfg['restEndpointUrlPattern'] = discord_webhook.strip()

    return chain


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--template-id', type=uuid_arg, default=None,
                        help='rule-node notification template UUID from CoreIOT')
    parser.add_argument('--target-id', type=uuid_arg, default=None,
                        help='notification target UUID from CoreIOT')
    parser.add_argument('--discord-webhook', default=None,
                        help='optional Discord Webhook URL for Send Discord Notification (T13)')
    parser.add_argument('--print-only', action='store_true',
                        help='accepted for compatibility; the script is always offline')
    parser.add_argument('--output', type=Path,
                        help='patched chain file (default: fire_alarm_detection.provisioned.json)')
    parser.add_argument('--force', action='store_true',
                        help='overwrite an existing --output file')
    args = parser.parse_args()

    if bool(args.template_id) != bool(args.target_id):
        parser.error('--template-id and --target-id must be provided together')
    if not args.template_id and not args.discord_webhook:
        parser.error('provide (--template-id and --target-id) and/or --discord-webhook')

    output = args.output or CHAIN_FILE.with_name('fire_alarm_detection.provisioned.json')
    if output.resolve() == CHAIN_FILE.resolve():
        print(f'ERROR: --output must not be the exported template {CHAIN_FILE.name}',
              file=sys.stderr)
        return 2
    if output.exists() and not args.force:
        print(f'ERROR: {output} already exists; pick another --output or pass --force',
              file=sys.stderr)
        return 2

    try:
        chain, notification_node = load_chain()
        patch_chain(chain, notification_node, args.template_id, args.target_id, args.discord_webhook)
        output.write_text(json.dumps(chain, indent=2, ensure_ascii=False) + '\n',
                          encoding='utf-8')
    except (OSError, ValueError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    print(f'Wrote {output} (import it under Rule chains).')
    return 0


if __name__ == '__main__':
    sys.exit(main())
