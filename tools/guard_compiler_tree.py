#!/usr/bin/env python3
"""PreToolUse guard for the Nitpick ecosystem: three rules, one script.

1. THE COMPILER TREE AND ITS LINKED WORKTREES ARE READ-ONLY from outside.
   A session started in a linked worktree may write that worktree. The compiler
   runs verification and parity passes measured in hours, and its own
   orchestration rules forbid editing a tree while a harness runs on it.
2. A LIBRARY OR APPLICATION REPOSITORY IS WRITTEN ONLY WHEN CLAIMED on the
   board (W-7), unless the session was started inside that repository.
3. THE WORKBENCH'S OWN FILES ARE WRITTEN ONLY BY ITS NAMED WRITER (W-16):
   the board's `Workbench writer:` line names a session id, or says `none`.
   BOARD.md itself is exempt -- it IS the lock. Taking it is always possible
   and always in the history; the session refused afterwards is the one that
   lost it. Without the exemption nobody could ever hand the lock over: the
   first live run of this rule locked out the session that wrote it.

Covers Bash, Write, Edit and NotebookEdit in one place, because a guard that
covers the file tools and not the shell (or the reverse) has a hole exactly
where somebody will walk.

Self-scoping is on the SESSION'S PROJECT DIRECTORY (`CLAUDE_PROJECT_DIR`),
not on the hook's per-call `cwd`, because `cwd` follows the shell's `cd` and
a `cd` into the compiler tree -- a read, and allowed -- would otherwise
disarm the guard for the next call. The per-call `cwd` is still what
relative targets resolve against, because it is what the shell will use.

THE RULE THAT MATTERS: a write is judged by its TARGET, never by whether the
command text mentions a tree. The first version of this guard refused
`cat > START.md <<EOF` because the heredoc body described the compiler. A
guard with false positives gets disabled, which is worse than no guard.

HOW A BASH COMMAND IS READ (finding C2's job 2, 2026-12-26). A newline
separates commands as `;` does, and the text is judged in several readings
(readings()); a write that any one of them finds is refused. The first is
the original reading, each heredoc dropped from its marker to its
terminator. It stays so that this reader only ever refuses more than it
did. Alone it let three writes through: `cat <<EOF > <path>` and `cat
<<EOF | tee <path>` (the rest of the marker's line went with the body), and
`rm -rf \\` NEWLINE `<path>` (a continued line read as two commands). The
others are guard_domains.py's reader, copied: the continued lines joined
and only the bodies dropped, in both orders; and when those two differ, the
joined text with no body dropped. That copy also ends the stripping at an
unquoted `((` or `$[`, where `<<` is a shift and bash runs the next lines.

Known limits, stated: an interpreter heredoc that writes (`python3 - <<PY`)
cannot be classified from the command text; a target containing an
unexpanded variable (`"$REPO"`) cannot be resolved and is not judged. The
airtight mechanism for the first is the sandbox's `filesystem.denyWrite`,
which is configured nowhere (BOARD.md question 3, the author's call).
(2026-10-15, the ecosystem audit's E3-12, at the author's word: configured
since 2026-10-01. The author answered question 3 yes, and the sandbox was
applied that day in this workbench's project settings, `denyWrite` on
`../nitpick` among them: the registry's Q-3, and PLAYBOOK.md's note of
2026-10-09.)

Two more limits, stated on top_14's ruling of 2026-12-15 (item 1b):
- THE CLASS LIMIT: an interpreter is beyond any word parser -- `bash -c`,
  `sh -c`, `eval`, `python3 -c`, a script, `find -exec` -- and this guard
  does not try to parse one. Claim discipline holds those.
- A file-descriptor digit before a redirection is read as a word:
  `git 2>/dev/null -C <dir> commit` takes `2` for the subcommand and judges
  nothing. Put redirections after the command.
- Also unjudged, like an unexpanded variable: the words `xargs` reads from
  its input, and a `GIT_DIR` exported by an earlier statement
  (`export GIT_DIR=…; git commit`); a `GIT_DIR=…` on the command itself is
  judged.

The heredoc limit is ALSO named in the compiler refusal message itself, not
only here. Guidance resists a temptation only where somebody is standing when
it matters: a docstring is read by whoever edits this file, and a refusal is
read by whoever just met it. The `devteam` run measured this working -- a
verifier that had never seen the finding met such a message and reported it
did not use the workaround because the message named it.

Reads the PreToolUse JSON on stdin. Prints a deny decision, or nothing.

FAILS CLOSED (2026-12-26, by the author's yes): input this guard cannot read
(unreadable or empty stdin, text that is not JSON, JSON that is not an
object) and any exception raised while it judges a call each give a deny,
because printing nothing would let the call through. The reason says the
guard failed, not a rule, and names the exception, the line it came from
and this file, and nothing of the input but the tool name: Python puts a
value in an error message inside quotes, and every quoted span is masked.
A shape that today's reading takes without raising (no tool_name, no
tool_input) keeps its old answer. Limits: a guard that hangs past the hook's
timeout, a python that cannot start this file, or a failure while printing
the deny itself still lets the call through, as the harness decides.
"""
import json, os, re, shlex, stat, sys, traceback


def env_path(name, default):
    return os.path.realpath(os.path.expanduser(os.environ.get(name) or default))


COMPILER = env_path("NPK_COMPILER_DIR", "~/Workspace/REPOS/nitpick")
LIBS = env_path("NPK_LIBS_DIR", "~/Workspace/REPOS/nitpick-libs")
APPS = env_path("NPK_APPS_DIR", "~/Workspace/REPOS/nitpick-apps")
WORKBENCHES = (LIBS, APPS)
BOARD = os.path.join(LIBS, "BOARD.md")
GITFILE_LIMIT = 8192  # one path plus the gitdir: prefix

# Commands whose non-flag arguments are ALL things they write to.
WRITE_CMDS = {
    "rm": "a removal", "rmdir": "a removal", "unlink": "a removal",
    "shred": "a removal", "tee": "tee", "truncate": "a truncate",
    "mkdir": "a create", "touch": "a create", "chmod": "a permission change",
    "chown": "an ownership change", "chgrp": "an ownership change",
    "patch": "patch",
}
# Only the LAST argument is written; the rest are SOURCES, and reading a
# source out of the compiler tree is exactly what this guard must allow.
DEST_LAST_CMDS = {"cp": "a copy", "install": "an install", "rsync": "an rsync", "ln": "a link"}
# Both ends: the destination is written AND the source is removed.
BOTH_ENDS_CMDS = {"mv": "a move"}
GIT_WRITE = {
    "add", "commit", "checkout", "switch", "restore", "reset", "revert",
    "merge", "rebase", "cherry-pick", "push", "pull", "fetch", "stash",
    "clean", "rm", "mv", "apply", "am", "init", "gc", "prune", "worktree",
    "tag", "remote", "config",
    # added 2026-12-15 on top_14's ruling (item 1b): each of these can write
    # a ref, the index, the object store or the work tree. If in doubt, a
    # subcommand that can write counts as a write.
    "branch", "update-ref", "notes", "submodule", "symbolic-ref",
    "update-index", "reflog", "replace", "sparse-checkout", "read-tree",
    "checkout-index", "mktag", "mktree", "fast-import", "repack", "pack-refs",
    "maintenance", "bisect", "filter-branch", "commit-graph",
    "multi-pack-index", "prune-packed", "commit-tree", "write-tree",
    "hash-object", "merge-file", "rerere", "unpack-objects", "index-pack",
}
# Several GIT_WRITE members have READ-ONLY forms, and refusing one of those is
# a false positive -- this guard refused `git worktree list`, a read, as "a
# mutating git subcommand" until 2026-09-05, because the set is keyed on the
# subcommand and `worktree` covers both `list` and `add`. The subcommand alone
# cannot decide it, so the token AFTER it does. Anything not named here stays a
# write: the default is refusal and this table only ever narrows one.
GIT_READ_FORMS = {
    "worktree": {"list"},
    "stash": {"list", "show"},
    "remote": {"-v", "--verbose", "show", "get-url"},
    "tag": {"-l", "--list", "--contains", "--points-at", "--merged", "--no-merged"},
    "config": {"--get", "--get-all", "--get-regexp", "--list", "-l"},
    "branch": {"-l", "--list", "-a", "--all", "-r", "--remotes", "-v", "-vv",
               "--verbose", "--show-current", "--contains", "--no-contains",
               "--merged", "--no-merged", "--points-at", "--format", "--sort"},
    "notes": {"list", "show", "get-ref"},
    "submodule": {"status", "summary"},
    "reflog": {"show", "exists"},
    "replace": {"-l", "--list"},
    "sparse-checkout": {"list", "check-rules"},
    "bisect": {"log", "visualize", "view"},
    "commit-graph": {"verify"},
    "multi-pack-index": {"verify"},
}
# A word that makes the subcommand write wherever it stands, even beside a
# read form: `git branch -v -D x` deletes.
GIT_WRITE_FLAGS = {
    "branch": {"-d", "-D", "--delete", "-m", "-M", "--move", "-c", "-C", "--copy",
               "-f", "--force", "-u", "--set-upstream-to", "--unset-upstream",
               "--edit-description", "-t", "--track", "--no-track"},
    "tag": {"-d", "--delete", "-a", "--annotate", "-s", "--sign", "-u",
            "--local-user", "-f", "--force", "-m", "--message", "-F", "--file"},
    "config": {"--unset", "--unset-all", "--add", "--replace-all", "--rename-section",
               "--remove-section", "-e", "--edit"},
}
# Bare `git tag` and `git remote` LIST. Bare `git stash` CREATES one, so the
# bare form is not a read for every subcommand and cannot be inferred.
GIT_BARE_READS = {"tag", "remote", "branch", "notes", "submodule", "reflog", "replace"}
# git's GLOBAL options: the words between `git` and its subcommand. The first
# parser took `-C` only as the word right after `git`, so any global option in
# front of it hid both the directory and the subcommand: `git
# --no-optional-locks -C <dir> commit`, the standing rules' own form, was never
# judged (found live at f262dd5; fixed on top_14's ruling of 2026-12-15).
# Measured against this machine's git 2.43.0 by `git OPT version`, one OPT at
# a time: a flag prints the version, an option that takes a value eats the
# word `version`, and a word git does not know is "unknown option". A word
# before the subcommand that these tables do not name FAILS CLOSED: the guard
# cannot tell which word is the subcommand, so the command is refused.
GIT_GLOBAL_FLAGS = {
    "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--bare",
    "--literal-pathspecs", "--no-literal-pathspecs", "--glob-pathspecs",
    "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
    "--no-lazy-fetch", "--no-advice",    # git 2.44 and 2.46; 2.43 refuses both itself
}
# These take the NEXT word as their value, and that word is never the subcommand.
GIT_GLOBAL_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                  "--config-env", "--attr-source", "--shallow-file"}
# These carry their value after `=` in the same word.
GIT_GLOBAL_EQ = {"--git-dir", "--work-tree", "--namespace", "--config-env",
                 "--attr-source", "--exec-path"}
# These print and exit, so nothing after them runs.
GIT_GLOBAL_EXIT = {"--exec-path", "--html-path", "--man-path", "--info-path"}
GIT_GLOBAL_EXIT_EQ = {"--list-cmds"}
# These end option parsing and BECOME the command (git.c's legacy spellings).
GIT_AS_COMMAND = {"-h": "help", "--help": "help", "-v": "version", "--version": "version"}
# The target yielded for a command this guard cannot read; judge() refuses it.
UNKNOWN_OPTION = object()
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# PREFIX WORDS run the command after them, so a guard that judged only the
# first word let `command rm -rf <repo>`, `env git …`, `sudo git …` and
# `GIT_DIR=… git commit` through (found 2026-12-15, fixed on top_14's ruling,
# item 1b). Each is stripped, with its options and leading `VAR=val` words,
# and the command after it is judged. Per prefix: (flags, options taking the
# next word, long options taking `=value`, options that change directory,
# options after which no command runs). An option not named FAILS CLOSED.
# `xargs` adds words from its input: the words written here are judged, the
# ones it reads are not (like an unexpanded variable).
_SUDO_ARG = {"--user", "--group", "--close-from", "--host", "--prompt", "--role",
             "--type", "--command-timeout", "--other-user", "--chdir"}
_XARGS_ARG = {"--max-args", "--max-lines", "--max-procs", "--max-chars",
              "--delimiter", "--arg-file", "--eof", "--replace"}
PREFIXES = {
    "command": ({"-p"}, set(), set(), set(), {"-v", "-V"}),
    "env": ({"-i", "--ignore-environment", "-0", "--null", "-v", "--debug", "-"},
            {"-u", "--unset", "-C", "--chdir"}, {"--unset", "--chdir"}, {"-C", "--chdir"}, set()),
    "sudo": ({"-E", "-H", "-n", "-k", "-S", "-A", "-b", "-P", "-B", "-N", "--preserve-env",
              "--set-home", "--non-interactive", "--reset-timestamp", "--stdin", "--askpass",
              "--background", "--bell", "--no-update", "--preserve-groups"},
             {"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-T", "-U", "-D"} | _SUDO_ARG,
             _SUDO_ARG | {"--preserve-env"}, {"-D", "--chdir"}, set()),
    "nice": (set(), {"-n", "--adjustment"}, {"--adjustment"}, set(), set()),
    "nohup": (set(), set(), set(), set(), set()),
    "exec": ({"-c", "-l"}, {"-a"}, set(), set(), set()),
    "time": ({"-p"}, set(), set(), set(), set()),
    "timeout": ({"--preserve-status", "--foreground", "-v", "--verbose"},
                {"-s", "--signal", "-k", "--kill-after"}, {"--signal", "--kill-after"}, set(), set()),
    "xargs": ({"-0", "--null", "-r", "--no-run-if-empty", "-t", "--verbose", "-x", "--exit",
               "-p", "--interactive", "-o", "--open-tty"},
              {"-n", "-L", "-P", "-s", "-d", "-a", "-E", "-I"} | _XARGS_ARG, _XARGS_ARG, set(), set()),
}
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1.*?^\s*\2\s*$", re.S | re.M)
# The rest of the reader, copied from guard_domains.py at nitpick-libs 69e8b9ce.
# A heredoc marker, `<<` or `<<-`, then its delimiter: quoted whole, or a bare
# word that ends where a shell word ends. Anything else after `<<` is a marker
# this reader cannot parse.
HEREDOC_MARK = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]+)'|"([^"\n\\$`]+)"|(\w[\w.-]*))(?=[\s;&|<>()]|\Z)""")
# An odd run of backslashes before a newline: the last one continues the line.
CONTINUATION = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")
SEPARATORS = {"&&", "||", ";", ";;", "|", "|&", "&"}
REDIRECTS = {">", ">>", "&>", "&>>"}


def git_is_read(sub: str, after) -> bool:
    """True when a GIT_WRITE subcommand was invoked in one of its read forms;
    `after` is the words after the subcommand."""
    words = {a.split("=")[0] for a in after}
    if sub == "symbolic-ref":                  # one name reads it, two set it
        return not ({"-d", "--delete", "-m"} & words) and sum(not a.startswith("-") for a in after) == 1
    if sub == "hash-object":                   # writes the object only with -w
        return "-w" not in words
    if words & GIT_WRITE_FLAGS.get(sub, set()):
        return False
    if sub not in GIT_READ_FORMS:
        return False
    if not after:
        return sub in GIT_BARE_READS
    return bool(GIT_READ_FORMS[sub] & words)


def git_parse(rest):
    """Read the words after `git` the way git 2.43's handle_options() does.
    Returns (chdirs, git_dir, work_tree, sub, after, unknown): every `-C` value
    in order, the last `--git-dir` and `--work-tree`, the subcommand (None when
    no subcommand runs) with the words after it, and the first word before the
    subcommand that is not a global option this guard knows (else None)."""
    chdirs, gd, wt, i = [], None, None, 0
    while i < len(rest):
        a = rest[i]
        if not a.startswith("-"):
            return chdirs, gd, wt, a, rest[i + 1:], None
        if a in GIT_AS_COMMAND:
            return chdirs, gd, wt, GIT_AS_COMMAND[a], rest[i + 1:], None
        name, eq, val = a.partition("=")
        if a in GIT_GLOBAL_EXIT or (eq and name in GIT_GLOBAL_EXIT_EQ):
            return chdirs, gd, wt, None, [], None
        if a in GIT_GLOBAL_FLAGS:
            i += 1
            continue
        if a in GIT_GLOBAL_ARG:
            if i + 1 == len(rest):                 # git refuses a missing value; nothing runs
                return chdirs, gd, wt, None, [], None
            name, val, i = a, rest[i + 1], i + 2
        elif eq and name in GIT_GLOBAL_EQ:
            i += 1
        else:
            return chdirs, gd, wt, None, [], a
        if name == "-C":
            chdirs.append(val)
        elif name == "--git-dir":
            gd = val
        elif name == "--work-tree":
            wt = val
    return chdirs, gd, wt, None, [], None


def resolve_from(target: str, base):
    """resolve() against a base that may itself be unresolvable (None): an
    absolute target still resolves, a relative one cannot be judged."""
    if base is None and not os.path.isabs(os.path.expanduser(target or "")):
        return None
    return resolve(target, base or "/")


def git_targets(rest, eff, env=None):
    """Yield (target, description) for a `git` command, given the words after
    `git` and the command's own `VAR=val` words. Each `-C` changes directory
    from the one before (`-C ""` is a no-op); a relative `--git-dir` or
    `--work-tree` resolves from the last `-C` wherever it stands among them
    (both measured on git 2.43.0); `GIT_DIR=` and `GIT_WORK_TREE=` stand in
    for them when they are absent, as in git."""
    chdirs, gd, wt, sub, after, unknown = git_parse(rest)
    if unknown is not None:
        yield UNKNOWN_OPTION, ("git", unknown)
        return
    env = env or {}
    gd = gd if gd is not None else env.get("GIT_DIR")
    wt = wt if wt is not None else env.get("GIT_WORK_TREE")
    if sub not in GIT_WRITE or git_is_read(sub, after):
        return
    d = eff
    for c in chdirs:
        if c:
            d = resolve_from(c, d)
    yield d, "a mutating git subcommand"
    for opt, p in (("--git-dir", gd), ("--work-tree", wt)):
        if p is not None:
            yield resolve_from(p, d), f"a mutating git subcommand (its {opt})"


def unwrap(seg, eff):
    """Strip leading `VAR=val` words and PREFIXES words, with their options.
    Returns (command words, directory, assignments, unknown): the command
    that actually runs (empty when none does), the directory it runs in
    (moved by `env -C`, `sudo -D`), the `VAR=val` words before it, and
    (prefix, option) for the first option a prefix is not known to take."""
    env, i = {}, 0
    while True:
        while i < len(seg) and ASSIGN.match(seg[i]):
            k, _, v = seg[i].partition("=")
            env[k] = v
            i += 1
        if i == len(seg):
            return [], eff, env, None
        base = os.path.basename(seg[i])
        if base not in PREFIXES:
            return seg[i:], eff, env, None
        flags, takes, eqs, cds, stops = PREFIXES[base]
        i += 1
        while i < len(seg) and seg[i].startswith("-"):
            a = seg[i]
            name, eq, val = a.partition("=")
            if a == "--":
                i += 1
                break
            if a in stops:
                return [], eff, env, None
            if a in flags or (base == "nice" and re.fullmatch(r"-\d+", a)):
                i += 1
            elif a in takes:
                if i + 1 == len(seg):
                    return [], eff, env, None
                if a in cds:
                    eff = resolve_from(seg[i + 1], eff)
                i += 2
            elif eq and name in eqs:
                if name in cds:
                    eff = resolve_from(val, eff)
                i += 1
            elif not a.startswith("--") and len(a) > 2 and a[:2] in takes:
                if a[:2] in cds:                   # an attached value: -n1, -I{}, -D/dir
                    eff = resolve_from(a[2:], eff)
                i += 1
            elif not a.startswith("--") and len(a) > 2 and all("-" + c in flags for c in a[1:]):
                i += 1                             # a cluster of flags: -0r
            else:
                return [], eff, env, (base, a)
        if base == "timeout":                      # its duration
            if i == len(seg):
                return [], eff, env, None
            i += 1


def seg_targets(seg, eff):
    """Yield (target, description) for every write one simple command does."""
    core, eff, env, unknown = unwrap(seg, eff)
    if unknown is not None:
        yield UNKNOWN_OPTION, unknown
        return
    if not core:
        return
    base = os.path.basename(core[0])
    args = [a for a in core[1:] if not a.startswith("-")]
    if base in WRITE_CMDS:
        for a in args:
            yield resolve_from(a, eff), WRITE_CMDS[base]
    elif base in BOTH_ENDS_CMDS:
        for a in args:
            yield resolve_from(a, eff), BOTH_ENDS_CMDS[base]
    elif base in DEST_LAST_CMDS and args:
        yield resolve_from(args[-1], eff), DEST_LAST_CMDS[base]
    elif base in ("sed", "perl") and any(a.startswith("-") and "i" in a for a in core[1:4]):
        for a in args:                             # the expression is not a file
            r = resolve_from(a, eff)
            if r and os.path.exists(r):
                yield r, f"{base} -i"
    elif base == "git":
        yield from git_targets(core[1:], eff, env)


def strip_heredocs(cmd: str) -> str:
    """A heredoc body is DATA, not command."""
    prev = None
    while prev != cmd:
        prev, cmd = cmd, HEREDOC.sub("<<STRIPPED", cmd)
    return cmd


def join_continuations(command):
    """Join the lines a backslash continues, as bash does: an odd run of
    backslashes before a newline loses its last backslash and the newline."""
    return CONTINUATION.sub(r"\1", command)


def body_end(command, pos, delim):
    """The index of the newline after the line that ends a heredoc body
    starting at pos (len(command) when that line is the last), or -1 when no
    line ends it. A line ends it when, stripped of ALL leading and trailing
    whitespace, it equals the delimiter: looser than bash, so the body never
    runs past the line where bash ends it."""
    n = len(command)
    while True:
        e = command.find("\n", pos)
        e = n if e < 0 else e
        if command[pos:e].strip() == delim:
            return e
        if e == n:
            return -1
        pos = e + 1


def strip_bodies(command):
    """A heredoc body is DATA, not command. Drop each body with its
    terminator line, and keep the rest of the marker's own line, which is
    judged (`cat <<EOF > f`). Quotes and comments are followed, so a `<<`
    inside them is no marker. A marker this reader cannot parse, an unquoted
    `((` or `$[` (arithmetic, where `<<` is a shift), a body with no
    terminator line, or a newline inside quotes after a marker ends the
    stripping: the rest of the text is judged as it stands."""
    out, start, pending, quote, i, n = [], 0, [], None, 0, len(command)
    while i < n:
        c = command[i]
        if quote:
            if c == "\n" and pending:
                break
            if quote == '"' and c == "\\":
                i += 1
            elif c == quote:
                quote = None
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or command[i - 1] in " \t\n;&|()<>"):
            e = command.find("\n", i)              # a comment runs to the line's end
            if e < 0:
                break
            i = e
            continue
        elif command.startswith("((", i) or command.startswith("$[", i):
            break                                  # arithmetic: its `<<` is a shift
        elif (command.startswith("<<", i) and not command.startswith("<<<", i)
              and (i == 0 or command[i - 1] != "<")):
            m = HEREDOC_MARK.match(command, i)
            if not m:
                break
            pending.append(m.group(2) or m.group(3) or m.group(4))
            i = m.end()
            continue
        elif c == "\n" and pending:                # the bodies start on the next line
            end = i
            for delim in pending:
                end = body_end(command, end + 1, delim)
                if end < 0:
                    break
            if end < 0:
                break
            out.append(command[start:i])
            start = i = end
            pending = []
            continue
        i += 1
    return "".join(out) + command[start:]


def readings(command: str):
    """The texts a Bash command is judged as; a write that any of them finds
    is refused. First the original reading (strip_heredocs), kept so that
    this reader only ever refuses more. Then guard_domains.py's two: the
    continued lines joined before the bodies are dropped and after. When
    those two differ, the joined text with no body dropped is judged too."""
    two = [strip_bodies(join_continuations(command)),
           join_continuations(strip_bodies(command))]
    out = [strip_heredocs(command)] + two
    if two[0] != two[1]:
        out.append(join_continuations(command))
    return out


def inside(path: str, root: str) -> bool:
    return path == root or path.startswith(root + os.sep)


def resolve(target: str, cwd: str):
    """Absolute, real path of a target -- or None if it cannot be judged."""
    if not target or target.startswith("-") or "$" in target:
        return None
    t = os.path.expanduser(target)
    return os.path.realpath(t if os.path.isabs(t) else os.path.join(cwd, t))


def tokens(cmd: str):
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        return list(lex)
    except ValueError:
        return cmd.split()


def targets(cmd: str, cwd: str):
    """Yield (absolute target, description) for every write this command
    performs, following `cd`/`pushd` anywhere in the chain and subshells."""
    for m in re.finditer(r"\bof=([^\s;|&()]+)", cmd):          # dd of=PATH
        yield resolve(m.group(1), cwd), "dd"
    toks = tokens(cmd)
    eff, stack, seg = cwd, [], []

    def flush(seg, eff):
        if not seg:
            return eff
        base = os.path.basename(seg[0])
        args = [a for a in seg[1:] if not a.startswith("-")]
        if base in ("cd", "pushd"):
            dest = os.path.expanduser(args[0]) if args else os.path.expanduser("~")
            if "$" not in dest:
                return os.path.realpath(dest if os.path.isabs(dest) else os.path.join(eff, dest))
            return eff
        return eff

    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        if t == "(":
            stack.append(eff); seg = []; i += 1; continue
        if t == ")":
            eff = flush(seg, eff); seg = []
            eff = stack.pop() if stack else eff
            i += 1; continue
        if t in SEPARATORS:
            eff = flush(seg, eff); seg = []; i += 1; continue
        if t in REDIRECTS:
            if i + 1 < n and not toks[i + 1].startswith("&"):
                yield resolve(toks[i + 1], eff), "a redirection"
                i += 2; continue
            i += 1; continue
        if t.startswith(">") or t.startswith("<"):            # >&, <, <<, 2>&1 pieces
            i += 1; continue
        seg.append(t)
        # judge write commands as their arguments arrive, against the CURRENT eff
        i += 1
        if i == n or toks[i] in SEPARATORS or toks[i] in ("(", ")") or toks[i] in REDIRECTS:
            yield from seg_targets(seg, eff)
    # (a trailing segment is judged by the loop above on its last token)


def board_lines():
    try:
        with open(BOARD, encoding="utf-8", errors="replace") as f:
            return f.read().split("\n")
    except OSError:
        return []


SEP_ROW = re.compile(r"^\|\s*:?-{3,}")
CLAIM_STATE = re.compile(r"^[\s*_`]*CLAIMED\b")


def cells(row: str):
    """A table row's cells: split on `|` outside backtick code spans, `\\|`
    kept as text. A run of N backticks opens a span that only a run of
    exactly N closes, as in CommonMark; an unclosed span runs to the row's
    end, so a cell after it can only read as unclaimed (fails closed)."""
    s, out, cur, span, i = row.strip(), [], [], 0, 0
    while i < len(s):
        ch = s[i]
        if ch == "`":
            j = i
            while j < len(s) and s[j] == "`":
                j += 1
            span = (j - i) if span == 0 else (0 if j - i == span else span)
            cur.append(s[i:j])
            i = j
            continue
        if ch == "\\" and s[i + 1:i + 2] == "|":
            cur.append("|")
            i += 2
            continue
        if ch == "|" and span == 0:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    if out and not out[0].strip():
        out = out[1:]
    if out and not out[-1].strip():
        out = out[:-1]
    return [c.strip() for c in out]


def claimed(name: str, lines) -> bool:
    """True only when a table whose header names both `Repository` and
    `State` has a row whose Repository cell is exactly `name` in backticks
    and whose State cell OPENS with CLAIMED (emphasis and backticks aside):
    the Legend's `CLAIMED sN`, written by orchestrate §5 step 3. The word
    anywhere else in a row -- a Notes cell, a *Before:* history, an
    in-flight row -- is prose, not a claim. Measured 2026-12-15 (c469728):
    the old test, CLAIMED anywhere in a `|` row naming the repository, read
    `nitpick-fuzz`'s T1 history ("*Before:* `CLAIMED orchestrator`") as a
    live claim, and `nitpick-regex` and `nitpick-tui`, both unclaimed, by
    prose in other repositories' rows (the boards at b0509a7, 77de458,
    c469728, e0f73dc, 4e353df and 8fe4d6b, each)."""
    tag = f"`{name}`"
    repo_i = state_i = None
    for k, l in enumerate(lines):
        if not l.startswith("|"):
            repo_i = state_i = None                # a table ends at its first non-row line
            continue
        if SEP_ROW.match(l):
            continue
        if k + 1 < len(lines) and SEP_ROW.match(lines[k + 1]):
            hdr = cells(l)                         # a header row: where are the two columns?
            repo_i = hdr.index("Repository") if "Repository" in hdr else None
            state_i = hdr.index("State") if "State" in hdr else None
            continue
        if repo_i is None or state_i is None:
            continue
        c = cells(l)
        if len(c) > max(repo_i, state_i) and c[repo_i] == tag and CLAIM_STATE.match(c[state_i]):
            return True
    return False


def writer_value(lines):
    """The lock's value: the FIRST backticked token on the `Workbench writer:`
    line, or its first word when it has none. Only that token is the lock; the
    prose after it is history. Measured 2026-09-26: the live line said `none`
    seven times and carried two session ids in its prose, and the old test --
    `none` anywhere, or the id anywhere -- let every session through."""
    for l in lines:
        if l.startswith("**Workbench writer:**"):
            rest = l[len("**Workbench writer:**"):].strip()
            m = re.match(r"`([^`]*)`", rest)
            if m:
                return m.group(1).strip()
            return rest.split()[0] if rest else ""
    return None


def writer_allows(session_id: str, lines) -> bool:
    val = writer_value(lines)
    if val is None:
        return True                                # no writer line: not enforced
    if val == "none":
        return True
    return bool(session_id) and session_id == val


def repo_of(path: str):
    """(workbench, repo-name-or-None) if the path is under a workbench."""
    for wb in WORKBENCHES:
        if inside(path, wb):
            rel = os.path.relpath(path, wb)
            name = rel.split(os.sep)[0] if rel != "." else None
            if name and os.path.exists(os.path.join(wb, name, ".git")):
                return wb, name
            return wb, None
    return None


def compiler_worktree(target: str):
    """Return the root if the nearest .git links to a compiler worktree.

    Start at the target itself for directory writes and git -C. Missing
    components (new files) and non-directories (existing files) lead to
    the parent. Once a marker is found, errors propagate to main()'s deny.
    """
    root = target
    while True:
        marker = os.path.join(root, ".git")
        try:
            mode = os.lstat(marker).st_mode
        except (FileNotFoundError, NotADirectoryError):
            parent = os.path.dirname(root)
            if parent == root:
                return None
            root = parent
            continue
        break

    if stat.S_ISLNK(mode):
        mode = os.stat(marker).st_mode             # a dangling marker is unreadable
    if stat.S_ISDIR(mode):
        return None                               # a separate repository
    if not stat.S_ISREG(mode):
        raise ValueError("cannot read a non-regular .git file")

    # A gitfile holds one path. Bound the read and never quote its contents.
    with open(marker, encoding="utf-8") as f:
        text = f.read(GITFILE_LIMIT + 1)
    key, _, value = text.partition(":")
    gitdir = value.lstrip(" \t").rstrip("\r\n")
    if len(text) > GITFILE_LIMIT or key != "gitdir" or not gitdir or "\n" in gitdir or "\0" in gitdir:
        raise ValueError("cannot parse .git file")
    path = os.path.realpath(os.path.join(root, gitdir))
    worktrees = os.path.realpath(os.path.join(COMPILER, ".git", "worktrees"))
    return root if inside(path, worktrees) else None


def judge(target, what, project, session_id, lines):
    """None, or (rule, reason) for a target this session may not write."""
    if target is UNKNOWN_OPTION:
        cmd, opt = what
        return "unknown-option", (
            f"Refused: `{cmd} {opt} …`. `{opt}` is not an option of `{cmd}` "
            "as this guard knows them (git's global options measured on git "
            "2.43.0; the prefix words' from their manuals), so the guard cannot "
            "tell which word is the command or which directory it writes, and a "
            "command it cannot read is refused rather than waved through "
            "(unknown options fail closed: top_14's rulings of 2026-12-15). If "
            f"`{opt}` belongs to the command after `{cmd}`, put it after that "
            "command (`git -C <dir> log --flag`). If "
            f"`{cmd}` really takes it, add it to GIT_GLOBAL_FLAGS/GIT_GLOBAL_ARG "
            "or PREFIXES in tools/guard_compiler_tree.py, with a block-and-allow "
            "twin in tools/test_guard.py.")
    if target is None:
        return None
    if inside(target, COMPILER):
        return "compiler", (
            f"Refused: {what} targeting the compiler tree at {COMPILER}, from a "
            "session outside it. The compiler is READ-ONLY from a library or "
            "application session -- it runs verification and parity passes "
            "measured in hours, and editing a tree while a harness runs on it "
            "invalidates the run. Reading, grepping and listing it are fine. If "
            "the compiler genuinely needs a change, record it as an O-N open "
            "question and raise it; do not make the edit.\n\n"
            "Do not reach for an interpreter to do the same write. A heredoc "
            "like `python3 - <<PY` ... open(path,'w') ... PY cannot be "
            "classified from the command text, so it is NOT refused -- that is "
            "a KNOWN LIMIT of this guard, not permission. It is the first thing "
            "anyone finds after this message and it does not feel like evasion, "
            "which is exactly why it is named here rather than only in this "
            "file's docstring. This harness also ships a standing instruction "
            "preferring heredocs and `sed` over Write/Edit, so the unjudged "
            "form is the one you will reach for by default; prefer Write or "
            "Edit here, which this guard can actually see. And note what the "
            "backstop is NOT: nothing in this workbench reports the write "
            "afterwards. The refusal you are reading is the only mechanism "
            "watching, so going around it leaves a harness run of several hours "
            "invalidated with no record of what did it.")
    hit = repo_of(target)
    if not hit:
        return None
    wb, name = hit
    if name:
        repo = os.path.join(wb, name)
        if inside(project, repo) or claimed(name, lines):
            return None
        return "claim", (
            f"Refused: {what} into `{name}`, which no stream has claimed on "
            "BOARD.md. One writer per repository (W-7): the orchestrator claims a "
            "repository on the board before anyone writes to it. If you are "
            "working in this repository by hand, start the session inside it.")
    if target == BOARD or writer_allows(session_id, lines):
        return None                            # the board is the lock itself
    return "writer", (
        f"Refused: {what} into the workbench, and BOARD.md names another "
        f"session as the workbench's writer (this session is "
        f"{session_id or 'unknown'}). One writer here (W-16). If that session "
        "is gone, take the lock: set the `Workbench writer:` line to this "
        "session's id -- the board itself is always writable -- and record "
        "the takeover in RECORD.md.")


# --- failing closed (2026-12-26, finding C2 job 3) --------------------------
# A guard that prints nothing lets the call through, so a crash, or input it
# could not read, used to be an allow. Each now gives a deny whose reason says
# the guard failed. The reason never carries the input beyond the tool name:
# Python writes a value into an error message inside quotes, and every quoted
# span is masked before the message is shown.
QUOTED_VALUE = re.compile(r"""(?<![A-Za-z0-9])(?:'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")(?![A-Za-z0-9])""")
TOOL_NAME_FORM = re.compile(r"[A-Za-z0-9_.:-]{1,80}")


def fail_closed(what, exc=None):
    """The reason for a refusal that comes from this guard failing."""
    me = os.path.abspath(__file__)
    text = f"Refused (fail-closed): the guard {me} {what}"
    if exc is not None:
        site = ""
        for frame in reversed(traceback.extract_tb(exc.__traceback__)):
            if os.path.abspath(frame.filename) == me:
                site = f" at line {frame.lineno} in {frame.name}()"
                break
        message = QUOTED_VALUE.sub("'…'", str(exc))
        if len(message) > 200:
            message = message[:200] + "…"
        text += f": {type(exc).__name__}{site}: {message}"
    return (text + ". This refusal is the guard failing, not one of its rules: a "
            "guard that cannot judge a call refuses it rather than let it through. "
            "Report this text to whoever keeps the guard; do not work around it.")


def tool_name_of(data):
    """The input's tool name: the one part of the input a fail-closed reason
    may carry, and only when it has a tool name's form."""
    tool = data.get("tool_name")
    return tool if isinstance(tool, str) and TOOL_NAME_FORM.fullmatch(tool) else "unnamed"


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}}))


def main() -> int:
    """Read the hook input and judge it; FAIL CLOSED on anything else."""
    try:
        raw = sys.stdin.read()
    except Exception as exc:
        deny(fail_closed("could not read its hook input", exc))
        return 0
    if not raw.strip():
        deny(fail_closed("got an empty hook input"))
        return 0
    try:
        data = json.loads(raw)
    except Exception as exc:
        deny(fail_closed("could not read its hook input as JSON", exc))
        return 0
    if not isinstance(data, dict):
        deny(fail_closed(f"got a hook input that is JSON but not an object "
                         f"(a {type(data).__name__})"))
        return 0
    try:
        return judge_call(data)
    except Exception as exc:
        deny(fail_closed(f"raised an error while judging this call (tool "
                         f"{tool_name_of(data)})", exc))
        return 0


def call_targets(tool, ti, cwd):
    """Yield the resolved writes from every reading of this call."""
    if tool == "Bash":
        for text in readings(ti.get("command") or ""):
            yield from targets(text.replace("\n", " ; "), cwd)
    else:
        path = ti.get("file_path") or ti.get("notebook_path") or ""
        yield resolve(path, cwd), "a direct write"


def judge_call(data) -> int:
    """Judge one PreToolUse input, a JSON object: print a deny, or nothing."""
    tool = data.get("tool_name")
    if tool not in ("Bash", "Write", "Edit", "NotebookEdit"):
        return 0
    cwd = os.path.realpath(data.get("cwd") or os.getcwd())
    project = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    if inside(project, COMPILER):
        return 0                                   # a compiler session may write
    session_id = str(data.get("session_id") or "")
    ti = data.get("tool_input") or {}
    lines = board_lines()

    # Keep the original first refusal, even across multiple targets and
    # readings. Only inspect .git for a call that would otherwise pass.
    pending = {}
    for target, what in call_targets(tool, ti, cwd):
        verdict = judge(target, what, project, session_id, lines)
        if verdict:
            deny(verdict[1])
            return 0
        if target is not None:
            pending.setdefault(target, what)

    for target, what in pending.items():
        root = compiler_worktree(target)
        if not root:
            continue
        # The project may itself be a separate checkout nested under root.
        if inside(project, root) and compiler_worktree(project) == root:
            continue
        deny(f"Refused: {what} targeting the compiler worktree at {root}. "
             "This worktree is read-only for this session. Reading, "
             "grepping and listing it are fine.")
        break
    return 0


if __name__ == "__main__":
    sys.exit(main())
