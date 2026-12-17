"""The instructions hang together: what one file names, another provides, and
what the guides show is what the hook reads."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from _support import (AGENTS, HOOK, PHASES, ROOT, RULES, SKILLS, fenced_blocks, frontmatter,
                      load_hook, make_project)

PHASE_NAMES = ["understand", "discover", "plan", "build", "verify", "report"]
# What someone who uses the plugin needs, and no more, in five languages. GitHub
# shows README.md, so that one is English; the Korean one is the original.
LANGUAGES = {"README.md": "English", "README.ko.md": "한국어", "README.zh.md": "简体中文",
             "README.ja.md": "日本語", "README.fr.md": "Français"}
READMES = [ROOT / name for name in LANGUAGES]
README, README_KO = ROOT / "README.md", ROOT / "README.ko.md"
DOCS = sorted((ROOT / "docs").glob("*.md"))       # how it works, the runner, what runs cost (Korean only)
PAGES = [*READMES, *DOCS]
GUIDES = [SKILLS / "harness" / "SKILL.md", *sorted(PHASES.glob("*.md")),
          SKILLS / "harness-resume" / "SKILL.md", SKILLS / "harness-browser" / "SKILL.md",
          *sorted(AGENTS.glob("*.md")), RULES]


class Structure(unittest.TestCase):
    def test_every_phase_has_its_guide(self):
        for phase in PHASE_NAMES + ["tooling"]:
            self.assertTrue((PHASES / f"{phase}.md").is_file(), phase)

    def test_each_phase_guide_hands_over_to_the_next(self):
        for phase, nxt in zip(PHASE_NAMES, PHASE_NAMES[1:]):
            text = (PHASES / f"{phase}.md").read_text()
            self.assertIn(f"`phase: {nxt}`", text, f"{phase}.md never sets phase: {nxt}")
            self.assertIn(f"`{nxt}.md`", text, f"{phase}.md never points to {nxt}.md")
        self.assertIn("`status: done`", (PHASES / "report.md").read_text())

    def test_skills_and_agents_have_valid_frontmatter(self):
        files = [p / "SKILL.md" for p in sorted(SKILLS.iterdir()) if p.is_dir()]
        files += sorted(AGENTS.glob("*.md"))
        self.assertTrue(files)
        for path in files:
            fields = frontmatter(path)
            expected = path.parent.name if path.name == "SKILL.md" else path.stem
            self.assertEqual(fields.get("name"), expected, path)
            listing = fields.get("description", "") + fields.get("when_to_use", "")
            self.assertGreater(len(fields.get("description", "")), 40, path)
            self.assertLessEqual(len(listing), 1536, f"{path}: listing text is truncated beyond 1536")

    def test_agents_named_in_the_guides_exist_and_every_agent_is_used(self):
        defined = {p.stem for p in AGENTS.glob("*.md")}
        guide_text = "\n".join(p.read_text() for p in GUIDES if p.parent != AGENTS)
        for agent in defined:
            self.assertIn(f"`{agent}`", guide_text, f"agent {agent} is never mentioned in a guide")
        retired = {"planner", "implementer", "experimenter", "demo-verifier", "claim-auditor",
                   "skeptic", "tooling-scout", "codebase-analyst", "literature-scout",
                   "prior-art-scout"}
        all_text = guide_text + "\n".join(p.read_text() for p in AGENTS.glob("*.md"))
        for name in retired:
            self.assertNotIn(f"`{name}`", all_text, f"retired agent {name} is still referenced")

    def test_agents_cannot_spawn_agents_and_reviewers_cannot_edit(self):
        for path in AGENTS.glob("*.md"):
            denied = frontmatter(path).get("disallowedTools", "")
            self.assertIn("Agent", denied, f"{path.name} may start agents of its own")
        for name in ("intent-checker", "reviewer"):
            denied = frontmatter(AGENTS / f"{name}.md")["disallowedTools"]
            self.assertIn("Edit", denied, f"{name} must not be able to edit the work it judges")

    def test_files_the_guides_point_to_exist(self):
        for path in GUIDES + PAGES:
            for target in re.findall(r"`((?:\.claude|\.claude-plugin|skills|agents|hooks|scripts|tests)/[\w./-]+)`",
                                     path.read_text()):
                if "<" in target or target.endswith("/"):
                    continue
                self.assertTrue((ROOT / target).exists(), f"{path.name} points to missing {target}")

    def test_the_plugin_registers_the_hook_that_exists(self):
        registered = json.loads((ROOT / "hooks" / "hooks.json").read_text())
        for event, argument in (("Stop", "stop"), ("SessionStart", "session-start")):
            commands = [h["command"] for group in registered["hooks"][event] for h in group["hooks"]]
            self.assertEqual(len(commands), 1, event)
            # wherever the plugin is installed, and never from the folder a run works in
            self.assertIn('"${CLAUDE_PLUGIN_ROOT}/hooks/harness_hook.py"', commands[0])
            self.assertNotIn("CLAUDE_PROJECT_DIR", commands[0])
            self.assertTrue(commands[0].rstrip().endswith(argument), commands[0])
        self.assertTrue(HOOK.is_file())
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
        self.assertNotIn("hooks", settings, "registered twice, the hook would run twice where the "
                                             "plugin is enabled in this repository")
        for rule in sum((settings["permissions"].get(k, []) for k in ("allow", "ask", "deny")), []):
            self.assertRegex(rule, r"^[A-Za-z]+(\(.+\))?$")
        # nobody answers a prompt in an unattended run, and a run never needs sudo
        self.assertIn("Bash(sudo *)", settings["permissions"]["deny"])


class APluginThatWorksInPlace(unittest.TestCase):
    """The harness is installed as a plugin, somewhere else on every machine,
    and a run works in the folder its session was started in."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_the_manifests_name_one_plugin_and_everything_uses_that_name(self):
        plugin = json.loads(self.text(".claude-plugin/plugin.json"))
        market = json.loads(self.text(".claude-plugin/marketplace.json"))
        self.assertEqual(plugin["name"], "harness")
        self.assertRegex(plugin["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual([(entry["name"], entry["source"]) for entry in market["plugins"]], [("harness", "./")])
        # a plugin's skills are called by its name: what the hook and the runner send must match
        self.assertEqual(load_hook().RESUME, f"/{plugin['name']}:harness-resume")
        runner = self.text("scripts/run.py")
        self.assertIn(f'"/{plugin["name"]}:harness-resume take-over"', runner)
        self.assertIn(f'f"/{plugin["name"]}:harness {{self.request}}"', runner)
        for path in READMES:
            readme = path.read_text()
            self.assertIn(f"/plugin install {plugin['name']}@{market['name']}", readme, path.name)
            self.assertIn(f"/{plugin['name']}:harness-resume", readme, path.name)

    def test_nothing_assumes_where_the_plugin_is_installed(self):
        for path in GUIDES:
            text, where = path.read_text(), str(path.relative_to(ROOT))
            self.assertNotIn(".claude/skills", text, where)
            self.assertNotIn(".claude/agents", text, where)
            self.assertNotIn(".claude/hooks", text, where)
            self.assertNotIn("projects/", text, where)
            self.assertNotIn("CLAUDE_PROJECT_DIR", text, where)
        # a skill names its own files by its folder, an agent by the plugin's root
        self.assertIn("`${CLAUDE_SKILL_DIR}/RULES.md`", self.text("skills/harness/SKILL.md"))
        self.assertIn("${CLAUDE_SKILL_DIR}/../harness/RULES.md", self.text("skills/harness-resume/SKILL.md"))
        self.assertIn('"${CLAUDE_SKILL_DIR}/scripts/browse.py"', self.text("skills/harness-browser/SKILL.md"))
        for agent in sorted(AGENTS.glob("*.md")):
            self.assertIn("read `${CLAUDE_PLUGIN_ROOT}/skills/harness/RULES.md`", agent.read_text(), agent.name)

    def test_the_rules_reach_every_session_without_a_claude_md(self):
        # A plugin's CLAUDE.md is not loaded into the sessions that use it, so
        # the rules are a file the skill reads first and every agent is sent to.
        self.assertTrue(RULES.is_file())
        self.assertIn("A plugin has no `CLAUDE.md` that\nloads by itself", RULES.read_text())
        skill = self.text("skills/harness/SKILL.md")
        self.assertLess(skill.index("${CLAUDE_SKILL_DIR}/RULES.md"), skill.index("## What \"accurate\" means here"))
        self.assertNotIn("**7. Stay inside the project folder.**", self.text("CLAUDE.md"),
                         "the rules of a run are back in a file no run reads")
        self.assertIn("skills/harness/RULES.md", self.text("CLAUDE.md"))

    def test_a_run_works_in_the_folder_it_was_started_in_and_leaves_what_is_the_users(self):
        skill = self.text("skills/harness/SKILL.md")
        self.assertIn("the **project folder**: the folder this\nsession was started in", skill)
        self.assertIn("this folder cannot hold the run", skill)
        rules = RULES.read_text()
        self.assertIn("the branch they were on is\nnot committed to, moved or deleted", rules)
        self.assertIn("what they had not committed is not\nstaged, stashed or reverted", rules)
        understand = self.text("skills/harness/phases/understand.md")
        for case in ("- **The user's own repository**", "- **Code that is not a git repository**",
                     "- **A repository the request names that is somewhere else**",
                     "- **Another request, while an earlier run here was never finished**",
                     "A run is not started in a home directory"):
            self.assertIn(case, understand)
        self.assertIn("without\ntouching their `.gitignore`", understand)
        self.assertIn("If they already keep a `CLAUDE.local.md`, that is theirs", understand)
        report = self.text("skills/harness/phases/report.md")
        self.assertIn("the\n  branch they were on has not been changed", report)
        self.assertIn("Leave the folder on\n`harness/<name>`", report)
        self.assertIn("do not force it and do not touch their file", self.text("skills/harness/phases/verify.md"))
        self.assertIn("In a folder without `.harness/` they do nothing", rules)


class OnlyWhenItsNameIsTyped(unittest.TestCase):
    """A run takes minutes and dollars where an ordinary answer takes seconds,
    and the plugin may be enabled in every project of its user. Before this, a
    session with the plugin reached for `harness` on a plain feature request,
    for `reviewer` on "review this", for `harness-browser` on "check this
    page" and for `scout` on a research question."""

    LIMIT = ("Only for a harness run (a session working a folder that has .harness/, "
             "started with /harness:harness); never for an ordinary request.")

    def test_the_skills_that_start_or_continue_a_run_cannot_be_chosen_by_the_model(self):
        for name in ("harness", "harness-resume"):
            fields = frontmatter(SKILLS / name / "SKILL.md")
            self.assertEqual(fields.get("disable-model-invocation"), "true", name)
            self.assertNotIn("when_to_use", fields, f"{name}: nothing invites the model to it")
            self.assertIn(f"only when typed - /harness:{name}", fields["description"])

    def test_the_parts_of_a_run_are_not_for_ordinary_requests_and_still_work_in_a_run(self):
        for agent in sorted(AGENTS.glob("*.md")):
            self.assertTrue(frontmatter(agent)["description"].startswith(self.LIMIT), agent.name)
        browser = frontmatter(SKILLS / "harness-browser" / "SKILL.md")
        self.assertTrue(browser["description"].startswith("For a harness run only"))
        # the reviewer is handed this skill when it starts, and the session of a run
        # loads it by itself: both need it to stay within the model's reach
        self.assertNotIn("disable-model-invocation", browser)
        self.assertIn("harness-browser", frontmatter(AGENTS / "reviewer.md")["skills"])

    def test_a_session_that_is_not_the_runs_is_told_to_leave_it_alone(self):
        understand = (PHASES / "understand.md").read_text()
        self.assertIn("that skill runs only when typed, so read it", understand)
        self.assertIn("the run is not the child's to continue", (PHASES / "tooling.md").read_text())

    def test_the_readme_says_so_where_it_cannot_be_missed(self):
        readme = README_KO.read_text()
        self.assertLess(readme.index("**부르지 않으면 돌지 않습니다.**"), readme.index("## 빠른 시작"))
        self.assertIn("요청 앞에 `/harness:harness`를 붙입니다. 붙이지 않으면 하네스는 돌지 않습니다.", readme)
        self.assertIn("## 이름을 쳐야만 돕니다", readme)
        self.assertLess(readme.index("## 이름을 쳐야만 돕니다"), readme.index("## 사용법"))
        self.assertNotIn("이름을 붙이는 쪽이 확실합니다", readme)
        english = README.read_text()
        self.assertLess(english.index("**It does not run unless you call it.**"), english.index("## Quick start"))
        self.assertIn("Put `/harness:harness` in front of the request. Without it, the harness does not run.", english)
        self.assertLess(english.index("## It runs only when its name is typed"), english.index("## Usage"))
        # how it was checked is kept, with the rest of the detail, outside the README
        self.assertIn("`disable-model-invocation: true`", (ROOT / "docs" / "how-it-works.md").read_text())


class AReadmeForWhoeverUsesIt(unittest.TestCase):
    """The README had grown to 500 lines: principles, internals, three cost
    studies, notes for whoever changes the plugin. Its owner asked for what a
    user has to understand, and nothing else; the rest moved to docs/."""

    def test_the_readme_stays_short_and_starts_with_how_to_begin(self):
        for path in READMES:
            self.assertLessEqual(len(path.read_text().splitlines()), 200, path.name)
        text = README_KO.read_text()
        headings = [line for line in text.splitlines() if line.startswith("## ")]
        self.assertEqual(headings[0], "## 빠른 시작")
        start = text[text.index("## 빠른 시작"):text.index("## 이름을 쳐야만 돕니다")]
        for step in ("**1. 설치합니다.**", "**2. 일을 시킬 폴더에서 세션을 엽니다.**", "**3. 요청합니다.**"):
            self.assertIn(step, start)
        self.assertIn("/harness:harness 할 일 목록에 마감일을 넣을 수 있게 해줘", start)
        english = README.read_text()
        self.assertEqual([line for line in english.splitlines() if line.startswith("## ")][0], "## Quick start")
        start = english[english.index("## Quick start"):english.index("## It runs only when its name is typed")]
        for step in ("**1. Install.**", "**2. Open a session in the folder where the work will happen.**", "**3. Ask.**"):
            self.assertIn(step, start)

    def test_what_left_the_readme_is_in_the_docs_and_linked_from_it(self):
        text = README_KO.read_text()
        self.assertEqual([p.name for p in DOCS], ["cost.md", "how-it-works.md", "runner.md"])
        for path in READMES:
            for page in DOCS:
                self.assertIn(f"(docs/{page.name})", path.read_text(), f"{page.name} is not linked from {path.name}")
            for target in re.findall(r"\]\(([^)#]+\.md)\)", path.read_text()):
                self.assertTrue((ROOT / target).is_file(), f"{path.name} -> {target}")
        for page in DOCS:   # links between the docs are relative to docs/
            for target in re.findall(r"\]\(([^)#]+\.md)\)", page.read_text()):
                self.assertTrue((page.parent / target).is_file(), f"{page.name} -> {target}")
        how, runner, cost = (ROOT / "docs" / n for n in ("how-it-works.md", "runner.md", "cost.md"))
        for heading in ("## 무엇을 정확하다고 보는가", "## 폴더를 다루는 방식", "## 구성", "## 권한",
                        "## 플러그인 자체를 고칠 때"):
            self.assertIn(heading, how.read_text())
            self.assertNotIn(heading, text)
        self.assertIn("| `HARNESS_MAX_SESSIONS` |", runner.read_text())
        self.assertIn("## API 키로 걸기", runner.read_text())
        self.assertIn("221.68달러", cost.read_text())
        self.assertNotIn("HARNESS_MAX_SESSIONS", text)
        self.assertNotIn("221.68", text)


class OneReadmeInFiveLanguages(unittest.TestCase):
    """GitHub shows one README.md to everyone, wherever they are, so the README
    is five files with links between them. Five files drift: a step added to
    one and not to the others is a reader left behind. They are held to one
    skeleton here, and what differs is the language."""

    COMMANDS = ("/plugin marketplace add YooSungHyun/research-code-harness",
                "/plugin install harness@research-code-harness", "claude --permission-mode auto",
                "/harness:harness-resume", "/harness:harness ", "git switch <", "git merge harness/<",
                "git branch -D harness/<", "git stash -u", "scripts/run.sh", "--resume", "/effort",
                "claude plugin uninstall harness@research-code-harness", "claude plugin marketplace add …",
                ".harness/REPORT.md", ".git/info/exclude", "CLAUDE.local.md", "docs/how-it-works.md",
                "docs/runner.md", "docs/cost.md", "`CLAUDE.md`", "tmux new -s harness", "11", "43", "12")

    @staticmethod
    def skeleton(text: str) -> dict:
        lines, fenced, shape = text.split("\n"), False, []
        blocks = quotes = rows = bullets = steps = 0
        for index, line in enumerate(lines):
            if line.strip().startswith("```"):
                blocks += not fenced
                fenced = not fenced
                shape.append("code" if fenced else "/code")
            elif fenced:
                continue
            elif line.startswith("#"):
                shape.append(line.split(" ")[0])
            elif line.startswith("|"):
                rows += 1
            elif line.startswith("- "):
                bullets += 1
            elif line.startswith(">") and not lines[index - 1].startswith(">"):
                quotes += 1
                shape.append("quote")
            elif re.match(r"\*\*\d\. ", line):
                steps += 1
                shape.append("step")
        return {"shape": shape, "code blocks": blocks, "quotes": quotes, "table rows": rows,
                "bullets": bullets, "steps": steps}

    def test_each_one_links_to_the_other_four_in_the_same_order(self):
        for name, own in LANGUAGES.items():
            links = [f"**{label}**" if other == name else f"[{label}]({other})"
                     for other, label in LANGUAGES.items()]
            lines = (ROOT / name).read_text().split("\n")
            self.assertEqual(lines[0], "# research-code-harness", name)
            self.assertEqual(lines[2], " | ".join(links), name)
        self.assertEqual(list(LANGUAGES)[0], "README.md", "English is the one GitHub shows")

    def test_they_have_one_skeleton(self):
        main = self.skeleton(README.read_text())
        self.assertEqual((main["steps"], main["code blocks"]), (3, 9))
        for path in READMES[1:]:
            other = self.skeleton(path.read_text())
            for part in main:
                self.assertEqual(other[part], main[part], f"{path.name}: {part} differ from README.md")

    def test_they_give_the_same_commands_paths_and_figures(self):
        english = README.read_text()
        for path in READMES[1:]:
            text = path.read_text()
            for token in self.COMMANDS:
                self.assertEqual(text.count(token), english.count(token), f"{path.name}: {token!r}")
            for figure in ("9.27", "27.46", "39.59"):   # a decimal comma where the language writes one
                self.assertEqual(text.count(figure) + text.count(figure.replace(".", ",")), 1,
                                 f"{path.name}: {figure}")
        self.assertEqual(english.count("/harness:harness "), 2)   # the request, with and without the name beside it

    def test_the_request_that_stops_the_prompts_carries_one_working_hook(self):
        """The reader sends that block to Claude as it is, and the hook in it goes
        into a settings file: a slip in the quoting would be a hook that approves
        nothing, and the run would stop at the next prompt all the same."""
        hooks = {}
        for path in READMES:
            blocks = [b for b in fenced_blocks(path, "") if '"hooks"' in b]
            self.assertEqual(len(blocks), 1, path.name)
            request, hook = blocks[0].split("\n\n")
            self.assertIn(".claude/settings.local.json", request, path.name)   # this folder only
            hooks[path.name] = hook
        self.assertEqual(len(set(hooks.values())), 1, "the hook differs between the languages")
        group, = json.loads("{" + hooks["README.md"] + "}")["hooks"]["PermissionRequest"]
        self.assertEqual(group["matcher"], "Bash")
        answer = subprocess.run(["sh", "-c", group["hooks"][0]["command"]], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(answer.stdout)["hookSpecificOutput"],
                         {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}})

    def test_links_inside_a_readme_lead_to_a_heading_of_it(self):
        for path in READMES:
            text = path.read_text()
            # as GitHub names them: lower case, punctuation dropped, a hyphen for each space
            anchors = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-")
                       for h in re.findall(r"^#+ (.+)$", text, re.M)}
            links = re.findall(r"\]\(#([^)]+)\)", text)
            self.assertTrue(links, path.name)
            for link in links:
                self.assertIn(link, anchors, path.name)

    def test_readers_of_the_other_languages_are_told_the_documents_are_korean(self):
        for name, marker in (("README.md", "(in Korean)"), ("README.zh.md", "（韩文）"),
                             ("README.ja.md", "（韓国語）"), ("README.fr.md", "(en coréen)")):
            self.assertEqual((ROOT / name).read_text().count(marker), 3, name)


class NobodyIsThereToAsk(unittest.TestCase):
    """A run is started on Friday and read on Monday: no guide may make it wait."""

    FORBIDDEN = [
        (r"AskUserQuestion", r"Do not call `AskUserQuestion`"),
        (r"/reload-plugins", None),
        (r"[Ss]et `status: waiting`", None),
        (r"\bask (the user|them)\b", r"Do not ask the user for\s+it|nobody is there to ask|Nobody is there to ask"),
        (r"(needs|need|wait for) (the user's|their) approval", None),
        (r"only the user can (decide|resolve)", None),
    ]

    def test_no_guide_tells_the_run_to_ask_or_wait(self):
        for path in GUIDES:
            text = path.read_text()
            for pattern, allowed in self.FORBIDDEN:
                for match in re.finditer(pattern, text):
                    line_start = text.rfind("\n", 0, match.start()) + 1
                    context = text[max(0, line_start - 120): match.end() + 120]
                    if allowed and re.search(allowed, context):
                        continue
                    self.fail(f"{path.relative_to(ROOT)} still says: ...{context.strip()[:160]}...")

    def test_the_skill_states_the_rule(self):
        text = (SKILLS / "harness" / "SKILL.md").read_text()
        self.assertIn("## Nobody is there to ask", text)
        self.assertIn("settle it by experiment", text)
        self.assertIn("carry both through", text)


class AuditRegressions(unittest.TestCase):
    """Each of these was a hole an independent read of the guides found."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_an_item_that_cannot_pass_has_a_way_to_end(self):
        plan, verify, build = (self.text("skills/harness/phases", f"{n}.md")
                               for n in ("plan", "verify", "build"))
        self.assertIn("- [-] <ID> <title>", plan)
        self.assertIn("  - closed: <YYYY-MM-DD>", plan)
        self.assertIn("never for a\ncheck that fails because the work is wrong", plan)
        self.assertIn("has failed five times", verify)       # a review cannot repeat forever
        self.assertIn("It asks for more than the request", verify)
        self.assertIn("`- [-]`", build)
        self.assertIn("closed without passing", self.text("skills/harness/phases/report.md"))

    def test_track_names_are_one_scheme_everywhere(self):
        for path in GUIDES + PAGES:
            text = path.read_text()
            self.assertNotIn("track/T", text, f"{path.name} still uses the old track branch names")
            self.assertNotRegex(text, r"worktree add -b harness/", path.name)
        for name in ("plan", "build", "verify", "report"):
            self.assertIn("<branch>-T", (PHASES / f"{name}.md").read_text().replace(
                "<project's branch>-T", "<branch>-T"), name)

    def test_tracks_get_their_own_verification_and_a_tree_to_review(self):
        self.assertIn("Each track's verification items", self.text("skills/harness/phases/plan.md"))
        self.assertIn("the tree to review", self.text("skills/harness/phases/verify.md"))
        self.assertIn("the tree to review", self.text("agents/reviewer.md"))
        worker = self.text("agents/track-worker.md")
        self.assertIn("Do not add, remove or reorder items", worker)
        self.assertIn("steps 2\nto 5", worker)

    def test_research_hypotheses_are_not_settled_by_a_throwaway_test(self):
        discover = self.text("skills/harness/phases/discover.md")
        self.assertIn("are not open choices", discover)
        self.assertIn(".harness/analysis/choice-<name>/", discover)
        self.assertNotIn("outside the project in a temporary directory", discover)
        self.assertIn(".harness/analysis/choice-<name>/", self.text("agents/scout.md"))
        plan = self.text("skills/harness/phases/plan.md")
        self.assertIn("The deliverable of a research project is a document", plan)
        self.assertIn("It does not run the experiment again", plan)

    def test_long_experiments_survive_the_session(self):
        build = self.text("skills/harness/phases/build.md")
        self.assertIn("skip units whose file already exists", build)
        self.assertIn("run_in_background", build)
        self.assertIn("continues from the results already", self.text("skills/harness-resume/SKILL.md"))

    def test_existing_code_is_not_taken_over_by_the_harness_habits(self):
        understand = self.text("skills/harness/phases/understand.md")
        self.assertIn("The environment of existing code", understand)
        self.assertIn("inventory", understand)
        build = self.text("skills/harness/phases/build.md")
        self.assertIn("never `git add -A`", build)
        self.assertIn("Existing code with no test on the paths you will touch",
                      self.text("skills/harness/phases/plan.md"))
        self.assertIn("how to take it", self.text("skills/harness/phases/report.md"))

    def test_the_child_session_cannot_start_a_project_of_its_own(self):
        tooling = self.text("skills/harness/phases/tooling.md")
        child = next(b for b in fenced_blocks(PHASES / "tooling.md", "bash") if "claude -p" in b)
        self.assertIn("Do not invoke the harness skill", child)
        for variable in ("CLAUDECODE", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_ENTRYPOINT",
                         "CLAUDE_CODE_CHILD_SESSION"):
            self.assertIn(f"-u {variable}", child)
        self.assertIn("CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0", child)
        self.assertIn("run_in_background", tooling)
        self.assertIn("remove it as soon as the child returns", tooling)
        self.assertIn("never invokes `harness` itself", self.text("skills/harness/RULES.md"))

    def test_checkers_do_not_push_a_small_request_outward(self):
        checker = self.text("agents/intent-checker.md")
        self.assertNotIn("Worth asking the user", checker)
        self.assertIn('"Not asked"', checker)
        self.assertIn("before you open anything in\nthe project folder", checker)
        self.assertIn('"Not asked"', self.text("agents/reviewer.md"))
        self.assertIn("set aside", self.text("skills/harness/phases/understand.md"))

    def test_the_report_names_the_browser_that_ran_the_demo(self):
        self.assertIn("name the browser that ran it", self.text("skills/harness/phases/report.md"))
        self.assertIn("which browser\n  ran the demo", self.text("agents/reviewer.md"))


class PilotRegressions(unittest.TestCase):
    """Each of these went wrong in a real run through the harness."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_the_lessons_stay_short_and_no_run_adds_to_them(self):
        # A finished project added two lessons of five and four lines to the
        # file every session reads; a later one, two lines of 115 characters.
        # Each had to be reworked by hand, so runs no longer write there.
        text = self.text("skills/harness/RULES.md")
        section = text[text.index("## Lessons"):]  # the last section of the rules
        self.assertIn("A run does not add to them", section)
        entries = re.split(r"(?m)^(?=- )", section)[1:]
        self.assertTrue(entries)
        for entry in entries:
            lines = entry.strip().split("\n")
            self.assertRegex(lines[0], r"^- \d{4}-\d{2}-\d{2}: \S")
            self.assertLessEqual(len(lines), 2, entry)
            self.assertTrue(all(len(line) <= 80 for line in lines), entry)
        report = self.text("skills/harness/phases/report.md")
        self.assertIn("- **For the harness** (only if there is something)", report)
        self.assertIn("You do not change the harness: its owner reads this and decides", report)
        self.assertNotIn('section "Lessons"', report)

    def test_git_in_the_users_checkout_is_named_as_writing(self):
        # `git status` there rewrote the user's .git/index; an agent did it too,
        # so the rule is in the file every agent reads, not only in a phase guide.
        rules = self.text("skills/harness/RULES.md")
        self.assertIn("Git there is not reading", rules)
        self.assertIn("`git --no-optional-locks -C <path>`", rules)
        understand = self.text("skills/harness/phases/understand.md")
        self.assertIn("git --no-optional-locks -C <their repository> status --porcelain", understand)
        for guide in GUIDES:
            for line in guide.read_text().splitlines():
                if "<their repository>" in line and "git" in line and "fetch" not in line:
                    self.assertTrue("--no-optional-locks" in line or "--no-index" in line,
                                    f"{guide.name}: {line}")

    def test_nothing_of_the_harness_goes_into_the_users_history(self):
        # Fourteen commits on a user's branch ended in "[S6]", an id of a plan
        # the user does not have: the guide had asked for it.
        build = self.text("skills/harness/phases/build.md")
        self.assertNotIn("with the item id in it", build)
        self.assertIn("no item id either", build)

    def test_what_a_run_starts_it_stops(self):
        # A checking agent left its server running after it returned.
        self.assertIn("you stop, by\nits process id, before you finish or return", self.text("skills/harness/RULES.md"))
        report = self.text("skills/harness/phases/report.md")
        self.assertIn("## 2. Confirm nothing is left installed or running", report)
        self.assertIn("never by name or port", report)

    def test_a_refused_report_file_is_not_a_lost_result(self):
        # "Subagents should return findings as text, not write report files."
        self.assertIn("return the full\nresult as your final message", self.text("skills/harness/RULES.md"))

    def test_an_outcome_is_stated_from_every_run_that_holds_it(self):
        # A research document called a pair "not distinguishable" from one run
        # while another committed run of the same pair said "faster".
        self.assertIn("A verdict belongs to the run that produced it",
                      self.text("skills/harness/phases/build.md"))

    def test_commands_that_the_permission_checks_refuse_are_named(self):
        # Five commands of two runs were refused: a relative read after a `cd`
        # into a variable or glob, and an `rm` of a path held in a variable.
        self.assertIn("Write paths out in commands", self.text("skills/harness/RULES.md"))


class AFeatureRunWithTwoTracks(unittest.TestCase):
    """What the first real run that ended in two finished alternatives showed."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_nothing_is_carried_from_one_project_to_the_next(self):
        # The harness kept a file of machine facts that every run read and
        # added to. It named a tool inside an earlier project; reading that
        # attached the earlier run's decisions to a run of a similar request.
        # Most of its entries were one run's findings and versions gone stale.
        # The owner had it removed: a project asks the machine, keeps what it
        # learns in its own folder, and more work on a subject goes there too.
        rules = self.text("skills/harness/RULES.md")
        self.assertIn("Nothing is carried from one project to the next", rules)
        self.assertIn("Another project's folder is not read\neither", rules)
        self.assertIn("More work on the same subject goes into the same\nproject", rules)
        self.assertIn("The one exception is a throwaway copy", rules)
        self.assertIn("A\n  run does not write to it", rules)
        understand = self.text("skills/harness/phases/understand.md")
        self.assertIn("Nothing about the machine is kept from one project to the next", understand)
        self.assertIn("- **More work on an earlier project**", understand)
        self.assertIn("**Nothing outside the project folder.**",
                      self.text("skills/harness/phases/report.md"))
        self.assertIn("nothing is written outside the project folder",
                      self.text("skills/harness/SKILL.md"))
        for path in GUIDES:
            text = path.read_text()
            where = str(path.relative_to(ROOT))
            self.assertNotIn(".machine", text, where)
            self.assertNotIn("facts about this machine", text, where)
            # the only CLAUDE.local.md left is a project's own context file
            for line in text.splitlines():
                if "CLAUDE.local.md" in line:
                    self.assertNotRegex(line, r"harness(?:'s| root)[^.]*CLAUDE\.local\.md", where)

    def test_the_rules_about_a_shared_machine_are_in_the_committed_rules(self):
        # They were in the machine facts; they hold on any machine.
        rules = self.text("skills/harness/RULES.md")
        self.assertIn("never by name or port, and a\nport is taken free from the system", rules)

    def test_what_was_put_in_a_temporary_directory_is_removed(self):
        # A result check left its scripts and screenshots in the shared temporary folder.
        self.assertIn("a throwaway copy in a temporary directory, removed before\nyou finish or return",
                      self.text("skills/harness/RULES.md"))
        self.assertIn("Remove the throwaway copies and scratch files you put in a temporary\ndirectory",
                      self.text("skills/harness/phases/report.md"))

    def test_tracks_that_differ_by_little_are_built_by_the_one_session(self):
        # The run built both alternatives itself (a hundred lines apart) and
        # had them reviewed apart; the guide asked for a worker per track.
        build = self.text("skills/harness/phases/build.md")
        self.assertIn("work the other tracks yourself too, one after the other", build)
        self.assertIn("The independent review of\n  each track stays", build)
        self.assertIn("Otherwise start one `track-worker` for each other track", build)

    def test_a_browser_scenario_can_follow_a_users_hands(self):
        # Checks that named the field at every step passed over a page that
        # moved the focus; two reviewers found it by typing on.
        skill = self.text("skills/harness-browser/SKILL.md")
        self.assertIn("**`type` and `press` without a selector** send the keys to whatever has\n  the focus", skill)
        self.assertIn("document.activeElement.id", skill)


class AKeyInTheEnvironment(unittest.TestCase):
    """A run can be billed to an API key, which the sessions then carry in
    their environment; an experiment that records "the environment" would
    commit it."""

    def test_no_session_may_read_the_key_file(self):
        settings = json.loads((ROOT / ".claude" / "settings.json").read_text())
        for rule in ("Read(./.env)", "Read(./.env.*)"):
            self.assertIn(rule, settings["permissions"]["deny"])
        ignored = (ROOT / ".gitignore").read_text().splitlines()
        self.assertIn(".env", ignored)

    def test_the_environment_is_never_written_down(self):
        self.assertIn("Never put a credential, or the process environment",
                      RULES.read_text())
        self.assertIn("never dump the process environment into a result",
                      (PHASES / "build.md").read_text())


class WhatARunCosts(unittest.TestCase):
    """Two small requests cost $95 and $222. Measured from their transcripts:
    three fifths was spent by agents, a fifth was thinking, 500 screenshots
    were opened, and "delta" reviews cost as much as the review before them.
    The prompt cache was already working (under $3 written twice), and a
    smaller compaction window would have saved about 5%, so neither is the
    fix: what is written, what enters a conversation and how often it is
    called are."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_everyone_is_told_that_tokens_are_paid_for(self):
        rules = self.text("skills/harness/RULES.md")
        self.assertIn("**10. Time is free; tokens are not.**", rules)
        for lever in ("Fewer, fuller calls", "Keep bulk out of the conversation", "Write once",
                      "A picture where the picture is the evidence", "Check in proportion"):
            self.assertIn(f"- **{lever}.**", rules)

    def test_the_project_has_a_table_of_contents_and_everyone_is_sent_to_it(self):
        skill = self.text("skills/harness/SKILL.md")
        self.assertIn("## INDEX.md says where everything is", skill)
        self.assertIn("`grep -i <word> .harness/INDEX.md`", skill)
        understand = self.text("skills/harness/phases/understand.md")
        self.assertIn("an `INDEX.md` that starts with", understand)
        self.assertIn("## Where things are", understand)   # in the context file every agent is given
        self.assertIn(".harness/INDEX.md", self.text("skills/harness/RULES.md"))
        for reader in ("agents/reviewer.md", "agents/intent-checker.md",
                       "skills/harness-resume/SKILL.md"):
            self.assertIn(".harness/INDEX.md", self.text(reader), reader)
        # the lines of the example are of the form the text describes: a place, then what it holds
        example = next(b for b in fenced_blocks(ROOT / "skills/harness/SKILL.md") if "choice-input.md" in b)
        for line in example.splitlines():
            self.assertRegex(line, r"^\S+( \S+)? - \S")

    def test_an_agent_is_given_edges_and_a_repeated_review_only_the_difference(self):
        skill = self.text("skills/harness/SKILL.md")
        self.assertIn("what an agent costs is set by its brief", skill)
        verify = self.text("skills/harness/phases/verify.md")
        self.assertIn("review of the difference, not the whole job again", verify)
        reviewer = self.text("agents/reviewer.md")
        self.assertIn("## When you are given earlier notes and a commit", reviewer)
        self.assertIn("Do not review again what the difference cannot have reached", reviewer)
        self.assertIn("not the\nwhole file", reviewer)   # the plan: its checklist and the items under review

    def test_checks_of_meaning_read_and_checks_of_working_run(self):
        checker = self.text("agents/intent-checker.md")
        self.assertIn("This job is done by reading", checker)
        self.assertIn("You\nare not repeating that review", checker)

    def test_a_prototype_is_measured_not_finished(self):
        self.assertIn("A prototype is a throwaway", self.text("skills/harness/phases/discover.md"))
        self.assertIn("throwaway for one measurement", self.text("agents/scout.md"))

    def test_screenshots_are_taken_where_the_eye_decides_and_all_of_those_are_looked_at(self):
        files = [*GUIDES, *sorted(AGENTS.glob("*.md")), SKILLS / "harness-browser" / "SKILL.md"]
        for path in files:
            flat = " ".join(path.read_text().split())
            self.assertNotIn("screenshot after each", flat, path.name)
            self.assertNotIn("after each meaningful", flat, path.name)
        browser = self.text("skills/harness-browser/SKILL.md")
        self.assertIn("judge by eye", browser)
        self.assertIn("Open each screenshot with the Read tool and look at it", browser)
        self.assertIn("Look at every screenshot you took", self.text("agents/reviewer.md"))

    def test_waiting_is_done_by_ending_the_turn_not_by_a_timer(self):
        # A session scheduled wakeups while it waited for reviews; the last one was
        # still pending when the project was done, and the session did not exit.
        skill = self.text("skills/harness/SKILL.md")
        self.assertIn("end your\nturn: you are called again the moment one of them finishes", skill)
        self.assertIn("`ScheduleWakeup`", skill)

    def test_effort_has_one_knob(self):
        # The runner sets it for the session; agents without a level of their
        # own inherit it, so no agent definition pins one.
        for path in sorted(AGENTS.glob("*.md")):
            self.assertNotIn("effort", frontmatter(path), path.name)
        self.assertIn("HARNESS_EFFORT", self.text("scripts/run.py"))
        self.assertIn("HARNESS_EFFORT", self.text("docs/runner.md"))


class ReadWithoutTheConversation(unittest.TestCase):
    """A user opened a run's records days later and met `evidence/C15/`,
    `evidence/C16/` and findings about "the C16 line", with nothing there to
    say what C15 or C16 was: the cases are defined in INTENT.md, and only the
    session that wrote them knew to look there."""

    def text(self, *parts: str) -> str:
        return (ROOT.joinpath(*parts)).read_text()

    def test_an_id_is_never_the_only_name_of_a_thing(self):
        self.assertIn("its meaning goes with\nit, `C3 (a to-do with no due date)`",
                      self.text("skills/harness/RULES.md"))
        verify = self.text("skills/harness/phases/verify.md")
        self.assertIn("| Case | Situation | Track | How it was verified | Evidence | Result |", verify)
        report = self.text("skills/harness/phases/report.md")
        self.assertIn("what it is and not its number alone", report)
        self.assertIn("- **Where the rest is**:", report)

    def test_no_guide_names_an_evidence_folder_by_its_id_alone(self):
        for guide in GUIDES:
            self.assertNotRegex(guide.read_text(), r"evidence/(<(ID|item-id)>|[CSV]\d+)/", guide)


class FormatsMatchTheHook(unittest.TestCase):
    """What the guides show an agent to write is what the hook can read."""

    @classmethod
    def setUpClass(cls):
        cls.hook = load_hook()

    def test_status_header_shown_in_the_skill_is_read_by_the_hook(self):
        blocks = [b for b in fenced_blocks(SKILLS / "harness" / "SKILL.md") if b.startswith("status:")]
        self.assertEqual(len(blocks), 1)
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), status=blocks[0] + "\n\n## Notes\n- note: not a field\n")
            fields = self.hook.read_status(project)
        self.assertEqual(fields["status"], "running")
        self.assertEqual(set(fields), {"status", "session", "phase", "next"})

    def test_checklist_template_in_the_plan_guide_is_read_item_by_item(self):
        template = next(b for b in fenced_blocks(PHASES / "plan.md", "markdown") if "## Checklist" in b)
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), plan=template)
            items = self.hook.checklist(project)
        ids = [ident for _mark, ident, _title in items]
        self.assertEqual(ids, ["S1", "S2", "V1", "V2", "V3", "V4"])
        self.assertEqual({mark for mark, _i, _t in items}, {" "})

    def test_checklist_example_in_the_docs_is_read_the_same_way(self):
        example = next(b for b in fenced_blocks(ROOT / "docs" / "how-it-works.md", "markdown")
                       if "## Checklist" in b)
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), plan=example)
            items = self.hook.checklist(project)
        self.assertEqual([(m, i) for m, i, _ in items], [("x", "S1"), (" ", "S2"), (" ", "V2")])

    def test_the_three_item_states_of_the_plan_guide_are_the_ones_the_hook_reads(self):
        plan = (PHASES / "plan.md").read_text()
        lines = re.findall(r"^  - `(- \[.\] <ID> <title>)`", plan, flags=re.MULTILINE)
        self.assertEqual(len(lines), 3, "plan.md should show open, passed and closed")
        with tempfile.TemporaryDirectory() as tmp:
            body = "\n".join(l.replace("<ID>", f"S{n}").replace("<title>", "t")
                             for n, l in enumerate(lines, 1))
            project = make_project(Path(tmp), plan="## Checklist\n" + body + "\n")
            self.assertEqual([m for m, _i, _t in self.hook.checklist(project)], [" ", "x", "-"])

    def test_done_and_reopened_lines_follow_the_documented_keys(self):
        build = (PHASES / "build.md").read_text()
        plan = (PHASES / "plan.md").read_text()
        for key in ("done", "reopened"):
            self.assertTrue(re.search(rf"  - {key}: <YYYY-MM-DD>", build),
                            f"build.md does not show the `{key}:` line")
            self.assertIn(f"`{key}`", plan)

    def test_tooling_guide_examples_are_not_counted_as_installed(self):
        with tempfile.TemporaryDirectory() as tmp:
            for source in (PHASES / "tooling.md", PHASES / "report.md", *PAGES):
                project = make_project(Path(tmp) / source.stem, tooling=source.read_text())
                self.assertEqual(self.hook.installed_tooling(project), [], source.name)

    def test_tooling_entry_written_as_documented_is_counted(self):
        line = next(l for b in fenced_blocks(PHASES / "tooling.md") for l in b.splitlines()
                    if l.startswith("- [installed]"))
        real = line.replace("<name>@<marketplace>", "context7@claude-plugins-official")
        with tempfile.TemporaryDirectory() as tmp:
            project = make_project(Path(tmp), tooling=f"# Tooling\n\n## Installed by the harness\n{real}\n")
            self.assertEqual(len(self.hook.installed_tooling(project)), 1)
            (project / ".harness" / "TOOLING.md").write_text(
                f"## Installed by the harness\n{real.replace('[installed]', '[removed]')}\n")
            self.assertEqual(self.hook.installed_tooling(project), [])


if __name__ == "__main__":
    unittest.main()
