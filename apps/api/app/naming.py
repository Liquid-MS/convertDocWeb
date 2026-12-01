from __future__ import annotations

import re
from pathlib import Path

_FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def suffix_of(filename: str) -> str:
    return Path(filename or "").suffix.lower()


def download_stem(filename: str) -> str:
    stem = Path(filename or "").stem
    stem = _FORBIDDEN.sub("", stem).strip().strip(".")
    return stem or "转换结果"
