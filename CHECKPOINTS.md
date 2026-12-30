# Checkpoints

One at a time. Each is done only when its check passes and a subagent has reviewed it (see `CLAUDE.md`).

| # | Checkpoint | Done when | Status |
|---|---|---|---|
| 1 | Repo, scaffolding and hooks | Tests and lint pass; Claude's push to `main` is blocked and a feature-branch push works; a pull request is open | Done (PR 1, plus fixes from a third review) |
| 2 | AutoRAG runs on Windows with Ollama | One trial finishes and writes recall and precision scores for a handful of questions | Done (PR 4): recall 0.8 and precision 0.4 for keyword, meaning and hybrid search, as expected |
| 3 | Settings spec and checks | `ragspec check` accepts a valid file and explains `top_k: -3`, a misspelled name and an unused setting | Done (PR 6): all four behave as described |
| 4 | Template and `show` | `ragspec init` writes a commented file that passes `check`; `ragspec show` lists current, default and allowed values | Done, in review: both behave as described |
| 5 | Tiny RAG through the adapter | `ragspec run` in `examples/tiny_rag` saves scores for each of the four retrieval methods | Not started |
| 6 | Experiments | 4 methods x 3 `top_k` values gives 12 saved runs; going over `max_runs` is refused; one failed run doesn't stop the rest | Not started |
| 7 | `compare` | The 12 runs show in one table, best recall and targets marked; rerunning a saved run gives the same retrieval scores | Not started |
| 8 | `edit` screen | A value can be changed with the keyboard, a bad value is refused with the reason, and comments survive saving | Not started |
| 9 | Beginner README | Someone new can go from install to `compare` using only the README | Not started |
