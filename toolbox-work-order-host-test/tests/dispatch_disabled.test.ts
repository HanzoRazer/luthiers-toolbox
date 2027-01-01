import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const botRoot = join(root, "bot");

const { default: executeWorkOrder } = await import("../bot/tools/execute_work_order.js");
const { default: hostConflictDetection } = await import("../bot/tools/host_conflict_detection.js");
const { default: hostReservationRace } = await import("../bot/tools/host_reservation_race.js");

function walk(dir: string): string[] {
  const entries = readdirSync(dir);
  const files: string[] = [];
  for (const entry of entries) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) files.push(...walk(path));
    else files.push(path);
  }
  return files;
}

function throwingHost(conflictDetection: boolean) {
  const writes: string[] = [];
  return {
    writes,
    host: {
      github: {
        getOctokit: async () => {
          throw new Error("GitHub must not be called");
        },
      },
      files: {
        capabilities: { conflictDetection, materialized: false },
        read: async () => {
          throw new Error("host.files.read must not be called");
        },
        write: async (path: string) => {
          writes.push(path);
          throw new Error("host.files.write must not be called");
        },
        remove: async () => {
          throw new Error("host.files.remove must not be called");
        },
        list: async () => {
          throw new Error("host.files.list must not be called");
        },
      },
    },
  };
}

test("execute_work_order refuses even when conflictDetection is true", async () => {
  const execute = executeWorkOrder.execute;
  if (execute === undefined) throw new Error("execute_work_order has no execute handler.");
  const fixture = throwingHost(true);
  const result = await execute(
    {
      title: "Fix issue 7",
      ref: "#7",
      baseSha: "c".repeat(40),
      brief: "This call must refuse before any GitHub or provider work.",
      restart: false,
    } as never,
    {
      session: { id: "ses-test", purpose: "chat", channelId: "http", auth: null },
      host: fixture.host,
    } as never,
  );
  assert.deepEqual(result, {
    launched: false,
    reason: "Launch dispatch is disabled on this test deployment.",
  });
  assert.deepEqual(fixture.writes, []);
});

test("host_conflict_detection reports the flag and does not write", async () => {
  const execute = hostConflictDetection.execute;
  if (execute === undefined) throw new Error("host_conflict_detection has no execute handler.");
  const fixture = throwingHost(true);
  const result = await execute({} as never, { host: fixture.host } as never);
  assert.deepEqual(result, { conflictDetection: true });
  assert.deepEqual(fixture.writes, []);
});

test("the test artifact has no launch, steer, GitHub, or peer-agent path", () => {
  const files = walk(botRoot);
  const relative = files.map((path) => path.slice(botRoot.length + 1).replaceAll("\\", "/"));
  assert.equal(typeof hostReservationRace.execute, "function");
  assert.equal(relative.includes("channels/github.ts"), false);
  assert.equal(relative.some((path) => path.startsWith("extensions/")), false);
  assert.equal(relative.some((path) => path.includes("connections/")), false);
  assert.equal(relative.some((path) => path.startsWith("schedules/")), false);

  const forbidden = [
    "launchCloudAgent",
    "cursor-cloud-agents",
    "githubChannel",
    "defineConnection",
    "cloud__launch",
    "cloud__reply",
    "autoCreatePR",
  ];
  for (const file of files) {
    const text = readFileSync(file, "utf8");
    for (const needle of forbidden) {
      assert.equal(text.includes(needle), false, `${file} contains ${needle}`);
    }
  }
});
