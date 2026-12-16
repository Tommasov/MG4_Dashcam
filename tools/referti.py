#!/usr/bin/env python3
"""Legge i referti della dashcam direttamente da ws2, senza salvarne copie.

    python tools/referti.py                       ultimi 30, con le righe "#" di testa
    python tools/referti.py -n 100 --dal 20261201  i 100 piu' recenti dal 1 dicembre
    python tools/referti.py --cerca "1.6.0"        solo quelli con "1.6.0" nella testa
    python tools/referti.py --ultimo               il piu' recente, intero
    python tools/referti.py 20261216-121314-abcdef.txt
    python tools/referti.py <nome> --grep "overlay|MG4Control"   solo le righe che corrispondono
    python tools/referti.py <nome> --righe 100:200
    python tools/referti.py --cassetti            le cartelle di probe-data (una per app)

La chiave sta in tools/referti.key (git la ignora); sul server c'e' solo il suo SHA-256.
"""
import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import os

URL = os.environ.get("REFERTI_URL", "https://ws2.tommasovietina.it/mg4/referti.php")
KEY_FILE = Path(__file__).resolve().parent / "referti.key"


def fetch(params):
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    req = urllib.request.Request(
        URL + "?" + urllib.parse.urlencode(params),
        headers={"X-Referti-Key": key, "User-Agent": "referti-reader"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        sys.exit(f"ws2 ha risposto {e.code}: {e.read().decode('utf-8', 'replace').strip()}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("nome", nargs="?", help="referto da leggere intero")
    p.add_argument("--app", default="dashcam")
    p.add_argument("-n", type=int, default=30, help="quanti elencarne (max 1000)")
    p.add_argument("--dal", default="", help="prefisso del nome da cui partire, es. 20261216")
    p.add_argument("--cerca", default="", help="testo da cercare nelle righe # di testa")
    p.add_argument("--ultimo", action="store_true", help="legge il piu' recente")
    p.add_argument("--grep", help="regex: stampa solo le righe che corrispondono, col numero")
    p.add_argument("--righe", help="intervallo di righe da stampare, es. 100:200")
    p.add_argument("--nomi", action="store_true", help="elenca solo i nomi, uno per riga")
    p.add_argument("--cassetti", action="store_true", help="elenca le app in probe-data")
    a = p.parse_args()

    if a.cassetti:
        for app, n in json.loads(fetch({}))["apps"].items():
            print(f"{app}: {n}")
        return

    name = a.nome
    if a.ultimo:
        latest = json.loads(fetch({"app": a.app, "limit": 1}))["reports"]
        if not latest:
            sys.exit("nessun referto")
        name = latest[0]["name"]

    if name:
        text = fetch({"app": a.app, "f": name})
        lines = text.splitlines()
        print(f"== {a.app}/{name}, {len(lines)} righe")
        if a.grep:
            rx = re.compile(a.grep)
            for i, line in enumerate(lines, 1):
                if rx.search(line):
                    print(f"{i:5}: {line}")
        elif a.righe:
            start, _, end = a.righe.partition(":")
            start = int(start or 1)
            end = int(end or len(lines))
            for i in range(start, min(end, len(lines)) + 1):
                print(f"{i:5}: {lines[i - 1]}")
        else:
            print(text, end="" if text.endswith("\n") else "\n")
        return

    params = {"app": a.app, "limit": a.n}
    if a.dal:
        params["since"] = a.dal
    if a.cerca:
        params["q"] = a.cerca
    data = json.loads(fetch(params))
    if a.nomi:
        for r in data["reports"]:
            print(r["name"])
        return
    print(f"{data['app']}: {data['shown']} di {data['total']}")
    for r in data["reports"]:
        print(f"{r['name']}  {r['size']:>8} B  " + " | ".join(r["header"]))


if __name__ == "__main__":
    main()
