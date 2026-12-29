from django.urls import path
from . import views

urlpatterns = [
    path("", views.gallery_view, name="gallery"),
    path("upload/", views.upload_view, name="upload"),
    path("integrations/", views.integrations_view, name="integrations"),
    path("api/integrations/selfie/status/", views.api_selfie_status_view, name="api_selfie_status"),
    # path("reorder/", views.reorder_photos_view, name="reorder_photos"),

    path("photo/<int:photo_id>/edit/", views.edit_photo_view, name="edit_photo"),
    path("photo/<int:photo_id>/delete/", views.delete_photo_view, name="delete_photo"),
    path("photo/<int:photo_id>/download/", views.download_photo_view, name="download_photo"),
]