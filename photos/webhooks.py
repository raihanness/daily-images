from datetime import timedelta, timezone as dt_timezone
import hashlib
import hmac
import json
import logging
import threading
import time
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from .models import IntegrationToken, Photo

logger = logging.getLogger(__name__)


def get_default_wib_date():
    try:
        return timezone.now().astimezone(ZoneInfo("Asia/Jakarta")).date()
    except Exception:
        return timezone.now().astimezone(dt_timezone(timedelta(hours=7))).date()


def sign_webhook_payload(secret: str, timestamp: str, raw_body: bytes) -> str:
    mac = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode("utf-8") + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"sha256={mac}"


def _send_webhook_request(url: str, raw_body: bytes, headers: dict, timeout: int) -> bool:
    try:
        req = Request(url, data=raw_body, headers=headers, method="POST")
        with urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        logger.warning("Failed to deliver Imeji webhook to %s: %s", url, exc)
        return False


def dispatch_selfie_webhook(user, event: str, request=None, async_send: bool = True) -> bool:
    webhook_url = getattr(settings, "MONEV_WEBHOOK_URL", "").strip()
    webhook_secret = getattr(settings, "IMEJI_WEBHOOK_SECRET", "").strip()
    if not webhook_url or not webhook_secret:
        return False

    parsed = urlparse(webhook_url)
    if not settings.DEBUG and parsed.scheme != "https":
        logger.warning("Skipping Imeji webhook: MONEV_WEBHOOK_URL must use https:// in production")
        return False
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        logger.warning("Skipping Imeji webhook: invalid MONEV_WEBHOOK_URL")
        return False

    token_obj = IntegrationToken.objects.filter(user=user).first()
    if not token_obj:
        return False

    target_date = get_default_wib_date()
    photos_qs = Photo.objects.filter(
        user=user,
        taken_at__date=target_date,
    ).order_by("-taken_at")
    photo_count = photos_qs.count()
    latest_photo = photos_qs.first()

    upload_url = ""
    if request is not None:
        try:
            upload_url = request.build_absolute_uri(reverse("upload"))
        except Exception:
            upload_url = ""

    payload = {
        "event": event,
        "date": target_date.isoformat(),
        "token_hash": token_obj.token_hash,
        "username": user.username,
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
        "upload_url": upload_url or None,
    }

    raw_body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    timestamp = str(int(time.time()))
    signature = sign_webhook_payload(webhook_secret, timestamp, raw_body)
    headers = {
        "Content-Type": "application/json",
        "X-Imeji-Timestamp": timestamp,
        "X-Imeji-Signature": signature,
        "User-Agent": "Imeji-Webhook/1.0",
    }
    timeout = int(getattr(settings, "IMEJI_WEBHOOK_TIMEOUT_SECONDS", 5))

    if async_send:
        thread = threading.Thread(
            target=_send_webhook_request,
            args=(webhook_url, raw_body, headers, timeout),
            daemon=True,
        )
        thread.start()
        return True

    return _send_webhook_request(webhook_url, raw_body, headers, timeout)
