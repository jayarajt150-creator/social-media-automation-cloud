"""Read-only Cloudinary credential check for GitHub Actions."""
from __future__ import annotations

import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request


def main() -> int:
    cloud = os.getenv("CLOUDINARY_CLOUD_NAME", "").strip()
    api_key = os.getenv("CLOUDINARY_API_KEY", "").strip()
    api_secret = os.getenv("CLOUDINARY_API_SECRET", "").strip()

    missing = [
        name for name, value in [
            ("CLOUDINARY_CLOUD_NAME", cloud),
            ("CLOUDINARY_API_KEY", api_key),
            ("CLOUDINARY_API_SECRET", api_secret),
        ] if not value
    ]
    if missing:
        print("Missing GitHub Actions secrets: " + ", ".join(missing))
        return 1

    url = f"https://api.cloudinary.com/v1_1/{urllib.parse.quote(cloud, safe='')}/resources/image?max_results=1"
    credentials = base64.b64encode(f"{api_key}:{api_secret}".encode()).decode()
    request = urllib.request.Request(
        url,
        headers={"Authorization": f"Basic {credentials}", "Accept": "application/json"},
        method="GET",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(response.read().decode("utf-8"))
            assets = payload.get("resources", [])
            print("Cloudinary authentication succeeded.")
            print(f"Read-only Admin API check passed. Sample assets returned: {len(assets)}")
            print("No assets were uploaded, changed, or deleted.")
            return 0
    except urllib.error.HTTPError as exc:
        # Do not print request headers, credentials, or the full response body.
        print(f"Cloudinary check failed with HTTP {exc.code}. Check the three GitHub secrets and Cloudinary API access.")
        return 1
    except Exception as exc:
        print(f"Cloudinary check failed: {type(exc).__name__}. No credentials were printed.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
