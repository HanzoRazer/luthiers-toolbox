import assert from "node:assert/strict";
import { test } from "node:test";
import { launchApprovedWorkOrder, type ApprovedLaunchDeps } from "../bot/lib/approved_launch.js";
import { pinnedCloudTarget, WorkOrderError, type RepoReader } from "../bot/lib/work_orders.js";

const approved = "a".repeat(40);
const moved = "b".repeat(40);

function memoryKv() {
  const store = new Map<string, { agentId: string; launched: boolean }>();
  return {
    async get(key: string) {
      return store.get(key);
    },
    async put(key: string, value: { agentId: string; launched: boolean }) {
      store.set(key, value);
    },
  };
}

function reader(overrides: Partial<RepoReader> = {}): RepoReader {
  return {
    mainSha: async () => approved,
    issue: async (number) =>
      number === 7
        ? { number, title: "Bug", body: "Broken", state: "open", url: "https://example/7", isPullRequest: false }
        : undefined,
    file: async () => undefined,
    listMarkdown: async () => [],
    openPullRequests: async () => [],
    ...overrides,
  };
}

function deps(overrides: Partial<ApprovedLaunchDeps> & { launches: string[] }): ApprovedLaunchDeps {
  return {
    reader: reader(),
    kv: memoryKv(),
    getAgent: async (agentId) => ({ agentId, url: "https://example/agent", status: "finished", archived: false }),
    launch: async (request) => {
      overrides.launches.push(request.cloud.repos?.[0]?.startingRef ?? "");
      return { agentId: request.agentId, url: "https://example/agent", status: "running", watching: false };
    },
    ...overrides,
  };
}

const input = {
  title: "Fix issue 7",
  ref: "#7",
  baseSha: approved,
  brief: "Fix the broken issue and verify the regression test.",
  restart: false,
  principal: "user:alice",
};

test("pinnedCloudTarget checks out the approved SHA and rejects a branch name", () => {
  assert.equal(pinnedCloudTarget(approved).repos?.[0]?.startingRef, approved);
  assert.throws(() => pinnedCloudTarget("main"), WorkOrderError);
});

test("a stale base makes no cloud call", async () => {
  const launches: string[] = [];
  const result = await launchApprovedWorkOrder(input, deps({ launches, reader: reader({ mainSha: async () => moved }) }));
  assert.equal(result.launched, false);
  assert.deepEqual(launches, []);
});

test("an unsupported checkout target makes no cloud call", async () => {
  const launches: string[] = [];
  const result = await launchApprovedWorkOrder(
    { ...input, baseSha: "main" },
    deps({ launches, reader: reader({ mainSha: async () => "main" }) }),
  );
  assert.equal(result.launched, false);
  assert.deepEqual(launches, []);
});

test("main moving after validation cannot change the launch checkout", async () => {
  const launches: string[] = [];
  let main = approved;
  const result = await launchApprovedWorkOrder(
    input,
    deps({
      launches,
      reader: reader({ mainSha: async () => main }),
      launch: async (request) => {
        main = moved;
        launches.push(request.cloud.repos?.[0]?.startingRef ?? "");
        return { agentId: request.agentId, url: "https://example/agent", status: "running", watching: false };
      },
    }),
  );
  assert.equal(result.launched, true);
  assert.equal(main, moved);
  assert.deepEqual(launches, [approved]);
});

test("a branch-only issue match prevents a launch", async () => {
  const launches: string[] = [];
  const result = await launchApprovedWorkOrder(
    input,
    deps({
      launches,
      reader: reader({
        openPullRequests: async () => [
          { number: 12, title: "Unrelated title", body: "No closing keyword", url: "https://example/pr/12", branch: "fix/issue-7" },
        ],
      }),
    }),
  );
  assert.equal(result.launched, false);
  assert.deepEqual(launches, []);
  assert.match(result.reason ?? "", /already covers #7/);
});
