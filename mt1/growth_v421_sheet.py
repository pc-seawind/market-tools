"""开发复核：仅解释本工作簿使用的 Excel 公式子集，不执行外部表达式。"""

import ast
import operator
import re
from functools import lru_cache


class NotAvailable(Exception):
    pass


def evaluator(cells):
    ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Pow: operator.pow,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
    }

    @lru_cache(None)
    def get(addr):
        val = cells[addr]
        if not isinstance(val, str) or not val.startswith("="):
            return val

        def expand(m):
            col, a, b = m.groups()
            return ",".join(col + str(i) for i in range(int(a), int(b) + 1))

        expr = re.sub(
            r"([A-Z]+)([0-9]+):\1([0-9]+)", expand, val[1:].replace("^", "**")
        )
        return visit(ast.parse(expr, mode="eval").body)

    def visit(n):
        if isinstance(n, ast.Name):
            return get(n.id)
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -visit(n.operand)
        if isinstance(n, ast.BinOp):
            return ops[type(n.op)](visit(n.left), visit(n.right))
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            return ops[type(n.ops[0])](visit(n.left), visit(n.comparators[0]))
        if isinstance(n, ast.Call):
            fn = n.func.id
            if fn == "IF":
                return visit(n.args[1] if visit(n.args[0]) else n.args[2])
            if fn == "NA":
                raise NotAvailable
            if fn == "ISBLANK":
                return visit(n.args[0]) is None
            return {"SUM": sum, "MAX": max, "MIN": min, "OR": any}[fn](
                [visit(a) for a in n.args]
            )
        raise ValueError(ast.dump(n))

    return get


def calculate(x, flow=None, perpetuity=None):
    out = {}
    for label, patch in x["scenarios"].items():
        cells = {**x["cells"], **patch}
        get = evaluator(cells)
        values = {}
        for key, v in cells.items():
            if isinstance(v, str) and v.startswith("="):
                try:
                    values[key] = get(key)
                except NotAvailable:
                    values[key] = "#N/A"
        out[label] = values
    return dict(code=x["code"], values=out)
