---
description: "Use when scoping a luthiers-toolbox work order or checking a finished run. These are the rules every cloud agent receives."
---

# luthiers-toolbox rules for this work order

Follow `AGENTS.md` and `CLAUDE.md` in the repository. If this brief conflicts with either of them, stop and report the conflict.

## Before changing code

1. Stay on the approved commit SHA named in this brief. Do not move the checkout to a newer `origin/main`. Start one new branch from that SHA. Do not base this work on another branch or on an unmerged pull request.
2. Run the Grounding Agent check included in this brief. If the decision is not `PROCEED`, stop and report the failing claims. Do not edit the request to make it pass.
3. Reproduce the bug or re-derive the work order's claims against current `main`. If the problem is already fixed, or the order's premise is false, stop and report the evidence.
4. Check every open pull request, including the files it changes, for overlap with this work. If one overlaps, stop and report that pull request.
5. If the change needs an owner ruling, such as surfaces a governance document does not authorize, a `LOCKED` protected path, or removing or replacing a canonical implementation, stop and ask.

## While changing code

6. Do this one dev order only. Leave unrelated fixes for a separate order and mention them in your report.
7. Keep `FENCE_REGISTRY.json` boundaries and the protected paths intact. Do not weaken a CI gate, a safety check, or a baseline to get a green run.
8. Add or update tests for the behavior you change.
9. Add this change's own manifest under `.cbsp21/patches/`, following `.cbsp21/patch_input.schema.json` and a recent manifest.
10. Run the checks in the "Verifying locally" section of `AGENTS.md`, from the directory each check requires, plus the tests for the code you touched. For client changes, also run the `packages/client` checks.
11. Terminate only processes you started, by process ID.

## Finishing

12. Commit, push the branch, and open one pull request against `main` using `.github/PULL_REQUEST_TEMPLATE.md`. Name this work order in the pull request title or description.
13. If `main` moves while the branch is open, merge `origin/main`. Do not rebase and do not force-push.
14. Never merge the pull request, never enable auto-merge, never push to `main`, and never deploy.
15. End with a short report: the outcome, the pull request link, what changed, the commands you ran and their results, and anything that needs an owner decision.
