#!/usr/bin/env python3
"""Stop before beacon2-import when it could not load the file.

beacon2-import clears the chosen collections first, and for a file that is not
one JSON document it then imports nothing and still reports success.
"""

from __future__ import annotations

import json
import sys


def main() -> int:
    path = sys.argv[1]
    wanted = "beacon2-import needs a JSON array of records (one JSON object per record)"
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except ValueError as error:
        raise SystemExit(f"{path} is not one JSON document ({error}); {wanted}. Nothing was changed.")
    if not isinstance(data, list) or not data or not all(isinstance(record, dict) for record in data):
        raise SystemExit(f"{path} holds no list of records; {wanted}. Nothing was changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
