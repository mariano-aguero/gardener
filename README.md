![gardener: finds the weeds AI leaves in your code](https://raw.githubusercontent.com/mariano-aguero/gardener/main/docs/assets/banner.png)

# gardener

[![ci](https://github.com/mariano-aguero/gardener/actions/workflows/ci.yml/badge.svg)](https://github.com/mariano-aguero/gardener/actions/workflows/ci.yml)
[![pypi](https://img.shields.io/pypi/v/code-gardener)](https://pypi.org/project/code-gardener/)
![python](https://img.shields.io/badge/python-%E2%89%A53.10-3776AB?logo=python&logoColor=white)
![dependencies](https://img.shields.io/badge/dependencies-none-2ea44f)
![typescript](https://img.shields.io/badge/TypeScript-supported-3178C6?logo=typescript&logoColor=white)
![javascript](https://img.shields.io/badge/JavaScript-supported-F7DF1E?logo=javascript&logoColor=black)
[![agents](https://img.shields.io/badge/agents-Claude%20Code%20%7C%20Codex%20%7C%20Copilot%20%7C%20Gemini-7c3aed)](#quick-start)
[![license](https://img.shields.io/badge/license-MIT-blue)](https://github.com/mariano-aguero/gardener/blob/main/LICENSE)

A plugin for AI coding agents that finds and removes the weeds AI leaves in your code.

A weed is code that says or proves nothing: a comment that repeats the line below, a test that passes when the code is broken, an error that nobody hears about. Agents copy what they find in a project, so the ones that stay spread.

## Quick start

Needs Python 3.10 or later. Install it in your agent:

| Agent | Install |
|---|---|
| Claude Code | `/plugin marketplace add mariano-aguero/gardener`<br>`/plugin install gardener@gardener` |
| Codex | `codex plugin marketplace add mariano-aguero/gardener`<br>`codex plugin add gardener@gardener` |
| GitHub Copilot CLI | `copilot plugin marketplace add mariano-aguero/gardener`<br>`copilot plugin install gardener@gardener` |
| Gemini CLI | `gemini extensions install https://github.com/mariano-aguero/gardener` |
| Cursor, OpenCode and others | `npx skills add mariano-aguero/gardener` |

Then call it in your project:

| Agent | Call |
|---|---|
| Claude Code | `/gardener:gardener` |
| Codex | `$gardener:gardener` |
| Copilot CLI, Gemini CLI, Cursor | `/gardener` |
| OpenCode | `@gardener` |

After the name, say what to read:

```
/gardener --since main        only the files you changed
/gardener src/payments        one folder
/gardener                     the whole project, in parts
```

It runs only when you ask, and it changes nothing before you choose. Gemini CLI has no setting for the first part, so there the agent may offer to run it, and asks you before it does.

### As a command

The script that chooses the files also works alone. It uses no agent and no model, and it only reads:

```bash
uv tool install code-gardener
gardener path/to/project --since main
```

It lists which files to read first and marks lines that look suspicious. Most weeds have no mark, so finding them still takes a reader.

## Example

This test passes:

```ts
test("total adds the tax", () => {
  assert.equal(total(items), Math.round(subtotal(items) * (1 + VAT)))
})
```

It also passes with the wrong tax, because the expected value uses the same `VAT` as the code. gardener reports it, and if you accept, it writes the number:

```ts
test("total adds the tax", () => {
  assert.equal(total(items), 2823)
})
```

Then it breaks `VAT` on purpose to check that the old test passes and the new one fails.

## How it works

1. **Choose.** A Python script orders the files and marks lines that look suspicious. It only reads.
2. **Read.** The agent reads those files whole, about 4,000 lines at a time, and decides with the rules of your project in hand.
3. **Show.** You get a numbered list: where it is, what is wrong and the fix. Then it stops.
4. **Fix.** It fixes what you chose, one by one, and runs your checks after each. It undoes a fix that breaks a check or makes the code harder to follow.
5. **Keep it out.** When a kind of weed repeats, it proposes a type, a lint rule or a test that fails on new ones.

It does not commit unless you ask.

## What it looks for

| | Weeds |
|---|---|
| **Comments** | Repeat the code, contradict it, tell its history, excuse a workaround, or keep old code |
| **Tests** | Check nothing, do not check what their name says, compare a value with itself, test their own mock, or compute the expected value with the code under test |
| **Code** | Hidden errors, conditions that never change, cases that cannot happen, casts that turn the type check off, copied functions, code that nothing uses, and abstractions that nobody needs |

The full list, with what is not a weed in each case, is in [the skill](https://github.com/mariano-aguero/gardener/blob/main/skills/gardener/SKILL.md).

## How well it works

The first two were measured on six public projects, and the last one on another project.

| Question | Result |
|---|---|
| When it reports a weed, is it one? | A person agreed with 52 of 52, in the [first](https://github.com/mariano-aguero/gardener/blob/main/docs/trials/2026-12-29.md) and [second](https://github.com/mariano-aguero/gardener/blob/main/docs/trials/2026-12-29-second.md) trials |
| How much does it find? | [About half](https://github.com/mariano-aguero/gardener/blob/main/docs/trials/2026-12-29-missed.md) of what a separate reading of the same files found |
| Do the fixes break anything? | [No](https://github.com/mariano-aguero/gardener/blob/main/docs/trials/2026-12-29-fixes.md): 23 fixes in one project, and all its checks pass. One of them made the code harder to read |

The first result comes from an earlier version that judged only the marked lines. The current one reads whole files and finds more, and nobody has marked its findings yet.

## Limits

- It misses weeds. A second run on the same files can find others.
- It reads a lot: 25 files took between 250,000 and 300,000 tokens. Start with `--since` or one folder.
- The fixes were tried on one real project and a small sample.
- All the trials ran in Claude Code. In Codex, Copilot CLI, Gemini CLI and `npx skills` only the install was tried, not a whole run.
- TypeScript and JavaScript only.

## Development

Needs [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run mypy
uv run ruff check
```

To try a local copy in Claude Code: `claude --plugin-dir path/to/gardener`.

## Contributing

Report a [wrong finding or a missed weed](https://github.com/mariano-aguero/gardener/issues/new/choose): those help the most. To change the code, read [CONTRIBUTING.md](https://github.com/mariano-aguero/gardener/blob/main/CONTRIBUTING.md). For a security problem, read [SECURITY.md](https://github.com/mariano-aguero/gardener/blob/main/SECURITY.md).

## License

[MIT](https://github.com/mariano-aguero/gardener/blob/main/LICENSE)
