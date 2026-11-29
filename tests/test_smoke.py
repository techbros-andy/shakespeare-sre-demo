#!/usr/bin/env python3
"""Smoke tests for the Shakespeare demo service (stdlib unittest).

Run from the repo root: python3 -m unittest discover -s tests -v
The deploy script runs these as its build step — a red build refuses
to deploy.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "shakespeare"))
sys.path.insert(0, os.path.join(REPO, "scripts"))


class TestIndexer(unittest.TestCase):
    def test_indexer_builds_word_locations(self):
        import indexer
        text = (
            "PLAY: Hamlet\n"
            "ACT I\n"
            "SCENE I\n"
            "To be or not to be\n"
            "That is the question\n"
            "ACT I\n"
            "SCENE II\n"
            "To be a king\n"
        )
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "t.txt")
            out = os.path.join(td, "index.json")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(text)
            data = indexer.build_index(src)
            self.assertEqual(data["meta"]["plays"], ["Hamlet"])
            self.assertIn("be", data["words"])
            locs = data["words"]["be"]
            # One index entry per line ("To be or not to be" counts once).
            self.assertEqual(len(locs), 2)
            self.assertEqual(locs[0][0], "Hamlet")  # play
            self.assertEqual(locs[0][1], "I")       # act
            self.assertEqual(locs[0][2], "I")       # scene 1
            self.assertEqual(locs[1][2], "II")      # scene 2
            self.assertNotIn("zzzznotaword", data["words"])

    def test_nines_table_math(self):
        import nines
        self.assertTrue(nines.allowed_downtime(99.9).startswith("8.76"))
        self.assertTrue(nines.allowed_downtime(99.99).startswith("52.56"))
        self.assertTrue(nines.allowed_downtime(99.999).startswith("5.26"))


class TestCodeCompiles(unittest.TestCase):
    def test_all_python_files_compile(self):
        for root, _dirs, files in os.walk(REPO):
            if ".git" in root:
                continue
            for f in files:
                if f.endswith(".py"):
                    path = os.path.join(root, f)
                    r = subprocess.run([sys.executable, "-m", "py_compile", path],
                                       capture_output=True)
                    self.assertEqual(r.returncode, 0, f"{path}: {r.stderr!r}")


class TestRepoFiles(unittest.TestCase):
    def test_slo_and_rota_exist(self):
        for name in ("SLO.md", "rota.md", "README.md", "deploy.sh",
                     "prometheus/rules.yml", "prometheus/prometheus.yml",
                     "prometheus/alertmanager.yml"):
            self.assertTrue(os.path.exists(os.path.join(REPO, name)), name)

    def test_rules_contain_book_rule(self):
        with open(os.path.join(REPO, "prometheus", "rules.yml")) as fh:
            rules = fh.read()
        self.assertIn("ShakespeareHighErrorRate", rules)
        self.assertIn("ShakespeareHighErrorRateSimplified", rules)
        self.assertIn('severity: page', rules)


if __name__ == "__main__":
    unittest.main()
