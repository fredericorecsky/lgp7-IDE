// A word-level diff of two strings, for marking the changed words inside a changed diff line. Tokens are words
// and the whitespace runs between them, so rewrap and indent changes stay unmarked while a changed word is.

// wordDiff(a, b) -> [[op, text], ...] with op 'same', 'del' (only in a) or 'add' (only in b); the texts of the
// 'same'+'del' ops joined reproduce a, of 'same'+'add' reproduce b. LCS over the token arrays — diff lines are
// short, the quadratic table is fine.
export function wordDiff(a, b) {
  const ta = a.match(/\s+|\S+/g) || [];
  const tb = b.match(/\s+|\S+/g) || [];
  const n = ta.length;
  const m = tb.length;
  const dp = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      dp[i][j] = ta[i] === tb[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const ops = [];
  let i = 0;
  let j = 0;
  while (i < n && j < m) {
    if (ta[i] === tb[j]) {
      ops.push(['same', ta[i]]);
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      ops.push(['del', ta[i]]);
      i++;
    } else {
      ops.push(['add', tb[j]]);
      j++;
    }
  }
  while (i < n) ops.push(['del', ta[i++]]);
  while (j < m) ops.push(['add', tb[j++]]);
  return ops;
}

// The char ranges of a (from the 'del' ops) and of b (from the 'add' ops) that differ — for underlining the
// changed words on a diff line. wordRanges('a b c', 'a x c') -> [[[2, 3]], [[2, 3]]].
export function wordRanges(a, b) {
  const rangesA = [];
  const rangesB = [];
  let pa = 0;
  let pb = 0;
  for (const [op, text] of wordDiff(a, b)) {
    if (op === 'same') {
      pa += text.length;
      pb += text.length;
    } else if (op === 'del') {
      rangesA.push([pa, pa + text.length]);
      pa += text.length;
    } else {
      rangesB.push([pb, pb + text.length]);
      pb += text.length;
    }
  }
  return [rangesA, rangesB];
}
