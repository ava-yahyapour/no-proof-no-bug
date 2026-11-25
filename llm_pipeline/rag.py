"""RAG: find existing tests, code and docs related to a suspected bug (task A5).

RAG means "retrieval-augmented generation": before asking the model to write
a test, we search the project for useful text and include it in the prompt.
A small model copies the imports, fixtures and input style of real tests, so
its tests run far more often.

How it works:
  1. Cut the workspace into chunks: each test function, each function or
     class, each section of the README or docs.
  2. Index the chunks with BM25, a classic word-matching search method.
  3. Search with the bug description plus the changed function's name and code.
  4. Rank existing tests that call the changed function first.

Only the workspace folder is read. It contains no hidden tests and no fix,
so nothing leaks to the model.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from rank_bm25 import BM25Okapi

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "build", "dist", ".tox", "node_modules"}
MAX_CHUNK_LINES = 60


@dataclass
class Chunk:
    chunk_id: str      # e.g. "tests/test_paging.py::test_first_page"
    kind: str          # "test", "code" or "doc"
    text: str
    name: str = ""


def tokenize(text: str) -> List[str]:
    """Split text into lowercase words; also split snake_case and camelCase names."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9]*|\d+", text)
    out = []
    for w in words:
        parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", w) or [w]
        out += [p.lower() for p in parts]
        out.append(w.lower())
    return out


def _is_test_file(rel: str) -> bool:
    name = Path(rel).name
    return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in f"/{rel}"


def chunk_workspace(workspace: Path) -> List[Chunk]:
    chunks: List[Chunk] = []
    for path in sorted(workspace.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts) or not path.is_file():
            continue
        rel = str(path.relative_to(workspace))
        if path.suffix == ".py":
            chunks += _python_chunks(path, rel)
        elif path.suffix in (".md", ".rst", ".txt") and path.stat().st_size < 200_000:
            chunks += _doc_chunks(path, rel)
    return chunks


def _python_chunks(path: Path, rel: str) -> List[Chunk]:
    source = path.read_text(errors="replace")
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    lines = source.splitlines()
    is_test = _is_test_file(rel)
    imports = "\n".join(lines[n.lineno - 1] for n in tree.body
                        if isinstance(n, (ast.Import, ast.ImportFrom)))
    out = []
    for node in tree.body:
        nodes = [node]
        if isinstance(node, ast.ClassDef) and is_test:
            nodes = [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for n in nodes:
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            start = min([d.lineno for d in n.decorator_list] + [n.lineno])
            end = min(n.end_lineno or n.lineno, start + MAX_CHUNK_LINES - 1)
            body = "\n".join(lines[start - 1:end])
            if is_test and n.name.startswith("test"):
                # Tests keep their file's imports, so the model can copy them.
                out.append(Chunk(f"{rel}::{n.name}", "test", f"{imports}\n\n{body}", n.name))
            elif not is_test:
                out.append(Chunk(f"{rel}::{n.name}", "code", body, n.name))
    return out


def _doc_chunks(path: Path, rel: str) -> List[Chunk]:
    text = path.read_text(errors="replace")
    sections = re.split(r"\n(?=#{1,6} )", text)
    out = []
    for i, sec in enumerate(sections):
        if sec.strip():
            title = sec.strip().splitlines()[0].lstrip("# ").strip()[:60]
            out.append(Chunk(f"{rel}#{i}:{title}", "doc", sec.strip()[:3000]))
    return out


class RagIndex:
    def __init__(self, workspace: Path):
        self.chunks = chunk_workspace(workspace)
        self.bm25 = BM25Okapi([tokenize(c.text) for c in self.chunks]) if self.chunks else None

    def search(self, query: str, function_name: Optional[str] = None, top_k: int = 5,
               exclude_names: Optional[set] = None) -> List[Chunk]:
        if not self.bm25:
            return []
        scores = self.bm25.get_scores(tokenize(query))
        ranked = []
        for chunk, score in zip(self.chunks, scores, strict=True):
            if exclude_names and chunk.kind == "code" and chunk.name in exclude_names:
                continue  # the changed function itself is already in the prompt
            bonus = 0.0
            if chunk.kind == "test":
                bonus += 1.0
                if function_name and re.search(rf"\b{re.escape(function_name)}\s*\(", chunk.text):
                    bonus += 5.0  # an existing test that calls the changed function
            ranked.append((score + bonus, chunk))
        ranked.sort(key=lambda t: -t[0])
        return [c for s, c in ranked[:top_k] if s > 0]


def format_retrieved(chunks: List[Chunk]) -> str:
    if not chunks:
        return "(nothing found)"
    return "\n\n".join(f"# {c.kind}: {c.chunk_id}\n{c.text}" for c in chunks)
