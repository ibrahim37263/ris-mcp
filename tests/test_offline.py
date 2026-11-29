"""Tests ohne Internet.

Die Dateien in tests/fixtures/ sind echte, gespeicherte Antworten des RIS
(StGB § 75 und ABGB § 1). Wir spielen sie über einen "falschen" HTTP-Transport
ab, damit die Tests immer gleich laufen - auch ohne Netz.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from ris_mcp.client import (
    GesetzNichtGefunden,
    RateLimitErreicht,
    RisClient,
    RisFehler,
    SchnittstelleNichtErreichbar,
    UngueltigeEingabe,
    normiere_paragraf,
    pruefe_datum,
)
from ris_mcp.parser import dokumente_aus_antwort, text_aus_xml
from ris_mcp.server import HINWEIS, formatiere_paragraf

FIXTURES = Path(__file__).parent / "fixtures"


def lade(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def client_mit(handler) -> RisClient:
    """RisClient, der statt ins Internet zu unserer Funktion 'handler' geht."""
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return RisClient(http=http, abstand=0)  # in Tests keine 2-Sekunden-Pause nötig


def ris_simulator(request: httpx.Request) -> httpx.Response:
    """Antwortet wie das RIS, aber aus den gespeicherten Dateien."""
    url = str(request.url)
    if url.endswith(".xml"):
        name = "stgb_p75.xml" if "NOR12029618" in url else "abgb_p1.xml"
        return httpx.Response(200, content=lade(name))
    p = request.url.params
    if p.get("Titel") == "StGB" and p.get("Abschnitt.Von") == "75":
        return httpx.Response(200, content=lade("suche_stgb_p75.json"))
    if p.get("Gesetzesnummer") == "10001622" and p.get("Abschnitt.Von") == "1":
        return httpx.Response(200, content=lade("suche_abgb_p1.json"))
    return httpx.Response(200, content=lade("suche_leer.json"))


# ------------------------------------------------------------ Parser


def test_parser_liest_metadaten_stgb_75():
    dok = dokumente_aus_antwort(json.loads(lade("suche_stgb_p75.json")))
    assert len(dok) == 1
    d = dok[0]
    assert d.kurztitel == "Strafgesetzbuch"
    assert d.abkuerzung == "StGB"
    assert d.gesetzesnummer == "10002296"
    assert d.paragraf_bezeichnung == "§ 75"
    assert d.inkrafttreten == "1975-01-01"
    assert d.link.startswith("https://www.ris.bka.gv.at/eli/")
    assert d.xml_url and d.xml_url.endswith("NOR12029618.xml")


def test_xml_text_stgb_75():
    text = text_aus_xml(lade("stgb_p75.xml"))
    assert "Mord" in text
    assert "Wer einen anderen tötet" in text
    # Kopf-/Fußzeilen und Metadaten gehören nicht zum Text
    assert "Bundesrecht konsolidiert" not in text
    assert "Kundmachungsorgan" not in text


def test_xml_text_abgb_1():
    text = text_aus_xml(lade("abgb_p1.xml"))
    assert "Der Inbegriff der Gesetze" in text
    assert text.startswith("Einleitung.")


def test_leerzeichen_nach_nummer():
    xml = (
        b'<risdok xmlns="http://www.bka.gv.at"><nutzdaten><absatz ct="text">'
        b"<symbol>1.</symbol>ihre r\xc3\xa4umliche N\xc3\xa4he aufsucht,</absatz>"
        b"</nutzdaten></risdok>"
    )
    assert text_aus_xml(xml) == "1. ihre räumliche Nähe aufsucht,"


def test_kaputtes_xml():
    with pytest.raises(ValueError):
        text_aus_xml(b"<das ist kein xml")


# ------------------------------------------------------------ Eingaben


@pytest.mark.parametrize("ein,aus", [("75", "75"), ("§ 75", "75"), ("§107A", "107a"), (" 1 ", "1")])
def test_paragraf_normieren(ein, aus):
    assert normiere_paragraf(ein) == aus


@pytest.mark.parametrize("schlecht", ["", "abc", "§", "12345", "1-3"])
def test_paragraf_ungueltig(schlecht):
    with pytest.raises(UngueltigeEingabe):
        normiere_paragraf(schlecht)


def test_datum():
    assert pruefe_datum("2024-01-31") == "2024-01-31"
    assert len(pruefe_datum(None)) == 10
    with pytest.raises(UngueltigeEingabe):
        pruefe_datum("31.01.2024")


# ------------------------------------------------------------ Client


async def test_paragraf_stgb_75_ueber_abkuerzung():
    c = client_mit(ris_simulator)
    p = await c.paragraf_abrufen("StGB", "75", "2026-01-01")
    assert p.gesetz == "Strafgesetzbuch"
    assert p.paragraf == "§ 75"
    assert p.fassung_vom == "2026-01-01"
    assert "Wer einen anderen tötet" in p.text
    assert "ris.bka.gv.at" in p.link
    assert p.link_gesetz.endswith("Gesetzesnummer=10002296")


async def test_abgb_1_filtert_novellen_artikel_weg():
    # Die echte Antwort enthält auch "Art. 10 § 1" und "Art. 18 § 1" aus anderen Gesetzen.
    c = client_mit(ris_simulator)
    p = await c.paragraf_abrufen("10001622", "1")
    assert p.paragraf == "§ 1"
    assert p.abkuerzung == "ABGB"
    assert "Der Inbegriff der Gesetze" in p.text


async def test_ausgabe_hat_hinweis_und_link():
    c = client_mit(ris_simulator)
    ausgabe = formatiere_paragraf(await c.paragraf_abrufen("StGB", "75"))
    assert "Keine Rechtsberatung" in ausgabe
    assert HINWEIS in ausgabe
    assert "https://www.ris.bka.gv.at" in ausgabe
    assert "CC BY 4.0" in ausgabe


async def test_gesetz_nicht_gefunden():
    c = client_mit(ris_simulator)
    with pytest.raises(GesetzNichtGefunden):
        await c.paragraf_abrufen("Gibtsnichtgesetz", "1")
    with pytest.raises(GesetzNichtGefunden):
        await c.gesetze_suchen("gibtsnichtxyz")


async def test_rate_limit():
    c = client_mit(lambda r: httpx.Response(429))
    with pytest.raises(RateLimitErreicht):
        await c.gesetze_suchen("ABGB")


async def test_serverfehler():
    c = client_mit(lambda r: httpx.Response(500))
    with pytest.raises(SchnittstelleNichtErreichbar):
        await c.gesetze_suchen("ABGB")


async def test_nicht_erreichbar():
    def kein_netz(request):
        raise httpx.ConnectError("kein Netz", request=request)

    c = client_mit(kein_netz)
    with pytest.raises(SchnittstelleNichtErreichbar):
        await c.gesetze_suchen("ABGB")


async def test_zeitueberschreitung():
    def zu_langsam(request):
        raise httpx.ReadTimeout("zu langsam", request=request)

    c = client_mit(zu_langsam)
    with pytest.raises(SchnittstelleNichtErreichbar):
        await c.paragraf_abrufen("StGB", "75")


async def test_fehlermeldung_vom_ris():
    c = client_mit(lambda r: httpx.Response(200, content=lade("antwort_fehler.json")))
    with pytest.raises(RisFehler, match="Schema Validation"):
        await c.gesetze_suchen("ABGB")


async def test_drossel_wartet_zwei_sekunden():
    import time

    http = httpx.AsyncClient(transport=httpx.MockTransport(ris_simulator))
    c = RisClient(http=http, abstand=0.3)  # kurz gehalten, Prinzip ist gleich
    start = time.monotonic()
    await c.paragraf_abrufen("StGB", "75")  # = 2 Anfragen (Suche + Text)
    await c.paragraf_abrufen("StGB", "75")  # = 2 Anfragen
    # 4 Anfragen -> mindestens 3 Pausen
    assert time.monotonic() - start >= 0.9
