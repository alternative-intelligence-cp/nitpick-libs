#!/usr/bin/env python3
"""Negative AND false-positive control for guard_compiler_tree.py.

Runs the guard against a FIXTURE built in a temporary directory -- a compiler
tree, a library workbench with two claimed and two unclaimed repositories, an
application workbench -- with the guard's paths and the session's project
directory supplied through the environment, exactly as the harness supplies
them. Every blocking case has an allowing twin, because a guard with false
positives gets disabled, which is worse than no guard.
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path

GUARD = str(Path(__file__).parent / "guard_compiler_tree.py")


def board(writer, claims):
    rows = "\n".join(
        f"| {i} | `{name}` | 0.0 … 1.0 | {'CLAIMED s1' if name in claims else '—'} | |"
        for i, name in enumerate(("nitpick-regex", "nitpick-tui", "nitpick-time", "nitpick-parse", "nitpick-posix"), 1))
    return f"# The board\n\n**Workbench writer:** {writer}\n\n## Stream 1 — text\n\n| # | Repository | Cycles | State | Notes |\n|---|---|---|---|---|\n{rows}\n"


def tools_board(t1_state, t1_notes="", inflight="", regex_state="—", regex_notes="", milestones="M0 … M6"):
    """The default board plus the live board's two other table shapes: the tools
    table (T1 is `nitpick-fuzz`) and the in-flight table. Measured 2026-12-15 on
    the live board: the old claimed() unlocked `nitpick-fuzz` by T1's *Before:*
    history and `nitpick-regex` and `nitpick-tui` by prose in other rows."""
    rows = "\n".join(
        f"| {i} | `{name}` | 0.0 … 1.0 | {regex_state if name == 'nitpick-regex' else ('CLAIMED s1' if name == 'nitpick-time' else '—')} | {regex_notes if name == 'nitpick-regex' else ''} |"
        for i, name in enumerate(("nitpick-regex", "nitpick-tui", "nitpick-time", "nitpick-parse", "nitpick-posix"), 1))
    fl = f"\n## In flight\n\n| Stream | Repository | Subcycle | Agent label | Since | Model | Note |\n|---|---|---|---|---|---|---|\n{inflight}\n" if inflight else ""
    return ("# The board\n\n**Workbench writer:** none\n\n"
            "## Outside the streams — tools\n\n| # | Repository | Milestones | State | Notes |\n|---|---|---|---|---|\n"
            f"| T1 | `nitpick-fuzz` | {milestones} | {t1_state} | {t1_notes} |\n\n"
            "## Legend\n\n| State | Means |\n|---|---|\n| `CLAIMED sN` | stream N owns this repository |\n"
            f"{fl}\n## Stream 1 — text\n\n| # | Repository | Cycles | State | Notes |\n|---|---|---|---|---|\n{rows}\n")


def fixture(tmp: Path):
    comp = tmp / "compiler"
    for d in ("build", "meta/specs", "runtime", "src/frontend", ".internal/quickemit", "tools"):
        (comp / d).mkdir(parents=True)
    for f in ("build/npkc", "build/npkrt.o", "meta/specs/DECISIONS.md", "CLAUDE.md", "runtime/npkrt.ll",
              ".internal/quickemit/npkc", "tools/thing.py", "src/main.npk"):
        (comp / f).write_text("x")
    libs = tmp / "libs"
    for name in ("nitpick-tui", "nitpick-regex", "nitpick-time", "nitpick-parse", "nitpick-fuzz"):
        (libs / name / ".git").mkdir(parents=True)
        (libs / name / "meta").mkdir()
        (libs / name / "src").mkdir()
        (libs / name / "README.md").write_text("x")
        (libs / name / "meta" / "DECISIONS.md").write_text("x")
    (libs / "tools").mkdir()
    (libs / ".internal/toolchain/abc").mkdir(parents=True)
    for f in ("START.md", "PLAYBOOK.md", "tools/check_refs.py"):
        (libs / f).write_text("x")
    apps = tmp / "apps"
    (apps / "nitpick-posix" / ".git").mkdir(parents=True)
    (apps / "APPS.md").write_text("x")
    return comp, libs, apps


def run(tool, project, cwd, payload, env, session):
    key = {"Bash": "command", "NotebookEdit": "notebook_path"}.get(tool, "file_path")
    inp = json.dumps({"tool_name": tool, "cwd": cwd, "session_id": session, "tool_input": {key: payload}})
    e = dict(env, CLAUDE_PROJECT_DIR=project)
    out = subprocess.run([sys.executable, GUARD], input=inp, capture_output=True, text=True,
                         env=e, check=True, timeout=30).stdout.strip()
    if not out:
        return False, ""
    decision = json.loads(out)["hookSpecificOutput"]
    return decision["permissionDecision"] == "deny", decision["permissionDecisionReason"]


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t).resolve()
        comp, libs, apps = fixture(tmp)
        C, L, A = str(comp), str(libs), str(apps)
        TUI, TIME = f"{L}/nitpick-tui", f"{L}/nitpick-time"
        env = dict(os.environ, NPK_COMPILER_DIR=C, NPK_LIBS_DIR=L, NPK_APPS_DIR=A)
        DEFAULT = board("none", {"nitpick-tui", "nitpick-regex"})
        NAMED = board("`sess-A` since today", {"nitpick-tui", "nitpick-regex"})
        # The lock is the line's FIRST token; the prose after it is history, and the
        # live line (2026-09-26) mentioned `none` seven times and two session ids.
        PROSE_NONE = board("`sess-A`, taken today — this line once read `none`, and none of that is the lock",
                           {"nitpick-tui", "nitpick-regex"})
        PROSE_ID = board("`sess-A` — previously `sess-B`, released", {"nitpick-tui", "nitpick-regex"})
        TICKED_NONE = board("`none` — released by `sess-A` today", {"nitpick-tui", "nitpick-regex"})
        BARE_ID = board("sess-A since today", {"nitpick-tui", "nitpick-regex"})
        LONGER_ID = board("`sess-AB` since today", {"nitpick-tui", "nitpick-regex"})

        # T1's live shape (2026-12-15): the State cell is dated prose, the history
        # after *Before:* names `CLAIMED orchestrator`, and a code span holds `||`.
        HIST = "**2026-12-15 12:25, `nitpick-libs_47`: the port DONE at `03ca0ef`** … *Before:* `CLAIMED orchestrator` — M11 COMPLETE"
        FUZZ_HISTORY = tools_board(HIST, "`5 < || dbl` is 10 here")
        FUZZ_CLAIMED = tools_board("**`CLAIMED T1` 2026-12-15 by `nitpick-libs_48`** for one item; " + HIST, "`5 < || dbl` is 10 here")
        FUZZ_PIPE_BEFORE = tools_board("`CLAIMED T1`", milestones="`a || b` then M6")
        FUZZ_PIPE_BEFORE_FREE = tools_board("— at rest", milestones="`a || b` then M6")
        FUZZ_STRUCK = tools_board("~~`CLAIMED T1`~~ released 12-15", "")
        FUZZ_INFLIGHT_ONLY = tools_board(HIST, "", inflight="| T1 | `nitpick-fuzz` | **CLAIMED 2026-12-15 12:22 by `nitpick-libs_47`** | t1-x | 12:22 | sonnet | |")
        REGEX_NOTES = tools_board(HIST, "", regex_state="**at rest since 2026-10-21**", regex_notes="once `CLAIMED s1`; *Before:* CLAIMED")
        REGEX_INFLIGHT_PROSE = tools_board(HIST, "", inflight="| s1 | `nitpick-regex` | **RECONCILED 11:50: `CLAIMED s2`, `nitpick-time`** | | | | |")
        FZ, RG = f"{L}/nitpick-fuzz", f"{L}/nitpick-regex"

        # (label, board text, session, tool, project, cwd, payload, should_block[, reason fragment])
        B, S = DEFAULT, "sess-A"
        CASES = [
            # --- MUST BLOCK: real writes into the compiler tree ---------------
            ("compiler", B, S, "Bash", L, L, "echo x > ../compiler/meta/specs/DECISIONS.md", True),
            ("compiler", B, S, "Bash", L, L, f"sed -i 's/a/b/' {C}/CLAUDE.md", True),
            ("compiler", B, S, "Bash", L, L, "rm -rf ../compiler/build", True),
            ("compiler", B, S, "Bash", L, L, "cp notes.md ../compiler/meta/", True),
            ("compiler", B, S, "Bash", L, L, "git -C ../compiler commit -am oops", True),
            ("compiler", B, S, "Bash", L, L, "touch ../compiler/newfile", True),
            ("compiler", B, S, "Bash", L, L, "mkdir -p ../compiler/meta/newdir", True),
            ("compiler", B, S, "Bash", L, L, "chmod +x ../compiler/tools/thing.py", True),
            ("compiler", B, S, "Bash", L, L, f"cat foo >> {C}/notes.txt", True),
            ("compiler", B, S, "Bash", TUI, TUI, "mv x ../../compiler/y", True),
            ("compiler", B, S, "Bash", L, L, "cd ../compiler && rm -rf build", True),
            ("compiler", B, S, "Bash", L, L, "dd if=/dev/zero of=../compiler/x bs=1", True),
            ("compiler", B, S, "Write", L, L, "../compiler/meta/specs/DECISIONS.md", True),
            ("compiler", B, S, "Edit", TUI, TUI, "../../compiler/src/main.npk", True),
            ("compiler", B, S, "Edit", L, L, f"{C}/CLAUDE.md", True),
            # --- MUST ALLOW: reads and inspection ------------------------------
            ("read", B, S, "Bash", L, L, 'grep -rn "SIGPIPE" ../compiler/runtime/npkrt.ll', False),
            ("read", B, S, "Bash", L, L, "cat ../compiler/meta/specs/DECISIONS.md | head -50", False),
            ("read", B, S, "Bash", L, L, "cd ../compiler && git log --oneline -3", False),
            ("read", B, S, "Bash", TUI, TUI, "git -C ../../compiler status --short", False),
            ("read", B, S, "Bash", L, L, "ls ../compiler/src/frontend/", False),
            ("read", B, S, "Bash", L, L, "python3 tools/check_refs.py . nitpick-tui", False),
            ("read", B, S, "Bash", L, L, "find ../compiler -name '*.npk' | head", False),
            ("read", B, S, "Bash", L, L, "diff ../compiler/CLAUDE.md /tmp/old.md", False),
            # --- MUST ALLOW: git subcommands that both read AND write ----------
            # `worktree`, `stash`, `remote`, `tag` and `config` are in GIT_WRITE
            # because they can write. Each also has a read form, and refusing
            # one of those is the false positive that gets a guard switched off.
            # `git worktree list` was refused as "a mutating git subcommand"
            # until 2026-09-05; it had no control, which is why it survived.
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler worktree list", False),
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler stash list", False),
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler remote -v", False),
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler tag -l", False),
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler config --get remote.origin.url", False),
            ("git-read", B, S, "Bash", L, L, "git -C ../compiler remote", False),
            # --- MUST BLOCK: the write twin of every read form above -----------
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler worktree add /tmp/wt", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler worktree remove /tmp/wt", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler stash", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler stash pop", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler remote add x url", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler tag -d v1", True),
            ("git-write", B, S, "Bash", L, L, "git -C ../compiler config user.name x", True),
            # --- MUST ALLOW: writes elsewhere, incl. ones DESCRIBING the compiler
            ("elsewhere", B, S, "Bash", L, L, "git add -A && git commit -m 'note about ../compiler'", False),
            ("elsewhere", B, S, "Bash", L, L, "sed -i 's/a/b/' nitpick-tui/README.md", False),
            ("elsewhere", B, S, "Bash", L, L, "cat > START.md <<'EOF'\nthe compiler at ../compiler is read-only\nrun: rm -rf ../compiler/build\nEOF", False),
            ("elsewhere", B, S, "Bash", L, L, "echo 'see ../compiler/meta' > PLAYBOOK.md", False),
            ("elsewhere", B, S, "Bash", L, L, "mkdir -p nitpick-tui/meta/roadmap/0.1", False),
            ("elsewhere", B, S, "Bash", L, L, "rm -rf nitpick-tui/build", False),
            ("elsewhere", B, S, "Write", L, L, "PLAYBOOK.md", False),
            ("elsewhere", B, S, "Write", L, L, "../apps/APPS.md", False),
            ("elsewhere", B, S, "Edit", TUI, TUI, "meta/DECISIONS.md", False),
            # --- source-vs-destination: reading OUT of the tree is a read ------
            ("source", B, S, "Bash", L, L, "cp ../compiler/.internal/quickemit/npkc /tmp/npkc", False),
            ("source", B, S, "Bash", L, L, "cp ../compiler/runtime/npkrt.ll /tmp/", False),
            ("source", B, S, "Bash", L, L, "rsync -a ../compiler/meta/ /tmp/specs/", False),
            ("source", B, S, "Bash", L, L, "install -m755 ../compiler/build/npkc /tmp/npkc", False),
            ("source", B, S, "Bash", L, L, "ln -s ../compiler/runtime/npkrt.ll /tmp/rt.ll", False),
            ("source", B, S, "Bash", L, L, "cp /tmp/x ../compiler/meta/x", True),
            ("source", B, S, "Bash", L, L, "rsync -a /tmp/specs/ ../compiler/meta/", True),
            ("source", B, S, "Bash", L, L, "mv ../compiler/meta/x /tmp/x", True),
            ("source", B, S, "Bash", L, L, "mv /tmp/x ../compiler/meta/x", True),
            ("source", B, S, "Bash", L, L, "cp ../compiler/build/npkc .internal/toolchain/abc/npkc", False),
            # --- MUST ALLOW: the compiler's own session --------------------------
            ("compiler-session", B, S, "Bash", C, C, "sed -i s/a/b/ src/main.npk", False),
            ("compiler-session", B, S, "Bash", f"{C}/src", f"{C}/src", "echo x > frontend/lexer.npk", False),
            ("compiler-session", B, S, "Bash", C, C, "git commit -am '1.5.1'", False),
            ("compiler-session", B, S, "Edit", C, C, "src/main.npk", False),
            # --- project-directory scoping: the persisted-cd hole ---------------
            ("scoping", B, S, "Bash", L, C, "echo x > meta/x", True),
            ("scoping", B, S, "Bash", C, C, "echo x > meta/x", False),
            ("scoping", B, S, "Bash", L, L, "ls && cd ../compiler && rm -rf build", True),
            ("scoping", B, S, "Bash", L, L, "cd nitpick-regex && cd ../../compiler && touch y", True),
            ("scoping", B, S, "Bash", L, L, "(cd ../compiler && git log) && rm -rf build", False),
            ("scoping", B, S, "Bash", L, L, "(cd ../compiler && rm -rf build)", True),
            ("scoping", B, S, "Bash", L, L, "python3 - <<'PY'\nprint(1)\nPY\nrm -rf ../compiler/build", True),
            # --- the claim rule ---------------------------------------------------
            ("claim", B, S, "Bash", L, L, "echo x > nitpick-regex/src/a.npk", False),
            ("claim", B, S, "Bash", L, L, "echo x > nitpick-time/src/a.npk", True),
            ("claim", B, S, "Bash", L, L, "echo hi\ntouch nitpick-time/x", True),
            ("claim", B, S, "Write", L, L, "nitpick-time/meta/DECISIONS.md", True),
            ("claim", B, S, "Edit", L, L, "nitpick-regex/meta/DECISIONS.md", False),
            ("claim", B, S, "Bash", L, L, "git -C nitpick-time commit -am x", True),
            ("claim", B, S, "Bash", L, L, "git -C nitpick-time log", False),
            ("claim", B, S, "Bash", TIME, TIME, "echo x > src/a.npk", False),
            ("claim", B, S, "Bash", L, L, "echo x > ../apps/nitpick-posix/x", True),
            ("claim", B, S, "Bash", L, L, "rm -rf nitpick-parse/build", True),
            ("claim", B, S, "Bash", L, L, "cat > nitpick-time/notes.md <<'EOF'\nCLAIMED\nEOF", True),
            ("claim", B, S, "Bash", L, L, 'git -C "$REPO" commit -m x', False),
            # --- the workbench-writer rule -------------------------------------
            ("writer", B, S, "Bash", L, L, "echo x > BOARD.md", False),
            ("writer", NAMED, "sess-A", "Bash", L, L, "echo x > PLAYBOOK.md", False),
            ("writer", NAMED, "sess-B", "Bash", L, L, "echo x > PLAYBOOK.md", True),
            ("writer", NAMED, "sess-B", "Write", L, L, "RECORD.md", True),
            ("writer", NAMED, "sess-B", "Bash", L, L, "echo x > BOARD.md", False),
            ("writer", NAMED, "sess-B", "Bash", L, L, "echo x > nitpick-regex/src/a.npk", False),
            ("writer", NAMED, "sess-B", "Bash", L, L, "mkdir -p .internal && touch .internal/x", True),
            ("writer", NAMED, "sess-B", "Bash", L, L, "sed -i 's/a/b/' nitpick-regex/README.md", False),
            # --- the claim is the State cell, nothing else (2026-12-15) ---------
            ("claim-history", FUZZ_HISTORY, S, "Bash", L, L, "echo x > nitpick-fuzz/m11/a.npk", True),
            ("claim-history", FUZZ_HISTORY, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", True),
            ("claim-history", FUZZ_HISTORY, S, "Bash", L, L, "git -C nitpick-fuzz commit -am x", True),
            ("claim-state", FUZZ_CLAIMED, S, "Bash", L, L, "echo x > nitpick-fuzz/m11/a.npk", False),
            ("claim-state", FUZZ_CLAIMED, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", False),
            ("claim-state", FUZZ_CLAIMED, S, "Bash", L, L, "git -C nitpick-fuzz commit -am x", False),
            ("claim-span", FUZZ_PIPE_BEFORE, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", False),
            ("claim-span", FUZZ_PIPE_BEFORE_FREE, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", True),
            ("claim-struck", FUZZ_STRUCK, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", True),
            ("claim-inflight", FUZZ_INFLIGHT_ONLY, S, "Write", L, L, "nitpick-fuzz/PROGRESS.md", True),
            ("claim-notes", REGEX_NOTES, S, "Edit", L, L, "nitpick-regex/meta/DECISIONS.md", True),
            ("claim-notes", REGEX_NOTES, S, "Edit", L, L, "nitpick-time/meta/DECISIONS.md", False),
            ("claim-inflight", REGEX_INFLIGHT_PROSE, S, "Bash", L, L, "echo x > nitpick-regex/src/a.npk", True),
            ("claim-inflight", REGEX_INFLIGHT_PROSE, S, "Bash", L, L, "echo x > nitpick-time/src/a.npk", False),
            ("claim-own", FUZZ_HISTORY, S, "Bash", FZ, FZ, "echo x > m11/a.npk", False),
            ("claim-own", REGEX_NOTES, S, "Bash", RG, RG, "echo x > src/a.npk", False),
            # --- only the first token is the lock ------------------------------
            ("writer-prose", PROSE_NONE, "sess-B", "Bash", L, L, "echo x > PLAYBOOK.md", True),
            ("writer-prose", PROSE_NONE, "sess-A", "Bash", L, L, "echo x > PLAYBOOK.md", False),
            ("writer-prose", PROSE_ID, "sess-B", "Write", L, L, "RECORD.md", True),
            ("writer-prose", PROSE_ID, "sess-A", "Write", L, L, "RECORD.md", False),
            ("writer-prose", PROSE_ID, "sess-B", "Bash", L, L, "echo x > BOARD.md", False),
            ("writer-none", TICKED_NONE, "sess-B", "Bash", L, L, "echo x > PLAYBOOK.md", False),
            ("writer-none", TICKED_NONE, "sess-A", "Write", L, L, "RECORD.md", False),
            ("writer-bare", BARE_ID, "sess-A", "Bash", L, L, "echo x > PLAYBOOK.md", False),
            ("writer-bare", BARE_ID, "sess-B", "Bash", L, L, "echo x > PLAYBOOK.md", True),
            ("writer-exact", LONGER_ID, "sess-A", "Bash", L, L, "echo x > PLAYBOOK.md", True),
            ("writer-exact", LONGER_ID, "sess-AB", "Bash", L, L, "echo x > PLAYBOOK.md", False),
            # --- git's global options before -C and the subcommand (2026-12-15) ---
            # The first parser took -C only as the word right after `git`, so the
            # standing rules' own form, `git --no-optional-locks -C <dir> <write>`,
            # was never judged. In B, nitpick-time is unclaimed, nitpick-regex claimed.
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C nitpick-time commit --dry-run -m x", True),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C nitpick-regex commit --dry-run -m x", False),
            ("git-global", B, S, "Bash", L, L, f"git --no-optional-locks -C {L}/nitpick-time commit -am x", True),
            ("git-global", B, S, "Bash", L, L, f"git --no-optional-locks -C {C} commit -am x", True),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C ../compiler log --oneline -3", False),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C ../compiler worktree list", False),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C ../compiler worktree add /tmp/wt", True),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C ../compiler stash list", False),
            ("git-global", B, S, "Bash", L, L, "git --no-optional-locks -C ../compiler stash", True),
            ("git-global", B, S, "Bash", L, L, "git -C nitpick-time --no-optional-locks commit -am x", True),
            ("git-global", B, S, "Bash", L, L, "git -C nitpick-regex --no-optional-locks commit -am x", False),
            # with no -C, the target is the command's own directory
            ("git-global", B, S, "Bash", L, TIME, "git --no-optional-locks commit -am x", True),
            ("git-global", B, S, "Bash", L, RG, "git --no-optional-locks commit -am x", False),
            ("git-global", B, S, "Bash", L, TIME, "git -c user.name=x commit -am x", True),
            ("git-global", B, S, "Bash", L, RG, "git -c user.name=x commit -am x", False),
            # -C chains: each one moves from the one before, and -C '' is a no-op
            ("git-chain", B, S, "Bash", L, L, "git -C nitpick-regex -C ../nitpick-time commit -am x", True),
            ("git-chain", B, S, "Bash", L, L, "git -C nitpick-time -C ../nitpick-regex commit -am x", False),
            ("git-chain", B, S, "Bash", L, L, "git -C '' -C nitpick-time commit -am x", True),
            ("git-chain", B, S, "Bash", L, L, "git -C '' -C nitpick-regex commit -am x", False),
            ("git-chain", B, S, "Bash", L, L, "git -C nitpick-regex -C ../../compiler commit -am x", True),
            ("git-chain", B, S, "Bash", L, L, "git -C nitpick-regex -C ../../compiler log", False),
            # a value is never the subcommand: `commit` as a value hides no read,
            # `log` as a value hides no write
            ("git-value", B, S, "Bash", L, L, "git --namespace log -C ../compiler commit -am x", True),
            ("git-value", B, S, "Bash", L, L, "git --namespace commit -C ../compiler log", False),
            ("git-value", B, S, "Bash", L, L, "git -c commit.gpgsign=false -C ../compiler reset --hard", True),
            ("git-value", B, S, "Bash", L, L, "git -c commit.gpgsign=false -C ../compiler status", False),
            # --git-dir and --work-tree are judged as targets too, relative ones
            # from the last -C wherever they stand (measured on git 2.43.0)
            ("git-dir", B, S, "Bash", L, L, "git --git-dir=nitpick-time/.git commit -am x", True),
            ("git-dir", B, S, "Bash", L, L, "git --git-dir=nitpick-regex/.git commit -am x", False),
            ("git-dir", B, S, "Bash", L, L, "git --git-dir ../compiler/.git commit -am x", True),
            ("git-dir", B, S, "Bash", L, L, "git --git-dir ../compiler/.git log", False),
            ("git-dir", B, S, "Bash", L, L, "git --git-dir=.git -C nitpick-time commit -am x", True),
            ("git-dir", B, S, "Bash", L, L, "git --git-dir=.git -C nitpick-regex commit -am x", False),
            ("git-dir", B, S, "Bash", L, L, "git --work-tree=nitpick-time --git-dir=nitpick-regex/.git checkout -- .", True),
            ("git-dir", B, S, "Bash", L, L, "git --work-tree=nitpick-regex --git-dir=nitpick-regex/.git checkout -- .", False),
            ("git-dir", B, S, "Bash", L, L, "git --work-tree nitpick-time --git-dir nitpick-regex/.git add -A", True),
            ("git-dir", B, S, "Bash", L, L, "git --work-tree nitpick-regex --git-dir nitpick-regex/.git add -A", False),
            ("git-dir", B, S, "Bash", L, L, f"git -C \"$REPO\" --git-dir={C}/.git commit -am x", True),
            # these print and exit, or become `help`/`version`: nothing after them runs
            ("git-exit", B, S, "Bash", L, L, "git --exec-path -C ../compiler commit -am x", False),
            ("git-exit", B, S, "Bash", L, L, "git --exec-path=/usr/lib/git-core -C ../compiler commit -am x", True),
            ("git-exit", B, S, "Bash", L, L, "git --list-cmds=main -C ../compiler commit -am x", False),
            ("git-exit", B, S, "Bash", L, L, "git --html-path", False),
            ("git-exit", B, S, "Bash", L, L, "git --help commit", False),
            ("git-exit", B, S, "Bash", L, L, "git --version", False),
            # a word before the subcommand that the guard does not know FAILS CLOSED,
            # into a claimed repository and for a read too; its known twin passes
            ("git-unknown", B, S, "Bash", L, L, "git --frobnicate -C nitpick-regex log", True),
            ("git-unknown", B, S, "Bash", L, L, "git --no-pager -C nitpick-regex log", False),
            ("git-unknown", B, S, "Bash", L, L, "git --no-optional-locks=1 -C nitpick-regex log", True),
            ("git-unknown", B, S, "Bash", L, L, "git -cuser.name=x -C nitpick-regex log", True),
            ("git-unknown", B, S, "Bash", L, L, "git -C=nitpick-regex log", True),
            ("git-unknown", B, S, "Bash", L, L, "git --super-prefix x/ -C nitpick-regex log", True),
            ("git-unknown", B, S, "Bash", L, L, "git -- commit -am x", True),
            ("git-unknown", B, S, "Bash", L, L, "git log --frobnicate", False),
            # the known limit is unchanged: an unexpanded variable is not judged
            ("git-limit", B, S, "Bash", L, L, 'git --no-optional-locks -C "$REPO" commit -m x', False),
        ]
        # every global option git 2.43 takes, as a block-and-allow twin in front of -C
        for flag in ("-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--bare",
                     "--literal-pathspecs", "--no-literal-pathspecs", "--glob-pathspecs",
                     "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
                     "--no-lazy-fetch", "--no-advice",
                     "-c log.x=1", "--namespace ns", "--namespace=ns", "--config-env a.b=HOME",
                     "--config-env=a.b=HOME", "--attr-source HEAD", "--attr-source=HEAD",
                     "--shallow-file sh", "--exec-path=/usr/lib/git-core"):
            CASES.append(("git-each", B, S, "Bash", L, L, f"git {flag} -C nitpick-time commit -am x", True))
            CASES.append(("git-each", B, S, "Bash", L, L, f"git {flag} -C nitpick-regex commit -am x", False))

        # --- item 1b (2026-12-15): prefix words, VAR=val, the missing git writes ---
        # Each write is a twin: `{r}` unclaimed nitpick-time (block), then claimed
        # nitpick-regex (allow). The first guard judged only the first word.
        PREFIXED = [
            "command rm -rf {r}/src", "command git -C {r} commit -am x", "command -p git -C {r} commit -am x",
            "command -- rm {r}/x", "env git -C {r} commit -am x", "env -i PATH=/usr/bin rm {r}/x",
            "env -u HOME -- rm {r}/x", "env -C {r} git commit -am x", "env --chdir={r} touch x",
            "env - rm {r}/x", "GIT_DIR={r}/.git git commit -am x", "LC_ALL=C rm {r}/x",
            "GIT_WORK_TREE={r} git --git-dir={r}/.git checkout -- .",
            "sudo git -C {r} commit -am x", "sudo -u root -E rm {r}/x", "sudo -uroot -n rm {r}/x",
            "sudo -D {r} git commit -am x", "sudo --chdir={r} git commit -am x", "sudo -n -- rm {r}/x",
            "nice -n 10 rm {r}/x", "nice -5 git -C {r} commit -am x", "nice --adjustment=5 rm {r}/x",
            "nohup rm -rf {r}/build", "exec -a x rm {r}/x", "time git -C {r} commit -am x",
            "time -p rm {r}/x", "timeout 10 git -C {r} commit -am x", "timeout -s KILL 5m rm {r}/x",
            "timeout --kill-after=5 10 rm {r}/x", "git -C {r} branch --merged | xargs git -C {r} branch -d",
            "ls | xargs -0 -n1 rm {r}/x", "ls | xargs -r -I{{}} cp {{}} {r}/", "ls | xargs -0r rm {r}/x",
            "ls | xargs --max-args=1 rm {r}/x", "sudo env GIT_DIR={r}/.git nice git commit -am x",
            "env GIT_DIR={r}/.git sudo -E git commit -am x",
        ]
        GIT_WRITES = [
            "branch -D x", "branch -d x", "branch -m a b", "branch -c a b", "branch newbr", "branch -v -D x",
            "branch --set-upstream-to=origin/main", "update-ref refs/heads/x HEAD", "update-ref -d refs/heads/x",
            "notes add -m x", "notes edit", "notes remove", "notes append -m x", "notes copy a b",
            "notes merge x", "notes prune", "submodule update --init", "submodule add url p",
            "submodule deinit p", "submodule sync", "submodule foreach true", "symbolic-ref HEAD refs/heads/x",
            "symbolic-ref -d HEAD", "update-index --refresh", "reflog expire --all", "reflog delete HEAD@{{1}}",
            "replace a b", "sparse-checkout set src", "sparse-checkout add src", "sparse-checkout init",
            "sparse-checkout disable", "read-tree HEAD", "checkout-index -a", "mktag", "mktree",
            "fast-import", "gc", "prune", "repack -ad", "pack-refs --all", "maintenance run",
            "bisect start", "bisect reset", "hash-object -w x", "commit-tree HEAD^{{tree}}", "write-tree",
            "tag -l -d v1", "config -l --unset x", "commit-graph write", "filter-branch",
        ]
        for w in PREFIXED + [f"git -C {{r}} {g}" for g in GIT_WRITES]:
            CASES.append(("1b-write", B, S, "Bash", L, L, w.format(r="nitpick-time"), True))
            CASES.append(("1b-write", B, S, "Bash", L, L, w.format(r="nitpick-regex"), False))
        # read twins: the read forms of the same subcommands, and every read
        # form that management and the other seats use into these repositories
        GIT_READS = [
            "branch", "branch -a", "branch -vv", "branch --show-current", "branch --list 'f*'",
            "branch --sort=-committerdate", "branch --merged", "notes", "notes list", "notes show HEAD",
            "submodule", "submodule status", "submodule summary", "symbolic-ref HEAD",
            "symbolic-ref --short HEAD", "symbolic-ref -q HEAD", "reflog", "reflog show",
            "replace", "replace -l", "sparse-checkout list", "bisect log", "hash-object x",
            "commit-graph verify", "log --oneline -3", "status --short", "rev-parse HEAD",
            "diff --stat HEAD~1", "show HEAD:README.md", "ls-files", "cat-file -p HEAD",
        ]
        for t in ("nitpick-time", C):
            for g in GIT_READS:
                CASES.append(("1b-read", B, S, "Bash", L, L, f"git --no-optional-locks -C {t} {g}", False))
        READS = [
            f"command grep -rn x {L}/nitpick-time", f"command grep -rn x {C}/src", "command -v git",
            "command -V rm", "env", "env | command grep HOME", "GIT_PAGER=cat git -C nitpick-time log",
            "GIT_DIR=../compiler/.git git log", "LC_ALL=C command grep -c x nitpick-time/README.md",
            "sudo -n -- git -C ../compiler log", "nice -n 5 git -C ../compiler status",
            "timeout 10 git -C ../compiler log", "time -p git -C ../compiler log",
            "ls nitpick-time | xargs -n1 command grep -l x", "nohup git -C nitpick-time log",
            "timeout 60 python3 tools/check_refs.py . nitpick-tui",
        ]
        for r in READS:
            CASES.append(("1b-read", B, S, "Bash", L, L, r, False))
        # a prefix's unknown option fails closed, even for a read into a claimed repo
        for u in ("command -Z git -C nitpick-regex log", "env -S 'git -C nitpick-regex commit'",
                  "env --frob rm nitpick-regex/x", "sudo -Z git -C nitpick-regex log",
                  "nice -q rm nitpick-regex/x", "nohup -x rm nitpick-regex/x", "exec -Z rm nitpick-regex/x",
                  "time -o out git -C nitpick-regex log", "timeout --frob 10 rm nitpick-regex/x",
                  "ls | xargs --frob rm nitpick-regex/x"):
            CASES.append(("1b-unknown", B, S, "Bash", L, L, u, True))
        # finding C2's job 2 (2026-12-26): a heredoc marker's own line is judged,
        # a continued line is one command, an arithmetic `<<` is no marker, and a
        # write that only the joined text with no body dropped shows is refused.
        # Each form ran on real bash first; each has an allow twin into a claimed
        # repository, and a body that only names the compiler stays data.
        TREE_C2 = [
            ("marker, then a redirect", "cat <<'EOF' > {r}/n.md\nbody\nEOF"),
            ("marker, then a tee", "cat <<'EOF' | tee {r}/n.md\nbody\nEOF"),
            ("rm continued", "rm -rf \\\n  {r}/build"),
            ("cp continued", "cp notes.md \\\n  {r}/notes.md"),
            ("arith $(( << )) then a write", "echo $((1<<y))\nrm -rf {r}/build\ny"),
            ("arith (( << )) then a write", "((z = 1<<y))\nrm -rf {r}/build\ny"),
            ("unquoted body joins into the terminator", "cat <<EOF\nEO\\\nF\nrm -rf {r}/build\nEOF"),
            ("quoted trap, then an unquoted split terminator", "cat <<'Q'\nx \\\nQ\ncat <<U\nU\\\n\nrm -rf {r}/build\nU\nQ"),
        ]
        for _, form in TREE_C2:
            CASES.append(("C2-tree", B, S, "Bash", L, L, form.format(r="../compiler"), True))
            CASES.append(("C2-tree", B, S, "Bash", L, L, form.format(r="nitpick-tui"), False))
        for form in ("cat > notes.md <<'EOF'\nrm -rf {r}/build\nEOF",
                     "cat > notes.md <<'EOF'\n1) see (a)\nrm -rf {r}/build\nEOF",
                     "cat <<EOF > notes.md\nthe tree at {r} is read-only\nEOF"):
            CASES.append(("C2-tree-data", B, S, "Bash", L, L, form.format(r="../compiler"), False))
        # The same writes into linked worktrees of two different repositories.
        # Only the .git files identify them. The directory names need not match
        # the names Git chose under .git/worktrees.
        work = tmp / "linked"
        other = tmp / "other"
        admin = comp / ".git/worktrees/topic"
        for root, gitdir in ((work, admin), (other, libs / ".git/worktrees/topic")):
            gitdir.mkdir(parents=True)
            (root / "meta").mkdir(parents=True)
            (root / "meta/status.md").write_text("x")
            (root / ".git").write_text(f"gitdir: {gitdir}\n")
        W = str(work)
        forms = [
            ("Write", "{r}/meta/status.md"), ("Edit", "{r}/meta/status.md"),
            ("NotebookEdit", "{r}/new/notes.ipynb"),
            ("Bash", "git -C {r} add meta/status.md"), ("Bash", "git -C {r} commit -m x"),
            ("Bash", "git -C {r} push origin HEAD"),
            ("Bash", "git --no-optional-locks -C {r} -C meta add ."),
            ("Bash", "git --git-dir={r}/.git commit -m x"),
            ("Bash", "git --work-tree {r} add -A"),
            ("Bash", "GIT_DIR={r}/.git git commit -m x"),
            ("Bash", "GIT_WORK_TREE={r} git add -A"),
            ("Bash", "env -C {r} git commit -m x"),
            ("Bash", "cd {r}/meta && touch new"),
            ("Bash", "cat <<EOF > {r}/new\nx\nEOF"),
            ("Bash", "echo x | tee {r}/meta/new"),
            ("Bash", "dd if=/dev/zero of={r}/new"),
            ("Bash", "rm {r}/meta/status.md"),
            ("Bash", "sed -i s/x/y/ {r}/meta/status.md"),
            ("Bash", "cp notes.md {r}/meta/"), ("Bash", "mv {r}/meta/status.md ."),
        ]
        for tool, form in forms:
            CASES.append(("worktree", B, S, tool, L, L, form.format(r=W), True, W))
            CASES.append(("worktree", B, S, tool, L, L, form.format(r=other), False))

        # A relative gitdir is relative to the marker, even through a symlink.
        # A similar prefix and a nearer repository both end the search.
        (tmp / "alias").symlink_to(admin, target_is_directory=True)
        (tmp / "second").mkdir()
        (tmp / "second/.git").write_text("gitdir: ../alias\n")
        (tmp / "near").mkdir()
        (tmp / "near/.git").write_text(f"gitdir: {comp}/.git/worktrees-old/topic\n")
        (work / "nested/.git").mkdir(parents=True)
        (work / "unrelated").mkdir()
        (work / "unrelated/.git").write_text(f"gitdir: {libs}/.git/worktrees/another\n")
        (libs / "nitpick-tui/linked").mkdir()
        (libs / "nitpick-tui/linked/.git").write_text(f"gitdir: {admin}\n")
        (tmp / "link").symlink_to(work, target_is_directory=True)
        (tmp / "broken").mkdir()
        (tmp / "broken/.git").symlink_to("missing")
        (tmp / "invalid").mkdir()
        (tmp / "invalid/.git").write_bytes(b"gitdir: \xff\n")
        (tmp / "empty").mkdir()
        (tmp / "empty/.git").write_text("gitdir: \n")
        CASES += [
            ("worktree-path", B, S, "Write", L, L, "../second/new/sub/file", True, str(tmp / "second")),
            ("worktree-path", B, S, "Write", L, L, "../near/new/sub/file", False),
            ("worktree-path", B, S, "Edit", L, L, "../link/meta/status.md", True, W),
            ("worktree-path", B, S, "Edit", L, L, "../link/nested/status.md", False),
            ("worktree-nested", B, S, "Write", L, L, "nitpick-tui/linked/x", True, TUI + "/linked"),
            ("worktree-nested", B, S, "Write", L, L, "../linked/unrelated/x", False),
            ("worktree-cwd", B, S, "Bash", L, W, "git commit -m x", True, W),
            ("worktree-cwd", B, S, "Bash", W, W, "git commit -m x", False),
            ("worktree-own", B, S, "Write", W, L, "../second/new", True, str(tmp / "second")),
            ("worktree-own", B, S, "Write", W + "/meta", L, "../linked/new", False),
            ("worktree-own", B, S, "Edit", W + "/nested", W, "meta/status.md", True, W),
            ("worktree-own", B, S, "Edit", W + "/meta", W, "meta/status.md", False),
            ("worktree-own", B, S, "Write", W, W, "../compiler/new", True, "compiler tree"),
            ("worktree-own", B, S, "Write", C, W, "new", False),
            ("worktree-read", B, S, "Bash", L, W, "git status && git worktree list", False),
            ("worktree-read", B, S, "Bash", L, L, f"git -C {W} log --oneline -3", False),
            ("worktree-read", B, S, "Bash", L, L, f"git -C {W} status --short", False),
            ("worktree-read", B, S, "Bash", L, L, f"grep x {W}/meta/status.md", False),
            ("worktree-read", B, S, "Bash", L, L, f"cat {W}/meta/status.md", False),
            ("worktree-read", B, S, "Bash", L, L, "cp ../linked/meta/status.md .", False),
            ("worktree-bad", B, S, "Write", L, L, "../broken/file", True, "fail-closed"),
            ("worktree-bad", B, S, "Write", L, L, "../other/file", False),
            ("worktree-bad", B, S, "Bash", L, L, "git -C ../invalid add .", True, "fail-closed"),
            ("worktree-bad", B, S, "Bash", L, L, "git -C ../invalid status", False),
            ("worktree-bad", B, S, "Write", L, L, "../empty/file", True, "fail-closed"),
            ("worktree-bad", B, S, "Bash", L, L, "cat ../empty/file", False),
            ("worktree-first", B, S, "Bash", L, L, "touch ../linked/x nitpick-time/x", True, "claimed"),
            ("worktree-first", B, S, "Bash", L, L, "touch ../other/x nitpick-tui/x", False),
        ]
        fails, seen_kinds = [], {}
        for label, btext, session, tool, project, cwd, payload, should, *reason in CASES:
            (libs / "BOARD.md").write_text(btext)
            got, out = run(tool, project, cwd, payload, env, session)
            good = got == should and (not reason or reason[0] in out)
            mark = "ok " if good else "FAIL"
            if not good:
                fails.append((label, tool, payload, should, got, out[:120]))
            one = payload.replace("\n", "\\n")
            print(f"  {mark} [{'block' if should else 'allow'}] {label:<16} {tool:<5} {one[:60]}")
        # --- guard_domains.py, the Team/Workspace domain guard (a separate hook) ------
        # 14 synthetic PreToolUse inputs, each with its expected decision (7 deny, 7
        # allow). The guard derives its two domains from the home folder and writes
        # nothing, so the inputs are built from the same folder. A flipped decision
        # is a failure like any other: it goes in `fails`, reported below.
        DG = str(Path(__file__).parent / "guard_domains.py")
        HM = os.path.expanduser("~")
        DT, DW, DO = HM + "/Team", HM + "/Workspace", HM + "/elsewhere"
        DOMAIN_CASES = [  # (label, project dir, tool, tool_input, cwd, should_deny)
            ("team Write into Workspace", DT, "Write", {"file_path": DW + "/x.md"}, DT, True),
            ("team Edit inside Team", DT, "Edit", {"file_path": DT + "/TMP/x.md"}, DT, False),
            ("team cp into Workspace", DT, "Bash", {"command": "cp " + DT + "/TMP/a " + DW + "/b"}, DT, True),
            ("team read Workspace, write Team", DT, "Bash", {"command": "cat ~/Workspace/x > notes.md"}, DT, False),
            ("team redirect into Workspace", DT, "Bash", {"command": "echo x > ~/Workspace/f"}, DT, True),
            ("team git commit in Workspace", DT, "Bash", {"command": "git -C ~/Workspace/REPOS/x commit -m m"}, DT, True),
            ("team git log in Workspace", DT, "Bash", {"command": "git -C ~/Workspace/REPOS/x log -1"}, DT, False),
            # Flipped to allowed by the finding C2 ruling on this case (2026-12-25): split at
            # the newline it is `mkdir` in Team, then `cp` out of Workspace into Team, a read
            # of Workspace and a write in Team, as "team Read of Workspace" below. It was
            # refused only because the newline did not separate the two commands. Its twin,
            # the same two lines copying INTO Workspace, must stay refused.
            ("team newline-joined copy", DT, "Bash", {"command": "mkdir " + DT + "/TMP/d\ncp " + DW + "/a " + DT + "/TMP/d/"}, DT, False),
            ("team newline-joined copy into Workspace", DT, "Bash", {"command": "mkdir " + DT + "/TMP/d\ncp " + DT + "/a " + DW + "/x"}, DT, True),
            ("workspace Write into Team", DW, "Write", {"file_path": DT + "/x.md"}, DW, True),
            ("workspace rm in Team", DW, "Bash", {"command": "rm ~/Team/TMP/x"}, DW, True),
            ("outside both, Write into Team", DO, "Write", {"file_path": DT + "/x.md"}, DO, False),
            ("team Read of Workspace", DT, "Read", {"file_path": DW + "/x.md"}, DT, False),
            # A known limit, not a rule: the guard can't see what a variable holds, so it allows this today; a guard that denies it turns this case to True.
            ("team unexpanded variable", DT, "Bash", {"command": 'rm "$DIR/x"'}, DT, False),
        ]
        for label, project, tool, inp, cwd, should in DOMAIN_CASES:
            data = json.dumps({"tool_name": tool, "tool_input": inp, "cwd": cwd, "hook_event_name": "PreToolUse"})
            e = dict(os.environ, CLAUDE_PROJECT_DIR=project, PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-I", "-B", DG], input=data, capture_output=True,
                                 text=True, env=e, timeout=30).stdout.strip()
            got = '"permissionDecision": "deny"' in out
            mark = "ok " if got == should else "FAIL"
            if got != should:
                fails.append(("domains", tool, label, should, got, out[:120]))
            print(f"  {mark} [{'block' if should else 'allow'}] {'domains':<16} {tool:<5} {label[:60]}")
        print(f"  domains: {len(DOMAIN_CASES)} cases ({sum(c[5] for c in DOMAIN_CASES)} deny) against {DG}")
        # --- the one push exception (2026-12-25) ---------------------------------
        # A Workspace session may run exactly
        #   git -C <home>/Team/REPOS/<repo> push origin <40-hex>:refs/heads/main
        # and nothing near it. These cases run with HOME set to a home folder built
        # in the temporary directory, so the repo folders exist and no real path is
        # used. Every near variant must be refused; the unchanged sides and the
        # `-c` controls must still be allowed, so the change adds no false refusal.
        PH = tmp / "home"
        for d in ("Team/REPOS/alpha", "Team/REPOS/beta.two-x_y", "Team/REPOS/a/b", "Team/x",
                  "Team/other", "Workspace/REPOS/w", "elsewhere"):
            (PH / d).mkdir(parents=True)
        PT, PW, PO = str(PH / "Team"), str(PH / "Workspace"), str(PH / "elsewhere")
        R = PT + "/REPOS"
        SHA = "0123456789abcdef0123456789abcdef01234567"
        RS = f"{SHA}:refs/heads/main"
        OK = f"git -C {R}/alpha push origin {RS}"
        PUSH_CASES = [  # (label, project dir, command, should_deny)
            ("allowed shape, repo alpha", PW, OK, False),
            ("allowed shape, repo beta.two-x_y", PW, f"git -C {R}/beta.two-x_y push origin {RS}", False),
            ("--force", PW, f"git -C {R}/alpha push --force origin {RS}", True),
            ("-f", PW, f"git -C {R}/alpha push -f origin {RS}", True),
            ("+sha force refspec", PW, f"git -C {R}/alpha push origin +{RS}", True),
            ("other branch", PW, f"git -C {R}/alpha push origin {SHA}:refs/heads/other", True),
            ("short destination main", PW, f"git -C {R}/alpha push origin {SHA}:main", True),
            ("delete refspec", PW, f"git -C {R}/alpha push origin :refs/heads/main", True),
            ("HEAD source", PW, f"git -C {R}/alpha push origin HEAD:refs/heads/main", True),
            ("39-char sha", PW, f"git -C {R}/alpha push origin {SHA[:39]}:refs/heads/main", True),
            ("41-char sha", PW, f"git -C {R}/alpha push origin {SHA}8:refs/heads/main", True),
            ("7-char sha", PW, f"git -C {R}/alpha push origin {SHA[:7]}:refs/heads/main", True),
            ("uppercase sha", PW, f"git -C {R}/alpha push origin {SHA.upper()}:refs/heads/main", True),
            ("REPOS/../x", PW, f"git -C {R}/../x push origin {RS}", True),
            ("REPOS/a/b", PW, f"git -C {R}/a/b push origin {RS}", True),
            ("Team/other", PW, f"git -C {PT}/other push origin {RS}", True),
            ("trailing slash", PW, f"git -C {R}/alpha/ push origin {RS}", True),
            ("REPOS/.", PW, f"git -C {R}/. push origin {RS}", True),
            ("REPOS/..", PW, f"git -C {R}/.. push origin {RS}", True),
            ("missing folder", PW, f"git -C {R}/missing push origin {RS}", True),
            ("other remote", PW, f"git -C {R}/alpha push upstream {RS}", True),
            ("extra word", PW, f"{OK} extra", True),
            ("bare push", PW, f"git -C {R}/alpha push", True),
            ("quoted path", PW, f"git -C '{R}/alpha' push origin {RS}", True),
            ("verb fetch", PW, f"git -C {R}/alpha fetch origin {RS}", True),
            ("verb commit", PW, f"git -C {R}/alpha commit origin {RS}", True),
            ("verb reset", PW, f"git -C {R}/alpha reset origin {RS}", True),
            ("git -c k=v prefix", PW, f"git -c k=v -C {R}/alpha push origin {RS}", True),
            ("git --config-env prefix", PW, f"git --config-env a.b=HOME -C {R}/alpha push origin {RS}", True),
            ("GIT_DIR= prefix", PW, f"GIT_DIR={R}/alpha/.git git -C {R}/alpha push origin {RS}", True),
            ("--git-dir", PW, f"git -C {R}/alpha --git-dir={R}/alpha/.git push origin {RS}", True),
            ("then && rm -rf x", PW, f"{OK} && rm -rf x", True),
            ("then ; true", PW, f"{OK}; true", True),
            ("then || true", PW, f"{OK} || true", True),
            ("then | cat", PW, f"{OK} | cat", True),
            ("then newline", PW, f"{OK}\nrm -rf x", True),
            ("$( ) in refspec", PW, f"git -C {R}/alpha push origin $(echo {SHA}):refs/heads/main", True),
            ("backtick in refspec", PW, f"git -C {R}/alpha push origin `echo {SHA}`:refs/heads/main", True),
            # the unchanged sides: the Team side and a session outside both decide as before
            ("team session, allowed shape", PT, OK, False),
            ("outside both, allowed shape", PO, OK, False),
            # `-c` now takes its value: a write into the other domain is refused, and
            # nothing that was allowed before is refused
            ("workspace -c commit in Team", PW, f"git -c k=v -C {R}/alpha commit -m x", True),
            ("workspace -c status in Workspace", PW, f"git -c k=v -C {PW}/REPOS/w status", False),
            ("workspace -c commit in Workspace", PW, f"git -c k=v -C {PW}/REPOS/w commit -m x", False),
            ("team -c status in Team", PT, f"git -c k=v -C {R}/alpha status", False),
        ]
        for label, project, cmd, should in PUSH_CASES:
            data = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": project,
                               "hook_event_name": "PreToolUse"})
            e = dict(os.environ, HOME=str(PH), CLAUDE_PROJECT_DIR=project, PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-I", "-B", DG], input=data, capture_output=True,
                                 text=True, env=e, timeout=30).stdout.strip()
            got = '"permissionDecision": "deny"' in out
            mark = "ok " if got == should else "FAIL"
            if got != should:
                fails.append(("push", "Bash", label, should, got, out[:120]))
            print(f"  {mark} [{'block' if should else 'allow'}] {'push':<16} Bash  {label[:60]}")
        print(f"  push: {len(PUSH_CASES)} cases ({sum(c[3] for c in PUSH_CASES)} deny) against {DG}")
        # --- finding C (2026-12-25): the command reader ported from the other guard ---
        # Every form runs in both directions, a Workspace session aimed at a Team
        # repository and a Team session aimed at a Workspace one, and must be
        # refused. Its own-domain twin, the same form aimed at the session's own
        # domain, must be allowed: unknown options fail closed only when the
        # command points into the other domain (the author's choice (b)), so the
        # port adds no refusal inside a session's own domain. HOME is the
        # temporary home built above.
        WR, TR = PW + "/REPOS/w", R + "/alpha"
        SIDES = (("workspace", PW, WR, TR), ("team", PT, TR, WR))  # (side, session, own, other)
        FP = "push --force origin HEAD:refs/heads/main"
        HOLES = [  # the plan's table (out/holes_check.txt): main's guard let each through
            ("--git-dir=, no -C", "git --git-dir={r}/.git " + FP),
            ("--git-dir X, no -C", "git --git-dir {r}/.git " + FP),
            ("--work-tree X then -C", "git --work-tree {r} -C {r} " + FP),
            ("GIT_DIR=, no -C", "GIT_DIR={r}/.git git " + FP),
            ("GIT_WORK_TREE= + GIT_DIR=, no -C", "GIT_WORK_TREE={r} GIT_DIR={r}/.git git checkout -- ."),
            ("--namespace X", "git --namespace ns -C {r} " + FP),
            ("--super-prefix X", "git --super-prefix x/ -C {r} " + FP),
            ("nice -n 15", "nice -n 15 git -C {r} " + FP),
            ("timeout 60", "timeout 60 git -C {r} " + FP),
            ("xargs", "echo x | xargs git -C {r} " + FP),
            ("exec", "exec git -C {r} " + FP),
            ("stdbuf -oL", "stdbuf -oL git -C {r} " + FP),
            ("setsid", "setsid git -C {r} " + FP),
            ("sudo -u root", "sudo -u root git -C {r} " + FP),
            ("env FOO=bar", "env FOO=bar git -C {r} " + FP),
            ("env -i", "env -i git -C {r} " + FP),
            ("time -p", "time -p git -C {r} " + FP),
            ("command -p", "command -p git -C {r} " + FP),
            ("subshell ( )", "(git -C {r} " + FP + ")"),
            ("git branch -D", "git -C {r} branch -D main"),
            ("git update-ref", "git -C {r} update-ref refs/heads/main HEAD~1"),
            ("git symbolic-ref", "git -C {r} symbolic-ref HEAD refs/heads/x"),
            ("nice rm", "nice rm {r}/README.md"),
        ]
        # the table's 24th form is a named limit, not a rule: an interpreter is not
        # read, so this is allowed today; a guard that reads it turns these to True
        LIMITS = [("bash -c", "bash -c 'git -C {r} " + FP + "'")]
        # unknown options: refused into the other domain, allowed in the session's own
        UNKNOWN = [
            "command -Z git -C {r} log", "env -S 'git -C {r} commit'", "env --frob rm {r}/x",
            "sudo -Z git -C {r} log", "nice -q rm {r}/x", "nohup -x rm {r}/x", "exec -Z rm {r}/x",
            "time -o out git -C {r} log", "timeout --frob 10 rm {r}/x", "ls | xargs --frob rm {r}/x",
            "git --frobnicate -C {r} log", "git --no-optional-locks=1 -C {r} log",
            "git -cuser.name=x -C {r} log", "git -C={r} log", "sudo -Z -D{r} git commit -am x",
        ]
        # writes main's guard already refused, kept refused: the first word after
        # the subcommand decides a read form (any later word would read these as reads)
        KEEP = ["git -C {r} remote add show https://example.invalid/x", "git -C {r} stash push -m list"]
        SUBSHELL = ["(cd {r} && rm -rf build)", "echo $(rm {r}/x)", "(cd /tmp && cd {r}) ; (rm -rf {r}/build)"]
        FC = []  # (group, label, session, cwd, command, should_deny)

        def both(group, forms):
            for label, form in forms:
                for side, sess, own, other in SIDES:
                    FC.append((group, f"{side}: {label}", sess, sess, form.format(r=other), True))
                    FC.append((group, f"{side} own: {label}", sess, sess, form.format(r=own), False))

        def allowed(group, forms):
            for label, form in forms:
                for side, sess, own, other in SIDES:
                    FC.append((group, f"{side}: {label}", sess, sess, form.format(r=other), False))
                    FC.append((group, f"{side} own: {label}", sess, sess, form.format(r=own), False))

        both("C-table", HOLES)
        allowed("C-limit", LIMITS)
        both("C-prefixed", [(w, w) for w in PREFIXED])
        both("C-gitwrite", [(g, f"git -C {{r}} {g}") for g in GIT_WRITES])
        both("C-unknown", [(u, u) for u in UNKNOWN])
        both("C-keep", [(k, k) for k in KEEP])
        both("C-subshell", [(s, s) for s in SUBSHELL])
        # a subshell's cd ends with it: the rm after it runs in the session's folder
        allowed("C-subshell", [("subshell cd ends", "(cd {r} && git log) && rm -rf build")])
        # top_42's check (plan l.44): the one prefixed cross-domain git command in
        # use is a read, allowed; its write twin (fetch) is refused
        allowed("C-ls-remote", [("timeout ls-remote", "timeout 30 git --no-optional-locks -C {r} ls-remote origin refs/heads/main")])
        both("C-ls-remote", [("timeout fetch", "timeout 30 git --no-optional-locks -C {r} fetch origin refs/heads/main")])
        for side, sess, own, other in SIDES:
            # the other guard's read lists, aimed across the domains, are allowed
            for g in GIT_READS:
                FC.append(("C-read", f"{side}: git {g}", sess, sess, f"git --no-optional-locks -C {other} {g}", False))
            for rd in READS:   # its fixture paths moved into the other domain, run from there
                FC.append(("C-read", f"{side}: {rd}", sess, other, rd.replace(L, other).replace(C, other), False))
            # an unknown option with no path word: the folder it runs in decides
            for u in ("git --frobnicate commit -am x", "nice -q touch x"):
                FC.append(("C-unknown-cwd", f"{side}: in other: {u}", sess, other, u, True))
                FC.append(("C-unknown-cwd", f"{side}: in own: {u}", sess, own, u, False))
        for group, label, project, cwd, cmd, should in FC:
            data = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": cwd,
                               "hook_event_name": "PreToolUse"})
            e = dict(os.environ, HOME=str(PH), CLAUDE_PROJECT_DIR=project, PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-I", "-B", DG], input=data, capture_output=True,
                                 text=True, env=e, timeout=30).stdout.strip()
            got = '"permissionDecision": "deny"' in out
            mark = "ok " if got == should else "FAIL"
            if got != should:
                fails.append((group, "Bash", f"{label} || {cmd}", should, got, out[:120]))
            print(f"  {mark} [{'block' if should else 'allow'}] {group:<16} Bash  {label[:60]}")
        print(f"  finding C: {len(FC)} cases ({sum(c[5] for c in FC)} deny) against {DG}")
        # --- finding C2 (2026-12-26): the rest of the other guard's reader --------
        # A newline separates commands, a backslash before it continues the line, a
        # heredoc body is data while the rest of its marker's line is judged, and an
        # open quote still leaves the words judged. The body-only strip and the
        # continuation join are the top seat's rulings of 2026-12-26: a verbatim port
        # of the other guard's strip would allow `cat <<EOF > <other>/x`. Every form
        # runs in both directions, aimed at the other domain and, as its twin, at the
        # session's own, from the session's own folder. The join and the strip run in
        # both orders, and a write either reading finds is refused (ruling, 2026-12-26).
        # Part 2: an arithmetic `((` or `$[` ends the strip, and readings that disagree
        # also judge the joined text with no body dropped (ruling 1, 2026-12-26).
        C2_NEWLINE = [
            ("newline then rm", "echo x\nrm -rf {r}/build"),
            ("newline then git push", "true\ngit -C {r} push origin HEAD:refs/heads/main"),
            ("cd, newline, rm", "cd {r}/x\nrm -rf y"),
            ("even backslash run, newline, rm", "echo a\\\\\nrm -rf {r}/build"),
        ]
        C2_CONTINUED = [
            ("rm continued", "rm -rf \\\n  {r}/build"),
            ("cp continued", "cp notes.md \\\n  {r}/notes.md"),
        ]
        C2_HEREDOC = [
            ("heredoc, redirect before the marker", "cat > {r}/n.md <<'EOF'\nbody\nEOF"),
            ("heredoc, redirect after the marker", "cat <<'EOF' > {r}/n.md\nbody\nEOF"),
            ("heredoc, tee after the marker", "cat <<'EOF' | tee {r}/n.md\nbody\nEOF"),
            ("a write after the terminator", "cat > notes.md <<'EOF'\nbody\nEOF\nrm -rf {r}/build"),
            ("terminator with trailing spaces, then a write", "cat > notes.md <<'EOF'\nbody\nEOF   \nrm -rf {r}/build"),
            ("<<- tab-indented terminator, then a write", "cat > notes.md <<-EOF\n\tbody\n\tEOF\nrm -rf {r}/build"),
            ("two markers on one line, then a write", "cat <<A > notes.md; cat <<'B' > n2.md\nrm {r}/a\nA\nrm {r}/b\nB\nrm -rf {r}/build"),
            ("<< inside quotes is no marker", "echo '<<EOF'\nrm -rf {r}/build\nEOF"),
            ("<< in a comment is no marker", "echo x # <<EOF\nrm -rf {r}/build\nEOF"),
            ("<<< is no marker", "cat <<<EOF\nrm -rf {r}/build\nEOF"),
            ("unparsable marker: body judged", "cat <<E\"O\"F > notes.md\nrm -rf {r}/build\nEOF"),
            ("no terminator line: body judged", "cat > notes.md <<'EOF'\nrm -rf {r}/build"),
            # the two readings (2026-12-26); bash 5.3.9 ends each body where these say
            ("quoted body line ending in a backslash", "cat <<'EOF'\ndata \\\nEOF\nrm -rf {r}/build\nEOF"),
            ("continued marker line", "cat <<'EOF' \\\n> {r}/n.md\nbody\nEOF"),
            ("unquoted body joins into the terminator", "cat <<EOF\nEO\\\nF\nrm -rf {r}/build\nEOF"),
            # part 2 (2026-12-26); bash 5.3.9 runs the line after each would-be body
            ("arith $(( << )) then a write", "echo $((1<<y))\nrm -rf {r}/build\ny"),
            ("arith (( << )) then a write", "((z = 1<<y))\nrm -rf {r}/build\ny"),
            ("quoted trap, then an unquoted split terminator", "cat <<'Q'\nx \\\nQ\ncat <<U\nU\\\n\nrm -rf {r}/build\nU\nQ"),
        ]
        C2_QUOTE = [
            ("open quote in a comment", "rm {r}/x # don't"),
        ]
        C2_DATA = [  # allowed both ways: the other domain is named only in data
            ("heredoc body names the other domain", "cat > notes.md <<'EOF'\nthe repo at {r} is read-only\nrm -rf {r}/build\nEOF"),
            ("heredoc body with ( before a write", "cat > notes.md <<'EOF'\n1) see (a)\nrm -rf {r}/build\nEOF"),
            ("<<- body, tab-indented terminator", "cat > notes.md <<-EOF\n\trm -rf {r}/build\n\tEOF"),
            ("two markers on one line, bodies in order", "cat <<A > notes.md; cat <<'B' > n2.md\nrm {r}/a\nA\nrm {r}/b\nB"),
            ("a quoted newline is data", "git commit -m \"line one\nrm -rf {r}/build\""),
        ]
        FC2 = []  # (group, label, session, command, should_deny)
        for group, forms, deny_other in (("C2-newline", C2_NEWLINE, True), ("C2-continued", C2_CONTINUED, True),
                                         ("C2-heredoc", C2_HEREDOC, True), ("C2-quote", C2_QUOTE, True),
                                         ("C2-data", C2_DATA, False)):
            for label, form in forms:
                for side, sess, own, other in SIDES:
                    FC2.append((group, f"{side}: {label}", sess, form.format(r=other), deny_other))
                    FC2.append((group, f"{side} own: {label}", sess, form.format(r=own), False))
        for group, label, project, cmd, should in FC2:
            data = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": project,
                               "hook_event_name": "PreToolUse"})
            e = dict(os.environ, HOME=str(PH), CLAUDE_PROJECT_DIR=project, PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, "-I", "-B", DG], input=data, capture_output=True,
                                 text=True, env=e, timeout=30).stdout.strip()
            got = '"permissionDecision": "deny"' in out
            mark = "ok " if got == should else "FAIL"
            if got != should:
                fails.append((group, "Bash", f"{label} || {cmd}", should, got, out[:120]))
            print(f"  {mark} [{'block' if should else 'allow'}] {group:<16} Bash  {label[:60]}")
        print(f"  finding C2: {len(FC2)} cases ({sum(c[4] for c in FC2)} deny) against {DG}")
        # --- failing closed (2026-12-26, finding C2 job 3) ----------------------------
        # Both guards. Input a guard cannot read (p1 not JSON, p2 empty, p4 JSON that is
        # not an object) and an exception raised inside a reading (p3, forced by THIS
        # test through a wrapper; the shipped code raises nothing) each give a deny with
        # exit 0, whose reason says the guard failed and names the exception and the
        # guard file, and never the input: the forced error quotes the text it was
        # given, and the secret word in the command must not appear. Every case has a
        # valid twin judged as before; a shape today's code reads without raising keeps
        # its answer, and a shape it raised on now denies.
        FORCE = ("import importlib.util, sys\n"
                 "spec = importlib.util.spec_from_file_location('guard_under_test', sys.argv[1])\n"
                 "g = importlib.util.module_from_spec(spec)\n"
                 "spec.loader.exec_module(g)\n"
                 "def forced(*a, **k):\n"
                 "    raise ValueError('forced by test_guard, reading ' + repr(a[0]))\n"
                 "setattr(g, sys.argv[2], forced)\n"
                 "r = g.main()\n"
                 "sys.exit(r if isinstance(r, int) else 0)\n")
        SECRET = "fcSECRETword7"
        (libs / "BOARD.md").write_text(B)
        GD = {"domains": (DG, dict(os.environ, CLAUDE_PROJECT_DIR=DT, PYTHONDONTWRITEBYTECODE="1"), DT,
                          "reading_targets", "resolve", DW + "/x.md", DT + "/TMP/x.md"),
              "tree": (GUARD, dict(env, CLAUDE_PROJECT_DIR=L, PYTHONDONTWRITEBYTECODE="1"), L,
                       "targets", "judge", C + "/x.md", TUI + "/x.md")}
        FC = []  # (guard, label, stdin text, function to force, expected: allow / rule / fail, must contain)
        for g, (path, genv, gcwd, reading_fn, write_fn, rule_path, ok_path) in GD.items():
            def call(tool, inp, **over):
                d = {"session_id": S, "cwd": gcwd, "hook_event_name": "PreToolUse",
                     "tool_name": tool, "tool_input": inp}
                d.update(over)
                return json.dumps(d)
            bash_ok = call("Bash", {"command": "ls " + SECRET})
            FC += [
                (g, "p1 not JSON", "{not json", None, "fail", "JSONDecodeError"),
                (g, "p1 twin: the valid call", bash_ok, None, "allow", ""),
                (g, "p2 empty stdin", "", None, "fail", "empty hook input"),
                (g, "p2 blank stdin", " \n", None, "fail", "empty hook input"),
                (g, "p3 raise inside a Bash reading", bash_ok, reading_fn, "fail", "ValueError"),
                (g, "p3 raise judging a Write", call("Write", {"file_path": ok_path}), write_fn, "fail", "ValueError"),
                (g, "p3 twin: the Write, not forced", call("Write", {"file_path": ok_path}), None, "allow", ""),
                (g, "rule twin: Write refused by its rule", call("Write", {"file_path": rule_path}), None, "rule", ""),
                (g, "p4 a JSON list", "[]", None, "fail", "not an object (a list)"),
                (g, "p4 a JSON string", '"x"', None, "fail", "not an object (a str)"),
                (g, "p4 a JSON number", "3", None, "fail", "not an object (a int)"),
                (g, "p4 JSON null", "null", None, "fail", "not an object (a NoneType)"),
                (g, "p4 twin: an empty object (no tool_name) is allowed", "{}", None, "allow", ""),
                (g, "shape: tool_input missing", json.dumps({"tool_name": "Bash", "cwd": gcwd}), None, "allow", ""),
                (g, "shape: tool_input null", call("Bash", None), None, "allow", ""),
                (g, "shape: tool_name a list", call(["Bash"], {"command": "rm -rf " + rule_path}), None, "allow", ""),
                (g, "shape: tool_input a string raises: denied", call("Bash", "ls " + SECRET), None, "fail", "AttributeError"),
            ]
        for g, label, text, fn, want, must in FC:
            path, genv = GD[g][0], GD[g][1]
            argv = [sys.executable, "-I", "-B"] + (["-c", FORCE, path, fn] if fn else [path])
            p = subprocess.run(argv, input=text, capture_output=True, text=True, env=genv, timeout=30)
            out = p.stdout.strip()
            denied = '"permissionDecision": "deny"' in out
            closed = "Refused (fail-closed)" in out
            if want == "allow":
                good = p.returncode == 0 and not out
            elif want == "rule":
                good = p.returncode == 0 and denied and not closed
            else:
                good = (p.returncode == 0 and denied and closed and must in out
                        and os.path.abspath(path) in out and SECRET not in out
                        and (fn is None or "forced by test_guard" in out))
            if not good:
                fails.append(("fail-closed", g, label, want != "allow", denied,
                              f"[want {want}, rc {p.returncode}] {out[:160]}"))
            print(f"  {'ok ' if good else 'FAIL'} [{want:<5}] {'fail-closed':<16} {g:<7} {label[:60]}")
        print(f"  fail-closed: {len(FC)} cases ({sum(c[4] == 'fail' for c in FC)} fail-closed deny) against {DG} and {GUARD}")
        print()
        if fails:
            print(f"{len(fails)} FAILURE(S):")
            for label, tool, p, should, got, out in fails:
                print(f"  {label} {tool} {p!r}: expected {'block' if should else 'allow'}, got {'block' if got else 'allow'} {out}")
            return 1
        blocks = sum(1 for c in CASES if c[7])
        print(f"All {len(CASES)} cases correct ({blocks} block, {len(CASES) - blocks} allow"
              f" — {100 * (len(CASES) - blocks) // len(CASES)}% false-positive controls).")
        return 0


if __name__ == "__main__":
    sys.exit(main())
