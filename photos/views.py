from datetime import datetime, timedelta, timezone as dt_timezone
import json
import os
import time
from io import BytesIO
from zoneinfo import ZoneInfo

from django.core.exceptions import SuspiciousFileOperation
from django.db.models.functions import ExtractYear
from django.contrib.auth.decorators import login_required
from django.db.models import Max, Q
from django.http import JsonResponse, FileResponse, Http404, HttpResponseNotModified
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils._os import safe_join
from django.utils.http import http_date
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from django.views.static import was_modified_since
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.conf import settings
from PIL import Image, ImageOps
from PIL.ExifTags import TAGS
from pillow_heif import register_heif_opener

register_heif_opener()
Image.MAX_IMAGE_PIXELS = 40_000_000

MAX_UPLOAD_FILE_SIZE_BYTES = 20 * 1024 * 1024  # 20 MB per file
MAX_UPLOAD_FILES_PER_REQUEST = 30

# Lightweight in-memory rate limit for the integration API (per client IP)
API_RATE_LIMIT_WINDOW_SECONDS = 60
API_RATE_LIMIT_MAX_REQUESTS = 60
_api_rate_buckets = {}

from .forms import PhotoEditForm
from .models import IntegrationToken, Photo
from .webhooks import dispatch_selfie_webhook, get_default_wib_date


def extract_taken_at_from_exif(image_file):
    try:
        image_file.seek(0)

        image = Image.open(image_file)
        exif_data = image.getexif()

        if not exif_data:
            image_file.seek(0)
            return None

        labeled_exif = {
            TAGS.get(tag_id, tag_id): value
            for tag_id, value in exif_data.items()
        }

        date_str = (
            labeled_exif.get("DateTimeOriginal")
            or labeled_exif.get("DateTimeDigitized")
            or labeled_exif.get("DateTime")
        )

        image_file.seek(0)

        if not date_str:
            return None

        return datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")

    except Exception as error:
        print("EXIF read error:", error)

        try:
            image_file.seek(0)
        except Exception:
            pass

        return None

@login_required
def gallery_view(request):
    sort = request.GET.get("sort", "latest")
    selected_year = request.GET.get("year", "all")
    page_number = request.GET.get("page", 1)

    photos = Photo.objects.filter(user=request.user)

    available_years = (
        photos
        .annotate(year=ExtractYear("taken_at"))
        .values_list("year", flat=True)
        .distinct()
        .order_by("-year")
    )

    if selected_year != "all":
        try:
            selected_year_int = int(selected_year)
            photos = photos.filter(taken_at__year=selected_year_int)
        except ValueError:
            selected_year = "all"

    if sort == "earliest":
        photos = photos.order_by("taken_at")
    else:
        sort = "latest"
        photos = photos.order_by("-taken_at")

    total_photos = photos.count()

    paginator = Paginator(photos, 24)
    page_obj = paginator.get_page(page_number)

    sort_options = [
        {
            "value": "latest",
            "label": "Latest first",
            "selected": sort == "latest",
        },
        {
            "value": "earliest",
            "label": "Earliest first",
            "selected": sort == "earliest",
        },
    ]

    year_options = [
        {
            "value": "all",
            "label": "All years",
            "selected": selected_year == "all",
        }
    ]

    for year in available_years:
        year_options.append(
            {
                "value": str(year),
                "label": str(year),
                "selected": selected_year == str(year),
            }
        )

    return render(
        request,
        "photos/gallery.html",
        {
            "photos": page_obj,
            "page_obj": page_obj,
            "total_photos": total_photos,
            "sort_options": sort_options,
            "year_options": year_options,
            "current_sort": sort,
            "selected_year": selected_year,
        },
    )
    
@login_required
def upload_view(request):
    upload_errors = []

    if request.method == "POST":
        uploaded_images = request.FILES.getlist("images")

        if not uploaded_images:
            upload_errors.append("Please choose at least one image.")
        elif len(uploaded_images) > MAX_UPLOAD_FILES_PER_REQUEST:
            upload_errors.append(
                f"You can upload at most {MAX_UPLOAD_FILES_PER_REQUEST} images at once."
            )
            uploaded_images = []

        photos_to_save = []

        for index, uploaded_image in enumerate(uploaded_images):
            if uploaded_image.size and uploaded_image.size > MAX_UPLOAD_FILE_SIZE_BYTES:
                upload_errors.append(
                    f"Image #{index + 1} exceeds the 20 MB file size limit."
                )
                continue

            exif_taken_at = extract_taken_at_from_exif(uploaded_image)

            if exif_taken_at:
                if timezone.is_naive(exif_taken_at):
                    exif_taken_at = timezone.make_aware(exif_taken_at)

                taken_at = exif_taken_at
                metadata_found = True

            else:
                manual_date_value = request.POST.get(f"taken_at_{index}")
                taken_at = parse_datetime_local(manual_date_value)
                metadata_found = False

                file_name = uploaded_image.name.lower()
                is_heic = file_name.endswith(".heic") or file_name.endswith(".heif")

                if not taken_at and is_heic:
                    upload_errors.append(
                        f"Image #{index + 1} is HEIC, but the backend still could not read its metadata. Please provide its date/time manually."
                    )
                    continue

                if not taken_at:
                    upload_errors.append(
                        f"Image #{index + 1} has no metadata. Please provide its date/time."
                    )
                    continue

            original_filename = uploaded_image.name
            was_converted = False
            image_to_save = uploaded_image

            if is_heic_file(uploaded_image):
                image_to_save = convert_heic_to_jpeg(uploaded_image)
                was_converted = True
            else:
                image_to_save = optimize_uploaded_image(uploaded_image)
            
            thumbnail_file = create_thumbnail(image_to_save)
            
            photo = Photo(
                user=request.user,
                image=image_to_save,
                thumbnail=thumbnail_file,
                taken_at=taken_at,
                metadata_found=metadata_found,
                original_filename=original_filename,
                was_converted=was_converted,
            )

            photos_to_save.append(photo)

        if not upload_errors:
            for photo in photos_to_save:
                photo.save()

            dispatch_selfie_webhook(request.user, "photo_uploaded", request=request)
            return redirect("gallery")

    return render(
        request,
        "photos/upload.html",
        {
            "upload_errors": upload_errors,
        },
    )

def get_next_photo_order(user):
    highest_order = Photo.objects.filter(user=user).aggregate(Max("order"))["order__max"]

    if highest_order is None:
        return 1

    return highest_order + 1

def parse_datetime_local(value):
    """
    Convert datetime-local input value into Python datetime.

    Browser datetime-local format:
    2026-06-07T14:30
    """
    if not value:
        return None

    try:
        parsed_datetime = datetime.strptime(value, "%Y-%m-%dT%H:%M")

        if timezone.is_naive(parsed_datetime):
            parsed_datetime = timezone.make_aware(parsed_datetime)

        return parsed_datetime

    except ValueError:
        return None

@login_required
def edit_photo_view(request, photo_id):
    photo = get_object_or_404(Photo, id=photo_id, user=request.user)

    if request.method == "POST":
        form = PhotoEditForm(request.POST, instance=photo)

        if form.is_valid():
            updated_photo = form.save(commit=False)
            updated_photo.metadata_found = False
            updated_photo.save()
            dispatch_selfie_webhook(request.user, "photo_updated", request=request)
            return redirect("gallery")

    else:
        form = PhotoEditForm(
            instance=photo,
            initial={
                "taken_at": photo.taken_at.strftime("%Y-%m-%dT%H:%M")
            }
        )

    return render(
        request,
        "photos/edit.html",
        {
            "form": form,
            "photo": photo,
        },
    )

@login_required
def delete_photo_view(request, photo_id):
    photo = get_object_or_404(Photo, id=photo_id, user=request.user)

    if request.method == "POST":
        if photo.thumbnail:
            photo.thumbnail.delete(save=False)

        if photo.image:
            photo.image.delete(save=False)

        photo.delete()
        dispatch_selfie_webhook(request.user, "photo_deleted", request=request)
        return redirect("gallery")

    return redirect("gallery")

def is_heic_file(uploaded_file):
    file_name = uploaded_file.name.lower()

    return (
        file_name.endswith(".heic")
        or file_name.endswith(".heif")
        or uploaded_file.content_type in ["image/heic", "image/heif"]
    )


def convert_heic_to_jpeg(uploaded_file):
    uploaded_file.seek(0)

    image = Image.open(uploaded_file)

    # Apply orientation before saving JPEG
    image = ImageOps.exif_transpose(image)

    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    output = BytesIO()
    image.save(output, format="JPEG", quality=90, optimize=True)
    output.seek(0)

    original_name = os.path.splitext(uploaded_file.name)[0]
    new_name = f"{original_name}.jpg"

    uploaded_file.seek(0)

    return ContentFile(output.read(), name=new_name)


def optimize_uploaded_image(uploaded_file, max_dimension=2560):
    """
    Ensure the image is oriented correctly and optimized for web viewing.
    Downscales images larger than max_dimension while maintaining high fidelity.
    """
    try:
        uploaded_file.seek(0)
        image = Image.open(uploaded_file)
        image = ImageOps.exif_transpose(image)

        orig_w, orig_h = image.size
        needs_downscale = orig_w > max_dimension or orig_h > max_dimension

        if needs_downscale:
            image.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")

        output = BytesIO()
        image.save(output, format="JPEG", quality=88, optimize=True)
        output.seek(0)

        original_name = os.path.splitext(uploaded_file.name)[0]
        new_name = f"{original_name}.jpg"
        uploaded_file.seek(0)

        return ContentFile(output.read(), name=new_name)
    except Exception as error:
        print("Image optimization error:", error)
        uploaded_file.seek(0)
        return uploaded_file


def create_thumbnail(image_file, size=(600, 600)):
    """
    Create a crisp thumbnail for gallery display.
    Applies EXIF orientation first so phone photos are not rotated incorrectly.
    """
    image_file.seek(0)

    image = Image.open(image_file)

    # Fix rotation based on EXIF Orientation metadata
    image = ImageOps.exif_transpose(image)

    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")

    image.thumbnail(size, Image.Resampling.LANCZOS)

    output = BytesIO()
    image.save(output, format="JPEG", quality=82, optimize=True)
    output.seek(0)

    base_name = os.path.splitext(image_file.name)[0]
    thumbnail_name = "thumb_" + base_name + ".jpg"

    image_file.seek(0)

    return ContentFile(output.read(), name=thumbnail_name)

@login_required
def protected_media_view(request, path):
    normalized_path = path.replace("\\", "/")

    photo_exists = Photo.objects.filter(
        user=request.user
    ).filter(
        Q(image=normalized_path) | Q(thumbnail=normalized_path)
    ).exists()

    if not photo_exists:
        raise Http404("File not found")

    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), normalized_path)
    except SuspiciousFileOperation:
        raise Http404("File not found")

    if not os.path.exists(full_path):
        raise Http404("File not found")

    stat = os.stat(full_path)
    mtime = stat.st_mtime
    size = stat.st_size
    etag = f'"{int(mtime)}-{size}"'

    # Check client caching headers (ETag / If-None-Match)
    if_none_match = request.META.get("HTTP_IF_NONE_MATCH")
    if if_none_match and if_none_match == etag:
        return HttpResponseNotModified()

    # Check client caching headers (If-Modified-Since)
    if_modified_since = request.META.get("HTTP_IF_MODIFIED_SINCE")
    if if_modified_since and not was_modified_since(if_modified_since, mtime):
        return HttpResponseNotModified()

    response = FileResponse(open(full_path, "rb"))
    response["Last-Modified"] = http_date(mtime)
    response["ETag"] = etag
    response["Cache-Control"] = "private, max-age=2592000, stale-while-revalidate=604800"
    return response


@login_required
def download_photo_view(request, photo_id):
    photo = get_object_or_404(Photo, id=photo_id, user=request.user)

    try:
        full_path = safe_join(str(settings.MEDIA_ROOT), photo.image.name)
    except SuspiciousFileOperation:
        raise Http404("File not found")

    if not os.path.exists(full_path):
        raise Http404("File not found")

    ext = os.path.splitext(photo.original_filename or photo.image.name)[1] or ".jpg"
    download_name = f"{photo.user.username}_{photo.taken_at.strftime('%d-%m-%Y_%H-%M')}{ext}"

    response = FileResponse(open(full_path, "rb"), as_attachment=True, filename=download_name)
    return response


def _get_client_ip(request):
    cf_ip = request.META.get("HTTP_CF_CONNECTING_IP", "").strip()
    if cf_ip:
        return cf_ip
    xff = request.META.get("HTTP_X_FORWARDED_FOR", "").strip()
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR", "unknown")


def _is_api_rate_limited(client_ip):
    now = time.monotonic()
    # Prune expired buckets occasionally to keep memory bounded
    if len(_api_rate_buckets) > 1000:
        expired = [ip for ip, (_, reset_at) in _api_rate_buckets.items() if reset_at <= now]
        for ip in expired:
            _api_rate_buckets.pop(ip, None)

    count, reset_at = _api_rate_buckets.get(client_ip, (0, now + API_RATE_LIMIT_WINDOW_SECONDS))
    if now >= reset_at:
        count = 0
        reset_at = now + API_RATE_LIMIT_WINDOW_SECONDS

    count += 1
    _api_rate_buckets[client_ip] = (count, reset_at)
    return count > API_RATE_LIMIT_MAX_REQUESTS, max(1, int(reset_at - now))


@never_cache
@login_required
def integrations_view(request):
    if request.method == "POST":
        action = request.POST.get("action", "").strip().lower()
        if action in ("generate", "rotate"):
            _, raw_token = IntegrationToken.generate_for_user(request.user)
            request.session["new_integration_token"] = raw_token
            request.session["integration_notice"] = (
                "New API token generated. Copy it now — it will only be shown once."
            )
            return redirect("integrations")

        if action == "revoke":
            IntegrationToken.objects.filter(user=request.user).delete()
            request.session.pop("new_integration_token", None)
            request.session["integration_notice"] = "API token revoked."
            return redirect("integrations")

    token_obj = IntegrationToken.objects.filter(user=request.user).first()
    new_token = request.session.pop("new_integration_token", None)
    notice = request.session.pop("integration_notice", None)

    today_date = get_default_wib_date()
    today_photos = Photo.objects.filter(
        user=request.user,
        taken_at__date=today_date,
    ).order_by("-taken_at")
    today_count = today_photos.count()
    today_latest = today_photos.first()

    return render(
        request,
        "photos/integrations.html",
        {
            "token_obj": token_obj,
            "new_token": new_token,
            "notice": notice,
            "today_date": today_date,
            "today_completed": today_count > 0,
            "today_count": today_count,
            "today_latest": today_latest,
            "status_endpoint_url": request.build_absolute_uri(reverse("api_selfie_status")),
            "base_site_url": request.build_absolute_uri("/").rstrip("/"),
        },
    )


@require_GET
def api_selfie_status_view(request):
    client_ip = _get_client_ip(request)
    limited, retry_after = _is_api_rate_limited(client_ip)
    if limited:
        response = JsonResponse({"error": "Too many requests"}, status=429)
        response["Retry-After"] = str(retry_after)
        response["Cache-Control"] = "no-store"
        return response

    auth_header = request.META.get("HTTP_AUTHORIZATION", "").strip()
    parts = auth_header.split(None, 1)
    raw_token = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else ""

    token_obj = IntegrationToken.authenticate(raw_token)
    if not token_obj:
        response = JsonResponse({"error": "Unauthorized"}, status=401)
        response["WWW-Authenticate"] = "Bearer"
        response["Cache-Control"] = "no-store"
        return response

    raw_date = request.GET.get("date", "").strip()
    if raw_date:
        try:
            target_date = datetime.strptime(raw_date, "%Y-%m-%d").date()
        except ValueError:
            response = JsonResponse(
                {"error": "Invalid date format. Expected YYYY-MM-DD."},
                status=400,
            )
            response["Cache-Control"] = "no-store"
            return response
    else:
        target_date = get_default_wib_date()

    IntegrationToken.objects.filter(pk=token_obj.pk).update(last_used_at=timezone.now())

    photos_qs = Photo.objects.filter(
        user=token_obj.user,
        taken_at__date=target_date,
    ).order_by("-taken_at")
    photo_count = photos_qs.count()
    latest_photo = photos_qs.first()

    payload = {
        "date": target_date.isoformat(),
        "username": token_obj.user.username,
        "completed": photo_count > 0,
        "photo_count": photo_count,
        "latest_taken_at": (
            latest_photo.taken_at.strftime("%Y-%m-%dT%H:%M:%S")
            if latest_photo
            else None
        ),
        "latest_taken_time": (
            latest_photo.taken_at.strftime("%H:%M")
            if latest_photo
            else None
        ),
        "upload_url": request.build_absolute_uri(reverse("upload")),
    }

    response = JsonResponse(payload, status=200)
    response["Cache-Control"] = "no-store"
    return response