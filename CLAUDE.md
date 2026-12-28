# RagSpec

One YAML file per RAG project, where every setting shows its purpose, allowed values and default. People, including beginners, use it to see what a RAG is doing, change it safely and compare experiments. The first supported framework is AutoRAG 0.3.x (its Python "legacy" version), with local Ollama models.

## Handoff between sessions

- At the start of a session, read `HANDOFF.md` if it exists. It says what was asked for, what is done, what isn't, and why. Check it against `git log` and the open pull requests, which may be newer.
- When the user asks for the handoff to be updated, rewrite it to match the current state: what they asked for, what was done, what was not done and why, and changes to the plan. Write it for a model that knows nothing about the project.
- It stays on the user's computer (ignored through `.git/info/exclude`) because the repo is public. Don't commit it.

## Commands

- `uv sync`: install (add `--extra autorag` to run RAG trials)
- `uv run pytest -n 4`: run the tests
- `uv run --extra autorag pytest -m autorag -s`: run one real AutoRAG trial (about a minute; needs Ollama)
- `uv run ruff check . && uv run ruff format .`: lint and format
- `uv run ragspec --help`: the tool itself

## Rules

- Never push to `main`. Create a branch, push it, and open a pull request with `gh pr create`. A hook enforces this.
- Every setting needs a description, a type, allowed values and a default, all in the spec file. Don't repeat them in code.
- Allowed values are enforced. "Try" values are only suggestions for learners.
- Settings are what you choose; recall and precision are results. Goals for results go under `targets`.
- Keep `rag.yaml` plain YAML (no custom tags) so other languages can read it.
- Error messages name the setting, the rule and the value given, in words a beginner understands.
- Write the test first.

## Large tasks: work in checkpoints

This applies to any large task or feature, including when the user has just approved a plan. Small checks and quick fixes don't need it.

1. **Split first.** Before writing code, break the task into checkpoints and list them in `CHECKPOINTS.md`. Give each one a verifiable goal: a command to run or a behaviour to see that shows whether it is done.
2. **One at a time.** Work only on the current checkpoint. Don't start later ones or build the whole project in one go.
3. **Prove it.** Run the checkpoint's check and record the actual result.
4. **Review it.** Start a subagent to review the checkpoint's code. Give it the checkpoint's goal and the diff, and ask it to look for:
   - **Goal drift:** does the work match the checkpoint's goal and the user's request, with nothing missing and nothing extra?
   - **Logic bugs:** wrong results, missed edge cases, tests that don't prove what they claim.
   - **UI bugs**, if the checkpoint has a user interface (including terminal screens), and **security gaps**, if it handles anything security-related such as secrets, permissions, user input that gets executed, or network access.
5. **Fix and report.** Fix the real problems, rerun the check, and tell the user the result, what the review found and how to try it. Wait for their go-ahead before the next checkpoint.
