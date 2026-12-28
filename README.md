# RagSpec

**One readable YAML file for the settings of a RAG project.** Every setting shows what it does, what values are allowed and what the default is, so you can see what your RAG is doing and change it safely.

> **Status: early development.** The project is being set up and the commands below don't work yet.

## The idea

```yaml
retrieval:
  # How passages are found.
  # Allowed: bm25 | dense | hybrid_rrf | hybrid_cc    Default: bm25
  method: hybrid_cc

  # Number of passages given to the model.
  # Allowed: whole number, 1 to 50    Default: 5    Try: 3, 5, 10
  top_k: 5
```

Planned commands:

| Command | What it does |
|---|---|
| `ragspec init` | Writes a commented settings file |
| `ragspec check` | Explains any value that isn't allowed |
| `ragspec show` | Shows current settings, defaults and allowed values |
| `ragspec edit` | Changes settings in the terminal |
| `ragspec run` | Runs the RAG once with the current settings and saves its scores |
| `ragspec experiment` | Tries several values and saves each result |
| `ragspec compare` | Shows which experiment scored best |

The first version works with [AutoRAG](https://github.com/Marker-Inc-Korea/AutoRAG/tree/main/legacy) 0.3.x and local [Ollama](https://ollama.com) models.

## Development

You need [uv](https://docs.astral.sh/uv/), which installs the right Python version for you.

```
uv sync
uv run pytest -n 4
```

## License

[Apache License 2.0](LICENSE)
