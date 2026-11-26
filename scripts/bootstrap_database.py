"""Create tables, import historical CSVs, then fill gaps using HCDP."""
import argparse
from pathlib import Path

from create_tables import create_tables
from import_historical import import_data
from ingestion_common import ROOT, configure
from download_gap_data import main as download_gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file', type=Path)
    parser.add_argument('--source-dir', type=Path, default=ROOT / 'database/sources')
    gap_mode = parser.add_mutually_exclusive_group()
    gap_mode.add_argument('--download-gaps', dest='download_gaps', action='store_true', default=True,
                          help='Download gaps after import (default)')
    gap_mode.add_argument('--skip-gap-download', dest='download_gaps', action='store_false',
                          help='Create tables and import CSVs only')
    parser.add_argument('--start', help='Inclusive gap-download start date')
    parser.add_argument('--end', help='Inclusive gap-download end date')
    parser.add_argument('--max-requests', type=int, default=0)
    args = parser.parse_args()
    if (args.start or args.end or args.max_requests) and not args.download_gaps:
        parser.error('Gap date/request options require --download-gaps')
    configure(args.env_file)
    create_tables()
    import_data(args.source_dir)
    if args.download_gaps:
        download_args = ['--max-requests', str(args.max_requests)]
        for flag, value in [('--start', args.start), ('--end', args.end), ('--env-file', args.env_file)]:
            if value:
                download_args.extend([flag, str(value)])
        return download_gaps(download_args)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
