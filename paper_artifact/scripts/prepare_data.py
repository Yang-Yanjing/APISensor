"""Import benchmark inputs from the author's released ZIP; never overwrite inputs."""
import argparse
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='Original APIDiscovery.zip from Figshare')
    parser.add_argument('--source', type=Path, help='Extracted APIGraphSense directory')
    args = parser.parse_args()
    if bool(args.archive) == bool(args.source):
        parser.error('Supply exactly one of --archive and --source')
    expected = json.loads((ROOT / 'inputs.json').read_text(encoding='utf-8'))
    archive = zipfile.ZipFile(args.archive) if args.archive else None
    for item in expected:
        relative = item['path']
        output = ROOT / 'data' / relative
        if output.exists():
            data = output.read_bytes()
        elif archive:
            matches = [n for n in archive.namelist() if n.replace('\\', '/').endswith('/' + relative) or n == relative]
            if len(matches) != 1:
                raise ValueError(f'Expected one ZIP member for {relative}, found {len(matches)}')
            data = archive.read(matches[0])
        else:
            data = (args.source / relative).read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        if digest != item['sha256']:
            raise ValueError(f'Input hash differs: {relative}. Refusing to replace or relabel it.')
        if not output.exists():
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(data)
        print(f'OK {relative} ({len(data):,} bytes)')
    if archive:
        archive.close()


if __name__ == '__main__':
    main()
