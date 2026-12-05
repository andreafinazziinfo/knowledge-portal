const HIST_KEY = 'kp_ai_mission_history_v1';
let LAST_TEXT = '';

const PRESETS = [
  {
    id: 'blast',
    title: '💥 Pre-PR Blast Radius',
    desc: 'Impact + callers + invariants check',
    task: 'server',
    mode: 'mission',
  },
  {
    id: 'onboard',
    title: '🧭 Onboard Core Module',
    desc: 'Context pack + call chains + health',
    task: 'mcp_server',
    mode: 'mission',
  },
  {
    id: 'security',
    title: '🛡️ Security & Invariants Audit',
    desc: 'Read-only invariants + compliance',
    task: 'security',
    mode: 'invariants',
  },
  {
    id: 'git',
    title: '🌿 Review Stacked PR & Worktrees',
    desc: 'Git DAG + PR doc-drift context',
    task: 'main',
    mode: 'pr',
  },
  { id: 'adr', title: '📘 ADR & Runbook Briefing', desc: 'Summarize ADRs & runbooks via CodeMode', mode: 'cm_adr' },
  { id: 'exec', title: '🎯 Executive Mission Control Brief', desc: 'KPI snapshot + top anomalies', mode: 'mc' },
];

const MCP_CATALOG = [
  {
    name: 'portal_mission_control',
    prompt: 'Call portal_mission_control() and summarize top P0/P1 anomalies and subsystem health.',
  },
  {
    name: 'portal_slice_for_task',
    prompt: 'Call portal_slice_for_task(task="<your-task>", max_tokens=2000) to get compact module cards + fast tests.',
  },
  {
    name: 'portal_check_diff',
    prompt: 'Call portal_check_diff() to run AI Slop & Cheat Guard, Change Risk Score, and exact fast tests.',
  },
  {
    name: 'portal_test_oracle',
    prompt: 'Call portal_test_oracle(files=["path/to/file.py"]) to get the 3-8 fastest tests + pytest/vitest command.',
  },
  {
    name: 'portal_agent_instructions_audit',
    prompt: 'Call portal_agent_instructions_audit() to audit CLAUDE.md / AGENTS.md dead paths and token bloat.',
  },
  {
    name: 'portal_handoff_pack',
    prompt: 'Call portal_handoff_pack(task="<your-task>", max_tokens=1500) to generate a portable cross-agent handoff.',
  },
  {
    name: 'portal_sarif_findings',
    prompt: 'Call portal_sarif_findings() to inspect Semgrep, Gitleaks, CodeQL, Trivy, Ruff & Hadolint SARIF findings.',
  },
  {
    name: 'portal_git_dag',
    prompt: 'Call portal_git_dag() and list recommended PR merge order and stale/dirty worktrees.',
  },
  {
    name: 'portal_adr_graph',
    prompt: 'Call portal_adr_graph() and summarize accepted vs proposed ADRs and available runbooks.',
  },
  {
    name: 'portal_mission_pack',
    prompt: 'Call portal_mission_pack(task="<your-task>", max_tokens=4000) before editing any files.',
  },
  {
    name: 'portal_validate_change',
    prompt: 'Call portal_validate_change(paths=["path/to/file.py"]) to verify invariants and blast radius.',
  },
  {
    name: 'portal_codemode',
    prompt: 'Call portal_codemode(code="result = portal.mission_control()[\'kpis\']") for custom read-only queries.',
  },
  {
    name: 'portal://mission-control',
    prompt: 'Read MCP resource portal://mission-control for the executive JSON snapshot.',
  },
  { name: 'portal://git-dag', prompt: 'Read MCP resource portal://git-dag for worktree hygiene and stacked-PR DAG.' },
  {
    name: 'portal://adr-graph',
    prompt: 'Read MCP resource portal://adr-graph for the ADR dependency graph and runbooks.',
  },
];

function setOutput(label, text) {
  LAST_TEXT = text;
  document.getElementById('out-mode').textContent = label;
  document.getElementById('out-pre').textContent = text;
  const est = Math.max(1, Math.round(text.length / 4));
  document.getElementById('tok-badge').textContent = `~${est} tokens`;
}

function pushHistory(title) {
  let arr = [];
  try {
    arr = JSON.parse(localStorage.getItem(HIST_KEY) || '[]');
  } catch (_) {}
  arr.unshift({ title, ts: new Date().toISOString().slice(11, 19) });
  arr = arr.slice(0, 8);
  try {
    localStorage.setItem(HIST_KEY, JSON.stringify(arr));
  } catch (_) {}
  renderHistory(arr);
}

function renderHistory(arr) {
  const box = document.getElementById('hist-list');
  if (!arr || !arr.length) {
    box.textContent = 'No missions run yet.';
    return;
  }
  box.innerHTML = arr
    .map(
      (h) =>
        `<div style="padding:4px 0;border-bottom:1px solid var(--border,rgba(255,255,255,0.06));">${Portal.esc.html(h.ts)} · <strong>${Portal.esc.html(h.title)}</strong></div>`,
    )
    .join('');
}

async function runMissionPack(task) {
  const q = (task || document.getElementById('mission-task').value || 'architecture').trim();
  const budget = document.getElementById('mission-budget').value || '4000';
  setOutput('LOADING', `Generating Mission Pack for "${q}"...`);
  try {
    const r = await fetch(`/api/mission-pack?task=${encodeURIComponent(q)}&max_tokens=${encodeURIComponent(budget)}`);
    const j = await r.json();
    setOutput('MISSION PACK', j.markdown || JSON.stringify(j, null, 2));
    pushHistory(`Mission: ${q}`);
  } catch (e) {
    setOutput('ERROR', 'Failed to fetch /api/mission-pack: ' + e.message);
  }
}

async function runImpact() {
  const q = (document.getElementById('mission-task').value || 'server').trim();
  setOutput('LOADING', `Computing blast radius for "${q}"...`);
  try {
    const r = await fetch(`/api/impact?target=${encodeURIComponent(q)}&depth=3`);
    const j = await r.json();
    setOutput('BLAST RADIUS', JSON.stringify(j, null, 2));
    pushHistory(`Impact: ${q}`);
  } catch (e) {
    setOutput('ERROR', e.message);
  }
}

async function runPrContext(base) {
  const b = base || 'main';
  setOutput('LOADING', `Computing PR context against "${b}"...`);
  try {
    const r = await fetch(`/api/pr-context?base=${encodeURIComponent(b)}`);
    const j = await r.json();
    setOutput('PR CONTEXT', j.pr_comment_markdown || JSON.stringify(j, null, 2));
    pushHistory(`PR Context: ${b}`);
  } catch (e) {
    setOutput('ERROR', e.message);
  }
}

async function runCodeMode(codeOverride) {
  const code = codeOverride || document.getElementById('cm-code').value;
  if (codeOverride) document.getElementById('cm-code').value = codeOverride;
  setOutput('SANDBOX', 'Executing CodeMode AST sandbox...');
  try {
    const r = await fetch('/api/codemode', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code }),
    });
    const j = await r.json();
    setOutput(j.ok ? 'CODEMODE OK' : 'CODEMODE ERR', JSON.stringify(j, null, 2));
    pushHistory('CodeMode query');
  } catch (e) {
    setOutput('ERROR', e.message);
  }
}

document.getElementById('preset-list').innerHTML = PRESETS.map(
  (p) => `
  <button class="preset" type="button" data-pid="${Portal.esc.html(p.id)}">
    <div class="preset-t">${Portal.esc.html(p.title)}</div>
    <div class="preset-d">${Portal.esc.html(p.desc)}</div>
  </button>
`,
).join('');

document.querySelectorAll('.preset').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const p = PRESETS.find((x) => x.id === btn.dataset.pid);
    if (!p) return;
    if (p.mode === 'mission') {
      document.getElementById('mission-task').value = p.task;
      await runMissionPack(p.task);
    } else if (p.mode === 'pr') {
      await runPrContext(p.task);
    } else if (p.mode === 'invariants') {
      const r = await fetch('/api/invariants');
      setOutput('INVARIANTS', JSON.stringify(await r.json(), null, 2));
      pushHistory('Invariants Audit');
    } else if (p.mode === 'mc') {
      const r = await fetch('/api/mission-control');
      setOutput('MISSION CONTROL', JSON.stringify(await r.json(), null, 2));
      pushHistory('Executive Brief');
    } else if (p.mode === 'cm_adr') {
      await runCodeMode(
        'g = portal.adr_graph()\nresult = {"summary": g.get("summary"), "runbooks": [r.get("title") for r in g.get("runbooks", [])]}',
      );
    }
  });
});

document.getElementById('mcp-catalog').innerHTML = MCP_CATALOG.map(
  (m, i) => `
  <div class="mcp-item">
    <code>${Portal.esc.html(m.name)}</code>
    <button class="btn" style="padding:3px 7px;font-size:10.5px;" type="button" data-mi="${i}">Copy Prompt</button>
  </div>
`,
).join('');

document.querySelectorAll('#mcp-catalog button').forEach((btn) => {
  btn.addEventListener('click', () => {
    const item = MCP_CATALOG[Number(btn.dataset.mi)];
    if (item && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(item.prompt);
    }
    btn.textContent = 'Copied!';
    setTimeout(() => {
      btn.textContent = 'Copy Prompt';
    }, 1300);
  });
});

document.getElementById('mission-budget').addEventListener('input', (e) => {
  document.getElementById('tok-lbl').textContent = e.target.value;
});
document.getElementById('btn-run-mission').addEventListener('click', () => runMissionPack());
document.getElementById('btn-run-slice').addEventListener('click', async () => {
  const q = (document.getElementById('mission-task').value || 'architecture').trim();
  const budget = Number(document.getElementById('mission-budget').value || 2000);
  setOutput('LOADING', `Slicing task "${q}" (<= ${budget} tokens)...`);
  try {
    const r = await fetch('/api/slice-for-task', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task: q, max_tokens: budget }),
    });
    const j = await r.json();
    setOutput(`SLICE (${j.budget_used_tokens || 0}/${budget} tok)`, JSON.stringify(j, null, 2));
    pushHistory(`Slice: ${q}`);
  } catch (e) {
    setOutput('ERROR', e.message);
  }
});

document.getElementById('btn-run-diff').addEventListener('click', async () => {
  const raw = (document.getElementById('diff-files').value || '').trim();
  const files = raw
    ? raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
    : [];
  setOutput('LOADING', 'Running Diff & AI Slop Guard...');
  try {
    const r = await fetch('/api/check-diff', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ files, base: 'HEAD', max_tokens: 1500 }),
    });
    const j = await r.json();
    const alerts = (j.slop_and_cheat_alerts || []).length;
    document.getElementById('diff-summary').innerHTML =
      `Status: <strong>${Portal.esc.html(j.status || 'PASS')}</strong> · Change Risk: <strong>${Portal.esc.html(j.change_risk_score ?? 0)}/100</strong> · Blast d1: <strong>${Portal.esc.html(j.blast_radius_d1 ?? 0)}</strong> · Slop Alerts: <strong>${alerts}</strong>`;
    setOutput(`DIFF GUARD (${j.status || 'PASS'})`, JSON.stringify(j, null, 2));
    pushHistory(`Diff Guard (${j.status || 'PASS'})`);
  } catch (e) {
    setOutput('ERROR', e.message);
  }
});

document.getElementById('btn-run-oracle').addEventListener('click', async () => {
  const raw = (
    document.getElementById('diff-files').value ||
    document.getElementById('mission-task').value ||
    ''
  ).trim();
  setOutput('LOADING', 'Querying Test Oracle...');
  try {
    const r = await fetch(`/api/test-oracle?files=${encodeURIComponent(raw)}`);
    const j = await r.json();
    setOutput(`TEST ORACLE (${j.matched_count || 0})`, JSON.stringify(j, null, 2));
    pushHistory(`Test Oracle: ${raw || 'all'}`);
  } catch (e) {
    setOutput('ERROR', e.message);
  }
});

document.getElementById('btn-copy-handoff').addEventListener('click', async () => {
  const q = (document.getElementById('mission-task').value || '').trim();
  const raw = (document.getElementById('diff-files').value || '').trim();
  const files = raw
    ? raw
        .split(',')
        .map((s) => s.trim())
        .filter(Boolean)
    : [];
  const b = document.getElementById('btn-copy-handoff');
  try {
    const r = await fetch('/api/handoff-pack', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ task: q, files, max_tokens: 1500 }),
    });
    const j = await r.json();
    const txt = JSON.stringify(j, null, 2);
    setOutput(`HANDOFF (${j.estimated_tokens || 0} tok)`, txt);
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt);
    b.textContent = '✅ Handoff Copied!';
    setTimeout(() => {
      b.textContent = '📦 Copy AI Handoff Pack (≤ 1.5k tok)';
    }, 1500);
    pushHistory('AI Handoff Pack');
  } catch (e) {
    setOutput('ERROR', e.message);
  }
});

(async function loadAgentHygiene() {
  const box = document.getElementById('hygiene-box');
  const badge = document.getElementById('hygiene-badge');
  let data = window.AGENT_INSTRUCTIONS_AUDIT || null;
  if (!data) {
    for (const u of ['/api/agent-instructions-audit?detail=full', '../data/agent-instructions-audit.json']) {
      try {
        const r = await fetch(u);
        if (r.ok) {
          data = await r.json();
          break;
        }
      } catch (_) {}
    }
  }
  if (!data || !data.summary) {
    box.textContent = 'No agent instruction files detected.';
    return;
  }
  const s = data.summary;
  badge.textContent = `${s.hygiene_score ?? 100}/100 · ~${s.total_tokens ?? 0} tok`;
  const filesHtml = (data.files || [])
    .slice(0, 5)
    .map(
      (f) =>
        `<div style="padding:3px 0;border-bottom:1px solid var(--border,rgba(255,255,255,0.06));"><code>${Portal.esc.html(f.path)}</code> · ${Portal.esc.html(f.estimated_tokens)} tok · <strong>${Portal.esc.html(f.bloat_level)}</strong> · ${Portal.esc.html(f.dead_paths_count)} dead paths</div>`,
    )
    .join('');
  box.innerHTML =
    (filesHtml || 'No instruction files found.') +
    `<div style="margin-top:6px;">Dead paths: <strong>${Portal.esc.html(s.dead_paths_count)}</strong> · Duplications: <strong>${Portal.esc.html(s.duplications_count)}</strong> · Contradictions: <strong>${Portal.esc.html(s.contradictions_count)}</strong></div>`;
})();
document.getElementById('btn-run-impact').addEventListener('click', runImpact);
document.getElementById('btn-run-pr').addEventListener('click', () => runPrContext('main'));
document.getElementById('btn-run-cm').addEventListener('click', () => runCodeMode());
document
  .getElementById('btn-cm-adr')
  .addEventListener('click', () =>
    runCodeMode(
      'g = portal.adr_graph()\nresult = {"total_adrs": g.get("total_adrs"), "by_status": g.get("by_status"), "runbooks": len(g.get("runbooks", []))}',
    ),
  );
document
  .getElementById('btn-cm-health')
  .addEventListener('click', () => runCodeMode('h = portal.health()\nresult = h.get("summary", {})'));

document.getElementById('btn-copy-out').addEventListener('click', () => {
  const txt = LAST_TEXT || document.getElementById('out-pre').textContent || '';
  if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt);
  const b = document.getElementById('btn-copy-out');
  b.textContent = '✅ Copied!';
  setTimeout(() => {
    b.textContent = '📋 Copy Context Pack';
  }, 1400);
});
document.getElementById('btn-dl-md').addEventListener('click', () => {
  const txt = LAST_TEXT || document.getElementById('out-pre').textContent || '';
  const blob = new Blob([txt], { type: 'text/markdown' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'ai-mission-pack.md';
  a.click();
});

try {
  renderHistory(JSON.parse(localStorage.getItem(HIST_KEY) || '[]'));
} catch (_) {}
