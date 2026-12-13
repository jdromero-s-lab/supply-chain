"""Descarga precios de Azure Container Apps (Consumption) de la Azure Retail Prices API (pública, sin auth).

Los precios NO se hardcodean: se consultan por región y se guardan con el nombre exacto del medidor,
para poder auditar de dónde sale cada número. Uso: python pricing.py --region eastus2 --out pricing.json
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

API = "https://prices.azure.com/api/retail/prices"

# clave del modelo -> (fragmento de meterName en minúsculas, unidad esperada en minúsculas)
WANTED = {
    "vcpu_active": ("standard vcpu active usage", "second"),
    "mem_active": ("standard memory active usage", "second"),
    "vcpu_idle": ("standard vcpu idle usage", "second"),
    "mem_idle": ("standard memory idle usage", "second"),
    "requests_per_million": ("standard requests", "1m"),
}


def fetch(region: str) -> list[dict]:
    flt = f"serviceName eq 'Azure Container Apps' and armRegionName eq '{region}' and priceType eq 'Consumption'"
    url = f"{API}?{urllib.parse.urlencode({'$filter': flt})}"
    items: list[dict] = []
    while url:
        with urllib.request.urlopen(url, timeout=30) as r:
            page = json.load(r)
        items += page.get("Items", [])
        url = page.get("NextPageLink")
    return items


def select(items: list[dict]) -> dict:
    meters = {}
    for key, (name_frag, unit_frag) in WANTED.items():
        cands = [i for i in items if name_frag in i["meterName"].lower()
                 and unit_frag in i["unitOfMeasure"].lower() and i["unitPrice"] > 0]
        if not cands:
            # algunos medidores son gratis o no existen en la región: se registra explícitamente
            cands = [i for i in items if name_frag in i["meterName"].lower()
                     and unit_frag in i["unitOfMeasure"].lower()]
        if not cands:
            raise SystemExit(f"no se encontró el medidor '{name_frag}' ({unit_frag}); revisar WANTED")
        c = sorted(cands, key=lambda i: i["unitPrice"], reverse=True)[0]
        meters[key] = {"meterName": c["meterName"], "unitOfMeasure": c["unitOfMeasure"],
                       "unitPrice": c["unitPrice"], "currency": c["currencyCode"], "skuName": c.get("skuName")}
    return meters


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="eastus2")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    meters = select(fetch(a.region))
    doc = {"source": API, "region": a.region, "fetchedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "note": "Consumption plan, precio sin tier gratuito mensual (180k vCPU-s, 360k GiB-s, 2M req).",
           "meters": meters}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2)
    print(json.dumps(meters, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
