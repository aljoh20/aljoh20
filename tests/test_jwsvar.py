"""Tests af jwsvar med lille, kunstig HTML og backup i samme struktur som de rigtige."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jwsvar  # noqa: E402

UGE = '<h2>Vagttårnsstudiet</h2><ul><li><a href="/da/wol/d/r9/lp-d/123">x</a></li></ul>'

ARTIKEL = """<html><body>
<a href="/da/wol/library/r9/lp-d/alle-publikationer/vagtt&#229;rnet/vagtt&#229;rnet-2026/studieudgave/november">x</a>
<article>
<p class="contextTtl" data-pid="1">1.-7. JANUAR 2027</p>
<p data-pid="2">SANG NR. 1 Jehovas egenskaber</p>
<h1 data-pid="3">En prøveartikel</h1>
<p class="themeScrp" data-pid="4">“Gud er kærlighed.” – 1. JOH. 4:8.</p>
<p class="qu" data-pid="40">1. Hvad er Gud?</p>
<div class="gen-field" data-pid="41"><label>Dit svar</label><textarea id="tt47"></textarea></div>
<p data-pid="7" data-rel-pid="[40]">Gud er <a href="#">kærlighed</a>.</p>
<p class="qu" data-pid="42">2-3. (a) Hvorfor? (b) Hvordan?</p>
<div class="gen-field" data-pid="43"><textarea id="tt51"></textarea></div>
<p data-pid="8" data-rel-pid="[42]">2 Fordi.</p>
<p data-pid="9" data-rel-pid="[42]">3 Sådan.</p>
<div class="boxTtl" data-pid="29"><h2>HVAD SVARER DU?</h2></div>
<p data-pid="30">Hvad er Gud?</p><div class="gen-field" data-pid="31"><textarea id="tt26"></textarea></div>
<p data-pid="38">SANG NR. 2 Slut</p>
</article></body></html>"""

SKEMA = """
CREATE TABLE Location (LocationId INTEGER PRIMARY KEY, BookNumber INTEGER, ChapterNumber INTEGER,
  DocumentId INTEGER, Track INTEGER, IssueTagNumber INTEGER NOT NULL DEFAULT 0, KeySymbol TEXT,
  MepsLanguage INTEGER, Type INTEGER NOT NULL, Title TEXT,
  UNIQUE(KeySymbol, IssueTagNumber, MepsLanguage, DocumentId, Track, Type));
CREATE TABLE InputField (LocationId INTEGER NOT NULL, TextTag TEXT NOT NULL, Value TEXT NOT NULL,
  PRIMARY KEY (LocationId, TextTag));
CREATE TABLE LastModified (LastModified TEXT NOT NULL);
INSERT INTO LastModified VALUES ('2026-01-01T00:00:00+01:00');
INSERT INTO Location VALUES (1, 43, 3, NULL, NULL, 0, 'nwtsty', 7, 0, 'Johannes 3');
INSERT INTO Location VALUES (2, NULL, NULL, 999, NULL, 20260100, 'w', 7, 0, 'Andet');
"""


class TestParser(unittest.TestCase):
    def test_find_url(self):
        self.assertEqual(jwsvar.find_artikel_url(UGE), "https://wol.jw.org/da/wol/d/r9/lp-d/123")

    def test_ugens_url(self):
        self.assertTrue(jwsvar.ugens_url(dt.date(2026, 12, 6)).endswith("/2026/49"))

    def test_parse(self):
        a = jwsvar.parse_artikel(ARTIKEL, "https://wol.jw.org/da/wol/d/r9/lp-d/123")
        self.assertEqual(a.titel, "En prøveartikel")
        self.assertEqual((a.dokument, a.udgave), (123, 20261100))
        self.assertEqual(a.sange, ["Sang nr. 1 Jehovas egenskaber", "Sang nr. 2 Slut"])
        self.assertEqual([s.felt for s in a.spørgsmål], ["tt47", "tt51"])
        self.assertEqual(a.spørgsmål[0].paragraffer, ["Gud er kærlighed."])
        self.assertEqual(len(a.spørgsmål[1].paragraffer), 2)
        self.assertEqual(a.ramme_titel, "HVAD SVARER DU?")
        self.assertEqual([(g.tekst, g.felt) for g in a.gennemgang], [("Hvad er Gud?", "tt26")])
        self.assertIn("## [tt47] 1. Hvad er Gud?", jwsvar.som_tekst(a, felter=True))


class TestHenvisninger(unittest.TestCase):
    def test_finder_henvisninger(self):
        side = ('<p>(<a href="/da/wol/pc/r9/lp-d/1/2/0"><em>w05</em> 15/3 28 § 3</a>)</p>'
                '<a href="/da/wol/bc/r9/lp-d/1/0/0">Dom 16:5</a>'
                '<a href="/da/wol/pc/r9/lp-d/1/2/0"><em>w05</em> igen</a>')
        self.assertEqual(jwsvar.find_henvisninger(side),
                         [("w05 15/3 28 § 3", "https://wol.jw.org/da/wol/pc/r9/lp-d/1/2/0")])


class TestKilder(unittest.TestCase):
    def test_fodnoter_og_læs(self):
        side = ('<p>Tekst. <strong>(Læs</strong> <a href="/da/wol/bc/r9/lp-d/1/4/0" data-bid="5-1" '
                'class="b"><strong>1. Johannes 2:15, 16</strong></a><strong>).</strong> '
                '(<a href="/da/wol/bc/r9/lp-d/1/5/0" data-bid="6-1" class="b">2. Tim. 2:26</a>)</p>'
                '<div id="footnote1" data-fnid="1" class="fn-ref"><p data-pid="38">'
                '<a href="#footnotesource1" class="fn-symbol">a</a> Navnene er ændret.</p></div>')
        self.assertEqual(jwsvar.find_fodnoter(side), ["a Navnene er ændret."])
        self.assertEqual(jwsvar.find_læs(side),
                         [("1. Johannes 2:15, 16", "https://wol.jw.org/da/wol/bc/r9/lp-d/1/4/0")])

    def test_bibellæsning(self):
        side = ('<h2 class="x" id="p2" data-pid="2"><a href="/da/wol/bc/r9/lp-d/9/0/0" data-bid="1-1" '
                'class="b"><strong>EZEKIEL 3-4</strong></a></h2>')
        self.assertEqual(jwsvar.find_bibellæsning(side),
                         ("EZEKIEL 3-4", "https://wol.jw.org/da/wol/bc/r9/lp-d/9/0/0"))

    def test_vers(self):
        kap = ('<p><span id="v62-2-15-1" class="v"><a class="vl vx vp">15 </a>Elsk ikke verden.'
               '<a href="/x" data-bid="3" class="b">+</a> </span><span id="v62-2-16-1" class="v">'
               '<a class="vl">16 </a>For alt<a class="fn" href="/f">*</a> i verden.</span>'
               '<span id="v62-2-17-1" class="v">17 Og verden forsvinder.</span></p></article>')
        self.assertEqual(jwsvar._kapitel_vers(kap, 62, 2, 15, 16), "15 Elsk ikke verden. 16 For alt i verden.")


class TestUgensAfsnit(unittest.TestCase):
    SIDE = """<html><body><article class="docId-55 pub-gwt">
<h1 data-pid="2">Ezekiel</h1>
<p class="qu" data-pid="64">1-2. Første spørgsmål?</p>
<div class="gen-field" data-pid="65"><textarea id="tt111"></textarea></div>
<p data-pid="10">Paragraf 1.</p>
<p class="qu" data-pid="66">3. Andet spørgsmål?</p>
<div class="gen-field" data-pid="67"><textarea id="tt115"></textarea></div>
<p data-pid="12">Paragraf 3.</p>
<h2 data-pid="36">Hvad har du lært?</h2>
<p data-pid="38">a. Et review-spørgsmål?</p>
<div class="gen-field" data-pid="39"><textarea id="tt43"></textarea></div>
</article></body></html>"""

    def test_intervaller(self):
        self.assertEqual(jwsvar._intervaller("x#h=10:0-16:0,108:0-128:0"), [(10, 15), (108, 127)])
        self.assertEqual(jwsvar._intervaller("x"), [])

    def test_kun_ugens_felter(self):
        u = "https://wol.jw.org/da/wol/d/r9/lp-d/55"
        self.assertEqual([s.felt for s in jwsvar.parse_artikel(self.SIDE, u + "#h=10:0-11:0").alle_felter()],
                         ["tt111"])
        self.assertEqual([s.felt for s in jwsvar.parse_artikel(self.SIDE, u + "#h=12:0-13:0").alle_felter()],
                         ["tt115"])
        self.assertEqual([s.felt for s in jwsvar.parse_artikel(self.SIDE, u + "#h=36:0-60:0").alle_felter()],
                         ["tt43"])
        self.assertEqual(len(jwsvar.parse_artikel(self.SIDE, u).alle_felter()), 3)


class TestBilleder(unittest.TestCase):
    SIDE = """<html><body><article class="docId-77 pub-mwb">
<h1 data-pid="1">Uge</h1>
<p data-pid="25">Henvis til billedet, og spørg tilhørerne:</p>
<div id="f2"><figure><img src="x" alt="En ældre mand i et venteværelse læser om krig."></figure></div>
<p data-pid="26">Hvad kunne du sige for at starte en samtale?</p>
<div class="gen-field" data-pid="27"><textarea id="tt40"></textarea></div>
<p class="qu" data-pid="30">1. Et spørgsmål?</p>
<div><img src="y" alt="Et billede mellem spørgsmål og felt."></div>
<div class="gen-field" data-pid="31"><textarea id="tt50"></textarea></div>
<p data-rel-pid="[30]" data-pid="32">Paragraf.</p>
</article></body></html>"""

    def test_billedtekst_kommer_med(self):
        art = jwsvar.parse_artikel(self.SIDE, "https://wol.jw.org/da/wol/d/r9/lp-d/77")
        self.assertIn("Billede: En ældre mand i et venteværelse læser om krig.", art.linjer)
        # billedet ændrer ikke hvilket spørgsmål felterne hører til
        self.assertEqual([(s.tekst, s.felt) for s in art.alle_felter()],
                         [("1. Et spørgsmål?", "tt50"),
                          ("Hvad kunne du sige for at starte en samtale?", "tt40")])


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db = os.path.join(self.tmp.name, "userData.db")
        con = sqlite3.connect(db)
        con.executescript(SKEMA)
        con.commit()
        con.close()
        self.ind = os.path.join(self.tmp.name, "min.jwlibrary")
        with zipfile.ZipFile(self.ind, "w") as z:
            z.write(db, "userData.db")
            z.writestr("default_thumbnail.png", b"png")
            z.writestr("manifest.json", json.dumps({
                "name": "min", "creationDate": "2026-01-01", "version": 1, "type": 0,
                "userDataBackup": {"lastModifiedDate": "x", "deviceName": "Telefon",
                                   "databaseName": "userData.db", "hash": "gammel",
                                   "schemaVersion": 14}}))
        self.art = jwsvar.parse_artikel(ARTIKEL, "https://wol.jw.org/da/wol/d/r9/lp-d/123")
        self.ud = os.path.join(self.tmp.name, "ny.jwlibrary")

    def tearDown(self):
        self.tmp.cleanup()

    def læs(self):
        with zipfile.ZipFile(self.ud) as z:
            manifest = json.loads(z.read("manifest.json"))
            data = z.read("userData.db")
            self.assertIn("default_thumbnail.png", z.namelist())
        sti = os.path.join(self.tmp.name, "tjek.db")
        open(sti, "wb").write(data)
        con = sqlite3.connect(sti)
        return manifest, data, con

    def test_skriver_svar(self):
        n, _ = jwsvar.skriv_til_backup(self.ind, self.ud, self.art,
                                       {"tt47": "Gud er kærlighed.", "tt26": "Kærlighed."})
        self.assertEqual(n, 2)
        manifest, data, con = self.læs()
        self.assertEqual(manifest["userDataBackup"]["hash"], hashlib.sha256(data).hexdigest())
        sted = con.execute("SELECT LocationId, IssueTagNumber, MepsLanguage, KeySymbol, Title "
                           "FROM Location WHERE DocumentId=123").fetchone()
        self.assertEqual(sted[1:], (20261100, None, "w", ""))
        felter = dict(con.execute("SELECT TextTag, Value FROM InputField WHERE LocationId=?",
                                  (sted[0],)).fetchall())
        self.assertEqual(felter, {"tt47": "Gud er kærlighed.", "tt26": "Kærlighed."})
        self.assertNotEqual(con.execute("SELECT * FROM LastModified").fetchone()[0],
                            "2026-01-01T00:00:00+01:00")

    def test_overskriver_ikke_egne_svar(self):
        jwsvar.skriv_til_backup(self.ind, self.ud, self.art, {"tt47": "Mit eget svar"})
        andet = os.path.join(self.tmp.name, "andet.jwlibrary")
        n, sprunget = jwsvar.skriv_til_backup(self.ud, andet, self.art,
                                              {"tt47": "AI-svar", "tt51": "Nyt"})
        self.assertEqual((n, sprunget), (1, 1))
        self.ud = andet
        _, _, con = self.læs()
        self.assertEqual(con.execute("SELECT Value FROM InputField WHERE TextTag='tt47'").fetchone()[0],
                         "Mit eget svar")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM Location WHERE DocumentId=123").fetchone()[0], 1)

    def test_original_uændret(self):
        før = open(self.ind, "rb").read()
        jwsvar.skriv_til_backup(self.ind, self.ud, self.art, {"tt47": "x"})
        self.assertEqual(før, open(self.ind, "rb").read())
        with self.assertRaises(RuntimeError):
            jwsvar.skriv_til_backup(self.ind, self.ind, self.art, {"tt47": "x"})


if __name__ == "__main__":
    unittest.main()
