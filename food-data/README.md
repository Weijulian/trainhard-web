# Lebensmitteldaten für TrainHard · Food data for TrainHard

**Deutsch** · [English](#english)

Dieser Ordner enthält die Lebensmittel-Datenbank, die die App TrainHard im Bereich „Essen“ offline
durchsucht. Auf dem Zweig `main` (GitHub Pages) liegen die fertigen Pakete, auf dem Zweig
`pipeline` der Quelltext, der sie baut.

## Was wird veröffentlicht?

| Datei (auf `main`, `food-data/`) | Inhalt | Lizenz |
|---|---|---|
| `manifest.json` | Liste der aktuellen Pakete (Datei, Größe, SHA-256, Zeilen, Lizenz), Release-Tag | – |
| `off_at-JJJJ-MM-TT.sqlite` | Produkte aus Open Food Facts, die in Österreich verkauft werden (mit Barcode und Nährwerten) | ODbL 1.0, Inhalte DbCL 1.0 |
| `basis-<version>.sqlite` | Grundnahrungsmittel aus dem Bundeslebensmittelschlüssel 4.0 mit österreichischen Bezeichnungen und Portionen | CC BY 4.0 |
| `SHA256SUMS`, `REPORT.md` | Prüfsummen und Bericht des Builds (Zeilen, Größen, Prüfungen) | – |
| `README.md`, `DATA-LICENSE.md`, `LICENSE`, `ODbL-1.0.txt`, `DbCL-1.0.txt`, `CC-BY-4.0.txt` | Beschreibung und Lizenztexte | – |

Die Pakete sind normale, unverschlüsselte SQLite-Dateien (Schema in `schema/` auf dem Zweig
`pipeline`). Neben dem aktuellen Stand bleibt jeweils der vorherige Stand jedes Pakets liegen.
Pakete mit `pack_kind = 'fixture'` im `meta`-Eintrag und einer Version mit `-test` sind reine
**Testpakete** mit erfundenen Einträgen und keine echten Lebensmitteldaten.

**Namensnennung:** „Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL“ und
„Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut, CC BY 4.0 – verändert“.
Jedes Paket trägt Lizenz, Quelle und Namensnennung zusätzlich in seiner Tabelle `meta`.
Einzelheiten und Pflichten bei Weitergabe: [`DATA-LICENSE.md`](DATA-LICENSE.md).

## Wie ein Datenstand entsteht

Der Workflow `.github/workflows/food-data.yml` (Zweig `pipeline`) läuft jeden Montag und auf
Knopfdruck:

1. lädt den Open-Food-Facts-Export (Parquet von Hugging Face, Commit festgehalten) und den BLS 4.0,
2. baut die Pakete (`pipeline/`), prüft sie mit den Qualitäts-Gates (bei einem Fehler bleibt der
   vorige Stand gültig),
3. schreibt `manifest.json` und `SHA256SUMS` (`pipeline/manifest.py`),
4. legt das Release `daten-JJJJ-MM-TT` an (Pakete, Manifest, Bericht und `pipeline-source.tar.gz`
   mit dem Quelltext dieses Builds) und
5. ersetzt auf `main` nur den Datenteil (`pipeline/publish.py`): ein einzelner neuer Commit auf
   Basis des aktuellen `main`, Web-App-Dateien bleiben byte-gleich.

Nachbauen: Release-Tag wählen, `pipeline-source.tar.gz` entpacken und die Schritte des Workflows
mit dem im `meta` des Pakets genannten Quell-Snapshot ausführen.

## Kontakt

Fehler in den Daten oder Fragen zur Lizenz: <https://github.com/Weijulian/trainhard-web/issues>.
Fehler in einem Produkt korrigierst du am besten direkt bei Open Food Facts
(<https://world.openfoodfacts.org>); die Korrektur kommt mit dem nächsten Wochenstand in die App.

---

<a id="english"></a>
## English

This folder holds the food database that the TrainHard app searches offline in its „Essen“
(food) section. Branch `main` (GitHub Pages) carries the finished packs, branch `pipeline` the
source code that builds them.

### What is published?

| File (on `main`, `food-data/`) | Contents | Licence |
|---|---|---|
| `manifest.json` | current packs (file, size, SHA-256, rows, licence) and the release tag | – |
| `off_at-YYYY-MM-DD.sqlite` | Open Food Facts products sold in Austria (with barcode and nutrients) | ODbL 1.0, contents DbCL 1.0 |
| `basis-<version>.sqlite` | basic foods from the German Nutrient Database BLS 4.0 with Austrian names and portions | CC BY 4.0 |
| `SHA256SUMS`, `REPORT.md` | checksums and build report (rows, sizes, checks) | – |
| `README.md`, `DATA-LICENSE.md`, `LICENSE`, `ODbL-1.0.txt`, `DbCL-1.0.txt`, `CC-BY-4.0.txt` | description and licence texts | – |

Packs are plain, unencrypted SQLite files (schema in `schema/` on branch `pipeline`). The previous
version of each pack stays next to the current one. Packs whose `meta` says
`pack_kind = 'fixture'` and whose version contains `-test` are **test packs** with invented rows,
not real food data.

**Attribution:** „Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL“ (product data ©
Open Food Facts contributors, ODbL) and „Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max
Rubner-Institut, CC BY 4.0 – verändert“ (modified). Every pack also carries its licence, source and
attribution in its `meta` table. Details and obligations when you share the data:
[`DATA-LICENSE.md`](DATA-LICENSE.md).

### How a data release is made

The workflow `.github/workflows/food-data.yml` (branch `pipeline`) runs every Monday and on demand:
it downloads the Open Food Facts export (Parquet from Hugging Face, commit recorded) and BLS 4.0,
builds the packs (`pipeline/`), runs the quality gates (on failure the previous release stays
valid), writes `manifest.json` and `SHA256SUMS`, creates the release `daten-YYYY-MM-DD` (packs,
manifest, report and `pipeline-source.tar.gz` with the source of this build) and finally replaces
only the data part of `main` (`pipeline/publish.py`: one new commit based on the current `main`;
the web app files stay byte-identical).

To rebuild a release: pick its tag, unpack `pipeline-source.tar.gz` and run the workflow steps with
the source snapshot named in the pack's `meta`.

### Contact

Data errors or licence questions: <https://github.com/Weijulian/trainhard-web/issues>. Errors in a
product are best fixed directly on Open Food Facts (<https://world.openfoodfacts.org>); the fix
reaches the app with the next weekly release.
