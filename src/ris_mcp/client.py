"""Kleiner Client für die offene RIS-Schnittstelle (OGD-RIS API v2.6).

Dieses Modul weiß nichts von MCP. Es kann nur zwei Dinge:
  1. Bundesgesetze nach Titel/Stichwort suchen
  2. einen Paragrafen eines Gesetzes holen (Text + Fassung)

Wichtige Regeln der Schnittstelle (aus der offiziellen Doku):
  - höchstens 0,5 Anfragen pro Sekunde -> mindestens 2 Sekunden Pause
  - keine parallelen Verbindungen
  - Daten stehen unter CC BY 4.0, Quelle muss genannt werden
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from .parser import (
    dokumente_aus_antwort,
    fehler_aus_antwort,
    text_aus_xml,
    treffer_anzahl,
)

API_BASIS = "https://data.bka.gv.at/ris/api/v2.6/Bundesrecht"
RIS_GESETZ_LINK = (
    "https://www.ris.bka.gv.at/GeltendeFassung.wxe?Abfrage=Bundesnormen&Gesetzesnummer={nr}"
)
# Kein Name, keine E-Mail: nur das Projekt selbst.
USER_AGENT = "ris-mcp/0.1 (inoffizielles Open-Source-Projekt, kein Angebot des Bundes)"
MIN_ABSTAND_SEKUNDEN = 2.0  # 0,5 Anfragen pro Sekunde laut RIS-Doku
ZEITLIMIT_SEKUNDEN = 30.0


# ---------------------------------------------------------------- Fehler


class RisFehler(Exception):
    """Basis für alle Fehler, die wir verständlich weitergeben."""


class GesetzNichtGefunden(RisFehler):
    """Zu der Suche gibt es kein passendes Gesetz oder keinen Paragrafen."""


class SchnittstelleNichtErreichbar(RisFehler):
    """Netzwerkfehler, Zeitüberschreitung oder Serverfehler beim RIS."""


class RateLimitErreicht(RisFehler):
    """Das RIS sagt: zu viele Anfragen (HTTP 429/503)."""


class UngueltigeEingabe(RisFehler):
    """Die Eingabe passt nicht (z.B. Paragraf 'abc' oder falsches Datum)."""


# ---------------------------------------------------------------- Daten


@dataclass
class Gesetz:
    kurztitel: str
    abkuerzung: str | None
    gesetzesnummer: str
    typ: str | None
    link: str


@dataclass
class Paragraf:
    gesetz: str
    abkuerzung: str | None
    gesetzesnummer: str
    paragraf: str
    text: str
    fassung_vom: str
    inkrafttreten: str | None
    ausserkrafttreten: str | None
    zuletzt_geaendert: str | None
    kundmachungsorgan: str | None
    link: str
    link_gesetz: str


# ---------------------------------------------------------------- Hilfen


def heute_in_wien() -> str:
    return datetime.now(ZoneInfo("Europe/Vienna")).date().isoformat()


def pruefe_datum(wert: str | None) -> str:
    """Leeres Datum -> heute. Sonst muss es JJJJ-MM-TT sein."""
    if not wert:
        return heute_in_wien()
    try:
        return date.fromisoformat(wert.strip()).isoformat()
    except ValueError:
        raise UngueltigeEingabe(
            f"Das Datum '{wert}' verstehe ich nicht. Bitte im Format JJJJ-MM-TT, z.B. 2024-01-31."
        ) from None


_PARAGRAF_MUSTER = re.compile(r"^\d{1,4}[a-z]{0,2}$")


def normiere_paragraf(wert: str) -> str:
    """'§ 75', '75', '§107A' -> '75' bzw. '107a'."""
    p = wert.strip().lower().replace("§", "").replace(" ", "")
    if not _PARAGRAF_MUSTER.match(p):
        raise UngueltigeEingabe(
            f"'{wert}' ist keine gültige Paragrafennummer. Beispiele: '1', '75', '107a'."
        )
    return p


class Drossel:
    """Sorgt dafür, dass zwischen zwei Anfragen mindestens N Sekunden liegen.

    Das Lock sorgt zusätzlich dafür, dass nie zwei Anfragen gleichzeitig laufen
    (die RIS-Doku verbietet parallele Verbindungen).
    """

    def __init__(self, abstand: float = MIN_ABSTAND_SEKUNDEN) -> None:
        self.abstand = abstand
        self._lock = asyncio.Lock()
        self._letzte = 0.0

    async def __aenter__(self) -> None:
        await self._lock.acquire()
        warten = self._letzte + self.abstand - time.monotonic()
        if warten > 0:
            await asyncio.sleep(warten)

    async def __aexit__(self, *exc: object) -> None:
        self._letzte = time.monotonic()
        self._lock.release()


# ---------------------------------------------------------------- Client


class RisClient:
    def __init__(
        self,
        http: httpx.AsyncClient | None = None,
        abstand: float = MIN_ABSTAND_SEKUNDEN,
    ) -> None:
        self._http = http or httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT},
            timeout=ZEITLIMIT_SEKUNDEN,
            follow_redirects=True,
        )
        self._drossel = Drossel(abstand)

    async def schliessen(self) -> None:
        await self._http.aclose()

    # -- eine einzelne, gedrosselte Anfrage mit Fehlerübersetzung
    async def _hole(self, url: str, params: dict[str, str] | None = None) -> httpx.Response:
        async with self._drossel:
            try:
                antwort = await self._http.get(url, params=params)
            except httpx.TimeoutException:
                raise SchnittstelleNichtErreichbar(
                    "Das RIS hat nicht rechtzeitig geantwortet. Bitte später nochmal versuchen."
                ) from None
            except httpx.HTTPError as e:
                raise SchnittstelleNichtErreichbar(
                    f"Die RIS-Schnittstelle ist nicht erreichbar ({type(e).__name__})."
                ) from None

        if antwort.status_code in (429, 503):
            raise RateLimitErreicht(
                "Das RIS meldet zu viele Anfragen. Bitte ein paar Minuten warten."
            )
        if antwort.status_code >= 500:
            raise SchnittstelleNichtErreichbar(
                f"Das RIS hat einen Serverfehler gemeldet (HTTP {antwort.status_code})."
            )
        if antwort.status_code >= 400:
            raise RisFehler(f"Das RIS hat die Anfrage abgelehnt (HTTP {antwort.status_code}).")
        return antwort

    async def _suche(self, params: dict[str, str]) -> dict[str, Any]:
        alle = {"Applikation": "BrKons", **params}
        antwort = await self._hole(API_BASIS, alle)
        try:
            daten = antwort.json()
        except ValueError:
            raise SchnittstelleNichtErreichbar("Das RIS hat keine gültigen Daten geschickt.") from None
        fehler = fehler_aus_antwort(daten)
        if fehler:
            raise RisFehler(f"Das RIS meldet einen Fehler: {fehler}")
        return daten

    # -------------------------------------------------------- Werkzeug 1

    async def gesetze_suchen(
        self, begriff: str, fassung_vom: str | None = None, max_ergebnisse: int = 20
    ) -> tuple[list[Gesetz], int]:
        """Sucht im Titel. Gibt (Liste eindeutiger Gesetze, Anzahl Paragrafen-Treffer) zurück."""
        begriff = (begriff or "").strip()
        if len(begriff) < 2:
            raise UngueltigeEingabe("Bitte mindestens 2 Zeichen als Suchbegriff angeben.")
        stichtag = pruefe_datum(fassung_vom)

        daten = await self._suche(
            {
                "Titel": begriff,
                "Fassung.FassungVom": stichtag,
                "DokumenteProSeite": "OneHundred",
            }
        )
        dokumente = dokumente_aus_antwort(daten)
        if not dokumente:
            raise GesetzNichtGefunden(f"Zu '{begriff}' wurde kein geltendes Bundesgesetz gefunden.")

        gesehen: dict[str, Gesetz] = {}
        for d in dokumente:
            nr = d.gesetzesnummer
            if nr and nr not in gesehen:
                gesehen[nr] = Gesetz(
                    kurztitel=d.kurztitel,
                    abkuerzung=d.abkuerzung,
                    gesetzesnummer=nr,
                    typ=d.typ,
                    link=RIS_GESETZ_LINK.format(nr=nr),
                )
        return list(gesehen.values())[:max_ergebnisse], treffer_anzahl(daten)

    # -------------------------------------------------------- Werkzeug 2

    async def paragraf_abrufen(
        self, gesetz: str, paragraf: str, fassung_vom: str | None = None
    ) -> Paragraf:
        """gesetz = Abkürzung ('StGB'), Titel oder Gesetzesnummer ('10002296')."""
        gesetz = (gesetz or "").strip()
        if not gesetz:
            raise UngueltigeEingabe("Bitte ein Gesetz angeben, z.B. 'ABGB' oder 'StGB'.")
        nr = normiere_paragraf(paragraf)
        stichtag = pruefe_datum(fassung_vom)

        params = {
            "Fassung.FassungVom": stichtag,
            "Abschnitt.Von": nr,
            "Abschnitt.Bis": nr,
            "Abschnitt.Typ": "Paragraph",
            "DokumenteProSeite": "OneHundred",
        }
        if gesetz.isdigit():
            params["Gesetzesnummer"] = gesetz
        else:
            params["Titel"] = gesetz

        dokumente = dokumente_aus_antwort(await self._suche(params))

        # Nur der Paragraf selbst, nicht z.B. "Art. 10 § 1" einer Novelle.
        gesucht = f"§ {nr}"
        passend = [d for d in dokumente if (d.paragraf_bezeichnung or "").lower() == gesucht]
        if not gesetz.isdigit():
            # Wenn es ein Gesetz mit genau dieser Abkürzung oder diesem Titel gibt: nur das.
            g = gesetz.lower()
            exakt = [
                d
                for d in passend
                if (d.abkuerzung or "").lower() == g or d.kurztitel.lower() == g
            ]
            passend = exakt or passend

        if not passend:
            raise GesetzNichtGefunden(
                f"§ {nr} in '{gesetz}' wurde für die Fassung vom {stichtag} nicht gefunden. "
                "Vielleicht gibt es den Paragrafen nicht, er ist nicht in Kraft, "
                "oder das Gesetz heißt anders (Tipp: zuerst mit gesetz_suchen suchen)."
            )

        gesetzesnummern = {d.gesetzesnummer for d in passend}
        if len(gesetzesnummern) > 1:
            namen = sorted({f"{d.kurztitel} (Gesetzesnummer {d.gesetzesnummer})" for d in passend})
            raise UngueltigeEingabe(
                f"'{gesetz}' passt auf mehrere Gesetze: "
                + "; ".join(namen[:8])
                + ". Bitte die Gesetzesnummer angeben."
            )

        dok = passend[0]
        if not dok.xml_url:
            raise SchnittstelleNichtErreichbar("Das RIS hat für diesen Paragrafen keinen Text geliefert.")
        xml_antwort = await self._hole(dok.xml_url)
        try:
            text = text_aus_xml(xml_antwort.content)
        except ValueError as e:
            raise SchnittstelleNichtErreichbar(f"Der Text vom RIS war nicht lesbar ({e}).") from None

        return Paragraf(
            gesetz=dok.kurztitel,
            abkuerzung=dok.abkuerzung,
            gesetzesnummer=dok.gesetzesnummer,
            paragraf=dok.paragraf_bezeichnung or gesucht,
            text=text,
            fassung_vom=stichtag,
            inkrafttreten=dok.inkrafttreten,
            ausserkrafttreten=dok.ausserkrafttreten,
            zuletzt_geaendert=dok.geaendert,
            kundmachungsorgan=dok.kundmachungsorgan,
            link=dok.link,
            link_gesetz=RIS_GESETZ_LINK.format(nr=dok.gesetzesnummer),
        )
