import perspective from '../../vendor/perspective/client/dist/cdn/perspective.js';
import '../../vendor/perspective/viewer/dist/cdn/perspective-viewer.js';
import '../../vendor/perspective/viewer-datagrid/dist/cdn/perspective-viewer-datagrid.js';

const statusEl = document.getElementById('rowCount');
const viewer = document.getElementById('viewer');
let workerInstance = null;
let currentTable = null;

async function fetchJsonSafe(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
  return await res.json();
}

async function getDatasetRows(key) {
  if (key === 'stack') {
    const d = await fetchJsonSafe('data/stack-ecosystem.json');
    const rows = [];
    for (const dep of d.dependencies || []) {
      rows.push({
        kind: 'Dependency',
        name: dep.name,
        category: dep.ecosystem,
        detail: dep.version,
        scope: dep.scope,
        source: dep.source,
      });
    }
    for (const svc of d.docker_services || []) {
      rows.push({
        kind: 'Docker',
        name: svc.name,
        category: 'Container',
        detail: svc.image,
        scope: 'infra',
        source: svc.source,
      });
    }
    for (const t of d.tools || []) {
      rows.push({
        kind: 'Tooling',
        name: t.name,
        category: t.category,
        detail: 'configured',
        scope: 'dev/ci',
        source: t.source,
      });
    }
    return { rows, config: { group_by: ['kind', 'category'], columns: ['name', 'detail', 'scope', 'source'] } };
  }

  if (key === 'flows') {
    const raw = await fetchJsonSafe('data/process-flows.json');
    const flows = Array.isArray(raw) ? raw : raw.flows || [];
    const rows = flows.map((f) => ({
      kind: f.kind || f.type || 'flow',
      method: f.method || '-',
      name: f.name || f.endpoint || f.route || '',
      file: f.file || f.source || '',
      db_tables: Array.isArray(f.tables) ? f.tables.join(', ') : f.tables || '',
      calls_count: Array.isArray(f.calls) ? f.calls.length : f.calls_count || 0,
    }));
    return { rows, config: { group_by: ['kind', 'method'], columns: ['name', 'file', 'db_tables', 'calls_count'] } };
  }

  if (key === 'graph') {
    const g = await fetchJsonSafe('data/graph.json');
    const rows = (g.nodes || []).map((n) => ({
      type: n.type || n.kind || 'node',
      label: n.label || n.name || n.id,
      file: n.file || n.source_file || '',
      community: String(n.community ?? '0'),
    }));
    return { rows, config: { group_by: ['type'], columns: ['label', 'file', 'community'] } };
  }

  if (key === 'schema') {
    const s = await fetchJsonSafe('data/db-schema.json');
    const rows = [];
    for (const t of s.tables || []) {
      const cols = t.columns || [];
      if (!cols.length) {
        rows.push({
          table: t.name,
          schema: t.schema || 'public',
          hypertable: Boolean(t.is_hypertable),
          column: '-',
          col_type: '-',
          pk: false,
          nullable: true,
        });
      } else {
        for (const c of cols) {
          rows.push({
            table: t.name,
            schema: t.schema || 'public',
            hypertable: Boolean(t.is_hypertable),
            column: c.name,
            col_type: c.type || 'TEXT',
            pk: Boolean(c.pk),
            nullable: Boolean(c.nullable),
          });
        }
      }
    }
    return { rows, config: { group_by: ['table'], columns: ['column', 'col_type', 'pk', 'nullable', 'hypertable'] } };
  }
  return { rows: [], config: {} };
}

window.loadDataset = async function (key, btnEl) {
  document.querySelectorAll('.ds-btn').forEach((b) => b.classList.remove('active'));
  if (btnEl) btnEl.classList.add('active');
  statusEl.textContent = 'Loading...';
  try {
    if (!workerInstance) {
      workerInstance = await perspective.worker();
    }
    const { rows, config } = await getDatasetRows(key);
    if (!rows.length) {
      statusEl.textContent = '0 rows (empty dataset)';
      return;
    }
    const tableName = `portal_${key}_${Date.now()}`;
    const newTable = await workerInstance.table(rows, { name: tableName });
    await viewer.load(workerInstance);
    await viewer.restore({ table: tableName, plugin: 'Datagrid', ...config });
    if (currentTable && currentTable !== newTable) {
      try {
        await currentTable.delete();
      } catch (_) {}
    }
    currentTable = newTable;
    statusEl.textContent = `${rows.length.toLocaleString()} rows`;
  } catch (err) {
    console.error('[DataExplorer]', err);
    statusEl.textContent = `Error: ${err.message}`;
  }
};

window.loadDataset('stack', document.querySelector('.ds-btn[data-ds="stack"]'));

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('loadDataset', (a, el) => window.loadDataset(a, el));
