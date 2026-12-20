# BLS 4.0 – Quelle der Basis-Daten · source of the basis data

- Datensatz: Bundeslebensmittelschlüssel (BLS), Version 4.0 – Deutsche Nährstoffdatenbank
- Herausgeber: Max Rubner-Institut (MRI), Bundesforschungsinstitut für Ernährung und Lebensmittel
- DOI: 10.25826/Data20251217-134202-0 (https://doi.org/10.25826/Data20251217-134202-0)
- Lizenz: Creative Commons Namensnennung 4.0 International (CC BY 4.0), https://creativecommons.org/licenses/by/4.0/ (DataCite `rightsIdentifier cc-by-4.0`, probe P3)
- Offizielle Download-Seite: https://blsdb.de/download (Link `assets/uploads/BLS_4_0_2025_DE.zip?token=<Token je Besuch>`)
- Datei: `BLS_4_0_2025_DE.zip`, 14,263,306 Bytes
- sha256: `12b7a6ba62807ec9b301eb276f897dc85f99b2292311618dec3749a12d984c91`
- Inhalt: `BLS_4_0_2025_DE/BLS_4_0_Daten_2025_DE.xlsx` (7,140 Lebensmittel, 400 Spalten), `BLS_4_0_2025_DE/BLS_4_0_Components_DE_EN.xlsx` (146 Komponenten)
- Erstmals geladen und geprüft: 2026-12-20 auf einem GitHub-Runner (probe P3, run 50664041590; zweimal, blsdb.de und www.blsdb.de, identisch)

## Wie die Datei in den Build kommt

Der Basis-Build (`food-data/pipeline/basis/build_basis.py`, Schritt „Basis-Paket bauen“ in
`.github/workflows/food-data.yml`) lädt die Datei bei jedem Lauf auf dem Runner von der
offiziellen Download-Seite (`bls_source.py`: Seite laden, Token-Link folgen) und akzeptiert sie nur
mit genau der sha256 oben. Keine Spiegel (in einem Entwicklungs-Spiegel waren Einheiten der
Mikronährstoffe uneinheitlich, PLAN 5.7). Lehnt die Seite den Runner ab oder liefert eine andere
Datei, schlägt der Build fehl und der zuletzt veröffentlichte Basis-Stand bleibt gültig.

Neue BLS-Version: Datei prüfen (Spaltenköpfe, Einheiten, Lizenz auf der Quellseite), dann diese
Datei (sha256, Größe, Datum), die Spaltenprüfung in `bls_reader.py` und die Paketversion anheben.

## Namensnennung im Paket

`meta.attribution_de` und `source.attribution_de` (Quelle `bls`):
„Nährwerte: Bundeslebensmittelschlüssel (BLS) 4.0, © Max Rubner-Institut, CC BY 4.0 – verändert
(Auswahl, Kurznamen, österreichische Bezeichnungen, Portionen)“ (wie `food-data/DATA-LICENSE.md`).
