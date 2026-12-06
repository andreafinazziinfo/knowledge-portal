// Frontend lint gate (dev-only tooling; the runtime stays zero-dependency and air-gapped).
// Vendored code under template/assets and template/vendor is never linted.
import js from '@eslint/js';
import globals from 'globals';
import noUnsanitized from 'eslint-plugin-no-unsanitized';

const portalGlobals = Object.fromEntries(
  [
    'Portal',
    'PortalEsc',
    'PortalUI',
    'PortalSVGViewport',
    'KP',
    'KPTheme',
    'PROJECT_CONFIG',
    'd3',
    'vis',
    'ForceGraph',
    'ForceGraph3D',
    'THREE',
    'mermaid',
    'marked',
    'DOMPurify',
    'katex',
    'perspective',
    'hljs',
    'Prism',
    'cytoscape',
    'echarts',
    'Chart',
    'SpriteText',
    'CodeMirror',
    'monaco',
    'require',
    'renderMathInElement',
    'dagre',
    'jsyaml',
    'Fuse',
  ].map((n) => [n, 'readonly']),
);

// Local rules: markup must be built with the Portal.html tag (escapes every interpolation at runtime),
// never with plain template literals or string concatenation.
const MARKUP = /<[a-zA-Z/!]/;
const portalPlugin = {
  rules: {
    'html-template-tagged': {
      meta: {
        type: 'problem',
        schema: [],
        messages: {
          tpl: 'Template literal with markup and interpolations must use Portal.html`...` (escapes every value).',
          cat: 'Do not build markup by string concatenation: use Portal.html`...` / Portal.html.join().',
        },
      },
      create(context) {
        return {
          TemplateLiteral(node) {
            if (!node.expressions.length) return;
            if (node.parent.type === 'TaggedTemplateExpression') return;
            if (node.quasis.some((q) => MARKUP.test(q.value.cooked))) context.report({ node, messageId: 'tpl' });
          },
          BinaryExpression(node) {
            if (node.operator !== '+') return;
            if (node.parent.type === 'BinaryExpression' && node.parent.operator === '+') return; // report the chain once
            const ops = [];
            (function flat(n) {
              if (n.type === 'BinaryExpression' && n.operator === '+') {
                flat(n.left);
                flat(n.right);
              } else ops.push(n);
            })(node);
            const hasMarkupLiteral = ops.some(
              (o) => o.type === 'Literal' && typeof o.value === 'string' && MARKUP.test(o.value),
            );
            const hasDynamic = ops.some((o) => o.type !== 'Literal');
            if (hasMarkupLiteral && hasDynamic) context.report({ node, messageId: 'cat' });
          },
        };
      },
    },
  },
};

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
    plugins: { 'no-unsanitized': noUnsanitized, portal: portalPlugin },
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'script',
      globals: { ...globals.browser, ...portalGlobals },
    },
    linterOptions: { reportUnusedDisableDirectives: 'error' },
    rules: {
      'no-unsanitized/method': ['error', { escape }],
      'no-unsanitized/property': ['error', { escape }],
      'portal/html-template-tagged': 'error',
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
