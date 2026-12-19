"""Publish a single output snapshot on top of the output-free history."""
import subprocess as sp
import sys


def git(*args, data=None):
    return sp.check_output(["git", *args], input=data)


def oid(*args, data=None):
    return git(*args, data=data).decode("ascii").strip()


def split_tree(tree):
    entries = git("ls-tree", "-z", tree).split(b"\0")[:-1]
    keep = [e for e in entries if e.split(b"\t", 1)[1] != b"output"]
    if len(keep) == len(entries):
        return tree
    return oid("mktree", "-z", data=b"".join(e + b"\0" for e in keep))


def rewrite(commit, parents, *, daily=False):
    raw = git("cat-file", "commit", commit)
    headers, body = raw.split(b"\n\n", 1)
    lines = headers.split(b"\n")
    tree = lines[0].split()[1].decode()
    clean = split_tree(tree)
    out = [b"tree " + clean.encode()]
    for line in lines[1:]:
        if line.startswith(b"parent "):
            parent = line[7:].decode()
            out.append(b"parent " + parents.get(parent, parent).encode())
        else:
            out.append(line)
    if out == lines:
        return commit
    if any(line.startswith((b"gpgsig ", b"gpgsig-sha256 ", b"mergetag ")) for line in out):
        if daily:
            raise RuntimeError("Signed change requires manual review")
        # A signature cannot attest to a different tree or parent.
        filtered = []
        skip = False
        for line in out:
            if not line.startswith(b" "):
                skip = line.startswith((b"gpgsig ", b"gpgsig-sha256 ", b"mergetag "))
            if not skip:
                filtered.append(line)
        out = filtered
    return oid("hash-object", "-t", "commit", "-w", "--stdin",
               data=b"\n".join(out) + b"\n\n" + body)


MESSAGE = "Generated output snapshot"


def publish():
    head = oid("rev-parse", "HEAD")
    tree = oid("write-tree")
    if oid("cat-file", "-t", tree + ":output") != "tree":
        raise RuntimeError("Missing generated output")
    # Keep later human edits, dropping only the prior snapshot commit.
    current = head
    later = []
    for _ in range(30):
        parts = oid("rev-list", "-1", "--parents", current).split()
        if len(parts) != 2:
            raise RuntimeError("Merge or shallow boundary: review before publishing")
        parent = parts[1]
        if (git("show", "-s", "--format=%B", current).strip() == MESSAGE.encode()
                and split_tree(oid("rev-parse", current + "^{tree}")) == oid("rev-parse", parent + "^{tree}")
                and not git("ls-tree", parent, "output")):
            break
        later.append(current)
        current = parent
    else:
        raise RuntimeError("Snapshot boundary not found")
    mapping = {current: parent}
    for commit in reversed(later):
        parent = rewrite(commit, mapping, daily=True)
        mapping[commit] = parent
    clean = split_tree(tree)
    if clean != oid("rev-parse", parent + "^{tree}"):
        parent = oid("commit-tree", clean, "-p", parent, "-m", "Update financial data and indexes")
    tip = oid("commit-tree", tree, "-p", parent, "-m", MESSAGE)
    if oid("rev-parse", tip + "^{tree}") != tree or git("ls-tree", parent, "output"):
        raise RuntimeError("Snapshot verification failed")
    git("push", "--force-with-lease=refs/heads/master:" + head,
        "origin", tip + ":refs/heads/master")
    print("Published", tip)


if __name__ == "__main__":
    if sys.argv[1:] != ["--publish"]:
        raise SystemExit("Use --publish from the scheduled master checkout")
    publish()
