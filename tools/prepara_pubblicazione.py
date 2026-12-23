#!/usr/bin/env python3
"""Prepara in pubblicare/ tutto quello che va caricato su ws2 per un rilascio.

La cartella riproduce i percorsi del server, quindi si carica cosi' com'e':

    pubblicare/mg4/MG4_Dashcam/app-beta.apk        (canale beta)
    pubblicare/mg4/MG4_Dashcam/version-beta.json
oppure
    pubblicare/mg4/MG4_Dashcam/app-release.apk     (canale stabile)
    pubblicare/mg4/MG4_Dashcam/version.json
    pubblicare/mg4/MG4_Dashcam/version-beta.json   (uguale a version.json, vedi sotto)
    pubblicare/mg4/apps/com.tommasov.mg4dashcam-<versionCode>.apk
    pubblicare/mg4/apps.json
oppure
    pubblicare/mg4/APK/downloads/mg4dashcam-<versionName>.apk   (sonda)

Il nome di versione decide dove puo' andare, e lo script lo fa rispettare:
    x.y.z           -> stabile
    x.y.z-beta.N    -> beta
    x.y.z-<tema>.N  -> sonda (build di prova: niente manifesto, niente changelog, nessun
                       aggiornatore la vede; compare da sola nell'indice di mg4/APK, una
                       pagina non collegata da nessuna parte, e si installa a mano)
Una sonda promossa si ricompila come beta col suo versionCode: non si rinomina mai l'APK.

Ordine di caricamento: prima gli APK, poi i manifesti. Un manifesto caricato prima del suo APK
annuncia un file che non c'e' ancora, o peggio quello vecchio con l'impronta nuova.

Uso:
    python tools/prepara_pubblicazione.py --canale beta \\
        --apk app/build/outputs/apk/release/mg4dashcam-1.6.0-beta.1.apk

Il changelog si legge da note-di-rilascio/<versionName>.md, a meno di --changelog.

Una stabile riscrive anche version-beta.json, identico a version.json: chi ha il canale beta
legge solo quello, e senza resterebbe fermo sull'ultima beta mentre tutti gli altri passano alla
stabile. Non lo fa se online c'e' gia' una beta piu' nuova della stabile: quella resta.

Versione, nome e pacchetto si leggono dall'APK firmato, mai da build.gradle: e' l'APK che
arriva alle auto, e una volta e' gia' successo che i file di appoggio dicessero una cosa e
l'APK un'altra.
"""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "pubblicare"
PACKAGE = "com.tommasov.mg4dashcam"
WS2 = "https://ws2.tommasovietina.it/mg4/"
# La platform key pubblica di AOSP: l'app gira come uid system solo se firmata con questa.
PLATFORM_CERT_SHA256 = "c8a2e9bccf597c2fb6dc66bee293fc13f2fc47ec77bc6b2b0d52c11f51192ab8"

CHANNELS = {
    "beta": ("app-beta.apk", "version-beta.json"),
    "stabile": ("app-release.apk", "version.json"),
    "sonda": (None, None),
}

STABLE_NAME = re.compile(r"^\d+\.\d+\.\d+$")
BETA_NAME = re.compile(r"^\d+\.\d+\.\d+-beta\.\d+$")
PROBE_NAME = re.compile(r"^\d+\.\d+\.\d+-[a-z0-9]+(?:-[a-z0-9]+)*\.\d+$")


def channel_for(version_name):
    if STABLE_NAME.match(version_name):
        return "stabile"
    if BETA_NAME.match(version_name):
        return "beta"
    if PROBE_NAME.match(version_name):
        return "sonda"
    return None


def fail(msg):
    print("ERRORE: " + msg, file=sys.stderr)
    sys.exit(1)


def build_tools():
    sdk = None
    props = ROOT / "local.properties"
    if props.exists():
        for line in props.read_text(encoding="utf-8").splitlines():
            if line.startswith("sdk.dir="):
                sdk = line.split("=", 1)[1].replace("\\:", ":").replace("\\\\", "/")
    if not sdk:
        fail("sdk.dir non trovato in local.properties")
    versions = sorted((Path(sdk) / "build-tools").iterdir(),
                      key=lambda p: [int(x) for x in re.findall(r"\d+", p.name)])
    if not versions:
        fail("nessuna build-tools in " + sdk)
    return versions[-1]


def run(args):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, check=True).stdout


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def dump_json(data):
    """Come i file gia' sul server: due spazi, UTF-8 vero, una riga vuota in fondo."""
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "mg4dashcam-release"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--canale", choices=CHANNELS, required=True)
    ap.add_argument("--apk", required=True, help="APK gia' firmato")
    ap.add_argument("--changelog", help="file markdown; default note-di-rilascio/<versione>.md")
    ap.add_argument("--obbligatorio", action="store_true", help="mandatory: true nel manifesto")
    args = ap.parse_args()

    apk = Path(args.apk).resolve()
    if not apk.is_file():
        fail("APK non trovato: %s" % apk)
    bt = build_tools()

    badging = run([bt / "aapt2.exe", "dump", "badging", apk]).splitlines()[0]
    m = re.search(r"name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", badging)
    if not m:
        fail("badging illeggibile: " + badging)
    package, version_code, version_name = m.group(1), int(m.group(2)), m.group(3)
    if package != PACKAGE:
        fail("pacchetto %s, atteso %s" % (package, PACKAGE))
    natural = channel_for(version_name)
    if natural is None:
        fail("nome di versione %s fuori schema (x.y.z, x.y.z-beta.N, x.y.z-<tema>.N)"
             % version_name)
    if natural != args.canale:
        fail("%s e' una versione da canale %s, non %s" % (version_name, natural, args.canale))

    certs = run([bt / "apksigner.bat", "verify", "--print-certs", apk])
    if PLATFORM_CERT_SHA256 not in certs:
        fail("l'APK non e' firmato con la platform key: in auto non girerebbe come system")

    digest = sha256(apk)
    size = apk.stat().st_size

    if args.canale == "sonda":
        if OUT.exists():
            shutil.rmtree(OUT)
        target = OUT / "mg4" / "APK" / "downloads" / ("mg4dashcam-%s.apk" % version_name)
        target.parent.mkdir(parents=True)
        shutil.copyfile(apk, target)
        print("Pronto in %s" % OUT)
        print("  %s %s (versionCode %d), SONDA: build di prova, nessun manifesto"
              % (package, version_name, version_code))
        print("  sha256 %s, %d byte" % (digest, size))
        print()
        print("Da caricare su ws2:")
        print("  1. mg4/APK/downloads/%s" % target.name)
        return

    changelog_path = Path(args.changelog) if args.changelog else \
        ROOT / "note-di-rilascio" / (version_name + ".md")
    if not changelog_path.is_file():
        fail("changelog non trovato: %s" % changelog_path)
    changelog = changelog_path.read_text(encoding="utf-8").strip()

    # Sempre e solo quello che va caricato adesso: un file rimasto da un rilascio precedente
    # verrebbe caricato insieme agli altri senza che nessuno lo noti.
    if OUT.exists():
        shutil.rmtree(OUT)
    dashcam_dir = OUT / "mg4" / "MG4_Dashcam"
    dashcam_dir.mkdir(parents=True)

    apk_name, manifest_name = CHANNELS[args.canale]
    shutil.copyfile(apk, dashcam_dir / apk_name)
    manifest = {
        "versionCode": version_code,
        "versionName": version_name,
        "apkUrl": apk_name,
        "sha256": digest,
        "changelog": changelog,
        "mandatory": bool(args.obbligatorio),
    }
    (dashcam_dir / manifest_name).write_bytes(dump_json(manifest))
    uploads = [("mg4/MG4_Dashcam/" + apk_name, True), ("mg4/MG4_Dashcam/" + manifest_name, False)]

    if args.canale == "stabile":
        # Il catalogo del launcher ha una convenzione sua e resta slegato dall'aggiornatore:
        # stesso file, un altro nome.
        catalog_apk = "apps/%s-%d.apk" % (PACKAGE, version_code)
        (OUT / "mg4" / "apps").mkdir(parents=True)
        shutil.copyfile(apk, OUT / "mg4" / catalog_apk)
        raw = fetch(WS2 + "apps.json")
        catalog = json.loads(raw.decode("utf-8"))
        if dump_json(catalog) != raw:
            # Riscriverlo cambierebbe anche le voci delle altre app. Meglio fermarsi.
            fail("apps.json sul server non si riproduce identico: va guardato a mano")
        entries = [a for a in catalog["apps"] if a.get("package") == PACKAGE]
        if len(entries) != 1:
            fail("in apps.json ci sono %d voci per %s" % (len(entries), PACKAGE))
        entries[0].update({
            "versionCode": version_code,
            "versionName": version_name,
            "apkUrl": catalog_apk,
            "sha256": digest,
            "sizeBytes": size,
        })
        (OUT / "mg4" / "apps.json").write_bytes(dump_json(catalog))
        uploads.insert(1, ("mg4/" + catalog_apk, True))

        # Il canale beta prende la stabile anche lui. Stesso file di version.json, che punta a
        # app-release.apk con un percorso relativo: niente secondo APK da caricare.
        beta_online = json.loads(fetch(WS2 + "MG4_Dashcam/version-beta.json").decode("utf-8"))
        beta_code = int(beta_online.get("versionCode", 0))
        if beta_code < version_code:
            (dashcam_dir / "version-beta.json").write_bytes(dump_json(manifest))
            uploads.append(("mg4/MG4_Dashcam/version-beta.json", False))
        else:
            print("version-beta.json lasciato com'e': online c'e' la beta %s (%d), piu' nuova"
                  % (beta_online.get("versionName"), beta_code))
        uploads.append(("mg4/apps.json", False))

    print("Pronto in %s" % OUT)
    print("  %s %s (versionCode %d), canale %s" % (package, version_name, version_code, args.canale))
    print("  sha256 %s, %d byte" % (digest, size))
    print()
    print("Da caricare su ws2, in quest'ordine (prima gli APK, poi i manifesti):")
    for i, (path, _) in enumerate(uploads, 1):
        print("  %d. %s" % (i, path))


if __name__ == "__main__":
    main()
