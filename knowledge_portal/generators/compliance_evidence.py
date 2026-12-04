"""
Knowledge Portal — Compliance & Audit Evidence Pack Engine (ADR-078).
100% Python stdlib zero-dependency control mapper reusing existing portal artifacts:
- Health Engine 4.0 (`arch-health.json`)
- CycloneDX 1.5 SBOM (`sbom.cdx.json`)
- Ownership Map (`ownership.json`)
- IaC Topology (`iac-topology.json`)
- AI Registry (`ai-registry.json`)
- Repository governance files (`SECURITY.md`, `LICENSE`, `CODEOWNERS`, CI workflows)

Maps technical evidence deterministically to:
- SOC2 Type II (CC6 Logical Access, CC7 System Ops, CC8 Change Management)
- ISO 27001:2022 (Annex A.8 Technological Controls)
- EU AI Act (Annex IV Technical Documentation & Transparency)

Outputs `data/compliance-evidence.json` and `data/compliance_evidence.js`.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any
from knowledge_portal.core.log import get_logger

logger = get_logger(__name__)


def _load_json(path: Path) -> dict[str, Any]:
    """Load a JSON object from a file (empty dict when missing or invalid)."""
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except (OSError, ValueError) as exc:
            logger.debug("ignore unreadable %s: %s", path, exc)
    return {}


def _dir_has_any(base: Path, names: tuple[str, ...]) -> bool:
    """True when any of the file names exists directly under ``base``."""
    return any((base / f).is_file() for f in names)


def _nginx_security_headers(iac: dict[str, Any]) -> list[str]:
    """Security headers configured by the nginx proxies found in the IaC topology."""
    headers = list(iac.get("nginx_security_headers") or [])
    if not headers:
        headers = sorted(
            {
                hdr
                for nx in (iac.get("nginx_proxies") or [])
                if isinstance(nx, dict)
                for hdr in (nx.get("security_headers") or {})
            }
        )
    return headers


def _gather_facts(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Collect every number/flag the controls are judged on from portal artifacts and the repo."""
    health = _load_json(data_dir / "arch-health.json")
    sbom = _load_json(data_dir / "sbom.cdx.json")
    iac = _load_json(data_dir / "iac-topology.json")
    ai_reg = _load_json(data_dir / "ai-registry.json")
    cve = _load_json(data_dir / "cve-report.json")
    sarif = _load_json(data_dir / "sarif-findings.json")

    hv4 = health.get("health_v4") or {}
    cve_sum = cve.get("summary") or {}
    sarif_sum = sarif.get("summary") or {}
    iac_sum = iac.get("summary") or {}
    ai_sum = ai_reg.get("summary") or {}
    wf_dir = project_dir / ".github" / "workflows"
    return {
        "cve_available": bool(cve.get("available", False)),
        "cve_crit": int(cve_sum.get("critical", 0)),
        "cve_high": int(cve_sum.get("high", 0)),
        "cve_total": int(cve_sum.get("total", 0)),
        "rel_issues": int((hv4.get("reliability_ast") or {}).get("total_issues", 0) or 0),
        "sarif_crit": int(sarif_sum.get("critical", 0)),
        "sarif_total": int(sarif_sum.get("total", 0)),
        "has_license": _dir_has_any(project_dir, ("LICENSE", "LICENSE.md", "LICENSE.txt")),
        "has_security_md": _dir_has_any(project_dir, ("SECURITY.md", ".github/SECURITY.md")),
        "has_codeowners": _dir_has_any(project_dir, (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")),
        "has_ci": wf_dir.is_dir() and any(wf_dir.glob("*.y*ml")),
        "has_sbom": bool(sbom.get("bomFormat") == "CycloneDX"),
        "sbom_components": len(sbom.get("components") or []),
        "ow_crit": int(((hv4.get("owasp_audit") or {}).get("by_severity") or {}).get("CRITICAL", 0)),
        "unauth_routes": int((hv4.get("api_governance") or {}).get("unprotected_count", 0)),
        "cycles": int((health.get("summary") or {}).get("cycle_count", 0)),
        "has_probes": bool((hv4.get("observability") or {}).get("has_health_probe")),
        "has_lockfile": bool((hv4.get("supply_chain_and_ai") or {}).get("has_lockfile")),
        "iac_misconfigs": int(iac_sum.get("misconfigs_count", 0)),
        "nginx_configs": int(iac_sum.get("nginx_configs", 0)),
        "nginx_sec_headers": _nginx_security_headers(iac),
        "ai_guardrails": int(ai_sum.get("guardrail_findings_count", 0)),
        "ai_models": int(ai_sum.get("unique_models_count", 0)),
        "has_llms": (project_dir / "llms.txt").is_file() or (data_dir.parent / "llms.txt").is_file(),
    }


def _ctrl(fw: str, cid: str, title: str, status: str, evidence: str) -> dict[str, str]:
    """Build one compliance control row."""
    return {"framework": fw, "control_id": cid, "title": title, "status": status, "evidence": evidence}


def _three_level(ok: bool, warn: bool) -> str:
    """PASS when ``ok``, WARN when ``warn``, otherwise FAIL."""
    return "PASS" if ok else ("WARN" if warn else "FAIL")


def _soc2_controls(f: dict[str, Any]) -> list[dict[str, str]]:
    """SOC 2 controls evaluated from the collected facts."""
    unauth, ow_crit, cve_crit, sarif_crit = f["unauth_routes"], f["ow_crit"], f["cve_crit"], f["sarif_crit"]
    return [
        _ctrl(
            "SOC2",
            "CC6.1",
            "Logical Access & Auth on Mutating APIs",
            _three_level(unauth == 0, unauth <= 2),
            f"{unauth} unprotected mutating routes scanned (arch-health.json)",
        ),
        _ctrl(
            "SOC2",
            "CC6.6",
            "Zero Critical OWASP / CVE / SARIF Vulnerabilities",
            "PASS" if (ow_crit == 0 and cve_crit == 0 and sarif_crit == 0) else "FAIL",
            f"{ow_crit} CRITICAL OWASP, {cve_crit} CRITICAL CVEs ({f['cve_total']} total), {sarif_crit} CRITICAL SARIF ({f['sarif_total']} total)",
        ),
        _ctrl(
            "SOC2",
            "CC7.1",
            "System Monitoring & Health Probes",
            _three_level(f["has_probes"] and f["rel_issues"] == 0, f["has_probes"] and f["rel_issues"] <= 25),
            f"/health probe present={f['has_probes']}, Reliability AST issues={f['rel_issues']}",
        ),
        _ctrl(
            "SOC2",
            "CC8.1",
            "Change Management (CI Gates & Ownership)",
            _three_level(f["has_ci"] and f["has_codeowners"], f["has_ci"]),
            f"CI workflows={f['has_ci']}, CODEOWNERS={f['has_codeowners']}, Cycles={f['cycles']}",
        ),
    ]


def _iso_controls(f: dict[str, Any]) -> list[dict[str, str]]:
    """ISO 27001 controls evaluated from the collected facts."""
    cve_crit, cve_high = f["cve_crit"], f["cve_high"]
    misconf = f["iac_misconfigs"]
    hdrs = f["nginx_sec_headers"]
    return [
        _ctrl(
            "ISO27001",
            "A.8.8",
            "Software Supply Chain, SBOM & CVE Management",
            "FAIL"
            if cve_crit > 0
            else (
                "WARN"
                if (not f["cve_available"] or cve_high > 0 or not (f["has_sbom"] and f["has_lockfile"]))
                else "PASS"
            ),
            f"CycloneDX SBOM={f['has_sbom']} ({f['sbom_components']} components), lockfile={f['has_lockfile']}, cve_available={f['cve_available']}, CVEs={f['cve_total']} (CRITICAL={cve_crit}, HIGH={cve_high})",
        ),
        _ctrl(
            "ISO27001",
            "A.8.9",
            "Infrastructure, Nginx & Container Hardening",
            _three_level(misconf == 0, misconf <= 3),
            f"{misconf} IaC/Docker/GHA/Nginx misconfigs; nginx_configs={f['nginx_configs']}, security_headers={len(hdrs)} ({', '.join(hdrs[:6]) or 'none'})",
        ),
        _ctrl(
            "ISO27001",
            "A.8.25",
            "Secure Development Policy & Licensing",
            "PASS" if (f["has_security_md"] and f["has_license"]) else "WARN",
            f"SECURITY.md={f['has_security_md']}, LICENSE={f['has_license']}",
        ),
    ]


def _ai_act_controls(f: dict[str, Any]) -> list[dict[str, str]]:
    """EU AI Act controls evaluated from the collected facts."""
    return [
        _ctrl(
            "EU_AI_ACT",
            "ART.11",
            "Technical Documentation & AI Manifests",
            "PASS" if f["has_llms"] else "WARN",
            f"llms.txt present={f['has_llms']}, AI Models cataloged={f['ai_models']}",
        ),
        _ctrl(
            "EU_AI_ACT",
            "ART.15",
            "AI Robustness & Prompt-Injection Guardrails",
            "PASS" if f["ai_guardrails"] == 0 else "WARN",
            f"{f['ai_guardrails']} LLM guardrail / prompt-injection findings (ai-registry.json)",
        ),
    ]


def _framework_scores(controls: list[dict[str, str]]) -> dict[str, dict[str, Any]]:
    """Pass/warn/fail counts and readiness percentage per framework."""
    by_fw: dict[str, dict[str, Any]] = {}
    for fw in ("SOC2", "ISO27001", "EU_AI_ACT"):
        f_ctrls = [c for c in controls if c["framework"] == fw]
        passed = sum(1 for c in f_ctrls if c["status"] == "PASS")
        warned = sum(1 for c in f_ctrls if c["status"] == "WARN")
        failed = sum(1 for c in f_ctrls if c["status"] == "FAIL")
        score = round(100.0 * (passed + warned * 0.5) / max(1, len(f_ctrls)))
        by_fw[fw] = {"readiness_pct": score, "pass": passed, "warn": warned, "fail": failed, "total": len(f_ctrls)}
    return by_fw


def generate_compliance_evidence(project_dir: Path, data_dir: Path) -> dict[str, Any]:
    """Build deterministic SOC2 / ISO 27001 / EU AI Act readiness report from portal artifacts."""
    project_dir = Path(project_dir).resolve()
    data_dir = Path(data_dir)

    facts = _gather_facts(project_dir, data_dir)
    controls = _soc2_controls(facts) + _iso_controls(facts) + _ai_act_controls(facts)
    by_fw = _framework_scores(controls)

    overall_pct = round(sum(v["readiness_pct"] for v in by_fw.values()) / len(by_fw))
    payload: dict[str, Any] = {
        "generated_at": time.time(),
        "project": project_dir.name,
        "summary": {
            "overall_readiness_pct": overall_pct,
            "total_controls": len(controls),
            "pass_count": sum(1 for c in controls if c["status"] == "PASS"),
            "warn_count": sum(1 for c in controls if c["status"] == "WARN"),
            "fail_count": sum(1 for c in controls if c["status"] == "FAIL"),
            "nginx_configs": facts["nginx_configs"],
            "nginx_security_headers": facts["nginx_sec_headers"],
        },
        "frameworks": by_fw,
        "controls": controls,
    }

    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "compliance-evidence.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")
    (data_dir / "compliance_evidence.js").write_text(
        f"window.COMPLIANCE_EVIDENCE = {json.dumps(payload)};\n", encoding="utf-8"
    )
    return payload
