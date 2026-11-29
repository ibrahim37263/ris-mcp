# ris-mcp

Ein kleiner, **inoffizieller** [MCP](https://modelcontextprotocol.io)-Server, der Claude
Zugriff auf österreichisches Bundesrecht aus dem
**Rechtsinformationssystem des Bundes (RIS)** gibt.

> ⚠️ **Keine Rechtsberatung.**
> Dieser Server gibt nur den Originaltext und die Quelle aus dem RIS wieder, ohne eigene
> rechtliche Auslegung. Die konsolidierte Fassung im RIS ist laut RIS selbst
> *rechtlich unverbindlich*. Verbindlich ist nur das authentische Bundesgesetzblatt.
> Wer rechtlichen Rat braucht, sollte zu einer Anwältin, einem Anwalt oder einer Beratungsstelle gehen.
>
> Dieses Projekt ist **kein Angebot des Bundes oder des Bundeskanzleramts**.

## Was es kann

| Werkzeug | Was es macht | Beispiel |
|---|---|---|
| `gesetz_suchen` | Sucht Bundesgesetze nach Titel, Abkürzung oder Stichwort im Titel | `begriff="Strafgesetzbuch"` |
| `paragraf_abrufen` | Holt den Originaltext eines Paragrafen mit Fassung und Datum | `gesetz="StGB", paragraf="75"` |

Jede Antwort enthält:
- den **Link zur offiziellen RIS-Seite** (Paragraf und ganzes Gesetz),
- die **Fassung** (Stichtag), das Datum des Inkrafttretens und, falls vorhanden, des Außerkrafttretens,
- den Hinweis „Keine Rechtsberatung“ und die Quellenangabe (CC BY 4.0).

Optional kann man mit `fassung_vom="2010-01-01"` auch frühere Fassungen abfragen.

## Installation

Du brauchst [uv](https://docs.astral.sh/uv/) (installiert Python und die Pakete automatisch).

```bash
git clone https://github.com/ibrahim37263/ris-mcp.git
cd ris-mcp
uv sync
```

Kurz testen, ob alles geht:

```bash
uv run pytest
```

## In Claude Desktop einbinden

1. Claude Desktop öffnen → **Einstellungen** → **Entwickler** → **Konfiguration bearbeiten**.
   Das öffnet die Datei `claude_desktop_config.json`.
2. Folgendes eintragen und den Pfad zu deinem Ordner anpassen:

```json
{
  "mcpServers": {
    "ris": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTER/PFAD/ZU/ris-mcp", "run", "ris-mcp"]
    }
  }
}
```

3. Claude Desktop komplett beenden und neu starten. Im Chat erscheinen dann die Werkzeuge
   `gesetz_suchen` und `paragraf_abrufen`.

> Falls `uv` nicht gefunden wird: statt `"uv"` den vollen Pfad eintragen
> (herausfinden mit `which uv`, z.B. `/opt/homebrew/bin/uv`).

In Claude Code geht es mit einem Befehl:

```bash
claude mcp add ris -- uv --directory /ABSOLUTER/PFAD/ZU/ris-mcp run ris-mcp
```

## Beispielfragen an Claude

- „Was steht wörtlich in § 75 StGB? Gib mir den Link zum RIS.“
- „Zeig mir § 1 ABGB.“
- „Welche Bundesgesetze haben ‚Mietrecht‘ im Titel?“
- „Wie lautete § 107a StGB in der Fassung vom 1. Jänner 2010?“
- „Gibt es § 107a StGB schon im Jahr 2000?“ (Antwort: nein, nicht gefunden)

## Grenzen

- **Nur Bundesrecht, konsolidierte Fassung** (RIS-Applikation `BrKons`). Kein Landesrecht,
  keine Urteile, kein Bundesgesetzblatt.
- **Nur Paragrafen** (`§ 75`, `§ 107a`). Artikel (z.B. im B-VG) und Anlagen werden noch nicht unterstützt.
- Die Suche schaut nur in den **Titel**, nicht in den ganzen Gesetzestext. Pro Suche
  werden die ersten 100 Treffer ausgewertet.
- **Langsam mit Absicht:** Das RIS erlaubt höchstens 1 Anfrage alle 2 Sekunden und keine
  parallelen Verbindungen. Der Server hält sich daran. Ein Paragraf braucht 2 Anfragen,
  also etwa 2 bis 4 Sekunden.
- Tabellen und Formeln im Gesetzestext werden als einfacher Text ausgegeben und sehen
  deshalb nicht immer schön aus.
- Bei Abweichungen gilt immer der Text auf [ris.bka.gv.at](https://www.ris.bka.gv.at).

## Fehlermeldungen

Statt abzustürzen, gibt der Server verständliche Meldungen zurück, z.B.:
- Gesetz oder Paragraf nicht gefunden (oder in dieser Fassung nicht in Kraft)
- RIS nicht erreichbar oder Zeitüberschreitung
- Rate-Limit (das RIS meldet zu viele Anfragen)
- ungültige Eingabe (z.B. Paragraf „abc“ oder Datum im falschen Format)

## Tests

```bash
uv run pytest              # alle Tests (die Live-Tests brauchen Internet, ca. 30 s)
uv run pytest -m "not live"  # nur Offline-Tests mit gespeicherten echten RIS-Antworten
```

Die Live-Tests prüfen echte Beispiele: ABGB § 1, StGB § 75, StGB § 107a und eine alte Fassung.

## Projektaufbau

```
src/ris_mcp/
  client.py   Spricht mit der RIS-Schnittstelle (Drossel, Fehler, Suche, Paragraf)
  parser.py   Liest JSON und XML vom RIS aus
  server.py   MCP-Server mit den zwei Werkzeugen
tests/
  test_offline.py  Tests ohne Internet
  test_live.py     Tests gegen das echte RIS
  fixtures/        gespeicherte echte RIS-Antworten
```

Genauer erklärt in [ERKLAERUNG.md](ERKLAERUNG.md).

## Datenquelle und Lizenz

**Code:** MIT-Lizenz, siehe [LICENSE](LICENSE). Die MIT-Lizenz gilt **nur für den Programmcode**.

**Rechtsdaten:** Alle Gesetzestexte und Metadaten, die der Server liefert, stammen aus dem
Rechtsinformationssystem des Bundes (RIS). Das gilt auch für die gespeicherten Testdateien in
`tests/fixtures/`. Sie stehen nicht unter MIT, sondern unter
[Creative Commons Namensnennung 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/deed.de).

Quellenangabe:

> Quelle: Rechtsinformationssystem des Bundes (RIS), Bundeskanzleramt Österreich,
> <https://www.ris.bka.gv.at>, abgerufen über die Open-Government-Data-Schnittstelle
> <https://data.bka.gv.at/ris/api/v2.6/>. Lizenz: CC BY 4.0.

Änderungen an den Daten: Der Server nimmt aus dem RIS-XML nur den eigentlichen Gesetzestext
und lässt Kopf- und Fußzeilen, Layoutangaben und Metadaten weg. Der Wortlaut selbst wird nicht
verändert. Die Quellenangabe steht auch in jeder Antwort des Servers.

Weitere Quellen:
- **Dokumentation:** „OGD-RIS API Handbuch V2.6“ des Bundeskanzleramts.
- **MCP:** offizielles [Python-SDK](https://github.com/modelcontextprotocol/python-sdk).

## Wie es entstanden ist

Dieses Projekt wurde mit **[Claude Code](https://claude.com/claude-code)** (KI-Assistent von
Anthropic) entwickelt. Ich habe die Anforderungen vorgegeben, die Schritte geprüft und den Aufbau
in [ERKLAERUNG.md](ERKLAERUNG.md) nachvollzogen. Claude Code hat einen großen Teil des Codes geschrieben.
