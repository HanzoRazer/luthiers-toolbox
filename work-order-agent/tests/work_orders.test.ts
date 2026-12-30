import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildPrompt,
  parseRef,
  registryEntries,
  resolveWorkOrder,
  summarizePullRequests,
  WorkOrderError,
  type RepoReader,
} from "../bot/lib/work_orders.js";

const sha = "0".repeat(40);
const files: Record<string, string> = {
  "SPRINTS.md": [
    "| MAINT-001 | One | QUEUED |",
    "| MAINT-0010 | Other | QUEUED |",
    "### MAINT-001 — One",
    "Body",
    "#### Detail",
    "More",
    "### MAINT-0010 — Other",
    "Elsewhere",
  ].join("\n"),
  "docs/handoffs/MAINT_001_HANDOFF.md": "# Handoff",
  "docs/handoffs/XMAINT_001_HANDOFF.md": "# Unrelated",
};
const reader: RepoReader = {
  mainSha: async () => sha,
  issue: async (number) =>
    number === 7 ? { number, title: "Bug", body: "Broken", state: "open", url: "https://example/7", isPullRequest: false } : undefined,
  file: async (path) => files[path],
  listMarkdown: async (dir) => Object.keys(files).filter((path) => path.startsWith(`${dir}/`)),
  openPullRequests: async () => [],
};

test("parseRef accepts ids, issues, and paths in this repository", () => {
  assert.deepEqual(parseRef("maint_001"), { kind: "order", id: "MAINT-001" });
  assert.deepEqual(parseRef("#7"), { kind: "issue", number: 7 });
  assert.deepEqual(parseRef("https://github.com/HanzoRazer/luthiers-toolbox/blob/main/docs/a.md"), { kind: "file", path: "docs/a.md" });
  assert.throws(() => parseRef("../secrets"), WorkOrderError);
  assert.throws(() => parseRef("https://github.com/other/repo/issues/1"), WorkOrderError);
});

test("registryEntries takes only the matching row and section", () => {
  const entries = registryEntries(files["SPRINTS.md"], "MAINT-001");
  assert.match(entries, /\| MAINT-001 \|/);
  assert.match(entries, /More/);
  assert.doesNotMatch(entries, /Other/);
});

test("resolveWorkOrder combines the registry and matching handoffs", async () => {
  const order = await resolveWorkOrder(reader, "MAINT-001", sha);
  assert.deepEqual(order.paths, ["SPRINTS.md", "docs/handoffs/MAINT_001_HANDOFF.md"]);
  await assert.rejects(resolveWorkOrder(reader, "MISSING-001", sha), WorkOrderError);
});

test("summarizePullRequests flags overlapping pull requests", async () => {
  const pr = (number: number, title: string, body = "") => ({ number, title, body, url: `u${number}`, branch: `b${number}` });
  const order = await resolveWorkOrder(reader, "MAINT-001", sha);
  assert.deepEqual(summarizePullRequests([pr(1, "maint-001 fix"), pr(2, "MAINT-0010 fix")], order).matching.map((p) => p.number), [1]);
  const issue = await resolveWorkOrder(reader, "#7", sha);
  const prs = [pr(3, "Fix", "Fixes #7"), pr(4, "Other", "See #7"), pr(5, "Other", "Closes #70")];
  assert.deepEqual(summarizePullRequests(prs, issue).matching.map((p) => p.number), [3]);
});

test("summarizePullRequests matches an issue id in the head branch only on a boundary", async () => {
  const issue = await resolveWorkOrder(reader, "#7", sha);
  const branchPr = (number: number, branch: string) => ({
    number,
    title: "Unrelated title",
    body: "No closing keyword",
    url: `u${number}`,
    branch,
  });
  const matched = summarizePullRequests(
    [branchPr(7, "fix/issue-7"), branchPr(70, "fix/issue-70"), branchPr(17, "fix/issue-17"), branchPr(8, "fix/issue-7-retry")],
    issue,
  ).matching.map((p) => p.number);
  assert.deepEqual(matched, [7, 8]);
});

test("buildPrompt carries rules and a grounding request", async () => {
  const order = await resolveWorkOrder(reader, "#7", sha);
  const prompt = buildPrompt({ orderId: order.key, title: "Bug", brief: "Fix it", sha, order });
  assert.match(prompt, /Never merge the pull request/);
  assert.match(prompt, /grounding_request_v0\.1/);
  assert.doesNotMatch(prompt, /^description:/m);
});
