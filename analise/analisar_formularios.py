"""Análise dos formulários de triagem e pós-refatoração.

Etapas:
  1. Leitura das respostas exportadas do Google Forms e conferência das colunas.
  2. Anonimização: substituição dos nomes pelos códigos da planilha de correspondência.
  3. Limpeza: remoção de respostas duplicadas (mantida a mais recente) e aplicação do
     consentimento registrado na triagem.
  4. Cálculo dos indicadores: perfil dos participantes e percepção sobre o CATSPY
     (estatística descritiva por afirmação e por construto, com alfa de Cronbach).
  5. Exportação: resumo agregado, tabelas LaTeX, gráfico e respostas abertas para codificação.

Uso, a partir da pasta TCC-dados:  python scripts/analisar_formularios.py
"""

import os
import sys
import unicodedata

import matplotlib
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# ----------------------------------------------------------------------------- caminhos
RESPOSTAS = "formularios/respostas-formularios.xlsx"   # uma aba por formulário
ABA_TRIAGEM = "Triagem"
ABA_POS_TESTE = "Pós-Refatoração"
CORRESPONDENCIA = "correspondencia.xlsx"
SAIDA = "resultados/formularios"

# ----------------------------------------------------------------------------- instrumentos
COLUNAS_TRIAGEM = ["carimbo", "consentimento", "nome", "curso", "ano", "python", "testes_unitarios",
                   "conhecia_smells", "conhecia_catspy", "smells_conhecidos", "qualidade",
                   "refatoracao", "ja_refatorou", "smells_refatorados"]

AFIRMACOES = [
    ("U1", "Utilidade percebida", "O CATSPY me ajudou a entender os test smells encontrados no projeto."),
    ("U2", "Utilidade percebida", "O CATSPY me ajudou a refatorar os test smells mais rapidamente."),
    ("U3", "Utilidade percebida", "O CATSPY melhorou a qualidade das minhas refatorações."),
    ("U4", "Utilidade percebida", "As estratégias de refatoração do CATSPY se aplicaram bem ao código do projeto."),
    ("U5", "Utilidade percebida", "A indicação de severidade do CATSPY me ajudou a escolher quais smells refatorar."),
    ("U6", "Utilidade percebida", "De forma geral, o CATSPY foi útil para a atividade."),
    ("F1", "Facilidade de uso percebida", "Foi fácil aprender a usar o CATSPY."),
    ("F2", "Facilidade de uso percebida", "Foi fácil encontrar no catálogo o smell que eu procurava."),
    ("F3", "Facilidade de uso percebida", "As informações do CATSPY são claras e fáceis de entender."),
    ("F4", "Facilidade de uso percebida", "De forma geral, o CATSPY é fácil de usar."),
    ("I1", "Intenção de uso", "Pretendo usar o CATSPY novamente quando escrever ou revisar testes."),
    ("I2", "Intenção de uso", "Eu recomendaria o CATSPY a outros desenvolvedores."),
    ("A1", "Aprendizado percebido", "Depois da atividade, me sinto capaz de identificar test smells em código Python."),
    ("A2", "Aprendizado percebido", "Depois da atividade, me sinto capaz de refatorar test smells em código Python."),
    ("A3", "Aprendizado percebido", "A atividade aumentou meu conhecimento sobre boas práticas de testes automatizados."),
]
ITENS = [codigo for codigo, _, _ in AFIRMACOES]
CONSTRUTOS = ["Utilidade percebida", "Facilidade de uso percebida", "Intenção de uso", "Aprendizado percebido"]
PARTES = ["Efeitos negativos no código", "Exemplo com o problema", "Exemplo refatorado", "Indicação de severidade"]
NIVEIS_AJUDA = ["Não usei", "Ajudou pouco", "Ajudou", "Ajudou muito"]
ABERTAS = [("mais_ajudou", "Uso do CATSPY"), ("dificuldades", "Dificuldades"),
           ("mudaria", "Sugestões de melhoria"), ("comentarios", "")]
COLUNAS_POS = (["carimbo", "nome", "modalidade", "smells_refatorados", "tempo"] + ITENS
               + [f"parte_{i}" for i in range(len(PARTES))] + ["insuficiente"] + [c for c, _ in ABERTAS])

SMELLS_TEMPY = ["Conditional Test Logic", "Exception Handling", "Redundant Print", "Sleepy Test",
                "Unknown Test", "Verbose Test", "Programming Paradigms Blend", "Verifying in Setup Method",
                "Non-Functional Statement", "Undefined Test"]
SMELLS_TRIAGEM = ["Anonymous Test", "Assertion Roulette", "Conditional Test Logic", "Constructor Initialization",
                  "Default Test", "Dependent Test", "Redundant Print", "Eager Test"]
NIVEIS = ["Nenhum", "Mínimo", "Básico", "Intermediário", "Avançado", "Especialista"]
SIM_NAO = ["Sim", "Não"]
PERFIL = [  # (coluna, rótulo, opções)
    ("curso", "Curso", ["Design Digital", "Engenharia da Computação", "Engenharia de Software",
                        "Redes de Computadores", "Ciência da Computação", "Sistemas de Informação",
                        "Inteligência Artificial"]),
    ("ano", "Ano de ingresso", ["2021 ou menos", "2022", "2023", "2024", "2025", "2026"]),
    ("python", "Conhecimento sobre Python", NIVEIS),
    ("qualidade", "Conhecimento sobre qualidade de software", NIVEIS),
    ("refatoracao", "Conhecimento sobre refatoração de software", NIVEIS),
    ("testes_unitarios", "Já implementou testes unitários", SIM_NAO),
    ("conhecia_smells", "Já conhecia test smells", SIM_NAO),
    ("conhecia_catspy", "Já conhecia o CATSPY", SIM_NAO),
    ("ja_refatorou", "Já refatorou test smells", SIM_NAO),
]
ATIVIDADE = [
    ("modalidade", "Como realizou a atividade", ["Individualmente", "Em dupla"]),
    ("tempo", "Tempo médio por ocorrência", ["Menos de 5 minutos", "De 5 a 15 minutos",
                                             "De 15 a 30 minutos", "Mais de 30 minutos"]),
]


# ----------------------------------------------------------------------------- utilidades
def normalizar(texto):
    """Remove acentos, espaços extras e diferenças de maiúsculas para comparar nomes."""
    if pd.isna(texto):
        return ""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(texto.lower().split())


def ler_formulario(aba, colunas):
    """Lê uma aba das respostas do Forms, descarta colunas vazias excedentes e renomeia as colunas."""
    df = pd.read_excel(RESPOSTAS, sheet_name=aba, dtype=str).dropna(how="all")
    if df.shape[1] < len(colunas):
        sys.exit(f"[erro] aba '{aba}': esperadas {len(colunas)} colunas, encontradas {df.shape[1]}.")
    df = df.iloc[:, :len(colunas)]
    df.columns = colunas
    return df


def contem(serie, opcao):
    """Indica as respostas de múltipla escolha que incluem a opção."""
    return serie.fillna("").map(lambda v: opcao in [x.strip() for x in v.split(",")])


def pct(parte, total):
    return parte / total if total else float("nan")


def fmt(valor, casas=2, percentual=False):
    """Formata números no padrão brasileiro (vírgula decimal)."""
    if pd.isna(valor):
        return "--"
    if percentual:
        return f"{100 * valor:.1f}%".replace(".", ",")
    return f"{valor:.{casas}f}".replace(".", ",")


def alfa_cronbach(itens):
    """Alfa de Cronbach sobre os respondentes que responderam todos os itens."""
    completos = itens.dropna()
    k = completos.shape[1]
    variancia_total = completos.sum(axis=1).var(ddof=1)
    if len(completos) < 2 or variancia_total == 0:
        return float("nan")
    return k / (k - 1) * (1 - completos.var(ddof=1).sum() / variancia_total)


def tabela_latex(nome, legenda, rotulo, cabecalho, linhas):
    """Grava uma tabela no padrão do template (legenda acima, fonte abaixo)."""
    alinhamento = "l" + "r" * (len(cabecalho) - 1)
    corpo = [" & ".join(str(v).replace("%", "\\%") for v in linha) + " \\\\" for linha in linhas]
    texto = "\n".join([
        "\\begin{table}[htbp]", "\\centering", "\\small", f"\\caption{{{legenda}}}", f"\\label{{{rotulo}}}",
        f"\\begin{{tabular}}{{{alinhamento}}}", "\\hline",
        " & ".join(f"\\textbf{{{c}}}" for c in cabecalho).replace("%", "\\%") + " \\\\", "\\hline",
        *corpo, "\\hline", "\\end{tabular}", "\\legend{Fonte: elaborado pelo autor.}", "\\end{table}", ""])
    with open(os.path.join(SAIDA, "tabelas", nome), "w", encoding="utf-8") as f:
        f.write(texto)


# ----------------------------------------------------------------------------- etapas 1 a 3
def carregar_correspondencia():
    corr = pd.read_excel(CORRESPONDENCIA, sheet_name="Correspondência", dtype=str).iloc[:, :6]
    corr.columns = ["codigo", "equipe", "projeto", "nome_completo", "nome_triagem", "nome_pos"]
    corr = corr.dropna(subset=["codigo"])
    mapa = {"triagem": {}, "pos": {}}
    for linha in corr.itertuples():
        for formulario, nome in [("triagem", linha.nome_triagem), ("pos", linha.nome_pos)]:
            for chave in (nome, linha.nome_completo):
                if normalizar(chave):
                    mapa[formulario].setdefault(normalizar(chave), linha.codigo)
    participante = {c: f"P{i}" for i, c in enumerate(sorted(corr.codigo), start=1)}
    return mapa, dict(zip(corr.codigo, corr.equipe)), participante


def anonimizar(df, mapa, formulario, avisos):
    """Substitui o nome pelo código e mantém só a resposta mais recente de cada aluno."""
    df["codigo"] = df["nome"].map(lambda n: mapa.get(normalizar(n)))
    for nome in df.loc[df.codigo.isna(), "nome"]:
        avisos.append(f"[{formulario}] nome sem correspondência: '{nome}'")
    df = df[df.codigo.notna()].copy()
    df["_data"] = pd.to_datetime(df["carimbo"], dayfirst=True, errors="coerce")
    for codigo in df.loc[df.codigo.duplicated(), "codigo"].unique():
        avisos.append(f"[{formulario}] respostas repetidas de {codigo}: mantida a mais recente")
    df = df.sort_values("_data").drop_duplicates("codigo", keep="last")
    return df.drop(columns=["nome", "_data"])


# ----------------------------------------------------------------------------- etapa 4
ABREVIA = {"Engenharia de Software": "ES", "Engenharia da Computação": "EC", "Ciência da Computação": "CC",
           "Sistemas de Informação": "SI", "Redes de Computadores": "RC", "Design Digital": "DD",
           "Inteligência Artificial": "IA", "Intermediário": "Interm.", "Especialista": "Espec.",
           "2021 ou menos": "$\\leq$2021"}


def perfil_por_participante(triagem, participante):
    """Tabela longa com uma linha por participante (respostas da triagem)."""
    colunas = ["curso", "ano", "python", "qualidade", "testes_unitarios", "conhecia_smells", "ja_refatorou",
               "conhecia_catspy"]
    cabecalho = ["Part.", "Curso", "Ingresso", "Python", "Qualidade", "Test. unit.", "Conh. smells",
                 "Já refat.", "Conh. CATSPY"]
    df = triagem.assign(p=triagem.codigo.map(participante)).dropna(subset=["p"])
    df = df.assign(ordem=df.p.str[1:].astype(int)).sort_values("ordem")
    cursos = "; ".join(f"{ABREVIA[c]} = {c}" for c in sorted(df.curso.dropna().str.strip().unique()) if c in ABREVIA)
    titulo = " & ".join(f"\\textbf{{{c}}}" for c in cabecalho) + " \\\\"
    corpo = []
    for _, r in df.iterrows():
        valores = [str(r[c]).strip() if pd.notna(r[c]) else "--" for c in colunas]
        corpo.append(" & ".join([r.p] + [ABREVIA.get(v, v) for v in valores]) + " \\\\")
    texto = "\n".join([
        "{\\scriptsize", "\\begin{longtable}{lllllcccc}",
        "\\caption{Perfil de cada participante, segundo o formulário de triagem}\\label{tab:perfil-participante} \\\\",
        "\\hline", titulo, "\\hline", "\\endfirsthead",
        "\\hline", titulo, "\\hline", "\\endhead",
        "\\hline", f"\\multicolumn{{9}}{{p{{11cm}}}}{{Fonte: elaborado pelo autor. Cursos: {cursos}.}} \\\\", "\\endlastfoot",
        *corpo, "\\end{longtable}", "}", ""])
    with open(os.path.join(SAIDA, "tabelas", "perfil_por_participante.tex"), "w", encoding="utf-8") as f:
        f.write(texto)


def perfil(triagem, md):
    n = len(triagem)
    linhas = []
    md.append("## Perfil dos participantes (triagem)\n")
    for coluna, rotulo, opcoes in PERFIL:
        md.append(f"**{rotulo}**")
        linhas.append([f"\\textit{{{rotulo}}}", "", ""])
        respostas = triagem[coluna].fillna("").str.strip()
        for opcao in opcoes:
            k = int((respostas == opcao).sum())
            md.append(f"- {opcao}: {k} ({fmt(pct(k, n), percentual=True)})")
            if k:
                linhas.append([f"\\quad {opcao}", k, fmt(pct(k, n), percentual=True)])
        md.append("")
    for coluna, rotulo in [("smells_conhecidos", "Test smells que já conhecia"),
                           ("smells_refatorados", "Test smells que já refatorou")]:
        md.append(f"**{rotulo}**")
        md += [f"- {s}: {int(contem(triagem[coluna], s).sum())}" for s in SMELLS_TRIAGEM] + [""]
    tabela_latex("perfil_participantes.tex", "Perfil dos participantes", "tab:perfil-participantes",
                 ["Característica", "n", "%"], linhas)


def atividade(pos, md):
    md.append("## Realização da atividade (pós-teste)\n")
    for coluna, rotulo, opcoes in ATIVIDADE:
        respostas = pos[coluna].fillna("").str.strip()
        md += [f"**{rotulo}**"] + [f"- {o}: {int((respostas == o).sum())}" for o in opcoes] + [""]
    md.append("**Smells que declarou ter refatorado**")
    md += [f"- {s}: {int(contem(pos['smells_refatorados'], s).sum())}" for s in SMELLS_TEMPY] + [""]


def percepcao(pos, md):
    likert = pos[ITENS].apply(pd.to_numeric, errors="coerce").where(lambda x: x.isin([1, 2, 3, 4, 5]))

    md += ["## Percepção por afirmação (1 = Discordo totalmente, 5 = Concordo totalmente)\n",
           "| Item | n | Média | Mediana | DP | Concordo (4–5) | Neutro (3) | Discordo (1–2) |",
           "|---|---|---|---|---|---|---|---|"]
    linhas, distribuicao = [], {}
    for codigo, _, texto in AFIRMACOES:
        r = likert[codigo].dropna()
        conta = [int((r == v).sum()) for v in range(1, 6)]
        distribuicao[codigo] = conta
        conc, neu, disc = pct(conta[3] + conta[4], len(r)), pct(conta[2], len(r)), pct(conta[0] + conta[1], len(r))
        md.append(f"| {codigo} | {len(r)} | {fmt(r.mean())} | {fmt(r.median(), 1)} | {fmt(r.std())} | "
                  f"{fmt(conc, percentual=True)} | {fmt(neu, percentual=True)} | {fmt(disc, percentual=True)} |")
        linhas.append([codigo, f"\\parbox[t]{{5.8cm}}{{{texto}}}", fmt(r.mean()), fmt(r.median(), 0),
                       fmt(conc, percentual=True), fmt(disc, percentual=True)])
    md.append("")
    tabela_latex("percepcao_itens.tex", "Percepção dos estudantes sobre o CATSPY", "tab:percepcao-itens",
                 ["Item", "Afirmação", "Média", "Mediana", "Concordo", "Discordo"], linhas)

    md += ["## Percepção por construto\n",
           "| Construto | Itens | n | Média | Mediana | DP | Média ≥ 4 | Alfa de Cronbach |",
           "|---|---|---|---|---|---|---|---|"]
    linhas = []
    for construto in CONSTRUTOS:
        itens = [c for c, k, _ in AFIRMACOES if k == construto]
        media_aluno = likert[itens].dropna().mean(axis=1)
        alfa = alfa_cronbach(likert[itens])
        md.append(f"| {construto} | {len(itens)} | {len(media_aluno)} | {fmt(media_aluno.mean())} | "
                  f"{fmt(media_aluno.median())} | {fmt(media_aluno.std())} | "
                  f"{fmt(pct((media_aluno >= 4).sum(), len(media_aluno)), percentual=True)} | {fmt(alfa)} |")
        linhas.append([construto, len(itens), fmt(media_aluno.mean()), fmt(media_aluno.median()), fmt(alfa)])
    md.append("")
    tabela_latex("percepcao_construtos.tex", "Percepção por construto", "tab:percepcao-construtos",
                 ["Construto", "Itens", "Média", "Mediana", "Alfa de Cronbach"], linhas)
    return distribuicao


def partes_do_catalogo(pos, md):
    md += ["## Quanto cada parte do catálogo ajudou\n",
           "| Parte | " + " | ".join(NIVEIS_AJUDA) + " | Ajudou ou ajudou muito |", "|---|---|---|---|---|---|"]
    linhas = []
    for i, parte in enumerate(PARTES):
        respostas = pos[f"parte_{i}"].fillna("").str.strip()
        conta = [int((respostas == nivel).sum()) for nivel in NIVEIS_AJUDA]
        ajudou = fmt(pct(conta[2] + conta[3], sum(conta)), percentual=True)
        md.append(f"| {parte} | " + " | ".join(map(str, conta)) + f" | {ajudou} |")
        linhas.append([parte, *conta, ajudou])
    md.append("")
    tabela_latex("partes_catalogo.tex", "Avaliação das partes do catálogo", "tab:partes-catalogo",
                 ["Parte", "Não usei", "Pouco", "Ajudou", "Muito", "Ajudou ou muito"], linhas)


def orientacao_insuficiente(pos, md):
    md.append("## Smells com orientação insuficiente ou difícil de aplicar\n")
    linhas = []
    for smell in SMELLS_TEMPY:
        k = int(contem(pos["insuficiente"], smell).sum())
        md.append(f"- {smell}: {k} ({fmt(pct(k, len(pos)), percentual=True)})")
        linhas.append([smell, k, fmt(pct(k, len(pos)), percentual=True)])
    md.append("")
    tabela_latex("orientacao_insuficiente.tex",
                 "Test smells para os quais a orientação do CATSPY foi considerada insuficiente",
                 "tab:orientacao-insuficiente", ["Test smell", "Estudantes", "%"], linhas)


def antes_e_depois(triagem, pos, md):
    """Comparação apenas descritiva: os dois instrumentos têm perguntas diferentes."""
    ambos = pos.merge(triagem[["codigo", "conhecia_smells", "ja_refatorou"]], on="codigo")
    a1 = pd.to_numeric(ambos["A1"], errors="coerce")
    a2 = pd.to_numeric(ambos["A2"], errors="coerce")
    md += ["## Comparação descritiva entre triagem e pós-teste\n",
           f"- Conheciam test smells antes da atividade: {fmt(pct((ambos.conhecia_smells == 'Sim').sum(), len(ambos)), percentual=True)}",
           f"- Já tinham refatorado test smells: {fmt(pct((ambos.ja_refatorou == 'Sim').sum(), len(ambos)), percentual=True)}",
           f"- Sentem-se capazes de identificar test smells (A1 ≥ 4): {fmt(pct((a1 >= 4).sum(), len(ambos)), percentual=True)}",
           f"- Sentem-se capazes de refatorar test smells (A2 ≥ 4): {fmt(pct((a2 >= 4).sum(), len(ambos)), percentual=True)}", ""]


# ----------------------------------------------------------------------------- etapa 5
def grafico_likert(distribuicao):
    cores = ["#c0504d", "#e6a6a4", "#bfbfbf", "#9dc3e6", "#2a78d6"]
    rotulos = ["Discordo totalmente", "Discordo", "Neutro", "Concordo", "Concordo totalmente"]
    fig, ax = plt.subplots(figsize=(7.5, 6.2))
    for y, codigo in enumerate(reversed(ITENS)):
        conta = distribuicao[codigo]
        percentuais = [100 * v / (sum(conta) or 1) for v in conta]
        inicio = -(percentuais[0] + percentuais[1] + percentuais[2] / 2)
        for k, largura in enumerate(percentuais):
            ax.barh(y, largura, left=inicio, color=cores[k], edgecolor="white", height=0.7,
                    label=rotulos[k] if y == 0 else None)
            inicio += largura
    ax.axvline(0, color="#52514e", lw=0.8)
    ax.set_yticks(range(len(ITENS)), list(reversed(ITENS)))
    ax.set_xlim(-100, 100)
    ax.set_xticks([-100, -50, 0, 50, 100], ["100", "50", "0", "50", "100"])
    ax.set_xlabel("% das respostas")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=5, fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(SAIDA, "figuras", "likert.pdf"))


def respostas_abertas(pos, equipe_de, participante):
    """Uma linha por resposta aberta, no formato da aba Codificação da planilha de extração."""
    linhas = []
    for resposta in pos.sort_values("codigo").itertuples():
        for coluna, tema in ABERTAS:
            texto = " ".join(str(getattr(resposta, coluna)).split()) if pd.notna(getattr(resposta, coluna)) else ""
            if len(texto) > 2:
                linhas.append({"Código da equipe": equipe_de.get(resposta.codigo, ""), "Fonte": "Pós-teste",
                               "Tema": tema, "Test smell": "Geral", "Trecho": texto, "Categoria": "",
                               "Aluno": resposta.codigo, "Participante": participante.get(resposta.codigo, "")})
    pd.DataFrame(linhas).to_csv(os.path.join(SAIDA, "respostas_abertas.csv"), index=False, encoding="utf-8-sig")


# ----------------------------------------------------------------------------- execução
def main():
    for pasta in ["tabelas", "figuras", "dados_anonimizados"]:
        os.makedirs(os.path.join(SAIDA, pasta), exist_ok=True)
    avisos = []

    mapa, equipe_de, participante = carregar_correspondencia()
    triagem = anonimizar(ler_formulario(ABA_TRIAGEM, COLUNAS_TRIAGEM), mapa["triagem"], "triagem", avisos)
    pos = anonimizar(ler_formulario(ABA_POS_TESTE, COLUNAS_POS), mapa["pos"], "pós-teste", avisos)

    triagem["consentiu"] = triagem["consentimento"].fillna("").str.strip().str.startswith("Sim")
    incluidos_triagem = triagem[triagem.consentiu]
    pos["situacao"] = pos["codigo"].map(
        lambda c: "incluído" if c in set(incluidos_triagem.codigo)
        else "não consentiu" if c in set(triagem.codigo) else "sem triagem")
    incluidos_pos = pos[pos.situacao == "incluído"]

    for nome, df in [("triagem_anon.csv", triagem), ("pos_teste_anon.csv", pos)]:
        df.assign(equipe=df.codigo.map(equipe_de)).to_csv(
            os.path.join(SAIDA, "dados_anonimizados", nome), index=False, encoding="utf-8-sig")

    md = ["# Resumo dos formulários (somente números agregados)\n", "## Participantes\n",
          f"- Respostas válidas à triagem: {len(triagem)}",
          f"- Consentiram (incluídos): {len(incluidos_triagem)}",
          f"- Respostas válidas ao pós-teste: {len(pos)}",
          f"- Pós-teste incluídos: {len(incluidos_pos)}",
          f"- Pós-teste sem triagem: {int((pos.situacao == 'sem triagem').sum())}",
          f"- Pós-teste sem consentimento: {int((pos.situacao == 'não consentiu').sum())}",
          f"- Nomes sem correspondência: {sum('sem correspondência' in a for a in avisos)}", ""]
    perfil(incluidos_triagem, md)
    atividade(incluidos_pos, md)
    distribuicao = percepcao(incluidos_pos, md)
    partes_do_catalogo(incluidos_pos, md)
    orientacao_insuficiente(incluidos_pos, md)
    antes_e_depois(incluidos_triagem, incluidos_pos, md)

    grafico_likert(distribuicao)
    respostas_abertas(incluidos_pos, equipe_de, participante)
    perfil_por_participante(incluidos_triagem, participante)
    pd.DataFrame({"codigo": list(participante), "participante": list(participante.values()),
                  "equipe": [equipe_de.get(c, "") for c in participante]}).to_csv(
        os.path.join(SAIDA, "participantes.csv"), index=False, encoding="utf-8-sig")
    with open(os.path.join(SAIDA, "resumo_formularios.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(os.path.join(SAIDA, "conferencia_LOCAL.txt"), "w", encoding="utf-8") as f:
        f.write("ATENÇÃO: pode conter nomes de alunos. Não compartilhar.\n\n" + ("\n".join(avisos) or "Sem pendências."))

    print(f"Triagem: {len(triagem)} respostas válidas, {len(incluidos_triagem)} incluídas.")
    print(f"Pós-teste: {len(pos)} respostas válidas, {len(incluidos_pos)} incluídas.")
    if avisos:
        print(f"{len(avisos)} aviso(s) em {SAIDA}/conferencia_LOCAL.txt")


if __name__ == "__main__":
    main()
