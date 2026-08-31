"""Live trading entrypoint (refused)."""
from __future__ import annotations

import sys


def main() -> int:
    """Live trading is disabled in this scaffold."""
    print("❌ Live trading is disabled.")
    print("This scaffold does not support live trading yet.")
    print("Use 'paper' mode for testing on testnet.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
