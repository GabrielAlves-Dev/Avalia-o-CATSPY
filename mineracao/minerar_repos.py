import argparse
import base64
import csv
import json
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
from langdetect import DetectorFactory, LangDetectException, detect

DetectorFactory.seed = 0  # torna a detecção de idioma determinística
API = "https://api.github.com"
CRITERIA = ("min_stars", "min_forks", "months", "min_python_pct", "max_native_pct",
            "min_test_files", "max_test_files", "min_test_ratio",
            "framework", "sample_size")

# Extensões de código nativo/compilado. Projetos com muito código nesses formatos
# não são "projetos Python" de fato e costumam exigir compiladores para instalar.
NATIVE_EXT = (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".pyx", ".pxd", ".pxi",
              ".rs", ".go", ".cu", ".f", ".f90")
TEST_DIRS = {"test", "tests", "testing"}

# Heurísticas de estilo de teste (aplicadas a uma amostra dos arquivos de teste)
UNITTEST_RE = re.compile(r"^\s*class\s+\w+\s*\([^)]*TestCase[^)]*\)\s*:", re.M)
PYTEST_FUNC_RE = re.compile(r"^(async\s+)?def\s+test_\w*\s*\(", re.M)  # funções no nível do módulo
PYTEST_CLASS_RE = re.compile(r"^class\s+Test\w*\s*(\(\s*(object)?\s*\))?\s*:", re.M)  # classe sem TestCase


def api_get(session, path, **params):
    """GET na API do GitHub, aguardando automaticamente em caso de rate limit."""
    while True:
        r = session.get(f"{API}{path}", params=params, timeout=30)
        if r.status_code in (403, 429):
            if "Retry-After" in r.headers:
                wait = int(r.headers["Retry-After"])
            elif r.headers.get("X-RateLimit-Remaining") == "0":
                wait = int(r.headers["X-RateLimit-Reset"]) - time.time() + 2
            else:
                return None
            print(f"  [rate limit] aguardando {wait:.0f}s", file=sys.stderr)
            time.sleep(max(wait, 1))
            continue
        return r.json() if r.status_code == 200 else None


def search(session, args):
    """Busca segmentada em faixas de estrelas (a API limita 1000 resultados por consulta)."""
    since = (datetime.now(timezone.utc) - timedelta(days=30 * args.months)).date()
    bounds = [args.min_stars * 2 ** i for i in range(args.num_ranges)]
    repos = {}
    for i, low in enumerate(bounds):
        stars = f">={low}" if i == len(bounds) - 1 else f"{low}..{bounds[i + 1] - 1}"
        q = (f"language:Python stars:{stars} forks:>={args.min_forks} "
             f"pushed:>={since} archived:false fork:false")
        for page in range(1, min(args.max_per_range // 100, 10) + 1):
            data = api_get(session, "/search/repositories", q=q, sort="stars",
                           order="desc", per_page=100, page=page)
            items = (data or {}).get("items", [])
            repos.update({r["full_name"]: r for r in items})
            if len(items) < 100:
                break
            time.sleep(2)
        print(f"Faixa {stars} estrelas: {len(repos)} candidatos acumulados")
    return list(repos.values())


def is_test_file(path):
    name = path.rsplit("/", 1)[-1].lower()
    return name.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def is_test_path(path):
    """Arquivo de teste ou qualquer arquivo dentro de uma pasta de testes."""
    parts = path.lower().split("/")
    return is_test_file(path) or parts[-1] == "conftest.py" or any(p in TEST_DIRS for p in parts[:-1])


def detect_lang(text):
    try:
        return "pt" if detect(text) == "pt" else "outro"
    except LangDetectException:
        return "?"


def fetch_blob(session, name, sha):
    data = api_get(session, f"/repos/{name}/git/blobs/{sha}")
    if not data or data.get("encoding") != "base64":
        return ""
    return base64.b64decode(data["content"]).decode("utf-8", "ignore")


def detect_framework(session, name, sha_by_path, tests, sample_size):
    """Classifica o estilo dos testes a partir de uma amostra reprodutível de arquivos.

    'pytest'     -> nenhum arquivo amostrado usa classes unittest.TestCase
    'unittest'   -> nenhum arquivo amostrado usa funções/classes no estilo pytest
    'misto'      -> os dois estilos aparecem na amostra
    'indefinido' -> nenhum dos dois estilos foi reconhecido
    """
    sample = sorted(tests)
    random.Random(name).shuffle(sample)  # semente = nome do repo, para reprodutibilidade
    sample = sample[:sample_size]

    n_unittest = n_pytest = 0
    for path in sample:
        text = fetch_blob(session, name, sha_by_path[path])
        if UNITTEST_RE.search(text):
            n_unittest += 1
        if PYTEST_FUNC_RE.search(text) or PYTEST_CLASS_RE.search(text):
            n_pytest += 1

    if n_pytest and not n_unittest:
        framework = "pytest"
    elif n_unittest and not n_pytest:
        framework = "unittest"
    elif n_pytest or n_unittest:
        framework = "misto"
    else:
        framework = "indefinido"
    return framework, n_pytest, n_unittest, len(sample)


def evaluate(session, repo, args):
    """Retorna (linha, None) se o repositório for aprovado, ou (None, motivo) se reprovado."""
    name = repo["full_name"]
    langs = api_get(session, f"/repos/{name}/languages") or {}
    py_pct = 100 * langs.get("Python", 0) / (sum(langs.values()) or 1)
    if py_pct < args.min_python_pct:
        return None, f"Python = {py_pct:.1f}%"

    branch = api_get(session, f"/repos/{name}/branches/{repo['default_branch']}")
    if not branch:
        return None, "branch default inacessível"
    sha = branch["commit"]["sha"]
    tree_data = api_get(session, f"/repos/{name}/git/trees/{sha}", recursive=1) or {}
    if tree_data.get("truncated"):
        return None, "repositório grande demais (árvore de arquivos truncada pela API)"

    blobs = [e for e in tree_data.get("tree", []) if e["type"] == "blob"]
    paths = [e["path"] for e in blobs]
    sha_by_path = {e["path"]: e["sha"] for e in blobs}
    filenames = {p.rsplit("/", 1)[-1].lower() for p in paths}
    py_files = [p for p in paths if p.endswith(".py")]
    tests = [p for p in py_files if is_test_file(p)]
    ratio = len(tests) / len(py_files) if py_files else 0.0
    has_coverage = bool({".coveragerc", "codecov.yml", "codecov.yaml"} & filenames)

    # Composição do código-fonte SEM os testes. Evita aprovar projetos cujo núcleo
    # é C/C++/Rust etc. e que só parecem "Python" porque a suíte de testes é em Python.
    src = [e for e in blobs if not is_test_path(e["path"])]
    py_bytes = sum(e.get("size", 0) for e in src if e["path"].endswith(".py"))
    native_bytes = sum(e.get("size", 0) for e in src if e["path"].lower().endswith(NATIVE_EXT))
    native_pct = 100 * native_bytes / ((py_bytes + native_bytes) or 1)
    if py_bytes == 0:
        return None, "sem código Python fora dos testes"
    if native_pct > args.max_native_pct:
        return None, f"código nativo (C/C++/Cython/Rust...) = {native_pct:.1f}% do código-fonte"

    # Filtros baratos (sem requisições extras)
    if len(tests) < args.min_test_files:
        return None, f"apenas {len(tests)} arquivos de teste"
    if args.max_test_files and len(tests) > args.max_test_files:
        return None, f"{len(tests)} arquivos de teste (acima do máximo)"
    if ratio < args.min_test_ratio:
        return None, f"proporção de testes = {ratio:.2f}"
    if not any(p.startswith(".github/workflows/") for p in paths):
        return None, "sem CI"

    # Estilo dos testes (custa sample_size requisições por repositório).
    # O TEMPY analisa Unittest e PyTest; 'indefinido' é sempre reprovado porque
    # indica testes que a heurística (e provavelmente o TEMPY) não reconhece.
    framework, n_pytest, n_unittest, n_sample = detect_framework(
        session, name, sha_by_path, tests, args.sample_size)
    if framework == "indefinido":
        return None, f"estilo de teste não reconhecido em {n_sample} arquivos amostrados"
    if args.framework != "any" and framework != args.framework:
        return None, f"framework = {framework} (pytest {n_pytest}, unittest {n_unittest} de {n_sample})"

    description = repo.get("description") or ""
    lang = detect_lang(description)
    if lang != "pt":
        readme = api_get(session, f"/repos/{name}/readme")
        text = base64.b64decode(readme["content"]).decode("utf-8", "ignore")[:3000] if readme else ""
        lang = detect_lang(f"{description}\n{text}")

    return {
        "full_name": name, "url": repo["html_url"], "stars": repo["stargazers_count"],
        "forks": repo["forks_count"], "python_pct": round(py_pct, 1),
        "native_pct": round(native_pct, 1),
        "license": (repo.get("license") or {}).get("spdx_id", "N/A"),
        "last_push": repo["pushed_at"], "commit_sha": sha, "test_files": len(tests),
        "test_ratio": round(ratio, 3), "has_coverage": has_coverage,
        "framework": framework, "sample_pytest": n_pytest, "sample_unittest": n_unittest,
        "sample_size": n_sample,
        "test_score": round(10 * ratio + 2 * has_coverage, 2), "language": lang,
    }, None


def load_cache(path, criteria):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("criterios") == criteria:
            return data["repos"]
        print("[cache] critérios diferentes da execução anterior; reavaliando tudo.", file=sys.stderr)
    return {}


def save_cache(path, criteria, repos):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"criterios": criteria, "repos": repos}, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)  # escrita atômica


def write_csv(path, rows):
    if not rows:
        return
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def main():
    p = argparse.ArgumentParser(description="Minera repositórios Python candidatos no GitHub.")
    p.add_argument("--min-stars", type=int, default=1000)
    p.add_argument("--min-forks", type=int, default=100)
    p.add_argument("--months", type=int, default=3, help="janela máxima desde o último push")
    p.add_argument("--min-python-pct", type=float, default=70.0,
                   help="mínimo de Python no repositório, segundo o GitHub")
    p.add_argument("--max-native-pct", type=float, default=5.0,
                   help="máximo de código nativo (C/C++/Cython/Rust...) no código-fonte sem testes")
    p.add_argument("--min-test-files", type=int, default=20)
    p.add_argument("--max-test-files", type=int, default=0,
                   help="máximo de arquivos de teste (0 = sem limite)")
    p.add_argument("--min-test-ratio", type=float, default=0.15)
    p.add_argument("--framework", choices=("any", "pytest", "unittest"), default="any",
                   help="estilo de teste exigido (o TEMPY suporta os dois)")
    p.add_argument("--sample-size", type=int, default=5,
                   help="arquivos de teste lidos por repositório para detectar o estilo")
    p.add_argument("--num-ranges", type=int, default=5, help="faixas de estrelas na busca")
    p.add_argument("--max-per-range", type=int, default=200)
    p.add_argument("--top", type=int, default=30, help="número máximo de finalistas")
    p.add_argument("--min-selected", type=int, default=20, help="número mínimo de finalistas desejado")
    p.add_argument("--cache", default="visitados.json")
    p.add_argument("--output", default="candidatos.csv")
    p.add_argument("--selection", default="selecionados.csv")
    args = p.parse_args()

    if args.min_selected > args.top:
        p.error("--min-selected não pode ser maior que --top")

    session = requests.Session()
    session.headers.update({"Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2022-11-28"})
    if token := os.environ.get("GITHUB_TOKEN"):
        session.headers["Authorization"] = f"Bearer {token}"
    else:
        print("[aviso] GITHUB_TOKEN não definido; o rate limit será muito baixo.", file=sys.stderr)

    criteria = {k: getattr(args, k) for k in CRITERIA}
    cache = load_cache(args.cache, criteria)
    candidates = search(session, args)

    for i, repo in enumerate(candidates, 1):
        name = repo["full_name"]
        if name in cache:
            continue
        row, reason = evaluate(session, repo, args)
        cache[name] = row or {"rejected": reason}
        save_cache(args.cache, criteria, cache)
        print(f"[{i}/{len(candidates)}] {name}: " + ("APROVADO" if row else f"reprovado ({reason})"))

    approved = [r for r in cache.values() if "rejected" not in r]
    approved.sort(key=lambda r: (r["language"] != "pt", -r["test_score"], -r["stars"]))
    selected = approved[:args.top]
    write_csv(args.output, approved)
    write_csv(args.selection, selected)
    print(f"\n{len(approved)} aprovados -> {args.output}; {len(selected)} selecionados -> {args.selection}")

    if len(selected) < args.min_selected:
        print(f"[aviso] apenas {len(selected)} projetos selecionados (mínimo desejado: "
              f"{args.min_selected}). Considere relaxar critérios como --min-stars, "
              f"--months, --min-test-ratio ou aumentar --max-per-range.", file=sys.stderr)


if __name__ == "__main__":
    main()