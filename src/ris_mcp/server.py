"""Der MCP-Server: macht aus dem RIS-Client zwei Werkzeuge für Claude.

Start:  uv run ris-mcp     (spricht MCP über stdin/stdout)
"""

from __future__ import annotations

import logging

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import __version__

from .client import (
    Gesetz,
    Paragraf,
    RisClient,
    RisFehler,
)

HINWEIS = (
    "Keine Rechtsberatung. Wiedergabe des Originaltexts aus dem RIS ohne Auslegung. "
    "Die konsolidierte Fassung im RIS ist rechtlich unverbindlich; verbindlich ist nur "
    "das authentische Bundesgesetzblatt."
)
QUELLE = (
    "Quelle: Rechtsinformationssystem des Bundes (RIS), Bundeskanzleramt Österreich, "
    "https://www.ris.bka.gv.at, Lizenz CC BY 4.0. Dieses Werkzeug ist inoffiziell."
)

mcp = MCPServer(
    "ris-mcp",
    version=__version__,
    instructions=(
        "Dieser Server liefert österreichisches Bundesrecht (konsolidierte Fassung) aus dem "
        "offiziellen RIS. Gib Gesetzestexte wörtlich wieder und nenne immer den Link zur "
        "RIS-Seite. " + HINWEIS + " Wenn jemand rechtlichen Rat braucht, verweise auf "
        "Anwältinnen/Anwälte oder Beratungsstellen."
    ),
)

# Beide Werkzeuge lesen nur (nichts wird verändert) und fragen eine externe Quelle ab.
NUR_LESEN = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=True)

_client: RisClient | None = None


def _hole_client() -> RisClient:
    # Ein einziger Client für den ganzen Server -> die 2-Sekunden-Drossel gilt überall.
    global _client
    if _client is None:
        _client = RisClient()
    return _client


def _fussnote() -> str:
    return f"\n\n---\n{HINWEIS}\n{QUELLE}"


def formatiere_gesetze(gesetze: list[Gesetz], treffer: int, begriff: str) -> str:
    anzahl = "1 Gesetz" if len(gesetze) == 1 else f"{len(gesetze)} Gesetze"
    zeilen = [f"Gefundene Bundesgesetze zu '{begriff}' ({anzahl}):", ""]
    for g in gesetze:
        abk = f" ({g.abkuerzung})" if g.abkuerzung else ""
        zeilen.append(f"- {g.kurztitel}{abk} - Gesetzesnummer {g.gesetzesnummer}")
        zeilen.append(f"  RIS: {g.link}")
    if treffer > 100:
        zeilen += [
            "",
            f"Hinweis: Das RIS hat {treffer} Paragrafen-Treffer, ausgewertet wurden die ersten 100. "
            "Ein genauerer Suchbegriff findet eventuell weitere Gesetze.",
        ]
    return "\n".join(zeilen) + _fussnote()


def formatiere_paragraf(p: Paragraf) -> str:
    abk = f" ({p.abkuerzung})" if p.abkuerzung else ""
    zeilen = [
        f"{p.gesetz}{abk}, {p.paragraf}",
        f"Fassung vom: {p.fassung_vom}",
        f"In Kraft seit: {p.inkrafttreten or 'unbekannt'}",
    ]
    if p.ausserkrafttreten:
        zeilen.append(f"Außer Kraft ab: {p.ausserkrafttreten}")
    if p.zuletzt_geaendert:
        zeilen.append(f"Dokument im RIS zuletzt geändert: {p.zuletzt_geaendert}")
    if p.kundmachungsorgan:
        zeilen.append(f"Kundmachung: {p.kundmachungsorgan}")
    zeilen += [
        f"RIS-Seite des Paragrafen: {p.link}",
        f"Ganzes Gesetz im RIS: {p.link_gesetz}",
        "",
        "Originaltext:",
        "",
        p.text,
    ]
    return "\n".join(zeilen) + _fussnote()


@mcp.tool(annotations=NUR_LESEN)
async def gesetz_suchen(begriff: str, fassung_vom: str | None = None) -> str:
    """Sucht österreichische Bundesgesetze nach Titel, Abkürzung oder Stichwort im Titel.

    Args:
        begriff: z.B. "Strafgesetzbuch", "ABGB", "Mietrecht"
        fassung_vom: optionales Datum JJJJ-MM-TT; ohne Angabe gilt heute

    Liefert Name, Abkürzung, Gesetzesnummer und Link zur RIS-Seite. Keine Rechtsberatung.
    """
    try:
        gesetze, treffer = await _hole_client().gesetze_suchen(begriff, fassung_vom)
    except RisFehler as e:
        return f"Fehler: {e}" + _fussnote()
    return formatiere_gesetze(gesetze, treffer, begriff)


@mcp.tool(annotations=NUR_LESEN)
async def paragraf_abrufen(gesetz: str, paragraf: str, fassung_vom: str | None = None) -> str:
    """Holt den Originaltext eines Paragrafen eines österreichischen Bundesgesetzes.

    Args:
        gesetz: Abkürzung ("StGB", "ABGB"), Kurztitel oder Gesetzesnummer ("10002296")
        paragraf: Paragrafennummer, z.B. "1", "75", "107a"
        fassung_vom: optionales Datum JJJJ-MM-TT für eine frühere Fassung; ohne Angabe gilt heute

    Liefert den Text wörtlich, mit Fassung/Datum und Link zur RIS-Seite. Keine Rechtsberatung.
    """
    try:
        p = await _hole_client().paragraf_abrufen(gesetz, paragraf, fassung_vom)
    except RisFehler as e:
        return f"Fehler: {e}" + _fussnote()
    return formatiere_paragraf(p)


def main() -> None:
    # httpx würde sonst jede einzelne Anfrage ins Protokoll schreiben.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    mcp.run()  # Standard: stdio, so wie Claude Desktop es erwartet


if __name__ == "__main__":
    main()
