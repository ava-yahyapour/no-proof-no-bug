"""Unit tests for the model client, diff helpers, RAG and the reviewer."""
import json

from llm_pipeline import llm_client
from llm_pipeline.config import load_config, resolve
from llm_pipeline.diff_utils import changed_functions, changed_lines
from llm_pipeline.llm_client import FakeLLM, LLMClient, _parse_json
from llm_pipeline.rag import RagIndex, tokenize
from llm_pipeline.reviewer import review
from shared.schemas import Instance
from tests.fixtures.build_toy_cases import build

DIFF = """--- a/pkg/m.py
+++ b/pkg/m.py
@@ -1,4 +1,4 @@
 def f(x):
-    return x + 1
+    return x + 2
 
@@ -10,3 +10,2 @@
 def g():
-    a = 1
     return 2
"""


def test_changed_lines_added_and_deleted():
    assert changed_lines(DIFF) == {"pkg/m.py": [2, 11]}


def test_parse_json_with_fences():
    assert _parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _parse_json("no json here") is None


def test_client_sends_ollama_request_and_caches(tmp_path, monkeypatch):
    sent = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"message": {"content": '{"findings": []}'},
                    "prompt_eval_count": 12, "eval_count": 3}

    def fake_post(url, json=None, timeout=None):
        sent.append(json)
        return Reply()

    monkeypatch.setattr(llm_client.requests, "post", fake_post)
    client = LLMClient(load_config(results_dir=str(tmp_path)))
    msgs = [{"role": "user", "content": "hi"}]
    first = client.chat(msgs, json_schema={"type": "object"})
    second = client.chat(msgs, json_schema={"type": "object"})
    assert first.data == {"findings": []} and first.tokens_in == 12
    assert second.cached and len(sent) == 1           # the second answer came from the cache
    assert sent[0]["think"] is False and sent[0]["format"] == {"type": "object"}
    assert sent[0]["options"]["num_predict"] == 4096
    log = (tmp_path / "logs" / "llm_calls.jsonl").read_text().splitlines()
    assert len(log) == 2


def _toy_instance(iid):
    build()
    for line in resolve("data/toy/instances.jsonl").read_text().splitlines():
        if json.loads(line)["instance_id"] == iid:
            return Instance.model_validate_json(line)


def test_changed_function_is_found():
    inst = _toy_instance("case_001")
    fns = changed_functions(resolve(inst.workspace), inst.diff)
    assert [f["name"] for f in fns] == ["paginate"]
    assert "   8 |     start = page * size" in fns[0]["code"]


def test_changed_method_includes_class_owner(tmp_path):
    package = tmp_path / "pkg"
    package.mkdir()
    (package / "m.py").write_text(
        "class Demo:\n    def value(self):\n        return 2\n"
    )
    diff = """--- a/pkg/m.py
+++ b/pkg/m.py
@@ -1,3 +1,3 @@
 class Demo:
     def value(self):
-        return 1
+        return 2
"""

    functions = changed_functions(tmp_path, diff)

    assert functions[0]["name"] == "value"
    assert functions[0]["class_name"] == "Demo"


def test_rag_finds_readme_section_and_ranks_calling_tests_first(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text("def area(w, h):\n    return w * h\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(
        "from pkg.m import area\n\ndef test_area():\n    assert area(2, 3) == 6\n\n"
        "def test_other():\n    assert 1 + 1 == 2\n")
    hits = RagIndex(tmp_path).search("area of rectangle wrong", function_name="area", top_k=2)
    assert hits[0].chunk_id == "tests/test_m.py::test_area"
    assert "from pkg.m import area" in hits[0].text      # tests keep their imports
    assert "snake" in tokenize("snakeCase snake_case")


def test_reviewer_retries_once_on_bad_json():
    inst = _toy_instance("case_003")
    replies = iter(["not json at all",
                    {"findings": [{"file": "./toykit/mathx.py", "line": 6,
                                   "description": "x", "reasoning": "y"}]}])
    llm = FakeLLM(lambda m, meta: next(replies))
    findings, usage = review(inst, llm, load_config())
    assert usage["llm_calls"] == 2
    assert findings[0].file == "toykit/mathx.py" and findings[0].finding_id == "case_003-f1"
