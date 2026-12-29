"""Launch the existing BioNodulo MCP implementation in desktop-only mode.

The desktop backend's address is not fixed: the server finds the running
desktop app through the discovery file it writes, unless the user set
BIONODULO_DESKTOP_URL.
"""

import os

os.environ["BIONODULO_CLOUD"] = "0"
os.environ["BIONODULO_DESKTOP"] = "1"

from bionodulo_mcp.server import main  # noqa: E402


if __name__ == "__main__":
    main()
