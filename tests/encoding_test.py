"""Every text file read or write names encoding="utf-8" (Windows defaults to cp1252 and crashes on OCR text)."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_CALLS = {"read_text", "write_text", "open"}


def _binary_mode(call: ast.Call) -> bool:
    modes = [a for a in call.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
    modes += [
        k.value for k in call.keywords if k.arg == "mode" and isinstance(k.value, ast.Constant)
    ]
    return any("b" in m.value for m in modes)


def _offenders() -> list[str]:
    found = []
    for folder in ("src", "analysis", "tests", "scripts"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                f = node.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
                if name not in TEXT_CALLS or _binary_mode(node):
                    continue
                if (
                    isinstance(f, ast.Attribute)
                    and isinstance(f.value, ast.Name)
                    and f.value.id
                    in {
                        "Image",
                        "pdfium",
                    }
                ):
                    continue
                if not any(k.arg == "encoding" for k in node.keywords):
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    return found


def test_text_io_names_utf8():
    assert _offenders() == []
