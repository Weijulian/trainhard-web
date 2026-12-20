# trainhard-web

**Deutsch** · [English](#english)

Dieses öffentliche Repository liefert zwei Dinge über GitHub Pages aus:

1. **Die Web-App TrainHard** (Trainings- und Lauftagebuch, auf dem iPhone als Startbildschirm-App nutzbar):
   <https://weijulian.github.io/trainhard-web/>
2. **Die Lebensmittel-Datenbank für den Bereich „Essen“** der App: kleine SQLite-Pakete unter
   <https://weijulian.github.io/trainhard-web/food-data/manifest.json>. Die App lädt sie einmal
   herunter und durchsucht sie danach offline.

## Zweige

| Zweig | Inhalt |
|---|---|
| `pipeline` (Standardzweig) | Quelltext der Daten-Pipeline (`food-data/`), Workflows (`.github/workflows/`), Lizenztexte, normale Versionsgeschichte |
| `main` | Veröffentlichter Stand für GitHub Pages: die gebaute Web-App und `food-data/` (Pakete, `manifest.json`, `SHA256SUMS`, `REPORT.md`, Lizenzen). Immer genau **ein** Commit, ohne `.github/` – er wird bei jeder Veröffentlichung ersetzt. |

Der Quelltext der App selbst liegt nicht hier. Die Web-App wird gebaut und als Snapshot nach `main`
veröffentlicht; die Lebensmitteldaten veröffentlicht der Workflow `Lebensmitteldaten bauen`
(`.github/workflows/food-data.yml`) wöchentlich ebenfalls als Snapshot. Jeder Datenstand ist
zusätzlich ein Release `daten-JJJJ-MM-TT` mit allen Paketen, `manifest.json`, `SHA256SUMS`,
`REPORT.md` und `pipeline-source.tar.gz` (Quelltext und Parameter, mit denen er gebaut wurde).

## Lizenzen und Namensnennung

| Teil | Lizenz |
|---|---|
| `off_at-*.sqlite` (Produkte) | Open Database License (ODbL) 1.0, Inhalte Database Contents License (DbCL) 1.0 – **Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL** |
| `basis-*.sqlite` (Grundnahrungsmittel) | CC BY 4.0 – Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut, verändert; eigene Ergänzungen ebenfalls CC BY 4.0 |
| Pipeline-Quelltext (`food-data/pipeline/`, Workflows) | MIT |

Einzelheiten: [`food-data/DATA-LICENSE.md`](food-data/DATA-LICENSE.md), Lizenztexte in
[`food-data/`](food-data/). TrainHard steht in keiner Verbindung zu Open Food Facts oder dem
Max Rubner-Institut; die Datenquellen billigen die App nicht.

## Kontakt

Fragen, Fehler in den Daten, Hinweise von Open Food Facts: bitte über die
[Issues](https://github.com/Weijulian/trainhard-web/issues).

---

<a id="english"></a>
## English

This public repository serves two things through GitHub Pages:

1. **The TrainHard web app** (training and running log, usable as an iPhone home-screen app):
   <https://weijulian.github.io/trainhard-web/>
2. **The food database for the app's “Essen” (food) section**: small SQLite packs listed in
   <https://weijulian.github.io/trainhard-web/food-data/manifest.json>. The app downloads them once
   and searches them offline.

### Branches

| Branch | Contents |
|---|---|
| `pipeline` (default branch) | Source of the data pipeline (`food-data/`), workflows (`.github/workflows/`), licence texts, normal history |
| `main` | Published state for GitHub Pages: the built web app and `food-data/` (packs, `manifest.json`, `SHA256SUMS`, `REPORT.md`, licences). Always exactly **one** commit without `.github/`; every publish replaces it. |

The app's own source code is not in this repository. The web app is built elsewhere and published
to `main` as a snapshot; the food data is published weekly as a snapshot by the workflow
`Lebensmitteldaten bauen` (`.github/workflows/food-data.yml`). Every data state is also a release
`daten-YYYY-MM-DD` with all packs, `manifest.json`, `SHA256SUMS`, `REPORT.md` and
`pipeline-source.tar.gz` (the source code and parameters it was built with).

### Licences and attribution

| Part | Licence |
|---|---|
| `off_at-*.sqlite` (products) | Open Database License (ODbL) 1.0, contents Database Contents License (DbCL) 1.0 – **„Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL“** (product data © Open Food Facts contributors) |
| `basis-*.sqlite` (basic foods) | CC BY 4.0 – German Nutrient Database BLS 4.0, © Max Rubner-Institut, modified; own additions also CC BY 4.0 |
| Pipeline source code (`food-data/pipeline/`, workflows) | MIT |

Details: [`food-data/DATA-LICENSE.md`](food-data/DATA-LICENSE.md); full licence texts in
[`food-data/`](food-data/). TrainHard is not affiliated with Open Food Facts or the Max
Rubner-Institut; the data sources do not endorse the app.

### Contact

Questions, data errors, notes from Open Food Facts: please use the
[issues](https://github.com/Weijulian/trainhard-web/issues).
