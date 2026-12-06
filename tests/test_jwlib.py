"""Tests for jwlib med en lille, kunstig backupfil."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROD)
import jwlib  # noqa: E402

SKEMA = """
CREATE TABLE Location (LocationId INTEGER PRIMARY KEY, BookNumber INTEGER, ChapterNumber INTEGER,
  DocumentId INTEGER, Track INTEGER, IssueTagNumber INTEGER NOT NULL DEFAULT 0, KeySymbol TEXT,
  MepsLanguage INTEGER, Type INTEGER NOT NULL, Title TEXT);
CREATE TABLE UserMark (UserMarkId INTEGER PRIMARY KEY, ColorIndex INTEGER NOT NULL,
  LocationId INTEGER NOT NULL, StyleIndex INTEGER NOT NULL, UserMarkGuid TEXT, Version INTEGER);
CREATE TABLE BlockRange (BlockRangeId INTEGER PRIMARY KEY, BlockType INTEGER, Identifier INTEGER,
  StartToken INTEGER, EndToken INTEGER, UserMarkId INTEGER);
CREATE TABLE Note (NoteId INTEGER PRIMARY KEY, Guid TEXT, UserMarkId INTEGER, LocationId INTEGER,
  Title TEXT, Content TEXT, LastModified TEXT, Created TEXT, BlockType INTEGER, BlockIdentifier INTEGER);
CREATE TABLE Bookmark (BookmarkId INTEGER PRIMARY KEY, LocationId INTEGER, PublicationLocationId INTEGER,
  Slot INTEGER, Title TEXT, Snippet TEXT, BlockType INTEGER, BlockIdentifier INTEGER);
CREATE TABLE Tag (TagId INTEGER PRIMARY KEY, Type INTEGER, Name TEXT);
CREATE TABLE TagMap (TagMapId INTEGER PRIMARY KEY, PlaylistItemId INTEGER, LocationId INTEGER,
  NoteId INTEGER, Position INTEGER, TagId INTEGER);
INSERT INTO Location VALUES (1, 43, 3, NULL, NULL, 0, 'nwtsty', 0, 0, 'Johannes 3');
INSERT INTO Location VALUES (2, NULL, NULL, 1102024101, NULL, 20240100, 'w', 0, 0, 'Vagttårnet artikel');
INSERT INTO Location VALUES (3, 1, 1, NULL, NULL, 0, 'nwtsty', 0, 0, '1 Mosebog 1');
INSERT INTO UserMark VALUES (1, 1, 1, 0, 'g1', 1);
INSERT INTO UserMark VALUES (2, 3, 3, 0, 'g2', 1);
INSERT INTO BlockRange VALUES (1, 2, 16, 0, 20, 1);
INSERT INTO BlockRange VALUES (2, 2, 1, 0, 10, 2);
INSERT INTO BlockRange VALUES (3, 2, 2, 0, 10, 2);
INSERT INTO Note VALUES (1, 'n1', 1, 1, 'Guds kærlighed', 'Gud elskede verden så højt.', '2026-01-01', '2026-01-01', 2, 16);
INSERT INTO Note VALUES (2, 'n2', NULL, 2, 'Studienote', 'Punkt til tale om tro.', '2026-02-01', '2026-02-01', 1, 5);
INSERT INTO Bookmark VALUES (1, 1, 1, 0, 'Johannes 3', 'For Gud elskede verden', 2, 16);
INSERT INTO Tag VALUES (1, 0, 'Favoritter');
INSERT INTO Tag VALUES (2, 1, 'Tale');
INSERT INTO TagMap VALUES (1, NULL, NULL, 1, 0, 2);
INSERT INTO TagMap VALUES (2, NULL, NULL, 2, 1, 2);
"""


def lav_backup(mappe):
    db = os.path.join(mappe, "userData.db")
    con = sqlite3.connect(db)
    con.executescript(SKEMA)
    con.commit()
    con.close()
    sti = os.path.join(mappe, "test.jwlibrary")
    with zipfile.ZipFile(sti, "w") as z:
        z.write(db, "userData.db")
        z.writestr("manifest.json", json.dumps({
            "name": "Test", "creationDate": "2026-12-06",
            "userDataBackup": {"deviceName": "Telefon", "schemaVersion": 14}}))
    return sti


class TestJwlib(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.sti = lav_backup(cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_noter(self):
        with jwlib.Backup(self.sti) as b:
            noter = b.noter()
        self.assertEqual(len(noter), 2)
        self.assertEqual(noter[0].sted.tekst(), "Johannes 3:16")
        self.assertEqual(noter[0].tags, ["Tale"])
        self.assertEqual(noter[0].farve, "gul")
        self.assertIn("Vagttårnet", noter[1].sted.tekst())

    def test_filtre(self):
        with jwlib.Backup(self.sti) as b:
            noter = b.noter()
        self.assertEqual(len(list(jwlib.filtrer(noter, søg="KÆRLIGHED"))), 1)
        self.assertEqual(len(list(jwlib.filtrer(noter, tag="tale"))), 2)
        self.assertEqual(len(list(jwlib.filtrer(noter, bog="joh"))), 1)
        self.assertEqual(len(list(jwlib.filtrer(noter, publikation="w"))), 1)

    def test_find_bog(self):
        self.assertEqual(jwlib.find_bog("Johannes"), 43)
        self.assertEqual(jwlib.find_bog("1kor"), 46)
        self.assertEqual(jwlib.find_bog("åb"), 66)
        self.assertEqual(jwlib.find_bog("40"), 40)
        self.assertIsNone(jwlib.find_bog("xyz"))

    def test_understregninger(self):
        with jwlib.Backup(self.sti) as b:
            us = b.understregninger()
        self.assertEqual([u.farve for u in us], ["blå", "gul"])
        self.assertEqual(us[0].vers, [1, 2])

    def test_tags_uden_favoritter(self):
        with jwlib.Backup(self.sti) as b:
            self.assertEqual(b.tags(), [{"id": 2, "navn": "Tale", "noter": 2}])

    def test_cli_og_eksport(self):
        kør = lambda *a: subprocess.run([sys.executable, os.path.join(ROD, "jwlib.py"), self.sti, *a],
                                        capture_output=True, text=True, check=True).stdout
        self.assertIn("Noter:            2", kør("info"))
        self.assertIn("Johannes 3:16", kør("noter", "--bog", "joh"))
        self.assertIn("Johannes 3", kør("bm"))
        md = kør("eksport", "-")
        self.assertIn("## Johannes", md)
        ud = os.path.join(self.tmp.name, "noter.csv")
        kør("eksport", ud)
        with open(ud, encoding="utf-8") as f:
            self.assertIn("Guds kærlighed", f.read())
        data = json.loads(kør("noter", "--json"))
        self.assertEqual(data[0]["sted"]["tekst"], "Johannes 3:16")

    def test_ugyldig_fil(self):
        sti = os.path.join(self.tmp.name, "forkert.txt")
        with open(sti, "w") as f:
            f.write("hej")
        with self.assertRaises(jwlib.BackupFejl):
            jwlib.Backup(sti)


if __name__ == "__main__":
    unittest.main()
