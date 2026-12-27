"""Liste les textes français visibles du code (constantes Python, hors docstrings)."""
import ast
import glob
import json
import re
import sys

PKG = "GeoPhysiqueEnvironnement"
MOT = re.compile(r"[A-Za-zÀ-ÿ]{2,}")
TECH = re.compile(r"^(https?://|/vsi|EPSG|[A-Z0-9_]+$|[a-z0-9_.*/<>:;%+=,{}()\[\]-]+$|#)")
QSS = re.compile(r"(QPushButton|color:|font-size|padding|background)")


def candidate(s):
    if not MOT.search(s) or TECH.match(s) or QSS.search(s):
        return False
    return bool(re.search(r"[À-ÿ«»]", s) or " " in s.strip() or re.match(r"[A-Z][a-z]{2,}", s))


def constants(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    doc = {id(n.body[0].value) for n in ast.walk(tree)
           if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef)) and n.body
           and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in doc and candidate(n.value)]


def files():
    return [f.replace("\\", "/") for f in sorted(glob.glob(PKG + "/**/*.py", recursive=True))
            if "tests" not in f and not f.endswith("i18n.py")]


if __name__ == "__main__":
    seen = {}
    for f in files():
        for n in sorted(constants(f), key=lambda n: (n.lineno, n.col_offset)):
            seen.setdefault(n.value, f)
    json.dump(list(seen), open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print(len(seen), sum(map(len, seen)))
