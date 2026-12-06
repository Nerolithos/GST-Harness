"""Domain-neutral iteration over immutable text artifacts and trusted evaluators."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
import math
import sqlite3
from statistics import mean
from typing import Callable

from .json_edits import json_object, update_values


def encode(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value: object) -> str:
    return sha256(encode(value).encode()).hexdigest()


@dataclass(frozen=True)
class Policy:
    rounds: int = 3
    review: str = "off"
    tolerance: float = 0.0
    min_gain: float = 0.0
    memory: bool = True
    max_output_tokens: int = 1500
    review_tokens: int = 450

    def __post_init__(self):
        if (type(self.rounds) is not int or self.rounds < 1
                or self.review not in {"off", "self", "independent", "adaptive"}
                or not math.isfinite(self.tolerance) or self.tolerance < 0
                or not math.isfinite(self.min_gain) or self.min_gain < 0
                or min(self.max_output_tokens, self.review_tokens) < 1):
            raise ValueError("invalid run policy")


@dataclass(frozen=True)
class Score:
    buckets: dict[str, float]
    valid: bool = True
    feedback: str = ""
    objective: float | None = None

    def __post_init__(self):
        if (not self.buckets or any(not isinstance(key, str) or type(value) not in (int, float)
                                    or not math.isfinite(value)
                                    for key, value in self.buckets.items())
                or type(self.valid) is not bool or not isinstance(self.feedback, str)
                or (self.objective is not None and (
                    type(self.objective) not in (int, float) or not math.isfinite(self.objective)))):
            raise ValueError("invalid evaluator result")

    @property
    def cost(self) -> float:
        return self.objective if self.objective is not None else mean(self.buckets.values())

    def as_dict(self) -> dict:
        result = {"buckets": self.buckets, "cost": self.cost,
                  "valid": self.valid, "feedback": self.feedback[:1500]}
        if self.objective is not None:
            result["objective"] = self.objective
        return result


@dataclass(frozen=True)
class Reply:
    value: dict
    usage: dict = field(default_factory=dict)


Model = Callable[[str, dict, int], Reply]
Evaluator = Callable[[dict[str, str]], Score]


def apply_edits(base: dict[str, str], proposal: dict) -> dict[str, str]:
    """Apply unique, exact replacements to a draft. Return only on full success."""
    edits = proposal.get("edits")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 32:
        raise ValueError("expected 1–32 edits")
    draft = base.copy()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"file", "old", "new"}:
            raise ValueError("invalid edit shape")
        path, old, new = (edit[key] for key in ("file", "old", "new"))
        if any(not isinstance(value, str) for value in (path, old, new)):
            raise ValueError("edit fields must be strings")
        if path not in draft or not old or draft[path].count(old) != 1:
            raise ValueError("unauthorized file or non-unique match")
        draft[path] = draft[path].replace(old, new, 1)
    if draft == base or sum(len(value.encode()) for value in draft.values()) > 131072:
        raise ValueError("empty change or artifact exceeds 128 KiB")
    return draft


class Journal:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, scope TEXT NOT NULL, signature TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS rounds (
                run TEXT NOT NULL, step INTEGER NOT NULL, event TEXT NOT NULL,
                PRIMARY KEY (run, step)
            );
        """)

    def close(self):
        self.conn.close()

    def start(self, run: str, scope: str, signature: str):
        with self.conn:
            self.conn.execute("INSERT OR IGNORE INTO runs VALUES (?,?,?)", (run, scope, signature))
            existing = self.conn.execute("SELECT signature FROM runs WHERE id=?", (run,)).fetchone()
            if existing[0] != signature:
                raise ValueError("run ID already belongs to a different configuration")

    def events(self, run: str) -> list[dict]:
        return [json.loads(row[0]) for row in self.conn.execute(
            "SELECT event FROM rounds WHERE run=? ORDER BY step", (run,))]

    def append(self, run: str, step: int, event: dict):
        with self.conn:
            self.conn.execute("INSERT INTO rounds VALUES (?,?,?)", (run, step, encode(event)))

    def evidence(self, scope: str) -> list[dict]:
        rows = self.conn.execute("""
            SELECT rounds.event FROM rounds JOIN runs ON rounds.run=runs.id
            WHERE runs.scope=? ORDER BY rounds.rowid DESC LIMIT 250
        """, (scope,))
        evidence = []
        for raw, in rows:
            event = json.loads(raw)
            if event["outcome"] not in {"accepted", "regressed", "no_gain"}:
                continue
            judge = event["score"]
            before = event["before"]
            deltas = {key: value - event["previous_buckets"][key] for key, value in judge["buckets"].items()}
            evidence.append({
                "hypothesis": event["hypothesis"], "buckets": [key for key, delta in deltas.items() if delta],
                "bucket_deltas": deltas,
                "outcome": event["outcome"], "relative_gain": (before - judge["cost"]) / max(1, abs(before)),
                "evidence": {key: value for key, value in judge.items() if key != "feedback"},
                "candidate": event["candidate_id"],
            })
        return evidence


def run(*, journal: Journal, run_id: str, task: str, scope: str,
        baseline: dict[str, str], evaluate: Evaluator, proposer: Model,
        policy: Policy, model_id: str, reviewer: Model | None = None,
        holdout: Evaluator | None = None, holdout_id: str | None = None,
        json_edit_files: tuple[str, ...] = (), protected_buckets: tuple[str, ...] | None = None) -> dict:
    from .memory import retrieve

    if not task.strip() or not scope.strip() or not baseline or any(
            not isinstance(key, str) or not isinstance(value, str) or not value for key, value in baseline.items()):
        raise ValueError("expected a task, evaluator scope and nonempty text artifacts")
    if (holdout is not None) != bool(holdout_id):
        raise ValueError("holdout evaluator and version ID must be supplied together")
    if holdout is not None:
        scope = digest([scope, holdout_id])
    if json_edit_files:
        if len(set(json_edit_files)) != len(json_edit_files) or any(name not in baseline for name in json_edit_files):
            raise ValueError("JSON edit files must be distinct names from the artifact bundle")
        for name in json_edit_files:
            json_object(baseline[name])
    settings = {key: value for key, value in vars(policy).items() if key not in {"rounds", "min_gain"}}
    signature_parts = [scope, task, baseline, settings, model_id]
    if policy.min_gain:
        signature_parts.append({"min_gain": policy.min_gain})
    if json_edit_files:
        signature_parts.append({"json_edit_files": sorted(json_edit_files)})
    if protected_buckets is not None:
        signature_parts.append({"protected_buckets": sorted(protected_buckets)})
    signature = digest(signature_parts)
    journal.start(run_id, scope, signature)
    events = journal.events(run_id)
    if not events:
        score = evaluate(baseline)
        if not score.valid:
            raise ValueError("baseline must pass the evaluator validity gate")
        if protected_buckets is not None and not set(protected_buckets) <= score.buckets.keys():
            raise ValueError("protected buckets must exist in the development evaluator result")
        event = {"step": 0, "outcome": "baseline", "score": score.as_dict(),
                 "artifact": baseline, "candidate_id": digest(baseline)}
        if holdout is not None:
            validation = holdout(baseline)
            if not validation.valid:
                raise ValueError("baseline must pass the holdout validity gate")
            event["holdout"] = validation.as_dict()
        journal.append(run_id, 0, event)
        events = [event]
    protected = set(events[0]["score"]["buckets"] if protected_buckets is None else protected_buckets)
    seen = {row["candidate_id"] for row in events if row.get("score") is not None and row["outcome"] != "holdout_error"}
    incumbent = next(row for row in reversed(events) if row["outcome"] in {"accepted", "baseline"})
    for step in range(len(events), policy.rounds + 1):
        report = incumbent["score"]
        history = [{"step": row["step"], "outcome": row["outcome"],
                    "feedback": (row.get("score") or {}).get("feedback", row.get("error", "")),
                    "hypothesis": row.get("hypothesis", "")} for row in events[-3:]]
        query = f"{task} {report['feedback']} " + " ".join(item["hypothesis"] for item in history)
        evidence = retrieve(journal.evidence(scope), query, set(report["buckets"])) if policy.memory else []
        context = {"task": task, "artifact": incumbent["artifact"], "judge": report,
                   "recent": history, "memory": evidence}
        if protected_buckets is not None:
            context["protected_buckets"] = list(protected_buckets)
        if json_edit_files:
            context["json_documents"] = {name: json_object(incumbent["artifact"][name]) for name in json_edit_files}
            context["artifact"] = {name: value for name, value in incumbent["artifact"].items()
                                   if name not in json_edit_files}
        event = {"step": step, "before": report["cost"], "previous_buckets": report["buckets"],
                 "parent": incumbent["candidate_id"], "usage": []}
        may_review = policy.review != "off" and (policy.review != "adaptive"
                     or (len(events) >= 3 and all(row["outcome"] != "accepted" for row in events[-2:])))
        try:
            if may_review:
                critic = proposer if policy.review == "self" else reviewer or proposer
                try:
                    advice = critic("self" if policy.review == "self" else "reviewer", context, policy.review_tokens)
                    event["usage"].append(advice.usage)
                    note = advice.value.get("advice")
                    if isinstance(note, str) and note.strip():
                        event["review"] = note[:2000]
                        context["review"] = event["review"]
                except (ValueError, RuntimeError, OSError) as exc:
                    event["review_error"] = str(exc)[:500]
            reply = proposer("proposer", context, policy.max_output_tokens)
            event["usage"].append(reply.usage)
            hypothesis = reply.value.get("hypothesis")
            if not isinstance(hypothesis, str) or not hypothesis.strip():
                raise ValueError("expected a concise hypothesis")
            event["hypothesis"] = hypothesis.strip()[:500]
            if json_edit_files:
                artifact = update_values(incumbent["artifact"], reply.value, json_edit_files)
                if artifact == incumbent["artifact"] or sum(len(value.encode()) for value in artifact.values()) > 131072:
                    raise ValueError("empty change or artifact exceeds 128 KiB")
            else:
                artifact = apply_edits(incumbent["artifact"], reply.value)
            candidate_id = digest(artifact)
            event.update(artifact=artifact, candidate_id=candidate_id)
            if candidate_id in seen:
                event["outcome"] = "duplicate"
            else:
                candidate_score = evaluate(artifact)
                if candidate_score.buckets.keys() != report["buckets"].keys():
                    raise ValueError("evaluator changed the bucket schema")
                if (candidate_score.objective is not None) != ("objective" in report):
                    raise ValueError("evaluator changed the objective schema")
                event["score"] = candidate_score.as_dict()
                seen.add(candidate_id)
                if not candidate_score.valid:
                    event["outcome"] = "invalid"
                elif any(value > min(report["buckets"][key], events[0]["score"]["buckets"][key]) + policy.tolerance
                         for key, value in candidate_score.buckets.items()
                         if key in protected):
                    event["outcome"] = "regressed"
                elif (candidate_score.cost >= report["cost"]
                      or (report["cost"] - candidate_score.cost)
                      / max(1, abs(report["cost"])) < policy.min_gain):
                    event["outcome"] = "no_gain"
                else:
                    event["outcome"] = "accepted"
                    if holdout is not None:
                        try:
                            validation = holdout(artifact)
                            prior = incumbent["holdout"]
                            if (validation.buckets.keys() != prior["buckets"].keys()
                                    or (validation.objective is not None) != ("objective" in prior)):
                                raise ValueError("holdout changed the score schema")
                            event["holdout"] = validation.as_dict()
                            if not validation.valid or validation.cost > prior["cost"] or any(
                                    value > prior["buckets"][key] for key, value in validation.buckets.items()):
                                event["outcome"] = "holdout_rejected"
                        except (ValueError, RuntimeError, OSError):
                            event["outcome"] = "holdout_error"
                            seen.discard(candidate_id)
        except (ValueError, RuntimeError, OSError) as exc:
            event.update(outcome="error", error=str(exc)[:500])
        journal.append(run_id, step, event)
        events.append(event)
        if event["outcome"] == "accepted":
            incumbent = event
    result = {"run": run_id, "baseline": events[0]["score"], "incumbent": incumbent,
              "rounds": events[1:]}
    if holdout is not None:
        result["holdout_baseline"] = events[0]["holdout"]
    return result
