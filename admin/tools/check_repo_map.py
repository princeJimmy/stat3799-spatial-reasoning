"""Check the README map against files and directories tracked at a Git revision."""
import argparse
from pathlib import PurePosixPath
import re
import subprocess


def git(*args):
    return subprocess.check_output(["git", *args]).decode()


def read_map(markdown):
    section = markdown.split("## 仓库地图\n", 1)[1].split("\n## ", 1)[0]
    tree = section.split("```text\n", 1)[1].split("\n```", 1)[0]
    paths = {}
    parents = []
    for line in tree.splitlines():
        match = re.fullmatch(r"((?:│   |    )*)([├└]── )?([^ /]+)(/?)\s+\S.*", line)
        if not match:
            raise ValueError(f"Unrecognized map entry: {line}")
        indent, branch, name, directory = match.groups()
        depth = len(indent) // 4 + bool(branch)
        if depth > len(parents) or (depth and not paths[parents[depth - 1]]):
            raise ValueError(f"Missing parent directory for {name}")
        path = parents[depth - 1] / name if depth else PurePosixPath(name)
        if path in paths:
            raise ValueError(f"Duplicate map entry: {path}")
        paths[path] = bool(directory)
        parents[depth:] = [path]
    return paths


def check(revision):
    mapped = read_map(git("show", revision + ":README.md"))
    actual = {}
    for entry in git("ls-tree", "-r", "-t", "-z", revision).split("\0"):
        if entry:
            metadata, path = entry.split("\t", 1)
            actual[PurePosixPath(path)] = metadata.split()[1] == "tree"
    root = {p for p in actual if len(p.parts) == 1}
    work = {p for p in actual if p.parent == PurePosixPath("work") and actual[p]}
    missing = sorted((root | work) - mapped.keys())
    invalid = sorted(p for p, is_dir in mapped.items() if actual.get(p) != is_dir)
    if missing or invalid:
        raise SystemExit(f"Missing entries: {missing}\nUnknown paths or incorrect types: {invalid}")
    print(f"{len(root)} top-level entries, {len(work)} work directories, "
          f"{len(mapped)} map entries verified at {git('rev-parse', '--short', revision).strip()}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="HEAD")
    check(parser.parse_args().revision)
