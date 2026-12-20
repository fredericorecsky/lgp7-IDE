"""A side-by-side diff of two texts, with unchanged stretches folded."""

import difflib

CONTEXT_LINES = 3


def side_by_side(old: str, new: str) -> list[dict]:
    """Rows of {kind, left_no, left, right_no, right}; kind is same, replace, delete, insert or fold (with count)."""
    left, right = old.splitlines(), new.splitlines()
    opcodes = difflib.SequenceMatcher(None, left, right, autojunk=False).get_opcodes()
    rows = []
    for position, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if tag == 'equal':
            rows.extend(_equal_rows(left, right, i1, i2, j1, first=position == 0, last=position == len(opcodes) - 1))
        else:
            rows.extend(_changed_rows(tag, left, i1, i2, right, j1, j2))
    return rows


def _row(kind: str, left: list[str], i: int | None, right: list[str], j: int | None) -> dict:
    return {
        'kind': kind,
        'left_no': None if i is None else i + 1,
        'left': None if i is None else left[i],
        'right_no': None if j is None else j + 1,
        'right': None if j is None else right[j],
    }


def _equal_rows(left: list[str], right: list[str], i1: int, i2: int, j1: int, *, first: bool, last: bool) -> list[dict]:
    """An unchanged stretch: kept whole when short, else only the context next to changes, the rest folded."""
    keep_head = 0 if first else CONTEXT_LINES
    keep_tail = 0 if last else CONTEXT_LINES
    length = i2 - i1
    if length <= keep_head + keep_tail + 1:
        return [_row('same', left, i1 + k, right, j1 + k) for k in range(length)]
    rows = [_row('same', left, i1 + k, right, j1 + k) for k in range(keep_head)]
    rows.append({'kind': 'fold', 'count': length - keep_head - keep_tail})
    rows += [_row('same', left, i2 - keep_tail + k, right, j1 + length - keep_tail + k) for k in range(keep_tail)]
    return rows


def _changed_rows(tag: str, left: list[str], i1: int, i2: int, right: list[str], j1: int, j2: int) -> list[dict]:
    """A changed stretch, its old and new lines paired up side by side."""
    return [
        _row(tag, left, i1 + k if i1 + k < i2 else None, right, j1 + k if j1 + k < j2 else None)
        for k in range(max(i2 - i1, j2 - j1))
    ]
