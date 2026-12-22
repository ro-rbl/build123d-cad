"""Change the constants at the top of a model's source, leaving everything else as written."""
import ast

_PLAIN = (ast.Constant, ast.Name, ast.UnaryOp, ast.BinOp, ast.operator, ast.unaryop, ast.Tuple, ast.List, ast.Dict,
          ast.expr_context)


def _constants(src):
    """Name -> value nodes of every top-level assignment made of plain numbers, texts and arithmetic."""
    found = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        pairs = [(target, value)]
        if isinstance(target, ast.Tuple) and isinstance(value, ast.Tuple) and len(target.elts) == len(value.elts):
            pairs = list(zip(target.elts, value.elts))  # L, W, T = 60, 40, 5
        for t, v in pairs:
            if isinstance(t, ast.Name):
                found.setdefault(t.id, []).append(v if all(isinstance(n, _PLAIN) for n in ast.walk(v)) else None)
    return {k: v for k, v in found.items() if None not in v}


def set_constants(src, params):
    """(new source, ["WALL 2.0 -> 1.2", ...]). Raises ValueError for a name that is not a constant there."""
    known, edits, said = _constants(src), [], []
    lines = src.encode().splitlines(keepends=True)  # ast counts columns in bytes
    start = [0]
    for line in lines:
        start.append(start[-1] + len(line))
    for name, value in params.items():
        if name not in known:
            raise ValueError(f"no constant {name} at the top of this model; there are {', '.join(sorted(known)) or 'none'}")
        if len(known[name]) > 1:
            raise ValueError(f"{name} is assigned {len(known[name])} times; change the source instead")
        node, new = known[name][0], repr(value)
        said.append(f"{name} {ast.get_source_segment(src, node)} -> {new}")
        edits.append((start[node.lineno - 1] + node.col_offset, start[node.end_lineno - 1] + node.end_col_offset, new.encode()))
    data = src.encode()
    for a, b, new in sorted(edits, reverse=True):
        data = data[:a] + new + data[b:]
    return data.decode(), said
