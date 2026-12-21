"""The console-output rule: one line per print, or a table through render_table."""

import contextlib
import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from scripts.review import output_lines


class OutputLines(unittest.TestCase):
    def _issues(self, source: str) -> list[str]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return output_lines._issues(path)

    def test_two_content_lines_in_one_print_are_flagged(self):
        found = self._issues('print("Local commit: base\\nUpstream commit: upstream")\n')
        self.assertEqual(len(found), 1)
        self.assertIn("2 lines", found[0])

    def test_a_leading_blank_line_is_a_separator(self):
        self.assertEqual(self._issues('print("\\n=== SECTION ===")\n'), [])

    def test_a_single_line_and_a_table_call_are_allowed(self):
        self.assertEqual(self._issues('print("done")\nprint(render_table(rows, columns))\n'), [])

    def test_an_f_string_with_two_content_lines_is_flagged(self):
        found = self._issues('print(f"a: {one}\\nb: {two}")\n')
        self.assertEqual(len(found), 1)

    def _kinds(self, source: str) -> list[str]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return [kind for _line, kind in output_lines._listing_sites(path)]

    def test_a_newline_joined_dump_is_a_plain_list(self):
        self.assertEqual(self._kinds('def show(rows):\n    print("\\n".join(str(row) for row in rows))\n'), ["plain"])

    def test_a_dump_through_a_variable_is_still_a_plain_list(self):
        source = 'def show(rows):\n    text = "\\n".join(str(row) for row in rows)\n    print(text)\n'
        self.assertEqual(self._kinds(source), ["plain"])

    def test_a_table_print_is_not_a_plain_list(self):
        self.assertEqual(self._kinds("def show(rows):\n    print(render_table(rows, columns))\n"), [])

    def test_a_grouped_dump_is_grouped_not_plain(self):
        source = "def show(rows):\n    by_group = defaultdict(list)\n    print('\\n'.join(str(row) for row in rows))\n"
        self.assertEqual(self._kinds(source), ["grouped"])

    def test_a_pure_listing_loop_is_a_plain_list(self):
        source = "def show(rows):\n    for row in rows:\n        print(row)\n"
        self.assertEqual(self._kinds(source), ["plain"])

    def test_a_nested_listing_loop_with_a_header_is_grouped(self):
        source = (
            "def show(groups):\n"
            "    for title, rows in groups.items():\n"
            "        print(title)\n"
            "        for row in rows:\n"
            "            print(row)\n"
        )
        self.assertEqual(self._kinds(source), ["grouped"])

    def test_a_progress_print_beside_work_is_not_a_list(self):
        source = "def run(rows):\n    for row in rows:\n        print(f'[CASE] {row}')\n        subprocess.run(row)\n"
        self.assertEqual(self._kinds(source), [])

    def test_width_padded_fields_make_a_loop_a_table(self):
        source = "def show(rows):\n    for name, size in rows:\n        print(f'{name:<20} {size:>8}')\n"
        self.assertEqual(self._kinds(source), ["table"])

    def test_a_loop_that_assigns_from_work_is_progress_not_a_list(self):
        source = (
            "def run(rows):\n"
            "    for stage in ('warmup', 'request'):\n"
            "        print(stage)\n"
            "        result = measure(stage)\n"
        )
        self.assertEqual(self._kinds(source), [])

    def test_a_log_tail_join_is_passthrough_not_a_list(self):
        source = "def show(text):\n    print('\\n'.join(text.splitlines()[-20:]))\n"
        self.assertEqual(self._kinds(source), [])

    def test_width_only_padding_lines_columns_up(self):
        source = "def show(rows):\n    for words, total in rows:\n        print(f'{words:6d} {total:6d}')\n"
        self.assertEqual(self._kinds(source), ["table"])

    def test_a_loop_appending_work_results_is_progress_not_a_list(self):
        source = "def run(rows):\n    for row in rows:\n        print(row)\n        results.append(measure(row))\n"
        self.assertEqual(self._kinds(source), [])

    def _main_code(self, source: str) -> tuple[int, str]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                code = output_lines.main([str(path)])
        return code, printed.getvalue()

    def _progress(self, source: str) -> list[int]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return output_lines._site_lines(path, "progress")

    def test_an_announce_print_before_the_work_is_progress(self):
        source = "def run(rows):\n    for row in rows:\n        print(f'[CASE] {row}')\n        subprocess.run(row)\n"
        self.assertEqual(self._progress(source), [3])

    def test_an_enumerated_announce_is_still_progress(self):
        source = (
            "def run(rows):\n"
            "    for index, row in enumerate(rows, 1):\n"
            "        print(f'{index}/{len(rows)} {row}')\n"
            "        subprocess.run(row)\n"
        )
        self.assertEqual(self._progress(source), [3])

    def test_a_result_print_after_the_work_is_not_progress(self):
        source = (
            "def run(rows):\n"
            "    for row in rows:\n"
            "        seconds = measure(row)\n"
            "        print(f'{row}: {seconds:.1f}')\n"
        )
        self.assertEqual(self._progress(source), [])

    def test_a_conditional_warning_after_the_work_is_not_progress(self):
        source = (
            "def run(rows):\n"
            "    for row in rows:\n"
            "        size = measure(row)\n"
            "        if size > 10:\n"
            "            print(f'[WARN] {row} is expensive')\n"
        )
        self.assertEqual(self._progress(source), [])

    def test_a_passthrough_of_producer_lines_is_not_progress(self):
        source = "def show(text):\n    for line in visible_lines(text):\n        print(line)\n"
        self.assertEqual(self._progress(source), [])

    def test_an_announce_inside_a_progress_loop_still_flags(self):
        source = (
            "def run(rows):\n    for row in progress(rows, 'case'):\n        print(row)\n        subprocess.run(row)\n"
        )
        self.assertEqual(self._progress(source), [3])

    def test_the_check_fails_on_a_plain_printed_list(self):
        code, printed = self._main_code('def show(rows):\n    print("\\n".join(str(r) for r in rows))\n')
        self.assertEqual(code, 1)
        self.assertIn("printed list is neither", printed)

    def test_the_check_fails_on_a_progress_print(self):
        source = "def run(rows):\n    for row in rows:\n        print(f'[CASE] {row}')\n        subprocess.run(row)\n"
        code, printed = self._main_code(source)
        self.assertEqual(code, 1)
        self.assertIn("progress print", printed)

    def _untagged(self, source: str) -> list[int]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return output_lines._site_lines(path, "untagged")

    def test_an_untagged_authored_print_is_flagged(self):
        self.assertEqual(self._untagged('def show():\n    print("hello")\n'), [2])
        self.assertEqual(self._untagged('def show(rows):\n    print(f"{rows} done")\n'), [2])

    def test_tagged_and_exempt_shapes_are_not_flagged(self):
        self.assertEqual(self._untagged('def show():\n    print("[OK] done")\n'), [])
        self.assertEqual(self._untagged('def show(tag):\n    print(f"[{tag}] done")\n'), [])
        self.assertEqual(self._untagged("def show(rows):\n    print(render_table(rows, columns))\n"), [])
        self.assertEqual(self._untagged("def show(text):\n    print(text)\n"), [])
        self.assertEqual(self._untagged('def show():\n    print("=== SECTION ===")\n'), [])
        self.assertEqual(self._untagged('def show(row):\n    print(f"{row}")\n'), [])

    def test_the_check_fails_on_an_untagged_print(self):
        code, printed = self._main_code('def show():\n    print("hello")\n')
        self.assertEqual(code, 1)
        self.assertIn("untagged print", printed)

    def _prose(self, source: str) -> list[int]:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text(source, encoding="utf-8")
            return output_lines._site_lines(path, "prose")

    def test_a_sentence_like_print_is_prose(self):
        source = 'def show():\n    print("[OK] The drafter was built from the latest revision of its source shards.")\n'
        self.assertEqual(self._prose(source), [2])

    def test_a_next_instruction_and_short_data_lines_are_not_prose(self):
        self.assertEqual(self._prose('def show():\n    print("[NEXT] --apply moves everything to trash")\n'), [])
        self.assertEqual(self._prose('def show(n):\n    print(f"[OK] pin=latest, count={n}")\n'), [])

    def test_the_check_passes_a_table_print(self):
        code, _printed = self._main_code("def show(rows):\n    print(render_table(rows, columns))\n")
        self.assertEqual(code, 0)

    def test_the_census_counts_prints_by_content_lines(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sample.py"
            path.write_text('print("one")\nprint(render_table(rows, columns))\n', encoding="utf-8")
            counts = output_lines._census([path])
        self.assertEqual(counts[1], 1)
        self.assertEqual(counts[0], 1)
