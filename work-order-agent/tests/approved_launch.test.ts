import assert from "node:assert/strict";
import { test } from "node:test";
import { launchApprovedWorkOrder, type ApprovedLaunchDeps } from "../bot/lib/approved_launch.js";
import { readReservation, reservationPath } from "../bot/lib/launch_reservations.js";
import { pinnedCloudTarget, WorkOrderError, type RepoReader } from "../bot/lib/work_orders.js";
import { memoryFiles } from "./memory_files.js";

const approved = "a".repeat(40);
const moved = "b".repeat(40);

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
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  return {
    reader: reader(),
    files: memoryFiles(),
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      overrides.launches.push(request.cloud.repos?.[0]?.startingRef ?? "");
      const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false };
      agents.set(request.agentId, agent);
      return { ...agent, watching: false };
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
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const result = await launchApprovedWorkOrder(
    input,
    deps({
      launches,
      reader: reader({ mainSha: async () => main }),
      getAgent: async (agentId) => {
        const agent = agents.get(agentId);
        if (agent === undefined) {
          const error = new Error("missing") as Error & { status: number };
          error.status = 404;
          throw error;
        }
        return agent;
      },
      launch: async (request) => {
        main = moved;
        launches.push(request.cloud.repos?.[0]?.startingRef ?? "");
        const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false };
        agents.set(request.agentId, agent);
        return { ...agent, watching: false };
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

test("a store without conflict detection makes no cloud call", async () => {
  const launches: string[] = [];
  const result = await launchApprovedWorkOrder(input, deps({ launches, files: memoryFiles(false) }));
  assert.equal(result.launched, false);
  assert.deepEqual(launches, []);
  assert.match(result.reason ?? "", /atomically/);
});

test("two users approving the same order produce one provider call", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const shared = deps({
    launches,
    files,
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      launches.push(request.agentId);
      await new Promise((resolve) => setTimeout(resolve, 20));
      const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false };
      agents.set(request.agentId, agent);
      return { ...agent, watching: false };
    },
  });
  const [alice, bob] = await Promise.all([
    launchApprovedWorkOrder({ ...input, principal: "user:alice" }, shared),
    launchApprovedWorkOrder({ ...input, principal: "user:bob" }, shared),
  ]);
  assert.equal(launches.length, 1);
  assert.equal([alice.launched, bob.launched].filter(Boolean).length, 1);
  const stored = await readReservation(files, "#7");
  assert.equal(stored?.reservation.repository, "HanzoRazer/luthiers-toolbox");
  assert.equal(stored?.reservation.workOrderId, "#7");
  assert.equal(stored?.reservation.attemptId, launches[0]);
  assert.ok(stored?.reservation.approver === "user:alice" || stored?.reservation.approver === "user:bob");
  assert.equal(stored?.reservation.approvedSha, approved);
});

test("a lost launch response is reconciled and not launched again", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const shared = deps({
    launches,
    files,
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      launches.push(request.agentId);
      agents.set(request.agentId, { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false });
      throw new Error("response lost");
    },
  });
  await assert.rejects(launchApprovedWorkOrder(input, shared), /response lost/);
  const retry = await launchApprovedWorkOrder({ ...input, principal: "user:bob" }, shared);
  assert.equal(retry.launched, false);
  assert.equal(launches.length, 1);
  assert.match(retry.reason ?? "", /already has a cloud agent/);
});

test("an unverified launch outcome refuses a second provider call", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const shared = deps({
    launches,
    files,
    getAgent: async () => {
      throw new Error("status unavailable");
    },
    launch: async (request) => {
      launches.push(request.agentId);
      throw new Error("response lost");
    },
  });
  await assert.rejects(launchApprovedWorkOrder(input, shared), /response lost/);
  const retry = await launchApprovedWorkOrder({ ...input, principal: "user:bob" }, shared);
  assert.equal(retry.launched, false);
  assert.equal(launches.length, 1);
  assert.match(retry.reason ?? "", /could not be verified/);
});

test("a resumed reserved launch records the current caller and approved SHA", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const oldSha = "b".repeat(40);
  const attemptId = "bc-22222222-2222-4222-8222-222222222222";
  await files.write(
    reservationPath("#7"),
    JSON.stringify({
      repository: "HanzoRazer/luthiers-toolbox",
      workOrderId: "#7",
      attemptId,
      approver: "user:alice",
      approvedSha: oldSha,
      state: "reserved",
    }),
    { scope: "deployment", ifMatch: null },
  );
  const result = await launchApprovedWorkOrder(
    { ...input, principal: "user:bob" },
    deps({
      launches,
      files,
      getAgent: async () => {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      },
      launch: async (request) => {
        launches.push(request.cloud.repos?.[0]?.startingRef ?? "");
        return { agentId: request.agentId, url: "https://example/agent", status: "running", watching: false };
      },
    }),
  );
  assert.equal(result.launched, true);
  assert.deepEqual(launches, [approved]);
  const stored = await readReservation(files, "#7");
  assert.equal(stored?.reservation.approver, "user:bob");
  assert.equal(stored?.reservation.approvedSha, approved);
  assert.equal(stored?.reservation.attemptId, attemptId);
});

test("a write between reservation read and stat still produces one provider call", async () => {
  const inner = memoryFiles();
  const attemptId = "bc-33333333-3333-4333-8333-333333333333";
  await inner.write(
    reservationPath("#7"),
    JSON.stringify({
      repository: "HanzoRazer/luthiers-toolbox",
      workOrderId: "#7",
      attemptId,
      approver: "user:alice",
      approvedSha: approved,
      state: "reserved",
    }),
    { scope: "deployment", ifMatch: null },
  );

  let releaseBob: () => void = () => {};
  const bobGate = new Promise<void>((resolve) => {
    releaseBob = resolve;
  });
  let signalBob: () => void = () => {};
  const bobAtRead = new Promise<void>((resolve) => {
    signalBob = resolve;
  });
  let paused = false;

  let releaseAliceLaunch: () => void = () => {};
  const aliceLaunchGate = new Promise<void>((resolve) => {
    releaseAliceLaunch = resolve;
  });
  let signalAliceLaunch: () => void = () => {};
  const aliceInLaunch = new Promise<void>((resolve) => {
    signalAliceLaunch = resolve;
  });

  const files = {
    entries: inner.entries,
    capabilities: inner.capabilities,
    async read(path: string, options?: { scope: "deployment" }) {
      const text = await inner.read(path, options);
      if (!paused && text?.includes('"state":"reserved"')) {
        paused = true;
        signalBob();
        await bobGate;
      }
      return text;
    },
    stat: (path: string, options?: { scope: "deployment" }) => inner.stat(path, options),
    write: (path: string, data: string, options?: { scope: "deployment"; ifMatch?: string | null }) =>
      inner.write(path, data, options),
  };

  const launches: string[] = [];
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const shared = deps({
    launches,
    files,
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      launches.push(request.agentId);
      if (launches.length === 1) {
        signalAliceLaunch();
        await aliceLaunchGate;
      }
      agents.set(request.agentId, { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false });
      return { agentId: request.agentId, url: "https://example/agent", status: "running", watching: false };
    },
  });

  const bob = launchApprovedWorkOrder({ ...input, principal: "user:bob" }, shared);
  await bobAtRead;
  const alice = launchApprovedWorkOrder({ ...input, principal: "user:alice" }, shared);
  await aliceInLaunch;
  releaseBob();
  const bobResult = await bob.then(
    (value) => value,
    () => ({ launched: false as const }),
  );
  releaseAliceLaunch();
  const aliceResult = await alice.then(
    (value) => value,
    () => ({ launched: false as const }),
  );
  assert.equal(launches.length, 1);
  assert.equal([aliceResult.launched, bobResult.launched].filter(Boolean).length, 1);
});

test("a reserved attempt that never reached the provider is resumed once", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const attemptId = "bc-11111111-1111-4111-8111-111111111111";
  await files.write(
    reservationPath("#7"),
    JSON.stringify({
      repository: "HanzoRazer/luthiers-toolbox",
      workOrderId: "#7",
      attemptId,
      approver: "user:alice",
      approvedSha: approved,
      state: "reserved",
    }),
    { scope: "deployment", ifMatch: null },
  );
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const shared = deps({
    launches,
    files,
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      launches.push(request.agentId);
      const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false };
      agents.set(request.agentId, agent);
      return { ...agent, watching: false };
    },
  });
  const [alice, bob] = await Promise.all([
    launchApprovedWorkOrder(input, shared),
    launchApprovedWorkOrder({ ...input, principal: "user:bob" }, shared),
  ]);
  assert.equal(launches.length, 1);
  assert.equal(launches[0], attemptId);
  assert.equal([alice.launched, bob.launched].filter(Boolean).length, 1);
});

test("a restart races to one new attempt only after the earlier run stopped", async () => {
  const launches: string[] = [];
  const files = memoryFiles();
  const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean }>();
  const shared = deps({
    launches,
    files,
    getAgent: async (agentId) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
    launch: async (request) => {
      launches.push(request.agentId);
      const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false };
      agents.set(request.agentId, agent);
      return { ...agent, watching: false };
    },
  });
  const first = await launchApprovedWorkOrder(input, shared);
  assert.equal(first.launched, true);
  const activeRestart = await launchApprovedWorkOrder({ ...input, restart: true, principal: "user:bob" }, shared);
  assert.equal(activeRestart.launched, false);
  assert.equal(launches.length, 1);

  const previous = agents.get(first.agentId ?? "");
  if (previous) previous.status = "finished";
  const [alice, bob] = await Promise.all([
    launchApprovedWorkOrder({ ...input, restart: true, principal: "user:alice" }, shared),
    launchApprovedWorkOrder({ ...input, restart: true, principal: "user:bob" }, shared),
  ]);
  assert.equal(launches.length, 2);
  assert.equal([alice.launched, bob.launched].filter(Boolean).length, 1);
});
