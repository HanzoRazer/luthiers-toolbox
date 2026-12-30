import assert from "node:assert/strict";
import { mock, test } from "node:test";
import { memoryFiles } from "./memory_files.js";

const approved = "c".repeat(40);
const launches: Array<{ agentId: string; startingRef: string | undefined }> = [];
const agents = new Map<string, { agentId: string; url: string; status: string; archived: boolean; prUrl: null }>();

mock.module("@grok/agent-sdk/extensions/cursor-cloud-agents", {
  namedExports: {
    launchCloudAgent: async (_ctx: unknown, request: { agentId: string; cloud: { repos?: Array<{ startingRef?: string }> } }) => {
      launches.push({ agentId: request.agentId, startingRef: request.cloud.repos?.[0]?.startingRef });
      const agent = { agentId: request.agentId, url: "https://example/agent", status: "running", archived: false, prUrl: null };
      agents.set(request.agentId, agent);
      return { ...agent, watching: false };
    },
    getCloudAgent: async (agentId: string) => {
      const agent = agents.get(agentId);
      if (agent === undefined) {
        const error = new Error("missing") as Error & { status: number };
        error.status = 404;
        throw error;
      }
      return agent;
    },
  },
});

const { default: executeWorkOrder } = await import("../bot/tools/execute_work_order.js");

type LaunchResult = { launched: boolean; reason?: string };

async function runLaunch(files: ReturnType<typeof memoryFiles>, principalId: string, prs: Array<{ number: number; title: string; body: string; branch: string }> = []): Promise<LaunchResult> {
  const execute = executeWorkOrder.execute;
  if (execute === undefined) throw new Error("execute_work_order has no execute handler.");
  return (await execute(call as never, ctx(files, principalId, prs) as never)) as LaunchResult;
}

function octokit(branchPrs: Array<{ number: number; title: string; body: string; branch: string }> = []) {
  return {
    rest: {
      git: {
        getRef: async () => ({ data: { object: { sha: approved } } }),
      },
      issues: {
        get: async ({ issue_number }: { issue_number: number }) => ({
          data: {
            number: issue_number,
            title: "Bug",
            body: "Broken",
            state: "open",
            html_url: "https://example/7",
          },
        }),
      },
      pulls: { list: async () => undefined },
    },
    paginate: async () =>
      branchPrs.map((pr) => ({
        number: pr.number,
        title: pr.title,
        html_url: `https://example/pr/${pr.number}`,
        head: { ref: pr.branch },
        body: pr.body,
      })),
  };
}

function ctx(files: ReturnType<typeof memoryFiles>, principalId: string, prs: Array<{ number: number; title: string; body: string; branch: string }> = []) {
  return {
    session: {
      id: `ses-${principalId}`,
      purpose: "chat",
      channelId: "http",
      auth: { principalType: "user", principalId },
    },
    host: {
      github: { getOctokit: async () => octokit(prs) },
      files,
    },
  };
}

const call = {
  title: "Fix issue 7",
  ref: "#7",
  baseSha: approved,
  brief: "Fix the broken issue and verify the regression test.",
  restart: false,
};

test("execute_work_order pins the approved SHA and claims one reservation", async () => {
  launches.length = 0;
  agents.clear();
  const files = memoryFiles();
  const [alice, bob] = await Promise.all([runLaunch(files, "alice"), runLaunch(files, "bob")]);
  assert.equal(launches.length, 1);
  assert.equal(launches[0]?.startingRef, approved);
  assert.equal([alice.launched, bob.launched].filter(Boolean).length, 1);
});

test("execute_work_order refuses a branch-only overlap before any provider call", async () => {
  launches.length = 0;
  agents.clear();
  const result = await runLaunch(memoryFiles(), "alice", [
    { number: 12, title: "Unrelated", body: "No closing keyword", branch: "fix/issue-7" },
  ]);
  assert.equal(result.launched, false);
  assert.deepEqual(launches, []);
});
