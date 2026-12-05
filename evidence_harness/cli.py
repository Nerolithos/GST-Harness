"""Run or inspect a named experiment from a local JSON configuration."""
import argparse
import json
from pathlib import Path

from .adapters import ChatModel, CommandEvaluator
from .core import Journal, Policy, digest, run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("run")
    start.add_argument("config", type=Path)
    for command in (start, sub.add_parser("inspect")):
        command.add_argument("--db", type=Path, default=Path(".state/experiments.sqlite"))
        command.add_argument("--id", required=True)
    args = parser.parse_args()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    journal = Journal(args.db)
    try:
        if args.command == "inspect":
            result = journal.events(args.id)
        else:
            root = args.config.resolve().parent
            config = json.loads(args.config.read_text())
            baseline = {}
            for name in config["files"]:
                source = (root / name).resolve()
                if not source.is_relative_to(root):
                    raise ValueError("artifact files must be inside the configuration directory")
                baseline[name] = source.read_text(encoding="utf-8")
            evaluator = config["evaluator"]
            judge_inputs = {}
            for name in evaluator.get("inputs", []):
                source = (root / name).resolve()
                if not source.is_relative_to(root):
                    raise ValueError("evaluator inputs must be inside the configuration directory")
                judge_inputs[name] = digest(source.read_bytes().hex())
            scope = digest([config["scope"], config["task"], evaluator, judge_inputs])
            result = run(journal=journal, run_id=args.id, task=config["task"], scope=scope,
                         baseline=baseline, evaluate=CommandEvaluator(evaluator["argv"], root,
                                                                       evaluator.get("timeout", 20)),
                         proposer=ChatModel(**config["proposer"]),
                         reviewer=ChatModel(**config["reviewer"]) if "reviewer" in config else None,
                         policy=Policy(**config.get("policy", {})),
                         model_id=digest([config["proposer"], config.get("reviewer")]))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")
    finally:
        journal.close()


if __name__ == "__main__":
    main()
