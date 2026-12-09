import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DiscoveryTest(unittest.TestCase):
    def test_csv_end_to_end(self):
        with tempfile.TemporaryDirectory() as temp:
            process = subprocess.run([sys.executable, '-m', 'apisensor', 'discover',
                                      str(ROOT/'examples/traffic.csv'), '-o', temp], capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stderr)
            rows = json.loads((Path(temp)/'endpoints.json').read_text(encoding='utf-8'))
            self.assertTrue(rows)
            self.assertEqual({r['origin'] for r in rows}, {'demo.example','other.example'})
            self.assertTrue(any('{numeric_id}' in r['path'] for r in rows))
            self.assertFalse(any('static/app.js' in r['path'] for r in rows))
            self.assertTrue(any(r['method']=='POST' for r in rows))
            self.assertEqual(sum(r['observations'] for r in rows), 5)
            doc = json.loads((Path(temp)/'openapi.json').read_text(encoding='utf-8'))
            self.assertEqual(doc['openapi'], '3.0.3')
            self.assertNotIn('book', (Path(temp)/'endpoints.json').read_text(encoding='utf-8'))

    def test_invalid_input_and_relative_urls(self):
        from apisensor.cli import load_csv
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'test.csv'
            path.write_text('method,url\nGET,/api/users\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'relative URL'):
                load_csv(path)
            frame = load_csv(path, 'https://local.example')
            self.assertEqual(frame.iloc[0]['url'],'https://local.example/api/users')
            path.write_text('url\nhttps://local.example\n',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'Missing required'):
                load_csv(path)


if __name__ == '__main__':
    unittest.main()
