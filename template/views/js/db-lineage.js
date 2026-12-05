let DATA = window.DB_SCHEMA || {
  schema_version: '1.0.0',
  summary: { total_tables: 0, relationships_count: 0 },
  tables: [],
};

let filter = 'all';
let query = '';
let networkInitialized = false;
let networkInstance = null;

async function init() {
  if (!DATA.tables || DATA.tables.length === 0) {
    try {
      const res = await fetch('../data/db-schema.json');
      if (res.ok) {
        DATA = await res.json();
      }
    } catch (e) {
      // In standalone or static offline mode without HTTP server
    }
  }
  updateKPIs();
  setupEvents();
  render();
}

function updateKPIs() {
  const tables = DATA.tables || [];
  let totalCols = 0;
  let totalPks = 0;
  let totalFks = 0;

  tables.forEach((t) => {
    (t.columns || []).forEach((c) => {
      totalCols++;
      if (c.pk) totalPks++;
    });
    totalFks += (t.foreign_keys || []).length;
  });

  document.getElementById('kpi-tables').textContent = tables.length;
  document.getElementById('kpi-fks').textContent = totalFks;
  document.getElementById('kpi-cols').textContent = totalCols;
  document.getElementById('kpi-pks').textContent = totalPks;
}

function setupEvents() {
  const searchInput = document.getElementById('q');
  searchInput.addEventListener('input', (e) => {
    query = e.target.value.trim().toLowerCase();
    render();
  });

  document.querySelectorAll('.pills button[data-f]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.pills button[data-f]').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      filter = btn.getAttribute('data-f');
      render();
    });
  });
}

function switchDbView(mode) {
  const btnGrid = document.getElementById('btn-grid-view');
  const btnGraph = document.getElementById('btn-graph-view');
  const mainGrid = document.querySelector('main');
  const networkContainer = document.getElementById('network-container');

  if (mode === 'grid') {
    btnGrid.classList.add('active');
    btnGraph.classList.remove('active');
    mainGrid.style.display = 'block';
    networkContainer.style.display = 'none';
  } else {
    btnGraph.classList.add('active');
    btnGrid.classList.remove('active');
    mainGrid.style.display = 'none';
    networkContainer.style.display = 'block';
    if (!networkInitialized && typeof vis !== 'undefined') {
      initRelationalGraph();
      networkInitialized = true;
    }
  }
}
window.switchDbView = switchDbView;

function render() {
  const grid = document.getElementById('grid');
  const emptyState = document.getElementById('empty-state');
  const tables = DATA.tables || [];

  if (tables.length === 0) {
    grid.style.display = 'none';
    emptyState.style.display = 'block';
    return;
  }

  emptyState.style.display = 'none';
  grid.style.display = 'grid';

  const list = tables.filter((t) => {
    if (filter === 'fks' && (!t.foreign_keys || t.foreign_keys.length === 0)) return false;
    if (filter === 'roots' && t.foreign_keys && t.foreign_keys.length > 0) return false;
    if (!query) return true;
    const hay = [
      t.name,
      ...(t.columns || []).map((c) => c.name),
      ...(t.foreign_keys || []).map((fk) => fk.target_table + ' ' + (fk.column || '')),
    ]
      .join(' ')
      .toLowerCase();
    return hay.includes(query);
  });

  if (list.length === 0) {
    grid.innerHTML =
      '<div style="grid-column: 1/-1; text-align:center; padding:40px; color:var(--muted)">No tables match the search filters.</div>';
    return;
  }

  grid.innerHTML = list
    .map((t) => {
      const cols = t.columns || [];
      const fks = t.foreign_keys || [];
      const colListHtml = cols
        .map(
          (c) => `
      <span class="col-item">
        ${c.pk ? '🔑 ' : ''}<span style="color:#fff">${Portal.esc.html(c.name)}</span>: <span style="color:var(--cyan)">${Portal.esc.html(c.type)}</span>
      </span>
    `,
        )
        .join('');

      const fkListHtml = fks
        .map(
          (fk) => `
      <div class="fk-row" data-action="filterTargetTable" data-arg="${Portal.esc.html(fk.target_table)}">
        <span><b>${Portal.esc.html(fk.column || 'FK')}</b> ➔ ${Portal.esc.html(fk.target_table)}</span>
        <span style="color:var(--muted);font-size:10px">Filtra target</span>
      </div>
    `,
        )
        .join('');

      return `
      <div class="card" id="tbl-${Portal.esc.html(t.name)}">
        <div class="card-head">
          <div class="tname">🗄️ ${Portal.esc.html(t.name)}</div>
          <div class="badges">
            <span class="badge b-tbl">${cols.length} COLONNE</span>
            ${fks.length ? `<span class="badge b-fk">${fks.length} RELAZIONI FK</span>` : ''}
          </div>
        </div>
        <div>
          <div class="sec-title">Columns &amp; attributes</div>
          <div class="cols">${colListHtml || '<span style="color:var(--muted)">No columns defined</span>'}</div>
        </div>
        ${
          fks.length
            ? `
        <div>
          <div class="sec-title">Foreign Keys in Uscita</div>
          <div class="fk-list">${fkListHtml}</div>
        </div>`
            : ''
        }
        <div style="display:flex; gap:6px; margin-top:4px; padding-top:8px; border-top:1px solid rgba(255,255,255,0.06);">
          <button class="pill" style="font-size:10.5px; padding:3px 9px; margin:0;" data-action="showDdlPreview" data-arg="${Portal.esc.html(t.name)}">📄 DDL SQL</button>
          <button class="pill" style="font-size:10.5px; padding:3px 9px; margin:0;" data-action="generateJoinQuery" data-arg="${Portal.esc.html(t.name)}">🔍 Query JOIN</button>
        </div>
      </div>
    `;
    })
    .join('');
}

function filterTargetTable(target) {
  document.getElementById('q').value = target;
  query = target.toLowerCase();
  render();
}
window.filterTargetTable = filterTargetTable;

// ── SQL DDL & Query Generation Engine ──
function showDdlPreview(tableName) {
  const t = (DATA.tables || []).find((x) => x.name === tableName);
  if (!t) return;
  let ddl = `CREATE TABLE ${t.name} (\n`;
  const colDefs = (t.columns || []).map((c) => {
    return `  ${c.name} ${c.type}${c.pk ? ' PRIMARY KEY' : ''}${!c.nullable && !c.pk ? ' NOT NULL' : ''}`;
  });
  (t.foreign_keys || []).forEach((fk) => {
    colDefs.push(
      `  CONSTRAINT ${fk.name || 'fk_' + t.name + '_' + fk.target_table} FOREIGN KEY (${fk.column || 'id'}) REFERENCES ${fk.target_table}`,
    );
  });
  ddl += colDefs.join(',\n') + '\n);';
  document.getElementById('sql-modal-title').textContent = `📄 DDL SQL: ${t.name}`;
  document.getElementById('sql-modal-code').textContent = ddl;
  document.getElementById('sql-modal').style.display = 'flex';
}
window.showDdlPreview = showDdlPreview;

function generateJoinQuery(tableName) {
  const t = (DATA.tables || []).find((x) => x.name === tableName);
  if (!t) return;
  let sql = `SELECT\n  t.*`;
  let joins = `FROM ${t.name} t`;
  (t.foreign_keys || []).forEach((fk, idx) => {
    const alias = `ref${idx + 1}`;
    sql += `,\n  ${alias}.*`;
    joins += `\nLEFT JOIN ${fk.target_table} ${alias} ON t.${fk.column || 'id'} = ${alias}.id`;
  });
  sql += `\n${joins}\nLIMIT 100;`;
  document.getElementById('sql-modal-title').textContent = `🔍 Auto-generated JOIN query: ${t.name}`;
  document.getElementById('sql-modal-code').textContent = sql;
  document.getElementById('sql-modal').style.display = 'flex';
}
window.generateJoinQuery = generateJoinQuery;

function copySqlCode() {
  const code = document.getElementById('sql-modal-code').textContent;
  navigator.clipboard.writeText(code);
  const btn = document.getElementById('btn-copy-sql');
  if (btn) {
    btn.textContent = '✓ Copiato!';
    setTimeout(() => {
      btn.textContent = '📋 Copia SQL';
    }, 2000);
  }
}
window.copySqlCode = copySqlCode;

function closeSqlModal() {
  document.getElementById('sql-modal').style.display = 'none';
}
window.closeSqlModal = closeSqlModal;

function exportSchemaJson() {
  const blob = new Blob([JSON.stringify(DATA, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = 'db-schema.json';
  a.click();
  URL.revokeObjectURL(url);
}
window.exportSchemaJson = exportSchemaJson;

function initRelationalGraph() {
  const container = document.getElementById('vis-network');
  const nodes = [];
  const edges = [];
  const tables = DATA.tables || [];

  tables.forEach((t) => {
    nodes.push({
      id: t.name,
      label: t.name,
      shape: 'box',
      color: {
        background: '#191919',
        border: '#ececec',
        highlight: { background: '#101524', border: '#ececec' },
      },
      font: { color: '#f1f5f9', face: 'monospace', size: 12 },
      margin: 9,
    });

    (t.foreign_keys || []).forEach((fk) => {
      if (fk.target_table) {
        edges.push({
          from: t.name,
          to: fk.target_table,
          arrows: 'to',
          label: fk.column || '',
          font: { color: '#b4b4b4', size: 10, align: 'middle' },
          color: { color: 'rgba(34, 211, 238, 0.5)', highlight: '#22d3ee' },
        });
      }
    });
  });

  const netData = {
    nodes: new vis.DataSet(nodes),
    edges: new vis.DataSet(edges),
  };

  const options = {
    physics: {
      solver: 'forceAtlas2Based',
      forceAtlas2Based: {
        gravitationalConstant: -45,
        centralGravity: 0.005,
        springLength: 100,
        springConstant: 0.16,
      },
      stabilization: { iterations: 120 },
    },
    interaction: {
      hover: true,
      zoomView: true,
      dragView: true,
    },
  };

  networkInstance = new vis.Network(container, netData, options);
  networkInstance.on('click', (params) => {
    if (params.nodes.length > 0) {
      const tableName = params.nodes[0];
      switchDbView('grid');
      document.getElementById('q').value = tableName;
      query = tableName.toLowerCase();
      render();
    }
  });
}

document.addEventListener('DOMContentLoaded', init);

/* Delegated click actions (replace inline on*= handlers). */
Portal.actions.register('closeSqlModal', (a, el) => closeSqlModal());
Portal.actions.register('copySqlCode', (a, el) => copySqlCode());
Portal.actions.register('exportSchemaJson', (a, el) => exportSchemaJson());
Portal.actions.register('filterTargetTable', (a, el) => filterTargetTable(a, el));
Portal.actions.register('generateJoinQuery', (a, el) => generateJoinQuery(a, el));
Portal.actions.register('showDdlPreview', (a, el) => showDdlPreview(a, el));
Portal.actions.register('switchDbView', (a, el) => switchDbView(a, el));
