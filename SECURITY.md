# Security

## Report a problem

Use [Report a vulnerability](https://github.com/mariano-aguero/gardener/security/advisories/new) and not a public issue. Say what happens, how to repeat it and which version you used.

Only the latest version gets fixes.

## What counts

gardener reads code that may come from anyone, so these are vulnerabilities:

- The script writes in the project, runs something from it, or reads files outside it.
- Text in the project, such as a comment, makes the agent do something that the person did not ask for.

A wrong finding or a bad fix is a normal bug. Use an issue for those.

## When you use it

No instruction can guarantee that an agent ignores what it reads. In code you do not trust, keep the permission prompts of your agent on.
