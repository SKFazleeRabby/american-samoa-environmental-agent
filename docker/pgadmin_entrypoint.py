"""Register the Compose database without putting its password in servers.json."""
import json
import os
from pathlib import Path
import sys


def server_definitions(environ):
    return {'Servers': {'1': {
        'Name': 'Drought Database',
        'Group': 'Servers',
        'Host': 'db',
        'Port': 5432,
        'MaintenanceDB': environ.get('DB_NAME', 'drought'),
        'Username': environ.get('DB_USER', 'drought'),
        'SSLMode': 'prefer',
    }}}


def main():
    destination = Path(os.environ.get('PGADMIN_SERVER_JSON_FILE', '/tmp/servers.json'))
    destination.write_text(json.dumps(server_definitions(os.environ)), encoding='utf-8')
    os.execv('/entrypoint.sh', ['/entrypoint.sh', *sys.argv[1:]])


if __name__ == '__main__':
    main()
