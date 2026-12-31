# Contributing

The most useful contribution is a finding that was wrong, or a weed that gardener did not see. There is an [issue form](https://github.com/mariano-aguero/gardener/issues/new/choose) for each one.

For a larger change, such as a new kind of weed or another language, open an issue first.

## Set up

Needs Python 3.10 or later and [uv](https://docs.astral.sh/uv/). The tests do not run on Python 3.10.0, because pytest fails there.

```bash
uv sync
uv run pytest
uv run mypy
uv run ruff check
uv run ruff format
```

CI runs the same checks on Python 3.10, 3.12 and 3.14.

## Where things are

- `skills/gardener/SKILL.md`: the steps the agent follows, and what is and is not a weed.
- `skills/gardener/agents/openai.yaml`: tells Codex to run the skill only when the person asks. Claude Code, Copilot CLI, Cursor and OpenCode read that from `SKILL.md`.
- `gemini-extension.json`: lets Gemini CLI install it.
- `skills/gardener/scripts/code_gardener/files.py`: orders the files and marks the hints.
- `skills/gardener/scripts/code_gardener/lexer.py`: splits the code into tokens.
- `skills/gardener/scripts/files.py`: runs the first one from the skill, without installing anything.
- `tests/`: tests of the scripts.
- `docs/trials/`: what was measured on public projects, and how.

## Changing the script

- It only reads files. It never writes in the project or runs anything from it.
- It uses the standard library and nothing else.
- A new hint needs a test with code it must mark and a test with similar code it must leave alone.
- A hint may be wrong, because the agent reads the code afterwards. One that is almost always wrong wastes that reading, so try it on a real project first.

## Changing the skill

Tests do not cover the skill. Run it on a real project before and after the change, and say in the pull request what changed in the findings. Name the project only if it is public.

To run your copy in Claude Code: `claude --plugin-dir path/to/gardener`.

## Pull requests

- One change per pull request.
- Commits and titles follow [Conventional Commits](https://www.conventionalcommits.org), such as `fix: skip generated files`.
- Read what you send, however it was written. You should be able to explain every line.

By contributing you agree that your work is published under the [MIT license](LICENSE).
