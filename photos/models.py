import hashlib
import hmac
import secrets

from django.db import models
from django.contrib.auth.models import User


class Photo(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="photos")

    image = models.ImageField(upload_to="selfies/")
    thumbnail = models.ImageField(upload_to="selfies/thumbnails/", blank=True, null=True)

    taken_at = models.DateTimeField()
    uploaded_at = models.DateTimeField(auto_now_add=True)
    metadata_found = models.BooleanField(default=False)

    original_filename = models.CharField(max_length=255, blank=True)
    was_converted = models.BooleanField(default=False)

    # Optional: keep this if it still exists in your model
    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.user.username} - Photo taken at {self.taken_at}"

    class Meta:
        ordering = ["-taken_at"]


class IntegrationToken(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name="integration_token",
    )
    token_hash = models.CharField(max_length=64, unique=True, db_index=True)
    token_prefix = models.CharField(max_length=16)
    created_at = models.DateTimeField(auto_now_add=True)
    rotated_at = models.DateTimeField(auto_now=True)
    last_used_at = models.DateTimeField(blank=True, null=True)

    @staticmethod
    def hash_token(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def generate_for_user(cls, user: User):
        raw_token = f"imj_{secrets.token_urlsafe(32)}"
        token_hash = cls.hash_token(raw_token)
        token_prefix = raw_token[:10]
        token_obj, _ = cls.objects.update_or_create(
            user=user,
            defaults={
                "token_hash": token_hash,
                "token_prefix": token_prefix,
                "last_used_at": None,
            },
        )
        return token_obj, raw_token

    @classmethod
    def authenticate(cls, raw_token: str):
        if not raw_token:
            return None
        candidate_hash = cls.hash_token(raw_token)
        token_obj = (
            cls.objects.select_related("user")
            .filter(token_hash=candidate_hash)
            .first()
        )
        if not token_obj:
            return None
        if not hmac.compare_digest(token_obj.token_hash, candidate_hash):
            return None
        if not token_obj.user.is_active:
            return None
        return token_obj

    def __str__(self):
        return f"{self.user.username} ({self.token_prefix}...)"