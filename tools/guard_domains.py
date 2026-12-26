#!/usr/bin/env python3
"""PreToolUse guard: keep the Team and Workspace domains from writing into each other.

  ~/Team       -- sessions on the team account
  ~/Workspace  -- sessions on the individual account

A session whose project directory (CLAUDE_PROJECT_DIR, falling back to the
hook's cwd) lies in one domain may READ the other freely but may not WRITE to
it. A session outside both domains is not judged. The rule is symmetric, so
the same script can be wired into either side's settings, or into the shared
~/.claude/settings.json to cover both at once.

A write is judged by its TARGET, never by whether the command text mentions
the other domain: `cat ~/Workspace/x > notes.md` is a read and is allowed.

The command reader, by the author's yes of 2026-12-25 (finding C), is ported
from the workbench's other guard, tools/guard_compiler_tree.py. It is copied,
not imported: Team/CONFIG holds this file alone.
- Prefix words run the command after them, so they are stripped with their
  options and the command after them is judged: command, env, sudo, nice,
  nohup, exec, time, timeout, xargs, stdbuf, setsid. `env -C` and `sudo -D`
  change the directory the command runs in.
- `NAME=value` words before a command are kept: GIT_DIR and GIT_WORK_TREE
  are judged as git targets when --git-dir and --work-tree are absent.
- git's global options are read as git reads them. Every option that takes a
  value consumes it, each -C moves from the one before, and --git-dir and
  --work-tree are judged as targets.
- git's write subcommands include branch -D, update-ref, symbolic-ref and the
  rest, while their read forms (`branch`, `branch -a`, `notes list` ...) stay
  reads. The first word after the subcommand decides a read form.
- `(` and `)` separate commands, and a `cd` inside a subshell ends with it.
An option the reader does not know, before git's subcommand or inside a
prefix word, means it cannot tell which word is the command. Such a command
is refused when some word of it, or the directory it runs in, points into
the other domain, and is not judged otherwise (the author's choice (b)). So
nothing new is refused inside a session's own domain.

Known limits: an interpreter heredoc that writes (`python3 - <<PY`) and a
target holding an unexpanded variable (`"$DIR/x"`) cannot be classified from
the command text and are not judged. Nor is a command an interpreter runs
(`bash -c`, `sh -c`, `eval`, `python3 -c`, a script, `find -exec`), the words
`xargs` reads from its input, or a GIT_DIR exported by an earlier statement
(`export GIT_DIR=...; git commit`). A quoted or escaped `(` or `)` is read as
a subshell mark.

One exception, by the author's yes of 2026-12-25: a Workspace session may
run exactly `git -C <home>/Team/REPOS/<repo> push origin <sha>:refs/heads/main`,
with the home folder written out in full, an existing folder whose name is
letters, digits and `._-`, and a 40-character lowercase hex sha. It is
matched by tokens: no flags, no other refspec, no other verb, nothing
chained. Everything else is judged as before, and the Team side's
decisions do not change.

Reads the PreToolUse JSON on stdin. Prints a deny decision, or nothing.
"""
import json, os, re, shlex, sys

HOME = os.path.expanduser("~")
DOMAINS = {
    "Team": os.path.realpath(os.path.join(HOME, "Team")),
    "Workspace": os.path.realpath(os.path.join(HOME, "Workspace")),
}

WRITE_CMDS = {"rm", "rmdir", "unlink", "shred", "tee", "truncate", "mkdir",
              "touch", "chmod", "chown", "chgrp", "patch", "mv"}
DEST_LAST_CMDS = {"cp", "install", "rsync", "ln"}
# git's write subcommands: the other guard's GIT_WRITE, plus `clone`, which
# this guard judged before the port. Each can write a ref, the index, the
# object store or the work tree.
GIT_WRITE = {
    "add", "commit", "checkout", "switch", "restore", "reset", "revert",
    "merge", "rebase", "cherry-pick", "push", "pull", "fetch", "stash",
    "clean", "rm", "mv", "apply", "am", "init", "gc", "prune", "worktree",
    "tag", "remote", "config", "clone",
    "branch", "update-ref", "notes", "submodule", "symbolic-ref",
    "update-index", "reflog", "replace", "sparse-checkout", "read-tree",
    "checkout-index", "mktag", "mktree", "fast-import", "repack", "pack-refs",
    "maintenance", "bisect", "filter-branch", "commit-graph",
    "multi-pack-index", "prune-packed", "commit-tree", "write-tree",
    "hash-object", "merge-file", "rerere", "unpack-objects", "index-pack",
}
# The read forms of those subcommands, decided by the FIRST word after the
# subcommand, as this guard decided them before the port. (The other guard
# takes any later word, which would read `git remote add show <url>` as a
# read.) Anything not named here stays a write.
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
# Bare `git tag` and `git remote` LIST. Bare `git stash` CREATES one.
GIT_BARE_READS = {"tag", "remote", "branch", "notes", "submodule", "reflog", "replace"}
# git's GLOBAL options, the words between `git` and its subcommand, as the
# other guard measured them on git 2.43.0.
GIT_GLOBAL_FLAGS = {
    "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--bare",
    "--literal-pathspecs", "--no-literal-pathspecs", "--glob-pathspecs",
    "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks",
    "--no-lazy-fetch", "--no-advice",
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
# The target yielded for a command this reader cannot read.
UNKNOWN_OPTION = object()
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# PREFIX WORDS run the command after them. Per prefix: (flags, options taking
# the next word, long options taking `=value`, options that change directory,
# options after which no command runs). An option not named is unknown.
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
    # new in this guard (neither guard knew them), from this machine's --help
    "stdbuf": (set(), {"-i", "-o", "-e", "--input", "--output", "--error"},
               {"--input", "--output", "--error"}, set(), {"-h", "--help", "-V", "--version"}),
    "setsid": ({"-c", "--ctty", "-f", "--fork", "-w", "--wait"}, set(), set(), set(),
               {"-h", "--help", "-V", "--version"}),
}
SEPARATORS = {";", "&&", "||", "|", "&", "\n"}
SUBSHELL_PUNCT = ";&|()"
REDIRECT = re.compile(r"^(?:\d|&)?>>?(.*)$")

# The push exception's alphabet: a command holding any other character (a
# separator, a quote, `$`, a backtick, a newline, `=`, `+`, `~`) gets no exception.
PUSH_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ._/:-")
PUSH_REPO_NAME = re.compile(r"[A-Za-z0-9._-]+")
PUSH_SHA = re.compile(r"[0-9a-f]{40}")


def domain_of(path):
    # Judge the literal path AND where it resolves to: Workspace/TMP is a
    # symlink out of the tree, and a symlink in could point back across.
    for candidate in (os.path.normpath(path), os.path.realpath(path)):
        for name, root in DOMAINS.items():
            if candidate == root or candidate.startswith(root + os.sep):
                return name
    return None


def resolve(target, cwd):
    if "$" in target or "`" in target:
        return None
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(target)))


def resolve_from(target, base):
    """resolve() against a base that may itself be unresolvable (None): an
    absolute target still resolves, a relative one cannot be judged."""
    if base is None and not os.path.isabs(os.path.expanduser(target or "")):
        return None
    return resolve(target, base or "/")


def segments(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    seg = []
    for tok in lexer:
        if tok in SEPARATORS or set(tok) <= set(";&|"):
            if seg:
                yield seg
            seg = []
        else:
            seg.append(tok)
    if seg:
        yield seg


def pieces(command):
    """As segments(), but `(` and `)` separate commands too, and each is
    yielded itself, so that a subshell's `cd` can end with it."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=SUBSHELL_PUNCT)
    lexer.whitespace_split = True
    lexer.commenters = ""
    seg = []
    for tok in lexer:
        if tok in SEPARATORS or set(tok) <= set(SUBSHELL_PUNCT):
            if seg:
                yield seg
            seg = []
            for ch in tok:
                if ch in "()":
                    yield ch
        else:
            seg.append(tok)
    if seg:
        yield seg


def git_is_read(sub, after):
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
    return after[0].split("=")[0] in GIT_READ_FORMS[sub]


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


def git_targets(rest, eff, env):
    """Yield (target, what) for a `git` command, given the words after `git`,
    the directory it runs in and the command's own `NAME=value` words. Each
    `-C` moves from the one before (`-C ""` is a no-op); --git-dir and
    --work-tree resolve from the last -C; GIT_DIR= and GIT_WORK_TREE= stand
    in for them when they are absent, as in git."""
    chdirs, gd, wt, sub, after, unknown = git_parse(rest)
    if unknown is not None:
        yield UNKNOWN_OPTION, ("git", unknown)
        return
    gd = gd if gd is not None else env.get("GIT_DIR")
    wt = wt if wt is not None else env.get("GIT_WORK_TREE")
    if sub not in GIT_WRITE or git_is_read(sub, after):
        return
    d = eff
    for c in chdirs:
        if c:
            d = resolve_from(c, d)
    if sub == "clone":
        dests = [a for a in after if not a.startswith("-")]
        if len(dests) >= 2:
            yield resolve_from(dests[-1], d), "git clone"
        return
    yield d, "git " + sub
    for opt, p in (("--git-dir", gd), ("--work-tree", wt)):
        if p is not None:
            yield resolve_from(p, d), f"git {sub} (its {opt})"


def unwrap(seg, eff):
    """Strip leading `NAME=value` words and PREFIXES words, with their options.
    Returns (command words, directory, assignments, unknown): the command
    that actually runs (empty when none does), the directory it runs in
    (moved by `env -C`, `sudo -D`), the `NAME=value` words before it, and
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


def word_paths(words, cwd, eff):
    """Every path an unreadable command could point at: the directories it
    runs in, and each word, the value after `=` in a word, an option's
    attached value (`-D/dir`) and the parts of a word holding spaces, each
    from the shell's directory and the command's."""
    out = [cwd, eff]
    for w in words:
        cands = [w] + w.split()
        if "=" in w:
            cands.append(w.split("=", 1)[1])
        if w.startswith("-") and not w.startswith("--") and len(w) > 2:
            cands.append(w[2:])
        for c in cands:
            out.append(resolve(c, cwd))
            out.append(resolve_from(c, eff))
    return out


def bash_targets(command, cwd):
    """Yield (path, what) for every path the command would write, and
    (UNKNOWN_OPTION, (command, option, paths)) for a command this reader
    cannot read."""
    try:
        parts = list(pieces(command))
    except ValueError:
        return
    stack = []
    for seg in parts:
        if seg == "(":
            stack.append(cwd)
            continue
        if seg == ")":
            cwd = stack.pop() if stack else cwd
            continue
        args = []
        it = iter(range(len(seg)))
        for i in it:
            m = REDIRECT.match(seg[i])
            if m and not seg[i].startswith("2>&"):
                dest = m.group(1) or (seg[i + 1] if i + 1 < len(seg) else "")
                if not m.group(1):
                    next(it, None)
                if dest and dest != "/dev/null" and not dest.startswith("&"):
                    yield resolve(dest, cwd), "a redirect"
            else:
                args.append(seg[i])
        core, eff, env, unknown = unwrap(args, cwd)
        if unknown is not None:
            yield UNKNOWN_OPTION, unknown + (word_paths(args, cwd, eff),)
            continue
        if not core:
            continue
        cmd, rest = os.path.basename(core[0]), core[1:]
        plain = [a for a in rest if not a.startswith("-")]
        if cmd == "cd":
            cwd = resolve(plain[0] if plain else HOME, cwd) or cwd
        elif cmd in WRITE_CMDS:
            for a in plain:
                yield resolve_from(a, eff), cmd
        elif cmd in DEST_LAST_CMDS and plain:
            yield resolve_from(plain[-1], eff), cmd
        elif cmd == "sed" and any(a.startswith("-i") or a == "--in-place" for a in rest):
            for a in plain[1:]:
                yield resolve_from(a, eff), "sed -i"
        elif cmd == "git":
            for target, what in git_targets(rest, eff, env):
                if target is UNKNOWN_OPTION:
                    what = what + (word_paths(args, cwd, eff),)
                yield target, what


def push_exception(command):
    """True only for exactly
    `git -C <home>/Team/REPOS/<repo> push origin <40-hex>:refs/heads/main`.

    The whole command is compared token by token, as segments() lexes it,
    never by a pattern over the raw text."""
    if not set(command) <= PUSH_CHARS:
        return False
    try:
        segs = list(segments(command))
    except ValueError:
        return False
    if len(segs) != 1 or len(segs[0]) != 6:
        return False
    git, dash_c, path, verb, remote, refspec = segs[0]
    if (git, dash_c, verb, remote) != ("git", "-C", "push", "origin"):
        return False
    prefix = os.path.join(HOME, "Team", "REPOS") + os.sep
    if not path.startswith(prefix):
        return False
    name = path[len(prefix):]
    if not PUSH_REPO_NAME.fullmatch(name) or name in (".", ".."):
        return False
    if not os.path.isdir(path):
        return False
    sha, colon, ref = refspec.partition(":")
    if not PUSH_SHA.fullmatch(sha) or colon != ":":
        return False
    if ref != "refs/heads/main":
        return False
    return True


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": reason}}))


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return
    cwd = data.get("cwd") or os.getcwd()
    home_domain = domain_of(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    if home_domain is None:
        return
    tool, inp = data.get("tool_name"), data.get("tool_input") or {}
    if tool in ("Write", "Edit", "NotebookEdit"):
        p = inp.get("file_path") or inp.get("notebook_path")
        targets = [(resolve(p, cwd), tool)] if p else []
    elif tool == "Bash":
        command = inp.get("command", "")
        if (home_domain == "Workspace" and isinstance(command, str)
                and push_exception(command)):
            return
        targets = list(bash_targets(command, cwd))
    else:
        return
    for path, what in targets:
        if path is UNKNOWN_OPTION:
            cmd, opt, paths = what
            hits = [p for p in paths if p and domain_of(p) not in (None, home_domain)]
            if hits:
                other = domain_of(hits[0])
                deny(f"Refused: `{cmd} {opt} …`. `{opt}` is not an option of "
                     f"`{cmd}` as this guard knows them, so it cannot tell "
                     f"which word is the command or where it writes, and the "
                     f"command points into the {other} domain ({hits[0]}). "
                     f"A command this guard cannot read is refused when it "
                     f"points into the other domain (the author's choice (b) "
                     f"of 2026-12-25). If `{opt}` belongs to the command after "
                     f"`{cmd}`, put it after that command. If `{cmd}` really "
                     f"takes it, add it to the tables in tools/guard_domains.py, "
                     f"with tests in tools/test_guard.py. This session belongs "
                     f"to the {home_domain} domain and may read {other} but "
                     f"never write to it.")
                return
            continue
        other = domain_of(path) if path else None
        if other and other != home_domain:
            reason = (f"Refused: {what} would write to {path}, inside the "
                      f"{other} domain ({DOMAINS[other]}). This session belongs "
                      f"to the {home_domain} domain and may read {other} but "
                      f"never write to it. Exchange files through git/GitHub "
                      f"or the other account's inbox under "
                      f"~/.local/share/diogenes/inbox/ (Diogenes' rule 9), or "
                      f"ask Randy to carry the change across.")
            deny(reason)
            return


if __name__ == "__main__":
    main()
