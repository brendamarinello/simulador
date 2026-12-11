"""Atualiza as cotações do Simulador de Investimentos.

Roda todo dia útil pelo GitHub Actions. Busca os fechamentos no Yahoo Finance
e as taxas no Banco Central e troca só o bloco de dados do index.html.
Se um número não vier, o valor anterior fica como está.
"""
import json, re, sys, time, urllib.request
from datetime import datetime, timezone, timedelta

ARQ = "index.html"
BRT = timezone(timedelta(hours=-3))
UA = {"User-Agent": "Mozilla/5.0 (simulador-investimentos)"}

# ticker do app -> ticker no Yahoo
YH = {
    "ITUB4": "ITUB4.SA", "PETR4": "PETR4.SA", "PETR3": "PETR3.SA", "VALE3": "VALE3.SA",
    "BBDC4": "BBDC4.SA", "ITSA4": "ITSA4.SA", "ABEV3": "ABEV3.SA",
    "MXRF11": "MXRF11.SA", "HGLG11": "HGLG11.SA", "BTLG11": "BTLG11.SA", "XPML11": "XPML11.SA",
    "KNCR11": "KNCR11.SA", "KNIP11": "KNIP11.SA",
    "IVVB11": "IVVB11.SA", "BOVA11": "BOVA11.SA", "AAPL": "AAPL", "MSFT": "MSFT", "NVDA": "NVDA",
    "BTC": "BTC-USD",
}


def get(url, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode())
        except Exception as e:  # noqa: BLE001
            print("falhou", url, e, file=sys.stderr)
            time.sleep(3 * (i + 1))
    return None


def yahoo(sym, divs=False):
    """Retorna (preço, variação % do dia, data dd/mm, último dividendo e data) ou None."""
    qs = "?range=3mo&interval=1d&events=div" if divs else "?range=10d&interval=1d"
    d = None
    for host in ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com"):
        d = get(host + "/v8/finance/chart/" + urllib.request.quote(sym) + qs, tries=2)
        if d:
            break
    try:
        r = d["chart"]["result"][0]
        ts = r["timestamp"]
        cl = r["indicators"]["quote"][0]["close"]
        pts = [(t, c) for t, c in zip(ts, cl) if c is not None]
        (t1, c1), (_, c0) = pts[-1], pts[-2]
        out = {
            "p": round(c1, 4 if c1 < 20 else 2),
            "v": round((c1 / c0 - 1) * 100, 2),
            "ref": datetime.fromtimestamp(t1, BRT).strftime("%d/%m"),
        }
        if divs:
            ev = (r.get("events") or {}).get("dividends") or {}
            if ev:
                last = max(ev.values(), key=lambda x: x["date"])
                idade = (time.time() - last["date"]) / 86400
                if idade <= 40:
                    out["rend"] = round(last["amount"], 4)
        return out
    except Exception as e:  # noqa: BLE001
        print("sem dados", sym, e, file=sys.stderr)
        return None


def bcb(serie):
    d = get(f"https://api.bcb.gov.br/dados/serie/bcdata.sgs.{serie}/dados/ultimos/1?formato=json")
    try:
        return float(d[-1]["valor"])
    except Exception:  # noqa: BLE001
        return None


def main():
    html = open(ARQ, encoding="utf-8").read()
    m = re.search(r'(<script id="dados" type="application/json">)(.*?)(</script>)', html, re.S)
    if not m:
        sys.exit("bloco de dados não encontrado")
    dados = json.loads(m.group(2))
    mud = 0

    # mercado
    mk = dados["mercado"]
    for chave, sym in (("ibov", "^BVSP"), ("sp500", "^GSPC")):
        q = yahoo(sym)
        if q:
            mk[chave] = round(q["p"], 2) if chave == "sp500" else int(round(q["p"]))
            mk[chave + "Var" if chave == "ibov" else "spVar"] = q["v"]
            mud += 1
    usd = yahoo("BRL=X")
    if usd:
        mk["dolar"] = round(usd["p"], 4)
        mud += 1
    selic, cdi = bcb(432), bcb(4389)
    if selic:
        mk["selic"] = selic
    if cdi:
        mk["cdi"] = cdi

    # ações e FIIs
    for grupo in ("acoes", "fiis"):
        for a in dados[grupo]:
            q = yahoo(YH[a["t"]], divs=(grupo == "fiis"))
            if not q:
                continue
            a["p"], a["ref"] = q["p"], q["ref"]
            if grupo == "acoes":
                a["v"] = q["v"]
            elif "rend" in q:
                a["rend"], a["rendReal"] = q["rend"], True
            mud += 1

    # exterior, dólar e ouro
    ouro = yahoo("GC=F")
    for a in dados["exterior"]:
        if a["t"] == "USD":
            if usd:
                a["p"], a["ref"] = round(usd["p"], 4), usd["ref"]
            continue
        if a["t"] == "OURO":
            if ouro and usd:
                a["p"], a["ref"] = round(ouro["p"] * usd["p"] / 31.1035, 2), ouro["ref"]
            continue
        q = yahoo(YH[a["t"]])
        if not q:
            continue
        a["p"], a["ref"] = q["p"], q["ref"]
        if "v" in a:
            a["v"] = q["v"]
        mud += 1

    if mud == 0:
        sys.exit("nenhuma cotação veio; nada foi alterado")
    dados["atualizado"] = datetime.now(BRT).strftime("%d/%m/%Y")

    # escreve no mesmo formato (um item por linha)
    def linha(x):
        return json.dumps(x, ensure_ascii=False, separators=(",", ":"))
    txt = "\n{" + f'"atualizado":{linha(dados["atualizado"])},\n"mercado":{linha(dados["mercado"])}'
    for g in ("acoes", "fiis", "exterior"):
        txt += f',\n"{g}":[\n' + ",\n".join(linha(a) for a in dados[g]) + "]"
    txt += "}\n"
    json.loads(txt)  # garante JSON válido
    html = html[: m.start(2)] + txt + html[m.end(2):]
    open(ARQ, "w", encoding="utf-8").write(html)
    print(f"ok: {mud} cotações atualizadas em {dados['atualizado']}")


if __name__ == "__main__":
    main()
