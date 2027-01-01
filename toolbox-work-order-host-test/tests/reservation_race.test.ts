import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DIAGNOSTIC_PREFIX,
  REAL_RESERVATION_PREFIX,
  assertDiagnosticPath,
  conditionalWrite,
  diagnosticPath,
} from "../bot/lib/conditional_files.js";
import { cleanupOwnedRecord, runReservationRace } from "../bot/lib/reservation_race.js";
import { memoryFiles } from "./memory_files.js";

const { default: hostReservationRace } = await import("../bot/tools/host_reservation_race.js");

test("diagnostic paths stay outside the real reservation namespace", () => {
  const runId = "11111111-1111-4111-8111-111111111111";
  const create = diagnosticPath(runId, "create");
  const update = diagnosticPath(runId, "update");
  assert.equal(create.startsWith(DIAGNOSTIC_PREFIX), true);
  assert.equal(update.startsWith(DIAGNOSTIC_PREFIX), true);
  assert.equal(create.startsWith(REAL_RESERVATION_PREFIX), false);
  assert.equal(update.includes("work-order-reservations"), false);
  assert.throws(() => assertDiagnosticPath("work-order-reservations/HanzoRazer%2Fluthiers-toolbox%3A%237.json"));
});

test("unsupported conflict detection refuses the race and writes nothing", async () => {
  const files = memoryFiles(false);
  await assert.rejects(() => runReservationRace(files), /conflict detection/);
  assert.equal(files.writes.length, 0);
  assert.equal(files.providerCalls, 0);
});

test("conditional create produces one winner and one store conflict", async () => {
  const files = memoryFiles(true);
  const result = await runReservationRace(files);
  const wins = result.create.outcomes.filter((outcome) => outcome.won);
  const conflicts = result.create.outcomes.filter((outcome) => outcome.conflict);
  assert.equal(wins.length, 1);
  assert.equal(conflicts.length, 1);
  assert.equal(result.create.overlapped, true);
  assert.equal(result.create.winner?.principal, wins[0]?.principal);
  assert.equal(result.create.key.startsWith(REAL_RESERVATION_PREFIX), false);
  assert.equal(files.providerCalls, 0);
});

test("conditional update rejects the stale ETag and keeps the winner", async () => {
  const files = memoryFiles(true);
  const result = await runReservationRace(files);
  const wins = result.update.outcomes.filter((outcome) => outcome.won);
  const conflicts = result.update.outcomes.filter((outcome) => outcome.conflict);
  assert.equal(wins.length, 1);
  assert.equal(conflicts.length, 1);
  assert.equal(result.update.overlapped, true);
  assert.equal(result.update.winner?.principal, wins[0]?.principal);
  assert.equal(result.update.winner?.value, `${wins[0]?.principal}-update`);
  assert.equal(files.providerCalls, 0);
});

test("a stale ETag write is rejected", async () => {
  const files = memoryFiles(true);
  const runId = "22222222-2222-4222-8222-222222222222";
  const path = diagnosticPath(runId, "update");
  const created = await conditionalWrite(
    files,
    path,
    JSON.stringify({ runId, kind: "update", principal: "seed", value: "seed" }),
    null,
  );
  assert.equal(created.won, true);
  const stale = created.won ? created.stored.etag : "";
  const winner = await conditionalWrite(
    files,
    path,
    JSON.stringify({ runId, kind: "update", principal: "contender-a", value: "a" }),
    stale,
  );
  assert.equal(winner.won, true);
  const loser = await conditionalWrite(
    files,
    path,
    JSON.stringify({ runId, kind: "update", principal: "contender-b", value: "b" }),
    stale,
  );
  assert.equal(loser.won, false);
  assert.equal(JSON.parse((await files.read(path)) ?? "{}").principal, "contender-a");
});

test("cleanup refuses a record the run does not own", async () => {
  const files = memoryFiles(true);
  const owner = "33333333-3333-4333-8333-333333333333";
  const stranger = "44444444-4444-4444-8444-444444444444";
  const path = diagnosticPath(owner, "create");
  await conditionalWrite(
    files,
    path,
    JSON.stringify({ runId: owner, kind: "create", principal: "contender-a", value: "claim" }),
    null,
  );
  const status = await cleanupOwnedRecord(files, path, stranger);
  assert.equal(status, "refused");
  assert.equal(JSON.parse((await files.read(path)) ?? "{}").runId, owner);
});

test("host_reservation_race uses host.files and makes zero provider calls", async () => {
  const execute = hostReservationRace.execute;
  if (execute === undefined) throw new Error("host_reservation_race has no execute handler.");
  const files = memoryFiles(true);
  let githubCalls = 0;
  const result = await execute({} as never, {
    host: {
      files,
      github: {
        getOctokit: async () => {
          githubCalls += 1;
          throw new Error("GitHub must not be called");
        },
      },
    },
  } as never);
  assert.equal(githubCalls, 0);
  assert.equal(files.providerCalls, 0);
  assert.equal((result as { conflictDetection: boolean }).conflictDetection, true);
  for (const path of files.writes) {
    assert.equal(path.startsWith(DIAGNOSTIC_PREFIX), true);
    assert.equal(path.startsWith(REAL_RESERVATION_PREFIX), false);
  }
});
