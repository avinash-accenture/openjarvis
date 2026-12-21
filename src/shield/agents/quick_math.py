# ruff: noqa: E501
"""Answer simple arithmetic instantly, without the model.

"What is 17 times 23?", "15% of 80", "square root of 144", "(3+4)*2".
Only numbers and arithmetic are understood: the expression is parsed with
Python's ``ast`` and evaluated node by node, never with ``eval``.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from typing import Optional

_WORDS = [
    (r"\bmultiplied by\b|\btimes\b|\bx\b|×", "*"),
    (r"\bdivided by\b|\bover\b|÷", "/"),
    (r"\bplus\b|\badd\b|\band\b", "+"),
    (r"\bminus\b|\bless\b|\bsubtract\b", "-"),
    (r"\bto the power of\b|\braised to\b|\^", "**"),
    (r"\bsquared\b", "**2"),
    (r"\bcubed\b", "**3"),
    (r"\bmod(?:ulo)?\b", "%"),
]
_LEAD = re.compile(
    r"^(?:hey\s+\w+[,\s]+)?(?:please\s+)?(?:what(?:'s| is)|whats|calculate|compute|"
    r"how much is|work out|solve|tell me)?\s*",
    re.IGNORECASE,
)
_PERCENT_OF = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*(?:tip\s+)?(?:of|on|for)\s*\$?(\d+(?:\.\d+)?)", re.I)
_SQRT = re.compile(r"(?:the\s+)?square root of\s*(\d+(?:\.\d+)?)", re.I)
_ALLOWED = re.compile(r"^[\d\s.+\-*/%()]+$")

_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _evaluate(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _evaluate(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise ValueError("too large")
        return _OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_evaluate(node.operand))
    raise ValueError("not arithmetic")


def _format(value: float) -> str:
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    if isinstance(value, float):
        return f"{value:,.6f}".rstrip("0").rstrip(".")
    return f"{value:,}"


def solve(question: str) -> Optional[str]:
    """The answer text, or None if this isn't plain arithmetic."""
    text = question.strip().rstrip("?.! ")
    text = _LEAD.sub("", text, count=1).strip()
    if not text or not re.search(r"\d", text):
        return None
    text = _PERCENT_OF.sub(lambda m: f"({m.group(1)}*{m.group(2)}/100)", text)
    text = _SQRT.sub(lambda m: f"({m.group(1)}**0.5)", text)
    for pattern, symbol in _WORDS:
        text = re.sub(pattern, f" {symbol} ", text, flags=re.IGNORECASE)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)  # 1,200 -> 1200
    text = text.replace("% ", " % ")
    if not _ALLOWED.match(text) or not re.search(r"[+\-*/%]", text):
        return None
    try:
        value = _evaluate(ast.parse(text, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    return _format(value)
