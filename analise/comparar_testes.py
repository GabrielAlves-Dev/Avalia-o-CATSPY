"""Compara os resultados do Pytest de uma equipe antes e depois da refatoração.

Uso: python scripts/comparar_testes.py "equipes/E05 - graphify"

Lista, agrupados por módulo de teste, os testes que passaram a falhar e os que deixaram de
ser executados, para verificar se as mudanças estão nos arquivos alterados pela equipe.
"""
import os
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def ler_junit(caminho):
    """Situação de cada teste: aprovado, falha, erro ou ignorado."""
    situacao = {}
    for caso in ET.parse(caminho).getroot().iter("testcase"):
        filhos = {filho.tag for filho in caso}
        estado = ("falha" if "failure" in filhos else "erro" if "error" in filhos
                  else "ignorado" if "skipped" in filhos else "aprovado")
        situacao[(caso.get("classname", ""), caso.get("name", ""))] = estado
    return situacao


def modulo(teste):
    """Módulo de teste a partir do classname (ex.: tests.test_api.TestX -> tests.test_api)."""
    partes = teste[0].split(".")
    for i, parte in enumerate(partes):
        if parte.startswith("test"):
            if parte.startswith("test_") or parte.endswith("_test") or i == len(partes) - 1:
                return ".".join(partes[:i + 1])
    return teste[0]


def relatar(titulo, testes):
    print(f"\n{titulo}: {len(testes)}")
    for nome, quantidade in Counter(map(modulo, testes)).most_common(15):
        print(f"  {quantidade:>5}  {nome}")
    if 0 < len(testes) <= 20:
        for classe, nome in sorted(testes):
            print(f"         {classe}::{nome}")


def sem_parametros(teste):
    """Teste sem os parâmetros (test_x[a-1] -> test_x), para reconhecer parametrizações."""
    return teste[0], teste[1].split("[")[0]


def main(pasta):
    base = os.path.join(pasta, "metricas")
    antes = ler_junit(os.path.join(base, "metrics-before-pytest", "pytest_antes.xml"))
    depois = ler_junit(os.path.join(base, "metrics-after-pytest", "pytest_depois.xml"))
    print("Antes: ", dict(Counter(antes.values())))
    print("Depois:", dict(Counter(depois.values())))
    problema = {"falha", "erro"}
    relatar("Passaram a falhar (aprovados antes)",
            [t for t, e in depois.items() if e in problema and antes.get(t) == "aprovado"])
    ja_falhavam = {sem_parametros(t) for t, e in antes.items() if e in problema}
    novos = [t for t, e in depois.items() if e in problema and t not in antes]
    relatar("Falham e não existiam antes, derivados de testes que já falhavam (parametrização)",
            [t for t in novos if sem_parametros(t) in ja_falhavam])
    relatar("Falham e não existiam antes, sem correspondência (testes novos ou renomeados)",
            [t for t in novos if sem_parametros(t) not in ja_falhavam])
    relatar("Deixaram de existir (removidos ou renomeados)", [t for t in antes if t not in depois])
    relatar("Passaram a ser ignorados", [t for t, e in depois.items() if e == "ignorado" and antes.get(t) == "aprovado"])


if __name__ == "__main__":
    main(sys.argv[1])
