"""
Graficos novos da aba "Politica Monetaria" -> data/politica_monetaria_extra_data.json

    1. Nucleos de inflacao: EX0, EX3, MS, DP e P55 (e a media deles), em 12
       meses e em media movel trimestral dessazonalizada e anualizada
       (MM3m SAAR), contra a meta.
    2. Selic: historico da meta Selic e a mediana do Focus para cada reuniao
       do Copom a frente.
    3. Regra de Taylor: i = r* + pi_e + 0,5 (pi_e - pi*) + 0,5 hiato,
       comparada com a Selic efetiva.
    4. Juro real ex-ante: (1 + Selic) / (1 + IPCA esperado 12m) - 1, contra a
       faixa do juro neutro.
    5. Credito: concessoes (soma em 12 meses), taxa media de juros, spread e
       inadimplencia, total, PF e PJ.
    6. Cambio: dolar (PTAX venda, media mensal) e taxa de cambio real efetiva.

Fontes (codigos conferidos em dez/2026; nucleos pela Nota Tecnica BCB 57):
    SGS 433 IPCA; 11427 EX0; 27839 EX3; 4466 MS; 16122 DP; 28750 P55
    SGS 432 meta Selic (diaria)
    Olinda/Focus: ExpectativasMercadoSelic (mediana por reuniao),
                  ExpectativasMercadoInflacao12Meses (IPCA 12m, suavizada)
    SIDRA 1621 v584 (PIB, indice de volume com ajuste sazonal) -> hiato por HP
    SGS 20631/20632/20633 concessoes (total/PJ/PF); 20714/20715/20716 taxa;
        20783/20784/20785 spread; 21082/21083/21084 inadimplencia
    SGS 3698 dolar venda (media mensal); 11752 cambio real efetivo (IPCA)

Parametros da regra de Taylor e do juro neutro: ver TAYLOR abaixo.

Rodar:
    python scripts/fetch_politica_monetaria_extra.py
"""

import json
import os
import re
import shutil
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_expectativas import base_ok, olinda  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "data" / "politica_monetaria_extra_data.json"
SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
SIDRA = "https://apisidra.ibge.gov.br/values"
INICIO = "2015-01-01"

NUCLEOS = {"EX0": 11427, "EX3": 27839, "MS": 4466, "DP": 16122, "P55": 28750}
IPCA = 433
SELIC_META = 432

CREDITO = {
    "concessoes": {"Total": 20631, "PJ": 20632, "PF": 20633},
    "taxa": {"Total": 20714, "PJ": 20715, "PF": 20716},
    "spread": {"Total": 20783, "PJ": 20784, "PF": 20785},
    "inadimplencia": {"Total": 21082, "PJ": 21083, "PF": 21084},
}
CAMBIO = {"Dólar (PTAX venda, média do mês)": 3698, "Câmbio real efetivo (IPCA, jun/1994 = 100)": 11752}

TAYLOR = {
    "juro_neutro": 5.0,        # r*, % a.a. (estimativa recente do BCB)
    "faixa_neutro": [4.5, 5.5],
    "peso_inflacao": 0.5,
    "peso_hiato": 0.5,
    "lambda_hp": 1600,
}
# meta de inflacao por ano-calendario (CMN); de 2025 em diante, meta continua de 3%
METAS = {2015: 4.5, 2016: 4.5, 2017: 4.5, 2018: 4.5, 2019: 4.25, 2020: 4.0,
         2021: 3.75, 2022: 3.5, 2023: 3.25, 2024: 3.0}


def meta_do_ano(ano):
    return METAS.get(ano, 3.0)


# -------------------------------------------------------------------- HTTP
def get_json(url, params=None, tries=3, wait=8, timeout=60):
    last = None
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[{url[:70]}] tentativa {attempt}/{tries} falhou: {e}")
            if attempt < tries:
                time.sleep(wait)
    raise RuntimeError(f"falha definitiva em {url}: {last}")


def sgs(codigo, inicio="01/01/2013", diaria=False):
    """{AAAA-MM-DD: valor}. Series diarias sao baixadas em janelas de 5 anos
    (o SGS limita consultas diarias a 10 anos)."""
    fim = date.today()
    ini = datetime.strptime(inicio, "%d/%m/%Y").date()
    janelas = []
    if diaria:
        a = ini
        while a <= fim:
            b = min(date(a.year + 5, a.month, a.day) - timedelta(days=1), fim)
            janelas.append((a, b))
            a = b + timedelta(days=1)
    else:
        janelas = [(ini, fim)]
    out = {}
    for a, b in janelas:
        raw = get_json(SGS.format(codigo=codigo),
                       {"formato": "json", "dataInicial": a.strftime("%d/%m/%Y"),
                        "dataFinal": b.strftime("%d/%m/%Y")}, timeout=40)
        for it in raw:
            if it.get("valor") in (None, ""):
                continue
            d, m, y = it["data"].split("/")
            out[f"{y}-{m}-{d}"] = float(str(it["valor"]).replace(",", "."))
    if not out:
        raise RuntimeError(f"SGS {codigo} vazio")
    return out


def mensal(serie):
    """{AAAA-MM-DD} -> pd.Series mensal (indice = 1o dia do mes)."""
    s = pd.Series(serie)
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def ultimo_do_mes(serie):
    s = mensal(serie)
    s = s.groupby(s.index.to_period("M")).last()
    s.index = s.index.to_timestamp()
    return s


def media_do_mes(serie):
    s = mensal(serie)
    s = s.groupby(s.index.to_period("M")).mean()
    s.index = s.index.to_timestamp()
    return s


def lista(s, datas):
    return [None if (d not in s.index or pd.isna(s[d])) else round(float(s[d]), 2) for d in datas]


def iso(datas):
    return [d.strftime("%Y-%m-%d") for d in datas]


# ---------------------------------------------------------------- nucleos
def dessazonalizar_taxa(taxa):
    """Taxa mensal (%) -> taxa mensal dessazonalizada (%). Usa X-13 sobre o
    indice em nivel se o x13as estiver disponivel; senao, STL na taxa."""
    x12 = os.environ.get("X13PATH") or shutil.which("x13as") or shutil.which("x13as.exe")
    taxa = taxa.asfreq("MS")
    if x12:
        try:
            from statsmodels.tsa.x13 import x13_arima_analysis
            nivel = (1 + taxa / 100).cumprod() * 100
            sa = x13_arima_analysis(nivel, x12path=x12, outlier=True, print_stdout=False).seasadj
            return (sa / sa.shift(1) - 1) * 100, "X-13ARIMA-SEATS"
        except Exception as e:  # noqa: BLE001
            print(f"[nucleos] X-13 falhou ({e}); usando STL")
    from statsmodels.tsa.seasonal import STL
    res = STL(taxa, period=12, robust=True).fit()
    return taxa - res.seasonal, "STL"


def acum12(taxa):
    f = (1 + taxa / 100).rolling(12).apply(np.prod, raw=True)
    return (f - 1) * 100


def saar3(taxa_sa):
    m3 = taxa_sa.rolling(3).mean()
    return ((1 + m3 / 100) ** 12 - 1) * 100


def build_nucleos():
    taxas, metodo = {}, None
    for nome, cod in NUCLEOS.items():
        try:
            taxas[nome] = mensal(sgs(cod, "01/01/2005")).asfreq("MS")
        except Exception as e:  # noqa: BLE001
            print(f"[nucleos] {nome} falhou: {e}")
    if not taxas:
        raise RuntimeError("nenhum nucleo disponivel")
    ipca = mensal(sgs(IPCA, "01/01/2005")).asfreq("MS")
    a12 = {n: acum12(t) for n, t in taxas.items()}
    sa = {}
    for n, t in taxas.items():
        s, metodo = dessazonalizar_taxa(t.dropna())
        sa[n] = saar3(s)
    df12, dfsa = pd.DataFrame(a12), pd.DataFrame(sa)
    a12["Média dos núcleos"] = df12.mean(axis=1, skipna=False)
    sa["Média dos núcleos"] = dfsa.mean(axis=1, skipna=False)
    datas = [d for d in df12.index if d >= pd.Timestamp(INICIO)]
    metas = [meta_do_ano(d.year) for d in datas]
    return {
        "datas": iso(datas),
        "acum_12m": {**{n: lista(s, datas) for n, s in a12.items()}, "IPCA": lista(acum12(ipca), datas)},
        "mm3_saar": {n: lista(s, datas) for n, s in sa.items()},
        "meta": metas,
        "metodo_dessazonalizacao": metodo,
    }


# ------------------------------------------------------------------ Selic
REUNIAO_RE = re.compile(r"R(\d)/(\d{4})")
# meses aproximados das 8 reunioes do Copom (o Focus so informa "R1/2027" etc.)
MES_REUNIAO = {1: (1, 28), 2: (3, 18), 3: (5, 6), 4: (6, 17), 5: (7, 29), 6: (9, 16), 7: (11, 4), 8: (12, 9)}


def build_selic(meta_diaria):
    s = mensal(meta_diaria)
    s = s[s.index >= pd.Timestamp(INICIO)]
    # so os pontos onde a meta muda (+ o ultimo dia), para o grafico em degraus
    mudou = s[s.diff().fillna(1) != 0]
    hist = pd.concat([mudou, s.tail(1)])
    hist = hist[~hist.index.duplicated(keep="last")].sort_index()

    focus = []
    data_pesq = None
    try:
        sel = "Indicador,Data,Reuniao,Mediana,baseCalculo"
        desde = (date.today() - timedelta(days=45)).isoformat()
        try:
            linhas = olinda("ExpectativasMercadoSelic", f"Indicador eq 'Selic' and Data ge '{desde}'", sel, tries=2)
        except RuntimeError:
            linhas = olinda("ExpectativasMercadoSelic", "Indicador eq 'Selic'", sel)
            linhas = [l for l in linhas if str(l.get("Data", "")) >= desde]
        linhas = [l for l in linhas if base_ok(l) and l.get("Mediana") is not None]
        data_pesq = max(l["Data"] for l in linhas)
        hoje = [l for l in linhas if l["Data"] == data_pesq]
        ultimo_hist = hist.index[-1]
        for l in hoje:
            m = REUNIAO_RE.match(str(l["Reuniao"]))
            if not m:
                continue
            n, ano = int(m.group(1)), int(m.group(2))
            mes, dia = MES_REUNIAO.get(n, (12, 15))
            d = pd.Timestamp(ano, mes, dia)
            if d <= ultimo_hist:
                continue
            focus.append({"reuniao": f"R{n}/{ano}", "data_aprox": d.strftime("%Y-%m-%d"),
                          "mediana": round(float(l["Mediana"]), 2)})
        focus.sort(key=lambda x: x["data_aprox"])
    except Exception as e:  # noqa: BLE001
        print(f"[selic] Focus por reuniao falhou: {e}")
    return {"historico": {"datas": iso(hist.index), "valores": [round(float(v), 2) for v in hist.values]},
            "focus": focus, "data_pesquisa_focus": data_pesq}


# ---------------------------------------------------------- Taylor / juro real
def hiato_trimestral():
    linhas = get_json(f"{SIDRA}/t/1621/n1/all/v/584/p/all/c11255/90707")
    cab, dados = linhas[0], linhas[1:]
    k_per = next(k for k, v in cab.items() if k.startswith("D") and k.endswith("C") and "Trimestre" in str(v))
    pts = {}
    for r in dados:
        try:
            v = float(r["V"])
        except (TypeError, ValueError):
            continue
        p = str(r[k_per])
        pts[pd.Timestamp(int(p[:4]), (int(p[4:6]) - 1) * 3 + 1, 1)] = v
    s = pd.Series(pts).sort_index()
    from statsmodels.tsa.filters.hp_filter import hpfilter
    ciclo, tend = hpfilter(np.log(s), lamb=TAYLOR["lambda_hp"])
    return (ciclo * 100).rename("hiato")


def focus_ipca12_mensal():
    sel = "Indicador,Data,Suavizada,Mediana,baseCalculo"
    try:
        l = olinda("ExpectativasMercadoInflacao12Meses", f"Indicador eq 'IPCA' and Data ge '{INICIO}'", sel, tries=2)
    except RuntimeError:
        l = olinda("ExpectativasMercadoInflacao12Meses", "Indicador eq 'IPCA'", sel)
        l = [x for x in l if str(x.get("Data", "")) >= INICIO]
    l = [x for x in l if base_ok(x) and str(x.get("Suavizada", "S")).upper().startswith("S") and x.get("Mediana") is not None]
    if not l:
        raise RuntimeError("Focus IPCA 12m vazio")
    return media_do_mes({x["Data"][:10]: x["Mediana"] for x in l})


def build_taylor_e_juro(meta_diaria):
    selic = ultimo_do_mes(meta_diaria)
    pie = focus_ipca12_mensal()
    try:
        hq = hiato_trimestral()
        # cada mes recebe o hiato do seu trimestre; depois do ultimo trimestre, repete o ultimo
        idx = pd.date_range(hq.index.min(), selic.index.max(), freq="MS")
        hiato = hq.reindex(idx).ffill()
    except Exception as e:  # noqa: BLE001
        print(f"[taylor] hiato falhou ({e}); regra sem o termo de hiato")
        hiato = pd.Series(0.0, index=selic.index)
    datas = [d for d in selic.index if d >= pd.Timestamp(INICIO) and d in pie.index]
    meta = pd.Series({d: meta_do_ano(d.year) for d in datas})
    p = TAYLOR
    taylor = p["juro_neutro"] + pie + p["peso_inflacao"] * (pie - meta) + p["peso_hiato"] * hiato
    juro_real = ((1 + selic / 100) / (1 + pie / 100) - 1) * 100
    return (
        {"datas": iso(datas), "selic": lista(selic, datas), "taylor": lista(taylor, datas),
         "ipca_esperado_12m": lista(pie, datas), "hiato": lista(hiato, datas),
         "meta": [meta_do_ano(d.year) for d in datas], "parametros": p},
        {"datas": iso(datas), "juro_real_ex_ante": lista(juro_real, datas),
         "selic": lista(selic, datas), "ipca_esperado_12m": lista(pie, datas),
         "neutro": p["juro_neutro"], "faixa_neutro": p["faixa_neutro"]},
    )


# ------------------------------------------------------------ credito/cambio
def build_credito():
    out, datas_all = {}, set()
    for metrica, cods in CREDITO.items():
        out[metrica] = {}
        for nome, cod in cods.items():
            try:
                s = mensal(sgs(cod, "01/01/2013")).asfreq("MS")
            except Exception as e:  # noqa: BLE001
                print(f"[credito] {metrica}/{nome} falhou: {e}")
                continue
            if metrica == "concessoes":
                s = s.rolling(12).sum() / 1000  # R$ milhoes -> R$ bilhoes, soma 12m
            out[metrica][nome] = s
            datas_all |= set(s.index)
    datas = sorted(d for d in datas_all if d >= pd.Timestamp(INICIO))
    if not datas:
        raise RuntimeError("credito sem dados")
    return {"datas": iso(datas),
            **{m: {n: lista(s, datas) for n, s in v.items()} for m, v in out.items()},
            "unidades": {"concessoes": "R$ bilhões, soma em 12 meses", "taxa": "% a.a.",
                         "spread": "p.p.", "inadimplencia": "% da carteira"}}


def build_cambio():
    series = {}
    for nome, cod in CAMBIO.items():
        try:
            series[nome] = mensal(sgs(cod, "01/01/2010")).groupby(level=0).last()
        except Exception as e:  # noqa: BLE001
            print(f"[cambio] {nome} falhou: {e}")
    if not series:
        raise RuntimeError("cambio sem dados")
    datas = sorted({d for s in series.values() for d in s.index if d >= pd.Timestamp("2010-01-01")})
    return {"datas": iso(datas), "series": {n: lista(s, datas) for n, s in series.items()}}


# ------------------------------------------------------------------- main
def main():
    prev = {}
    if OUTPUT_PATH.exists():
        try:
            prev = json.loads(OUTPUT_PATH.read_text(encoding="utf-8")).get("graficos", {})
        except Exception as e:  # noqa: BLE001
            print(f"aviso: JSON anterior ilegivel ({e})")
    graficos, failed = {}, []

    def rodar(chave, fn):
        try:
            graficos[chave] = fn()
            print(f"[{chave}] OK")
        except Exception as e:  # noqa: BLE001
            print(f"[{chave}] ERRO DEFINITIVO: {e}")
            failed.append(chave)
            graficos[chave] = prev.get(chave)

    rodar("nucleos", build_nucleos)
    try:
        meta_diaria = sgs(SELIC_META, "01/01/2014", diaria=True)
    except Exception as e:  # noqa: BLE001
        print(f"[selic] SGS 432 falhou: {e}")
        meta_diaria = None
    if meta_diaria:
        rodar("selic", lambda: build_selic(meta_diaria))
        try:
            graficos["taylor"], graficos["juro_real"] = build_taylor_e_juro(meta_diaria)
            print("[taylor/juro_real] OK")
        except Exception as e:  # noqa: BLE001
            print(f"[taylor/juro_real] ERRO DEFINITIVO: {e}")
            failed += ["taylor", "juro_real"]
            graficos["taylor"], graficos["juro_real"] = prev.get("taylor"), prev.get("juro_real")
    else:
        failed += ["selic", "taylor", "juro_real"]
        for k in ("selic", "taylor", "juro_real"):
            graficos[k] = prev.get(k)
    rodar("credito", build_credito)
    rodar("cambio", build_cambio)

    payload = {"graficos": graficos, "updated_at": datetime.now(timezone.utc).isoformat(),
               "had_failure": bool(failed), "failed_keys": failed}
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Salvo em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
