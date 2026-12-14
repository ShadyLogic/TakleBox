"""Bootstrap CLI; no inference or tool execution is enabled."""

import argparse
from collections.abc import Sequence

from taklebox import __version__


def main(argv: Sequence[str] | None = None) -> int:
    """Show version or help without contacting external services."""
    parser = argparse.ArgumentParser(
        prog="taklebox", description="Local-first MCP harness (M1 bootstrap)."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
