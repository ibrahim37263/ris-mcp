"""Tests gegen das echte RIS (braucht Internet).

Alle Tests teilen sich EINEN Client, damit die 2-Sekunden-Pause zwischen
Anfragen eingehalten wird. Diese Tests dauern deshalb ca. 30 Sekunden.

Nur Offline-Tests laufen lassen:   uv run pytest -m "not live"
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from ris_mcp.client import GesetzNichtGefunden, RisClient

pytestmark = [pytest.mark.live, pytest.mark.asyncio(loop_scope="session")]


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def ris():
    client = RisClient()
    yield client
    await client.schliessen()


async def test_suche_strafgesetzbuch(ris):
    gesetze, treffer = await ris.gesetze_suchen("Strafgesetzbuch")
    assert treffer > 0
    stgb = [g for g in gesetze if g.abkuerzung == "StGB"]
    assert stgb, "StGB sollte gefunden werden"
    assert stgb[0].gesetzesnummer == "10002296"
    assert stgb[0].link.startswith("https://www.ris.bka.gv.at/")


async def test_suche_abgb_abkuerzung(ris):
    gesetze, _ = await ris.gesetze_suchen("ABGB")
    assert any(g.gesetzesnummer == "10001622" for g in gesetze)


async def test_abgb_paragraf_1(ris):
    p = await ris.paragraf_abrufen("ABGB", "1")
    assert p.gesetz == "Allgemeines bürgerliches Gesetzbuch"
    assert "Der Inbegriff der Gesetze" in p.text
    assert p.inkrafttreten == "1812-01-01"


async def test_stgb_paragraf_75(ris):
    p = await ris.paragraf_abrufen("StGB", "75")
    assert "Wer einen anderen tötet" in p.text
    assert "ris.bka.gv.at" in p.link


async def test_stgb_107a_mit_buchstabe(ris):
    p = await ris.paragraf_abrufen("StGB", "§ 107a")
    assert p.paragraf == "§ 107a"
    assert "Beharrliche Verfolgung" in p.text


async def test_alte_fassung_gab_es_noch_nicht(ris):
    # § 107a StGB (Stalking) gibt es erst seit 2006 - im Jahr 2000 also nicht.
    with pytest.raises(GesetzNichtGefunden):
        await ris.paragraf_abrufen("StGB", "107a", "2000-01-01")


async def test_unbekanntes_gesetz(ris):
    with pytest.raises(GesetzNichtGefunden):
        await ris.gesetze_suchen("Quatschgesetzxyz")
