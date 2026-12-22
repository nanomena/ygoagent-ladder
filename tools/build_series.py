"""Card series names in three languages, from YGOPro's strings.conf files: build_series.py ZH EN JA OUT"""

import json
from pathlib import Path
import re
import sys


def read(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        found = re.match(r"!setname\s+0x([0-9a-fA-F]+)\s+(.+)", line)
        if found:
            name = re.sub(r"（.*?）", "", found[2].split("\t")[0].split("|")[0]).strip()
            out[int(found[1], 16)] = name
    return out


if __name__ == "__main__":
    zh, en, ja, out = sys.argv[1:]
    names = [read(path) for path in (zh, en, ja)]
    merged = {f"{code:x}": [name, names[1].get(code, name), names[2].get(code, name)] for code, name in sorted(names[0].items())}
    if len(merged) < 500:
        raise SystemExit("too few series names")
    Path(out).write_text(json.dumps(merged, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
