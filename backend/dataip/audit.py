"""Read-only inventory of explicitly selected local workbooks.

Usage: python -m backend.dataip.audit SOURCE_CODE PATH
No source values or credential material are printed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from .mapping import SOURCES
from .workbooks import preview_workbook


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('source', choices=SOURCES)
    parser.add_argument('path', type=Path)
    args = parser.parse_args()
    path = args.path.resolve(strict=True)
    before = file_hash(path)
    result = preview_workbook(path, args.source)
    after = file_hash(path)
    if before != after:
        raise RuntimeError('文件在核对过程中发生变化，请重新预览')
    print(json.dumps({'source': args.source, 'bytes': path.stat().st_size,
                      'sha256': before, **result}, ensure_ascii=False))


if __name__ == '__main__':
    main()
