"""Start TimescaleDB, wait for health, then initialize/import using the ingestion container.

Downloads gaps by default. Pass --skip-gap-download for a local CSV import only.
Requires Docker Compose v2 and a root .env. Does not require local pip packages.
"""
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main():
    if not (ROOT / '.env').is_file():
        raise SystemExit('Copy .env.example to .env and set db_password before starting.')
    command = ['docker', 'compose', '--env-file', str(ROOT / '.env'), '-f', str(ROOT / 'compose.yaml')]
    subprocess.run(command + ['up', '-d', '--build', '--wait', 'db'], cwd=ROOT, check=True)
    subprocess.run(command + ['build', 'ingest'], cwd=ROOT, check=True)
    subprocess.run(command + ['run', '--rm', 'ingest', 'python', 'scripts/bootstrap_database.py',
                              *sys.argv[1:]], cwd=ROOT, check=True)


if __name__ == '__main__':
    main()
