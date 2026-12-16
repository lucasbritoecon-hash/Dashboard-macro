"""
Gera data/catalogo.json a partir de catalogo/series.yaml.

Para cada serie do catalogo:
  - monta o link oficial (SGS, SIDRA ou o "link" informado no YAML);
  - le o JSON de data/ indicado em "arquivo" e descobre a data do ultimo dado
    (pelo "datas_path" do YAML ou, se nao houver, pela maior data encontrada
    no arquivo que nao passe do mes corrente) e o "updated_at" do arquivo.

O index.html le data/catalogo.json na aba "Fontes e Metodologia".
Rodar depois dos scripts de coleta:
    python scripts/build_catalogo.py
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOGO_YAML = REPO_ROOT / "catalogo" / "series.yaml"
OUTPUT_PATH = REPO_ROOT / "data" / "catalogo.json"

DATA_RE = re.compile(r"^(\d{4})-(\d{2})(-\d{2})?$")


def link_oficial(s):
    if s.get("link"):
        return s["link"]
    if s.get("sistema") == "SGS":
        return ("https://www3.bcb.gov.br/sgspub/consultarvalores/consultarValoresSeries.do"
                f"?method=consultarValores&optSelecionaSerie={s['codigo']}")
    if s.get("sistema") == "SIDRA" and s.get("tabela"):
        return f"https://sidra.ibge.gov.br/tabela/{s['tabela']}"
    return None


def api_url(s):
    if s.get("sistema") == "SGS":
        return f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{s['codigo']}/dados/ultimos/12?formato=json"
    return None


def resolver(obj, caminho):
    for parte in caminho.split("."):
        if not isinstance(obj, dict) or parte not in obj:
            return None
        obj = obj[parte]
    return obj


def normalizar_data(d):
    """Converte os formatos usados nos JSON para algo ordenavel."""
    if isinstance(d, dict):
        d = d.get("data")
    if isinstance(d, int):
        return str(d)
    if not isinstance(d, str):
        return None
    m = re.match(r"^(\d{2})/(\d{2})/(\d{4})$", d)  # dd/mm/aaaa (SGS)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    return d


def ultimo_por_caminho(conteudo, datas_path, valores_path, limite):
    datas = resolver(conteudo, datas_path)
    if not isinstance(datas, list):
        return None
    valores = resolver(conteudo, valores_path) if valores_path else None
    candidatas = []
    for i, d in enumerate(datas):
        if isinstance(d, dict) and d.get("valor") is None:
            continue
        if isinstance(valores, list) and (i >= len(valores) or valores[i] is None):
            continue
        n = normalizar_data(d)
        if n and n[:7] <= limite:
            candidatas.append(n)
    if not candidatas:
        return None
    # ordena trimestres "2026-I" corretamente
    romanos = {"I": 1, "II": 2, "III": 3, "IV": 4}
    def chave(x):
        m = re.match(r"^(\d{4})-(I|II|III|IV)$", x)
        return (x[:4], romanos[m.group(2)]) if m else (x, 0)
    return max(candidatas, key=chave)


def maior_data(obj, limite):
    """Maior string de data (AAAA-MM ou AAAA-MM-DD) no JSON, ate 'limite'."""
    achadas = []

    def andar(o):
        if isinstance(o, dict):
            for v in o.values():
                andar(v)
        elif isinstance(o, list):
            for v in o:
                andar(v)
        elif isinstance(o, str) and DATA_RE.match(o) and o[:7] <= limite:
            achadas.append(o)

    andar(obj)
    return max(achadas) if achadas else None


def main():
    with open(CATALOGO_YAML, "r", encoding="utf-8") as f:
        series = yaml.safe_load(f)["series"]

    limite = datetime.now().strftime("%Y-%m")
    cache = {}
    saida = []
    for s in series:
        arq = s.get("arquivo")
        conteudo = None
        if arq:
            if arq not in cache:
                p = REPO_ROOT / arq
                try:
                    cache[arq] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
                except Exception as e:  # noqa: BLE001
                    print(f"aviso: {arq} ilegivel ({e})")
                    cache[arq] = None
            conteudo = cache[arq]

        ultimo = None
        atualizado = None
        if conteudo is not None:
            if s.get("datas_path"):
                ultimo = ultimo_por_caminho(conteudo, s["datas_path"], s.get("valores_path"), limite)
            if ultimo is None:
                ultimo = maior_data(conteudo, limite)
            if isinstance(conteudo, dict):
                atualizado = conteudo.get("updated_at")

        item = {k: s.get(k) for k in ("id", "nome", "tema", "fonte", "sistema", "codigo",
                                      "frequencia", "unidade", "transformacao", "arquivo")}
        item["codigo"] = str(item["codigo"]) if item["codigo"] is not None else None
        item.update({"link": link_oficial(s), "api": api_url(s),
                     "ultimo_dado": ultimo, "arquivo_atualizado_em": atualizado})
        saida.append(item)

    payload = {"updated_at": datetime.now(timezone.utc).isoformat(), "series": saida}
    OUTPUT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(saida)} series salvas em {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
