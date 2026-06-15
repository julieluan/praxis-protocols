"""Allow `python3 -m claude_shield ...` to run the CLI."""

from .cli import main
import sys

if __name__ == "__main__":
    sys.exit(main())
