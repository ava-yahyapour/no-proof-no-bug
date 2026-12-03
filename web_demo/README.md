# Interactive web demo

This is a buildless, offline-first presentation site for the completed frozen
experiment. It reads only committed benchmark artifacts; it does not call
Ollama, Docker, or the network while presenting.

Regenerate the static case data after changing benchmark artifacts:

```bash
python web_demo/build_demo_data.py
```

Run locally from the repository root:

```bash
python -m http.server 8080 --directory web_demo/dist
```

Then open <http://localhost:8080>. Use the case tabs or left/right arrow keys
to move through the three prepared examples.

The committed `.openai/hosting.json` packages `dist/` for the private hosted
version of the same static site.
