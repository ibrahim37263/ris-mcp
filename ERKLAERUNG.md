# So funktioniert ris-mcp, einfach erklärt

## 1. Worum geht es?

Claude ist ein KI-Assistent. Er weiß viel, aber er kann sich bei Gesetzestexten irren
oder einen alten Stand im Kopf haben. Das RIS (Rechtsinformationssystem des Bundes) ist die
offizielle Webseite, auf der alle österreichischen Gesetze stehen.

**Idee:** Claude bekommt ein Werkzeug, mit dem er den echten Text direkt im RIS nachschlägt,
statt ihn aus dem Gedächtnis zu sagen. Dazu liefert er immer den Link, damit man selbst nachprüfen kann.

## 2. Was ist MCP?

MCP heißt **Model Context Protocol**. Das ist eine Art **Steckdose** für KI-Assistenten:

- Auf der einen Seite ist Claude (zum Beispiel in Claude Desktop).
- Auf der anderen Seite ist ein **MCP-Server**, ein kleines Programm, das Werkzeuge anbietet.
- MCP legt fest, wie die beiden miteinander reden. Jeder Server, der MCP spricht, passt in
  jede App, die MCP versteht, so wie jeder Stecker in jede Steckdose passt.

Bei uns läuft das so:

```
Du fragst:  "Was steht in § 75 StGB?"
     │
     ▼
Claude Desktop  ──(MCP)──►  unser Server ris-mcp  ──(Internet)──►  RIS-Schnittstelle
     ▲                            │                                     │
     │                            ◄──────────── JSON + XML ◄─────────────┘
     └────── Text + Link ─────────┘
```

1. Claude Desktop startet unser Programm im Hintergrund (`uv run ris-mcp`).
2. Unser Server sagt: „Ich habe zwei Werkzeuge: `gesetz_suchen` und `paragraf_abrufen`.“
   Zu jedem Werkzeug gibt es eine kurze Beschreibung, damit Claude weiß, wann er es benutzen soll.
3. Du stellst eine Frage. Claude entscheidet selbst, dass er `paragraf_abrufen` mit
   `gesetz="StGB"` und `paragraf="75"` aufruft.
4. Unser Server fragt beim RIS nach, bekommt den Text und gibt ihn an Claude zurück.
5. Claude antwortet dir mit dem Originaltext und dem Link.

Die Verbindung zwischen Claude Desktop und unserem Server läuft über **stdin/stdout**, das heißt,
die beiden schicken sich Textnachrichten wie bei einem Chat zwischen zwei Programmen. Es gibt
keinen Webserver und keinen offenen Port.

## 3. Die drei Dateien

| Datei | Aufgabe | Vergleich |
|---|---|---|
| `client.py` | redet mit dem RIS: baut die Anfrage, wartet 2 Sekunden, übersetzt Fehler | der Bote, der zum Amt geht |
| `parser.py` | liest die Antwort des RIS aus und macht aus dem XML normalen Text | der, der den Brief vom Amt liest und abschreibt |
| `server.py` | macht daraus zwei MCP-Werkzeuge und hängt Hinweis und Quelle an | der Schalter, an dem Claude seine Frage abgibt |

**Warum getrennt?** Jede Datei hat genau eine Aufgabe. Wenn das RIS sein Format ändert, muss ich
nur `parser.py` anpassen. Und `client.py` kann ich testen, ohne MCP überhaupt zu starten.

## 4. Was passiert bei „§ 75 StGB“ genau?

1. **Eingabe säubern:** Aus `"§ 75"` wird `"75"`. Ist es Unsinn wie `"abc"`, kommt sofort eine
   freundliche Fehlermeldung.
2. **Erste Anfrage ans RIS (Suche):**
   `.../Bundesrecht?Applikation=BrKons&Titel=StGB&Abschnitt.Von=75&Abschnitt.Bis=75&Abschnitt.Typ=Paragraph&Fassung.FassungVom=2026-11-29`
   - `BrKons` = Bundesrecht in konsolidierter (aktueller) Fassung
   - `Fassung.FassungVom` = Stichtag (ohne Angabe: heute)
3. **Aussortieren:** Das RIS liefert manchmal auch „Art. 10 § 1“ aus anderen Gesetzen. Wir nehmen
   nur den Treffer, der genau „§ 75“ heißt und dessen Abkürzung „StGB“ ist.
4. **Zweite Anfrage (Text):** Im Treffer steht ein Link zu einer XML-Datei mit dem Gesetzestext.
   Die holen wir.
5. **XML zu Text:** Im XML stehen auch Kopfzeilen, Seitenzahlen usw. Der echte Gesetzestext ist
   mit `ct="text"` markiert. Nur den nehmen wir.
6. **Antwort bauen:** Gesetz, Paragraf, Fassung, Datum, Links, Originaltext, dazu
   „Keine Rechtsberatung“ und die Quelle.

## 5. Warum diese Entscheidungen?

- **Python + offizielles MCP-SDK:** Python ist gut lesbar, und mit dem offiziellen SDK reicht
  `@mcp.tool()` über einer Funktion, damit sie zu einem Werkzeug wird.
- **2 Sekunden Pause (die „Drossel“):** Das RIS erlaubt höchstens 0,5 Anfragen pro Sekunde und keine
  parallelen Verbindungen. Wer sich nicht daran hält, kann gesperrt werden. Darum gibt es in
  `client.py` die Klasse `Drossel`. Sie lässt immer nur eine Anfrage gleichzeitig durch und wartet
  dazwischen 2 Sekunden.
- **Nur Originaltext, keine Auslegung:** Ein Programm (und auch eine KI) kann falsch liegen. Bei
  Gesetzen kann das echte Folgen haben. Deshalb geben wir nur wieder, was im RIS steht, mit Link,
  und schreiben überall dazu: „Keine Rechtsberatung“.
- **Verständliche Fehler:** Statt eines Absturzes bekommt Claude eine Meldung wie „§ 107a in StGB
  wurde für die Fassung vom 2000-01-01 nicht gefunden“. Dann kann Claude dir das erklären.
  Es gibt vier Fehlerarten: nicht gefunden, nicht erreichbar, Rate-Limit, ungültige Eingabe.
- **Keine Schlüssel nötig:** Die RIS-Schnittstelle ist öffentlich. Darum gibt es keine Passwörter
  im Code, und es kann auch keine verraten werden.
- **Name „inoffiziell“:** Das Bundeskanzleramt will nicht, dass Apps so aussehen, als wären sie
  ein offizielles Angebot des Bundes.

## 6. Wie wird getestet?

- **Offline-Tests** (`test_offline.py`): Ich habe echte Antworten vom RIS gespeichert
  (StGB § 75, ABGB § 1). Die Tests spielen sie ab, als ob das RIS antworten würde. Außerdem wird
  gespielt, dass das Netz weg ist, dass das RIS „zu viele Anfragen“ meldet oder einen Fehler hat.
  So kann ich prüfen, ob die Fehlermeldungen stimmen, ohne das echte RIS zu belasten.
- **Live-Tests** (`test_live.py`): fragen wirklich beim RIS nach, z.B. ob in § 75 StGB
  „Wer einen anderen tötet“ steht. Damit merke ich, wenn das RIS etwas ändert.

## 7. Lizenz in einem Satz

Der **Code** steht unter der MIT-Lizenz (jeder darf ihn benutzen und verändern). Die
**Gesetzestexte** gehören zum RIS und stehen unter CC BY 4.0 (man darf sie nutzen, muss aber
die Quelle nennen, und genau das macht der Server bei jeder Antwort).

## 8. In 30 Sekunden erklärt

> „Ich habe ein kleines Programm geschrieben, das Claude mit der offiziellen Gesetzesdatenbank
> RIS verbindet. Wenn man Claude nach einem Paragrafen fragt, schlägt er über mein Programm im
> RIS nach und zeigt den echten Text mit Link, statt ihn aus dem Gedächtnis zu sagen. Die
> Verbindung läuft über MCP, das ist so etwas wie ein Standard-Stecker für KI-Werkzeuge. Mein
> Programm hält sich an die Regeln des RIS, also maximal eine Anfrage alle zwei Sekunden, und
> schreibt überall dazu, dass es keine Rechtsberatung ist.“
