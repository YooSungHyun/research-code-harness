"""The shell commands the guides tell an agent to run really do what the guide
says. Uses real `uv` and `git` in temporary directories."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _support import PHASES, fenced_blocks

GIT_ID = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
          "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def sh(command: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ID}
    env.pop("VIRTUAL_ENV", None)
    proc = subprocess.run(["bash", "-c", command], cwd=cwd, capture_output=True, text=True,
                          env=env, timeout=300)
    if check and proc.returncode != 0:
        raise AssertionError(f"$ {command}\n{proc.stdout}{proc.stderr}")
    return proc


def block_with(path: Path, needle: str) -> str:
    return next(b for b in fenced_blocks(path, "bash") if needle in b)


def branches(repo: Path) -> list[str]:
    return sorted(sh("git branch --format='%(refname:short)'", repo).stdout.split())


class Scaffold(unittest.TestCase):
    """A run prepares the folder it was started in: it makes none of its own."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="harness-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    @unittest.skipUnless(shutil.which("uv"), "uv not installed")
    def test_new_project_is_a_bare_uv_project_with_its_own_repo(self):
        block = block_with(PHASES / "understand.md", "uv init --bare")
        # a parent pyproject must not adopt the new project as a workspace member
        (self.tmp / "pyproject.toml").write_text('[project]\nname = "outer"\nversion = "0"\n')
        outer_before = (self.tmp / "pyproject.toml").read_text()
        sh("git init -q -b main", self.tmp)
        project = self.tmp / "work" / "todo"       # the folder keeps its name; the run has its own
        project.mkdir(parents=True)
        sh(block.replace("<name>", "todo-app"), project)
        self.assertEqual(sorted(p.name for p in project.iterdir()),
                         [".git", ".gitignore", ".python-version", "pyproject.toml"])
        self.assertIn('name = "todo-app"', (project / "pyproject.toml").read_text())
        # the harness's records and track worktrees never enter the repository
        (project / ".harness").mkdir()
        (project / ".harness" / "PLAN.md").write_text("- [ ] S1 x\n")
        (project / "tracks").mkdir()
        (project / "tracks" / "x").write_text("x")
        status = sh("git status --porcelain", project).stdout.split()
        self.assertEqual(status, ["??", ".gitignore", "??", ".python-version", "??", "pyproject.toml"])
        self.assertEqual((self.tmp / "pyproject.toml").read_text(), outer_before)
        top = sh("git rev-parse --show-toplevel", project).stdout.strip()
        self.assertEqual(Path(top).resolve(), project.resolve())
        self.assertIn('requires-python = ">=3.12"', (project / "pyproject.toml").read_text())
        # uv works in it without touching the outer project, on the Python that
        # was asked for and not on a newer one that happens to be installed
        version = sh("uv run python -c 'import sys; print(sys.version_info[:2])'", project).stdout
        self.assertEqual(version.strip(), "(3, 12)")

    @unittest.skipUnless(shutil.which("uv"), "uv not installed")
    def test_a_new_project_keeps_what_was_already_in_the_folder(self):
        # The folder is the user's, even when nothing in it is code: an ignore
        # file of theirs is added to, not replaced, and a repository they had
        # made (without a commit yet) is used, not made again.
        project = self.tmp / "notes"
        project.mkdir()
        sh("git init -q -b trunk", project)
        (project / ".gitignore").write_text("secret.txt\n")
        (project / "idea.md").write_text("what I want\n")
        sh(block_with(PHASES / "understand.md", "uv init --bare").replace("<name>", "idea-tool"), project)
        ignored = (project / ".gitignore").read_text().splitlines()
        self.assertEqual(ignored[0], "secret.txt")
        self.assertIn(".harness/", ignored)
        self.assertEqual((project / "idea.md").read_text(), "what I want\n")
        self.assertEqual(sh("git symbolic-ref --short HEAD", project).stdout.strip(), "trunk")

    def _their_repo(self) -> Path:
        repo = self.tmp / "theirs"
        repo.mkdir()
        sh("git init -q -b main && echo code > app.py && git add -A && git commit -q -m base", repo)
        (repo / "wip.txt").write_text("uncommitted\n")
        (repo / "tracks").mkdir()               # a folder of their own with "our" name
        (repo / "tracks" / "notes.txt").write_text("theirs\n")
        return repo

    def _snapshot(self, repo: Path) -> tuple:
        return (sh("git status --porcelain", repo).stdout, branches(repo),
                sh("git worktree list", repo).stdout,
                (repo / ".git" / "info" / "exclude").read_text(),
                sh("git rev-parse HEAD", repo).stdout)

    def test_their_repository_is_worked_in_place_on_a_branch_of_its_own(self):
        repo = self.tmp / "theirs"
        repo.mkdir()
        sh("git init -q -b develop && echo code > app.py && echo keep > .gitignore && git add -A && "
           "git commit -q -m base", repo)
        (repo / "app.py").write_text("code\nhalf an idea of theirs\n")   # changed, not committed
        (repo / "wip.txt").write_text("uncommitted\n")                  # new, not committed
        base = sh("git rev-parse HEAD", repo).stdout
        block = block_with(PHASES / "understand.md", "git rev-parse --abbrev-ref HEAD")
        out = sh(block.replace("<name>", "feat"), repo).stdout
        # the commands show what is theirs and where they were, before anything moves
        self.assertIn(" M app.py", out)
        self.assertIn("?? wip.txt", out)
        self.assertIn("develop", out.split())
        self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", repo).stdout.strip(), "harness/feat")
        # what they had not committed is still there, exactly as they left it
        self.assertEqual((repo / "app.py").read_text(), "code\nhalf an idea of theirs\n")
        self.assertEqual((repo / "wip.txt").read_text(), "uncommitted\n")
        # the harness's own files are invisible to git, and their ignore file is not touched
        (repo / ".harness").mkdir()
        (repo / ".harness" / "STATUS.md").write_text("status: running\n")
        (repo / "CLAUDE.local.md").write_text("context\n")
        (repo / ".venv").mkdir()
        (repo / ".venv" / "pyvenv.cfg").write_text("x")
        self.assertEqual(sh("git status --porcelain", repo).stdout, " M app.py\n?? wip.txt\n")
        self.assertEqual((repo / ".gitignore").read_text(), "keep\n")
        # an item's commit, staged by name as the build guide says, takes neither of their files
        (repo / "feature.py").write_text("new\n")
        sh("git add feature.py && git commit -q -m 'add the feature'", repo)
        self.assertEqual(sh("git show --stat --format= HEAD", repo).stdout.split()[0], "feature.py")
        self.assertEqual(sh("git status --porcelain", repo).stdout, " M app.py\n?? wip.txt\n")
        self.assertIn("never `git add -A` and never `git commit -a`", (PHASES / "build.md").read_text())
        # the branch they were on has not moved, and the report's commands take them back and the work in
        self.assertEqual(sh("git rev-parse develop", repo).stdout, base)
        take = block_with(PHASES / "report.md", "git switch <the branch they were on>     # back")
        back, merge, drop = [line.split("#")[0].strip() for line in take.splitlines()]
        sh(back.replace("<the branch they were on>", "develop"), repo)
        self.assertEqual((repo / "app.py").read_text(), "code\nhalf an idea of theirs\n")
        self.assertFalse((repo / "feature.py").exists())
        sh(merge.replace("<name>", "feat"), repo)
        self.assertEqual((repo / "feature.py").read_text(), "new\n")
        sh(drop.replace("<name>", "feat"), repo)
        self.assertEqual(branches(repo), ["develop"])

    def test_work_on_a_file_they_were_changing_takes_only_its_own_part_and_can_be_taken_back(self):
        # A real run added a line to a README that held an uncommitted line of
        # the user's. It committed only its own line; its report then gave a
        # plain `git switch`, which git refuses in exactly this case.
        repo = self.tmp / "theirs"
        repo.mkdir()
        lines = [f"line {n}" for n in range(1, 13)]
        (repo / "notes.md").write_text("\n".join(lines) + "\n")
        sh("git init -q -b develop && git add -A && git commit -q -m base", repo)
        theirs = "\n".join(lines + ["a thought of theirs"]) + "\n"
        (repo / "notes.md").write_text(theirs)                               # changed, not committed
        (repo / "wip.txt").write_text("uncommitted\n")
        sh(block_with(PHASES / "understand.md", "git rev-parse --abbrev-ref HEAD").replace("<name>", "feat"), repo)
        # the item changes the same file, at the other end
        both = "\n".join(["the run's line"] + lines + ["a thought of theirs"]) + "\n"
        (repo / "notes.md").write_text(both)
        patch = sh("git diff -- notes.md", repo).stdout
        head, *hunks = re.split(r"(?m)^(?=@@ )", patch)
        self.assertEqual(len(hunks), 2, "the two changes are apart, so git shows them as two hunks")
        (self.tmp / "mine.patch").write_text(head + hunks[0])               # only the run's hunk
        self.assertIn("`git apply --cached`", (PHASES / "understand.md").read_text())
        sh(f"git apply --cached {self.tmp / 'mine.patch'} && git commit -q -m 'add a line'", repo)
        self.assertNotIn("a thought of theirs", sh("git show HEAD:notes.md", repo).stdout)
        self.assertEqual((repo / "notes.md").read_text(), both)
        self.assertEqual(sh("git status --porcelain", repo).stdout, " M notes.md\n?? wip.txt\n")
        # the plain commands of the report do not work here, which is why it has others for this case
        plain = block_with(PHASES / "report.md", "git switch <the branch they were on>     # back")
        refused = sh(plain.splitlines()[0].split("#")[0].replace("<the branch they were on>", "develop"),
                     repo, check=False)
        self.assertNotEqual(refused.returncode, 0)
        self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", repo).stdout.strip(), "harness/feat")
        # and the report guide has them tried in a copy first, so that what is written down works
        copy_block = block_with(PHASES / "report.md", 'cp -a . "$tmp/take"')
        out = sh(copy_block + " && git status --porcelain && pwd", repo).stdout
        copy = Path(out.split()[-1])
        self.addCleanup(shutil.rmtree, copy.parent, ignore_errors=True)
        self.assertIn(" M notes.md", out)
        take = block_with(PHASES / "report.md", "git stash -u")
        commands = " && ".join(line.split("#")[0].strip() for line in take.splitlines())
        for folder in (copy, repo):                                          # in the copy, then for real
            sh(commands.replace("<the branch they were on>", "develop").replace("<name>", "feat"), folder)
            self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", folder).stdout.strip(), "develop")
            self.assertEqual((folder / "notes.md").read_text(), both)        # the work and their thought
            self.assertEqual(sh("git show HEAD:notes.md", folder).stdout, "\n".join(["the run's line"] + lines) + "\n")
            self.assertEqual(sh("git status --porcelain", folder).stdout, " M notes.md\n?? wip.txt\n")
            self.assertEqual(sh("git stash list", folder).stdout, "")

    def test_a_repository_named_in_the_request_is_cloned_here_and_never_written_to(self):
        repo = self._their_repo()
        before = self._snapshot(repo)
        block = block_with(PHASES / "understand.md", "git clone -q <path or url> .")
        project = self.tmp / "empty"
        project.mkdir()
        sh(block.replace("<path or url>", str(repo)).replace("<name>", "feat"), project)
        (project / ".harness").mkdir()
        (project / ".harness" / "STATUS.md").write_text("status: running\n")
        (project / "CLAUDE.local.md").write_text("context\n")
        (project / "tracks").mkdir()
        (project / "tracks" / "x").write_text("x")
        (project / ".venv").mkdir()
        (project / ".venv" / "pyvenv.cfg").write_text("x")
        self.assertEqual(sh("git status --porcelain", project).stdout, "",
                         "the harness's records show up as changes in the clone")
        self.assertEqual(sh("git rev-parse --abbrev-ref HEAD", project).stdout.strip(), "harness/feat")
        self.assertFalse((project / "wip.txt").exists())
        # work in the clone, tracks included, leaves their repository exactly as it was
        setup = block_with(PHASES / "build.md", "git worktree add -q tracks/T1")
        sh("echo feature >> app.py && git add app.py && git commit -q -m feature", project)
        sh("rm -rf tracks && " + setup.replace("<branch>", "harness/feat"), project)
        self.assertEqual(self._snapshot(repo), before)
        # and they can take the branch when they want it, with the documented command
        fetch = block_with(PHASES / "report.md", "fetch <project folder>")
        sh(fetch.replace("<their repository>", str(repo)).replace("<project folder>", str(project))
           .replace("<name>", "feat"), self.tmp)
        self.assertEqual(branches(repo), ["harness/feat", "main"])
        self.assertIn("feature", sh("git show harness/feat:app.py", repo).stdout)
        self.assertEqual(sh("git status --porcelain", repo).stdout, before[0])

    def _git_bookkeeping(self, repo: Path) -> tuple:
        git = repo / ".git"
        return ((git / "index").read_bytes(), (git / "index").stat().st_mtime_ns, git.stat().st_mtime_ns)

    def _make_git_want_to_refresh(self, repo: Path) -> None:
        """Same content, another time on the file: the index's cached data is stale."""
        old = (repo / "app.py").stat().st_mtime - 1000
        os.utime(repo / "app.py", (old, old))
        old = (repo / "app.py").stat().st_mtime - 1000  # a second step: never the cached value
        os.utime(repo / "app.py", (old, old))

    def test_looking_at_their_checkout_leaves_even_its_index_alone(self):
        # A run looked at a user's repository with `git status`, and git rewrote
        # the index there. The commands the guide gives for looking must not.
        repo = self._their_repo()
        self._make_git_want_to_refresh(repo)
        before = self._git_bookkeeping(repo)
        sh("git status --porcelain", repo)
        if self._git_bookkeeping(repo) == before:
            self.skipTest("this git does not rewrite the index on a plain status: nothing to detect")
        guide = PHASES / "understand.md"
        look = block_with(guide, "--no-optional-locks").replace("<their repository>", str(repo))
        self.assertIn("status --porcelain", look)
        self._make_git_want_to_refresh(repo)
        before = self._git_bookkeeping(repo)
        out = sh(look, self.tmp).stdout
        self.assertIn("wip.txt", out)           # it does see the uncommitted file
        self.assertIn("base", out)              # and the history
        self.assertEqual(self._git_bookkeeping(repo), before)
        # the way the guide gives to see an uncommitted change, from outside
        compare = re.search(r"`(git diff --no-index [^`]+)`", guide.read_text()).group(1)
        copy = self.tmp / "clone"
        sh(f"git clone -q {repo} {copy}", self.tmp)
        (repo / "app.py").write_text("code\nchanged by them\n")
        self._make_git_want_to_refresh(repo)
        before = self._git_bookkeeping(repo)
        shown = sh(compare.replace("<their repository>", str(repo)).replace("<file>", "app.py"),
                   copy, check=False)             # run from the clone, as the guide's paths are
        self.assertIn("+changed by them", shown.stdout)
        self.assertEqual(self._git_bookkeeping(repo), before)
        # which is why the guide does not offer `git diff` there, with or without the option
        sh(f"git --no-optional-locks -C {repo} diff --stat", self.tmp)
        if self._git_bookkeeping(repo) != before:
            self.assertIn("does not make\n`git diff` safe", guide.read_text())

    def test_what_still_runs_from_the_project_folder_is_listed(self):
        # An agent left a server running after it returned. The report guide's
        # listing finds what runs from inside the folder, and nothing else.
        project = self.tmp / "feat"
        (project / "demo").mkdir(parents=True)
        inside = subprocess.Popen(["sleep", "60"], cwd=project / "demo")
        outside = subprocess.Popen(["sleep", "60"], cwd=self.tmp)
        self.addCleanup(lambda: [(p.kill(), p.wait()) for p in (inside, outside)])
        listing = sh(block_with(PHASES / "report.md", "/proc/[0-9]*"), project).stdout
        pids = [int(line.split()[0]) for line in listing.splitlines()]
        self.assertIn(inside.pid, pids)
        self.assertNotIn(outside.pid, pids)

    def test_the_clean_state_of_the_verify_guide_lacks_what_was_never_committed(self):
        project = self.tmp / "p"
        project.mkdir()
        sh("git init -q -b main && echo code > app.py && git add -A && git commit -q -m base", project)
        (project / "forgotten.py").write_text("never committed\n")
        block = block_with(PHASES / "verify.md", 'git clone -q . "$tmp/copy"')
        out = sh(block + " && ls && pwd", project).stdout.split()
        self.addCleanup(shutil.rmtree, Path(out[-1]).parent, ignore_errors=True)
        self.assertIn("app.py", out)
        self.assertNotIn("forgotten.py", out)

    def test_code_that_is_not_a_repository_becomes_one_where_it_is(self):
        folder = self.tmp / "loose"
        folder.mkdir()
        (folder / "script.py").write_text("print('hi')\n")
        (folder / ".harness").mkdir()           # the records are there before the first commit
        (folder / ".harness" / "x").write_text("x")
        block = block_with(PHASES / "understand.md", '"chore: starting point"')
        sh(block, folder)
        self.assertEqual(sh("git log --oneline", folder).stdout.count("\n"), 1)
        self.assertEqual(sh("git ls-files", folder).stdout.split(), ["script.py"])
        self.assertEqual(sh("git status --porcelain", folder).stdout, "")
        self.assertEqual(sorted(p.name for p in folder.iterdir()), [".git", ".harness", "script.py"])


class Tracks(unittest.TestCase):
    """Two alternatives worked side by side inside the project folder, one kept."""

    BRANCH = "main"

    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix="harness-test-"))
        self.addCleanup(shutil.rmtree, self.project, ignore_errors=True)
        ignore = next(line for line in block_with(PHASES / "understand.md", "uv init --bare").splitlines()
                      if "> .gitignore" in line)
        sh(f"git init -q -b main && {ignore} && echo base > app.txt && echo 'how to run' > CLAUDE.md && "
           "git add -A && git commit -q -m 'shared base'", self.project)
        self.records = self.project / ".harness"
        self.records.mkdir()
        (self.records / "PLAN.md").write_text("## Checklist\n- [x] S1 shared\n- [ ] S3 option\n")
        self.setup_block = block_with(PHASES / "build.md", "git worktree add -q tracks/T1")
        result = sh(self.guide(self.setup_block), self.project)
        self.assertEqual(result.stdout, "", "the tree was not clean before the tracks parted")
        for track, text in (("T1", "option A"), ("T2", "option B")):
            # each track changes the code and its own copy of the context file
            sh(f"echo '{text}' >> app.txt && echo 'run {text}' >> CLAUDE.md && git add -A && "
               f"git commit -q -m '[S3] {text}'", self.project / "tracks" / track)

    def guide(self, block: str) -> str:
        return block.replace("<branch>", self.BRANCH)

    def _records_change_meanwhile(self):
        (self.records / "PLAN.md").write_text("## Checklist\n- [x] S1 shared\n- [x] S3 option\n")
        (self.records / "REPORT.md").write_text("the report\n")

    def _assert_records_intact(self):
        self.assertIn("- [x] S3 option", (self.records / "PLAN.md").read_text())
        self.assertEqual((self.records / "REPORT.md").read_text(), "the report\n")

    def _compare_and_merge(self):
        self._records_change_meanwhile()
        merge = self.guide(block_with(PHASES / "verify.md", "--ff-only <branch>-T1"))
        result = sh(merge, self.project, check=False)
        self.assertEqual(result.returncode, 0, "the documented merge of the recommended track failed:\n"
                         + result.stderr)

    def _close_with_report_on_every_branch(self):
        close = block_with(PHASES / "report.md", "cp .harness/REPORT.md REPORT.md")
        sh(close, self.project)
        sh(f"git switch -q {self.BRANCH}-T2 && {close} && git switch -q {self.BRANCH}", self.project)

    def _report_commands(self, which: str) -> str:
        block = self.guide(block_with(PHASES / "report.md", "# or keep the other one instead"))
        look, rest = block.split("# keep the recommended one")
        keep, other = rest.split("# or keep the other one instead")
        return {"look": look, "recommended": keep.split("\n", 1)[1], "other": other}[which]

    def test_tracks_do_not_disturb_the_project_branch_or_each_other(self):
        self.assertEqual(sh("git status --porcelain", self.project).stdout, "")
        self.assertFalse((self.project / "tracks/T1/.harness").exists(),
                         "a worktree must not carry its own copy of the records")
        self.assertEqual((self.project / "app.txt").read_text(), "base\n")
        self.assertIn("option A", (self.project / "tracks/T1/app.txt").read_text())
        self.assertNotIn("option A", (self.project / "tracks/T2/app.txt").read_text())
        self.assertEqual(branches(self.project), ["main", "main-T1", "main-T2"])

    def test_parting_twice_fails_which_is_why_the_guide_says_to_look_first(self):
        again = sh(self.guide(self.setup_block), self.project, check=False)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn("If `tracks/` already exists", (PHASES / "build.md").read_text())

    def test_after_the_comparison_the_project_folder_is_the_recommended_result_alone(self):
        self._compare_and_merge()
        self.assertFalse((self.project / "tracks").exists(),
                         "worktrees left in the project folder are picked up by every test run there")
        self.assertEqual(len(sh("git worktree list", self.project).stdout.splitlines()), 1)
        self.assertIn("option A", (self.project / "app.txt").read_text())
        self.assertEqual(branches(self.project), ["main", "main-T1", "main-T2"])
        self.assertEqual(sh("git status --porcelain", self.project).stdout, "")
        sh("git merge-base --is-ancestor main-T1 HEAD", self.project)   # the closing item's check
        self._assert_records_intact()

    def test_the_other_track_can_be_looked_at_and_left_again(self):
        self._compare_and_merge()
        self._close_with_report_on_every_branch()
        first, back = [l.strip() for l in self._report_commands("look").splitlines()
                       if l.strip().startswith("git")]
        sh(first, self.project)
        self.assertIn("option B", (self.project / "app.txt").read_text())
        self._assert_records_intact()
        sh(back, self.project)
        self.assertIn("option A", (self.project / "app.txt").read_text())

    def test_keeping_the_recommended_track_drops_the_other(self):
        self._compare_and_merge()
        self._close_with_report_on_every_branch()
        sh(self._report_commands("recommended"), self.project)
        self.assertEqual(branches(self.project), ["main"])
        self.assertIn("option A", (self.project / "app.txt").read_text())
        self.assertEqual((self.project / "REPORT.md").read_text(), "the report\n")
        self._assert_records_intact()

    def test_keeping_the_other_track_keeps_its_report_and_its_own_context_file(self):
        self._compare_and_merge()
        self._close_with_report_on_every_branch()
        sh(self._report_commands("other"), self.project)
        self._assert_records_intact()
        text = (self.project / "app.txt").read_text()
        self.assertIn("option B", text)
        self.assertNotIn("option A", text)
        self.assertEqual((self.project / "REPORT.md").read_text(), "the report\n")
        self.assertIn("run option B", (self.project / "CLAUDE.md").read_text())
        self.assertEqual(branches(self.project), ["main"])
        self.assertEqual(sh("git status --porcelain", self.project).stdout, "")

    def test_a_late_fix_to_shared_code_reaches_both_tracks(self):
        sh("echo fixed > shared.txt && git add -A && git commit -q -m 'fix shared'",
           self.project / "tracks/T1")
        commit = sh("git rev-parse HEAD", self.project / "tracks/T1").stdout.strip()
        sh(f"git cherry-pick {commit}", self.project / "tracks/T2")
        self.assertEqual((self.project / "tracks/T2/shared.txt").read_text(), "fixed\n")
        self.assertIn("git cherry-pick", (PHASES / "build.md").read_text())
        self._compare_and_merge()   # the fast-forward still works afterwards


if __name__ == "__main__":
    unittest.main()
