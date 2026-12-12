"""Count static Python call sites and pass-only handlers in the tracked tree."""
import ast
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIELDS = ("files", "print", "log", "print_exc", "format_exc", "bare", "Exception", "typed")
LEVELS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log", "fatal"}


def count_sites(path):
    counts = Counter(files=1)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            owner, _, method = func.rpartition(".")
            if func == "print":
                counts["print"] += 1
            elif owner in {"logging", "logger", "self.logger"} and method in LEVELS:
                counts["log"] += 1
            elif owner == "traceback":
                if method == "print_exc":
                    counts["print_exc"] += 1
                elif method in {"format_exc", "format_exception"}:
                    counts["format_exc"] += 1
        elif isinstance(node, ast.ExceptHandler) and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
            if node.type is None:
                counts["bare"] += 1
            elif ast.unparse(node.type) == "Exception":
                counts["Exception"] += 1
            else:
                counts["typed"] += 1
    return counts


def main():
    paths = subprocess.check_output(["git", "ls-files", "-z", "*.py"], cwd=ROOT).decode().split("\0")
    groups = defaultdict(Counter)
    files = {}
    for name in filter(None, paths):
        counts = count_sites(ROOT / name)
        files[name] = counts
        groups[name.split("/")[0] if "/" in name else "root"].update(counts)
        groups["total"].update(counts)
    print("group", *FIELDS)
    for group in sorted(groups):
        print(group, *(groups[group][key] for key in FIELDS))
    for key in FIELDS[1:]:
        top = Counter({path: row[key] for path, row in files.items() if row[key]})
        print(key, top.most_common(4))


if __name__ == "__main__":
    main()
