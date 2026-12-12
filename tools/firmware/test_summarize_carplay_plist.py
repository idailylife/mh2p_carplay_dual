"""Synthetic plists check the offline CarPlay /info and SETUP summarizer."""
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from summarize_carplay_plist import summarize

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / 'summarize_carplay_plist.py'


class SummarizeTests(unittest.TestCase):
    def test_displays_summary(self):
        report = summarize({'displays': [
            {'widthPixels': 1920, 'heightPixels': 720, 'maxFPS': 60},
        ]})
        self.assertEqual(report.splitlines()[0], 'displays count=1')
        self.assertIn('widthPixels=1920', report)
        self.assertIn('heightPixels=720', report)
        self.assertIn('maxFPS=60', report)

    def test_stream_type_labels(self):
        report = summarize({'streams': [
            {'type': 110, 'dataPort': 7000},
            {'type': 111, 'dataPort': 7001},
        ]})
        self.assertEqual(report.splitlines()[0], 'streams count=2')
        self.assertIn('main-screen', report)
        self.assertIn('secondary-screen', report)

    def test_non_integer_values_are_marked(self):
        report = summarize({'streams': [{'type': '111', 'dataPort': 1}]})
        self.assertIn('type=non-integer', report)
        self.assertIn('dataPort=1', report)

    def test_unknown_stream_type_is_not_labelled(self):
        report = summarize({'streams': [{'type': 101}]})
        self.assertNotIn('main-screen', report)
        self.assertNotIn('secondary-screen', report)

    def test_role_requires_expected_key(self):
        with self.assertRaises(ValueError):
            summarize({'displays': []}, 'streams')
        with self.assertRaises(ValueError):
            summarize({'streams': []}, 'displays')

    def test_empty_and_malformed_bodies_are_rejected(self):
        with self.assertRaises(ValueError):
            summarize({})
        with self.assertRaises(ValueError):
            summarize([])
        with self.assertRaises(ValueError):
            summarize({'displays': {'widthPixels': 1}})
        with self.assertRaises(ValueError):
            summarize({'streams': [1]})


class CommandLineTests(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)],
                              capture_output=True, text=True, check=False)

    def test_positional_binary_plist(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'body.plist'
            with path.open('wb') as output:
                plistlib.dump({'displays': [{'widthPixels': 1920,
                                             'heightPixels': 720}]},
                              output, fmt=plistlib.FMT_BINARY)
            result = self.run_script(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[0], 'displays count=1')

    def test_labelled_xml_plist_and_role_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'setup.xml'
            with path.open('wb') as output:
                plistlib.dump({'streams': [{'type': 111}]}, output)
            good = self.run_script('--setup-request', path)
            bad = self.run_script('--info-response', path)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn('setup-request setup.xml', good.stdout)
        self.assertIn('secondary-screen', good.stdout)
        self.assertEqual(bad.returncode, 1)
        self.assertIn('expected displays', bad.stderr)

    def test_missing_input_is_an_error(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 2)
        self.assertIn('supply at least one body', result.stderr)


if __name__ == '__main__':
    unittest.main()
