"""Offline tests for Cloudinary carousel and LinkedIn poster uploads."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import upload_to_cloudinary as uploader


class UploadToCloudinaryTests(unittest.TestCase):
    def _create_package_with_images(self, base: Path, *, use_backslashes: bool = False) -> Path:
        carousel = base / "carousel"
        carousel.mkdir(parents=True, exist_ok=True)
        image_paths = []
        for idx in range(1, 5):
            img_path = carousel / f"slide_{idx:02d}.png"
            Image.new("RGB", (1080, 1350), (0, 0, 0)).save(img_path, format="PNG")
            rel = img_path.relative_to(ROOT).as_posix()
            image_paths.append(rel.replace("/", "\\") if use_backslashes else rel)

        poster_path = carousel / "linkedin_poster.png"
        Image.new("RGB", (1080, 1350), (0, 0, 0)).save(poster_path, format="PNG")
        poster_rel = poster_path.relative_to(ROOT).as_posix()

        package = {
            "generated_at": "2026-12-01T10:20:30+00:00",
            "status": "generated_not_published",
            "linkedin": {
                "hook": "Hook",
                "body": "Body",
                "poster_path": poster_rel.replace("/", "\\") if use_backslashes else poster_rel,
            },
            "instagram": {
                "caption": "Caption",
                "image_paths": image_paths,
            },
            "safety": {"cloudinary_uploaded": False},
        }
        pkg_file = base / "latest_content.json"
        pkg_file.write_text(json.dumps(package), encoding="utf-8")
        return pkg_file

    def test_uploads_carousel_and_poster_with_tags(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".test_cld_") as directory:
            pkg_file = self._create_package_with_images(Path(directory), use_backslashes=True)
            uploaded_calls = []

            def fake_upload(path, **kwargs):
                uploaded_calls.append(kwargs)
                pub_id = f"{kwargs['folder']}/{kwargs['public_id']}"
                return {
                    "public_id": pub_id,
                    "secure_url": f"https://res.cloudinary.com/demo/image/upload/{pub_id}.png",
                    "width": 1080,
                    "height": 1350,
                    "format": "png",
                }

            env = {
                "CLOUDINARY_CLOUD_NAME": "demo",
                "CLOUDINARY_API_KEY": "key",
                "CLOUDINARY_API_SECRET": "secret",
            }
            with patch.object(uploader, "PACKAGE_FILE", pkg_file), \
                 patch.dict(os.environ, env), \
                 patch("upload_to_cloudinary.cloudinary.config"), \
                 patch("upload_to_cloudinary.cloudinary.uploader.upload", side_effect=fake_upload):
                uploader.upload_carousel()

            updated = json.loads(pkg_file.read_text(encoding="utf-8"))
            self.assertTrue(updated["safety"]["cloudinary_uploaded"])
            self.assertEqual(len(updated["instagram"]["cloudinary_assets"]), 4)
            self.assertIn("cloudinary_asset", updated["linkedin"])
            self.assertEqual(len(uploaded_calls), 5)
            self.assertEqual(uploaded_calls[0]["tags"], uploader.CLOUDINARY_TAGS)

    def test_partial_upload_failure_rolls_back_uploaded_assets(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".test_cld_rb_") as directory:
            pkg_file = self._create_package_with_images(Path(directory))
            call_count = {"n": 0}
            destroyed = []

            def flaky_upload(path, **kwargs):
                call_count["n"] += 1
                if call_count["n"] == 3:
                    raise RuntimeError("Simulated Cloudinary outage")
                pub_id = f"{kwargs['folder']}/{kwargs['public_id']}"
                return {
                    "public_id": pub_id,
                    "secure_url": f"https://res.cloudinary.com/demo/image/upload/{pub_id}.png",
                    "width": 1080,
                    "height": 1350,
                    "format": "png",
                }

            def fake_destroy(public_id, **kwargs):
                destroyed.append(public_id)

            env = {
                "CLOUDINARY_CLOUD_NAME": "demo",
                "CLOUDINARY_API_KEY": "key",
                "CLOUDINARY_API_SECRET": "secret",
            }
            with patch.object(uploader, "PACKAGE_FILE", pkg_file), \
                 patch.dict(os.environ, env), \
                 patch("upload_to_cloudinary.cloudinary.config"), \
                 patch("upload_to_cloudinary.cloudinary.uploader.upload", side_effect=flaky_upload), \
                 patch("upload_to_cloudinary.cloudinary.uploader.destroy", side_effect=fake_destroy):
                with self.assertRaisesRegex(RuntimeError, "Simulated Cloudinary outage"):
                    uploader.upload_carousel()

            self.assertEqual(len(destroyed), 2)
            self.assertTrue(destroyed[0].endswith("_slide_02"))
            self.assertTrue(destroyed[1].endswith("_slide_01"))

    def test_skips_linkedin_poster_upload_in_text_only_mode(self):
        with tempfile.TemporaryDirectory(dir=ROOT, prefix=".test_cld_txt_") as directory:
            pkg_file = self._create_package_with_images(Path(directory))
            uploaded_calls = []

            def fake_upload(path, **kwargs):
                uploaded_calls.append(kwargs)
                pub_id = f"{kwargs['folder']}/{kwargs['public_id']}"
                return {
                    "public_id": pub_id,
                    "secure_url": f"https://res.cloudinary.com/demo/image/upload/{pub_id}.png",
                    "width": 1080,
                    "height": 1350,
                    "format": "png",
                }

            env = {
                "CLOUDINARY_CLOUD_NAME": "demo",
                "CLOUDINARY_API_KEY": "key",
                "CLOUDINARY_API_SECRET": "secret",
                "LINKEDIN_POST_MODE": "text_only",
            }
            with patch.object(uploader, "PACKAGE_FILE", pkg_file), \
                 patch.dict(os.environ, env), \
                 patch("upload_to_cloudinary.cloudinary.config"), \
                 patch("upload_to_cloudinary.cloudinary.uploader.upload", side_effect=fake_upload):
                uploader.upload_carousel()

            updated = json.loads(pkg_file.read_text(encoding="utf-8"))
            self.assertEqual(len(uploaded_calls), 4)
            self.assertNotIn("cloudinary_asset", updated["linkedin"])

    def test_prune_old_cloudinary_assets_deletes_expired_only(self):
        destroyed = []
        fake_resources = {
            "resources": [
                {"public_id": "old_slide", "created_at": "2020-01-01T00:00:00Z"},
                {"public_id": "new_slide", "created_at": "2099-01-01T00:00:00Z"},
            ]
        }
        with patch("upload_to_cloudinary.cloudinary.api.resources_by_tag", return_value=fake_resources), \
             patch("upload_to_cloudinary.cloudinary.uploader.destroy", side_effect=lambda pid, **_: destroyed.append(pid)):
            removed = uploader.prune_old_cloudinary_assets(90)
        self.assertEqual(removed, 1)
        self.assertEqual(destroyed, ["old_slide"])


if __name__ == "__main__":
    unittest.main()
