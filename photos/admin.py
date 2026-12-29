from django.contrib import admin

from .models import IntegrationToken, Photo


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "taken_at", "uploaded_at", "metadata_found", "was_converted")
    list_filter = ("user", "metadata_found", "was_converted")
    search_fields = ("user__username", "original_filename")


@admin.register(IntegrationToken)
class IntegrationTokenAdmin(admin.ModelAdmin):
    list_display = ("user", "token_prefix", "created_at", "rotated_at", "last_used_at")
    readonly_fields = ("token_hash", "token_prefix", "created_at", "rotated_at", "last_used_at")
    search_fields = ("user__username", "token_prefix")
