"""Contagem das categorias da codificação por participante e por equipe, com as falas identificadas.

Uso: python scripts/contar_percepcoes.py

Entradas:
- planilha de codificação baixada do Drive (aba Codificação, colunas A a G);
- resultados/formularios/respostas_abertas.csv e participantes.csv, gerados por analisar_formularios.py.

Saídas em resultados/qualitativo/:
- resumo_qualitativo.md: participantes e equipes por categoria e as falas, identificadas por P1, P2...
- tabelas/percepcoes_participantes.tex: categorias do pós-teste citadas por ao menos três participantes.
"""
import os
import re
import unicodedata

import pandas as pd

PLANILHA = "planilha_codificacao.xlsx"
RESPOSTAS = "resultados/formularios/respostas_abertas.csv"
PARTICIPANTES = "resultados/formularios/participantes.csv"
SAIDA = "resultados/qualitativo"
TEMAS = ["Uso do CATSPY", "Dificuldades", "Métodos de refatoração", "Sugestões de melhoria"]
MINIMO_TABELA = 3


def normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def identificar_alunos(codificacao, respostas, avisos):
    """Associa cada trecho do pós-teste ao participante que o escreveu."""
    participantes = []
    for linha in codificacao.itertuples():
        if linha.fonte != "Pós-teste":
            participantes.append(None)
            continue
        trecho = normalizar(linha.trecho)
        da_equipe = respostas[respostas.equipe == linha.equipe]
        achados = da_equipe[da_equipe.texto.map(lambda r: trecho in r)].participante.unique()
        if len(achados) != 1:
            inicio = trecho[:40]
            achados = da_equipe[da_equipe.texto.map(lambda r: inicio in r)].participante.unique()
        if len(achados) == 1:
            participantes.append(achados[0])
        else:
            participantes.append(None)
            avisos.append(f"{linha.equipe}: trecho do pós-teste sem participante único ({len(achados)} candidatos): "
                          f"{str(linha.trecho)[:60]}...")
    return participantes


def main():
    os.makedirs(os.path.join(SAIDA, "tabelas"), exist_ok=True)
    avisos = []
    codificacao = pd.read_excel(PLANILHA, sheet_name="Codificação", usecols="A:G")
    codificacao.columns = ["equipe", "fonte", "tema", "smell", "trecho", "categoria", "citar"]
    codificacao = codificacao.dropna(subset=["equipe", "trecho", "categoria"])
    for coluna in ["equipe", "fonte", "tema", "categoria"]:
        codificacao[coluna] = codificacao[coluna].astype(str).str.strip()
    codificacao["citar"] = codificacao["citar"].astype(str).str.upper().isin(["TRUE", "VERDADEIRO", "1", "✓"])

    respostas = pd.read_csv(RESPOSTAS, encoding="utf-8-sig")
    respostas = respostas.rename(columns={"Código da equipe": "equipe", "Participante": "participante"})
    respostas["texto"] = respostas["Trecho"].map(normalizar)
    pessoas = pd.read_csv(PARTICIPANTES, encoding="utf-8-sig")
    dupla = pessoas.groupby("equipe").participante.apply(
        lambda p: ", ".join(sorted(p, key=lambda x: int(x[1:])))).to_dict()
    respondentes = respostas.participante.nunique()

    codificacao["participante"] = identificar_alunos(codificacao, respostas, avisos)
    codificacao["autoria"] = [p if pd.notna(p) else dupla.get(e, e) for p, e in zip(codificacao.participante, codificacao.equipe)]
    pos = codificacao[codificacao.fonte == "Pós-teste"]

    md = ["# Percepções por participante e por equipe\n",
          f"- Respondentes do pós-teste: {respondentes}",
          f"- Trechos do pós-teste associados a um participante: {pos.participante.notna().sum()} de {len(pos)}", ""]
    linhas_tabela = []
    for tema in TEMAS:
        do_tema = codificacao[codificacao.tema == tema]
        contagem = (do_tema.groupby("categoria")
                    .agg(equipes=("equipe", "nunique"))
                    .join(pos[pos.tema == tema].groupby("categoria").participante.nunique().rename("participantes"))
                    .fillna(0).astype(int).sort_values(["participantes", "equipes"], ascending=False))
        md += [f"## {tema}\n", "| Categoria | Participantes (pós-teste) | Equipes (todas as fontes) |", "|---|---|---|"]
        md += [f"| {c} | {r.participantes} | {r.equipes} |" for c, r in contagem.iterrows()]
        md.append("")
        selecionadas = contagem[contagem.participantes >= MINIMO_TABELA]
        if len(selecionadas):
            linhas_tabela.append(f"\\multicolumn{{3}}{{l}}{{\\textbf{{{tema}}}}} \\\\")
            for categoria, r in selecionadas.iterrows():
                p = f"{100 * r.participantes / respondentes:.1f}".replace(".", ",")
                linhas_tabela.append(f"\\quad {categoria} & {r.participantes} & {p}\\% \\\\")
            linhas_tabela.append("\\hline")
        for categoria in contagem.index:
            falas = do_tema[do_tema.categoria == categoria]
            falas = pd.concat([falas[falas.fonte == "Pós-teste"], falas[(falas.fonte != "Pós-teste") & falas.citar]])
            if len(falas):
                md.append(f"### {categoria}\n")
                md += [f"- ({r.autoria}; {r.fonte}) \"{' '.join(str(r.trecho).split())}\"" for r in falas.itertuples()]
                md.append("")

    tabela = ["\\begin{table}[htbp]", "\\centering", "\\small",
              "\\caption{Categorias das respostas abertas do questionário pós-refatoração}",
              "\\label{tab:percepcoes-participantes}", "\\begin{tabular}{p{0.68\\textwidth}rr}", "\\hline",
              "\\textbf{Categoria} & \\textbf{Participantes} & \\textbf{\\%} \\\\", "\\hline", *linhas_tabela,
              "\\end{tabular}",
              f"\\legend{{Fonte: elaborado pelo autor. Categorias citadas por ao menos {MINIMO_TABELA} dos "
              f"{respondentes} respondentes.}}", "\\end{table}", ""]
    with open(os.path.join(SAIDA, "tabelas", "percepcoes_participantes.tex"), "w", encoding="utf-8") as f:
        f.write("\n".join(tabela))
    md += ["## Pendências\n", *(f"- {a}" for a in avisos)] if avisos else []
    with open(os.path.join(SAIDA, "resumo_qualitativo.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    print(f"{len(codificacao)} trechos; {pos.participante.notna().sum()} de {len(pos)} trechos do pós-teste "
          f"associados a um participante; {len(avisos)} pendência(s).")


if __name__ == "__main__":
    main()
