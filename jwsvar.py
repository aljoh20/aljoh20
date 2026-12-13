#!/usr/bin/env python3
"""jwsvar – svar til Vagttårnsstudiet, direkte ind i JW Library.

Henter ugens studieartikel fra wol.jw.org, lader Claude skrive korte forslag
til kommentarer og kan lægge dem ind i svarfelterne i en JW Library-backup.
Den nye backup gendanner du i appen, og så står svarene i de gule felter.

Eksempler:
    python3 jwsvar.py                                  # vis svar for denne uge
    python3 jwsvar.py --backup min.jwlibrary           # læg svarene ind i appen
    python3 jwsvar.py --dato 2026-12-13 --backup min.jwlibrary
    python3 jwsvar.py --kun-spørgsmål                  # kun artiklen, ingen AI
    python3 jwsvar.py --svar-fil svar.json --backup min.jwlibrary  # færdige svar

Kræver pakken `anthropic` (pip install anthropic) og en API-nøgle i
ANTHROPIC_API_KEY – undtagen med --kun-spørgsmål og --svar-fil.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

WOL = "https://wol.jw.org"
SPROG = "da/wol/{side}/r9/lp-d"  # dansk
MODEL = "claude-opus-5-5"
MÅNEDER = ["januar", "februar", "marts", "april", "maj", "juni", "juli", "august",
           "september", "oktober", "november", "december"]


# --------------------------------------------------------------------------
# Hentning
# --------------------------------------------------------------------------

def hent(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jwsvar)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# Henvisninger (fx "w05 15/3 28 § 3") – teksten der henvises til
# --------------------------------------------------------------------------
def _ren_html(t: str) -> str:
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", t, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def _hent_med_url(url: str) -> tuple:
    """Hent en side og returnér (endelig URL efter videresendelse, html)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jwsvar)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.geturl(), r.read().decode("utf-8", errors="replace")


def find_henvisninger(side: str) -> list:
    """Alle publikations-henvisninger på siden som (navn, url) i rækkefølge (ikke sange)."""
    ud, set_ = [], set()
    for m in re.finditer(r'<a href="(/da/wol/pc/[^"]+)"[^>]*>(.*?)</a>', side, re.S):
        navn = _ren_html(m.group(2))
        if navn and not navn.lower().startswith("sang nr") and m.group(1) not in set_:
            set_.add(m.group(1))
            ud.append((navn, WOL + m.group(1)))
    return ud


def hent_henvisning(url: str, maks: int = 4000) -> tuple:
    """Hent den tekst en henvisning peger på. wol.jw.org sender videre til dokumentet med
    #h=FRA:0-TIL:0, som er de paragraffer (data-pid) der henvises til."""
    endelig, side = _hent_med_url(url)
    m = re.search(r"<title>(.*?)</title>", side, re.S)
    titel = _ren_html(m.group(1)).replace(" — Watchtower ONLINE LIBRARY", "") if m else ""
    h = re.search(r"#h=(\d+)(?::\d+)?(?:-(\d+))?", endelig)
    if not h:
        return titel, ""
    fra, til = int(h.group(1)), int(h.group(2) or h.group(1))
    if til > fra:
        til -= 1  # "22:0-23:0" betyder fra paragraf 22 til starten af 23
    dele = []
    for m in re.finditer(r'<(p|h\d|li)\b[^>]*data-pid="(\d+)"[^>]*>(.*?)</\1>', side, re.S):
        if fra <= int(m.group(2)) <= til:
            dele.append(_ren_html(m.group(3)))
    return titel, "\n".join(d for d in dele if d)[:maks]


def find_fodnoter(side: str) -> list:
    """Fodnoterne i artiklen (fx "Navnene i artiklen er ændret.")."""
    return [_ren_html(m.group(1)) for m in
            re.finditer(r'<div[^>]*id="footnote\d+"[^>]*>(.*?)</div>', side, re.S)]


def find_læs(side: str) -> list:
    """Skriftsteder der læses op ("Læs ...") som (navn, url)."""
    ud = []
    for m in re.finditer(r'<a href="(/da/wol/bc/[^"]+)"[^>]*class="b"[^>]*>(.*?)</a>', side, re.S):
        før = _ren_html(side[max(0, m.start() - 60):m.start()])
        if før.endswith(("Læs", "(Læs", "– Læs")):
            ud.append((_ren_html(m.group(2)), WOL + m.group(1)))
    return ud


def find_bibellæsning(side: str) -> Optional[tuple]:
    """Ugens bibellæsning i arbejdshæftet (overskriften, fx "EZEKIEL 3-4") som (navn, url)."""
    m = re.search(r'<h2[^>]*>\s*<a href="(/da/wol/bc/[^"]+)"[^>]*>(.*?)</a>', side, re.S)
    return (_ren_html(m.group(2)), WOL + m.group(1)) if m else None


def _kapitel_vers(side: str, bog: int, kap: int, fra: int, til: int) -> str:
    starter = [(int(m.group(1)), m.start()) for m in
               re.finditer(rf'<span id="v{bog}-{kap}-(\d+)-1"', side)]
    slut_side = side.find("</article>")
    ud = []
    for n, (vers, start) in enumerate(starter):
        if not fra <= vers <= til:
            continue
        slut = starter[n + 1][1] if n + 1 < len(starter) else (slut_side if slut_side > 0 else len(side))
        stykke = side[start:slut]
        stykke = re.sub(r'<a [^>]*class="(?:b|fn)[^"]*"[^>]*>.*?</a>', "", stykke, flags=re.S)
        ud.append(_ren_html(stykke))
    return " ".join(ud)


def hent_skriftsted(url: str, maks: int = 30000) -> str:
    """Bibelteksten et skriftsted-link peger på (kan gå over flere kapitler)."""
    endelig, side = _hent_med_url(url)
    m = re.search(r"#v=(\d+):(\d+):(\d+)(?:-(\d+):(\d+):(\d+))?", endelig)
    if not m:
        return ""
    bog, k1, v1 = int(m.group(1)), int(m.group(2)), int(m.group(3))
    k2, v2 = (int(m.group(5)), int(m.group(6))) if m.group(4) else (k1, v1)
    dele = []
    for kap in range(k1, k2 + 1):
        if kap != k1:
            side = hent(f"{WOL}/da/wol/b/r9/lp-d/nwtsty/{bog}/{kap}")
        tekst = _kapitel_vers(side, bog, kap, v1 if kap == k1 else 1, v2 if kap == k2 else 999)
        dele.append((f"[Kapitel {kap}] " if k2 > k1 else "") + tekst)
    return "\n".join(dele)[:maks]


def kilder_som_tekst(side: str, maks: int = 4000) -> str:
    """Det der henvises til på siden, til at bygge svarene på: fodnoter, skriftsteder der
    skal læses, ugens bibellæsning (arbejdshæftet) og andre publikationer."""
    ud = ["", "# Kilder der henvises til", ""]
    fodnoter = find_fodnoter(side)
    if fodnoter:
        ud += ["## Fodnoter"] + fodnoter + [""]
    læsning = find_bibellæsning(side) if "pub-mwb" in side else None
    skrift = ([læsning] if læsning else []) + find_læs(side)
    for navn, url in skrift:
        try:
            tekst = hent_skriftsted(url)
        except OSError as e:
            tekst = f"(kunne ikke hentes: {e})"
        if tekst:
            ud += [f"## {navn}", tekst, ""]
    for navn, url in find_henvisninger(side):
        try:
            titel, tekst = hent_henvisning(url, maks)
        except OSError as e:
            titel, tekst = "", f"(kunne ikke hentes: {e})"
        if tekst:
            ud += [f"## {navn} – {titel}", tekst, ""]
    return "\n".join(ud)


def ugens_url(dato: dt.date) -> str:
    år, uge, _ = dato.isocalendar()
    return f"{WOL}/{SPROG.format(side='meetings')}/{år}/{uge}"


def ugens_søndag(dato: dt.date) -> dt.date:
    """Søndagen i den (mandag-søndag) uge som datoen ligger i – bruges som navn på svarfilen."""
    return dato + dt.timedelta(days=6 - dato.weekday())


DELE = {"vagttaarn": "Vagttårnsstudiet", "arbejdshaefte": "Arbejdshæftet (midtugemødet)",
        "bibelstudie": "Menighedsbibelstudiet (midtugemødet)"}


def find_del_url(dato: dt.date, del_: str) -> str:
    """Find URL'en til en mødedel i ugen med datoen: vagttaarn, arbejdshaefte eller bibelstudie."""
    uge = hent(ugens_url(dato))
    if del_ == "vagttaarn":
        return find_artikel_url(uge)
    m = re.search(r'<a href="(/da/wol/d/[^"]+)"[^>]*pub-mwb', uge)
    if not m:
        raise RuntimeError("Fandt ikke ugens arbejdshæfte på mødesiden.")
    mwb_url = WOL + m.group(1)
    if del_ == "arbejdshaefte":
        return mwb_url
    mwb = hent(mwb_url)
    i = mwb.find("Menighedsbibelstudiet")
    if i < 0:
        raise RuntimeError("Fandt ikke menighedsbibelstudiet i arbejdshæftet.")
    j = mwb.find("Afsluttende bemærkninger", i)
    links = [u for u, navn in re.findall(r'href="(/da/wol/pc/[^"]+)"[^>]*>(.*?)</a>',
                                         mwb[i:j if j > 0 else len(mwb)], re.S)
             if not _ren_html(navn).lower().startswith("sang nr")]
    # Studiet kan bestå af flere links (fx "intro til sektion 2, tidslinje og kap. 22", eller
    # "gwt bog 26 § 1-6, boks 26-A"). Vælg dokumentet med svarfelter, og husk ugens afsnit.
    valgt, afsnit, hele = None, [], False
    for u in links:
        endelig, side = _hent_med_url(WOL + u)
        m = re.search(r"/wol/d/[^/]+/[^/]+/(\d+)", endelig)
        if not m or (valgt and m.group(1) != valgt):
            continue
        if not valgt and 'class="gen-field"' not in side:
            continue
        valgt = m.group(1)
        h = re.search(r"#h=([\d:,-]+)", endelig)
        if not h or int(re.match(r"\d+", h.group(1)).group()) <= 2:
            hele = True  # linket dækker hele dokumentet
        else:
            afsnit.append(h.group(1))
    if not valgt:
        raise RuntimeError("Fandt ingen svarfelter i ugens menighedsbibelstudie.")
    return f"{WOL}/da/wol/d/r9/lp-d/{valgt}" + ("" if hele or not afsnit else "#h=" + ",".join(afsnit))


def find_artikel_url(uge_html: str) -> str:
    i = uge_html.find("Vagttårnsstudiet")
    if i < 0:
        raise RuntimeError("Fandt ikke 'Vagttårnsstudiet' på ugens mødeside.")
    m = re.search(r'href="(/da/wol/d/[^"]+)"', uge_html[i:])
    if not m:
        raise RuntimeError("Fandt ikke linket til studieartiklen.")
    return WOL + m.group(1)


# --------------------------------------------------------------------------
# Parsing af artiklen
# --------------------------------------------------------------------------

@dataclass
class Spørgsmål:
    tekst: str
    felt: Optional[str] = None          # id på svarfeltet i appen, fx "tt47"
    paragraffer: list = field(default_factory=list)


@dataclass
class Artikel:
    titel: str = ""
    tema: str = ""
    uge: str = ""
    sange: list = field(default_factory=list)
    spørgsmål: list = field(default_factory=list)
    ramme_titel: str = ""
    gennemgang: list = field(default_factory=list)  # spørgsmål i rammen til sidst
    url: str = ""
    dokument: Optional[int] = None      # MEPS-dokument-id, fx 2026566
    udgave: Optional[int] = None        # IssueTagNumber, fx 20260900
    nøgle: str = "w"                    # KeySymbol, fx "w", "mwb" eller "wcg"
    andre: list = field(default_factory=list)   # svarfelter uden for studiespørgsmålene
    linjer: list = field(default_factory=list)  # hele teksten, med [felt-id] ved felterne

    def alle_felter(self) -> list:
        return [s for s in self.spørgsmål + self.gennemgang + self.andre if s.felt]


class _Parser(HTMLParser):
    """Samler tekst for hvert element med data-pid inde i <article>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.i_artikel = 0
        self.blokke: list = []   # [tag, attrs, tekstdele]
        self._stak: list = []
        self._sidste_pid = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "article":
            self.i_artikel += 1
        if not self.i_artikel:
            return
        if tag == "img" and (a.get("alt") or "").strip():
            # Billedbeskrivelsen (alt-teksten) gør det muligt at svare på spørgsmål om billedet.
            self.blokke.append(["p", {"class": "billede", "data-pid": self._sidste_pid},
                                ["Billede: " + a["alt"].strip()]])
        elif tag == "textarea" and self._stak:
            self._stak[-1][1]["_felt"] = a.get("id")
        elif "data-pid" in a and tag in ("p", "h1", "h2", "h3", "div"):
            self._sidste_pid = a["data-pid"]
            self._stak.append([tag, a, []])
            self.blokke.append(self._stak[-1])
        elif tag == "h2" and not self._stak:  # rammens overskrift har ingen data-pid
            self._stak.append([tag, a, []])
            self.blokke.append(self._stak[-1])

    def handle_endtag(self, tag):
        if tag == "article":
            self.i_artikel -= 1
        if self._stak and self._stak[-1][0] == tag:
            self._stak.pop()

    def handle_data(self, data):
        if self._stak:
            self._stak[-1][2].append(data)


def _ren(t: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def _udgave(side: str, nøgle: str = "w") -> Optional[int]:
    mønster = {"w": r"vagttårnet-(\d{4})/studieudgave/([a-zæøå]+)",
               "mwb": r"arbejdshæfte-til-tjenestemødet-(\d{4})/([a-zæøå]+)"}.get(nøgle)
    if not mønster:
        return 0  # bøger har ingen udgave
    m = re.search(mønster, html.unescape(side))
    if m and m.group(2) in MÅNEDER:
        return int(m.group(1)) * 10000 + (MÅNEDER.index(m.group(2)) + 1) * 100
    return None


def _intervaller(url: str) -> list:
    """'#h=10:0-16:0,108:0-128:0' -> [(10, 15), (108, 127)] (data-pid-intervaller)."""
    h = re.search(r"#h=([\d:,-]+)", url)
    ud = []
    for del_ in (h.group(1).split(",") if h else []):
        tal = [int(x) for x in re.findall(r"(\d+)(?::\d+)?", del_)]
        if tal:
            fra, til = tal[0], (tal[1] if len(tal) > 1 else tal[0])
            ud.append((fra, til - 1 if til > fra else til))
    return ud


def _ugens_afsnit(blokke: list, url: str) -> Optional[set]:
    """Hvilke blokke der hører til ugens afsnit (None = hele dokumentet). Et spørgsmål og
    dets svarfelt hører med hvis paragraffen lige efter dem gør."""
    iv = _intervaller(url)
    if not iv:
        return None

    def pid(n):
        try:
            return int(blokke[n][1].get("data-pid") or -1)
        except ValueError:
            return -1

    def inde(p):
        return any(a <= p <= b for a, b in iv)

    med = set()
    for n, (tag, a, _) in enumerate(blokke):
        if inde(pid(n)):
            med.add(n)
            continue
        klasse = a.get("class", "") or ""
        if "gen-field" in klasse or "qu" in klasse.split():
            for m in range(n + 1, len(blokke)):
                k2 = blokke[m][1].get("class", "") or ""
                if "gen-field" in k2 or "qu" in k2.split() or k2 == "billede":
                    continue
                if inde(pid(m)):
                    med.add(n)
                break
    return med


def parse_artikel(side: str, url: str = "") -> Artikel:
    p = _Parser()
    p.feed(side)
    blokke = [(tag, a, _ren("".join(t))) for tag, a, t in p.blokke]
    art = Artikel(url=url)
    m = re.search(r"/wol/d/[^/]+/[^/]+/(\d+)", url) or re.search(r"docId-(\d+)", side)
    if m:
        art.dokument = int(m.group(1))
    m = re.search(r"docId-%s[^\"]*?\bpub-([a-z]+)\b" % art.dokument, side) if art.dokument else None
    m = m or re.search(r"\bpub-([a-z]+)\b", side)
    if m:
        art.nøgle = m.group(1)
    art.udgave = _udgave(side, art.nøgle)
    m = re.search(r"<title>([^<&]+)", side)
    if m:
        art.titel = _ren(m.group(1))
    spm: dict = {}
    brugt: set = set()
    sidste = ""
    i_ramme = False
    med = _ugens_afsnit(blokke, url)
    for n, (tag, a, tekst) in enumerate(blokke):
        klasse = a.get("class", "") or ""
        if med is not None and n not in med and tag != "h1" and "contextTtl" not in klasse:
            continue
        if klasse == "billede":
            art.linjer.append(tekst)
            continue
        if "gen-field" in klasse and a.get("_felt"):
            art.linjer.append(f"[{a['_felt']}]")
            if a["_felt"] not in brugt:
                art.andre.append(Spørgsmål(sidste, a["_felt"]))
            continue
        if tekst and tekst not in ("Dit svar", "Dine svar"):
            art.linjer.append(tekst)
            sidste = tekst
        næste = next((b[1] for b in blokke[n + 1:] if b[1].get("class") != "billede"), {})
        felt = næste.get("_felt") if "gen-field" in (næste.get("class") or "") else None
        if tag == "h1":
            art.titel = tekst
        elif "themeScrp" in klasse:
            art.tema = tekst
        elif "contextTtl" in klasse:
            art.uge = tekst
        elif tekst.upper().startswith("SANG NR"):
            art.sange.append("Sang nr." + tekst[len("SANG NR."):])
        elif "boxTtl" in klasse:
            i_ramme = True
            art.ramme_titel = tekst
        elif "qu" in klasse.split():
            brugt.add(felt)
            s = Spørgsmål(tekst, felt)
            spm[a["data-pid"]] = s
            art.spørgsmål.append(s)
        elif a.get("data-rel-pid"):
            for rel in re.findall(r"\d+", a["data-rel-pid"]):
                if rel in spm:
                    spm[rel].paragraffer.append(tekst)
        elif i_ramme and felt and tag == "p":
            brugt.add(felt)
            art.gennemgang.append(Spørgsmål(tekst, felt))
    art.andre = [s for s in art.andre if s.felt not in brugt]
    if not art.alle_felter():
        raise RuntimeError("Fandt ingen svarfelter i artiklen.")
    return art


# --------------------------------------------------------------------------
# Udskrift
# --------------------------------------------------------------------------

def som_tekst(art: Artikel, felter: bool = False) -> str:
    """Artiklen som Markdown. Med felter=True står feltets id ved hvert spørgsmål."""
    def ov(s):
        return f"[{s.felt}] {s.tekst}" if felter and s.felt else s.tekst
    if not art.spørgsmål:  # fx arbejdshæfte eller bog: hele teksten med felterne
        linjer = [l for l in art.linjer if felter or not re.fullmatch(r"\[tt\d+\]", l)]
        return f"# {art.titel}\n\n" + "\n\n".join(linjer) + "\n"
    ud = [art.uge, f"# {art.titel}", f"*{art.tema}*", " · ".join(art.sange), ""]
    for s in art.spørgsmål:
        ud += [f"## {ov(s)}", ""]
        for par in s.paragraffer:
            ud += [par, ""]
    if art.gennemgang:
        ud += [f"## {art.ramme_titel}", ""]
        ud += [f"- {ov(g)}" for g in art.gennemgang]
    # Bokse, billedtekster og "Fokus" står ikke under et spørgsmål, men hører med til artiklen
    vist = "\n".join(ud)
    andet = [l for l in art.linjer if l not in vist and not re.fullmatch(r"\[tt\d+\]", l)
             and not l.upper().startswith("SANG NR") and l not in (art.titel, art.uge, art.tema)]
    if andet:
        ud += ["", "## Bokse, billedtekster og andet i artiklen", ""] + andet
    return "\n".join(ud).strip() + "\n"


def svar_som_markdown(art: Artikel, svar: dict) -> str:
    ud = [f"# {art.titel}", f"*{art.tema}*" if art.tema else "", ""]
    for s in art.spørgsmål + art.andre:
        ud += [f"**{s.tekst}**", svar.get(s.felt, "(intet svar)").replace("• ", "- "), ""]
    if art.gennemgang:
        ud += [f"### {art.ramme_titel}", ""]
        for g in art.gennemgang:
            ud += [f"**{g.tekst}**", svar.get(g.felt, "").replace("• ", "- "), ""]
    return "\n".join(ud).strip() + "\n"


# --------------------------------------------------------------------------
# Svar med Claude
# --------------------------------------------------------------------------

SYSTEM = """Du hjælper et af Jehovas Vidner med at forberede kommentarer til Vagttårnsstudiet.

Du får artiklen med studiespørgsmål og paragraffer. Hvert spørgsmål står med
id'et på svarfeltet i firkantede parenteser, fx [tt47].

Til møderne giver flere personer en kort kommentar til hver paragraf. Skriv derfor for hvert
felt 2-3 KORTE kommentar-muligheder på dansk, som hver dækker et forskelligt punkt, så man
kan vælge et punkt der ikke allerede er sagt:
- Hver mulighed er ca. 25-40 ord (15-35 sekunder at sige), med egne ord, ikke afskrift.
- Den første svarer direkte på spørgsmålet. De næste tager fx et skriftsted fra paragraffen
  (gerne det der står "Læs" ved), en anvendelse eller et eksempel.
- Hver mulighed står på sin egen linje og starter med "• ".
- Har spørgsmålet (a) og (b), så skal hver del have mindst én mulighed, mærket "(a)" / "(b)".
- Tilføj gerne sidst en ekstra mulighed der starter med "• Interessant: ": noget sjovt eller
  interessant, fx historisk baggrund, betydningen af et græsk eller hebraisk ord, eller et
  beslægtet bibelsk eksempel. Kun fakta du er helt sikker på. Spring over hvis intet passer.
- Spørgsmålene i rammen til sidst: 1 mulighed hver (ingen "Interessant").
- Ren tekst uden Markdown, for svaret skal stå i et tekstfelt i appen.
- Står der en henvisning ved spørgsmålet (fx "w05 15/3 28 § 3"), finder du teksten under
  "Kilder der henvises til". Byg svaret på den kilde, med dens forklaringer og fakta.

Giv svar til hvert eneste felt-id."""


SKEMA = {
    "type": "object",
    "properties": {
        "svar": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"felt": {"type": "string"}, "svar": {"type": "string"}},
                "required": ["felt", "svar"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["svar"],
    "additionalProperties": False,
}


def lav_svar(art: Artikel, model: str = MODEL, effort: str = "medium", kilder: str = "") -> dict:
    """Returnerer {felt-id: svar}."""
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("Pakken 'anthropic' mangler. Installér den med: pip install anthropic")

    print("Claude skriver svarene …", file=sys.stderr)
    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": SKEMA}},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": som_tekst(art, felter=True) + kilder}],
    ) as stream:
        besked = stream.get_final_message()
    if besked.stop_reason == "refusal":
        raise RuntimeError("Claude afviste at svare på denne artikel.")
    if besked.stop_reason == "max_tokens":
        raise RuntimeError("Svaret blev afkortet – prøv igen.")
    tekst = "".join(b.text for b in besked.content if b.type == "text")
    data = json.loads(tekst)
    return {s["felt"]: s["svar"].strip() for s in data["svar"]}


# --------------------------------------------------------------------------
# Skriv svarene ind i en JW Library-backup
# --------------------------------------------------------------------------

def _tidsstempel() -> str:
    # Samme format som appen bruger, fx 2026-12-06T11:27:26Z
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_sted(db: sqlite3.Connection, art: Artikel) -> int:
    # JW Library gemmer svarfelternes Location UDEN sprog (MepsLanguage NULL). Rækker med
    # sprog bruges til andet (historik o.l.), og svar knyttet til dem vises ikke i appen.
    r = db.execute("SELECT LocationId FROM Location WHERE KeySymbol=? AND DocumentId=? "
                   "AND Track IS NULL AND Type=0 AND MepsLanguage IS NULL",
                   (art.nøgle, art.dokument)).fetchone()
    if r:
        return r[0]
    if art.udgave is None:
        raise RuntimeError("Kunne ikke finde udgaven (måned) for dokumentet.")
    cur = db.execute(
        "INSERT INTO Location (BookNumber, ChapterNumber, DocumentId, Track, IssueTagNumber, "
        "KeySymbol, MepsLanguage, Type, Title) VALUES (NULL, NULL, ?, NULL, ?, ?, NULL, 0, '')",
        (art.dokument, art.udgave, art.nøgle))
    return cur.lastrowid


def skriv_til_backup(ind: str, ud: str, art: Artikel, svar: dict,
                     overskriv: bool = False) -> tuple:
    """Lav en kopi af backuppen med svarene i felterne. Returnerer (skrevet, sprunget_over)."""
    if not zipfile.is_zipfile(ind):
        raise RuntimeError(f"{ind} er ikke en .jwlibrary-backup.")
    if os.path.abspath(ind) == os.path.abspath(ud):
        raise RuntimeError("Den nye backup skal have et andet navn end den gamle.")
    if not art.dokument:
        raise RuntimeError("Kunne ikke finde artiklens dokument-nummer.")
    with tempfile.TemporaryDirectory(prefix="jwsvar-") as tmp:
        with zipfile.ZipFile(ind) as z:
            z.extractall(tmp)
            navne = z.namelist()
        manifest_sti = os.path.join(tmp, "manifest.json")
        manifest = json.load(open(manifest_sti, encoding="utf-8"))
        db_navn = (manifest.get("userDataBackup") or {}).get("databaseName", "userData.db")
        db_sti = os.path.join(tmp, db_navn)
        db = sqlite3.connect(db_sti)
        try:
            tabeller = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "InputField" not in tabeller:
                raise RuntimeError("Backuppen er fra en for gammel version af JW Library "
                                   "(ingen svarfelter). Opdatér appen og lav en ny backup.")
            sted = _find_sted(db, art)
            skrevet, sprunget = 0, 0
            for felt, tekst in svar.items():
                if not tekst:
                    continue
                findes = db.execute("SELECT Value FROM InputField WHERE LocationId=? AND TextTag=?",
                                    (sted, felt)).fetchone()
                if findes and findes[0].strip() and not overskriv:
                    sprunget += 1
                    continue
                db.execute("INSERT OR REPLACE INTO InputField (LocationId, TextTag, Value) "
                           "VALUES (?, ?, ?)", (sted, felt, tekst))
                skrevet += 1
            nu = _tidsstempel()
            if "LastModified" in tabeller:
                db.execute("UPDATE LastModified SET LastModified=?", (nu,))
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # alt skrevet ind i selve filen
        finally:
            db.close()

        ub = manifest.setdefault("userDataBackup", {})
        ub["lastModifiedDate"] = nu
        ub["hash"] = hashlib.sha256(open(db_sti, "rb").read()).hexdigest()
        manifest["creationDate"] = dt.date.today().isoformat()
        manifest["name"] = os.path.basename(ud)
        with open(manifest_sti, "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, separators=(",", ":"))

        midl = ud + ".tmp"
        with zipfile.ZipFile(midl, "w", zipfile.ZIP_DEFLATED) as z:
            for navn in navne:
                sti = os.path.join(tmp, navn)
                if os.path.exists(sti):
                    z.write(sti, navn)
                else:  # fx en tom userData.db-journal som sqlite har fjernet
                    z.writestr(navn, b"")
        shutil.move(midl, ud)
    return skrevet, sprunget


# --------------------------------------------------------------------------
# Kommandolinje
# --------------------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(
        prog="jwsvar",
        description="Hent ugens Vagttårnsstudie, lav forslag til svar og læg dem ind i JW Library.")
    p.add_argument("--dato", help="En dato i den ønskede uge (ÅÅÅÅ-MM-DD). Standard: i dag")
    p.add_argument("--url", help="Brug denne artikel-URL fra wol.jw.org i stedet")
    p.add_argument("--backup", help="Din .jwlibrary-backup – svarene lægges ind i en kopi af den")
    p.add_argument("--ny-backup", help="Navn på den nye backup (standard: <navn>_med_svar.jwlibrary)")
    p.add_argument("--overskriv", action="store_true",
                   help="Overskriv svar du selv har skrevet i felterne")
    p.add_argument("--svar-fil", action="append",
                   help="Brug færdige svar fra en JSON-fil i stedet for Claude (kan gentages)")
    p.add_argument("--del", dest="del_", default="vagttaarn", choices=list(DELE),
                   help="Hvilken del af ugens møder (standard: vagttaarn)")
    p.add_argument("--skabelon", help="Gem en tom svar-skabelon (JSON) med alle felter og spørgsmål")
    p.add_argument("--kun-spørgsmål", "--kun-sporgsmaal", dest="kun", action="store_true",
                   help="Vis kun spørgsmål og paragraffer – ingen AI-svar")
    p.add_argument("--kilder", action="store_true",
                   help="Hent også teksten fra henvisningerne (fx w05 15/3 28 § 3)")
    p.add_argument("--ud", help="Gem svarene som tekst i denne fil (.md eller .json)")
    p.add_argument("--model", default=MODEL, help=f"Claude-model (standard: {MODEL})")
    p.add_argument("--grundighed", default="medium", choices=["low", "medium", "high"],
                   help="Hvor grundigt Claude tænker (standard: medium)")
    args = p.parse_args(argv)

    # Flere svar-filer (fx Vagttårn + arbejdshæfte + bibelstudie) lægges ind én efter én
    if args.svar_fil and len(args.svar_fil) > 1:
        if not args.backup:
            print("Fejl: flere --svar-fil kræver --backup.", file=sys.stderr)
            return 1
        ny = args.ny_backup or re.sub(r"(\.jwlibrary)?$", "_med_svar.jwlibrary",
                                      args.backup, count=1)
        with tempfile.TemporaryDirectory() as tmp:
            kilde = args.backup
            for i, fil in enumerate(args.svar_fil):
                mål = ny if i == len(args.svar_fil) - 1 else os.path.join(tmp, f"{i}.jwlibrary")
                ekstra = ["--overskriv"] if args.overskriv else []
                kode = main(["--svar-fil", fil, "--backup", kilde, "--ny-backup", mål] + ekstra)
                if kode:
                    return kode
                kilde = mål
        return 0

    try:
        fil_data = None
        if args.svar_fil:
            fil_data = json.load(open(args.svar_fil[0], encoding="utf-8"))
        if args.url:
            url = args.url
        elif isinstance(fil_data, dict) and fil_data.get("url") and not args.dato:
            url = fil_data["url"]
        else:
            dato = dt.date.fromisoformat(args.dato) if args.dato else dt.date.today()
            url = find_del_url(dato, args.del_)
        side = hent(url)
        art = parse_artikel(side, url)
        print(f"{art.titel} ({art.uge})\n{url}\n", file=sys.stderr)

        if args.skabelon:
            felter = {s.felt: s.tekst for s in art.alle_felter()}
            with open(args.skabelon, "w", encoding="utf-8") as f:
                json.dump({"artikel": art.titel, "uge": art.uge, "url": url,
                           "spørgsmål": felter, "svar": {k: "" for k in felter}},
                          f, ensure_ascii=False, indent=2)
            print(f"Skabelon gemt i {args.skabelon}", file=sys.stderr)
            return 0

        if args.kun:
            tekst = som_tekst(art)
            if args.kilder:
                tekst += kilder_som_tekst(side)
            if args.ud:
                open(args.ud, "w", encoding="utf-8").write(tekst)
            else:
                print(tekst)
            return 0

        if args.svar_fil:
            svar = fil_data.get("svar", fil_data) if isinstance(fil_data, dict) else fil_data
        else:
            svar = lav_svar(art, args.model, args.grundighed, kilder_som_tekst(side))
        mangler = [s.tekst for s in art.alle_felter() if not svar.get(s.felt)]
        if mangler:
            print(f"Advarsel: intet svar til {len(mangler)} spørgsmål.", file=sys.stderr)

        if args.ud:
            with open(args.ud, "w", encoding="utf-8") as f:
                if args.ud.endswith(".json"):
                    json.dump({"artikel": art.titel, "url": url, "svar": svar}, f,
                              ensure_ascii=False, indent=2)
                else:
                    f.write(svar_som_markdown(art, svar))
            print(f"Gemt i {args.ud}", file=sys.stderr)
        elif not args.backup:
            print(svar_som_markdown(art, svar))

        if args.backup:
            ny = args.ny_backup or re.sub(r"(\.jwlibrary)?$", "_med_svar.jwlibrary",
                                          args.backup, count=1)
            skrevet, sprunget = skriv_til_backup(args.backup, ny, art, svar, args.overskriv)
            print(f"\n{skrevet} svar lagt ind i {ny}", file=sys.stderr)
            if sprunget:
                print(f"{sprunget} felter havde allerede dit eget svar og blev ikke ændret "
                      "(brug --overskriv for at erstatte dem).", file=sys.stderr)
            print("Åbn filen på telefonen og vælg JW Library → Gendan backup.", file=sys.stderr)
        return 0
    except (RuntimeError, ValueError, OSError, KeyError, sqlite3.DatabaseError) as e:
        print(f"Fejl: {e}", file=sys.stderr)
        return 1
    except Exception as e:  # fx fejl fra Anthropic-API'et
        if "authentication" in str(e).lower():
            print("Fejl: ingen API-nøgle. Sæt den med: export ANTHROPIC_API_KEY=din-nøgle\n"
                  "(nøgle fås på console.anthropic.com) – eller brug --kun-spørgsmål.",
                  file=sys.stderr)
        else:
            print(f"Fejl: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
