"""Enveloppe dans _t(...) les textes du catalogue anglais qui ne le sont pas encore."""
import ast
import json
import re
import sys

from i18n_extraire import PKG, files

CAT = json.load(open(PKG + "/i18n_en.json", encoding="utf-8"))
# identifiants comparés dans le code : à traduire à l'affichage, pas à la source
RESERVE = {"Optique", "Radar", "MNT"}


def wrap(path):
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    done, doc = set(), set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "_t":
            done.update(id(a) for a in n.args)
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            doc.add(id(n.body[0].value))
    todo = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and n.value in CAT and n.value not in RESERVE and id(n) not in done | doc
            and re.search(r"[A-ZÀ-ÿ «{]", n.value)]
    if not todo:
        return 0
    lines = [ln.encode("utf-8") for ln in src.splitlines(keepends=True)]
    pts = []
    for n in todo:
        pts += [(n.lineno - 1, n.col_offset, 1, b"_t("), (n.end_lineno - 1, n.end_col_offset, 0, b")")]
    for ln, col, _, ins in sorted(pts, reverse=True):
        lines[ln] = lines[ln][:col] + ins + lines[ln][col:]
    out = b"".join(lines).decode("utf-8")
    if "import _t" not in out:
        depth = path.count("/") - 1
        stmt = "from {}i18n import _t\n".format("." * (depth + 1))
        body = ast.parse(out).body
        imports = [n for n in body if isinstance(n, (ast.Import, ast.ImportFrom))]
        rel = [n for n in imports if isinstance(n, ast.ImportFrom) and n.level]
        ref = rel[0].lineno - 1 if rel else (imports[-1].end_lineno if imports else body[0].end_lineno)
        ls = out.splitlines(keepends=True)
        ls.insert(ref, stmt if rel else "\n" + stmt)
        out = "".join(ls)
    ast.parse(out)
    open(path, "w", encoding="utf-8", newline="").write(out)
    return len(todo)


if __name__ == "__main__":
    print(sum(wrap(f) for f in files()), "textes enveloppés")
