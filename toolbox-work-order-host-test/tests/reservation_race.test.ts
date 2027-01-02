import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DIAGNOSTIC_PREFIX,
  REAL_RESERVATION_PREFIX,
  diagnosticStoragePath,
  diagnosticWorkOrderId,
  productionPathFor,
  scopedDiagnosticFiles,
} from "../bot/lib/conditional_files.js";
import {
  claimReservation,
  readReservation,
  reservationPath,
  updateReservation,
} from "../bot/lib/launch_reservations.js";
import { cleanupOwnedRecord, runReservationRace } from "../bot/lib/reservation_race.js";
import { REPOSITORY } from "../bot/lib/work_orders.js";
import { memoryFiles } from "./memory_files.js";

const { default: hostReservationRace } = await import("../bot/tools/host_reservation_race.js");

test("the scoped wrapper maps only this run and refuses every other path", async () => {
  const host = memoryFiles(true);
  const runId = "11111111-1111-4111-8111-111111111111";
  const files = scopedDiagnosticFiles(host, runId);
  const createPath = productionPathFor(runId, "create");
  assert.equal(createPath.startsWith(REAL_RESERVATION_PREFIX), true);
  assert.equal(diagnosticStoragePath(runId, "create").startsWith(DIAGNOSTIC_PREFIX), true);
  await files.write(createPath, "{}", { scope: "deployment", ifMatch: null });
  assert.deepEqual(host.writes, [diagnosticStoragePath(runId, "create")]);
  assert.equal(host.writeCalls[0]?.scope, "deployment");
  assert.equal(host.writeCalls[0]?.ifMatch, null);
  await assert.rejects(() => files.write(reservationPath("#7"), "{}", { scope: "deployment", ifMatch: null }));
  await assert.rejects(() => files.read("work-order-reservations/other.json", { scope: "deployment" }));
  assert.equal(host.writes.length, 1);
  assert.equal(host.writes.some((path) => path.startsWith(REAL_RESERVATION_PREFIX)), false);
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
  assert.equal(result.adapter, "launch_reservations");
  assert.equal(wins.length, 1);
  assert.equal(conflicts.length, 1);
  assert.equal(result.create.overlapped, true);
  assert.equal(result.create.winner?.attemptId, wins[0]?.principal);
  assert.equal(result.create.key.startsWith(REAL_RESERVATION_PREFIX), false);
  assert.equal(files.writes.every((path) => path.startsWith(DIAGNOSTIC_PREFIX)), true);
  assert.equal(files.writeCalls.some((call) => call.ifMatch === null && call.scope === "deployment"), true);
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
  assert.equal(result.update.winner?.attemptId, wins[0]?.principal);
  assert.equal(result.update.winner?.state, "launching");
  assert.equal(
    files.writeCalls.filter((call) => call.path === result.update.key && call.ifMatch === result.update.sharedEtag).length,
    2,
  );
  assert.equal(files.providerCalls, 0);
});

test("a stale ETag update is rejected by the production adapter", async () => {
  const host = memoryFiles(true);
  const runId = "22222222-2222-4222-8222-222222222222";
  const files = scopedDiagnosticFiles(host, runId);
  const workOrderId = diagnosticWorkOrderId(runId, "update");
  const created = await claimReservation(files, {
    repository: REPOSITORY,
    workOrderId,
    attemptId: "seed",
    approver: "seed",
    approvedSha: "0".repeat(40),
    state: "reserved",
  });
  assert.equal(created.claimed, true);
  const stale = created.claimed ? created.stored.etag : "";
  await updateReservation(
    files,
    {
      repository: REPOSITORY,
      workOrderId,
      attemptId: "contender-a",
      approver: "contender-a",
      approvedSha: "0".repeat(40),
      state: "launching",
    },
    stale,
  );
  await assert.rejects(
    () =>
      updateReservation(
        files,
        {
          repository: REPOSITORY,
          workOrderId,
          attemptId: "contender-b",
          approver: "contender-b",
          approvedSha: "0".repeat(40),
          state: "launching",
        },
        stale,
      ),
    (error: unknown) => typeof error === "object" && error !== null && "name" in error && error.name === "FileConflictError",
  );
  const stored = await readReservation(files, workOrderId);
  assert.equal(stored?.reservation.attemptId, "contender-a");
});

test("cleanup refuses a record the run does not own", async () => {
  const host = memoryFiles(true);
  const owner = "33333333-3333-4333-8333-333333333333";
  const stranger = "44444444-4444-4444-8444-444444444444";
  const ownerFiles = scopedDiagnosticFiles(host, owner);
  const workOrderId = diagnosticWorkOrderId(owner, "create");
  await claimReservation(ownerFiles, {
    repository: REPOSITORY,
    workOrderId,
    attemptId: "contender-a",
    approver: "contender-a",
    approvedSha: "0".repeat(40),
    state: "reserved",
  });
  const strangerFiles = scopedDiagnosticFiles(host, stranger);
  await assert.rejects(() => cleanupOwnedRecord(strangerFiles, workOrderId, stranger));
  const stored = await readReservation(ownerFiles, workOrderId);
  assert.equal(stored?.reservation.workOrderId, workOrderId);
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
  assert.equal((result as { adapter: string }).adapter, "launch_reservations");
  for (const path of files.writes) {
    assert.equal(path.startsWith(DIAGNOSTIC_PREFIX), true);
    assert.equal(path.startsWith(REAL_RESERVATION_PREFIX), false);
  }
});
