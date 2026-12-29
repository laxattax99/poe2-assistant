"""Tests for scripts/local_store.py. Offline; uses throwaway git repositories with invented content.

Run with the other repository tests (see README.md):
    python3 -m unittest discover -s tests -p 'test_*.py'
"""

import contextlib
import importlib.util
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("local_store", ROOT / "scripts" / "local_store.py")
ls = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ls)

GIT = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid"]
GENERAL_LOG = "## [2026-01-01] ingest | Official Wiki page"
PERSONAL_LOG = "## [2026-01-02] ingest | Invented character note"
GENERAL_INDEX = "- [Official page](sources/official.md): general. Patch: 1.0.1."
PERSONAL_INDEX = "- [Invented build](builds/invented-build.md): personal. Patch: 1.0.0."


def git(repo, *args):
    return subprocess.run(GIT + ["-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def quiet(fn, *args):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args)


class LocalStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="local-store-test-"))
        repo = cls.tmp / "source"
        repo.mkdir()
        git(repo, "init", "-q")
        # Commit A: everything, as the tracked tree held it before the move.
        write(repo, "characters/ACTIVE.md", "# Active Character\n\nactive: none\n")
        write(repo, "raw/build-guides/invented-guide/2026-01-01-full/guide.json", "{}\n")
        write(repo, "raw/build-guides/invented-guide/2026-01-01-full/overview.md", "# Invented guide\n")
        write(repo, "wiki/builds/invented-build.md", "---\ntitle: Invented build\n---\n")
        write(repo, "wiki/sources/invented-source.md", "---\ntitle: Invented source\n---\n")
        write(repo, "wiki/sources/official.md", "---\ntitle: Official\n---\n")
        write(repo, "wiki/log.md", f"# Log\n\n{GENERAL_LOG}\n\n- general\n\n{PERSONAL_LOG}\n\n- personal\n")
        write(repo, "wiki/index.md", f"# Index\n\n## Sources\n\n{GENERAL_INDEX}\n\n## Builds\n\n{PERSONAL_INDEX}\n")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "before the move")
        cls.before = git(repo, "rev-parse", "HEAD")
        # Commit B: the personal files leave the tracked tree; the templates arrive.
        git(repo, "rm", "-r", "-q", "characters", "raw/build-guides", "wiki/builds", "wiki/sources/invented-source.md")
        write(repo, "wiki/log.md", f"# Log\n\n{GENERAL_LOG}\n\n- general\n")
        write(repo, "wiki/index.md", f"# Index\n\n## Sources\n\n{GENERAL_INDEX}\n")
        shutil.copytree(ROOT / "templates", repo / "templates")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "after the move")
        cls.source = repo
        cls.after = git(repo, "rev-parse", "HEAD")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def fresh_clone(self):
        dst = Path(tempfile.mkdtemp(prefix="local-store-clone-", dir=self.tmp)) / "repo"
        subprocess.run(["git", "clone", "-q", str(self.source), str(dst)], check=True)
        return dst

    def test_populate_moves_personal_files_into_local_and_is_idempotent(self):
        repo = self.fresh_clone()
        quiet(ls.populate, repo, self.before, self.before)
        local = repo / "local"
        self.assertTrue((local / ".git").is_dir())
        self.assertIn("active: none", (local / "characters" / "ACTIVE.md").read_text(encoding="utf-8"))
        self.assertTrue((local / "raw" / "build-guides" / "invented-guide" / "2026-01-01-full" / "guide.json").exists())
        self.assertTrue((local / "wiki" / "builds" / "invented-build.md").exists())
        self.assertTrue((local / "wiki" / "sources" / "invented-source.md").exists())
        # General pages stay tracked; they are not copied.
        self.assertFalse((local / "wiki" / "sources" / "official.md").exists())
        log = (local / "wiki" / "log.md").read_text(encoding="utf-8")
        self.assertIn(PERSONAL_LOG, log)
        self.assertNotIn(GENERAL_LOG, log)
        index = (local / "wiki" / "index.md").read_text(encoding="utf-8")
        self.assertIn(PERSONAL_INDEX, index)
        self.assertNotIn(GENERAL_INDEX, index)
        self.assertLess(index.index("## Builds"), index.index(PERSONAL_INDEX))
        commits = git(local, "rev-list", "--count", "HEAD")
        before_log = (local / "wiki" / "log.md").read_text(encoding="utf-8")
        quiet(ls.populate, repo, self.before, self.before)
        self.assertEqual(before_log, (local / "wiki" / "log.md").read_text(encoding="utf-8"))
        self.assertEqual(commits, git(local, "rev-list", "--count", "HEAD"))

    def test_target_revision_decides_what_is_tracked(self):
        # The live copy stays on the old commit; the target is the new one.
        repo = self.fresh_clone()
        git(repo, "checkout", "-q", self.before)
        quiet(ls.populate, repo, self.before, self.before, self.after)
        local = repo / "local"
        self.assertTrue((local / "wiki" / "builds" / "invented-build.md").exists())
        self.assertIn(PERSONAL_LOG, (local / "wiki" / "log.md").read_text(encoding="utf-8"))

    def test_existing_files_are_never_overwritten(self):
        repo = self.fresh_clone()
        write(repo, "local/characters/ACTIVE.md", "active: my-character\n")
        quiet(ls.populate, repo, self.before, self.before)
        self.assertEqual((repo / "local" / "characters" / "ACTIVE.md").read_text(encoding="utf-8"), "active: my-character\n")

    def test_init_creates_local_from_templates_and_is_idempotent(self):
        repo = self.fresh_clone()
        quiet(ls.init_local, repo)
        self.assertTrue((repo / "local" / "wiki" / "index.md").exists())
        self.assertTrue((repo / "local" / "characters" / "_template.md").exists())
        self.assertEqual(quiet(ls.init_local, repo), [])

    def test_log_entries_are_personal_only_when_the_tracked_log_lacks_them(self):
        text = f"# Log\n\n{GENERAL_LOG}\n\n- a\n\n{PERSONAL_LOG}\n\n- b\n"
        tracked = {GENERAL_LOG}
        personal = [h for h, _ in ls.log_entries(text) if ls.is_personal_log_entry(h, tracked)]
        self.assertEqual(personal, [PERSONAL_LOG])


if __name__ == "__main__":
    unittest.main()
