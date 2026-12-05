import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from evidence_harness.cli import main


class CommandLineTest(unittest.TestCase):
    def test_live_adapter_contract_and_resume_without_network(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "normalization"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(example, root / "case")
            config_path = root / "case" / "harness.json"
            config = json.loads(config_path.read_text())
            config["policy"] = {"rounds": 1, "review": "off"}
            config_path.write_text(json.dumps(config))
            before = (root / "case" / "candidate.json").read_text()
            values = {"AB 1": "ab1", " CD-2 ": "cd2", "North": "north", " south ": "south"}
            proposal = {"hypothesis": "normalize each field",
                        "edits": [{"file": "candidate.json", "old": before, "new": json.dumps(values)}]}
            response = {"choices": [{"message": {"content": json.dumps(proposal)}}],
                        "usage": {"total_tokens": 40}}
            args = ["gst-harness", "run", str(config_path), "--db", str(root / "runs.sqlite"),
                    "--id", "normalization"]
            with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "local-contract-fixture"}), patch("sys.argv", args):
                with patch("evidence_harness.adapters.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as opener:
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        main()
                    report = json.loads(out.getvalue())
                    self.assertEqual(report["baseline"]["cost"], 2)
                    self.assertEqual(report["incumbent"]["score"]["cost"], 0)
                    self.assertEqual(report["rounds"][0]["usage"], [{"total_tokens": 40}])
                    self.assertEqual(opener.call_count, 1)
                with patch("evidence_harness.adapters.urlopen") as opener, contextlib.redirect_stdout(io.StringIO()):
                    main()
                    opener.assert_not_called()
            self.assertEqual((root / "case" / "candidate.json").read_text(), before)
