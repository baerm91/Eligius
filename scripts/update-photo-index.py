"""Run via plink on the photo host. Publish only a complete scan."""
import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path("/srv/http/eligius/public/fotos/LSNOE")
# The web container sees the static volume but not the host photo mount.
# Keep the index private to the application user, inaccessible to nginx.
PUBLISH = """
import json, os, sys, tempfile
from pathlib import Path
folder = Path('/app/static/.eligius-private')
folder.mkdir(mode=0o700, exist_ok=True)
if folder.is_symlink() or folder.stat().st_mode & 0o077:
    raise RuntimeError('Unsafe photo index directory')
data = json.load(sys.stdin)
target = folder / 'photos.json'
with tempfile.NamedTemporaryFile(dir=folder, delete=False, mode='w') as f:
    json.dump(data, f)
os.replace(f.name, target)
"""


def scan(root, section):
    paths = []
    def fail(error):
        raise error

    base = root / section
    if base.is_symlink():
        raise ValueError(base)
    for folder, dirs, names in os.walk(base, onerror=fail):
        dirs[:] = [d for d in dirs if d == 'thumbnails' or re.fullmatch(r'[0-9]+-[0-9]+', d)]
        for name in names:
            if not re.fullmatch(r'[\w-][\w.-]*\.(jpg|webp)', name):
                continue
            path = Path(folder) / name
            if not path.is_symlink() and path.is_file() and path.stat().st_size:
                paths.append('/fotos/LSNOE/' + path.relative_to(root).as_posix())
    if not paths:
        raise RuntimeError(f'{section} leer. Bisherige Liste bleibt erhalten.')
    jpg = sum(p.endswith('.jpg') for p in paths)
    print(f'{section}: {jpg} JPG, {len(paths)-jpg} WebP')
    return paths


if __name__ == '__main__':
    files = scan(ROOT, 'RA') + scan(ROOT, 'UHA')
    subprocess.run(['docker', 'exec', '-i', 'eligius-webapp-1', '/venv/bin/python', '-c', PUBLISH],
                   input=json.dumps(files).encode(), check=True)
