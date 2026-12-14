# Multi-Arch Lightweight Knowledge Portal Container
# TODO: pin by digest (python:3.11-alpine@sha256:<multi-arch index digest>); Dependabot's docker
# ecosystem will then keep it current. See docs/FOLLOWUP_MANUALE.md.
FROM python:3.11-alpine

# The UI ships inside the wheel (package knowledge_portal._ui, built from template/), so the source
# tree is only needed to build and is discarded afterwards.
WORKDIR /build
COPY pyproject.toml setup.py README.md LICENSE ./
COPY knowledge_portal knowledge_portal
COPY template template
RUN pip install --no-cache-dir . && rm -rf /build

# Non-root user for container security. /portal-data holds the generated data (graph.json, ...) and is a
# volume so the project mount can stay read-only; /project is where you mount the codebase to explore.
RUN adduser -D -u 1000 portaluser && \
    mkdir -p /project /portal-data && \
    chown -R portaluser:portaluser /project /portal-data
WORKDIR /project
VOLUME ["/portal-data"]

# Host-header allowlist (DNS-rebinding protection), comma-separated; '*' disables the check.
# If you expose the container under another name or IP, extend this list,
# e.g. -e PORTAL_ALLOWED_HOSTS=localhost,127.0.0.1,portal.example.com
# Generate data once with: docker run --rm -v "$PWD":/project:ro -v kp-data:/portal-data <image> scan /project
ENV PYTHONUNBUFFERED=1 \
    PORTAL_DATA_DIR=/portal-data/data \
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
