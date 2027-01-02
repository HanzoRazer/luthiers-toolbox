import { randomUUID } from "node:crypto";
import {
  ConditionalStoreError,
  diagnosticStoragePath,
  diagnosticWorkOrderId,
  scopedDiagnosticFiles,
  type HostFiles,
} from "./conditional_files.js";
import {
  claimReservation,
  isReservationConflict,
  readReservation,
  updateReservation,
  type LaunchReservation,
} from "./launch_reservations.js";
import { REPOSITORY } from "./work_orders.js";

export type ContenderOutcome = {
  principal: string;
  startedAt: number;
  finishedAt: number;
  won: boolean;
  conflict: boolean;
};

export type RaceBatchResult = {
  runId: string;
  conflictDetection: boolean;
  adapter: "launch_reservations";
  create: {
    key: string;
    overlapped: boolean;
    outcomes: ContenderOutcome[];
    winner: LaunchReservation | undefined;
  };
  update: {
    key: string;
    overlapped: boolean;
    sharedEtag: string;
    outcomes: ContenderOutcome[];
    winner: LaunchReservation | undefined;
  };
  cleanup: {
    guardedDeleteAvailable: false;
    leftInPlace: string[];
    refused: string[];
  };
};

function overlapped(outcomes: ContenderOutcome[]): boolean {
  if (outcomes.length !== 2) return false;
  const [first, second] = outcomes;
  return first.startedAt <= second.finishedAt && second.startedAt <= first.finishedAt;
}

async function barrier(count: number): Promise<() => Promise<void>> {
  let arrived = 0;
  let release: () => void = () => undefined;
  const ready = new Promise<void>((resolve) => {
    release = resolve;
  });
  return async () => {
    arrived += 1;
    if (arrived === count) release();
    await ready;
  };
}

function reservationFor(workOrderId: string, principal: string, state: LaunchReservation["state"]): LaunchReservation {
  return {
    repository: REPOSITORY,
    workOrderId,
    attemptId: principal,
    approver: principal,
    approvedSha: "0".repeat(40),
    state,
  };
}

async function runCreateRace(
  files: ReturnType<typeof scopedDiagnosticFiles>,
  runId: string,
): Promise<RaceBatchResult["create"]> {
  const workOrderId = diagnosticWorkOrderId(runId, "create");
  const key = diagnosticStoragePath(runId, "create");
  const wait = await barrier(2);
  const principals = ["contender-a", "contender-b"] as const;
  const outcomes = await Promise.all(
    principals.map(async (principal) => {
      await wait();
      const startedAt = Date.now();
      const result = await claimReservation(files, reservationFor(workOrderId, principal, "reserved"));
      return {
        principal,
        startedAt,
        finishedAt: Date.now(),
        won: result.claimed,
        conflict: !result.claimed,
      } satisfies ContenderOutcome;
    }),
  );
  const stored = await readReservation(files, workOrderId);
  return {
    key,
    overlapped: overlapped(outcomes),
    outcomes,
    winner: stored?.reservation,
  };
}

async function runUpdateRace(
  files: ReturnType<typeof scopedDiagnosticFiles>,
  runId: string,
): Promise<RaceBatchResult["update"]> {
  const workOrderId = diagnosticWorkOrderId(runId, "update");
  const key = diagnosticStoragePath(runId, "update");
  const created = await claimReservation(files, reservationFor(workOrderId, "seed", "reserved"));
  if (!created.claimed) {
    throw new ConditionalStoreError("Diagnostic update seed was not created.");
  }
  const first = await readReservation(files, workOrderId);
  const second = await readReservation(files, workOrderId);
  if (first === undefined || second === undefined || first.etag !== second.etag) {
    throw new ConditionalStoreError("Diagnostic update contenders did not observe the same ETag.");
  }
  const wait = await barrier(2);
  const principals = ["contender-a", "contender-b"] as const;
  const outcomes = await Promise.all(
    principals.map(async (principal) => {
      await wait();
      const startedAt = Date.now();
      try {
        await updateReservation(files, reservationFor(workOrderId, principal, "launching"), first.etag);
        return {
          principal,
          startedAt,
          finishedAt: Date.now(),
          won: true,
          conflict: false,
        } satisfies ContenderOutcome;
      } catch (error) {
        if (!isReservationConflict(error)) throw error;
        return {
          principal,
          startedAt,
          finishedAt: Date.now(),
          won: false,
          conflict: true,
        } satisfies ContenderOutcome;
      }
    }),
  );
  const stored = await readReservation(files, workOrderId);
  return {
    key,
    overlapped: overlapped(outcomes),
    sharedEtag: first.etag,
    outcomes,
    winner: stored?.reservation,
  };
}

/** Leave a record unless this run owns it. Guarded delete is not available on host.files.remove. */
export async function cleanupOwnedRecord(
  files: ReturnType<typeof scopedDiagnosticFiles>,
  workOrderId: string,
  runId: string,
): Promise<"left" | "refused"> {
  const stored = await readReservation(files, workOrderId);
  if (stored === undefined) return "refused";
  if (!stored.reservation.workOrderId.includes(runId)) return "refused";
  return "left";
}

export async function runReservationRace(host: HostFiles): Promise<RaceBatchResult> {
  if (!host.capabilities.conflictDetection) {
    throw new ConditionalStoreError("Diagnostic requires a file store with conflict detection.");
  }
  const runId = randomUUID();
  const files = scopedDiagnosticFiles(host, runId);
  const create = await runCreateRace(files, runId);
  const update = await runUpdateRace(files, runId);
  const leftInPlace: string[] = [];
  const refused: string[] = [];
  for (const kind of ["create", "update"] as const) {
    const status = await cleanupOwnedRecord(files, diagnosticWorkOrderId(runId, kind), runId);
    if (status === "left") leftInPlace.push(diagnosticStoragePath(runId, kind));
    else refused.push(diagnosticStoragePath(runId, kind));
  }
  return {
    runId,
    conflictDetection: true,
    adapter: "launch_reservations",
    create,
    update,
    cleanup: {
      guardedDeleteAvailable: false,
      leftInPlace,
      refused,
    },
  };
}
