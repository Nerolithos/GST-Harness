"""Run or inspect a named experiment from a local JSON configuration."""
import argparse
import json
from pathlib import Path

from .adapters import ChatModel, CommandEvaluator
from .core import Journal, Policy, digest, run



def evaluator_config(root: Path, config: dict) -> tuple[CommandEvaluator, dict]:
    inputs = {}
    for name in config.get("inputs", []):
        source = (root / name).resolve()
        if not source.is_relative_to(root):
            raise ValueError("evaluator inputs must be inside the configuration directory")
        inputs[name] = digest(source.read_bytes().hex())
    evaluator = CommandEvaluator(config["argv"], root, config.get("timeout", 20))
    return evaluator, inputs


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
            evaluator, inputs = evaluator_config(root, config["evaluator"])
            settings = config["evaluator"]
            # Keep the original development scope derivation for existing journals.
            scope = digest([config["scope"], config["task"], settings, inputs])
            holdout, holdout_id = None, None
            if "holdout" in config:
                holdout, holdout_inputs = evaluator_config(root, config["holdout"])
                holdout_id = digest([config["holdout"], holdout_inputs])
            result = run(journal=journal, run_id=args.id, task=config["task"], scope=scope,
                         baseline=baseline, evaluate=evaluator, holdout=holdout, holdout_id=holdout_id,
                         proposer=ChatModel(**config["proposer"]),
                         reviewer=ChatModel(**config["reviewer"]) if "reviewer" in config else None,
                         policy=Policy(**config.get("policy", {})),
                         json_edit_files=tuple(config.get("json_edit_files", [])),
                         protected_buckets=(tuple(config["protected_buckets"])
                                            if "protected_buckets" in config else None),
                         model_id=digest([config["proposer"], config.get("reviewer")]))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as exc:
        parser.exit(1, f"error: {exc}\n")
    finally:
        journal.close()


if __name__ == "__main__":
    main()
