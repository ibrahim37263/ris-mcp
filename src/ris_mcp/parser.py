"""Liest die Antworten des RIS aus (JSON-Suchergebnis und XML-Gesetzestext).

Hier passiert keine Auslegung: wir holen nur Felder heraus und
machen aus dem XML lesbaren Text.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any

RIS_DOKUMENT_LINK = "https://www.ris.bka.gv.at/Dokument.wxe?Abfrage=Bundesnormen&Dokumentnummer={id}"


@dataclass
class Dokument:
    """Ein Treffer = ein Paragraf (oder Artikel/Anlage) eines Gesetzes."""

    id: str
    kurztitel: str
    abkuerzung: str | None
    gesetzesnummer: str
    typ: str | None
    paragraf_bezeichnung: str | None
    inkrafttreten: str | None
    ausserkrafttreten: str | None
    geaendert: str | None
    kundmachungsorgan: str | None
    link: str
    xml_url: str | None


def _als_liste(wert: Any) -> list[Any]:
    """Das RIS liefert bei 1 Treffer ein Objekt, bei mehreren eine Liste."""
    if wert is None:
        return []
    return wert if isinstance(wert, list) else [wert]


def _text(wert: Any) -> str | None:
    """Leere Felder kommen manchmal als {'@xsi:nil': 'true'} - das wird None."""
    if isinstance(wert, str) and wert.strip():
        return wert.strip()
    return None


def fehler_aus_antwort(daten: dict[str, Any]) -> str | None:
    fehler = (daten or {}).get("OgdSearchResult", {}).get("Error")
    if fehler:
        return _text(fehler.get("Message")) or "unbekannter Fehler"
    return None


def treffer_anzahl(daten: dict[str, Any]) -> int:
    hits = daten.get("OgdSearchResult", {}).get("OgdDocumentResults", {}).get("Hits", {})
    try:
        return int(hits.get("#text", 0)) if isinstance(hits, dict) else int(hits)
    except (TypeError, ValueError):
        return 0


def _xml_url(eintrag: dict[str, Any]) -> str | None:
    dokumentliste = eintrag.get("Data", {}).get("Dokumentliste", {})
    for ref in _als_liste(dokumentliste.get("ContentReference")):
        if ref.get("ContentType") != "MainDocument":
            continue
        for url in _als_liste(ref.get("Urls", {}).get("ContentUrl")):
            if url.get("DataType") == "Xml":
                return url.get("Url")
    return None


def dokumente_aus_antwort(daten: dict[str, Any]) -> list[Dokument]:
    ergebnisse = daten.get("OgdSearchResult", {}).get("OgdDocumentResults", {})
    liste: list[Dokument] = []
    for eintrag in _als_liste(ergebnisse.get("OgdDocumentReference")):
        meta = eintrag.get("Data", {}).get("Metadaten", {})
        tech = meta.get("Technisch", {})
        allg = meta.get("Allgemein", {})
        br = meta.get("Bundesrecht", {})
        kons = br.get("BrKons", {})
        dok_id = _text(tech.get("ID")) or ""
        link = _text(br.get("Eli")) or RIS_DOKUMENT_LINK.format(id=dok_id)
        liste.append(
            Dokument(
                id=dok_id,
                kurztitel=_text(br.get("Kurztitel")) or _text(br.get("Titel")) or "(ohne Titel)",
                abkuerzung=_text(kons.get("Abkuerzung")),
                gesetzesnummer=_text(kons.get("Gesetzesnummer")) or "",
                typ=_text(kons.get("Typ")),
                paragraf_bezeichnung=_text(kons.get("ArtikelParagraphAnlage")),
                inkrafttreten=_text(kons.get("Inkrafttretensdatum")),
                ausserkrafttreten=_text(kons.get("Ausserkrafttretensdatum")),
                geaendert=_text(allg.get("Geaendert")),
                kundmachungsorgan=_text(kons.get("Kundmachungsorgan")),
                link=link,
                xml_url=_text(_xml_url(eintrag)),
            )
        )
    return liste


# ---------------------------------------------------------------- XML -> Text


def _lokal(tag: str) -> str:
    """'{http://www.bka.gv.at}absatz' -> 'absatz'"""
    return tag.rsplit("}", 1)[-1]


# Nummern wie "§ 1." oder "1." stehen im RIS-XML in eigenen Elementen, direkt
# vor dem Text ("<symbol>1.</symbol>ihre ..."). Danach braucht es ein Leerzeichen.
_NUMMERN_TAGS = {"gldsym", "symbol"}


def _sammle(element: ET.Element, teile: list[str]) -> None:
    if element.text:
        teile.append(element.text)
    for kind in element:
        _sammle(kind, teile)
        if _lokal(kind.tag) in _NUMMERN_TAGS:
            teile.append(" ")
        if kind.tail:
            teile.append(kind.tail)


def _zeile(element: ET.Element) -> str:
    teile: list[str] = []
    _sammle(element, teile)
    return re.sub(r"\s+", " ", "".join(teile)).strip()


def text_aus_xml(inhalt: bytes) -> str:
    """Holt den eigentlichen Gesetzestext aus dem RIS-XML.

    Im RIS-XML stehen auch Kopfzeilen, Fußzeilen und Metadaten. Der echte
    Text ist mit dem Attribut ct="text" markiert. Wir nehmen nur diese
    Elemente, in der Reihenfolge, in der sie im Dokument stehen.
    """
    try:
        wurzel = ET.fromstring(inhalt)
    except ET.ParseError as e:
        raise ValueError(f"kein gültiges XML: {e}") from None

    zeilen: list[str] = []

    def laufe(element: ET.Element) -> None:
        if element.get("ct") == "text":
            zeile = _zeile(element)
            if zeile:
                zeilen.append(zeile)
            return  # Kinder stecken schon in der Zeile
        for kind in element:
            if _lokal(kind.tag) in ("layoutdaten", "metadaten"):
                continue
            laufe(kind)

    laufe(wurzel)
    if not zeilen:
        raise ValueError("im Dokument wurde kein Gesetzestext gefunden")
    return "\n\n".join(zeilen)
