# Avaliação do CATSPY em projetos Python reais

Material de apoio do Trabalho de Conclusão de Curso *Investigando a utilização do CATSPY: um catálogo de test smells em Python* (Gabriel Alves Pessoa, Engenharia de Software, UFC Campus Quixadá, 2026), orientado pela Profª. Dra. Carla Ilane Moreira Bezerra.

O repositório reúne os scripts e os materiais usados na pesquisa, para que o estudo possa ser replicado. **Nenhum dado dos participantes está incluído.** Respostas aos formulários, diários, relatórios e a correspondência entre nomes e códigos ficam fora do repositório, como prevê o Termo de Consentimento Livre e Esclarecido.

## Estrutura

| Pasta | Conteúdo |
|---|---|
| `mineracao/` | Script de seleção dos projetos no GitHub (critérios do Quadro 1 do TCC), com os repositórios avaliados (`visitados.json`) e os aprovados (`candidatos.csv`). |
| `medicao/` | Scripts padronizados entregues às equipes para medir o código antes e depois da refatoração (Radon, Pytest com pytest-cov e TEMPY). |
| `analise/` | Scripts de análise: métricas da QP3 (`analisar_metricas.py`), formulários da QP4 (`analisar_formularios.py`), contagem das categorias qualitativas por participante (`contar_percepcoes.py`) e comparação dos resultados de testes (`comparar_testes.py`). |
| `materiais/` | Modelos do diário de bordo e do relatório final, perguntas do formulário de triagem e do questionário pós-refatoração. |
| `dados/projetos.csv` | Os 28 projetos analisados, com repositório, domínio e *commit* fixado. |

## Como reproduzir

1. Instale Python 3.10 ou superior e as dependências:
   `pip install pandas openpyxl requests langdetect radon pytest pytest-cov pytest-html`
2. **Mineração:** defina a variável de ambiente `GITHUB_TOKEN` com um token do GitHub e execute `python mineracao/minerar_repos.py`. Os critérios padrão são os do Quadro 1 do TCC.
3. **Medição:** clone o [TEMPY](https://github.com/danielfernandes/tempy) ao lado da pasta do projeto analisado, clone cada projeto de `dados/projetos.csv` no *commit* indicado e, na raiz do projeto, execute os scripts de `medicao/` com `--etapa before` (antes) ou `--etapa after` (depois). No início de cada script há uma seção de configuração com as pastas do código-fonte e dos testes.
4. **Análise:** os scripts de `analise/` esperam as medições e as respostas aos formulários nas pastas indicadas no início de cada arquivo. Essas entradas não são distribuídas.

## Licença

Código sob a licença MIT. Materiais da pasta `materiais/` sob CC BY 4.0.
