import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from evidence_harness.adapters import ChatModel, response_schema
from evidence_harness.core import Journal, Policy, Reply, Score, run
from evidence_harness.json_edits import update_values


class StructuredTests(unittest.TestCase):
    def test_json_edit_is_atomic_and_preserves_keys_and_types(self):
        base = {"a.json": '{"flag": false, "nested": {"x": 1}}\n', "readme": "notes"}
        edit = {"file": "a.json", "key": "flag", "value": True}
        changed = update_values(base, {"updates": [edit]}, ("a.json",))
        self.assertEqual(json.loads(changed["a.json"]), {"flag": True, "nested": {"x": 1}})
        self.assertTrue(changed["a.json"].endswith("\n"))
        self.assertEqual(changed["readme"], "notes")
        for bad in (dict(edit, key="new"), dict(edit, value=1), dict(edit, file="readme"),
                    dict(edit, key=[]), dict(edit, key="nested", value="x"), edit):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                update_values(base, {"updates": [edit, bad]}, ("a.json",))
        self.assertFalse(json.loads(base["a.json"])["flag"])
        self.assertEqual(update_values(base, {"updates": [dict(edit, value=False)]}, ("a.json",)), base)

    def test_rejects_duplicate_keys_and_nonfinite_documents(self):
        update = {"updates": [{"file": "data", "key": "a", "value": 2}]}
        for raw in ('{"a":1,"a":3}', '{"a":1,"nested":[NaN]}', '{"a":1,"nested":[1e999]}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                update_values({"data": raw}, update, ("data",))

    def test_review_schema_and_prompt_do_not_request_edits(self):
        response = {"choices": [{"message": {"content": '{"advice":"try a new ordering"}'}}]}
        model = ChatModel("http://127.0.0.1:1/v1/chat/completions", "fixture", "GST_FIXTURE",
                          structured_outputs=True)
        for role in ("self", "reviewer"):
            with patch.dict("os.environ", {"GST_FIXTURE": "fixture"}), patch(
                "evidence_harness.adapters.urlopen", return_value=io.BytesIO(json.dumps(response).encode())
            ) as opener:
                self.assertEqual(model(role, {}, 100).value["advice"], "try a new ordering")
                payload = json.loads(opener.call_args.args[0].data)
                self.assertNotIn("old, new", payload["messages"][0]["content"])
                schema = payload["response_format"]["json_schema"]["schema"]
                self.assertEqual(schema["required"], ["advice"])

    def test_json_schema_only_lists_editable_files_and_scalar_keys(self):
        schema = response_schema("proposer", {"a.json": {"a": True, "nested": {"x": 1}}})
        fields = schema["properties"]["updates"]["items"]["properties"]
        self.assertEqual(fields["key"]["enum"], ["a"])
        self.assertEqual(fields["file"]["enum"], ["a.json"])

    def test_official_objective_and_guard_through_harness(self):
        def evaluate(artifact):
            value = json.loads(artifact["policy.json"])["selection"]
            return {
                "base": Score({"hard": 0, "diagnostic": 1}, objective=10),
                "better": Score({"hard": 0, "diagnostic": 4}, objective=8),
                "unsafe": Score({"hard": 1, "diagnostic": 0}, objective=6),
            }[value]

        proposals = iter(("better", "unsafe"))

        def proposer(_role, ctx, _budget):
            self.assertEqual(ctx["protected_buckets"], ["hard"])
            self.assertIn("policy.json", ctx["json_documents"])
            return Reply({"hypothesis": "improve leaderboard score", "updates": [
                {"file": "policy.json", "key": "selection", "value": next(proposals)}
            ]})

        with TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp) / "test.sqlite")
            try:
                result = run(journal=journal, run_id="test", task="leaderboard", scope="task",
                             baseline={"policy.json": '{"selection":"base"}'}, evaluate=evaluate,
                             proposer=proposer, policy=Policy(rounds=2), model_id="fixture",
                             json_edit_files=("policy.json",), protected_buckets=("hard",))
            finally:
                journal.close()
        self.assertEqual(result["incumbent"]["score"]["cost"], 8)
        self.assertEqual([r["outcome"] for r in result["rounds"]], ["accepted", "regressed"])
        with self.assertRaises(ValueError):
            Score({"hard": 0}, objective=float("inf"))

    def test_holdout_protects_official_objective_even_if_diagnostics_are_flat(self):
        def validate(artifact):
            return Score({"diagnostic": 0}, objective=1 if artifact["code"] == "before" else 2)

        def propose(_role, _context, _budget):
            return Reply({"hypothesis": "lower dev loss", "edits": [
                {"file": "code", "old": "before", "new": "after"}
            ]})

        with TemporaryDirectory() as tmp:
            journal = Journal(Path(tmp) / "test.sqlite")
            try:
                result = run(journal=journal, run_id="test", task="leaderboard", scope="task",
                             baseline={"code": "before"},
                             evaluate=lambda a: Score({"dev": int(a["code"] == "before")}),
                             proposer=propose, policy=Policy(rounds=1), model_id="fixture",
                             holdout=validate, holdout_id="v1")
            finally:
                journal.close()
        self.assertEqual(result["rounds"][0]["outcome"], "holdout_rejected")
        self.assertEqual(result["incumbent"]["artifact"], {"code": "before"})
