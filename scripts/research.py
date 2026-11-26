"""Initial cloud research runner.

This scaffold intentionally makes no API calls. It verifies configuration
before the research implementation is added.
"""
import os
import sys


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    model = os.getenv("GEMINI_MODEL")

    missing = []
    if not api_key:
        missing.append("GEMINI_API_KEY")
    if not model:
        missing.append("GEMINI_MODEL")

    if missing:
        print("Configuration is incomplete. Missing GitHub Actions secrets: "
              + ", ".join(missing))
        print("No external API calls were made.")
        return 1

    print(f"Configuration detected for model: {model}")
    print("Scaffold only: no research request has been sent and no content was published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
