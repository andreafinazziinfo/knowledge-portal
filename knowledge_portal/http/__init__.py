"""HTTP layer of the Knowledge Portal (standard library only).

Modules: ``security`` (Host/CORS/CSP/auth/path safety), ``params`` (query parsing), ``handler`` (the request
handler), ``routes_*`` (route tables), ``static`` (UI/data serving), ``sse``, ``engine_cache``, ``ratelimit``,
``rebuild``, ``telemetry`` and ``lifecycle`` (``run_server`` and graceful shutdown). ``knowledge_portal.server``
is a facade re-exporting the public names of all of them.
"""
