FROM python:3.13-slim@sha256:2d44738ebf4ce5f63b9d9ea871e9c7cfdc0426f7b0c97cac915fd88ded1d86bb
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -u 10001 -m cordium && mkdir /data && chown cordium /data
COPY publishing_control.py service_limits.py app.py admin_routes.py mcp_routes.py publication_queue.py worker.py observability.py analytics.py api_contract.py cache_invalidation.py ./
COPY templates ./templates
RUN chmod -R a+rX /app/templates
COPY static ./static
COPY scripts/migrate_page_lines.py ./scripts/migrate_page_lines.py
USER cordium
EXPOSE 8080
CMD ["gunicorn","--bind","0.0.0.0:8080","--workers","4","--threads","8","--timeout","30","--no-control-socket","--access-logfile","-","app:app"]
