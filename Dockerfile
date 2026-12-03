# Multi-Arch Lightweight Knowledge Portal Container
# TODO: pin by digest (python:3.11-alpine@sha256:<multi-arch index digest>); Dependabot's docker
# ecosystem will then keep it current. See docs in SECURITY.md / release checklist.
FROM python:3.11-alpine

WORKDIR /app

# Install package dependencies
COPY pyproject.toml .
COPY knowledge_portal knowledge_portal
COPY template template

RUN pip install --no-cache-dir .

# Non-root user for container security
RUN adduser -D -u 1000 portaluser && \
    chown -R portaluser:portaluser /app

# Host-header allowlist (DNS-rebinding protection), comma-separated; '*' disables the check.
# If you expose the container under another name or IP, extend this list,
# e.g. -e PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1,portal.example.com
ENV PYTHONUNBUFFERED=1 \
    PORTAL_READ_ONLY=1 \
    PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1

USER portaluser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/dashboard.html')" || exit 1

ENTRYPOINT ["knowledge-portal"]
# Bind explicitly to all interfaces inside the container (the CLI default is 127.0.0.1).
# Publish the port on loopback only unless you set PORTAL_API_TOKEN: -p 127.0.0.1:8000:8000
CMD ["serve", "--port", "8000", "--host", "0.0.0.0", "--dir", "."]
