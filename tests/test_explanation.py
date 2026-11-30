from html.parser import HTMLParser
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'scripts' / 'mandiff.py'
FIXTURES = ROOT / 'tests' / 'fixtures'


class ReportParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.current_diff = None
        self.diffs = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == 'pre' and dict(attrs).get('class') == 'diff-code':
            self.current_diff = []

    def handle_data(self, data):
        if self.current_diff is not None:
            self.current_diff.append(data)

    def handle_endtag(self, tag):
        if tag == 'pre' and self.current_diff is not None:
            self.diffs.append(''.join(self.current_diff))
            self.current_diff = None


class ExplanationTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.directory = Path(scratch.name) / 'report'
        self.patch = FIXTURES / 'context-guide.diff'
        self.run_cli('prepare', '--explain', '--patch', self.patch, '--output', self.directory)
        self.draft = self.directory / 'explanation.json'
        self.report = self.directory / 'explanation.html'
        self.content = {
            'title': '缓存读取和刷新', 'overview': '缓存服务决定是否把刷新交给队列。',
            'batches': [{'title': '缓存读取', 'explanation': '空值会安排刷新。', 'evidence': ['F01-H01']}],
        }

    def run_cli(self, *args, check=True):
        return subprocess.run([sys.executable, str(CLI), *map(str, args)], check=check, text=True, capture_output=True)

    def save(self):
        self.draft.write_text(json.dumps(self.content, ensure_ascii=False), encoding='utf-8')

    def test_reports_context_then_the_original_diff(self):
        self.assertFalse((self.directory / 'analysis-draft.json').exists())
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        self.assertLess(report.index('缓存服务决定'), report.index('空值会安排刷新'))
        self.assertNotIn('id="code-structure"', report)
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [self.patch.read_bytes().decode('utf-8')])
        self.assertFalse((self.directory / 'explanation.md').exists())
        self.assertFalse((self.directory / 'review.html').exists())

    def test_offline_html_renders_the_flow_and_comparison_without_raw_markup(self):
        self.content['overview'] = (
            '调用 `load()`。\n\n```mermaid\nflowchart LR\n'
            'A[读取] -->|值为空| B[入队]\nB --> C[写回]\n```\n\n'
            '<img src="https://example.invalid/tracker" onerror="bad()">'
        )
        self.content['batches'][0]['explanation'] = (
            '| 输入 | 改动前 | 改动后 |\n|---|---|---|\n'
            '| `None` | 返回 | **入队** |'
        )
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        parser = ReportParser()
        parser.feed(report)
        self.assertIn(('html', {'lang': 'zh-CN'}), parser.tags)
        self.assertIn(('ol', {'class': 'flow'}), parser.tags)
        self.assertIn(('table', {}), parser.tags)
        self.assertIn('<strong>入队</strong>', report)
        self.assertIn('&lt;img', report)
        self.assertFalse(any(tag in ('script', 'iframe', 'img') for tag, _ in parser.tags))
        self.assertFalse(any(key.startswith('on') for _, attrs in parser.tags for key in attrs))

    def test_summary_appears_before_the_context_and_diff(self):
        self.content['summary'] = '读到 `None` 会安排刷新。'
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        summary = '<p class="hero-summary">读到 <code>None</code> 会安排刷新。</p>'
        self.assertIn(summary, report)
        self.assertLess(report.index(summary), report.index('<section class="context"'))
        self.assertNotIn('<details class="batch-diffs">', report)

    def test_structure_lists_entry_points_and_links_only_the_changed_file(self):
        self.content['structure'] = [
            {'file': 'app.py', 'symbol': 'request()', 'role': '接收请求。'},
            {'file': 'service.py', 'symbol': 'load()', 'role': '读缓存并判断是否刷新。<b>示例</b>',
             'evidence': 'F01-H01'},
        ]
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        structure, batch = report[report.index('id="code-structure"'):].split('id="batch-1"', 1)
        self.assertIn('代码结构与阅读顺序', structure)
        self.assertLess(structure.index('<code>app.py</code>'), structure.index('<code>service.py</code>'))
        self.assertIn('<code class="structure-symbol">request()</code>', structure)
        self.assertIn('<code class="structure-symbol">load()</code>', structure)
        self.assertIn('读缓存并判断是否刷新。&lt;b&gt;示例&lt;/b&gt;', structure)
        self.assertEqual(structure.count('href="#F01-H01"'), 1)
        self.assertIn('id="F01-H01">@@', batch)
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [self.patch.read_bytes().decode('utf-8')])

    def test_structure_rejects_evidence_for_a_different_file(self):
        self.content['structure'] = [
            {'file': 'app.py', 'role': '接收请求。', 'evidence': 'F01-H01'},
        ]
        self.save()
        result = self.run_cli('explain', self.directory, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('F01-H01', result.stderr)
        self.assertFalse(self.report.exists())

    def test_long_diff_is_collapsed_without_losing_frozen_lines(self):
        patch = self.directory.parent / 'large.diff'
        lines = ''.join(f'+line {number}\n' for number in range(60))
        raw = ('diff --git a/example.txt b/example.txt\nnew file mode 100644\n'
               '--- /dev/null\n+++ b/example.txt\n@@ -0,0 +1,60 @@\n' + lines)
        patch.write_text(raw, encoding='utf-8')
        self.directory = self.directory.parent / 'large'
        self.run_cli('prepare', '--explain', '--patch', patch, '--output', self.directory)
        self.draft = self.directory / 'explanation.json'
        self.save()
        self.run_cli('explain', self.directory)
        report = (self.directory / 'explanation.html').read_text(encoding='utf-8')
        self.assertIn('<details class="batch-diffs">', report)
        self.assertIn('65 行', report)
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [raw])

    def test_flow_shows_forks_and_merges_without_showing_source(self):
        self.content['overview'] = (
            '```mermaid\nflowchart LR\nA[查询] -->|命中| B[使用缓存]\n'
            'A -->|值为 `None`| C[读取后端]\nB --> D[返回结果]\nC --> D\n```'
        )
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        self.assertIn('class="flow-branches"', report)
        self.assertIn('class="branch-children branch-fork"', report)
        self.assertIn('class="flow-node flow-reference"', report)
        self.assertIn('<span class="branch-caption">值为 <code>None</code></span>', report)
        for text in ('命中', '使用缓存', '读取后端', '返回结果'):
            self.assertIn(text, report)
        self.assertNotIn('flowchart LR', report)

    def test_walkthrough_link_targets_frozen_hunk_without_changing_its_text(self):
        self.content['batches'][0]['explanation'] = (
            '从 [`load()` 的条件](#F01-H01) 开始，对照 `-` 和 `+` 行。'
        )
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        self.assertIn('href="#F01-H01"><code>load()</code> 的条件</a>', report)
        self.assertIn('id="F01-H01">@@', report)
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [self.patch.read_bytes().decode('utf-8')])

    def test_walkthrough_rejects_a_link_without_matching_evidence(self):
        self.content['batches'][0]['explanation'] = 'Read [the diff](#F02-H01).'
        self.save()
        result = self.run_cli('explain', self.directory, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('F02-H01', result.stderr)
        self.assertFalse(self.report.exists())

    def test_notes_stay_with_their_file_and_preserve_the_diff(self):
        other = (FIXTURES / 'pipeline.diff').read_bytes()
        first = self.patch.read_bytes()
        patch = self.directory.parent / 'multiple.diff'
        patch.write_bytes(first + other)
        self.directory = self.directory.parent / 'multiple'
        self.run_cli('prepare', '--explain', '--patch', patch, '--output', self.directory)
        self.draft = self.directory / 'explanation.json'
        batch = self.content['batches'][0]
        batch['evidence'] = ['F01-H01', 'F02-H01']
        batch['notes'] = {'F02-H01': '**分支条件**用 `None` 测试。<script>bad()</script>'}
        self.save()
        self.run_cli('explain', self.directory)
        report = (self.directory / 'explanation.html').read_text(encoding='utf-8')
        figures = report.split('<figure class="diff">')[1:]
        self.assertEqual(len(figures), 2)
        self.assertNotIn('<aside', figures[0])
        self.assertIn('<aside class="diff-notes"', figures[1])
        self.assertIn('href="#F02-H01-L1"', figures[1])
        self.assertIn('<strong>分支条件</strong>用 <code>None</code>', figures[1])
        self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', figures[1])
        self.assertNotIn('<script>bad()', report)
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [first.decode(), other.decode()])

    def test_multiple_notes_target_their_old_result_and_context_lines(self):
        self.content['batches'][0]['notes'] = {'F01-H01': [
            {'line': '+7', 'text': '安排刷新。'},
            {'line': '+5', 'text': '新条件。'},
            {'line': '-5', 'text': '旧条件。'},
        ]}
        self.save()
        self.run_cli('explain', self.directory)
        report = self.report.read_text(encoding='utf-8')
        for number, color, line in (
            (1, 'delete', '-    if key in CACHE:'),
            (2, 'add', '+    if key in CACHE and CACHE[key] is not None:'),
            (3, 'context', '     schedule(refresh, key)'),
        ):
            anchor = f'F01-H01-L{number}'
            self.assertIn(f'class="line {color}" id="{anchor}">{line}', report)
            self.assertIn(f'href="#{anchor}"', report)
        self.assertLess(report.index('旧条件。'), report.index('新条件。'))
        parsed = ReportParser()
        parsed.feed(report)
        self.assertEqual(parsed.diffs, [self.patch.read_bytes().decode('utf-8')])

    def test_notes_validate_line_numbers_and_duplicate_targets(self):
        for notes in (
            [{'line': '+40', 'text': 'Outside the hunk.'}],
            [{'line': '+7', 'text': 'Here.'}, {'line': '-7', 'text': 'The same context line.'}],
        ):
            with self.subTest(notes=notes):
                self.content['batches'][0]['notes'] = {'F01-H01': notes}
                self.save()
                result = self.run_cli('explain', self.directory, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('F01-H01', result.stderr)
                self.assertFalse(self.report.exists())

    def test_notes_reject_evidence_outside_the_batch(self):
        self.content['batches'][0]['notes'] = {'F02-H01': 'Points to a different diff.'}
        self.save()
        result = self.run_cli('explain', self.directory, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('F02-H01', result.stderr)
        self.assertFalse(self.report.exists())

    def test_rejects_duplicate_missing_or_modified_evidence_before_delivery(self):
        for ids in (['F01-H01', 'F01-H01'], ['F99-H99']):
            self.content['batches'][0]['evidence'] = ids
            self.save()
            self.assertNotEqual(self.run_cli('explain', self.directory, check=False).returncode, 0)
            self.assertFalse(self.report.exists())
        self.content['batches'][0]['evidence'] = ['F01-H01']
        self.save()
        frozen = self.directory / 'sources' / 'source-01.diff'
        frozen.write_bytes(frozen.read_bytes() + b'\n')
        result = self.run_cli('explain', self.directory, check=False)
        self.assertIn('frozen display diff changed', result.stderr)
        self.assertFalse(self.report.exists())
