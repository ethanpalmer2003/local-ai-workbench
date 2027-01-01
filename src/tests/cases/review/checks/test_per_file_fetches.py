"""Per-file fetch policy: API strings, recursive HTTP fetchers and fetch-write loops are rejected."""

import tempfile
import unittest
from pathlib import Path

from src.review.checks import per_file_fetches


class PerFileFetchesTests(unittest.TestCase):
    def _issues(self, body: str) -> list[str]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "module.py"
            path.write_text(body, encoding="utf-8")
            return per_file_fetches._issues(path)

    def test_a_contents_api_url_is_rejected(self):
        found = self._issues('url = f"{api}/repos/{repo}/contents/{path}"\n')
        self.assertTrue(any("per-file fetch" in issue for issue in found))

    def test_a_download_url_read_is_rejected(self):
        found = self._issues('link = entry["download_url"]\n')
        self.assertTrue(any("per-file fetch" in issue for issue in found))

    def test_a_recursive_http_fetcher_is_rejected(self):
        body = (
            "import requests\n"
            "def walk(url):\n"
            "    data = requests.get(url, timeout=5).json()\n"
            "    for item in data:\n"
            "        walk(item)\n"
        )
        found = self._issues(body)
        self.assertTrue(any("recursive HTTP fetch" in issue for issue in found))

    def test_a_loop_fetching_and_writing_files_is_rejected(self):
        body = (
            "import requests\n"
            "def fetch(entries):\n"
            "    for entry in entries:\n"
            "        body = requests.get(entry, timeout=5).content\n"
            "        open(entry, 'wb').write(body)\n"
        )
        found = self._issues(body)
        self.assertTrue(any("per-file download loop" in issue for issue in found))

    def test_a_sparse_git_clone_is_accepted(self):
        body = 'command = ["git", "clone", "--filter=blob:none", "--sparse", repo]\n'
        self.assertEqual(self._issues(body), [])

    def test_one_raw_file_url_is_accepted(self):
        body = 'url = "https://raw.githubusercontent.com/org/repo/main/one.txt"\n'
        self.assertEqual(self._issues(body), [])

    def test_the_checker_itself_is_not_a_fetch_site(self):
        self.assertEqual(per_file_fetches._issues(Path(per_file_fetches.__file__)), [])


if __name__ == "__main__":
    unittest.main()
