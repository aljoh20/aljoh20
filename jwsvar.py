#!/usr/bin/env python3
"""jwsvar – hent ugens Vagttårnsstudie fra wol.jw.org og lav forslag til svar.

Eksempler:
    python3 jwsvar.py                    # denne uges artikel, med svar fra Claude
    python3 jwsvar.py --dato 2026-12-13  # artiklen for ugen med den dato
    python3 jwsvar.py --kun-spørgsmål    # bare spørgsmål og paragraffer (ingen AI)
    python3 jwsvar.py --ud svar.md       # gem svarene i en fil

Svarene laves med Claude (Anthropic API). Det kræver pakken `anthropic`
(pip install anthropic) og en API-nøgle i ANTHROPIC_API_KEY.
Uden nøgle kan du stadig bruge --kun-spørgsmål.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import os
import re
import sys
import urllib.request
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Optional

WOL = "https://wol.jw.org"
SPROG = "da/wol/{side}/r9/lp-d"  # dansk
MODEL = "claude-opus-5-5"


# --------------------------------------------------------------------------
# Hentning
# --------------------------------------------------------------------------

def hent(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (jwsvar)"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def ugens_url(dato: dt.date) -> str:
    år, uge, _ = dato.isocalendar()
    return f"{WOL}/{SPROG.format(side='meetings')}/{år}/{uge}"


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
    pid: str
    tekst: str
    paragraffer: list = field(default_factory=list)


@dataclass
class Artikel:
    titel: str = ""
    tema: str = ""
    uge: str = ""
    sange: list = field(default_factory=list)
    spørgsmål: list = field(default_factory=list)
    gennemgang: list = field(default_factory=list)  # spørgsmål i rammen til sidst
    url: str = ""


class _Parser(HTMLParser):
    """Samler tekst for hvert element med data-pid inde i <article>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.i_artikel = 0
        self.blokke: list = []   # (tag, attrs, tekst)
        self._stak: list = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "article":
            self.i_artikel += 1
        if not self.i_artikel:
            return
        if "data-pid" in a and tag in ("p", "h1", "h2", "h3", "div"):
            self._stak.append([tag, a, []])
            self.blokke.append(self._stak[-1])
        elif tag == "h2" and not self._stak:
            # rammens overskrift har ingen data-pid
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


def parse_artikel(side: str, url: str = "") -> Artikel:
    p = _Parser()
    p.feed(side)
    blokke = [(tag, a, _ren("".join(t))) for tag, a, t in p.blokke]
    art = Artikel(url=url)
    spm: dict = {}
    i_ramme = False
    for n, (tag, a, tekst) in enumerate(blokke):
        klasse = a.get("class", "") or ""
        næste_er_svarfelt = n + 1 < len(blokke) and "gen-field" in (blokke[n + 1][1].get("class") or "")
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
            art.gennemgang.append(tekst)
        elif "qu" in klasse.split():
            s = Spørgsmål(a["data-pid"], tekst)
            spm[a["data-pid"]] = s
            art.spørgsmål.append(s)
        elif a.get("data-rel-pid"):
            for rel in re.findall(r"\d+", a["data-rel-pid"]):
                if rel in spm:
                    spm[rel].paragraffer.append(tekst)
        elif i_ramme and næste_er_svarfelt and tag == "p":
            art.gennemgang.append(tekst)
    if len(art.gennemgang) < 2:  # første element er rammens titel
        art.gennemgang = []
    if not art.spørgsmål:
        raise RuntimeError("Fandt ingen studiespørgsmål i artiklen.")
    return art


# --------------------------------------------------------------------------
# Udskrift
# --------------------------------------------------------------------------

def som_tekst(art: Artikel) -> str:
    ud = [f"# {art.titel}", f"*{art.tema}*", " · ".join(art.sange), ""]
    if art.uge:
        ud.insert(0, art.uge)
    for s in art.spørgsmål:
        ud += [f"## {s.tekst}", ""]
        for par in s.paragraffer:
            ud += [par, ""]
    if art.gennemgang:
        ud += [f"## {art.gennemgang[0]}", ""]
        ud += [f"- {g}" for g in art.gennemgang[1:]]
    return "\n".join(ud).rstrip() + "\n"


# --------------------------------------------------------------------------
# Svar med Claude
# --------------------------------------------------------------------------

SYSTEM = """Du hjælper et af Jehovas Vidner med at forberede kommentarer til Vagttårnsstudiet.

For hvert studiespørgsmål skriver du et kort forslag til en kommentar på dansk:
- Svar på spørgsmålet ud fra den tilhørende paragraf, med egne ord (ikke afskrift).
- 2-4 sætninger, så det kan siges på ca. 30 sekunder.
- Nævn gerne et skriftsted fra paragraffen i parentes, især når der står "Læs".
- Hvis spørgsmålet har (a) og (b), så svar på hver del for sig.
- Til spørgsmålene i rammen til sidst (gennemgang) giver du ét kort svar hver.

Brug dette format i Markdown og intet andet:

**<spørgsmålet>**
<svar>

Start med en overskrift med artiklens titel og temaskriftsted."""


def lav_svar(art: Artikel, model: str = MODEL, effort: str = "medium") -> str:
    try:
        import anthropic
    except ImportError:
        raise RuntimeError("Pakken 'anthropic' mangler. Installér den med: pip install anthropic")

    client = anthropic.Anthropic()
    with client.beta.messages.stream(
        model=model,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": effort},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        messages=[{"role": "user", "content": som_tekst(art)}],
    ) as stream:
        for tekst in stream.text_stream:
            print(tekst, end="", flush=True)
        svar = stream.get_final_message()
    print()
    if svar.stop_reason == "refusal":
        raise RuntimeError("Claude afviste at svare på denne artikel.")
    if svar.stop_reason == "max_tokens":
        print("(Advarsel: svaret blev afkortet)", file=sys.stderr)
    return "".join(b.text for b in svar.content if b.type == "text")


# --------------------------------------------------------------------------
# Kommandolinje
# --------------------------------------------------------------------------

def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(
        prog="jwsvar",
        description="Hent ugens Vagttårnsstudie fra wol.jw.org og lav forslag til svar.")
    p.add_argument("--dato", help="En dato i den ønskede uge (ÅÅÅÅ-MM-DD). Standard: i dag")
    p.add_argument("--url", help="Brug denne artikel-URL fra wol.jw.org i stedet")
    p.add_argument("--kun-spørgsmål", "--kun-sporgsmaal", dest="kun", action="store_true",
                   help="Vis kun spørgsmål og paragraffer – ingen AI-svar")
    p.add_argument("--ud", help="Gem resultatet i denne fil (fx svar.md)")
    p.add_argument("--model", default=MODEL, help=f"Claude-model (standard: {MODEL})")
    p.add_argument("--grundighed", default="medium", choices=["low", "medium", "high"],
                   help="Hvor grundigt Claude tænker (standard: medium)")
    args = p.parse_args(argv)

    try:
        if args.url:
            url = args.url
        else:
            dato = dt.date.fromisoformat(args.dato) if args.dato else dt.date.today()
            url = find_artikel_url(hent(ugens_url(dato)))
        art = parse_artikel(hent(url), url)
        print(f"Henter: {art.titel} ({art.uge})\n{url}\n", file=sys.stderr)

        if args.kun:
            resultat = som_tekst(art)
            if not args.ud:
                print(resultat)
        else:
            if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
                print("Bemærk: ANTHROPIC_API_KEY er ikke sat – forsøger andre login-metoder.",
                      file=sys.stderr)
            resultat = lav_svar(art, args.model, args.grundighed)

        if args.ud:
            with open(args.ud, "w", encoding="utf-8") as f:
                f.write(resultat)
            print(f"Gemt i {args.ud}", file=sys.stderr)
        return 0
    except (RuntimeError, ValueError, OSError) as e:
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
