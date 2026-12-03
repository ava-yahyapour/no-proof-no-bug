# Live code-review demo

This local web app compares the same Qwen review in two columns:

- **LLM only** reports every suspected defect.
- **Our pipeline** generates a pytest test and keeps the defect only when the
  test passes before, fails after, and covers a changed line.

The form accepts one Python file before and after a change, plus optional
requirements and existing tests for retrieval. Submitted and generated code is
executed only inside the resource-limited, network-disabled Docker image.

## One-time setup

From the repository root:

```bash
docker build -t no-proof-no-bug-demo:py3.11 web_demo
```

Start Ollama with the model in `configs/default.yaml`, then run:

```bash
python -m web_demo.server
```

Open <http://127.0.0.1:8080>. The server intentionally binds to loopback; it is
not a public code-execution service.
