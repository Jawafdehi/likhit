"""Every string in the source must encode as UTF-8: a lone surrogate in a docstring made
Python 3.13.18 refuse to import the extractors."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def test_no_source_string_holds_a_lone_surrogate():
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not any("\ud800" <= c <= "\udfff" for c in node.value), (
                    f"{path}:{node.lineno}"
                )
