"""CPython self-tests for tools/multilang_bench.py (no production compiler needed)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import multilang_bench as mlb

FAKE_TEMPLATE = '''#!/usr/bin/env python3
import sys
from pathlib import Path
args = sys.argv[1:]
if args and args[0] == __VERSION_ARG__:
    print(__VERSION__)
    sys.exit(0)
out = None
src = None
i = 0
while i < len(args):
    if args[i] == '-o':
        out = args[i + 1]
        i += 2
        continue
    if args[i].endswith(__SOURCE_EXT__):
        src = args[i]
    i += 1
if out is None or src is None:
    sys.exit(2)
pysrc = Path(src).with_suffix('.py')
if not pysrc.is_file():
    pysrc = Path(src).parent.parent / (Path(src).stem + '.py')
body = '#!/bin/sh' + chr(10) + 'exec ' + sys.executable + ' ' + str(pysrc.resolve()) + chr(10)
Path(out).write_text(body, encoding='utf-8')
Path(out).chmod(0o755)
'''

WRONG_GO = '''#!/usr/bin/env python3
import sys
from pathlib import Path
args = sys.argv[1:]
if args and args[0] == 'version':
    print('go version wrong')
    sys.exit(0)
out = None
i = 0
while i < len(args):
    if args[i] == '-o':
        out = args[i + 1]
        i += 2
        continue
    i += 1
if out is None:
    sys.exit(2)
Path(out).write_text('#!/bin/sh' + chr(10) + 'printf wrong' + chr(10) + chr(10), encoding='utf-8')
Path(out).chmod(0o755)
'''


class MultilangBenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='multilang-bench-test-')
        cls.tmpdir = Path(cls.tmp.name)
        cls.tools = cls.make_fake_tools()
        cls.env = dict(os.environ)
        for key in ('FAKE_WRONG_COMPILER', 'FAKE_WRONG_GO', 'FAKE_WRONG_CPP',
                    'FAKE_WRONG_C', 'FAKE_WRONG_RUST'):
            cls.env.pop(key, None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def make_fake_tools(cls):
        specs = {
            'compiler': ('compiler.py', '.py', '--version', 'fake-compiler 1.0'),
            'go': ('go.py', '.go', 'version', 'go version fake'),
            'cpp': ('gpp.py', '.cpp', '--version', 'g++ fake'),
            'cc': ('gcc.py', '.c', '--version', 'gcc fake'),
            'rustc': ('rustc.py', '.rs', '--version', 'rustc fake'),
        }
        out = {}
        for key, (name, ext, varg, ver) in specs.items():
            path = cls.tmpdir / name
            script = FAKE_TEMPLATE.replace('__VERSION_ARG__', repr(varg))
            script = script.replace('__VERSION__', repr(ver))
            script = script.replace('__SOURCE_EXT__', repr(ext))
            path.write_text(script, encoding='utf-8')
            path.chmod(0o755)
            out[key] = path
        (cls.tmpdir / 'rt.o').write_bytes(b'fake-rt')
        wrong = cls.tmpdir / 'go_wrong.py'
        wrong.write_text(WRONG_GO, encoding='utf-8')
        wrong.chmod(0o755)
        out['go_wrong'] = wrong
        return out

    def run_tool(self, tag, *flags, env=None, go=None, rustc=None):
        json_path = self.tmpdir / (tag + '.json')
        md_path = self.tmpdir / (tag + '.md')
        argv = [sys.executable, str(ROOT / 'tools/multilang_bench.py'),
                '--compiler', str(self.tools['compiler']),
                '--go', str(go or self.tools['go']),
                '--cxx', str(self.tools['cpp']),
                '--cc', str(self.tools['cc']),
                '--rustc', str(rustc or self.tools['rustc']),
                '--pin-cpu', 'auto', '--json', str(json_path),
                '--md', str(md_path), *flags]
        p = subprocess.run(argv, cwd=str(ROOT), env=env or self.env,
                           capture_output=True, text=True, timeout=120)
        return p, json_path, md_path

    def test_discover_ports_and_build_commands(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cdir = root / 'bench/compare'
            pdir = cdir / 'ports'
            pdir.mkdir(parents=True)
            for name in ('a', 'b'):
                (cdir / (name + '.py')).write_text('N = 1\n')
                (cdir / (name + '.go')).write_text('package main\n')
                (cdir / (name + '.cpp')).write_text('int main(){}\n')
            (pdir / 'a.c').write_text('int main(){}\n')
            (pdir / 'a.rs').write_text('fn main(){}\n')
            (pdir / 'b.c').write_text('int main(){}\n')
            cases, ports = mlb.discover_cases(root, 'classic')
            self.assertTrue(ports.is_dir())
            by_name = {c['name']: c for c in cases}
            self.assertEqual(set(by_name), {'a', 'b'})
            self.assertIsNotNone(by_name['a']['c'])
            self.assertIsNotNone(by_name['a']['rust'])
            self.assertIsNotNone(by_name['b']['c'])
            self.assertIsNone(by_name['b']['rust'])
            tools = {
                'compiler': {'available': True, 'path': '/fake/compiler'},
                'runtime_object': {'available': True, 'path': '/fake/rt.o'},
                'go': {'available': True, 'path': '/fake/go'},
                'cpp_compiler': {'available': True, 'path': '/fake/g++'},
                'c_compiler': {'available': True, 'path': '/fake/gcc'},
                'rustc': {'available': True, 'path': '/fake/rustc'},
            }
            specs = mlb.build_specs(by_name['a'], tools, 'classic', root / 'work')
            self.assertEqual(set(specs), {'pyadamas', 'go', 'cpp', 'c', 'rust'})
            pa = specs['pyadamas']['compile_command']
            self.assertIn('-O2', pa)
            self.assertIn('-o', pa)
            self.assertNotIn('--rebuild', pa)
            self.assertIn('PYADAMAS_NO_PROGCACHE', specs['pyadamas']['compile_note'])
            self.assertEqual(specs['go']['compile_command'][:3],
                             ['/fake/go', 'build', '-o'])
            cpp = specs['cpp']['compile_command']
            self.assertEqual(cpp[:4], ['/fake/g++', '-O2', '-std=c++17', '-o'])
            c = specs['c']['compile_command']
            self.assertEqual(c[:3], ['/fake/gcc', '-O2', '-o'])
            self.assertEqual(c[-1], '-lm')
            rust = specs['rust']['compile_command']
            self.assertEqual(rust[:4], ['/fake/rustc', '-C', 'opt-level=2', '-o'])
            realistic = dict(by_name['a'])
            realistic['name'] = 'real'
            specs2 = mlb.build_specs(realistic, tools, 'realistic', root / 'work')
            self.assertEqual(set(specs2), {'pyadamas', 'go'})

    def test_aggregate_noise_and_realistic_disabled(self):
        def entry(min_ms, eligible=True, trustworthy=True):
            return {'eligible_for_ranking': eligible,
                    'trustworthy_for_aggregate': trustworthy,
                    'stats_ms': {'n': 1, 'min_ms': min_ms}}
        cases = [
            {'name': 'a', 'languages': {
                'pyadamas': entry(10), 'go': entry(20), 'cpp': entry(40)}},
            {'name': 'b', 'languages': {
                'pyadamas': entry(10), 'go': entry(30, trustworthy=False),
                'cpp': entry(20)}},
        ]
        agg = mlb.aggregate(cases, ['pyadamas', 'go', 'cpp'], 'classic')
        self.assertTrue(agg['enabled'])
        go = agg['vs_pyadamas']['go']
        self.assertEqual(go['matched_cases'], ['a'])
        self.assertEqual(go['n'], 1)
        self.assertEqual(go['noise_excluded_cases'], ['b'])
        self.assertAlmostEqual(go['geomean_speedup_vs_pyadamas'], 0.5)
        diagnostic = go['noise_sensitivity']
        self.assertEqual(diagnostic['n'], 2)
        self.assertAlmostEqual(diagnostic['min_geomean_including_noise'], (0.5 / 3) ** 0.5)
        invalid = {'name': 'invalid', 'languages': {
            'pyadamas': entry(100, eligible=False), 'go': entry(1)}}
        check = mlb.aggregate([*cases, invalid], ['pyadamas', 'go'], 'classic')
        self.assertEqual(check['vs_pyadamas']['go'], go)
        cpp = agg['vs_pyadamas']['cpp']
        self.assertEqual(cpp['n'], 2)
        self.assertAlmostEqual(cpp['geomean_speedup_vs_pyadamas'], (0.25 * 0.5) ** 0.5)
        pair = agg['pairwise']['pyadamas_over_go']
        self.assertEqual(pair['n'], 1)
        self.assertEqual(pair['matched_cases'], ['a'])
        self.assertAlmostEqual(pair['geomean_a_over_b'], 0.5)
        pair2 = agg['pairwise']['go_over_cpp']
        self.assertEqual(pair2['n'], 1)
        self.assertEqual(pair2['matched_cases'], ['a'])
        self.assertFalse(mlb.aggregate([], [], 'realistic')['enabled'])
        realistic_cases, _ = mlb.discover_cases(ROOT, 'realistic')
        names = [c['name'] for c in realistic_cases]
        self.assertEqual(len(names), 6)
        for name in ('queue_sim', 'dict_wordfreq', 'str_build', 'rec_memo',
                     'sort_struct', 'obj_dispatch'):
            self.assertIn(name, names)
        for name in mlb.REALISTIC_CAVEATS:
            self.assertIn(name, names)

    def test_cli_classic_success_and_oracle_only(self):
        p, json_path, md_path = self.run_tool(
            'classic_ok', '--suite', 'classic', '--cases', 'fannkuch',
            '--rounds', '5', '--timeout', '30')
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(json_path.read_text())
        self.assertEqual(data['suite'], 'classic')
        self.assertEqual(data['settings']['rounds'], 5)
        self.assertEqual(data['settings']['oracle_runs'], 3)
        self.assertFalse(data['settings']['oracle_timed'])
        self.assertNotIn('cpython', data['languages'])
        case = data['cases'][0]
        self.assertEqual(case['name'], 'fannkuch')
        self.assertEqual(case['oracle']['runs'], 3)
        self.assertTrue(case['oracle']['stable'])
        self.assertNotIn('stdout', case['oracle'])
        self.assertIn('pyadamas', data['languages'])
        self.assertIn('go', data['languages'])
        self.assertIn('cpp', data['languages'])
        for lang in data['languages']:
            e = case['languages'][lang]
            self.assertTrue(e['eligible_for_ranking'], (lang, e))
            self.assertEqual(len(e['samples_ms']), 5)
            self.assertEqual(e['stats_ms']['n'], 5)
            for key in ('min_ms', 'median_ms', 'p10_ms'):
                self.assertIn(key, e['stats_ms'])
            self.assertIn('cpu_stats_ms', e)
            self.assertTrue(e['output_matches_oracle'])
            self.assertIsNotNone(e['compile_link_ms'])
            self.assertGreater(e['executable_bytes'], 0)
            self.assertIn('peak_rss_kb', e)
        self.assertTrue(data['aggregate']['enabled'])
        self.assertIn('go', data['aggregate']['vs_pyadamas'])
        md = md_path.read_text()
        self.assertIn('CPython 只作正确性 oracle', md)
        self.assertIn('| 用例 | PyAdamas | Go | C++', md)
        self.assertIn('启动开销', md)
        self.assertIn('可用样本与覆盖', md)
        self.assertIn('聚合（仅可信同口径匹配项几何平均）', md)

    def test_cli_mismatch_excluded_and_rust_unavailable(self):
        p, json_path, md_path = self.run_tool(
            'classic_bad', '--suite', 'classic', '--cases', 'fannkuch',
            '--rounds', '3', '--timeout', '30',
            '--rustc', '/nonexistent/rustc', go=self.tools['go_wrong'])
        self.assertEqual(p.returncode, 0, p.stderr)
        data = json.loads(json_path.read_text())
        self.assertFalse(data['rust']['available'])
        self.assertTrue(data['rust']['status'].startswith('unavailable'))
        case = data['cases'][0]
        go = case['languages']['go']
        self.assertFalse(go['output_matches_oracle'])
        self.assertFalse(go['eligible_for_ranking'])
        self.assertTrue(go['mismatches'])
        self.assertEqual(go['mismatches'][0]['actual_stdout'], 'wrong')
        self.assertTrue(case['languages']['pyadamas']['eligible_for_ranking'])
        self.assertEqual(data['aggregate']['vs_pyadamas']['go']['n'], 0)
        md = md_path.read_text()
        self.assertIn('输出不一致', md)
        self.assertIn('wrong', md)
        self.assertIn('Rust 工具链', md)

    def test_realistic_markdown_is_scenario_only(self):
        report = {
            'suite': 'realistic', 'generated_at': 'test',
            'platform': {'platform': 'p', 'cpu_model': 'c', 'cpu_count': 1,
                         'cpu': 1, 'loadavg_start': {}, 'loadavg_end': {}},
            'settings': {'warmup': 1, 'rounds': 15, 'timeout_sec': 30},
            'compiler': {'path': 'c', 'sha256': 's'},
            'runtime_object': {'path': 'r', 'sha256': 's'},
            'rust': {'status': 'unavailable: test'},
            'coverage': {'ports_dir': None, 'c': [], 'rust': []},
            'startup': {'process_floor_ms': 1.0, 'cpython_empty_ms': 2.0},
            'languages': ['pyadamas', 'go'],
            'cases': [{'name': 'queue_sim', 'ports': {'c': False, 'rust': False},
                        'languages': {
                            'pyadamas': {'available': True, 'compile_ok': True,
                                          'stats_ms': {'n': 1, 'min_ms': 1.0,
                                                        'median_ms': 1.0, 'p10_ms': 1.0},
                                          'cpu_stats_ms': {'min_ms': 1.0, 'median_ms': 1.0},
                                          'mismatches': [], 'error': None,
                                          'noise': False, 'noise_ratio': 1.0,
                                          'eligible_for_ranking': True,
                                          'compile_link_ms': 1.0, 'executable_bytes': 1,
                                          'peak_rss_kb': 1},
                            'go': {'available': True, 'compile_ok': True,
                                    'stats_ms': {'n': 1, 'min_ms': 2.0,
                                                  'median_ms': 2.0, 'p10_ms': 2.0},
                                    'cpu_stats_ms': {'min_ms': 2.0, 'median_ms': 2.0},
                                    'mismatches': [], 'error': None,
                                    'noise': False, 'noise_ratio': 1.0,
                                    'eligible_for_ranking': True,
                                    'compile_link_ms': 1.0, 'executable_bytes': 1,
                                    'peak_rss_kb': 1},
                        }}],
            'aggregate': {'enabled': False, 'reason': 'scenario only',
                          'vs_pyadamas': {}, 'pairwise': {}},
        }
        md = mlb.render_markdown(report)
        self.assertIn('realistic 仅展示场景', md)
        self.assertIn('不做聚合', md)
        self.assertIn('queue_sim', md)
        self.assertIn('非严格同算法', md)
        self.assertIn('PyAdamas', md)
        self.assertNotIn('| 用例 | PyAdamas | Go | C++ |', md)


if __name__ == '__main__':
    unittest.main()
