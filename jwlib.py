#!/usr/bin/env python3
"""jwlib – kommandolinjeværktøj til JW Library-backupfiler (.jwlibrary).

Læser din backup (kun læsning, filen ændres aldrig) og lader dig se, søge i
og eksportere noter, understregninger, bogmærker og tags.

Kræver kun Python 3.8+ (ingen ekstra pakker), så det kører også på mobilen,
fx i Termux (Android) eller a-Shell / Pyto (iPhone/iPad).

Eksempler:
    python3 jwlib.py backup.jwlibrary info
    python3 jwlib.py backup.jwlibrary noter --søg kærlighed
    python3 jwlib.py backup.jwlibrary noter --tag Tale --bog Johannes
    python3 jwlib.py backup.jwlibrary understregninger --farve gul
    python3 jwlib.py backup.jwlibrary eksport noter.md
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import os
import re
import sqlite3
import sys
import tempfile
import zipfile
from dataclasses import asdict, dataclass, field
from typing import Iterable, Iterator, Optional

__version__ = "1.0.0"

BIBELBØGER = [
    "1 Mosebog", "2 Mosebog", "3 Mosebog", "4 Mosebog", "5 Mosebog",
    "Josua", "Dommerne", "Ruth", "1 Samuel", "2 Samuel", "1 Kongebog",
    "2 Kongebog", "1 Krønikebog", "2 Krønikebog", "Ezra", "Nehemias",
    "Esther", "Job", "Salmerne", "Ordsprogene", "Prædikeren", "Højsangen",
    "Esajas", "Jeremias", "Klagesangene", "Ezekiel", "Daniel", "Hoseas",
    "Joel", "Amos", "Obadias", "Jonas", "Mika", "Nahum", "Habakkuk",
    "Zefanias", "Haggaj", "Zakarias", "Malakias",
    "Mattæus", "Markus", "Lukas", "Johannes", "Apostelgerninger",
    "Romerne", "1 Korinther", "2 Korinther", "Galaterne", "Efeserne",
    "Filipperne", "Kolossenserne", "1 Thessaloniker", "2 Thessaloniker",
    "1 Timotheus", "2 Timotheus", "Titus", "Filemon", "Hebræerne", "Jakob",
    "1 Peter", "2 Peter", "1 Johannes", "2 Johannes", "3 Johannes", "Judas",
    "Åbenbaringen",
]

FARVER = {0: "ingen", 1: "gul", 2: "grøn", 3: "blå", 4: "lilla", 5: "lyserød", 6: "orange"}
FARVE_ANSI = {1: "93", 2: "92", 3: "94", 4: "95", 5: "91", 6: "33"}


# --------------------------------------------------------------------------
# Datamodel
# --------------------------------------------------------------------------

@dataclass
class Sted:
    """Hvor i en publikation noget hører til."""
    bog: Optional[int] = None
    kapitel: Optional[int] = None
    vers: Optional[int] = None
    publikation: Optional[str] = None  # KeySymbol, fx "nwtsty" eller "w"
    udgave: Optional[int] = None       # IssueTagNumber, fx 20240100
    dokument: Optional[int] = None     # DocumentId
    titel: Optional[str] = None

    def tekst(self) -> str:
        if self.bog:
            navn = BIBELBØGER[self.bog - 1] if 1 <= self.bog <= 66 else f"Bog {self.bog}"
            s = navn
            if self.kapitel:
                s += f" {self.kapitel}"
                if self.vers:
                    s += f":{self.vers}"
            return s
        dele = []
        if self.titel:
            dele.append(self.titel)
        pub = self.publikation or ""
        if self.udgave:
            pub += f" {self.udgave}"
        if pub.strip():
            dele.append(f"[{pub.strip()}]")
        elif self.dokument:
            dele.append(f"[dok. {self.dokument}]")
        return " ".join(dele) or "(ukendt sted)"


@dataclass
class Note:
    id: int
    titel: str
    indhold: str
    sted: Sted
    tags: list = field(default_factory=list)
    farve: Optional[str] = None
    ændret: Optional[str] = None
    oprettet: Optional[str] = None


@dataclass
class Understregning:
    id: int
    farve: str
    sted: Sted
    vers: list = field(default_factory=list)


@dataclass
class Bogmærke:
    id: int
    plads: int
    titel: str
    uddrag: str
    sted: Sted


# --------------------------------------------------------------------------
# Indlæsning af backup
# --------------------------------------------------------------------------

class BackupFejl(Exception):
    pass


class Backup:
    """En åbnet .jwlibrary-fil (eller en udpakket userData.db)."""

    def __init__(self, sti: str):
        if not os.path.exists(sti):
            raise BackupFejl(f"Filen findes ikke: {sti}")
        self.sti = sti
        self.manifest: dict = {}
        self._tmpdir: Optional[tempfile.TemporaryDirectory] = None
        db_sti = self._find_db(sti)
        # Åbn skrivebeskyttet, så backuppen aldrig kan ændres.
        uri = "file:" + db_sti.replace("?", "%3f").replace("#", "%23") + "?mode=ro"
        self.db = sqlite3.connect(uri, uri=True)
        self.db.row_factory = sqlite3.Row
        self._kolonner: dict = {}

    def _find_db(self, sti: str) -> str:
        if zipfile.is_zipfile(sti):
            with zipfile.ZipFile(sti) as z:
                navne = z.namelist()
                if "manifest.json" in navne:
                    with contextlib.suppress(ValueError):
                        self.manifest = json.loads(z.read("manifest.json").decode("utf-8"))
                db_navn = next((n for n in navne if n.lower().endswith(".db")), None)
                if not db_navn:
                    raise BackupFejl("Ingen database (userData.db) fundet i backupfilen.")
                self._tmpdir = tempfile.TemporaryDirectory(prefix="jwlib-")
                mål = os.path.join(self._tmpdir.name, "userData.db")
                with open(mål, "wb") as f:
                    f.write(z.read(db_navn))
                return mål
        with open(sti, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                raise BackupFejl("Filen er hverken en .jwlibrary-backup eller en SQLite-database.")
        return os.path.abspath(sti)

    def luk(self) -> None:
        self.db.close()
        if self._tmpdir:
            self._tmpdir.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.luk()

    # -- hjælpere ---------------------------------------------------------

    def kolonner(self, tabel: str) -> set:
        if tabel not in self._kolonner:
            try:
                rækker = self.db.execute(f'PRAGMA table_info("{tabel}")').fetchall()
            except sqlite3.DatabaseError:
                rækker = []
            self._kolonner[tabel] = {r["name"] for r in rækker}
        return self._kolonner[tabel]

    def har(self, tabel: str) -> bool:
        return bool(self.kolonner(tabel))

    def tæl(self, tabel: str) -> int:
        if not self.har(tabel):
            return 0
        return self.db.execute(f'SELECT COUNT(*) FROM "{tabel}"').fetchone()[0]

    def _steder(self) -> dict:
        if not self.har("Location"):
            return {}
        k = self.kolonner("Location")
        felter = ["LocationId"] + [c for c in (
            "BookNumber", "ChapterNumber", "DocumentId", "IssueTagNumber",
            "KeySymbol", "Title") if c in k]
        res = {}
        for r in self.db.execute(f'SELECT {", ".join(felter)} FROM Location'):
            d = dict(r)
            res[d["LocationId"]] = Sted(
                bog=d.get("BookNumber"),
                kapitel=d.get("ChapterNumber"),
                dokument=d.get("DocumentId"),
                udgave=d.get("IssueTagNumber") or None,
                publikation=d.get("KeySymbol"),
                titel=d.get("Title"),
            )
        return res

    # -- data -------------------------------------------------------------

    def tags(self) -> list:
        if not self.har("Tag"):
            return []
        k = self.kolonner("Tag")
        hvor = "WHERE Type <> 0" if "Type" in k else ""  # Type 0 = Favoritter
        rækker = self.db.execute(f"SELECT TagId, Name FROM Tag {hvor} ORDER BY Name COLLATE NOCASE")
        res = []
        for r in rækker:
            antal = 0
            if self.har("TagMap") and "NoteId" in self.kolonner("TagMap"):
                antal = self.db.execute(
                    "SELECT COUNT(*) FROM TagMap WHERE TagId=? AND NoteId IS NOT NULL",
                    (r["TagId"],)).fetchone()[0]
            res.append({"id": r["TagId"], "navn": r["Name"], "noter": antal})
        return res

    def noter(self) -> list:
        if not self.har("Note"):
            return []
        steder = self._steder()
        k = self.kolonner("Note")
        note_tags: dict = {}
        if self.har("Tag") and self.har("TagMap") and "NoteId" in self.kolonner("TagMap"):
            for r in self.db.execute(
                    "SELECT tm.NoteId, t.Name FROM TagMap tm JOIN Tag t ON t.TagId=tm.TagId "
                    "WHERE tm.NoteId IS NOT NULL ORDER BY tm.Position"):
                note_tags.setdefault(r["NoteId"], []).append(r["Name"])
        farver: dict = {}
        if self.har("UserMark") and "UserMarkId" in k:
            for r in self.db.execute("SELECT UserMarkId, ColorIndex FROM UserMark"):
                farver[r["UserMarkId"]] = r["ColorIndex"]

        res = []
        for r in self.db.execute("SELECT * FROM Note"):
            d = dict(r)
            base = steder.get(d.get("LocationId")) or Sted()
            sted = Sted(**asdict(base))
            if sted.bog and d.get("BlockType") == 2 and d.get("BlockIdentifier"):
                sted.vers = d["BlockIdentifier"]
            fi = farver.get(d.get("UserMarkId"))
            res.append(Note(
                id=d["NoteId"],
                titel=(d.get("Title") or "").strip(),
                indhold=(d.get("Content") or "").strip(),
                sted=sted,
                tags=note_tags.get(d["NoteId"], []),
                farve=FARVER.get(fi) if fi else None,
                ændret=d.get("LastModified"),
                oprettet=d.get("Created"),
            ))
        res.sort(key=_sorteringsnøgle)
        return res

    def understregninger(self) -> list:
        if not self.har("UserMark"):
            return []
        steder = self._steder()
        vers: dict = {}
        if self.har("BlockRange"):
            for r in self.db.execute(
                    "SELECT UserMarkId, BlockType, Identifier FROM BlockRange ORDER BY Identifier"):
                vers.setdefault(r["UserMarkId"], []).append(r["Identifier"])
        res = []
        for r in self.db.execute("SELECT UserMarkId, ColorIndex, LocationId FROM UserMark"):
            base = steder.get(r["LocationId"]) or Sted()
            sted = Sted(**asdict(base))
            v = sorted(set(vers.get(r["UserMarkId"], [])))
            if sted.bog and v:
                sted.vers = v[0]
            res.append(Understregning(
                id=r["UserMarkId"],
                farve=FARVER.get(r["ColorIndex"], str(r["ColorIndex"])),
                sted=sted,
                vers=v,
            ))
        res.sort(key=_sorteringsnøgle)
        return res

    def bogmærker(self) -> list:
        if not self.har("Bookmark"):
            return []
        steder = self._steder()
        k = self.kolonner("Bookmark")
        res = []
        for r in self.db.execute("SELECT * FROM Bookmark ORDER BY Slot"):
            d = dict(r)
            base = steder.get(d.get("LocationId")) or Sted()
            sted = Sted(**asdict(base))
            if sted.bog and d.get("BlockType") == 2 and d.get("BlockIdentifier"):
                sted.vers = d["BlockIdentifier"]
            pub = steder.get(d.get("PublicationLocationId")) if "PublicationLocationId" in k else None
            if pub and not sted.publikation:
                sted.publikation = pub.publikation
            res.append(Bogmærke(
                id=d["BookmarkId"],
                plads=d.get("Slot", 0) + 1,
                titel=(d.get("Title") or "").strip(),
                uddrag=(d.get("Snippet") or "").strip(),
                sted=sted,
            ))
        return res


def _sorteringsnøgle(x) -> tuple:
    s = x.sted
    if s.bog:
        return (0, s.bog, s.kapitel or 0, s.vers or 0, "", 0)
    return (1, 0, 0, 0, (s.publikation or "") + (s.titel or ""), s.dokument or 0)


# --------------------------------------------------------------------------
# Filtre
# --------------------------------------------------------------------------

def _normaliser(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def find_bog(navn: str) -> Optional[int]:
    """Find bognummer ud fra navn eller forkortelse, fx 'joh', '1 kor', '43'."""
    n = _normaliser(navn).replace(".", "")
    if n.isdigit():
        return int(n) if 1 <= int(n) <= 66 else None
    n = re.sub(r"^(\d)\s*", r"\1 ", n)
    for i, bog in enumerate(BIBELBØGER, 1):
        if _normaliser(bog) == n:
            return i
    for i, bog in enumerate(BIBELBØGER, 1):
        if _normaliser(bog).startswith(n):
            return i
    return None


def filtrer(elementer: Iterable, søg=None, tag=None, bog=None, kapitel=None,
            publikation=None, farve=None) -> Iterator:
    bognr = None
    if bog:
        bognr = find_bog(bog)
        if bognr is None:
            raise BackupFejl(f"Kender ikke bibelbogen '{bog}'.")
    for e in elementer:
        if bognr and e.sted.bog != bognr:
            continue
        if kapitel and e.sted.kapitel != kapitel:
            continue
        if publikation and _normaliser(e.sted.publikation or "") != _normaliser(publikation):
            continue
        if farve and _normaliser(getattr(e, "farve", None) or "") != _normaliser(farve):
            continue
        if tag:
            if not any(_normaliser(t) == _normaliser(tag) for t in getattr(e, "tags", [])):
                continue
        if søg:
            tekst = " ".join(str(v) for v in (
                getattr(e, "titel", ""), getattr(e, "indhold", ""),
                getattr(e, "uddrag", ""), e.sted.tekst()))
            if _normaliser(søg) not in _normaliser(tekst):
                continue
        yield e


# --------------------------------------------------------------------------
# Udskrift
# --------------------------------------------------------------------------

class Farve:
    def __init__(self, aktiv: bool):
        self.aktiv = aktiv

    def __call__(self, tekst: str, kode: str) -> str:
        return f"\033[{kode}m{tekst}\033[0m" if self.aktiv else tekst


def _bryd(tekst: str, bredde: int, indryk: str = "  ") -> str:
    import textwrap
    linjer = []
    for afsnit in tekst.splitlines() or [""]:
        linjer.extend(textwrap.wrap(afsnit, bredde - len(indryk)) or [""])
    return "\n".join(indryk + l for l in linjer)


def _bredde() -> int:
    try:
        return max(30, min(100, os.get_terminal_size().columns))
    except OSError:
        return 80


def vis_noter(noter: list, f: Farve, kort: bool = False) -> None:
    bredde = _bredde()
    for n in noter:
        hoved = f(n.sted.tekst(), "1;36")
        if n.titel:
            hoved += " – " + f(n.titel, "1")
        print(hoved)
        if n.tags:
            print("  " + f(" ".join("#" + t for t in n.tags), "35"))
        if n.indhold and not kort:
            print(_bryd(n.indhold, bredde))
        elif n.indhold:
            linje = n.indhold.splitlines()[0]
            print("  " + (linje[: bredde - 5] + "…" if len(linje) > bredde - 4 else linje))
        print()


def vis_understregninger(liste: list, f: Farve) -> None:
    ansi = {v: FARVE_ANSI.get(k, "0") for k, v in FARVER.items()}
    for u in liste:
        sted = u.sted
        if sted.bog and len(u.vers) > 1:
            tekst = f"{sted.tekst()}-{u.vers[-1]}"
        else:
            tekst = sted.tekst()
        print(f("■", ansi.get(u.farve, "0")) + f" {tekst}  ({u.farve})")


def vis_bogmærker(liste: list, f: Farve) -> None:
    for b in liste:
        print(f(f"[{b.plads}]", "1") + f" {b.titel or b.sted.tekst()}")
        if b.uddrag:
            print("    " + b.uddrag[:200])


# --------------------------------------------------------------------------
# Eksport
# --------------------------------------------------------------------------

def til_markdown(noter: list, titel: str = "Mine noter fra JW Library") -> str:
    ud = [f"# {titel}", ""]
    gruppe = None
    for n in noter:
        s = n.sted
        g = BIBELBØGER[s.bog - 1] if s.bog and 1 <= s.bog <= 66 else (s.publikation or "Andet")
        if g != gruppe:
            ud += [f"## {g}", ""]
            gruppe = g
        overskrift = s.tekst()
        if n.titel:
            overskrift += f" – {n.titel}"
        ud.append(f"### {overskrift}")
        if n.tags:
            ud.append(" ".join(f"`#{t}`" for t in n.tags))
        ud.append("")
        if n.indhold:
            ud += [n.indhold, ""]
    return "\n".join(ud).rstrip() + "\n"


def til_csv(noter: list) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["sted", "titel", "indhold", "tags", "publikation", "bog", "kapitel", "vers",
                "farve", "ændret"])
    for n in noter:
        s = n.sted
        w.writerow([s.tekst(), n.titel, n.indhold, ", ".join(n.tags), s.publikation or "",
                    s.bog or "", s.kapitel or "", s.vers or "", n.farve or "", n.ændret or ""])
    return buf.getvalue()


def til_json(data: list) -> str:
    def konv(o):
        d = asdict(o)
        d["sted"]["tekst"] = o.sted.tekst()
        return d
    return json.dumps([konv(x) for x in data], ensure_ascii=False, indent=2)


# --------------------------------------------------------------------------
# Kommandolinje
# --------------------------------------------------------------------------

def _filter_args(p: argparse.ArgumentParser, farve: bool = False, tag: bool = True) -> None:
    p.add_argument("-s", "--søg", "--sog", dest="søg", help="Søg efter tekst")
    if tag:
        p.add_argument("-t", "--tag", help="Kun med dette tag")
    p.add_argument("-b", "--bog", help="Bibelbog, fx 'Johannes', 'joh' eller '43'")
    p.add_argument("-k", "--kapitel", type=int, help="Kapitel (sammen med --bog)")
    p.add_argument("-p", "--publikation", help="Publikationssymbol, fx nwtsty eller w")
    if farve:
        p.add_argument("-f", "--farve", help="Farve: " + ", ".join(list(FARVER.values())[1:]))
    p.add_argument("-n", "--antal", type=int, help="Vis højst så mange")
    p.add_argument("--json", action="store_true", help="Udskriv som JSON")


def byg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="jwlib",
        description="Se, søg i og eksportér noter, understregninger og bogmærker "
                    "fra en JW Library-backup (.jwlibrary).",
    )
    p.add_argument("backup", help="Sti til .jwlibrary-filen (eller en userData.db)")
    p.add_argument("--ingen-farver", action="store_true", help="Slå farver i terminalen fra")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="kommando", metavar="KOMMANDO")

    sub.add_parser("info", help="Overblik over backuppen")

    n = sub.add_parser("noter", help="Vis noter")
    _filter_args(n)
    n.add_argument("--kort", action="store_true", help="Kun første linje af hver note")

    u = sub.add_parser("understregninger", aliases=["us"], help="Vis understregninger")
    _filter_args(u, farve=True, tag=False)

    bm = sub.add_parser("bogmærker", aliases=["bogmaerker", "bm"], help="Vis bogmærker")
    bm.add_argument("--json", action="store_true", help="Udskriv som JSON")

    sub.add_parser("tags", help="Vis alle tags og antal noter")

    e = sub.add_parser("eksport", help="Eksportér noter til fil (.md, .csv eller .json)")
    e.add_argument("fil", help="Destinationsfil; formatet vælges ud fra endelsen ('-' = skærm)")
    e.add_argument("--format", choices=["md", "csv", "json"], help="Tving et bestemt format")
    _filter_args(e)
    return p


def main(argv: Optional[list] = None) -> int:
    parser = byg_parser()
    args = parser.parse_args(argv)
    if not args.kommando:
        args.kommando = "info"
    farve = Farve(sys.stdout.isatty() and not args.ingen_farver and "NO_COLOR" not in os.environ)

    try:
        with Backup(args.backup) as b:
            return _kør(b, args, farve)
    except BackupFejl as e:
        print(f"Fejl: {e}", file=sys.stderr)
        return 1
    except (sqlite3.DatabaseError, zipfile.BadZipFile) as e:
        print(f"Fejl: kunne ikke læse backuppen ({e})", file=sys.stderr)
        return 1


def _begræns(liste: list, antal: Optional[int]) -> list:
    return liste[:antal] if antal else liste


def _kør(b: Backup, args, farve: Farve) -> int:
    k = args.kommando
    if k == "info":
        m = b.manifest
        print(farve("JW Library-backup", "1"))
        if m:
            print(f"  Navn:      {m.get('name', '')}")
            print(f"  Oprettet:  {m.get('creationDate', '')}")
            ud = m.get("userDataBackup") or {}
            if ud.get("deviceName"):
                print(f"  Enhed:     {ud['deviceName']}")
            if ud.get("schemaVersion"):
                print(f"  Skema:     v{ud['schemaVersion']}")
        print(f"  Noter:            {b.tæl('Note')}")
        print(f"  Understregninger: {b.tæl('UserMark')}")
        print(f"  Bogmærker:        {b.tæl('Bookmark')}")
        print(f"  Tags:             {len(b.tags())}")
        return 0

    if k == "noter":
        liste = _begræns(list(filtrer(b.noter(), args.søg, args.tag, args.bog, args.kapitel,
                                      args.publikation)), args.antal)
        if args.json:
            print(til_json(liste))
        else:
            vis_noter(liste, farve, args.kort)
            print(farve(f"{len(liste)} note(r)", "2"))
        return 0

    if k in ("understregninger", "us"):
        liste = _begræns(list(filtrer(b.understregninger(), args.søg, None, args.bog,
                                      args.kapitel, args.publikation, args.farve)), args.antal)
        if args.json:
            print(til_json(liste))
        else:
            vis_understregninger(liste, farve)
            print(farve(f"{len(liste)} understregning(er)", "2"))
        return 0

    if k in ("bogmærker", "bogmaerker", "bm"):
        liste = b.bogmærker()
        if args.json:
            print(til_json(liste))
        else:
            vis_bogmærker(liste, farve)
        return 0

    if k == "tags":
        for t in b.tags():
            print(f"{farve('#' + t['navn'], '35')}  ({t['noter']})")
        return 0

    if k == "eksport":
        liste = _begræns(list(filtrer(b.noter(), args.søg, args.tag, args.bog, args.kapitel,
                                      args.publikation)), args.antal)
        fmt = args.format or os.path.splitext(args.fil)[1].lstrip(".").lower() or "md"
        if fmt in ("markdown", "txt"):
            fmt = "md"
        if fmt not in ("md", "csv", "json"):
            raise BackupFejl(f"Ukendt format '{fmt}'. Brug .md, .csv eller .json")
        indhold = {"md": til_markdown, "csv": til_csv, "json": til_json}[fmt](liste)
        if args.fil == "-":
            sys.stdout.write(indhold)
        else:
            with open(args.fil, "w", encoding="utf-8", newline="") as fh:
                fh.write(indhold)
            print(f"Eksporterede {len(liste)} note(r) til {args.fil}", file=sys.stderr)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
