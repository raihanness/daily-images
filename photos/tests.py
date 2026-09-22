from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from io import BytesIO
from PIL import Image
import os

from .models import Photo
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
