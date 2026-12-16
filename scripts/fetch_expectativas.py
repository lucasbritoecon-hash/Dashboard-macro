"""
Busca as expectativas do Boletim Focus (API Olinda/BCB) para a aba
"Expectativas" e salva em data/expectativas_data.json.

    Quadro 1 - Mediana do Focus para o ano corrente e os 3 seguintes:
               IPCA, Selic (fim de ano), PIB, câmbio (fim de ano),
               resultado primário e dívida líquida do setor público.
               Para cada ano: hoje, há 1 semana e há 4 semanas (igual ao
               relatório Focus), e número de respondentes.
    Grafico 2 - Desancoragem: IPCA esperado para os próximos 12 meses
               (suavizado) e IPCA esperado para 2 e 3 anos à frente
               (ano corrente + 2 e + 3), semana a semana, contra a meta de
               3% e a banda de 1,5% a 4,5%.

Fonte: https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/aplicacao
    - ExpectativasMercadoAnuais        (Indicador, IndicadorDetalhe, Data,
      DataReferencia, Mediana, numeroRespondentes, baseCalculo)
    - ExpectativasMercadoInflacao12Meses (Indicador, Data, Suavizada,
      Mediana, baseCalculo)

baseCalculo = 0 (expectativas dos últimos 30 dias), a mesma do relatório.
Como em focus_mensal.py, baseCalculo é filtrado depois de baixar (a API
às vezes recusa esse filtro no $filter).

Os indicadores lidos daqui estão em catalogo/series.yaml (tema
"Expectativas"). Segue o padrão dos outros scripts: se algo falhar,
mantém o dado anterior.

Rodar:
    python scripts/fetch_expectativas.py
"""

import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "data" / "expectativas_data.json"

OLINDA = "https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/"
BASE_CALCULO = 0
INICIO_DESANCORAGEM = "2022-01-01"   # meta de 3% vale para os anos-calendário de 2024 em diante

# (nome no Focus, rótulo no painel, unidade, casas decimais)
INDICADORES = [
    ("IPCA", "IPCA", "% no ano", 2),
    ("Selic", "Selic (fim de ano)", "% a.a.", 2),
    ("PIB Total", "PIB", "% no ano", 2),
    ("Câmbio", "Câmbio (fim de ano)", "R$/US$", 2),
    ("Resultado primário", "Resultado primário", "% do PIB", 2),
    ("Dívida líquida do setor público", "Dívida líquida do setor público", "% do PIB", 2),
]

META = {"centro": 3.0, "piso": 1.5, "teto": 4.5,
        "nota": "Meta contínua de 3% (CMN), com tolerância de 1,5 p.p."}


def olinda(recurso, filtro, select, tries=3, wait=8):
    params = {"$filter": filtro, "$orderby": "Data desc", "$top": 100000,
              "$format": "json", "$select": select}
    last = None
    for attempt in range(1, tries + 1):
        try:
            resp = requests.get(OLINDA + recurso, params=urlencode(params, quote_via=quote), timeout=90)
            if resp.status_code >= 400:
                print(f"[{recurso}] HTTP {resp.status_code}: {resp.text[:300]}")
            resp.raise_for_status()
            return resp.json()["value"]
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[{recurso}] tentativa {attempt}/{tries} falhou: {e}")
            if attempt < tries:
                time.sleep(wait)
    raise RuntimeError(f"falha definitiva em {recurso}: {last}")


def base_ok(item):
    return item.get("baseCalculo") in (BASE_CALCULO, str(BASE_CALCULO))


def buscar_anuais(indicador, desde):
    """Linhas de ExpectativasMercadoAnuais de um indicador desde 'desde'.
    Se a API recusar o filtro por Data, tenta só por Indicador."""
    select = "Indicador,IndicadorDetalhe,Data,DataReferencia,Mediana,numeroRespondentes,baseCalculo"
    try:
        linhas = olinda("ExpectativasMercadoAnuais",
                        f"Indicador eq '{indicador}' and Data ge '{desde}'", select, tries=2)
    except RuntimeError:
        linhas = olinda("ExpectativasMercadoAnuais", f"Indicador eq '{indicador}'", select)
        linhas = [l for l in linhas if str(l.get("Data", "")) >= desde]
    linhas = [l for l in linhas if base_ok(l) and l.get("Mediana") is not None]
    # Alguns indicadores tem "IndicadorDetalhe" (ex.: câmbio/Selic "Fim do ano").
    detalhes = {l.get("IndicadorDetalhe") for l in linhas}
    if len(detalhes) > 1:
        preferido = next((d for d in detalhes if d and "fim" in d.lower()), None)
        linhas = [l for l in linhas if l.get("IndicadorDetalhe") == preferido]
        print(f"[{indicador}] IndicadorDetalhe usado: {preferido} (opções: {sorted(map(str, detalhes))})")
    if not linhas:
        raise RuntimeError(f"Focus anual sem dados para '{indicador}'")
    return linhas


def valor_em(linhas_ano, alvo):
    """Mediana da pesquisa mais recente com Data <= alvo (linhas de um ano-referência)."""
    cand = [l for l in linhas_ano if l["Data"] <= alvo]
    if not cand:
        return None, None
    l = max(cand, key=lambda x: x["Data"])
    return l["Mediana"], l.get("numeroRespondentes")


def build_quadro():
    hoje_d = date.today()
    desde = (hoje_d - timedelta(days=60)).isoformat()
    anos = [hoje_d.year + k for k in range(4)]
    linhas_saida, data_pesquisa = [], None
    falhas = []
    for nome, rotulo, unidade, casas in INDICADORES:
        try:
            linhas = buscar_anuais(nome, desde)
        except Exception as e:  # noqa: BLE001
            print(f"[quadro] {nome}: {e}")
            falhas.append(nome)
            continue
        ultima = max(l["Data"] for l in linhas)
        data_pesquisa = max(data_pesquisa or ultima, ultima)
        d_ult = date.fromisoformat(ultima[:10])
        alvos = {"hoje": ultima,
                 "ha_1_semana": (d_ult - timedelta(days=7)).isoformat(),
                 "ha_4_semanas": (d_ult - timedelta(days=28)).isoformat()}
        valores = {}
        for ano in anos:
            linhas_ano = [l for l in linhas if str(l["DataReferencia"]) == str(ano)]
            v = {}
            for chave, alvo in alvos.items():
                med, resp = valor_em(linhas_ano, alvo)
                v[chave] = round(med, casas) if med is not None else None
                if chave == "hoje":
                    v["respondentes"] = resp
            valores[str(ano)] = v
        linhas_saida.append({"indicador": nome, "rotulo": rotulo, "unidade": unidade, "valores": valores})
    if not linhas_saida:
        raise RuntimeError("nenhum indicador do Focus anual retornou dados")
    return {"data_pesquisa": data_pesquisa, "anos": [str(a) for a in anos],
            "linhas": linhas_saida, "indicadores_com_falha": falhas}


def semanal(serie):
    """{AAAA-MM-DD: v} diário -> último valor de cada semana (sexta ou o último dia útil da semana)."""
    por_semana = {}
    for d in sorted(serie):
        dd = date.fromisoformat(d[:10])
        sexta = dd - timedelta(days=dd.weekday()) + timedelta(days=4)
        chave = min(sexta, date.today())  # semana corrente: não inventa data no futuro
        por_semana[chave.isoformat()] = serie[d]
    return por_semana


def build_desancoragem():
    # IPCA próximos 12 meses (suavizado)
    sel12 = "Indicador,Data,Suavizada,Mediana,baseCalculo"
    try:
        l12 = olinda("ExpectativasMercadoInflacao12Meses",
                     f"Indicador eq 'IPCA' and Data ge '{INICIO_DESANCORAGEM}'", sel12, tries=2)
    except RuntimeError:
        l12 = olinda("ExpectativasMercadoInflacao12Meses", "Indicador eq 'IPCA'", sel12)
        l12 = [l for l in l12 if str(l.get("Data", "")) >= INICIO_DESANCORAGEM]
    l12 = [l for l in l12 if base_ok(l) and str(l.get("Suavizada", "S")).upper().startswith("S")
           and l.get("Mediana") is not None]
    ipca12 = semanal({l["Data"]: l["Mediana"] for l in l12})

    # IPCA do ano corrente + 2 e + 3, com horizonte constante
    anuais = buscar_anuais("IPCA", INICIO_DESANCORAGEM)
    por_dia = {}
    for l in anuais:
        por_dia.setdefault(l["Data"][:10], {})[str(l["DataReferencia"])] = l["Mediana"]
    t1, t2, t3 = {}, {}, {}
    for d, refs in por_dia.items():
        ano = int(d[:4])
        for k, alvo in ((1, t1), (2, t2), (3, t3)):
            if str(ano + k) in refs:
                alvo[d] = refs[str(ano + k)]
    t1, t2, t3 = semanal(t1), semanal(t2), semanal(t3)

    datas = sorted(set(ipca12) | set(t1) | set(t2) | set(t3))
    r = lambda s, d: round(s[d], 2) if d in s else None  # noqa: E731
    return {
        "datas": datas,
        "ipca_12m": [r(ipca12, d) for d in datas],
        "ipca_ano_mais_1": [r(t1, d) for d in datas],
        "ipca_ano_mais_2": [r(t2, d) for d in datas],
        "ipca_ano_mais_3": [r(t3, d) for d in datas],
        "meta": META,
    }


def main():
    previous = {}
    if OUTPUT_PATH.exists():
        try:
            previous = json.loads(OUTPUT_PATH.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"aviso: JSON anterior ilegível ({e})")
    prev = previous.get("graficos", {})

    graficos, failed = {}, []
    for chave, fn in (("quadro", build_quadro), ("desancoragem", build_desancoragem)):
        try:
            graficos[chave] = fn()
            print(f"[{chave}] OK")
        except Exception as e:  # noqa: BLE001
            print(f"[{chave}] ERRO DEFINITIVO: {e}")
            failed.append(chave)
            graficos[chave] = prev.get(chave)
    if graficos.get("quadro") and graficos["quadro"].get("indicadores_com_falha"):
        failed.append("quadro:" + ",".join(graficos["quadro"]["indicadores_com_falha"]))

    payload = {"graficos": graficos, "updated_at": datetime.now(timezone.utc).isoformat(),
               "had_failure": bool(failed), "failed_keys": failed}
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Salvo em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
