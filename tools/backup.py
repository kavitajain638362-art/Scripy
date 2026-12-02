"""Create a consistent SQLite backup while the services are running."""
import argparse
from pathlib import Path
import sqlite3

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('source',type=Path)
parser.add_argument('destination',type=Path)
args=parser.parse_args()
if not args.source.is_file():parser.error('Source database does not exist.')
if args.destination.exists():parser.error('Destination already exists; choose a new backup filename.')
args.destination.parent.mkdir(parents=True,exist_ok=True)
with sqlite3.connect(args.source.resolve().as_uri()+'?mode=ro',uri=True) as source, sqlite3.connect(args.destination) as target:
    source.backup(target)
    assert target.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
print(f'Backup verified: {args.destination.resolve()}')
