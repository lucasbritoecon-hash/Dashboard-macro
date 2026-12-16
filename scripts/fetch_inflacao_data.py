"""
Busca os graficos do painel "IPCA - Decomposicao" e salva em
data/inflacao_data.json.

    Grafico 1 - Variacao acumulada em 12 meses por grupo (mes mais recente x
                mesmo mes do ano anterior), 9 grupos + indice geral, na
                ordem oficial do IBGE.
    Grafico 2 - Contribuicao de cada grupo para o IPCA em 12 meses (p.p.).
    Grafico 3 - Indice de difusao (mensal e media movel de 3 meses).
    Grafico 4 - Precos livres, comercializaveis, nao comercializaveis e
                monitorados (acum. 12m).
    Grafico 5 - Bens duraveis, semiduraveis, nao duraveis, servicos e
                monitorados (acum. 12m).

v3 (dez/2026) -- o que mudou e por que:

  * Grupos agora vem do SIDRA/IBGE, tabela 7060 (variacao mensal v63,
    variacao 12m v2265 e peso mensal v66), que e a fonte primaria. A v2
    recompunha o 12m a partir da variacao mensal do SGS, que vem arredondada
    em 2 casas; isso gerava diferencas de ate 0,02 p.p. em relacao ao numero
    oficial do IBGE (ex.: Alimentacao nov/26: 7,52 no painel x 7,54 IBGE).
    O SGS continua como plano B automatico se o SIDRA falhar.
  * Inclui o indice geral (barra de referencia) e a ordem oficial dos grupos
    (Alimentacao primeiro). A v2 listava os grupos de tras pra frente.
  * Novo: contribuicao de cada grupo (peso x variacao mensal, somada em 12
    meses e ajustada para fechar com o IPCA 12m oficial) -- e isso que
    "decompoe" o indice.
  * Difusao ganha media movel de 3 meses (a serie mensal e muito ruidosa).
  * Os codigos das series sao lidos de catalogo/series.yaml (campo "uso").
  * Checagem: o IPCA 12m dos grupos (SIDRA) e comparado ao SGS 433; se a
    diferenca passar de 0,05 p.p. o script avisa no log.

Rodar:
    python scripts/fetch_inflacao_data.py

Gerado por GitHub Actions 1x por dia (.github/workflows/update-data.yml).
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "data" / "inflacao_data.json"
CATALOGO_PATH = REPO_ROOT / "catalogo" / "series.yaml"

SGS_URL = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
SIDRA_URL = "https://apisidra.ibge.gov.br/values"
SGS_DATA_INICIAL = "01/01/2014"  # folga para acumular 12m desde 2015

SIDRA_TABELA = 7060          # IPCA desde jan/2020 (POF 2017-2018)
SIDRA_V_MENSAL = 63          # Variacao mensal (%)
SIDRA_V_12M = 2265           # Variacao acumulada em 12 meses (%)
SIDRA_V_PESO = 66            # Peso mensal (%)
SIDRA_C315_GERAL = 7169      # Indice geral

# Plano B caso catalogo/series.yaml nao exista ou nao tenha PyYAML.
# Ordem = ordem oficial do IBGE.
DEFAULT_GRUPOS = [
    # (rotulo, codigo SIDRA c315, codigo SGS)
    ("Alimentação e Bebidas", 7170, 1635),
    ("Habitação", 7445, 1636),
    ("Artigos de Residência", 7486, 1637),
    ("Vestuário", 7558, 1638),
    ("Transportes", 7625, 1639),
    ("Saúde e Cuidados Pessoais", 7660, 1641),
    ("Despesas Pessoais", 7712, 1642),
    ("Educação", 7766, 1643),
    ("Comunicação", 7786, 1640),
]
DEFAULT_DIFUSAO = 21379
DEFAULT_HEADLINE_SGS = 433
DEFAULT_LIVRES = [("Livres", 11428), ("Comercializáveis", 4447),
                  ("Não Comercializáveis", 4448), ("Monitorados", 4449)]
DEFAULT_DURAVEIS = [("Duráveis", 10843), ("Semiduráveis", 10842),
                    ("Não Duráveis", 10841), ("Serviços", 10844),
                    ("Monitorados", 4449)]


# --------------------------------------------------------------- catalogo
def carregar_catalogo():
    """Le catalogo/series.yaml e devolve a configuracao usada aqui.
    Se nao der, usa os DEFAULT_* acima (mesmos codigos)."""
    cfg = {
        "grupos": DEFAULT_GRUPOS,
        "difusao": DEFAULT_DIFUSAO,
        "headline_sgs": DEFAULT_HEADLINE_SGS,
        "livres_monitorados": DEFAULT_LIVRES,
        "duraveis_servicos": DEFAULT_DURAVEIS,
    }
    if yaml is None or not CATALOGO_PATH.exists():
        print("aviso: catalogo/series.yaml indisponivel, usando codigos padrao")
        return cfg
    try:
        with open(CATALOGO_PATH, "r", encoding="utf-8") as f:
            series = yaml.safe_load(f)["series"]
    except Exception as e:  # noqa: BLE001
        print(f"aviso: nao consegui ler o catalogo ({e}), usando codigos padrao")
        return cfg

    def com_uso(uso):
        return [s for s in series if uso in str(s.get("uso", "")).split()]

    grupos = [(s["rotulo"], int(s["sidra_c315"]), int(s["sgs"])) for s in com_uso("inflacao.grupos")]
    if len(grupos) == 9:
        cfg["grupos"] = grupos
    dif = com_uso("inflacao.difusao")
    if dif:
        cfg["difusao"] = int(dif[0]["sgs"])
    head = com_uso("inflacao.headline")
    if head:
        cfg["headline_sgs"] = int(head[0]["codigo"])
    for chave in ("livres_monitorados", "duraveis_servicos"):
        itens = [(s["rotulo"], int(s["sgs"])) for s in com_uso(f"inflacao.{chave}")]
        itens.sort(key=lambda it: it[0] == "Monitorados")  # monitorados sempre por ultimo
        if itens:
            cfg[chave] = itens
    return cfg


# -------------------------------------------------------------------- SGS
def fetch_sgs(codigo, tries=3, wait=8):
    params = {"formato": "json", "dataInicial": SGS_DATA_INICIAL,
              "dataFinal": datetime.now().strftime("%d/%m/%Y")}
    last_err = None
    for attempt in range(1, tries + 1):
        try:
            resp = requests.get(SGS_URL.format(codigo=codigo), params=params, timeout=30)
            resp.raise_for_status()
            serie = {}
            for item in resp.json():
                if item.get("valor") in (None, ""):
                    continue
                dia, mes, ano = item["data"].split("/")
                serie[f"{ano}-{mes}-01"] = float(str(item["valor"]).replace(",", "."))
            if not serie:
                raise RuntimeError("serie vazia")
            return serie
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"[sgs {codigo}] tentativa {attempt}/{tries} falhou: {e}")
            if attempt < tries:
                time.sleep(wait)
    raise RuntimeError(f"falha definitiva na serie SGS {codigo}: {last_err}")


def _somar_meses(data_str, n):
    ano, mes = int(data_str[:4]), int(data_str[5:7])
    total = ano * 12 + (mes - 1) + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}-01"


def acumulado_12m(serie_mensal_pct):
    """{data: var mensal %} -> {data: acum 12m %} (composto). So calcula
    quando os 12 meses da janela existem de fato (nao pula buracos)."""
    out = {}
    for data_str in sorted(serie_mensal_pct):
        janela = [_somar_meses(data_str, -k) for k in range(12)]
        if not all(j in serie_mensal_pct for j in janela):
            continue
        fator = 1.0
        for j in janela:
            fator *= 1 + serie_mensal_pct[j] / 100
        out[data_str] = round((fator - 1) * 100, 2)
    return out


def media_movel(valores, n=3):
    out = []
    for i in range(len(valores)):
        janela = valores[max(0, i - n + 1):i + 1]
        if len(janela) < n or any(v is None for v in janela):
            out.append(None)
        else:
            out.append(round(sum(janela) / n, 2))
    return out


def eixo_unificado(dicts):
    """Uniao das datas, preenchendo meses faltantes (o eixo nunca tem buraco,
    entao 'indice - 12' e sempre o mesmo mes do ano anterior)."""
    datas = sorted(set().union(*[set(d) for d in dicts]))
    if not datas:
        return []
    eixo = [datas[0]]
    while eixo[-1] < datas[-1]:
        eixo.append(_somar_meses(eixo[-1], 1))
    return eixo


def build_sgs_series(itens):
    """[(rotulo, codigo)] -> {"datas": [...], "series": {rotulo: [...]}} (acum 12m)."""
    acum = {rotulo: acumulado_12m(fetch_sgs(codigo)) for rotulo, codigo in itens}
    datas = eixo_unificado(acum.values())
    return {"datas": datas,
            "series": {r: [acum[r].get(d) for d in datas] for r, _ in itens}}


# ------------------------------------------------------------------ SIDRA
def fetch_sidra_grupos(grupos, tries=3, wait=8):
    """Devolve {c315: {"mensal": {data: v}, "12m": {data: v}, "peso": {data: v}}}
    da tabela 7060 para o indice geral + grupos."""
    codigos = [SIDRA_C315_GERAL] + [c for _, c, _ in grupos]
    url = (f"{SIDRA_URL}/t/{SIDRA_TABELA}/n1/all/v/{SIDRA_V_MENSAL},{SIDRA_V_12M},{SIDRA_V_PESO}"
           f"/p/all/c315/{','.join(str(c) for c in codigos)}")
    last_err = None
    linhas = None
    for attempt in range(1, tries + 1):
        try:
            resp = requests.get(url, timeout=60)
            resp.raise_for_status()
            linhas = resp.json()
            break
        except Exception as e:  # noqa: BLE001
            last_err = e
            print(f"[sidra 7060] tentativa {attempt}/{tries} falhou: {e}")
            if attempt < tries:
                time.sleep(wait)
    if linhas is None:
        raise RuntimeError(f"falha definitiva no SIDRA 7060: {last_err}")

    # 1a linha = cabecalho (ex.: {"D2C": "Variável (Código)", ...}). Descobre
    # em qual Dn esta cada dimensao pelo nome, em vez de supor a ordem.
    cab, dados = linhas[0], linhas[1:]

    def achar(trecho):
        for k, v in cab.items():
            if k.startswith("D") and k.endswith("C") and trecho.lower() in str(v).lower():
                return k
        raise RuntimeError(f"SIDRA 7060: dimensao '{trecho}' nao encontrada no cabecalho {cab}")

    k_var, k_mes, k_cls = achar("Variável"), achar("Mês"), achar("grupo")

    nome_var = {str(SIDRA_V_MENSAL): "mensal", str(SIDRA_V_12M): "12m", str(SIDRA_V_PESO): "peso"}
    out = {c: {"mensal": {}, "12m": {}, "peso": {}} for c in codigos}
    for row in dados:
        try:
            valor = float(row["V"])
        except (TypeError, ValueError):
            continue  # "..." ou "-" = sem dado
        per = str(row[k_mes])  # AAAAMM
        data_str = f"{per[:4]}-{per[4:6]}-01"
        c = int(row[k_cls])
        v = nome_var.get(str(row[k_var]))
        if c in out and v:
            out[c][v][data_str] = valor
    vazios = [c for c in codigos if not out[c]["12m"]]
    if vazios:
        raise RuntimeError(f"SIDRA 7060 sem dados para c315 {vazios}")
    return out


def contribuicao_12m(sidra, grupos, data_fim):
    """Contribuicao (p.p.) de cada grupo para o IPCA 12m terminado em data_fim:
    soma, nos 12 meses, de peso(t) x variacao(t) / 100, e depois ajusta
    proporcionalmente para fechar com o IPCA 12m oficial (a soma simples
    ignora o efeito composto)."""
    meses = [_somar_meses(data_fim, -k) for k in range(12)]
    brutas = {}
    for rotulo, c, _ in grupos:
        s = sidra[c]
        if not all(m in s["mensal"] and m in s["peso"] for m in meses):
            return None
        brutas[rotulo] = sum(s["peso"][m] * s["mensal"][m] / 100 for m in meses)
    total_bruto = sum(brutas.values())
    oficial = sidra[SIDRA_C315_GERAL]["12m"].get(data_fim)
    fator = oficial / total_bruto if oficial is not None and abs(total_bruto) > 1e-9 else 1.0
    return {r: round(v * fator, 2) for r, v in brutas.items()}


def build_grupos_sidra(cfg):
    grupos = cfg["grupos"]
    sidra = fetch_sidra_grupos(grupos)
    datas = eixo_unificado([sidra[SIDRA_C315_GERAL]["12m"]])
    serie12 = {r: [sidra[c]["12m"].get(d) for d in datas] for r, c, _ in grupos}
    ultimo = datas[-1]
    contrib = {}
    for d in datas[-13:]:
        cc = contribuicao_12m(sidra, grupos, d)
        if cc:
            contrib[d] = cc
    return {
        "fonte": "SIDRA/IBGE tabela 7060",
        "datas": datas,
        "ordem": [r for r, _, _ in grupos],
        "grupos": serie12,
        "indice_geral": [sidra[SIDRA_C315_GERAL]["12m"].get(d) for d in datas],
        "var_mensal_ultimo": {r: sidra[c]["mensal"].get(ultimo) for r, c, _ in grupos},
        "indice_geral_mensal_ultimo": sidra[SIDRA_C315_GERAL]["mensal"].get(ultimo),
        "pesos_ultimo": {r: sidra[c]["peso"].get(ultimo) for r, c, _ in grupos},
        "contribuicao_12m": contrib,
    }


def build_grupos_sgs(cfg):
    """Plano B: recompoe o 12m a partir do SGS (diferenca de arredondamento
    de ate ~0,02 p.p.). Sem pesos, entao sem contribuicao."""
    grupos = cfg["grupos"]
    res = build_sgs_series([(r, s) for r, _, s in grupos] + [("__geral__", cfg["headline_sgs"])])
    geral = res["series"].pop("__geral__")
    return {
        "fonte": "SGS/BCB (plano B: 12m recomposto da variacao mensal)",
        "datas": res["datas"],
        "ordem": [r for r, _, _ in grupos],
        "grupos": res["series"],
        "indice_geral": geral,
        "var_mensal_ultimo": None,
        "indice_geral_mensal_ultimo": None,
        "pesos_ultimo": None,
        "contribuicao_12m": {},
    }


def build_grupos(cfg):
    try:
        g = build_grupos_sidra(cfg)
    except Exception as e:  # noqa: BLE001
        print(f"[grupos] SIDRA falhou ({e}); usando SGS como plano B")
        return build_grupos_sgs(cfg)
    # conferencia com o SGS 433
    try:
        sgs12 = acumulado_12m(fetch_sgs(cfg["headline_sgs"]))
        d = g["datas"][-1]
        if d in sgs12 and g["indice_geral"][-1] is not None:
            dif = abs(sgs12[d] - g["indice_geral"][-1])
            msg = "OK" if dif <= 0.05 else "ATENCAO: diferenca alta"
            print(f"[grupos] conferencia IPCA 12m {d}: SIDRA {g['indice_geral'][-1]} x SGS {sgs12[d]} -> {msg}")
    except Exception as e:  # noqa: BLE001
        print(f"[grupos] conferencia com SGS 433 nao rodou: {e}")
    return g


def build_difusao(cfg):
    mensal = fetch_sgs(cfg["difusao"])
    datas = eixo_unificado([mensal])
    valores = [round(mensal[d], 2) if d in mensal else None for d in datas]
    return {"datas": datas, "difusao_pct": valores, "difusao_mm3": media_movel(valores, 3)}


# ------------------------------------------------------------------- main
def load_previous():
    if OUTPUT_PATH.exists():
        try:
            with open(OUTPUT_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:  # noqa: BLE001
            print(f"aviso: nao consegui ler o JSON anterior ({e})")
    return None


def main():
    cfg = carregar_catalogo()
    previous_graficos = (load_previous() or {}).get("graficos", {})

    tarefas = {
        "grupos": lambda: build_grupos(cfg),
        "difusao": lambda: build_difusao(cfg),
        "livres_monitorados": lambda: build_sgs_series(cfg["livres_monitorados"]),
        "duraveis_servicos": lambda: build_sgs_series(cfg["duraveis_servicos"]),
    }

    graficos, failed_keys = {}, []
    for chave, fn in tarefas.items():
        try:
            graficos[chave] = fn()
            print(f"[{chave}] OK")
        except Exception as e:  # noqa: BLE001
            print(f"[{chave}] ERRO DEFINITIVO: {e}")
            failed_keys.append(chave)
            graficos[chave] = previous_graficos.get(chave)
            print(f"[{chave}] {'usando cache anterior' if graficos[chave] else 'sem cache, salvando vazio'}")

    payload = {
        "graficos": graficos,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "had_failure": bool(failed_keys),
        "failed_keys": failed_keys,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"\nSalvo em {OUTPUT_PATH}")
    if failed_keys:
        print(f"Atencao: graficos com falha (usando cache): {failed_keys}")


if __name__ == "__main__":
    main()
