#!/usr/bin/env python3
"""A deterministic listing of a directory tree (or one file), as JSON.

Used on both sides of a transfer (this machine and a pod) so that "the copy is complete" is one
equality of digests. Standard library only.

    listing.py PATH [--sha256] [--follow] [--exclude PATTERN]...

Output: {"exists": bool, "files": n, "bytes": b, "digest": hex}
The digest is the sha256 of the sorted lines "relative/path<TAB>kind<TAB>size[<TAB>sha256]".
A symbolic link is listed as a link with its target, and not followed, unless --follow is
given: then a link is listed as the file or directory it points to (for trees such as a
model cache, whose files are links into a shared store). PATTERN is an fnmatch
pattern tested against every path component and against the relative path. The transfer's own
state file is never listed.
"""
import argparse
import fnmatch
import hashlib
import json
import os
import sys

STATE = ".batch-transfer.json"


def excluded(rel, patterns):
    """As rsync --exclude: a pattern with a leading '/' is anchored at the root (it matches the
    path or one of its leading directories); any other pattern matches the path or any
    component of it."""
    parts = rel.split("/")
    for p in patterns:
        if p.startswith("/"):
            a = p.lstrip("/")
            if any(fnmatch.fnmatch("/".join(parts[: i + 1]), a) for i in range(len(parts))):
                return True
        elif fnmatch.fnmatch(rel, p) or any(fnmatch.fnmatch(c, p) for c in parts):
            return True
    return False


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def entries(root, patterns, content, follow=False):
    if os.path.isfile(root) and (follow or not os.path.islink(root)):
        size = os.path.getsize(root)
        yield os.path.basename(root), "file", size, (sha256(root) if content else None)
        return
    for base, dirs, files in os.walk(root, followlinks=follow):
        rel_base = os.path.relpath(base, root)
        rel_base = "" if rel_base == "." else rel_base.replace(os.sep, "/") + "/"
        for d in list(dirs):
            rel = rel_base + d
            if excluded(rel, patterns):
                dirs.remove(d)
            elif not follow and os.path.islink(os.path.join(base, d)):
                dirs.remove(d)
                yield rel, "link:" + os.readlink(os.path.join(base, d)), 0, None
        for f in files:
            rel = rel_base + f
            if f == STATE or excluded(rel, patterns):
                continue
            full = os.path.join(base, f)
            if os.path.islink(full) and not follow:
                yield rel, "link:" + os.readlink(full), 0, None
            else:
                yield rel, "file", os.path.getsize(full), (sha256(full) if content else None)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--sha256", action="store_true", help="hash file contents too (slow on large trees)")
    ap.add_argument("--follow", action="store_true", help="list links as what they point to")
    ap.add_argument("--exclude", action="append", default=[])
    args = ap.parse_args(argv)
    if not os.path.lexists(args.path):
        print(json.dumps({"exists": False, "files": 0, "bytes": 0, "digest": ""}))
        return 0
    lines, n, total = [], 0, 0
    for rel, kind, size, digest in entries(args.path, args.exclude, args.sha256, args.follow):
        lines.append("\t".join([rel, kind, str(size)] + ([digest] if digest else [])))
        n += 1
        total += size
    h = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()
    print(json.dumps({"exists": True, "files": n, "bytes": total, "digest": h}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
