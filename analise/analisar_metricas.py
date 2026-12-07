"""Análise das métricas coletadas pelas equipes antes e depois da refatoração (QP3).

Etapas:
  1. Leitura, para cada equipe, das medições geradas pelos scripts padronizados da atividade:
     Radon (métricas do código de teste), Pytest (resultados e cobertura) e TEMPY (test smells).
  2. Identificação dos arquivos de teste alterados: arquivos cujas métricas do Radon diferem
     entre antes e depois, ou que existem em apenas uma das medições.
  3. Cálculo, sobre os arquivos alterados, das métricas de tamanho, complexidade, Halstead e
     índice de manutenibilidade; e, sobre o projeto, dos resultados dos testes, da cobertura e
     das ocorrências de cada test smell.
  4. Síntese: variação por equipe, contagem de equipes que melhoraram ou pioraram e efetividade
     por test smell.
  5. Exportação: resumo agregado, tabelas LaTeX e relatório de qualidade dos dados.

Uso, a partir da pasta TCC-dados:  python scripts/analisar_metricas.py
"""

import json
import os
import re
import xml.etree.ElementTree as ET

import pandas as pd

# ----------------------------------------------------------------------------- caminhos
EQUIPES = "equipes"                    # uma pasta por equipe, iniciada pelo código (ex.: "E07 - holidays")
SUBPASTA_METRICAS = "metricas"         # dentro dela: metrics-before-radon, metrics-after-pytest etc.
PROJETOS = "scripts/projetos.csv"      # código, projeto, repositório, domínio e commit fixado
SAIDA = "resultados/metricas"

# Medições do Pytest desconsideradas após a conferência com scripts/comparar_testes.py
PYTEST_DESCONSIDERADO = {
    "E05": "ambiente diferente entre as medições (242 testes passaram a ser ignorados e 173 deixaram de ser coletados)",
}

# ----------------------------------------------------------------------------- definições
SMELLS = ["Conditional Test Logic", "Exception Handling", "Redundant Print", "Sleepy Test", "Unknown Test",
          "Verbose Test", "Programming Paradigms Blend", "Verifying in Setup Method",
          "Non-Functional Statement", "Undefined Test"]

METRICAS = [  # (chave, rótulo, sentido de melhora: "menor", "maior" ou "neutro")
    ("sloc", "Linhas de código (SLOC)", "neutro"),
    ("lloc", "Linhas lógicas (LLOC)", "neutro"),
    ("funcoes", "Funções e métodos de teste", "neutro"),
    ("cc_media", "Complexidade ciclomática média", "menor"),
    ("cc_max", "Complexidade ciclomática máxima", "menor"),
    ("mi_medio", "Índice de manutenibilidade médio", "maior"),
    ("volume", "Volume de Halstead", "menor"),
    ("esforco", "Esforço de Halstead", "menor"),
    ("aprovados", "Testes aprovados", "maior"),
    ("falhas", "Testes com falha", "menor"),
    ("erros", "Testes com erro", "menor"),
    ("ignorados", "Testes ignorados", "neutro"),
    ("cobertura_linhas", "Cobertura de linhas (%)", "maior"),
    ("cobertura_ramos", "Cobertura de ramos (%)", "maior"),
    ("smells", "Ocorrências de test smells", "menor"),
]
ETAPAS = {"antes": "before", "depois": "after"}
APELIDOS = {"complexidade": "complexity", "esforco": "effort", "esforço": "effort"}  # scripts adaptados pelas equipes


# ----------------------------------------------------------------------------- utilidades
def fmt(valor, casas=2, percentual=False):
    """Formata números no padrão brasileiro (vírgula decimal)."""
    if valor is None or pd.isna(valor):
        return "--"
    if percentual:
        return f"{100 * valor:.1f}%".replace(".", ",")
    return f"{valor:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def ler_csv(pasta, nome):
    """Lê um CSV detectando o separador (vírgula ou ponto e vírgula, caso tenha sido salvo pelo Excel)."""
    caminho = os.path.join(pasta, nome)
    if not os.path.exists(caminho):
        return None
    return pd.read_csv(caminho, sep=None, engine="python", encoding="utf-8-sig")


def colunas_numericas(df, colunas):
    """Converte colunas para número, aceitando vírgula decimal."""
    for c in colunas:
        if not pd.api.types.is_numeric_dtype(df[c]):
            df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", ".", regex=False), errors="coerce")
    return df


def tabela_latex(nome, legenda, rotulo, cabecalho, linhas):
    """Grava uma tabela no padrão do template (legenda acima, fonte abaixo)."""
    alinhamento = "l" + "r" * (len(cabecalho) - 1)
    esc = lambda v: str(v).replace("%", "\\%")
    texto = "\n".join([
        "\\begin{table}[htbp]", "\\centering", f"\\caption{{{legenda}}}", f"\\label{{{rotulo}}}",
        "\\resizebox{\\textwidth}{!}{%", f"\\begin{{tabular}}{{{alinhamento}}}", "\\hline",
        " & ".join(f"\\textbf{{{esc(c)}}}" for c in cabecalho) + " \\\\", "\\hline",
        *[" & ".join(esc(v) for v in linha) + " \\\\" for linha in linhas],
        "\\hline", "\\end{tabular}%", "}", "\\legend{Fonte: elaborado pelo autor.}", "\\end{table}", ""])
    with open(os.path.join(SAIDA, "tabelas", nome), "w", encoding="utf-8") as f:
        f.write(texto)


# ----------------------------------------------------------------------------- etapa 1: leitura
def eh_arquivo_de_teste(caminho):
    """Convenção de nomes do PyTest, usada quando a medição não informa a origem do arquivo."""
    partes = caminho.lower().split("/")
    nome = partes[-1]
    return (any(p in ("test", "tests", "testing") for p in partes[:-1])
            or nome.startswith("test_") or nome.endswith("_test.py") or nome == "conftest.py")


def tabelas_do_json(pasta, sufixo):
    """Reconstrói as tabelas do Radon a partir dos JSON, para equipes cuja medição gerou só os JSON."""
    def carregar(nome):
        caminho = os.path.join(pasta, f"{nome}_{sufixo}.json")
        if not os.path.exists(caminho):
            return {}
        return {a: d for a, d in json.load(open(caminho, encoding="utf-8")).items()
                if not (isinstance(d, dict) and "error" in d)}

    def funcoes(blocos, arquivo):
        for b in blocos:
            if b.get("type") != "class":
                yield {"arquivo": arquivo, "classe": b.get("classname") or "", "nome": b["name"],
                       "linha_ini": b["lineno"], "complexity": b["complexity"]}
            yield from funcoes(b.get("closures", []), arquivo)

    raw, cc, mi, hal = carregar("raw"), carregar("cc"), carregar("mi"), carregar("hal")
    if not raw:
        return {}
    linhas_cc = [f for arquivo, blocos in cc.items() if isinstance(blocos, list) for f in funcoes(blocos, arquivo)]
    return {
        "raw_por_arquivo_e_total": pd.DataFrame([{"arquivo": a, "sloc": d.get("sloc"), "lloc": d.get("lloc")}
                                                 for a, d in raw.items()]),
        "cc_por_funcao": pd.DataFrame(linhas_cc).drop_duplicates(["arquivo", "classe", "nome", "linha_ini"])
        if linhas_cc else None,
        "mi_por_arquivo": pd.DataFrame([{"arquivo": a, "mi": d.get("mi")} for a, d in mi.items()]) if mi else None,
        "hal_por_arquivo": pd.DataFrame([{"arquivo": a, "volume": d["total"].get("volume"),
                                          "effort": d["total"].get("effort")} for a, d in hal.items()
                                         if isinstance(d, dict) and "total" in d]) if hal else None,
    }


def ler_radon(pasta, sufixo, avisos):
    """Métricas do Radon por arquivo de teste, indexadas pelo caminho do arquivo.

    A primeira versão do script da atividade não registrava se o arquivo era de teste ou
    de código-fonte (coluna "origem"); nesse caso, a origem é inferida pela convenção de nomes.
    Tabelas sem as colunas esperadas são descartadas e registradas em avisos.
    """
    esperadas = {"raw_por_arquivo_e_total": ["sloc", "lloc"], "cc_por_funcao": ["complexity"],
                 "mi_por_arquivo": ["mi"], "hal_por_arquivo": ["volume", "effort"]}
    tabelas, inferida, json_reconstruido, usou_json = {}, False, None, False
    for nome, colunas in esperadas.items():
        df = ler_csv(pasta, f"{nome}_{sufixo}.csv")
        if df is None and os.path.isdir(pasta):
            if json_reconstruido is None:
                json_reconstruido = tabelas_do_json(pasta, sufixo)
            df = json_reconstruido.get(nome)
            if df is not None:
                usou_json = True
        if df is not None:
            df = df.rename(columns=APELIDOS)
        if df is None:
            tabelas[nome] = None
            continue
        faltando = [c for c in ["arquivo", *colunas] if c not in df.columns]
        if faltando:
            avisos.append(f"{os.path.join(pasta, nome)}_{sufixo}.csv: colunas ausentes {faltando}; "
                          f"colunas encontradas {list(df.columns)}")
            tabelas[nome] = None
            continue
        df = colunas_numericas(df, colunas)
        df["arquivo"] = df["arquivo"].astype(str).str.replace("\\", "/", regex=False).str.removeprefix("./")
        if "origem" not in df:
            df["origem"] = df["arquivo"].map(lambda a: "teste" if eh_arquivo_de_teste(a) else "fonte")
            inferida = True
        tabelas[nome] = df[(df["origem"] == "teste") & (df["arquivo"] != "TOTAL")]
    raw, cc, mi, hal = tabelas.values()
    if raw is None:
        return None
    por_arquivo = raw.set_index("arquivo")[["sloc", "lloc"]]
    if mi is not None:
        por_arquivo = por_arquivo.join(mi.set_index("arquivo")[["mi"]])
    if hal is not None:
        por_arquivo = por_arquivo.join(hal.set_index("arquivo")[["volume", "effort"]])
    if cc is not None:
        por_arquivo = por_arquivo.join(cc.groupby("arquivo")["complexity"].agg(["sum", "count"])
                                       .rename(columns={"sum": "cc_soma", "count": "n_funcoes"}))
    if usou_json:
        avisos.append(f"{pasta}: tabelas do Radon reconstruídas a partir dos arquivos JSON (CSV ausentes)")
    return {"arquivos": por_arquivo, "funcoes": cc, "origem_inferida": inferida}


def remover_prefixo(medicao, n):
    """Remove os n primeiros diretórios dos caminhos (ex.: pasta do projeto usada como raiz)."""
    if n == 0:
        return medicao
    cortar = lambda caminho: "/".join(caminho.split("/")[n:])
    arquivos = medicao["arquivos"].rename(index=cortar)
    funcoes = medicao["funcoes"].assign(arquivo=medicao["funcoes"]["arquivo"].map(cortar)) \
        if medicao["funcoes"] is not None else None
    return {**medicao, "arquivos": arquivos, "funcoes": funcoes}


def alinhar_caminhos(antes, depois):
    """Antes e depois podem ter sido medidos a partir de pastas diferentes; escolhe os cortes de
    prefixo que fazem o maior número de arquivos coincidir entre as duas medições."""
    melhor = max(((i, j) for i in range(4) for j in range(4)),
                 key=lambda ij: (len(remover_prefixo(antes, ij[0])["arquivos"].index
                                     .intersection(remover_prefixo(depois, ij[1])["arquivos"].index)), -sum(ij)))
    return remover_prefixo(antes, melhor[0]), remover_prefixo(depois, melhor[1])


def ler_pytest(pasta, sufixo):
    """Contagem de testes (JUnit XML) e cobertura de linhas e ramos (JSON do coverage)."""
    resultado = {}
    xml = os.path.join(pasta, f"pytest_{sufixo}.xml")
    if os.path.exists(xml):
        raiz = ET.parse(xml).getroot()
        suites = [raiz] if raiz.tag == "testsuite" else raiz.findall("testsuite")
        soma = lambda atributo: sum(int(s.get(atributo, 0)) for s in suites)
        total, falhas, erros, ignorados = soma("tests"), soma("failures"), soma("errors"), soma("skipped")
        resultado.update(aprovados=total - falhas - erros - ignorados, falhas=falhas, erros=erros,
                         ignorados=ignorados)
    cobertura = os.path.join(pasta, f"coverage_{sufixo}.json")
    if os.path.exists(cobertura):
        totais = json.load(open(cobertura, encoding="utf-8"))["totals"]
        if totais.get("num_statements"):
            resultado["cobertura_linhas"] = 100 * totais["covered_lines"] / totais["num_statements"]
        if totais.get("num_branches"):
            resultado["cobertura_ramos"] = 100 * totais["covered_branches"] / totais["num_branches"]
    return resultado


def ler_tempy(pasta):
    """Ocorrências por tipo de test smell, contadas na lista de ocorrências (smells.csv);
    o resumo (resumo.json) fornece o commit analisado e o número de arquivos de teste."""
    resumo_json = os.path.join(pasta, "resumo.json")
    resumo = json.load(open(resumo_json, encoding="utf-8")) if os.path.exists(resumo_json) else {}
    ocorrencias = ler_csv(pasta, "smells.csv")
    if ocorrencias is not None and "smell" in ocorrencias:
        contagem = ocorrencias["smell"].value_counts()
        por_tipo, total = {s: int(contagem.get(s, 0)) for s in SMELLS}, len(ocorrencias)
    elif "por_tipo" in resumo:
        por_tipo = {s: resumo["por_tipo"].get(s, 0) for s in SMELLS}
        total = resumo.get("total_smells", sum(resumo["por_tipo"].values()))
    else:
        return None
    return {"por_tipo": por_tipo, "total": total, "commit": resumo.get("commit_projeto"),
            "arquivos": resumo.get("arquivos_analisados")}


# ----------------------------------------------------------------------------- etapas 2 e 3
def arquivos_alterados(antes, depois):
    """Arquivos de teste com alguma métrica diferente entre as medições, ou presentes em só uma delas."""
    a, d = antes["arquivos"], depois["arquivos"]
    comuns = a.index.intersection(d.index)
    colunas = [c for c in a.columns if c in d.columns]
    diferentes = [arq for arq in comuns
                  if not a.loc[arq, colunas].fillna(-1).round(4).equals(d.loc[arq, colunas].fillna(-1).round(4))]
    return sorted(set(diferentes) | set(a.index.symmetric_difference(d.index)))


def metricas_radon(medicao, arquivos):
    """Métricas agregadas de um conjunto de arquivos de teste em uma medição."""
    tabela = medicao["arquivos"].reindex([a for a in arquivos if a in medicao["arquivos"].index])
    funcoes = medicao["funcoes"]
    funcoes = funcoes[funcoes["arquivo"].isin(arquivos)] if funcoes is not None else pd.DataFrame(columns=["complexity"])
    return {"arquivos": len(tabela), "sloc": tabela["sloc"].sum(), "lloc": tabela["lloc"].sum(),
            "funcoes": len(funcoes) if medicao["funcoes"] is not None else float("nan"),
            "cc_media": funcoes["complexity"].mean() if len(funcoes) else float("nan"),
            "cc_max": funcoes["complexity"].max() if len(funcoes) else float("nan"),
            "mi_medio": tabela["mi"].mean() if "mi" in tabela else float("nan"),
            "volume": tabela["volume"].sum() if "volume" in tabela else float("nan"),
            "esforco": tabela["effort"].sum() if "effort" in tabela else float("nan")}


def tentar(funcao, *args, problemas, descricao):
    """Executa a leitura de uma medição; em caso de arquivo malformado, registra a pendência e segue."""
    try:
        return funcao(*args)
    except Exception as erro:  # um arquivo com defeito não deve interromper a análise das demais equipes
        problemas.append(f"{descricao}: não foi possível ler ({type(erro).__name__}: {erro})")
        return None


def analisar_equipe(pasta, codigo, commit_fixado, problemas):
    base = os.path.join(pasta, SUBPASTA_METRICAS)
    linha = {"codigo": codigo}
    radon = {e: tentar(ler_radon, os.path.join(base, f"metrics-{p}-radon"), e, problemas,
                       problemas=problemas, descricao=f"{codigo}: Radon ({e})") for e, p in ETAPAS.items()}
    if radon["depois"] is None:  # algumas equipes renomearam a pasta sem renomear os arquivos (sufixo "_antes")
        pasta_final = os.path.join(base, "metrics-after-radon")
        radon["depois"] = tentar(ler_radon, pasta_final, "antes", problemas,
                                 problemas=problemas, descricao=f"{codigo}: Radon (depois)")
        if radon["depois"] is not None:
            problemas.append(f"{codigo}: a pasta da medição final do Radon contém arquivos com sufixo '_antes'; "
                             f"foram usados como medição final")
    if radon["antes"] and radon["depois"]:
        radon["antes"], radon["depois"] = alinhar_caminhos(radon["antes"], radon["depois"])
        if radon["antes"]["origem_inferida"] or radon["depois"]["origem_inferida"]:
            problemas.append(f"{codigo}: medição do Radon sem a indicação de origem dos arquivos (versão anterior do script ou só JSON); "
                             f"arquivos de teste identificados pela convenção de nomes")
        alterados = arquivos_alterados(radon["antes"], radon["depois"])
        for etapa, medicao in radon.items():
            linha.update({f"{k}_{etapa}": v for k, v in metricas_radon(medicao, alterados).items()})
        if not alterados:
            linha["_sem_alteracao_radon"] = True
    else:
        problemas.append(f"{codigo}: medições do Radon ausentes ou incompletas")
    if codigo in PYTEST_DESCONSIDERADO:
        problemas.append(f"{codigo}: medição do Pytest desconsiderada: {PYTEST_DESCONSIDERADO[codigo]}")
    for etapa, prefixo in ETAPAS.items():
        pytest = {} if codigo in PYTEST_DESCONSIDERADO else tentar(
            ler_pytest, os.path.join(base, f"metrics-{prefixo}-pytest"), etapa,
            problemas=problemas, descricao=f"{codigo}: Pytest ({etapa})") or {}
        linha.update({f"{k}_{etapa}": v for k, v in pytest.items()})
        if not pytest and codigo not in PYTEST_DESCONSIDERADO:
            problemas.append(f"{codigo}: medição do Pytest ({etapa}) ausente")
        tempy = tentar(ler_tempy, os.path.join(base, f"metrics-{prefixo}-tempy"),
                       problemas=problemas, descricao=f"{codigo}: TEMPY ({etapa})")
        if tempy is None:
            problemas.append(f"{codigo}: medição do TEMPY ({etapa}) ausente")
            continue
        linha[f"smells_{etapa}"] = tempy["total"]
        linha[f"arquivos_tempy_{etapa}"] = tempy["arquivos"]
        linha.update({f"{s}_{etapa}": n for s, n in tempy["por_tipo"].items()})
        if etapa == "antes" and tempy["commit"] and commit_fixado and not tempy["commit"].startswith(commit_fixado[:7]):
            problemas.append(f"{codigo}: medição inicial do TEMPY feita em commit diferente do fixado "
                             f"({tempy['commit'][:7]} em vez de {commit_fixado[:7]})")
    analisados = (linha.get("arquivos_tempy_antes"), linha.get("arquivos_tempy_depois"))
    if all(isinstance(n, int) for n in analisados) and abs(analisados[1] - analisados[0]) > 0.1 * max(analisados[0], 1):
        problemas.append(f"{codigo}: o TEMPY analisou {analisados[0]} arquivos de teste antes e {analisados[1]} depois; "
                         f"as duas medições provavelmente não foram feitas sobre o mesmo conjunto de testes")
    if linha.pop("_sem_alteracao_radon", False):
        variacao = (f"; o TEMPY, porém, registrou {linha.get('smells_antes')} → {linha.get('smells_depois')} ocorrências, "
                    f"o que sugere que a medição final do Radon foi feita sobre o código sem as refatorações"
                    if linha.get("smells_antes") is not None and linha.get("smells_antes") != linha.get("smells_depois") else "")
        problemas.append(f"{codigo}: nenhum arquivo de teste alterado segundo o Radon{variacao}")
    return linha


# ----------------------------------------------------------------------------- etapa 4: síntese
def sintese_metricas(df, md):
    md += ["## Variação das métricas (arquivos de teste alterados e projeto)\n",
           "| Métrica | Equipes | Melhorou | Piorou | Sem alteração | Mediana antes | Mediana depois | Mediana da variação |",
           "|---|---|---|---|---|---|---|---|"]
    linhas = []
    for chave, rotulo, sentido in METRICAS:
        if f"{chave}_antes" not in df or f"{chave}_depois" not in df:
            continue
        par = df[[f"{chave}_antes", f"{chave}_depois"]].dropna()
        delta = par.iloc[:, 1] - par.iloc[:, 0]
        variacao = (delta / par.iloc[:, 0].where(par.iloc[:, 0] != 0)).median()
        melhorou = {"menor": (delta < 0).sum(), "maior": (delta > 0).sum()}.get(sentido)
        piorou = {"menor": (delta > 0).sum(), "maior": (delta < 0).sum()}.get(sentido)
        celulas = [rotulo, len(par), "--" if melhorou is None else int(melhorou),
                   "--" if piorou is None else int(piorou), int((delta == 0).sum()),
                   fmt(par.iloc[:, 0].median()), fmt(par.iloc[:, 1].median()), fmt(variacao, percentual=True)]
        md.append("| " + " | ".join(map(str, celulas)) + " |")
        linhas.append(celulas)
    md.append("")
    tabela_latex("metricas.tex", "Variação das métricas antes e depois da refatoração", "tab:metricas",
                 ["Métrica", "Equipes", "Melhorou", "Piorou", "Sem alteração", "Mediana antes",
                  "Mediana depois", "Variação mediana"], linhas)


def sintese_smells(df, md):
    md += ["## Efetividade por test smell (TEMPY, projeto inteiro)\n",
           "| Test smell | Equipes com redução | Ocorrências antes | Ocorrências depois | Removidas | Novas |",
           "|---|---|---|---|---|---|"]
    linhas = []
    for smell in SMELLS:
        if f"{smell}_antes" not in df:
            continue
        par = df[[f"{smell}_antes", f"{smell}_depois"]].dropna()
        delta = par.iloc[:, 1] - par.iloc[:, 0]
        celulas = [smell, int((delta < 0).sum()), int(par.iloc[:, 0].sum()), int(par.iloc[:, 1].sum()),
                   int(-delta[delta < 0].sum()), int(delta[delta > 0].sum())]
        md.append("| " + " | ".join(map(str, celulas)) + " |")
        linhas.append(celulas)
    md += ["", "Removidas: soma das reduções por equipe. Novas: soma dos aumentos por equipe "
               "(ocorrências que surgiram após a refatoração).", ""]
    tabela_latex("efetividade_smells.tex", "Ocorrências de test smells antes e depois da refatoração",
                 "tab:efetividade-smells", ["Test smell", "Equipes com redução", "Antes", "Depois",
                                            "Removidas", "Novas"], linhas)


def sintese_dominios(df, md):
    md += ["## Mediana da variação por domínio\n", "| Métrica | " + " | ".join(sorted(df.dominio.dropna().unique())) + " |",
           "|---|" + "---|" * df.dominio.nunique()]
    for chave, rotulo, _ in METRICAS:
        if f"{chave}_antes" not in df:
            continue
        variacao = (df[f"{chave}_depois"] - df[f"{chave}_antes"]) / df[f"{chave}_antes"].where(df[f"{chave}_antes"] != 0)
        por_dominio = variacao.groupby(df.dominio).median()
        md.append(f"| {rotulo} | " + " | ".join(fmt(por_dominio.get(d), percentual=True)
                                               for d in sorted(df.dominio.dropna().unique())) + " |")
    md.append("")


def sintese_complementar(df, md, problemas):
    """Números citados no texto e equipes cujos testes pioraram (para conferência)."""
    reducao = (df.smells_antes - df.smells_depois).dropna()
    md += ["## Complementos\n",
           f"- Redução líquida de ocorrências por equipe: mediana {fmt(reducao.median(), 1)} "
           f"(mínimo {fmt(reducao.min(), 0)}, máximo {fmt(reducao.max(), 0)})"]
    for chave, rotulo in [("cobertura_linhas", "linhas"), ("cobertura_ramos", "ramos")]:
        delta = (df[f"{chave}_depois"] - df[f"{chave}_antes"]).dropna()
        md.append(f"- Cobertura de {rotulo}: maior queda {fmt(delta.min())} p.p., maior aumento {fmt(delta.max())} p.p.")
    md.append("")
    for chave, rotulo, piorou in [("falhas", "testes com falha", lambda a, d: d > a),
                                  ("erros", "testes com erro", lambda a, d: d > a),
                                  ("aprovados", "testes aprovados", lambda a, d: d < a)]:
        for _, linha in df.dropna(subset=[f"{chave}_antes", f"{chave}_depois"]).iterrows():
            antes, depois = linha[f"{chave}_antes"], linha[f"{chave}_depois"]
            if piorou(antes, depois):
                problemas.append(f"{linha.codigo}: {rotulo} passaram de {antes:.0f} para {depois:.0f}; "
                                 "verificar se a mudança decorre da refatoração")


# ----------------------------------------------------------------------------- execução
def main():
    os.makedirs(os.path.join(SAIDA, "tabelas"), exist_ok=True)
    projetos = pd.read_csv(PROJETOS).set_index("codigo")
    problemas, linhas = [], []
    for nome in sorted(os.listdir(EQUIPES)):
        pasta = os.path.join(EQUIPES, nome)
        codigo = re.match(r"(E\d{2})", nome)
        if not (os.path.isdir(pasta) and codigo):
            continue
        codigo = codigo.group(1)
        commit = projetos.commit_fixado.get(codigo)
        linhas.append(analisar_equipe(pasta, codigo, commit, problemas))

    df = pd.DataFrame(linhas)
    df["dominio"] = df["codigo"].map(projetos.dominio)
    df.to_csv(os.path.join(SAIDA, "metricas_por_equipe.csv"), index=False, encoding="utf-8-sig")

    md = ["# Resumo das métricas (somente números agregados)\n",
          f"- Equipes analisadas: {len(df)}",
          f"- Equipes com medições completas do Radon: {int(df.get('sloc_antes', pd.Series(dtype=float)).notna().sum())}",
          f"- Equipes com medições completas do Pytest: {int(df.get('aprovados_depois', pd.Series(dtype=float)).notna().sum())}",
          f"- Equipes com medições completas do TEMPY: {int(df.get('smells_depois', pd.Series(dtype=float)).notna().sum())}"]
    if "arquivos_depois" in df:
        alterados = df[["arquivos_antes", "arquivos_depois"]].max(axis=1).dropna()
        md.append(f"- Arquivos de teste alterados por equipe: mediana {fmt(alterados.median(), 0)} "
                  f"(mínimo {fmt(alterados.min(), 0)}, máximo {fmt(alterados.max(), 0)})")
    md.append("")
    sintese_metricas(df, md)
    sintese_smells(df, md)
    sintese_dominios(df, md)
    sintese_complementar(df, md, problemas)
    md.insert(5, f"- Pendências de dados: {len(problemas)} (ver qualidade_dados.txt)")

    with open(os.path.join(SAIDA, "resumo_metricas.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(os.path.join(SAIDA, "qualidade_dados.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(problemas) or "Sem pendências.")
    print(f"{len(df)} equipes analisadas. {len(problemas)} pendência(s) em {SAIDA}/qualidade_dados.txt")


if __name__ == "__main__":
    main()
