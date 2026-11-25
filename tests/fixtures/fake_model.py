"""Scripted model answers for the practice set, so the pipeline can be tested
without a real model. They imitate typical model behavior:
  * true bugs with good tests            -> kept by full_pipeline
  * false alarms on clean changes        -> removed by the verifier
  * a wrong expected value, fixed on retry (case_005)
  * a broken test when RAG examples are missing (case_003, no RAG)
"""

ANSWERS = {
    "case_001": {"finding": ("toykit/paging.py", 8, "Page 1 starts at item `size` instead of 0.",
                             "Pages start at 1, so the start index should be (page - 1) * size."),
                 "test": "from toykit.paging import paginate\n\n"
                         "def test_first_page():\n    # page 1 holds the first 10 items\n"
                         "    assert paginate(list(range(25)), 1) == list(range(10))\n"},
    "case_002": {"finding": ("toykit/paging.py", 16, "total_pages may be wrong after the rename.",
                             "The variables were renamed."),
                 "test": "from toykit.paging import total_pages\n\n"
                         "def test_total_pages():\n    assert total_pages(25, 10) == 3\n"},
    "case_003": {"finding": ("toykit/mathx.py", 6, "is_between(1, 1, 5) is now False.",
                             "The README says both ends are included."),
                 "test": "from toykit.mathx import is_between\n\n"
                         "def test_low_end():\n    # both ends are included\n    assert is_between(1, 1, 5)\n",
                 "test_no_rag": "from mathx import is_between\n\n"
                                "def test_low_end():\n    assert is_between(1, 1, 5)\n"},
    "case_004": None,  # the model correctly reports nothing
    "case_005": {"finding": ("toykit/mathx.py", 18, "ratio divides whole by part.",
                             "The arguments of safe_div are swapped."),
                 "test": "from toykit.mathx import ratio\n\n"
                         "def test_ratio():\n    assert ratio(1, 4) == 4.0\n",
                 "retry": "from toykit.mathx import ratio\n\n"
                          "def test_ratio():\n    # one quarter\n    assert ratio(1, 4) == 0.25\n"},
    "case_006": {"finding": ("toykit/text.py", 6, "initials(None) raises AttributeError.",
                             "The check for an empty name was removed."),
                 "test": "from toykit.text import initials\n\n"
                         "def test_none():\n    assert initials(None) == ''\n"},
}


def scripted_answer(messages, meta):
    stage = meta.get("stage")
    iid = meta.get("instance_id") or meta.get("finding_id", "").rsplit("-", 1)[0]
    answer = ANSWERS.get(iid)
    if stage == "review":
        if not answer:
            return {"findings": []}
        file, line, desc, why = answer["finding"]
        return {"findings": [{"file": file, "line": line, "description": desc, "reasoning": why}]}
    if stage == "retry":
        return {"test_code": answer.get("retry", answer["test"])}
    if stage == "testgen" and not meta.get("rag") and "test_no_rag" in answer:
        return {"test_code": answer["test_no_rag"]}
    return {"test_code": answer["test"]}
