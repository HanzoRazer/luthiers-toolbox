# work-order-agent

Agent SDK project (`@grok/agent-sdk`). This file is
for coding agents editing the project. The served agent's prompt is
`bot/instructions.md`.

## Purpose

This agent takes a luthiers-toolbox work order, GitHub issue, or chat
description and starts one Cursor cloud agent at the approved commit SHA to
do the work and open a pull request. The launch checkout is that SHA, not the
moving tip of `main`.

- `bot/channels/github.ts` gives the tools read-only access to the
  repository. It ignores every GitHub event.
- `execute_work_order` is the only launch path and needs human approval.
  Keep the cloud extension's own `launch` tool disabled.
- `bot/skills/repo-rules.md` is sent with every launch. Keep it consistent
  with the root `AGENTS.md`.
- Run `npm test` for the lookup and prompt tests in `tests/`.

## Loop

```bash
agent-sdk validate --dir .
agent-sdk info --dir . --json
agent-sdk run --dir . --message "..."
agent-sdk eval --dir .
npm run check
```

Run the CLI under Node, never Bun.

## Layout

- `bot/instructions.md` is the always-on prompt. Keep it short.
- `bot/tools/<name>.ts` is one tool per file. The filename is the tool name.
- `bot/lib/` is shared code. Never discovered.
- `evals/` is filesystem evals (`evals/evals.config.ts` required).
  Not `bot/evals/`. That path is ignored.

## Do not

- Grow host TypeScript for formatting, classification, or reply composition.
  That stays in instructions/skills. Host code owns auth, idempotency,
  evidence seeding, and side-effect gates.
- Add npm deps on a first cut. Stick to what `@grok/agent-sdk` already ships.
- Point `serve` at a parent folder during bring-up. It mounts every sibling.

## Pointers

- Package loop: `node_modules/@grok/agent-sdk/AGENTS.md`
- Skills: `node_modules/@grok/agent-sdk/skills/<name>/SKILL.md`. Read the one that fits the task first:
  `audit`, `cli`, `create-agent`, `debug`, `deploy`, `evals`, `framework-map`, `github`, `hillclimb`, `mcp-auth`, `migrate-v2`, `otel`, `setup-slack`, `setup-teams`, `verify`
- Docs: `npx @grok/agent-sdk docs`
- LLM docs index: `node_modules/@grok/agent-sdk/dist/docs/llms.txt`
