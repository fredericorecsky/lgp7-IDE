// Git's two-letter status codes as the one-letter marks the tree shows, and whether a change is fully staged.

export function markFor(code) {
  if (code === '??') return 'U';
  if (code.includes('D')) return 'D';
  if (code.includes('A')) return 'A';
  return 'M';
}

// Staged with nothing left in the working copy: the index column says what changed, the working-copy column is blank.
export const isStaged = (code) => code[0] !== ' ' && code[0] !== '?' && code[1] === ' ';

// path -> { mark, staged } for changed files, and a '•' for every folder that holds one (staged when all of them are).
export function marksByPath(changes) {
  const marks = new Map();
  for (const { code, path } of changes) {
    const staged = isStaged(code);
    marks.set(path, { mark: markFor(code), staged });
    const parts = path.split('/');
    for (let depth = 1; depth < parts.length; depth += 1) {
      const folder = parts.slice(0, depth).join('/');
      const known = marks.get(folder);
      marks.set(folder, { mark: '•', staged: known ? known.staged && staged : staged });
    }
  }
  return marks;
}

// The changed files as nested folders: { folders: Map(name -> node), files: [{ name, path, mark, staged }] }.
export function changeTree(changes) {
  const root = { folders: new Map(), files: [] };
  for (const { code, path } of changes) {
    const parts = path.split('/');
    let node = root;
    for (const name of parts.slice(0, -1)) {
      if (!node.folders.has(name)) node.folders.set(name, { folders: new Map(), files: [] });
      node = node.folders.get(name);
    }
    node.files.push({ name: parts[parts.length - 1], path, mark: markFor(code), staged: isStaged(code) });
  }
  return root;
}
