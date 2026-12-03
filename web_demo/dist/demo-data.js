window.NO_PROOF_NO_BUG_DEMO_DATA = {
  "meta": {
    "title": "No Proof, No Bug",
    "model": "Qwen 3.5 4B",
    "cases": 100,
    "practice_cases": 31,
    "final_cases": 69,
    "pipeline_errors": 0
  },
  "metrics": [
    {
      "key": "llm_only",
      "label": "LLM only",
      "precision": 0.5942028985507246,
      "recall": 0.9534883720930233,
      "f1": 0.7321428571428571,
      "clean_fpr": 1.0
    },
    {
      "key": "llm_plus_tests",
      "label": "LLM + tests",
      "precision": 0.8333333333333334,
      "recall": 0.3488372093023256,
      "f1": 0.4918032786885246,
      "clean_fpr": 0.11538461538461539
    },
    {
      "key": "full_pipeline",
      "label": "Strict verifier",
      "precision": 0.75,
      "recall": 0.06976744186046512,
      "f1": 0.1276595744680851,
      "clean_fpr": 0.038461538461538464
    }
  ],
  "cases": [
    {
      "id": "clean_005",
      "split": "practice",
      "run": "qwen-practice-cap4096",
      "eyebrow": "False alarm filtered",
      "title": "Execution rejects a plausible claim",
      "accent": "filtered",
      "takeaway": "The generated test reaches the changed code but passes on both versions. The claim is not evidence-backed, so the final report removes it.",
      "project": "PySnooper",
      "ground_truth": "CLEAN",
      "source": "PySnooper commit 49f7dd504bba0facba87ef68655c0f4577b030e3",
      "diff": "diff --git a/pysnooper/tracer.py b/pysnooper/tracer.py\nindex 909595e..b488a11 100644\n--- a/pysnooper/tracer.py\n+++ b/pysnooper/tracer.py\n@@ -21,11 +21,10 @@ ipython_filename_pattern = re.compile('^<ipython-input-([0-9]+)-.*>$')\n \n \n def get_local_reprs(frame, watch=()):\n-    result_items = [(key, utils.get_shortish_repr(value)) for key, value in frame.f_locals.items()]\n-\n     vars_order = frame.f_code.co_varnames + frame.f_code.co_cellvars + frame.f_code.co_freevars\n     vars_order += tuple(frame.f_locals.keys())\n \n+    result_items = [(key, utils.get_shortish_repr(value)) for key, value in frame.f_locals.items()]\n     result_items.sort(key=lambda key_value: vars_order.index(key_value[0]))\n     result = collections.OrderedDict(result_items)\n \n",
      "finding": {
        "file": "pysnooper/tracer.py",
        "line": 28,
        "description": "The sort operation fails when a variable key is missing from vars_order.",
        "reasoning": "If a local variable name exists in frame.f_locals but not in the combined tuple of co_varnames, co_cellvars, or co_freevars, calling vars_order.index(key_value[0]) raises a ValueError."
      },
      "retrieved": [
        "pysnooper/variables.py::BaseVariable",
        "pysnooper/tracer.py::get_source_from_frame",
        "pysnooper/variables.py::CommonVariable",
        "pysnooper/tracer.py::Tracer",
        "pysnooper/variables.py::Keys"
      ],
      "test_code": "import pytest\nfrom unittest.mock import patch, MagicMock\nfrom pysnooper.tracer import get_local_reprs\n\ndef test_get_local_reprs_handles_missing_var_in_vars_order():\n    \"\"\"\n    Test that get_local_reprs correctly handles local variables that exist in f_locals\n    but are not present in the combined tuple of co_varnames, co_cellvars, or co_freevars.\n    \n    Expected behavior: The function should include such variables in the result without raising ValueError.\n    \"\"\"\n    # Create a mock frame object with specific attributes\n    mock_frame = MagicMock()\n    \n    # Define co_varnames, co_cellvars, and co_freevars (excluding 'missing_var')\n    mock_frame.f_code = MagicMock()\n    mock_frame.f_code.co_varnames = ('a', 'b')\n    mock_frame.f_code.co_cellvars = ()\n    mock_frame.f_code.co_freevars = ()\n    \n    # Define f_locals with a variable not in the above tuples\n    mock_frame.f_locals = {'a': 1, 'b': 2, 'missing_var': 'not_in_vars_order'}\n    \n    # Call get_local_reprs with the mock frame\n    result = get_local_reprs(mock_frame)\n    \n    # Assert that the result is an OrderedDict containing all local variables\n    assert isinstance(result, dict), \"Result should be a dictionary\"\n    assert 'a' in result, \"Variable 'a' should be present\"\n    assert 'b' in result, \"Variable 'b' should be present\"\n    assert 'missing_var' in result, \"Variable 'missing_var' should be present even though it's not in vars_order\"\n",
      "verdict": {
        "instance_id": "clean_005",
        "finding_id": "clean_005-f1",
        "before_result": "passed",
        "after_result": "passed",
        "changed_code_covered": true,
        "verdict": "not_supported",
        "reason": "test passes on the after code and does not expose the reported regression"
      },
      "final_decision": "FILTERED"
    },
    {
      "id": "inserted_008",
      "split": "practice",
      "run": "qwen-practice-cap4096",
      "eyebrow": "Verified regression",
      "title": "A test reproduces the bug",
      "accent": "supported",
      "takeaway": "The test passes before, crashes after, and covers the changed line. This finding has executable evidence and stays in the report.",
      "project": "PySnooper",
      "ground_truth": "INSERTED BUG",
      "source": "controlled off_by_one in PySnooper",
      "diff": "--- a/pysnooper/tracer.py\n+++ b/pysnooper/tracer.py\n@@ -26,7 +26,7 @@\n     vars_order = code.co_varnames + code.co_cellvars + code.co_freevars + tuple(frame.f_locals.keys())\n \n     result_items = [(key, utils.get_shortish_repr(value)) for key, value in frame.f_locals.items()]\n-    result_items.sort(key=lambda key_value: vars_order.index(key_value[0]))\n+    result_items.sort(key=lambda key_value: vars_order.index(key_value[1]))\n     result = collections.OrderedDict(result_items)\n \n     for variable in watch:\n",
      "finding": {
        "file": "pysnooper/tracer.py",
        "line": 29,
        "description": "The sort key incorrectly accesses index 1 (the value) instead of index 0 (the variable name), causing a TypeError when the value is not subscriptable.",
        "reasoning": "vars_order contains variable names as strings; accessing vars_order.index(key_value[1]) attempts to index into the repr string of values, which fails for non-string types like integers or objects."
      },
      "retrieved": [
        "pysnooper/variables.py::BaseVariable",
        "pysnooper/variables.py::CommonVariable",
        "pysnooper/tracer.py::get_source_from_frame",
        "pysnooper/tracer.py::Tracer",
        "pysnooper/variables.py::Keys"
      ],
      "test_code": "import pytest\nfrom unittest.mock import patch, MagicMock\nfrom pysnooper.tracer import get_local_reprs\n\ndef test_get_local_reprs_sort_key_with_int_value():\n    \"\"\"\n    Test that get_local_reprs correctly sorts variables.\n    \n    The bug was at line 29 where the sort key accessed index 1 (the value)\n    instead of index 0 (the variable name). This caused a TypeError when\n    the value is not subscriptable (e.g., an integer).\n    \n    Expected behavior: variables should be sorted by their names (index 0),\n    not by attempting to index into their values.\n    \"\"\"\n    # Create a mock frame with local variables including an integer\n    mock_frame = MagicMock()\n    mock_frame.f_locals = {'a': 1, 'b': 2}\n    \n    # Mock the code object to provide co_varnames and co_cellvars\n    mock_code = MagicMock()\n    mock_code.co_varnames = ('a', 'b')\n    mock_code.co_cellvars = ()\n    mock_code.co_freevars = ()\n    \n    mock_frame.f_code = mock_code\n    \n    # Mock utils.get_shortish_repr to return string representations\n    with patch('pysnooper.tracer.utils') as mock_utils:\n        mock_utils.get_shortish_repr = MagicMock(return_value='repr_val')\n        \n        # Call the function with our mock frame\n        result = get_local_reprs(mock_frame)\n        \n        # Verify that the sort key lambda was called correctly\n        # It should access index 0 (key) not index 1 (value)\n        assert len(result) == 2\n        # The items should be in order of variable names: 'a' comes before 'b'\n        assert list(result.keys()) == ['a', 'b']\n        \n        # Verify the sort key was called with the correct arguments\n        # It should receive (key, value) tuples and use index 0 for sorting\n        call_args = mock_utils.get_shortish_repr.call_args_list\n        # We expect two calls to get_shortish_repr: one for 'a', one for 'b'\n        assert len(call_args) == 2\n        \n        # The sort key should have been called with the variable names (index 0)\n        # This proves we are sorting by name, not trying to index into values\n        # If the bug existed, it would try to do value[1] on integers which fails\n        assert result['a'] == 'repr_val'\n        assert result['b'] == 'repr_val'\n",
      "verdict": {
        "instance_id": "inserted_008",
        "finding_id": "inserted_008-f1",
        "before_result": "passed",
        "after_result": "crashed",
        "changed_code_covered": true,
        "verdict": "supported",
        "reason": "passes before, crashed after; pysnooper/tracer.py:29"
      },
      "final_decision": "SUPPORTED"
    },
    {
      "id": "clean_025",
      "split": "final",
      "run": "qwen-final-cap4096",
      "eyebrow": "Known limitation",
      "title": "Execution can prove the wrong oracle",
      "accent": "warning",
      "takeaway": "The test encodes Qwen's incorrect documentation expectation. It passes before and fails after, so the verifier accepts it even though the benchmark is clean.",
      "project": "tornado",
      "ground_truth": "CLEAN",
      "source": "tornado commit 89d709a163be8c8151c6ed305e0a85b24879a15f",
      "diff": "diff --git a/tornado/iostream.py b/tornado/iostream.py\nindex a4025d35..a9bf977b 100644\n--- a/tornado/iostream.py\n+++ b/tornado/iostream.py\n@@ -231,9 +231,9 @@ class BaseIOStream(object):\n     \"\"\"A utility class to write to and read from a non-blocking file or socket.\n \n     We support a non-blocking ``write()`` and a family of ``read_*()``\n-    methods. When the operation completes, the `.Future` will resolve\n+    methods. When the operation completes, the ``Awaitable`` will resolve\n     with the data read (or ``None`` for ``write()``). All outstanding\n-    ``Futures`` will resolve with a `StreamClosedError` when the\n+    ``Awaitables`` will resolve with a `StreamClosedError` when the\n     stream is closed; `.BaseIOStream.set_close_callback` can also be used\n     to be notified of a closed stream.\n \n",
      "finding": {
        "file": "tornado/iostream.py",
        "line": 234,
        "description": "The docstring incorrectly uses 'Awaitable' instead of 'Future', which may mislead developers about the return type.",
        "reasoning": "The code still uses Future-based async patterns (e.g., `add_done_callback`), so the documentation should refer to 'Future' rather than 'Awaitable'."
      },
      "retrieved": [
        "tornado/iostream.py::BaseIOStream",
        "tornado/netutil.py::Resolver",
        "tornado/iostream.py::PipeIOStream",
        "tornado/http1connection.py::HTTP1Connection",
        "tornado/httputil.py::HTTPMessageDelegate"
      ],
      "test_code": "import pytest\nfrom tornado.iostream import BaseIOStream\n\ndef test_base_iostream_docstring_future():\n    \"\"\"Test that BaseIOStream docstring correctly references 'Future' instead of 'Awaitable'.\n\n    The docstring should describe the return type as 'Future' because the code uses Future-based\n    async patterns (e.g., add_done_callback). Using 'Awaitable' misleads developers about the\n    actual return type.\n    \"\"\"\n    docstring = BaseIOStream.__doc__\n    assert \"Future\" in docstring, \"Docstring should mention 'Future' as the return type.\"\n    assert \"Awaitable\" not in docstring or docstring.count(\"Awaitable\") == 0, \\\n        \"Docstring should not incorrectly use 'Awaitable' instead of 'Future'.\"\n",
      "verdict": {
        "instance_id": "clean_025",
        "finding_id": "clean_025-f1",
        "before_result": "passed",
        "after_result": "failed",
        "changed_code_covered": true,
        "verdict": "supported",
        "reason": "passes before, failed after; tornado/iostream.py:234,236"
      },
      "final_decision": "SUPPORTED — FALSE POSITIVE"
    }
  ]
};
