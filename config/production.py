"""Settings used by the Docker image behind the HTTPS tunnel."""
import os
from django.core.exceptions import ImproperlyConfigured

from .settings import *  # noqa: F403

SECRET_KEY = os.environ["SECRET_KEY"]
if DEBUG or not SECRET_KEY or not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS or not CSRF_TRUSTED_ORIGINS:
    raise ImproperlyConfigured("Configure the public host, HTTPS origin and production secrets")
if DATABASES["default"]["ENGINE"] != "django.db.backends.mysql" or not all(
    os.environ.get(name) for name in ("DB_NAME", "DB_HOST", "DB_USER", "DB_PASSWORD")
):
    raise ImproperlyConfigured("A MariaDB connection is required")

DATABASES["default"].update(CONN_MAX_AGE=60, CONN_HEALTH_CHECKS=True)
MIDDLEWARE = [m for m in MIDDLEWARE if m != "whitenoise.middleware.WhiteNoiseMiddleware"]
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True


def analytics_context(request):
    return {"umami_website_id": os.environ.get("UMAMI_WEBSITE_ID", "").strip()}


TEMPLATES[0]["OPTIONS"]["context_processors"].append("config.production.analytics_context")
