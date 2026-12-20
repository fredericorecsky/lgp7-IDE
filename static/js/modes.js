// The CodeMirror mode for a language. The server names a file's language (editor/languages.py); this only says how
// to colour it. Terraform/HCL and PEM have no CodeMirror 5 mode, so they are defined here.

const MODES = {
  python: 'python',
  terraform: 'hcl',
  json: { name: 'javascript', json: true },
  javascript: 'javascript',
  typescript: { name: 'javascript', typescript: true },
  xml: 'xml',
  html: 'htmlmixed',
  jinja2: 'jinja2',
  yaml: 'yaml',
  markdown: 'markdown',
  shell: 'shell',
  css: 'css',
  scss: 'text/x-scss',
  sql: 'text/x-pgsql',
  toml: 'toml',
  perl: 'perl',
  c: 'text/x-csrc',
  cpp: 'text/x-c++src',
  objectivec: 'text/x-objectivec',
  java: 'text/x-java',
  kotlin: 'text/x-kotlin',
  scala: 'text/x-scala',
  csharp: 'text/x-csharp',
  go: 'go',
  rust: 'rust',
  ruby: 'ruby',
  lua: 'lua',
  php: 'application/x-httpd-php',
  properties: 'properties',
  diff: 'diff',
  groovy: 'groovy',
  protobuf: 'protobuf',
  powershell: 'powershell',
  cmake: 'cmake',
  swift: 'swift',
  r: 'r',
  haskell: 'haskell',
  erlang: 'erlang',
  clojure: 'clojure',
  dockerfile: 'dockerfile',
  nginx: 'nginx',
  pem: 'pem',
};

export const modeFor = (language) => MODES[language] ?? null;

export const isMarkdown = (path) => path.toLowerCase().endsWith('.md');

window.CodeMirror.defineSimpleMode('hcl', {
  start: [
    { regex: /#.*|\/\/.*/, token: 'comment' },
    { regex: /\/\*/, token: 'comment', next: 'comment' },
    { regex: /<<-?\s*([A-Z_]+)/, token: 'string', next: 'heredoc' },
    { regex: /"(?:[^\\"]|\\.)*?"/, token: 'string' },
    { regex: /\b(?:resource|data|variable|output|locals|module|provider|terraform|moved|import|check|for_each|count|depends_on|lifecycle|dynamic|content|for|in|if)\b/, token: 'keyword' },
    { regex: /\b(?:true|false|null)\b/, token: 'atom' },
    { regex: /-?\d+(?:\.\d+)?/, token: 'number' },
    { regex: /[a-zA-Z_][\w-]*(?=\s*=)/, token: 'attribute' },
    { regex: /[a-zA-Z_][\w-]*(?=\()/, token: 'builtin' },
    { regex: /[{}[\]()]/, token: 'bracket' },
  ],
  comment: [
    { regex: /.*?\*\//, token: 'comment', next: 'start' },
    { regex: /.*/, token: 'comment' },
  ],
  heredoc: [
    { regex: /^\s*[A-Z_]+\s*$/, token: 'string', next: 'start' },
    { regex: /.*/, token: 'string' },
  ],
  meta: { lineComment: '#' },
});

// PEM (certificates, requests, keys): the BEGIN/END lines, the headers inside a block, the base64 body. Outside a
// block, `openssl x509 -text` style lines: "Name:" as an attribute.
window.CodeMirror.defineSimpleMode('pem', {
  start: [
    { regex: /-----BEGIN [A-Z0-9 ]+-----/, token: 'keyword', next: 'block', sol: true },
    { regex: /\s*[A-Za-z][\w .-]*:/, token: 'attribute', sol: true },
  ],
  block: [
    { regex: /-----END [A-Z0-9 ]+-----/, token: 'keyword', next: 'start', sol: true },
    { regex: /[A-Za-z][\w-]*:/, token: 'attribute', sol: true },
    { regex: /[A-Za-z0-9+/=]+/, token: 'string' },
  ],
});
