# Dashboard Macro CIEM

Painel macroeconômico do Brasil feito pelo CIEM (Centro de Inteligência e Estudos Macroeconômicos).
É um site estático (`index.html` + Chart.js) que lê arquivos JSON em `data/`. Esses JSON são gerados
por scripts Python em `scripts/`, que rodam todo dia no GitHub Actions e buscam os dados direto das
fontes oficiais.

## Abas

| Aba | O que mostra | Fonte principal | Script | Arquivo |
|---|---|---|---|---|
| Avaliação Macro CIEM | Texto de conjuntura do CIEM | Manual | (edição manual) | `data/avaliacao_macro_data.json` |
| Fiscal | Resultado primário e nominal, dívida bruta e líquida, receita e despesa do governo geral | BCB (SGS), Tesouro | `fetch_bcb_data.py`, `fetch_receita_despesa.py` | `fiscal_data.json`, `receita_despesa_data.json` |
| Atividade | Crescimento real do PIB e da FBCF, hiato (HP), contribuição para o PIB (demanda e oferta), IBC-Br, indústria, varejo e serviços | IBGE (SIDRA 6612, 1846, 8888, 8880, 5906), BCB (SGS 24363/24364) | `fetch_pib_data.py`, `fetch_atividade_extra.py` | `activity_data.json`, `atividade_extra_data.json` |
| Política Monetária | IPCA x meta, inflação implícita, juro real, núcleos, Selic e Focus por reunião, regra de Taylor, juro real ex-ante, crédito, câmbio | BCB (SGS, Focus), IBGE, Tesouro Direto | `fetch_politica_monetaria.py`, `fetch_juros_real.py`, `fetch_politica_monetaria_extra.py` | `politica_monetaria_data.json`, `juros_real_data.json`, `politica_monetaria_extra_data.json` |
| Inflação | IPCA por grupo, contribuição dos grupos, difusão, livres/monitorados, durabilidade | IBGE (SIDRA 7060), BCB (SGS) | `fetch_inflacao_data.py` | `inflacao_data.json` |
| Mercado de Trabalho | Desocupação (com X-13), informalidade, desalento, NAIRU (HP e Baxter-King) | IBGE (PNAD Contínua), BCB (Focus) | `fetch_mercado_trabalho.py` | `mercado_trabalho_data.json` |
| Expectativas | Medianas do Focus (ano corrente + 3) e desancoragem do IPCA contra a meta | BCB (Focus/Olinda) | `fetch_expectativas.py` | `expectativas_data.json` |
| Fontes e Metodologia | Um card por série, com filtro por tema e fonte | `catalogo/series.yaml` | `build_catalogo.py` | `catalogo.json` |

Cada gráfico tem botões **CSV** e **JSON** para baixar exatamente os dados que ele está mostrando.
O CSV usa `;` e vírgula decimal, e abre direto no Excel em português.
Dá para abrir uma aba direto pelo link, por exemplo `index.html#inflacao` ou `index.html#fontes`.

## Rodar localmente

Precisa de Python 3.10 ou mais novo. No Windows, troque `python` por `py` nos comandos abaixo.

```bash
# 1. instalar as dependências (uma vez só)
pip install -r requirements.txt

# 2. (opcional) atualizar os dados; cada script mantém o JSON anterior se a fonte falhar
python scripts/fetch_inflacao_data.py
python scripts/fetch_bcb_data.py
python scripts/fetch_pib_data.py
python scripts/fetch_atividade_extra.py
python scripts/fetch_politica_monetaria.py
python scripts/fetch_juros_real.py
python scripts/fetch_politica_monetaria_extra.py
python scripts/fetch_receita_despesa.py
python scripts/fetch_mercado_trabalho.py
python scripts/fetch_expectativas.py
python scripts/build_catalogo.py        # sempre por último

# 3. subir o site
python -m http.server 8000
```

Depois abra <http://localhost:8000>. Abrir o `index.html` com duplo clique não funciona, porque o
navegador bloqueia a leitura dos JSON fora de um servidor.

### X-13ARIMA-SEATS (dessazonalização do desemprego)

O statsmodels chama o programa `x13as` do Census Bureau, na **versão ASCII**. Ele não vem pelo pip.

- **GitHub Actions:** o workflow instala com `sudo apt-get install x13as`.
- **Linux local:** `sudo apt-get install x13as`.
- **Windows ou Mac:** baixe o X-13ARIMA-SEATS (versão ASCII) no
  [site do Census](https://www.census.gov/data/software/x13as.X-13ARIMA-SEATS.html) e aponte a variável
  `X13PATH` para o executável, por exemplo `set X13PATH=C:\x13as\x13as_ascii.exe`.

Sem o programa o script não quebra: ele usa o ajuste STL do statsmodels e avisa no log.
Atenção: o pacote pip `x13binary` traz a versão HTML do X-13, que o statsmodels não lê. Por isso ele saiu do `requirements.txt`.

## Atualização automática

`.github/workflows/update-data.yml` roda todo dia às 12:00 UTC (cerca de 9h em Brasília) e também pode
ser disparado na mão pela aba **Actions**. Ele:

1. instala as dependências do `requirements.txt` e o `x13as` pelo apt;
2. roda todos os scripts de coleta. Cada um tem `continue-on-error`, então se uma fonte cair as outras ainda são salvas;
3. gera `data/catalogo.json`;
4. faz commit de `data/*.json` se algo mudou.

Quando um script falha, ele mantém o dado anterior e marca `had_failure: true` no JSON. A página mostra
um aviso amarelo ("exibindo dados em cache") na aba correspondente.

## Catálogo de séries (`catalogo/series.yaml`)

É a lista de todas as séries do painel: nome, tema, fonte, sistema, código oficial, frequência, unidade,
tratamento aplicado e em qual JSON o dado fica.

- `scripts/build_catalogo.py` lê o YAML, descobre a data do último dado em cada JSON e gera
  `data/catalogo.json`, que alimenta a aba **Fontes e Metodologia**.
- `scripts/fetch_inflacao_data.py` lê os códigos das séries do IPCA direto do YAML (campo `uso`).
  Para trocar ou acrescentar uma série da inflação, basta editar o YAML.
- Os outros scripts ainda têm os códigos no próprio arquivo. Ao mudar um código lá, atualize também o YAML.

## Metodologia (resumo)

- **IPCA por grupo:** variação acumulada em 12 meses oficial do IBGE (SIDRA 7060, v2265). Se o SIDRA
  falhar, o script recompõe o 12m a partir da variação mensal do SGS (séries 1635 a 1643), o que pode
  diferir em até 0,02 p.p. por arredondamento, e avisa isso no rodapé do gráfico.
- **Contribuição dos grupos:** soma em 12 meses de peso do grupo no mês × variação no mês ÷ 100 (SIDRA 7060,
  v66 e v63), com ajuste proporcional para a soma fechar com o IPCA 12m oficial.
- **Difusão:** SGS 21379, mensal e média móvel de 3 meses.
- **Livres, monitorados, comercializáveis e durabilidade:** SGS (11428, 4447, 4448, 4449, 10841 a 10844),
  acumulado em 12 meses composto.
- **Inflação implícita:** curvas nominal e real do Tesouro Direto por spline cúbica (`tesouro_implicita.py`).
- **Contribuição para o PIB:** peso do componente no PIB a preços correntes (SIDRA 1846) no mesmo trimestre do ano anterior ×
  crescimento real do componente (SIDRA 6612), em p.p.; importações com sinal negativo; o resíduo aparece como discrepância.
- **Atividade mensal:** IBC-Br (SGS 24364/24363), PIM-PF (SIDRA 8888), PMC varejo (8880) e PMS (5906), índices dessazonalizados
  rebaseados para 2022 = 100.
- **Núcleos:** EX0, EX3, MS, DP e P55 (Nota Técnica BCB 57), em 12 meses e em MM3m SAAR (dessazonalização por X-13, ou STL se o X-13 faltar).
- **Regra de Taylor:** i = r* + πᵉ + 0,5 (πᵉ − meta) + 0,5 hiato; r* = 5%, πᵉ = Focus IPCA 12m, hiato = HP sobre o PIB trimestral dessazonalizado (SIDRA 1621).
  Os parâmetros ficam em `TAYLOR` no topo de `fetch_politica_monetaria_extra.py`.
- **Juro real ex-ante:** (1 + Selic) ÷ (1 + IPCA esperado 12m) − 1, contra a faixa de 4,5% a 5,5%.
- **Hiato do produto:** filtro HP sobre o PIB anual.
- **Expectativas:** mediana do Focus com base de cálculo 0 (últimos 30 dias). Desancoragem: IPCA 12 meses à frente
  (suavizado) e IPCA do ano-calendário 1, 2 e 3 anos à frente, última leitura de cada semana, contra a meta de 3% ± 1,5 p.p.
- **Dívida bruta, padrão internacional:** SGS 4537 (% do PIB) e 4502 (R$), chamadas pelo BCB de "metodologia utilizada até 2007";
  incluem toda a carteira de títulos do Tesouro no Banco Central.
- **NAIRU:** filtro HP (trimestral, λ = 1600) e Baxter-King (mensal, 18 a 96 meses, série estendida com o Focus).

## Estrutura

```
index.html                 site (abas, gráficos, downloads, catálogo)
catalogo/series.yaml       catálogo de séries (fonte da aba Fontes e Metodologia)
data/*.json                dados prontos para o site (gerados pelos scripts)
scripts/                   coleta e tratamento dos dados
.github/workflows/         atualização diária no GitHub Actions
requirements.txt           dependências Python
```
