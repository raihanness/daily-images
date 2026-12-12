FROM python:3.13-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY deploy/requirements.txt deploy/requirements.txt
RUN pip install --no-cache-dir -r deploy/requirements.txt && pip check
COPY config/ config/
COPY photos/ photos/
COPY public/ public/
COPY templates/ templates/
COPY manage.py .
COPY deploy/health.py deploy/health.py
RUN mkdir -p logs && python manage.py collectstatic --noinput --settings=config.settings && chmod -R a+rX /app
ENV DJANGO_SETTINGS_MODULE=config.production
USER 10001:10001
CMD ["gunicorn","config.wsgi:application","--no-control-socket","--bind","0.0.0.0:8000","--workers","1","--threads","2","--timeout","120","--error-logfile","-"]
