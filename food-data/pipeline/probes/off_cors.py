#!/usr/bin/env python3
"""Probe P2: Open Food Facts from a browser origin (PLAN-WEB 5.2, 8 P2, amendment G).

Questions:
  * Does production OFF answer the product API with `Access-Control-Allow-Origin` (`*` or our origin)
    on 200 AND 404, for the origin https://weijulian.github.io?
  * Is the CORS preflight for the header `X-User-Agent` answered (2xx, header allowed)?
  * What shapes does `/api/v3.4/product/{code}` return (legacy `nutriments`, `schema_version`), also
    for a product modified after 2025? What do `/api/v3/` and `/api/v3.5/` return (new `nutrition`)?
  * UPC-E: is the product found under the 8-digit code, the expanded 12-digit UPC-A or its 13-digit
    form?

Records at most 10 product responses as fixtures (ODbL, © Open Food Facts contributors). Requests are
spaced 5 s apart (OFF allows 15 product reads/min/IP; search 10/min) and identify the app with the
project contact (no personal data).

    python -I food-data/pipeline/probes/off_cors.py --out probe-out/p2
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from gtin_util import expand_upce, gs1_valid  # noqa: E402

BASE = "https://world.openfoodfacts.org"
ORIGIN = "https://weijulian.github.io"
CONTACT = "https://github.com/Weijulian/trainhard-web/issues"
APP_VERSION = "1.0.0"
UA = f"TrainHard/{APP_VERSION} ({CONTACT})"
FIELDS_V34 = (
    "code,product_name,product_name_de,brands,quantity,product_quantity,product_quantity_unit,serving_size,"
    "serving_quantity,nutriments,nutrition_data_per,nutrition_data_prepared_per,no_nutrition_data,lang,"
    "last_modified_t,schema_version"
)
FIELDS_V35 = FIELDS_V34 + ",nutrition"
SPACING = 5.0
MAX_FIXTURES = 10
CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-max-age",
    "access-control-expose-headers",
    "access-control-allow-credentials",
    "vary",
    "content-type",
    "cache-control",
    "server",
    "retry-after",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
)
# Well-known products (production data): legacy + recently modified, an Austrian EAN-8, a drink.
KNOWN = [
    ("nutella", "3017620422003"),
    ("coca-cola-dose", "5449000000996"),
    ("red-bull-ean8-at", "90162602"),
]
# Fallbacks if the search API finds nothing.
FALLBACK_LIDL_8 = ["20047238", "20005733", "20145483", "20916927"]
FALLBACK_UPCE = ["04963406", "01264505"]
UNKNOWN = "9001234567896"  # valid check digit, Austrian prefix, expected unknown


class Req:
    last = 0.0

    @classmethod
    def wait(cls) -> None:
        d = time.monotonic() - cls.last
        if d < SPACING:
            time.sleep(SPACING - d)
        cls.last = time.monotonic()


def http(method: str, url: str, headers: dict[str, str], timeout: int = 30) -> dict:
    Req.wait()
    req = urllib.request.Request(url, method=method, headers=headers)
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            status, hdrs, body = r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        status, hdrs, body = e.code, e.headers, e.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"method": method, "url": url, "error": repr(e), "ms": int((time.monotonic() - t0) * 1000)}
    h = {k.lower(): v for k, v in hdrs.items()}
    return {
        "method": method,
        "url": url,
        "status": status,
        "ms": int((time.monotonic() - t0) * 1000),
        "headers": {k: h.get(k) for k in CORS_HEADERS if h.get(k) is not None},
        "all_header_names": sorted(h),
        "bytes": len(body),
        "_body": body,
    }


def product_url(version: str, code: str, fields: str) -> str:
    q = urllib.parse.urlencode({"fields": fields, "lc": "de", "cc": "at", "app_name": "TrainHard", "app_version": APP_VERSION})
    return f"{BASE}/api/{version}/product/{code}?{q}"


def browser_headers(with_x_ua: bool) -> dict[str, str]:
    h = {"Origin": ORIGIN, "Accept": "application/json", "User-Agent": UA}
    if with_x_ua:
        h["X-User-Agent"] = UA
    return h


def summarize_product(body: bytes) -> dict:
    try:
        j = json.loads(body)
    except ValueError:
        return {"json": False, "head": body[:120].decode("utf-8", "replace")}
    s: dict = {"json": True, "status": j.get("status"), "result_id": (j.get("result") or {}).get("id")}
    p = j.get("product") or {}
    if p:
        n = p.get("nutriments") or {}
        s.update(
            {
                "code": p.get("code") or j.get("code"),
                "product_name": p.get("product_name"),
                "schema_version": p.get("schema_version"),
                "last_modified_t": p.get("last_modified_t"),
                "last_modified": time.strftime("%Y-%m-%d", time.gmtime(p["last_modified_t"])) if isinstance(p.get("last_modified_t"), int) else None,
                "nutrition_data_per": p.get("nutrition_data_per"),
                "nutriments_type": type(n).__name__,
                "nutriments_keys": len(n) if isinstance(n, dict) else None,
                "legacy_keys_sample": sorted(k for k in n if k.endswith("_100g"))[:12] if isinstance(n, dict) else None,
                "energy_kcal_100g": n.get("energy-kcal_100g") if isinstance(n, dict) else None,
                "has_nutrition": "nutrition" in p,
                "nutrition_keys": sorted((p.get("nutrition") or {}).keys()) if isinstance(p.get("nutrition"), dict) else None,
                "has_aggregated_set": isinstance(p.get("nutrition"), dict) and "aggregated_set" in p["nutrition"],
            }
        )
    else:
        s["errors"] = j.get("errors")
    return s


def search_codes(params: dict, want) -> tuple[dict, list[str]]:
    q = urllib.parse.urlencode({**params, "fields": "code,product_name,last_modified_t", "page_size": 200})
    r = http("GET", f"{BASE}/api/v2/search?{q}", {"User-Agent": UA, "Accept": "application/json"}, timeout=60)
    codes: list[str] = []
    try:
        for prod in json.loads(r.get("_body") or b"{}").get("products", []):
            c = str(prod.get("code") or "")
            if want(c):
                codes.append(c)
    except ValueError:
        pass
    return r, codes


def is_upce(code: str) -> bool:
    if len(code) != 8 or code[0] not in "01" or not code.isdigit():
        return False
    a = expand_upce(code)
    return a is not None and gs1_valid(a)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    out = Path(a.out)
    (out / "fixtures").mkdir(parents=True, exist_ok=True)
    log: list[dict] = []
    fixtures: list[str] = []

    def record(label: str, r: dict, fixture: bool) -> dict:
        body = r.pop("_body", b"")
        entry = {"label": label, **r}
        if body and "error" not in r:
            entry["summary"] = summarize_product(body) if "/product/" in r["url"] or "/search" in r["url"] else None
            if fixture and len(fixtures) < MAX_FIXTURES and entry["summary"] and entry["summary"].get("json"):
                name = f"{len(fixtures) + 1:02d}-{label}.json"
                (out / "fixtures" / name).write_bytes(body)
                fixtures.append(name)
                entry["fixture"] = name
        log.append(entry)
        status = r.get("status", r.get("error"))
        print(f"{label:28} {r['method']:7} {status}  ACAO={r.get('headers', {}).get('access-control-allow-origin')}  {r.get('ms')} ms")
        return entry

    nutella = KNOWN[0][1]
    # 1. preflight for the header the web app sends
    record(
        "preflight-x-user-agent",
        http(
            "OPTIONS",
            product_url("v3.4", nutella, FIELDS_V34),
            {
                "Origin": ORIGIN,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-user-agent",
                "User-Agent": UA,
            },
        ),
        False,
    )
    # 2. discovery (search API, two requests, one-off)
    r, lidl = search_codes({"countries_tags_en": "austria", "brands_tags": "milbona"}, lambda c: len(c) == 8 and c.startswith("2"))
    record("search-lidl-8digit", r, False)
    if not lidl:
        r, lidl = search_codes({"countries_tags_en": "austria", "stores_tags": "lidl"}, lambda c: len(c) == 8 and c.startswith("2"))
        record("search-lidl-store-8digit", r, False)
    r, upce = search_codes({"countries_tags_en": "united-states", "sort_by": "unique_scans_n"}, is_upce)
    record("search-upce", r, False)
    lidl_codes = (lidl[:1] or []) + [c for c in FALLBACK_LIDL_8 if c not in lidl][: 0 if lidl else 2]
    upce_code = (upce or FALLBACK_UPCE)[0]

    # 3. product reads, v3.4 (the pinned API), with Origin and X-User-Agent (what the web app sends)
    for label, code in KNOWN:
        record(f"v3.4-{label}", http("GET", product_url("v3.4", code, FIELDS_V34), browser_headers(True)), True)
    for code in lidl_codes:
        e = record(f"v3.4-lidl-8digit-{code}", http("GET", product_url("v3.4", code, FIELDS_V34), browser_headers(True)), True)
        if (e.get("summary") or {}).get("status") == "success":
            break
    upca = expand_upce(upce_code) or ""
    for label, code in (("upce-8", upce_code), ("upce-as-upca-12", upca), ("upce-as-ean-13", "0" + upca)):
        if code:
            record(f"v3.4-{label}-{code}", http("GET", product_url("v3.4", code, FIELDS_V34), browser_headers(True)), True)
    record(f"v3.4-unknown-{UNKNOWN}", http("GET", product_url("v3.4", UNKNOWN, FIELDS_V34), browser_headers(True)), True)
    # 4. the other nutrient shape: v3 (current default) and v3.5 with `nutrition`
    record("v3-nutella", http("GET", product_url("v3", nutella, FIELDS_V35), browser_headers(True)), True)
    record("v3.5-nutella", http("GET", product_url("v3.5", nutella, FIELDS_V35), browser_headers(True)), True)
    # 5. simple GET without X-User-Agent (the fallback of amendment G; no preflight needed)
    record("simple-get-coca-cola", http("GET", product_url("v3.4", KNOWN[1][1], FIELDS_V34), browser_headers(False)), False)

    # evaluation
    def acao_ok(e: dict) -> bool:
        v = (e.get("headers") or {}).get("access-control-allow-origin")
        return v in ("*", ORIGIN)

    pre = log[0]
    allow_h = ((pre.get("headers") or {}).get("access-control-allow-headers") or "").lower()
    products = [e for e in log if e["label"].startswith(("v3", "simple"))]
    ok_200 = [e for e in products if e.get("status") == 200]
    ok_404 = [e for e in products if e.get("status") == 404]
    v34 = [e for e in products if e["label"].startswith("v3.4") and (e.get("summary") or {}).get("status") == "success"]
    after_2025 = [e for e in v34 if ((e.get("summary") or {}).get("last_modified_t") or 0) >= 1735689600]
    verdict = {
        "preflight_2xx": isinstance(pre.get("status"), int) and 200 <= pre["status"] < 300,
        "preflight_allows_x_user_agent": "x-user-agent" in allow_h or allow_h.strip() == "*",
        "preflight_acao": (pre.get("headers") or {}).get("access-control-allow-origin"),
        "acao_on_all_200": bool(ok_200) and all(acao_ok(e) for e in ok_200),
        "acao_on_404": bool(ok_404) and all(acao_ok(e) for e in ok_404),
        "v34_products_found": len(v34),
        "v34_all_legacy_nutriments": bool(v34) and all((e["summary"] or {}).get("nutriments_type") == "dict" for e in v34),
        "v34_schema_versions": sorted({str((e["summary"] or {}).get("schema_version")) for e in v34}),
        "v34_modified_after_2025": [(e["summary"]["code"], e["summary"]["last_modified"], e["summary"]["schema_version"]) for e in after_2025],
        "upce": {"code": upce_code, "expanded": upca, "from_search": bool(upce)},
        "lidl_8digit": {"tried": lidl_codes, "from_search": bool(lidl)},
        "fixtures": fixtures,
    }
    verdict["pass"] = bool(
        verdict["acao_on_all_200"] and verdict["acao_on_404"] and verdict["v34_all_legacy_nutriments"]
    )
    verdict["preflight_pass"] = bool(verdict["preflight_2xx"] and verdict["preflight_allows_x_user_agent"])
    (out / "p2-off-cors.json").write_text(json.dumps({"verdict": verdict, "requests": log}, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    md = ["# P2 – Open Food Facts aus dem Browser (CORS)", "", f"Origin `{ORIGIN}`, User-Agent/X-User-Agent `{UA}`, Abstand {SPACING} s.", ""]
    md += [f"- **Ergebnis:** {'PASS' if verdict['pass'] else 'FAIL'} (ACAO auf 200 und 404, v3.4 liefert `nutriments`)",
           f"- **Preflight X-User-Agent:** {'PASS' if verdict['preflight_pass'] else 'FAIL'} – Status {pre.get('status')}, allow-headers `{allow_h}`, ACAO `{verdict['preflight_acao']}`",
           f"- v3.4 Produkte gefunden: {verdict['v34_products_found']}, schema_version {', '.join(verdict['v34_schema_versions'])}",
           f"- nach 2025 geändert: {verdict['v34_modified_after_2025']}",
           f"- UPC-E: {verdict['upce']}", f"- Lidl 8-stellig: {verdict['lidl_8digit']}", f"- Fixtures: {', '.join(fixtures)}", "",
           "| Anfrage | Methode | Status | ACAO | Allow-Headers | ms | Produkt | schema | geändert | nutriments | nutrition |",
           "|---|---|---|---|---|---:|---|---|---|---|---|"]
    for e in log:
        s = e.get("summary") or {}
        h = e.get("headers") or {}
        md.append(
            f"| {e['label']} | {e['method']} | {e.get('status', e.get('error'))} | {h.get('access-control-allow-origin', '')} | {h.get('access-control-allow-headers', '')} | {e.get('ms')} | "
            f"{s.get('code', '') or ''} {str(s.get('product_name') or '')[:30]} | {s.get('schema_version', '')} | {s.get('last_modified', '')} | "
            f"{s.get('nutriments_type', '')} {s.get('nutriments_keys', '') or ''} | {s.get('nutrition_keys', '') or ''} |"
        )
    md += ["", "Daten: © Open Food Facts-Mitwirkende, ODbL 1.0 (Inhalte DbCL 1.0)."]
    (out / "p2-off-cors.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(verdict, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
