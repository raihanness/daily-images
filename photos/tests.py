from datetime import datetime, timezone as dt_timezone
from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from io import BytesIO
from PIL import Image
import os

from .models import IntegrationToken, Photo
from .views import optimize_uploaded_image, create_thumbnail


def generate_test_image(size=(100, 100), color=(255, 0, 0), format="JPEG"):
    image = Image.new("RGB", size, color)
    output = BytesIO()
    image.save(output, format=format)
    output.seek(0)
    return SimpleUploadedFile(
        f"test_{size[0]}x{size[1]}.{format.lower()}",
        output.read(),
        content_type=f"image/{format.lower()}"
    )


class PhotoOptimizationTests(TestCase):
    def test_create_thumbnail(self):
        uploaded = generate_test_image(size=(1200, 800))
        thumb = create_thumbnail(uploaded, size=(300, 300))
        
        self.assertIsNotNone(thumb)
        self.assertTrue(thumb.name.startswith("thumb_"))
        
        # Verify thumbnail dimensions
        thumb_img = Image.open(thumb)
        self.assertLessEqual(thumb_img.width, 300)
        self.assertLessEqual(thumb_img.height, 300)

    def test_optimize_large_uploaded_image(self):
        uploaded = generate_test_image(size=(3000, 2000))
        optimized = optimize_uploaded_image(uploaded, max_dimension=1500)
        
        self.assertIsNotNone(optimized)
        opt_img = Image.open(optimized)
        self.assertLessEqual(max(opt_img.size), 1500)


class MediaCachingAndGalleryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="password123")
        self.client = Client()
        self.client.login(username="testuser", password="password123")

        test_img = generate_test_image(size=(200, 200))
        thumb_img = generate_test_image(size=(100, 100))

        self.photo = Photo.objects.create(
            user=self.user,
            image=test_img,
            thumbnail=thumb_img,
            taken_at=timezone.now(),
            metadata_found=True,
            original_filename="test_pic.jpg"
        )

    def tearDown(self):
        if self.photo.image and os.path.exists(self.photo.image.path):
            try:
                os.remove(self.photo.image.path)
            except Exception:
                pass
        if self.photo.thumbnail and os.path.exists(self.photo.thumbnail.path):
            try:
                os.remove(self.photo.thumbnail.path)
            except Exception:
                pass

    def test_gallery_view(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.photo.image.url)

    def test_protected_media_view_caching_headers(self):
        response = self.client.get(self.photo.image.url)
        self.assertEqual(response.status_code, 200)
        
        # Verify Cache-Control header
        self.assertIn("Cache-Control", response.headers)
        self.assertIn("max-age", response.headers["Cache-Control"])
        self.assertIn("ETag", response.headers)
        self.assertIn("Last-Modified", response.headers)

        etag = response.headers["ETag"]
        last_modified = response.headers["Last-Modified"]

        # Test 304 Not Modified with If-None-Match
        cached_response = self.client.get(self.photo.image.url, HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(cached_response.status_code, 304)

        # Test 304 Not Modified with If-Modified-Since
        cached_response_mtime = self.client.get(self.photo.image.url, HTTP_IF_MODIFIED_SINCE=last_modified)
        self.assertEqual(cached_response_mtime.status_code, 304)


class IntegrationApiAndViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="alice", password="password123")
        self.other_user = User.objects.create_user(username="bob", password="password123")
        self.client = Client()
        self.created_photos = []

    def tearDown(self):
        for photo in self.created_photos:
            for field in (photo.image, photo.thumbnail):
                if field and os.path.exists(field.path):
                    try:
                        os.remove(field.path)
                    except Exception:
                        pass

    def _create_photo(self, user, taken_at):
        photo = Photo.objects.create(
            user=user,
            image=generate_test_image(size=(80, 80)),
            thumbnail=generate_test_image(size=(40, 40)),
            taken_at=taken_at,
            metadata_found=True,
            original_filename="selfie.jpg",
        )
        self.created_photos.append(photo)
        return photo

    def test_token_generation_and_rotation(self):
        token_obj, raw_token = IntegrationToken.generate_for_user(self.user)
        self.assertTrue(raw_token.startswith("imj_"))
        self.assertNotEqual(token_obj.token_hash, raw_token)
        self.assertEqual(IntegrationToken.authenticate(raw_token).user, self.user)

        _, rotated_token = IntegrationToken.generate_for_user(self.user)
        self.assertIsNone(IntegrationToken.authenticate(raw_token))
        self.assertEqual(IntegrationToken.authenticate(rotated_token).user, self.user)

    def test_api_status_auth_and_validation(self):
        _, raw_token = IntegrationToken.generate_for_user(self.user)

        res_missing = self.client.get("/api/integrations/selfie/status/")
        self.assertEqual(res_missing.status_code, 401)

        res_invalid = self.client.get(
            "/api/integrations/selfie/status/",
            HTTP_AUTHORIZATION="Bearer wrong_token",
        )
        self.assertEqual(res_invalid.status_code, 401)

        res_bad_date = self.client.get(
            "/api/integrations/selfie/status/?date=29-12-2026",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )
        self.assertEqual(res_bad_date.status_code, 400)

        res_post = self.client.post(
            "/api/integrations/selfie/status/",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )
        self.assertEqual(res_post.status_code, 405)

    def test_api_status_matches_user_and_wall_clock_date(self):
        _, raw_token = IntegrationToken.generate_for_user(self.user)

        # Photo belonging to another user on target date should not complete alice's day
        self._create_photo(
            self.other_user,
            datetime(2026, 12, 29, 9, 15, tzinfo=dt_timezone.utc),
        )
        # Alice's photo from yesterday should not complete today
        self._create_photo(
            self.user,
            datetime(2026, 12, 28, 22, 0, tzinfo=dt_timezone.utc),
        )

        res_incomplete = self.client.get(
            "/api/integrations/selfie/status/?date=2026-12-29",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )
        self.assertEqual(res_incomplete.status_code, 200)
        data = res_incomplete.json()
        self.assertEqual(data["date"], "2026-12-29")
        self.assertEqual(data["username"], "alice")
        self.assertFalse(data["completed"])
        self.assertEqual(data["photo_count"], 0)
        self.assertIsNone(data["latest_taken_at"])
        self.assertTrue(data["upload_url"].endswith("/upload/"))

        # Late-night photo stored as wall-clock 23:30 UTC must still match 2026-12-29
        self._create_photo(
            self.user,
            datetime(2026, 12, 29, 23, 30, tzinfo=dt_timezone.utc),
        )

        res_complete = self.client.get(
            "/api/integrations/selfie/status/?date=2026-12-29",
            HTTP_AUTHORIZATION=f"Bearer {raw_token}",
        )
        self.assertEqual(res_complete.status_code, 200)
        data = res_complete.json()
        self.assertTrue(data["completed"])
        self.assertEqual(data["photo_count"], 1)
        self.assertEqual(data["latest_taken_at"], "2026-12-29T23:30:00")
        self.assertEqual(data["latest_taken_time"], "23:30")

        token_obj = IntegrationToken.objects.get(user=self.user)
        self.assertIsNotNone(token_obj.last_used_at)

    def test_integrations_ui_flow(self):
        # Anonymous redirected to login
        anon_res = self.client.get("/integrations/")
        self.assertEqual(anon_res.status_code, 302)

        self.client.login(username="alice", password="password123")
        gen_res = self.client.post("/integrations/", {"action": "generate"}, follow=True)
        self.assertEqual(gen_res.status_code, 200)
        self.assertContains(gen_res, "imj_")
        self.assertIn("no-store", gen_res.headers.get("Cache-Control", ""))

        # Raw token is shown only once
        second_get = self.client.get("/integrations/")
        self.assertEqual(second_get.status_code, 200)
        self.assertNotContains(second_get, "Your new API token")

        revoke_res = self.client.post("/integrations/", {"action": "revoke"}, follow=True)
        self.assertEqual(revoke_res.status_code, 200)
        self.assertFalse(IntegrationToken.objects.filter(user=self.user).exists())

    def test_api_status_rate_limit(self):
        from . import views as photo_views

        photo_views._api_rate_buckets.clear()
        orig_max = photo_views.API_RATE_LIMIT_MAX_REQUESTS
        photo_views.API_RATE_LIMIT_MAX_REQUESTS = 3
        try:
            for _ in range(3):
                r = self.client.get("/api/integrations/selfie/status/", REMOTE_ADDR="203.0.113.9")
                self.assertEqual(r.status_code, 401)
            r_limited = self.client.get("/api/integrations/selfie/status/", REMOTE_ADDR="203.0.113.9")
            self.assertEqual(r_limited.status_code, 429)
            self.assertIn("Retry-After", r_limited.headers)
        finally:
            photo_views.API_RATE_LIMIT_MAX_REQUESTS = orig_max
            photo_views._api_rate_buckets.clear()

    def test_webhook_signature_and_dispatch(self):
        import json
        from unittest.mock import patch
        from django.test import override_settings
        from .webhooks import dispatch_selfie_webhook, sign_webhook_payload

        token_obj, _ = IntegrationToken.generate_for_user(self.user)
        self._create_photo(
            self.user,
            datetime.now(dt_timezone.utc),
        )

        # No-op when unconfigured
        with override_settings(MONEV_WEBHOOK_URL="", IMEJI_WEBHOOK_SECRET=""):
            self.assertFalse(dispatch_selfie_webhook(self.user, "photo_uploaded", async_send=False))

        captured = {}

        def fake_send(url, raw_body, headers, timeout):
            captured["url"] = url
            captured["raw_body"] = raw_body
            captured["headers"] = headers
            return True

        with override_settings(
            DEBUG=False,
            MONEV_WEBHOOK_URL="https://reminder.example.com/integrations/imeji/webhook",
            IMEJI_WEBHOOK_SECRET="shared-webhook-secret-123",
        ):
            with patch("photos.webhooks._send_webhook_request", side_effect=fake_send):
                ok = dispatch_selfie_webhook(self.user, "photo_uploaded", async_send=False)

        self.assertTrue(ok)
        self.assertEqual(captured["url"], "https://reminder.example.com/integrations/imeji/webhook")
        ts = captured["headers"]["X-Imeji-Timestamp"]
        sig = captured["headers"]["X-Imeji-Signature"]
        expected_sig = sign_webhook_payload("shared-webhook-secret-123", ts, captured["raw_body"])
        self.assertEqual(sig, expected_sig)

        body = json.loads(captured["raw_body"].decode("utf-8"))
        self.assertEqual(body["event"], "photo_uploaded")
        self.assertEqual(body["token_hash"], token_obj.token_hash)
        self.assertEqual(body["username"], "alice")
        self.assertTrue(body["completed"])
        self.assertEqual(body["photo_count"], 1)
