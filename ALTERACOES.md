# Alterações de 14/12/2026

## IPCA — Decomposição
- Conferido contra o IBGE (nov/26): índice geral 4,82% e os 9 grupos batem, com diferença de até 0,02 p.p.
  A diferença vinha de recompor o 12m a partir da variação mensal do SGS, que vem arredondada.
- Grupos agora vêm do SIDRA/IBGE, tabela 7060 (12m oficial), com o SGS como plano B automático.
- Grupos na ordem oficial do IBGE (antes estavam de trás para frente) e barra do índice geral como referência.
- Novo gráfico: contribuição de cada grupo para o IPCA 12m (peso × variação, em p.p.).
- Difusão com média móvel de 3 meses. Monitorados com a mesma cor nos dois gráficos. Rodapés com os códigos das séries.

## Pipeline
- Workflow roda o Mercado de Trabalho (estava parado desde 12/08) e o novo catálogo, instala pelo requirements.txt
  e faz commit de todos os data/*.json. Uma fonte com erro não bloqueia mais as outras.
- X-13: o pacote x13binary instalava a versão HTML, que o statsmodels não lê, e o painel caía sempre no STL.
  Agora o workflow instala o x13as (ASCII) pelo apt e o script usa X13PATH/PATH.

## Novidades
- catalogo/series.yaml com as 42 séries; scripts/build_catalogo.py gera data/catalogo.json.
- Aba "Fontes e Metodologia" com filtro por tema, fonte e busca, e download do catálogo em CSV.
- Botões CSV/JSON em todos os gráficos. Link direto para cada aba (#inflacao, #fontes...).
- Rodapé cita BCB, IBGE e Tesouro. README completo.

# Alterações de 14/12/2026 (2ª rodada)

- Fiscal: nova linha verde (mesmo estilo das outras) "Dívida Bruta do Governo Geral — Metodologia Padrão Internacional" no gráfico de dívida,
  em % do PIB (SGS 4537) e em R$ milhões (SGS 4502), seguindo o botão % / R$. No BCB essas séries se chamam
  "metodologia utilizada até 2007". Rode `python scripts/fetch_bcb_data.py` para baixar.
- Nova aba Expectativas (`scripts/fetch_expectativas.py` -> `data/expectativas_data.json`):
  - quadro do Focus com a mediana de IPCA, Selic, PIB, câmbio, resultado primário e dívida líquida para o ano corrente
    e os 3 seguintes, com a variação contra 4 semanas atrás e download em CSV/JSON;
  - gráfico de desancoragem: IPCA dos próximos 12 meses e do ano + 1, + 2 e + 3, semana a semana, contra a meta de 3% e a banda.
- Workflow roda o script de expectativas; catálogo ganhou as 9 séries novas (51 no total).

# Alterações de 14/12/2026 (3ª rodada)

- Dívida bruta, padrão internacional: linha verde com o mesmo estilo das outras (cheia, com área).
- Atividade, novo gráfico "Contribuição para o Crescimento do PIB": barras empilhadas em p.p. pela demanda
  (famílias, governo, FBCF, exportações, importações, estoques e discrepância) ou pela oferta (agro, indústria,
  serviços, impostos), com a linha do PIB, nos últimos 16 trimestres. SIDRA 1846 + 6612.
- Atividade, novo gráfico "Atividade Mensal": IBC-Br, indústria (PIM-PF), varejo (PMC) e serviços (PMS),
  índices dessazonalizados em 2022 = 100 ou variação em 12 meses, com tabela do último mês.
- Novo script `scripts/fetch_atividade_extra.py` -> `data/atividade_extra_data.json`, já no workflow e no catálogo (58 séries).

# Alterações de 14/12/2026 (4ª rodada) — Política Monetária

Novo script `scripts/fetch_politica_monetaria_extra.py` -> `data/politica_monetaria_extra_data.json` (já no workflow e no catálogo, 71 séries):
1. Núcleos de inflação (EX0, EX3, MS, DP, P55 e a média), em 12 meses ou MM3m SAAR (dessazonalização por X-13 ou STL), contra a meta e a banda.
2. Selic e trajetória esperada: meta Selic e mediana do Focus para cada reunião do Copom à frente (datas aproximadas).
3. Regra de Taylor: r* 5% + IPCA esperado + 0,5 × desvio da meta + 0,5 × hiato (HP sobre o PIB trimestral dessazonalizado).
4. Juro real ex-ante (Selic ÷ IPCA esperado 12m) contra a faixa de juro neutro de 4,5% a 5,5%.
5. Crédito: concessões (soma 12m), taxa, spread e inadimplência, total, PF e PJ.
6. Câmbio: dólar (média do mês) e câmbio real efetivo.
