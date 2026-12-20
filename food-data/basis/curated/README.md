# Österreichische Ebene des Basis-Katalogs (D3, PLAN 5.7 Schritt 4)

Eigene Arbeit (EatGood/TrainHard), selbst formuliert und zusammengestellt, Lizenz CC BY 4.0 wie das Basis-Paket.
Keine Inhalte aus Supermarkt- oder App-Datenbanken, keine kopierten Rezepte, keine Produktbilder. Die Nährwerte
stammen ausschließlich aus dem BLS 4.0 (Max Rubner-Institut, CC BY 4.0); diese Dateien wählen aus, benennen und
ergänzen Portionen und Gerichte. Der Build (`food-data/pipeline/basis/build_basis.py`) prüft alle Dateien
(`curated.py`, dieselbe Prüfung läuft in pytest) und gleicht jeden BLS-Code mit der heruntergeladenen BLS-Datei ab.

Alle CSV-Dateien: UTF-8, Komma als Trenner, Kopfzeile wie unten, Zeilen mit `#` am Anfang sind Kommentare, Felder
ohne Leerzeichen am Rand (Felder mit Komma in Anführungszeichen). „Normalisiert“ heißt `norm()` der App
(`src/lib/nutrition/norm.ts`; Pipeline: `common/normalize.py`).

| Datei | Spalten | Inhalt |
|---|---|---|
| `display_names.csv` | `id,name,rank,terms` | Kurzname (≤ 60 Zeichen, eindeutig) und Rang 1–100 (Vorrang in der Suche; nicht kuratierte BLS-Zeilen behalten den BLS-Namen mit Rang 0) für alltägliche Lebensmittel; `terms` = zusätzliche Suchwörter, durch Leerzeichen getrennt. Der BLS-Name bleibt als `name_long` und im `search_text`. |
| `aliases.csv` | `id,alias,region` | weitere Namen (Region `AT`, `DE`, `CH` oder `ALL`), z. B. Paradeiser/Tomate, Kurzformen `Ei`, `Eier`, `Öl`. `id` = BLS-Code oder `eg:<gericht>`. Der Build ergänzt „TK“ für jede BLS-Zeile mit „tiefgefroren“. |
| `synonyms.csv` | `group,term,region` | Synonymgruppen der Suche: jedes Suchwort findet alle Begriffe seiner Gruppe (in beiden Paketen). Gruppen lückenlos 1…n, je ≥ 2 Begriffe, jeder ≥ 3 Zeichen. Zu breite Begriffe bewusst weggelassen („Huhn“ träfe „Hühnerei“, „Filet“ jeden Fisch, „Rahm“ jeden Sauerrahm). Mehrwortbegriffe („grüne Bohnen“) wirken nur als Treffer-Variante. |
| `term_boost.csv` | `term,code_prefix,boost` | Rangbonus der App für allgemeine Suchwörter (normalisiert) auf eine BLS-Gruppe, z. B. `milch` → `M11`, `kase` → `M3`…`M6`; `boost` 0,01–1. |
| `portions.csv` | `id,key,label,qty,default,source` | Portionen; `key` a–z, 0–9, `_` (App: Einheit `p:<key>`); `label` endet mit der Menge: „Stück, mittel (125 g)“, „Krügerl (0,5 l)“; `qty` in g, bei Getränken (je 100 ml) in ml; höchstens eine Standardportion (`default` = 1) je Lebensmittel; `source` `eg` = eigene Schätzung. |
| `unit_defaults.csv` | `code_prefix,label,qty,source` | Standardportion je BLS-Gruppe (längstes Präfix gilt), wenn ein Lebensmittel keine eigene Portion hat. |
| `liquids.csv` | `pattern,density,note` | Getränke: regulärer Ausdruck auf „<BLS-Code> <BLS-Name>“ (erste passende Regel gilt) → Nährwerte je 100 ml (`food.basis` = 1) mit Dichte in g/ml (eigene Näherungswerte). Pulver (Instantkaffee) und Öle bleiben je 100 g. |
| `dishes/<slug>.toml` | siehe unten | berechnete österreichische Gerichte, im Paket `basis:eg:<slug>`. |

## Gerichte (`dishes/*.toml`)

```toml
name = "Liptauer"                 # Anzeigename
id = "eg:liptauer"                # = "eg:" + Dateiname
rank = 40                         # 1–100
grp = "M"                         # optional, BLS-Hauptgruppe (Standard "Y")
aliases = ["Liptauer Aufstrich"]  # optional
terms = ["aufstrich"]             # optional
servings = 8
yield_g = 425                     # Fertiggewicht nach dem Garen (Wasserverlust, Fettaufnahme eingerechnet)
recipe_de = """Rezept in eigenen Worten …"""
portion = { label = "Portion fürs Brot", grams = 40 }
ingredients = [ { food = "M713300", grams = 250, note = "Topfen 20 %" }, … ]   # BLS-Codes, Rohgewichte
```

Berechnung (`food-data/pipeline/basis/dishes.py`): Nährwert je 100 g = Σ (Zutat g / 100 × Wert je 100 g) × 100 /
`yield_g`. Ein Nährwert bleibt leer, wenn Zutaten ohne diesen Wert mehr als 10 % des Rohgewichts ausmachen.
Vitaminverluste beim Garen werden nicht abgezogen. `dish_component` speichert Gramm Zutat je 100 g Gericht.
Gewürze in sehr kleinen Mengen sind im Rezepttext genannt, aber nicht eingerechnet. Gerichte, die der BLS selbst
analysiert führt (Wiener Schnitzel, Kaiserschmarren, Germknödel, Gulasch, Leberkäse, Käsekrainer, Quarkstrudel,
Palatschinke, Sachertorte …), werden nicht nachgerechnet, sondern über Kurzname und Aliase österreichisch benannt.

**Abweichung von PLAN 5.3:** Gerichte und Errata sind TOML statt YAML – Python liest TOML mit der Standardbibliothek
(`tomllib`), die Pipeline braucht dadurch kein zusätzliches Paket.

## Methode

- Auswahl: alltägliche Lebensmittel und Gerichte in Österreich (Frühstück, Jause, Hausmannskost, Getränke,
  Würstelstand), jeweils der BLS-Eintrag, der dem üblichen Einkauf am nächsten kommt (roh, wie gekauft; dazu die
  gängigen zubereiteten Formen wie gekochte Erdäpfel, Reis, Nudeln).
- Namen: österreichische Alltagsbezeichnung als Kurzname, deutsche und schweizerische Namen als Alias und Synonym.
- Portionen und Dichten: eigene Schätzungen aus üblichen Stück- und Gebindegrößen (Semmel 55 g, Krügerl 0,5 l,
  Seidl 0,3 l, Pfiff 0,2 l, Achtel 125 ml, Viertel 250 ml, Stamperl 20 ml).
- Golden-Set und Kopfwörter: `food-data/shared/golden-search.tsv` (Format in `pipeline/basis/golden.py`) und
  `food-data/shared/heads.txt` (Begründung der kurzen Liste in der Datei).
