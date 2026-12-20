# Datenlizenzen · Data licences

**Deutsch** · [English](#english)

Die Pakete in `food-data/` stammen aus zwei Quellen und stehen unter verschiedenen Lizenzen. Sie
werden absichtlich getrennt gehalten: im ODbL-Paket stehen ausschließlich Daten aus Open Food
Facts, im Basis-Paket keine (automatisch geprüft, Gate 9).

## `off_at-JJJJ-MM-TT.sqlite` – Open Food Facts

- **Lizenz der Datenbank:** Open Database License (ODbL) 1.0 – [`ODbL-1.0.txt`](ODbL-1.0.txt),
  <https://opendatacommons.org/licenses/odbl/1-0/>
- **Lizenz der einzelnen Inhalte:** Database Contents License (DbCL) 1.0 – [`DbCL-1.0.txt`](DbCL-1.0.txt),
  <https://opendatacommons.org/licenses/dbcl/1-0/>
- **Quelle:** Open Food Facts, <https://world.openfoodfacts.org>, Export
  `openfoodfacts/product-database` auf Hugging Face; der genaue Snapshot (Commit und jüngste
  Änderung) steht im `meta` jedes Pakets (`source_snapshot`, `source_max_last_modified`).
- **Namensnennung:** „Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL“
- **Abgeleitete Datenbank:** Das Paket ist eine Auswahl und Umformung (Produkte mit Verkaufsland
  Österreich, normalisierte Namen, Nährwerte je 100 g/ml, Qualitätsstufen, Suchtext). Es steht
  selbst unter ODbL 1.0. Das Verfahren, mit dem es entstanden ist, liegt jedem Release als
  `pipeline-source.tar.gz` bei (ODbL §4.6).
- Keine Produktbilder, kein Nutri-Score.

Wer das Paket weitergibt oder öffentlich nutzt, muss die Lizenz nennen, die Namensnennung
beibehalten und Änderungen an der Datenbank wieder unter ODbL 1.0 zugänglich machen (§§ 4.2–4.6).
Für Darstellungen, die aus den Daten entstehen (z. B. Bildschirme einer App), genügt ein Hinweis
wie: „Enthält Informationen aus Open Food Facts, die unter der Open Database License (ODbL)
verfügbar sind.“

## `basis-<version>.sqlite` – Bundeslebensmittelschlüssel 4.0 und eigene Ergänzungen

- **Lizenz:** Creative Commons Namensnennung 4.0 International (CC BY 4.0) –
  [`CC-BY-4.0.txt`](CC-BY-4.0.txt), <https://creativecommons.org/licenses/by/4.0/>
- **Quelle:** Bundeslebensmittelschlüssel (BLS), Version 4.0 – Deutsche Nährstoffdatenbank,
  Max Rubner-Institut (MRI), DOI [10.25826/Data20251217-134202-0](https://doi.org/10.25826/Data20251217-134202-0),
  <https://blsdb.de>
- **Namensnennung:** „Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut,
  CC BY 4.0 – verändert (Auswahl, Kurznamen, österreichische Bezeichnungen, Portionen)“
- **Änderungen:** Auswahl der Lebensmittel und Nährwerte, Kurznamen, österreichische Bezeichnungen
  und Synonyme, Portionsgrößen, berechnete Gerichte. Diese eigenen Ergänzungen stehen ebenfalls
  unter CC BY 4.0. Die Tabelle `source` im Paket listet jede Quelle mit Lizenz und Änderungen.

## Testpakete

Pakete mit `pack_kind = 'fixture'` (Version mit `-test`) enthalten nur erfundene Testeinträge,
keine Daten aus Open Food Facts oder dem BLS. Sie dienen dazu, die Veröffentlichung zu prüfen, und
stehen unter CC BY 4.0.

## Pipeline-Quelltext

Der Quelltext auf dem Zweig `pipeline` (`food-data/pipeline/`, `.github/workflows/`) steht unter
der MIT-Lizenz ([`LICENSE`](LICENSE)). Die MIT-Lizenz gilt nicht für die Daten.

Keine Billigung: Open Food Facts und das Max Rubner-Institut stehen in keiner Verbindung zu
TrainHard und billigen weder die App noch diese Auswahl.

---

<a id="english"></a>
## English

The packs in `food-data/` come from two sources under different licences. They are kept apart on
purpose: the ODbL pack contains only Open Food Facts data, the basis pack none (checked
automatically, gate 9).

### `off_at-YYYY-MM-DD.sqlite` – Open Food Facts

- **Database licence:** Open Database License (ODbL) 1.0 – [`ODbL-1.0.txt`](ODbL-1.0.txt)
- **Contents licence:** Database Contents License (DbCL) 1.0 – [`DbCL-1.0.txt`](DbCL-1.0.txt)
- **Source:** Open Food Facts, <https://world.openfoodfacts.org>, export
  `openfoodfacts/product-database` on Hugging Face; the exact snapshot (commit and latest
  modification) is recorded in every pack's `meta` (`source_snapshot`, `source_max_last_modified`).
- **Attribution:** „Produktdaten: © Open Food Facts-Mitwirkende · Lizenz: ODbL“ (product data ©
  Open Food Facts contributors, licence ODbL)
- **Derivative database:** the pack is a selection and transformation (products sold in Austria,
  normalised names, nutrients per 100 g/ml, quality tiers, search text) and is itself licensed under
  ODbL 1.0. The process that produced it is attached to every release as `pipeline-source.tar.gz`
  (ODbL §4.6).
- No product images, no Nutri-Score.

If you share or publicly use the pack, keep the licence notice and the attribution, and make
changes to the database available under ODbL 1.0 again (§§ 4.2–4.6). For works produced from the
data (e.g. app screens) a notice such as “Contains information from Open Food Facts, which is
made available under the Open Database License (ODbL)” is sufficient.

### `basis-<version>.sqlite` – German Nutrient Database BLS 4.0 and own additions

- **Licence:** Creative Commons Attribution 4.0 International (CC BY 4.0) – [`CC-BY-4.0.txt`](CC-BY-4.0.txt)
- **Source:** Bundeslebensmittelschlüssel (BLS) version 4.0 – German Nutrient Database, Max
  Rubner-Institut (MRI), DOI [10.25826/Data20251217-134202-0](https://doi.org/10.25826/Data20251217-134202-0),
  <https://blsdb.de>
- **Attribution:** „Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut,
  CC BY 4.0 – verändert (Auswahl, Kurznamen, österreichische Bezeichnungen, Portionen)“
- **Changes:** selection of foods and nutrients, short names, Austrian names and synonyms, portion
  sizes, calculated dishes. These own additions are also licensed under CC BY 4.0. The pack's
  `source` table lists every source with its licence and changes.

### Test packs

Packs with `pack_kind = 'fixture'` (version containing `-test`) contain only invented test rows,
no Open Food Facts or BLS data. They exist to check the publishing path and are licensed under
CC BY 4.0.

### Pipeline source code

The source code on branch `pipeline` (`food-data/pipeline/`, `.github/workflows/`) is MIT licensed
([`LICENSE`](LICENSE)). The MIT licence does not apply to the data.

No endorsement: Open Food Facts and the Max Rubner-Institut are not affiliated with TrainHard and do
not endorse the app or this selection.
