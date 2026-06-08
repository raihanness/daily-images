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