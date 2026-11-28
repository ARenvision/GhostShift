"""Static lint: no inline unit-conversion literals, no floats in the engine.

Requirement 26.7, Property 28 (static half), DDR-8. Runs once per suite; it is
a single non-parameterized test and is never called from a property test.

Rules
- Python under backend/ghostshift (except engine/units.py): fail on the
  constants 3600, 36000, 28800, 288000, 240000, and on BinOp / AugAssign with
  *, /, // where an operand is the integer constant 60, 600, or 10.
  Other uses of 10 or 60 (range(10), comparisons, slices) are not flagged.
- Frontend (frontend/src except units.ts): regex scan for the same numbers and
  for 60 / 600 / 10 directly next to *, /.
- Float scan: no float literals or float( calls in backend/ghostshift/engine
  except units.py. A line may opt out as a display formatting helper with the
  marker comment "# float-ok: display".
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND_PKG = ROOT / "backend" / "ghostshift"
ENGINE_DIR = BACKEND_PKG / "engine"
UNITS_PY = ENGINE_DIR / "units.py"
FRONTEND_SRC = ROOT / "frontend" / "src"

FORBIDDEN_CONSTANTS = {3600, 36000, 28800, 288000, 240000}
CONVERSION_FACTORS = {60, 600, 10}
CONVERSION_OPS = (ast.Mult, ast.Div, ast.FloorDiv)
FLOAT_OK_MARKER = "# float-ok: display"

FRONTEND_EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs"}
_NUM_BOUND = r"(?<![\w.])"
_NUM_END = r"(?![\w.])"
FE_FORBIDDEN = re.compile(
    _NUM_BOUND + r"(3_?600|36_?000|28_?800|288_?000|240_?000)" + _NUM_END
)
FE_FACTOR = re.compile(
    r"(?:[*/]\s*" + _NUM_BOUND + r"(?:60|600|10)" + _NUM_END + r")"
    r"|(?:" + _NUM_BOUND + r"(?:60|600|10)" + _NUM_END + r"\s*[*/](?![*/]))"
)


def _rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _is_int_const(node: ast.AST, values: set[int]) -> bool:
    return (
        isinstance(node, ast.Constant)
        and type(node.value) is int
        and node.value in values
    )


def _python_files() -> list[Path]:
    return sorted(
        p for p in BACKEND_PKG.rglob("*.py")
        if "__pycache__" not in p.parts and p != UNITS_PY
    )


def _scan_python(path: Path) -> list[str]:
    found: list[str] = []
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and type(node.value) in (int, float)
            and node.value in FORBIDDEN_CONSTANTS
        ):
            found.append(f"{_rel(path)}:{node.lineno}: forbidden literal {node.value}")
        elif isinstance(node, ast.BinOp) and isinstance(node.op, CONVERSION_OPS):
            if _is_int_const(node.left, CONVERSION_FACTORS) or _is_int_const(
                node.right, CONVERSION_FACTORS
            ):
                found.append(
                    f"{_rel(path)}:{node.lineno}: inline conversion factor in "
                    f"{type(node.op).__name__} expression"
                )
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, CONVERSION_OPS):
            if _is_int_const(node.value, CONVERSION_FACTORS):
                found.append(
                    f"{_rel(path)}:{node.lineno}: inline conversion factor in "
                    f"augmented {type(node.op).__name__}"
                )
    return found


def _strip_line_comment(line: str) -> str:
    idx = line.find("//")
    return line if idx < 0 else line[:idx]


def _scan_frontend() -> list[str]:
    found: list[str] = []
    if not FRONTEND_SRC.is_dir():
        return found
    for path in sorted(FRONTEND_SRC.rglob("*")):
        if (
            not path.is_file()
            or path.suffix not in FRONTEND_EXTS
            or path.name == "units.ts"
            or "node_modules" in path.parts
        ):
            continue
        in_block = False
        for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw
            if in_block:
                end = line.find("*/")
                if end < 0:
                    continue
                line = line[end + 2:]
                in_block = False
            while "/*" in line:
                start = line.find("/*")
                end = line.find("*/", start + 2)
                if end < 0:
                    line = line[:start]
                    in_block = True
                    break
                line = line[:start] + " " + line[end + 2:]
            line = _strip_line_comment(line)
            if FE_FORBIDDEN.search(line):
                found.append(f"{_rel(path)}:{lineno}: forbidden literal")
            elif FE_FACTOR.search(line):
                found.append(f"{_rel(path)}:{lineno}: inline conversion factor")
    return found


def _scan_engine_floats() -> list[str]:
    found: list[str] = []
    if not ENGINE_DIR.is_dir():
        return found
    for path in sorted(ENGINE_DIR.rglob("*.py")):
        if "__pycache__" in path.parts or path == UNITS_PY:
            continue
        source = path.read_text(encoding="utf-8")
        lines = source.splitlines()
        for node in ast.walk(ast.parse(source, filename=str(path))):
            is_float_lit = isinstance(node, ast.Constant) and type(node.value) is float
            is_float_call = (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "float"
            )
            if not (is_float_lit or is_float_call):
                continue
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            if any(FLOAT_OK_MARKER in lines[i - 1] for i in range(node.lineno, end + 1)):
                continue
            what = "float literal" if is_float_lit else "float() call"
            found.append(f"{_rel(path)}:{node.lineno}: {what}")
    return found


def test_no_inline_conversion_literals_and_no_engine_floats() -> None:
    offenders: list[str] = []
    for path in _python_files():
        offenders.extend(_scan_python(path))
    offenders.extend(_scan_frontend())
    offenders.extend(_scan_engine_floats())
    assert not offenders, "Unit lint violations:\n" + "\n".join(offenders)
