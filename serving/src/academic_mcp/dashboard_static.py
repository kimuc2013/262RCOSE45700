"""Read the packaged Next.js export; no credentials or API data are built into it."""
import mimetypes
from pathlib import Path

EXPORT_ROOT = Path(__file__).with_name('dashboard_assets') / 'next'


def read_static(path):
    if path != 'index.html' and not path.startswith('_next/'):
        return None
    if '\\' in path or any(part in ('.', '..') for part in path.split('/')):
        return None
    root = EXPORT_ROOT.resolve()
    file = (root / path).resolve()
    if not file.is_relative_to(root) or not file.is_file():
        return None
    mime = mimetypes.guess_type(file.name)[0] or 'application/octet-stream'
    return file.read_bytes(), mime
