"""
Dados novos da aba "Atividade" -> data/atividade_extra_data.json

    Grafico A - Contribuicao para o crescimento do PIB (trimestre contra o
                mesmo trimestre do ano anterior), em p.p.:
                  - pela demanda: consumo das familias, consumo do governo,
                    FBCF, exportacoes, importacoes (sinal negativo) e
                    variacao de estoques + discrepancia (residuo);
                  - pela oferta: agropecuaria, industria, servicos e
                    impostos liquidos sobre produtos (+ residuo).
    Grafico B - Atividade mensal: IBC-Br (BCB) e as pesquisas mensais do
                IBGE (industria PIM-PF, varejo PMC e servicos PMS), indices
                com ajuste sazonal rebaseados para 2022 = 100, variacao no
                mes (dessazonalizada) e acumulada em 12 meses.

Fontes (codigos conferidos na API em dez/2026):
    SIDRA 1846  v585   PIB e componentes a precos correntes (R$ milhoes)
    SIDRA 6612  v9318  PIB e componentes, valores encadeados a precos de 1995
        c11255: 90687 agro, 90691 industria, 90696 servicos, 90706 impostos,
                90707 PIB, 93404 familias, 93405 governo, 93406 FBCF,
                93407 exportacao, 93408 importacao
    SGS 24363  IBC-Br sem ajuste;  SGS 24364  IBC-Br com ajuste sazonal
    SIDRA 8888 PIM-PF  (c544/129314 industria geral): v12607 indice dessaz,
               v11601 var m/m-1 dessaz, v11604 var acum 12m
    SIDRA 8880 PMC varejo (c11046/56734 volume): v7170, v11708, v11711
    SIDRA 5906 PMS servicos (c11046/56726 volume): v7168, v11623, v11626

Metodo da contribuicao: contrib_i(t) = peso nominal_i(t-4) x crescimento real
do volume_i entre t-4 e t (x100, em p.p.); importacao entra com sinal
negativo. O peso e a participacao do componente no PIB a precos correntes no
mesmo trimestre do ano anterior. O residuo (PIB - soma) fica como "Estoques e
discrepancia" (demanda) e "Discrepancia" (oferta).

Rodar:
    python scripts/fetch_atividade_extra.py
"""

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "data" / "atividade_extra_data.json"
SIDRA = "https://apisidra.ibge.gov.br/values"
SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{codigo}/dados"
INICIO_MENSAL = "2015-01-01"
INICIO_TRIMESTRAL = "2015-01-01"

DEMANDA = [("Consumo das famílias", 93404, 1), ("Consumo do governo", 93405, 1),
           ("FBCF", 93406, 1), ("Exportações", 93407, 1), ("Importações", 93408, -1)]
OFERTA = [("Agropecuária", 90687, 1), ("Indústria", 90691, 1),
          ("Serviços", 90696, 1), ("Impostos líquidos", 90706, 1)]
PIB = 90707

MENSAIS = {
    # rotulo: (tabela, classificacao, categoria, v_indice_dessaz, v_mm, v_12m)
    "Indústria (PIM-PF)": (8888, 544, 129314, 12607, 11601, 11604),
    "Varejo (PMC)": (8880, 11046, 56734, 7170, 11708, 11711),
    "Serviços (PMS)": (5906, 11046, 56726, 7168, 11623, 11626),
}


# ------------------------------------------------------------------ HTTP
def get_json(url, params=None, tries=3, wait=8, timeout=60):
    last = None
    for attempt in range(1, tries + 1):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[{url[:80]}] tentativa {attempt}/{tries} falhou: {e}")
            if attempt < tries:
                time.sleep(wait)
    raise RuntimeError(f"falha definitiva em {url}: {last}")


def sidra(caminho):
    """Linhas do SIDRA como dicts com chaves 'var', 'per', 'cls', 'v' (usa o cabecalho)."""
    linhas = get_json(SIDRA + caminho)
    cab, dados = linhas[0], linhas[1:]

    def achar(*trechos):
        for k, v in cab.items():
            if k.startswith("D") and k.endswith("C") and any(t.lower() in str(v).lower() for t in trechos):
                return k
        return None

    k_var, k_per = achar("Variável"), achar("Mês", "Trimestre")
    k_cls = next((k for k in sorted(cab) if k.startswith("D") and k.endswith("C")
                  and k not in (k_var, k_per) and "brasil" not in str(cab[k]).lower()), None)
    out = []
    for row in dados:
        try:
            v = float(row["V"])
        except (TypeError, ValueError):
            continue
        out.append({"var": str(row[k_var]), "per": str(row[k_per]),
                    "cls": str(row[k_cls]) if k_cls else None, "v": v})
    if not out:
        raise RuntimeError(f"SIDRA sem dados: {caminho}")
    return out


def per_para_data(per):
    """'202610' (mes) -> '2026-10-01'; '202603' (trimestre 3) idem para trimestre."""
    return f"{per[:4]}-{per[4:6]}-01"


def tri_para_data(per):
    ano, t = int(per[:4]), int(per[4:6])
    return f"{ano:04d}-{(t - 1) * 3 + 1:02d}-01"


def somar_meses(d, n):
    total = int(d[:4]) * 12 + int(d[5:7]) - 1 + n
    return f"{total // 12:04d}-{total % 12 + 1:02d}-01"


# ---------------------------------------------------- contribuicoes PIB
def build_contribuicoes():
    codigos = ",".join(str(c) for _, c, _ in DEMANDA + OFERTA) + f",{PIB}"
    nominal_rows = sidra(f"/t/1846/n1/all/v/585/p/all/c11255/{codigos}")
    volume_rows = sidra(f"/t/6612/n1/all/v/9318/p/all/c11255/{codigos}")
    nom, vol = {}, {}
    for r in nominal_rows:
        nom.setdefault(int(r["cls"]), {})[tri_para_data(r["per"])] = r["v"]
    for r in volume_rows:
        vol.setdefault(int(r["cls"]), {})[tri_para_data(r["per"])] = r["v"]

    datas = sorted(d for d in vol.get(PIB, {}) if d >= INICIO_TRIMESTRAL)
    pib_yoy, dem, ofe = [], {n: [] for n, _, _ in DEMANDA}, {n: [] for n, _, _ in OFERTA}
    dem_res, ofe_res, datas_ok = [], [], []
    for d in datas:
        d4 = somar_meses(d, -12)
        try:
            g_pib = vol[PIB][d] / vol[PIB][d4] - 1
            pib_nom_ant = nom[PIB][d4]
        except KeyError:
            continue

        def contrib(lista):
            out = {}
            for nome, c, sinal in lista:
                try:
                    peso = nom[c][d4] / pib_nom_ant
                    g = vol[c][d] / vol[c][d4] - 1
                    out[nome] = sinal * peso * g * 100
                except KeyError:
                    out[nome] = None
            return out

        cd, co = contrib(DEMANDA), contrib(OFERTA)
        datas_ok.append(d)
        pib_yoy.append(round(g_pib * 100, 2))
        for nome in dem:
            dem[nome].append(None if cd[nome] is None else round(cd[nome], 2))
        for nome in ofe:
            ofe[nome].append(None if co[nome] is None else round(co[nome], 2))
        soma_d = sum(v for v in cd.values() if v is not None)
        soma_o = sum(v for v in co.values() if v is not None)
        dem_res.append(round(g_pib * 100 - soma_d, 2))
        ofe_res.append(round(g_pib * 100 - soma_o, 2))

    if not datas_ok:
        raise RuntimeError("sem trimestres com dados completos para a contribuicao")
    dem["Estoques e discrepância"] = dem_res
    ofe["Discrepância"] = ofe_res
    return {"datas": datas_ok, "pib_yoy": pib_yoy, "demanda": dem, "oferta": ofe}


# ------------------------------------------------------- mensal
def fetch_sgs(codigo):
    params = {"formato": "json", "dataInicial": "01/01/2013",
              "dataFinal": datetime.now().strftime("%d/%m/%Y")}
    raw = get_json(SGS.format(codigo=codigo), params=params, timeout=30)
    out = {}
    for it in raw:
        if it.get("valor") in (None, ""):
            continue
        dd, mm, aa = it["data"].split("/")
        out[f"{aa}-{mm}-01"] = float(str(it["valor"]).replace(",", "."))
    if not out:
        raise RuntimeError(f"SGS {codigo} vazio")
    return out


def rebase_2022(serie):
    base = [v for d, v in serie.items() if d.startswith("2022-")]
    if len(base) != 12:
        return serie
    m = sum(base) / 12
    return {d: v / m * 100 for d, v in serie.items()}


def build_ibcbr():
    dessaz = fetch_sgs(24364)
    nsa = fetch_sgs(24363)
    idx = rebase_2022(dessaz)
    mm, a12 = {}, {}
    for d in dessaz:
        p = somar_meses(d, -1)
        if p in dessaz:
            mm[d] = (dessaz[d] / dessaz[p] - 1) * 100
        jan = [somar_meses(d, -k) for k in range(12)]
        ant = [somar_meses(d, -k - 12) for k in range(12)]
        if all(x in nsa for x in jan + ant):
            a12[d] = (sum(nsa[x] for x in jan) / sum(nsa[x] for x in ant) - 1) * 100
    return idx, mm, a12


def build_pesquisa(tabela, cls, cat, v_idx, v_mm, v_12):
    rows = sidra(f"/t/{tabela}/n1/all/v/{v_idx},{v_mm},{v_12}/p/all/c{cls}/{cat}")
    s = {str(v_idx): {}, str(v_mm): {}, str(v_12): {}}
    for r in rows:
        if r["var"] in s:
            s[r["var"]][per_para_data(r["per"])] = r["v"]
    return rebase_2022(s[str(v_idx)]), s[str(v_mm)], s[str(v_12)]


def build_mensal():
    series, falhas = {}, []
    try:
        series["IBC-Br"] = build_ibcbr()
    except Exception as e:  # noqa: BLE001
        print(f"[mensal] IBC-Br falhou: {e}")
        falhas.append("IBC-Br")
    for rotulo, args in MENSAIS.items():
        try:
            series[rotulo] = build_pesquisa(*args)
        except Exception as e:  # noqa: BLE001
            print(f"[mensal] {rotulo} falhou: {e}")
            falhas.append(rotulo)
    if not series:
        raise RuntimeError("nenhuma serie mensal disponivel")
    todas = sorted({d for idx, _, _ in series.values() for d in idx if d >= INICIO_MENSAL})
    r = lambda dic, d: round(dic[d], 2) if d in dic else None  # noqa: E731
    out = {"datas": todas, "indice": {}, "var_mm": {}, "var_12m": {}, "ultimo": {}, "falhas": falhas}
    for nome, (idx, mm, a12) in series.items():
        out["indice"][nome] = [r(idx, d) for d in todas]
        out["var_mm"][nome] = [r(mm, d) for d in todas]
        out["var_12m"][nome] = [r(a12, d) for d in todas]
        ult = max(idx) if idx else None
        out["ultimo"][nome] = {"data": ult, "var_mm": r(mm, ult) if ult else None,
                               "var_12m": r(a12, ult) if ult else None}
    return out


# ------------------------------------------------------------------ main
def main():
    prev = {}
    if OUTPUT_PATH.exists():
        try:
            prev = json.loads(OUTPUT_PATH.read_text(encoding="utf-8")).get("graficos", {})
        except Exception as e:  # noqa: BLE001
            print(f"aviso: JSON anterior ilegivel ({e})")
    graficos, failed = {}, []
    for chave, fn in (("contribuicoes", build_contribuicoes), ("mensal", build_mensal)):
        try:
            graficos[chave] = fn()
            print(f"[{chave}] OK")
        except Exception as e:  # noqa: BLE001
            print(f"[{chave}] ERRO DEFINITIVO: {e}")
            failed.append(chave)
            graficos[chave] = prev.get(chave)
    m = graficos.get("mensal") or {}
    if m.get("falhas"):
        failed.append("mensal:" + ",".join(m["falhas"]))
    payload = {"graficos": graficos, "updated_at": datetime.now(timezone.utc).isoformat(),
               "had_failure": bool(failed), "failed_keys": failed}
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Salvo em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
