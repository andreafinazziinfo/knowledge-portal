// Frontend lint gate (dev-only tooling; the runtime stays zero-dependency and air-gapped).
// Vendored code under template/assets and template/vendor is never linted.
import js from '@eslint/js';
import globals from 'globals';
import noUnsanitized from 'eslint-plugin-no-unsanitized';

const portalGlobals = Object.fromEntries(
  [
    'Portal', 'PortalEsc', 'PortalUI', 'PortalSVGViewport', 'KP', 'KPTheme', 'PROJECT_CONFIG',
    'd3', 'vis', 'ForceGraph', 'ForceGraph3D', 'THREE', 'mermaid', 'marked', 'DOMPurify', 'katex',
    'perspective', 'hljs', 'Prism', 'cytoscape', 'echarts', 'Chart', 'SpriteText', 'CodeMirror',
    'monaco', 'require', 'renderMathInElement', 'dagre', 'jsyaml', 'Fuse',
  ].map((n) => [n, 'readonly']),
);

const escape = {
  taggedTemplates: ['Portal.html'],
  methods: ['Portal.html.join', 'Portal.esc.html', 'Portal.esc.attr', 'DOMPurify.sanitize'],
};

export default [
  {
    ignores: ['node_modules/**', 'template/assets/**', 'template/vendor/**', '.venv/**'],
  },
  js.configs.recommended,
  {
    files: [
      'template/dashboard/**/*.js',
      'template/views/js/**/*.js',
      'template/views/portal-*.js',
      'template/views/live-reload.js',
    ],
    plugins: { 'no-unsanitized': noUnsanitized },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: { ...globals.browser, ...portalGlobals },
    },
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    rules: {
      'no-unsanitized/method': ['error', { escape }],
      'no-unsanitized/property': ['error', { escape }],
      'no-eval': 'error',
      'no-implied-eval': 'error',
      'no-new-func': 'error',
      'no-script-url': 'error',
      eqeqeq: ['error', 'always', { null: 'ignore' }],
      'no-empty': ['error', { allowEmptyCatch: true }],
      'no-unused-vars': ['warn', { args: 'none', caughtErrors: 'none' }],
    },
  },
  { files: ['template/views/js/data-explorer.js'], languageOptions: { sourceType: 'module' } },
];
