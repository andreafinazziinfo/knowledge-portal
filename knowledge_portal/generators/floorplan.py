"""
Declarative Interactive Floorplan & Architecture SVG Generator (Zero External Dependencies)
Parses architecture.yaml (or architecture.json) and compiles it into an interactive SVG floorplan.
"""

import html as _html
import json
import re
from pathlib import Path
from typing import Any
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


DEFAULT_COLOR = "#38bdf8"
_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")


def _esc(value: Any) -> str:
    """Escape any value for safe use in HTML text and quoted attributes."""
    return _html.escape(str(value), quote=True)


def _safe_color(value: Any) -> str:
    """Return value only if it is a strict hex colour, else the default."""
    text = str(value).strip() if value is not None else ""
    return text if _COLOR_RE.match(text) else DEFAULT_COLOR


def _dicts(items: Any) -> list[dict[str, Any]]:
    """Keep only the dict items of a list (empty list for anything else)."""
    if not isinstance(items, list):
        return []
    return [x for x in items if isinstance(x, dict)]


def parse_yaml_zero_dep(text: str) -> dict[str, Any]:
    """
    Zero-dependency YAML parser for architecture descriptor files.
    Falls back gracefully if PyYAML is not present.
    """
    try:
        import yaml  # type: ignore[import-untyped,unused-ignore]  # optional dependency, may lack stubs
    except ImportError:
        logger.debug("PyYAML not installed; using the built-in parser")
    else:
        try:
            res = yaml.safe_load(text)
        except (yaml.YAMLError, ValueError, RecursionError) as exc:
            logger.debug("PyYAML could not parse the descriptor, using the built-in parser: %s", exc)
        else:
            if isinstance(res, dict):
                return res

    return _parse_yaml_fallback(text)


def _yaml_value(stripped: str) -> str:
    """Value part of a ``key: value`` line with surrounding quotes removed."""
    return stripped.split(":", 1)[1].strip().strip("\"'")


def _parse_connection_line(stripped: str, connections: list[dict[str, Any]]) -> None:
    """Handle one line inside the ``connections:`` block."""
    if stripped.startswith("- from:"):
        connections.append({"from": _yaml_value(stripped), "to": ""})
    elif stripped.startswith("to:") and connections:
        connections[-1]["to"] = _yaml_value(stripped)


def _parse_service_attr(service: dict[str, Any], stripped: str, indent: int) -> None:
    """Handle ``name:`` / ``desc:`` / ``status:`` of the current service."""
    if indent < 8:
        return
    for key in ("name", "desc", "status"):
        if stripped.startswith(f"{key}:"):
            service[key] = _yaml_value(stripped)
            return


def _parse_layer_line(
    result: dict[str, Any], layer: dict[str, Any] | None, service: dict[str, Any] | None, stripped: str, indent: int
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Handle one line inside ``layers:``; returns the updated (current_layer, current_service)."""
    if indent == 2 and stripped.startswith("- id:"):
        l_id = _yaml_value(stripped)
        layer = {"id": l_id, "name": l_id, "color": "#38bdf8", "services": []}
        result["layers"].append(layer)
        return layer, None
    if layer is None:
        return layer, service
    if indent == 4 and stripped.startswith("name:"):
        layer["name"] = _yaml_value(stripped)
    elif indent == 4 and stripped.startswith("color:"):
        layer["color"] = _yaml_value(stripped)
    elif indent == 6 and stripped.startswith("- id:"):
        s_id = _yaml_value(stripped)
        service = {"id": s_id, "name": s_id, "desc": "", "status": "active"}
        layer["services"].append(service)
    elif service is not None:
        _parse_service_attr(service, stripped, indent)
    return layer, service


def _parse_yaml_fallback(text: str) -> dict[str, Any]:
    """Line-based parser for the small YAML subset used by architecture descriptors."""
    result: dict[str, Any] = {"layers": [], "connections": []}
    current_layer: dict[str, Any] | None = None
    current_service: dict[str, Any] | None = None
    in_connections = False

    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))

        if stripped.startswith("title:"):
            result["title"] = _yaml_value(stripped)
        elif stripped.startswith("description:"):
            result["description"] = _yaml_value(stripped)
        elif stripped == "connections:":
            in_connections = True
            current_layer = None
            current_service = None
        elif stripped == "layers:":
            in_connections = False
        elif in_connections:
            _parse_connection_line(stripped, result["connections"])
        else:
            current_layer, current_service = _parse_layer_line(result, current_layer, current_service, stripped, indent)

    return result


def get_default_architecture() -> dict[str, Any]:
    """Fallback architecture when input is empty or invalid."""
    return {
        "title": "System Architecture Overview",
        "description": "Multi-tier layered system topography and microservices map",
        "layers": [
            {
                "id": "presentation",
                "name": "Layer 1: Frontend & Presentation",
                "color": "#38bdf8",
                "services": [
                    {
                        "id": "web-app",
                        "name": "Web Application",
                        "desc": "Interactive single-page app and client portal",
                        "status": "active",
                    },
                    {
                        "id": "admin-portal",
                        "name": "Admin Console",
                        "desc": "Back-office management interface",
                        "status": "active",
                    },
                ],
            },
            {
                "id": "gateway",
                "name": "Layer 2: Gateway & Security",
                "color": "#0284c7",
                "services": [
                    {
                        "id": "api-gateway",
                        "name": "API Gateway",
                        "desc": "Reverse proxy, rate limiting and auth routing",
                        "status": "active",
                    }
                ],
            },
            {
                "id": "application",
                "name": "Layer 3: Core Application Services",
                "color": "#8b5cf6",
                "services": [
                    {
                        "id": "core-engine",
                        "name": "Core Service Engine",
                        "desc": "Business logic and async tasks",
                        "status": "active",
                    },
                    {
                        "id": "auth-service",
                        "name": "Auth Service",
                        "desc": "Identity provider and token validator",
                        "status": "active",
                    },
                ],
            },
            {
                "id": "persistence",
                "name": "Layer 4: Storage & Persistence",
                "color": "#10b981",
                "services": [
                    {
                        "id": "db-primary",
                        "name": "Primary Database",
                        "desc": "Relational transactional database",
                        "status": "active",
                    },
                    {
                        "id": "cache-store",
                        "name": "Memory Cache",
                        "desc": "Key-value cache and fast buffer",
                        "status": "active",
                    },
                ],
            },
        ],
        "connections": [
            {"from": "presentation", "to": "gateway"},
            {"from": "gateway", "to": "application"},
            {"from": "application", "to": "persistence"},
        ],
    }


STATUS_COLORS = {
    "active": "#10b981",
    "dev": "#f59e0b",
    "frozen": "#a855f7",
    "deprecated": "#f43f5e",
}


def compile_floorplan_svg(arch: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """
    Renders vector SVG graphic string and coordinates registry from architecture dict.
    """
    layers = _dicts(arch.get("layers"))
    if not layers:
        arch = get_default_architecture()
        layers = arch["layers"]

    connections = _dicts(arch.get("connections"))

    svg_width = 1200
    layer_height = 160
    layer_gap = 50
    margin_top = 40
    layer_width = 1080
    layer_x = 60

    total_height = margin_top + len(layers) * (layer_height + layer_gap) + 80

    layer_coords: dict[str, tuple[float, float, float, float]] = {}
    service_coords: dict[str, tuple[float, float, float, float]] = {}

    svg_parts: list[str] = [
        f'<svg viewBox="0 0 {svg_width} {total_height}" width="100%" height="100%" '
        'xmlns="http://www.w3.org/2000/svg" id="arch-svg">'
    ]

    svg_parts.append("""
      <defs>
        <filter id="glow" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="3" result="blur" />
          <feComposite in="SourceGraphic" in2="blur" operator="over" />
        </filter>
        <marker id="arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#38bdf8" />
        </marker>
        <pattern id="grid" width="40" height="40" patternUnits="userSpaceOnUse">
          <path d="M 40 0 L 0 0 0 40" fill="none" stroke="rgba(255,255,255,0.03)" stroke-width="1" />
        </pattern>
      </defs>
      <rect width="100%" height="100%" fill="url(#grid)" />
    """)

    # Render Layers
    for i, layer in enumerate(layers):
        l_id = str(layer.get("id", f"layer_{i}"))
        l_name = str(layer.get("name", f"Layer {i + 1}"))
        color = _safe_color(layer.get("color", DEFAULT_COLOR))
        y = margin_top + i * (layer_height + layer_gap)

        layer_coords[l_id] = (layer_x, y, layer_width, layer_height)

        svg_parts.append(f"""
        <g id="layer-{_esc(l_id)}" class="layer-container" data-layer-id="{_esc(l_id)}">
          <rect x="{layer_x}" y="{y}" width="{layer_width}" height="{layer_height}" rx="12"
                fill="#0b101d" stroke="{color}" stroke-opacity="0.35" stroke-width="1.5" />
          <rect x="{layer_x}" y="{y}" width="{layer_width}" height="32" rx="12"
                fill="{color}" fill-opacity="0.1" />
          <text x="{layer_x + 18}" y="{y + 21}" fill="{color}" font-family="monospace" font-size="12" font-weight="700">
            {_esc(l_name.upper())}
          </text>
        """)

        # Render Services inside Layer
        services = _dicts(layer.get("services"))
        if services:
            num_services = len(services)
            card_gap = 20
            available_width = layer_width - 40
            card_width = min(260, (available_width - (num_services - 1) * card_gap) // num_services)
            card_height = 95
            start_x = layer_x + 20

            for j, s in enumerate(services):
                s_id = str(s.get("id", f"{l_id}_s{j}"))
                s_name = str(s.get("name", s_id))
                s_desc = str(s.get("desc", ""))
                s_status = str(s.get("status", "active")).lower()
                status_color = STATUS_COLORS.get(s_status, "#10b981")
                sx = start_x + j * (card_width + card_gap)
                sy = y + 46

                service_coords[s_id] = (sx, sy, card_width, card_height)

                safe_desc = (s_desc[:34] + "...") if len(s_desc) > 34 else s_desc
                badge_w = 44
                badge_h = 13
                badge_x = sx + card_width - badge_w - 6
                badge_y = sy + 6

                svg_parts.append(f"""
                <g id="svc-{_esc(s_id)}" class="service-node" data-id="{_esc(s_id)}" data-name="{_esc(s_name.lower())}"
                   data-desc="{_esc(s_desc.lower())}" data-status="{_esc(s_status)}" data-layer="{_esc(l_id)}" cursor="pointer"
                   role="button" tabindex="0" data-action="selectService" data-arg="{_esc(s_id)}" data-title="{_esc(s_name)}" data-text="{_esc(s_desc)}" data-color="{color}" data-state="{_esc(s_status)}">
                  <rect x="{sx}" y="{sy}" width="{card_width}" height="{card_height}" rx="8"
                        fill="#101524" stroke="rgba(255,255,255,0.08)" stroke-width="1" class="svc-box" />
                  <circle cx="{sx + 18}" cy="{sy + 20}" r="4.5" fill="{color}" />
                  <text x="{sx + 28}" y="{sy + 24}" fill="#f1f5f9" font-family="monospace" font-size="11.5" font-weight="600">
                    {_esc(s_name)}
                  </text>
                  <g class="status-badge">
                    <rect x="{badge_x}" y="{badge_y}" width="{badge_w}" height="{badge_h}" rx="3"
                          fill="{status_color}" fill-opacity="0.18" stroke="{status_color}" stroke-width="0.8" />
                    <text x="{badge_x + badge_w / 2}" y="{badge_y + 9.5}" fill="{status_color}"
                          font-family="monospace" font-size="7.5" font-weight="700" text-anchor="middle">
                      {_esc(s_status.upper())}
                    </text>
                  </g>
                  <text x="{sx + 14}" y="{sy + 52}" fill="#94a3b8" font-family="sans-serif" font-size="10.5">
                    {_esc(safe_desc)}
                  </text>
                  <text x="{sx + 14}" y="{sy + 76}" fill="{color}" font-family="monospace" font-size="9.5" opacity="0.8">
                    id: {_esc(s_id)}
                  </text>
                </g>
                """)

        svg_parts.append("</g>")

    # Render Connections
    for conn in connections:
        src = str(conn.get("from", ""))
        dst = str(conn.get("to", ""))

        src_rect = service_coords.get(src) or layer_coords.get(src)
        dst_rect = service_coords.get(dst) or layer_coords.get(dst)

        if src_rect and dst_rect:
            x1 = src_rect[0] + src_rect[2] / 2
            y1 = src_rect[1] + src_rect[3]
            x2 = dst_rect[0] + dst_rect[2] / 2
            y2 = dst_rect[1]

            dy = (y2 - y1) / 2
            path_d = f"M {x1} {y1} C {x1} {y1 + dy}, {x2} {y2 - dy}, {x2} {y2}"
            svg_parts.append(f"""
            <path d="{path_d}" fill="none" stroke="rgba(56, 189, 248, 0.4)" stroke-width="2"
                  stroke-dasharray="4,4" marker-end="url(#arrow)" class="conn-line" id="conn-{_esc(src)}-{_esc(dst)}" />
            """)

    svg_parts.append("</svg>")
    return "\n".join(svg_parts), arch


def generate_floorplan_html(arch: dict[str, Any]) -> str:
    """Compiles architecture into a complete interactive HTML page (CSP-safe).

    No inline scripts or on*= attributes: behaviour lives in js/floorplan.js and
    is wired through data-action/data-arg delegation (portal-core.js). Every
    interpolated value is HTML-escaped; colours must be strict hex.
    """
    svg_content, safe_arch = compile_floorplan_svg(arch)
    title = _esc(safe_arch.get("title", "Declarative Architecture Floorplan"))
    desc = _esc(safe_arch.get("description", "System layers and topology generated by Knowledge Portal"))

    layer_pills_html = []
    for layer in _dicts(safe_arch.get("layers")):
        lid = _esc(layer.get("id", ""))
        lname = _esc(layer.get("name", layer.get("id", "")))
        lcol = _safe_color(layer.get("color", DEFAULT_COLOR))
        layer_pills_html.append(
            f'<button class="layer-pill active" data-layer="{lid}" data-action="toggleLayer" data-arg="{lid}" '
            f'style="border-left: 3px solid {lcol};">{lname}</button>'
        )
    layer_pills_str = "\n".join(layer_pills_html)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{title} — Knowledge Portal Floorplan</title>
<style>
  :root {{
    --bg: #070a12;
    --panel: #0b101d;
    --border: rgba(255,255,255,0.09);
    --cyan: #38bdf8;
    --emerald: #10b981;
    --text: #f1f5f9;
    --muted: #94a3b8;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: var(--bg); color: var(--text);
    font-family: system-ui, -apple-system, sans-serif;
    min-height: 100vh; overflow: hidden; display: flex; flex-direction: column;
  }}
  header {{
    background: rgba(7, 10, 18, 0.94); backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border); padding: 10px 18px;
    display: flex; justify-content: space-between; align-items: center; z-index: 10;
    gap: 12px; flex-wrap: wrap;
  }}
  .title-wrap h1 {{ font-size: 14px; font-weight: 700; color: #fff; }}
  .title-wrap p {{ font-size: 10.5px; color: var(--muted); margin-top: 1px; }}
  .search-wrap input {{
    background: #0f172a; border: 1px solid var(--border); color: #fff;
    padding: 5px 12px; border-radius: 6px; font-size: 11px; width: 190px;
    outline: none; transition: color 0.15s ease-out, background-color 0.15s ease-out, border-color 0.15s ease-out;
  }}
  .search-wrap input:focus {{ border-color: var(--cyan);
 }}
  .layer-pills-bar {{ display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }}
  .layer-pill {{
    background: var(--panel); border: 1px solid var(--border); color: var(--muted);
    padding: 4px 8px; border-radius: 4px; font-size: 10px; cursor: pointer; transition: color 0.15s ease-out, background-color 0.15s ease-out, border-color 0.15s ease-out;
    font-weight: 500;
  }}
  .layer-pill.active {{ color: #fff; background: rgba(255,255,255,0.06); }}
  .controls {{ display: flex; gap: 6px; align-items: center; }}
  .btn {{
    background: var(--panel); border: 1px solid var(--border); color: var(--text);
    padding: 5px 10px; border-radius: 6px; font-size: 11px; cursor: pointer; transition: color 0.15s ease-out, background-color 0.15s ease-out, border-color 0.15s ease-out;
  }}
  .btn:hover {{ border-color: var(--cyan); color: #fff; }}
  #viewport {{
    flex: 1; position: relative; overflow: auto; background: #05070f;
    display: flex; justify-content: center; padding: 20px;
  }}
  .svc-box:hover {{ stroke: var(--cyan) !important; stroke-width: 1.5 !important; }}
  .service-node {{ transition: opacity 0.2s ease-out; }}
  #sidebar {{
    position: fixed; right: 0; top: 52px; bottom: 0; width: 320px;
    background: var(--panel); border-left: 1px solid var(--border);
    padding: 18px; transform: translateX(100%); transition: transform 0.25s ease-out;
    z-index: 20; box-shadow: -4px 0 20px rgba(0,0,0,0.5);
  }}
  #sidebar.open {{ transform: translateX(0); }}
  .side-close {{ float: right; background: none; border: none; color: var(--muted); font-size: 18px; cursor: pointer; }}
  .side-title {{ font-size: 15px; font-weight: 700; color: #fff; }}
  .side-meta {{ font-size: 12px; line-height: 1.6; color: var(--muted); margin-top: 14px; }}
  .badge-status {{
    font-size: 9px; font-family: monospace; font-weight: 700; padding: 2px 6px;
    border-radius: 3px; border: 1px solid var(--emerald); color: var(--emerald); background: rgba(16,185,129,0.15);
  }}
</style>
<script src="portal-core.js"></script>
<script src="live-reload.js"></script>
</head>
<body>
<main id="main" style="display:contents">
<header>
  <div class="title-wrap">
    <h1>🏗️ {title}</h1>
    <p>{desc} · Declarative Vector Floorplan</p>
  </div>
  <div class="search-wrap">
    <input type="search" id="fp-search" placeholder="🔍 Search services..." autocomplete="off">
  </div>
  <div class="layer-pills-bar">
    {layer_pills_str}
  </div>
  <div class="controls">
    <button class="btn" data-action="zoom" data-arg="1.15">🔍 Zoom In</button>
    <button class="btn" data-action="zoom" data-arg="0.85">🔍 Zoom Out</button>
    <button class="btn" data-action="resetZoom">↺ Reset</button>
  </div>
</header>

<div id="viewport">
  <div id="svg-wrap" style="transform-origin: top center; transition: transform 0.15s ease-out; width: 100%; max-width: 1200px;">
    {svg_content}
  </div>
</div>

<div id="sidebar">
  <button class="side-close" data-action="closeSidebar">&times;</button>
  <div style="display:flex; align-items:center; gap:8px;">
    <div class="side-title" id="side-name">Service Details</div>
    <span id="side-status" class="badge-status">ACTIVE</span>
  </div>
  <div class="side-meta">
    <p style="margin-bottom:8px"><b>Identifier:</b> <code id="side-id" style="color:var(--cyan)">-</code></p>
    <p style="margin-bottom:8px"><b>Description:</b> <span id="side-desc">-</span></p>
  </div>
</div>
</main>

<script src="js/floorplan.js"></script>
</body>
</html>"""
    return html


def generate_floorplan_from_yaml(yaml_path: Path, output_html_path: Path) -> Path:
    """
    Main entry point: loads architecture file, generates interactive HTML floorplan.
    """
    if yaml_path.exists():
        content = yaml_path.read_text(encoding="utf-8", errors="replace")
        if yaml_path.suffix.lower() == ".json":
            try:
                arch = json.loads(content)
            except ValueError as exc:
                logger.debug("invalid JSON architecture file, using default: %s", exc)
                arch = get_default_architecture()
        else:
            arch = parse_yaml_zero_dep(content)
    else:
        arch = get_default_architecture()

    html = generate_floorplan_html(arch)
    output_html_path.parent.mkdir(parents=True, exist_ok=True)
    output_html_path.write_text(html, encoding="utf-8")
    return output_html_path
