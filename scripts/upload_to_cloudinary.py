"""Upload the generated Instagram carousel images and LinkedIn poster to Cloudinary.

This script uploads images only. It never publishes to Instagram or LinkedIn.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import cloudinary
import cloudinary.api
import cloudinary.uploader
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_FILE = ROOT / "data" / "publishing" / "latest_content.json"
EXPECTED_DIMENSIONS = (1080, 1350)
CLOUDINARY_FOLDER = "social-media-automation/instagram-carousel"
CLOUDINARY_TAGS = ["social-media-automation", "auto-generated"]


def load_package() -> dict[str, Any]:
    if not PACKAGE_FILE.exists():
        raise FileNotFoundError("Generated content package is missing.")
    package = json.loads(PACKAGE_FILE.read_text(encoding="utf-8"))
    if not isinstance(package, dict):
        raise ValueError("Generated content package must be a JSON object.")
    return package


def safe_image_path(relative_path: str) -> Path:
    normalized = relative_path.replace("\\", "/")
    candidate = (ROOT / normalized).resolve()
    try:
        candidate.relative_to(ROOT)
    except ValueError as exc:
        raise ValueError("Image path points outside the repository.") from exc
    if not candidate.is_file():
        raise FileNotFoundError(f"Carousel image is missing: {relative_path}")
    return candidate


def configure_cloudinary() -> None:
    required = ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET")
    missing = [name for name in required if not os.getenv(name, "").strip()]
    if missing:
        raise ValueError("Missing Cloudinary GitHub secrets: " + ", ".join(missing))
    cloudinary.config(
        cloud_name=os.environ["CLOUDINARY_CLOUD_NAME"].strip(),
        api_key=os.environ["CLOUDINARY_API_KEY"].strip(),
        api_secret=os.environ["CLOUDINARY_API_SECRET"].strip(),
        secure=True,
    )


def should_upload_linkedin_poster() -> bool:
    """Skip poster upload when LINKEDIN_POST_MODE is text_only or explicitly disabled."""
    if os.getenv("SKIP_POSTER_CLOUDINARY_UPLOAD", "").strip().lower() in {"1", "true", "yes"}:
        return False
    post_mode = os.getenv("LINKEDIN_POST_MODE", "native_image").strip().lower()
    return post_mode != "text_only"


def prune_old_cloudinary_assets(retention_days: int) -> int:
    """Best-effort cleanup of tagged Cloudinary assets older than retention_days."""
    if retention_days <= 0:
        return 0
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    deleted = 0
    try:
        response = cloudinary.api.resources_by_tag(CLOUDINARY_TAGS[0], max_results=100)
        resources = response.get("resources", []) if isinstance(response, dict) else []
        for asset in resources:
            if not isinstance(asset, dict):
                continue
            created_raw = asset.get("created_at")
            public_id = asset.get("public_id")
            if not isinstance(created_raw, str) or not isinstance(public_id, str):
                continue
            try:
                created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if created_at < cutoff:
                cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
                deleted += 1
    except Exception as exc:
        print(f"Warning: Cloudinary retention cleanup skipped ({type(exc).__name__}).")
        return deleted
    if deleted:
        print(f"Cloudinary retention cleanup removed {deleted} asset(s) older than {retention_days} days.")
    return deleted


def upload_carousel() -> None:
    package = load_package()
    if package.get("status") != "generated_not_published":
        raise ValueError("Content package is not in the expected generated state.")
    if package.get("safety", {}).get("cloudinary_uploaded") is True:
        raise ValueError("This content package has already been uploaded to Cloudinary.")

    instagram = package.get("instagram")
    if not isinstance(instagram, dict):
        raise ValueError("Instagram content is missing.")
    image_paths = instagram.get("image_paths")
    if not isinstance(image_paths, list) or len(image_paths) != 4:
        raise ValueError("Expected exactly four carousel image paths.")

    configure_cloudinary()

    generated_at = str(package.get("generated_at", ""))
    if not generated_at:
        raise ValueError("Generated timestamp is missing.")
    stamp = re.sub(r"[^0-9]", "", generated_at)[:14]
    if len(stamp) != 14:
        raise ValueError("Generated timestamp is invalid.")

    uploaded: list[str] = []
    assets: list[dict[str, Any]] = []
    try:
        for index, relative_path in enumerate(image_paths, start=1):
            if not isinstance(relative_path, str):
                raise ValueError(f"Image path {index} is invalid.")
            image_path = safe_image_path(relative_path)
            with Image.open(image_path) as image:
                if image.size != EXPECTED_DIMENSIONS or image.format != "PNG":
                    raise ValueError(f"Slide {index} must be a 1080x1350 PNG.")

            public_id = f"{stamp}_slide_{index:02d}"
            result = cloudinary.uploader.upload(
                str(image_path),
                folder=CLOUDINARY_FOLDER,
                public_id=public_id,
                resource_type="image",
                overwrite=False,
                unique_filename=False,
                use_filename=False,
                tags=CLOUDINARY_TAGS,
            )
            returned_id = result.get("public_id")
            secure_url = result.get("secure_url")
            if not isinstance(returned_id, str) or not isinstance(secure_url, str):
                raise RuntimeError(f"Cloudinary did not return a public URL for slide {index}.")
            if not secure_url.startswith("https://res.cloudinary.com/"):
                raise RuntimeError(f"Cloudinary returned an unexpected URL for slide {index}.")
            if result.get("width") != EXPECTED_DIMENSIONS[0] or result.get("height") != EXPECTED_DIMENSIONS[1]:
                raise RuntimeError(f"Cloudinary dimensions did not match for slide {index}.")

            uploaded.append(returned_id)
            assets.append({
                "slide": index,
                "public_id": returned_id,
                "secure_url": secure_url,
                "width": result["width"],
                "height": result["height"],
                "format": result.get("format", "png"),
            })

        linkedin = package.get("linkedin")
        poster_rel = linkedin.get("poster_path") if isinstance(linkedin, dict) else None
        if should_upload_linkedin_poster() and isinstance(poster_rel, str) and poster_rel.strip():
            poster_path = safe_image_path(poster_rel)
            with Image.open(poster_path) as poster_img:
                if poster_img.size != EXPECTED_DIMENSIONS or poster_img.format != "PNG":
                    raise ValueError("LinkedIn poster must be a 1080x1350 PNG.")
            poster_public_id = f"{stamp}_linkedin_poster"
            poster_result = cloudinary.uploader.upload(
                str(poster_path),
                folder=CLOUDINARY_FOLDER,
                public_id=poster_public_id,
                resource_type="image",
                overwrite=False,
                unique_filename=False,
                use_filename=False,
                tags=CLOUDINARY_TAGS,
            )
            p_returned_id = poster_result.get("public_id")
            p_secure_url = poster_result.get("secure_url")
            if not isinstance(p_returned_id, str) or not isinstance(p_secure_url, str):
                raise RuntimeError("Cloudinary did not return a public URL for LinkedIn poster.")
            if not p_secure_url.startswith("https://res.cloudinary.com/"):
                raise RuntimeError("Cloudinary returned an unexpected URL for LinkedIn poster.")
            uploaded.append(p_returned_id)
            package["linkedin"]["cloudinary_asset"] = {
                "public_id": p_returned_id,
                "secure_url": p_secure_url,
                "width": poster_result["width"],
                "height": poster_result["height"],
                "format": poster_result.get("format", "png"),
            }

        package["instagram"]["cloudinary_assets"] = assets
        package["safety"]["cloudinary_uploaded"] = True
        package["safety"]["note"] = (
            "Carousel and poster images uploaded to Cloudinary. No social publishing was performed."
        )
        PACKAGE_FILE.write_text(
            json.dumps(package, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except Exception:
        for public_id in reversed(uploaded):
            try:
                cloudinary.uploader.destroy(public_id, resource_type="image", invalidate=True)
            except Exception:
                print("Warning: Cloudinary cleanup of a partial upload failed.")
        raise

    retention_raw = os.getenv("CLOUDINARY_RETENTION_DAYS", "").strip()
    if retention_raw.isdigit() and int(retention_raw) > 0:
        prune_old_cloudinary_assets(int(retention_raw))

    print(f"Cloudinary upload completed: {len(assets)} carousel images.")
    print(f"Cloudinary folder: {CLOUDINARY_FOLDER}")
    print("Safety: no LinkedIn or Instagram publishing occurred.")


if __name__ == "__main__":
    try:
        upload_carousel()
    except Exception as exc:
        print(f"Cloudinary upload failed: {type(exc).__name__}: {exc}")
        sys.exit(1)
