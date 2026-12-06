"""Test af artikel-parseren med lille, kunstig HTML i samme struktur som wol.jw.org."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import jwsvar  # noqa: E402

UGE = '<h2>Vagttårnsstudiet</h2><ul><li><a href="/da/wol/d/r9/lp-d/123">x</a></li></ul>'

ARTIKEL = """<html><body><article>
<p class="contextTtl" data-pid="1">1.-7. JANUAR 2027</p>
<p data-pid="2">SANG NR. 1 Jehovas egenskaber</p>
<h1 data-pid="3">En prøveartikel</h1>
<p class="themeScrp" data-pid="4">“Gud er kærlighed.” – 1. JOH. 4:8.</p>
<p class="qu" data-pid="40">1. Hvad er Gud?</p><div class="gen-field" data-pid="41"></div>
<p data-pid="7" data-rel-pid="[40]">Gud er <a href="#">kærlighed</a>.</p>
<p class="qu" data-pid="42">2-3. (a) Hvorfor? (b) Hvordan?</p><div class="gen-field" data-pid="43"></div>
<p data-pid="8" data-rel-pid="[42]">2 Fordi.</p>
<p data-pid="9" data-rel-pid="[42]">3 Sådan.</p>
<div class="boxTtl" data-pid="29"><h2>HVAD SVARER DU?</h2></div>
<p data-pid="30">Hvad er Gud?</p><div class="gen-field" data-pid="31"></div>
<p data-pid="38">SANG NR. 2 Slut</p>
</article></body></html>"""


class TestParser(unittest.TestCase):
    def test_find_url(self):
        self.assertEqual(jwsvar.find_artikel_url(UGE), "https://wol.jw.org/da/wol/d/r9/lp-d/123")

    def test_ugens_url(self):
        import datetime as dt
        self.assertTrue(jwsvar.ugens_url(dt.date(2026, 12, 6)).endswith("/2026/49"))

    def test_parse(self):
        a = jwsvar.parse_artikel(ARTIKEL)
        self.assertEqual(a.titel, "En prøveartikel")
        self.assertIn("1. JOH. 4:8", a.tema)
        self.assertEqual(a.sange, ["Sang nr. 1 Jehovas egenskaber", "Sang nr. 2 Slut"])
        self.assertEqual(len(a.spørgsmål), 2)
        self.assertEqual(a.spørgsmål[0].paragraffer, ["Gud er kærlighed."])
        self.assertEqual(len(a.spørgsmål[1].paragraffer), 2)
        self.assertEqual(a.gennemgang, ["HVAD SVARER DU?", "Hvad er Gud?"])
        self.assertIn("## 1. Hvad er Gud?", jwsvar.som_tekst(a))


if __name__ == "__main__":
    unittest.main()
