"""Copy the application's masking rules into the MCP package.

The package is installed on its own and imports nothing from ``bionodulo``,
so it carries a copy of the two modules that say what a reader may not see of
a workflow. Run this after any change to them, from any directory:
python mcp/scripts/vendor_masking.py. ``tests/contract/test_inline_secret_text.py``
fails while a copy differs from its source.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "mcp" / "src" / "bionodulo_mcp" / "_vendored"
SOURCES = ("bionodulo/contract/secret_keys.py", "bionodulo/core/credentials.py")
_IMPORT = "from bionodulo.contract.secret_keys import ("


def vendored_files() -> dict[str, str]:
    """The text of each copy, by its file name."""
    copies = {}
    for source in SOURCES:
        text = (ROOT / source).read_text(encoding="utf-8").replace(_IMPORT, "from .secret_keys import (")
        if "\nfrom bionodulo" in text or "\nimport bionodulo" in text:
            raise ValueError(f"{source} imports another module of the application: copy that one too")
        header = f"# Copied from {source} by mcp/scripts/vendor_masking.py. Do not edit: change the source and copy again.\n"
        copies[Path(source).name] = header + text
    return copies


def main() -> None:
    for name, text in vendored_files().items():
        (TARGET / name).write_text(text, encoding="utf-8", newline="\n")
        print(TARGET / name)


if __name__ == "__main__":
    main()
