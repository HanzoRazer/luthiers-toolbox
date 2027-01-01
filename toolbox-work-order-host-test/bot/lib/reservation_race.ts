import { randomUUID } from "node:crypto";
import {
  ConditionalStoreError,
  conditionalWrite,
  diagnosticPath,
  readRecord,
  type ConditionalFiles,
} from "./conditional_files.js";

export type RaceRecord = {
  runId: string;
  kind: "create" | "update";
  principal: string;
  value: string;
};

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
  create: {
    key: string;
    overlapped: boolean;
    outcomes: ContenderOutcome[];
    winner: RaceRecord | undefined;
  };
  update: {
    key: string;
    overlapped: boolean;
    sharedEtag: string;
    outcomes: ContenderOutcome[];
    winner: RaceRecord | undefined;
  };
  cleanup: {
    guardedDeleteAvailable: false;
    leftInPlace: string[];
    refused: string[];
  };
};

function parseRecord(text: string): RaceRecord {
  const value = JSON.parse(text) as RaceRecord;
  if (
    typeof value.runId !== "string" ||
    (value.kind !== "create" && value.kind !== "update") ||
    typeof value.principal !== "string" ||
    typeof value.value !== "string"
  ) {
    throw new ConditionalStoreError("Diagnostic record is unreadable.");
  }
  return value;
}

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

async function runCreateRace(
  files: ConditionalFiles,
  runId: string,
): Promise<RaceBatchResult["create"]> {
  const key = diagnosticPath(runId, "create");
  const wait = await barrier(2);
  const principals = ["contender-a", "contender-b"] as const;
  const outcomes = await Promise.all(
    principals.map(async (principal) => {
      await wait();
      const startedAt = Date.now();
      const body: RaceRecord = { runId, kind: "create", principal, value: `${principal}-claim` };
      const result = await conditionalWrite(files, key, JSON.stringify(body), null);
      return {
        principal,
        startedAt,
        finishedAt: Date.now(),
        won: result.won,
        conflict: !result.won,
      } satisfies ContenderOutcome;
    }),
  );
  const stored = await readRecord(files, key);
  return {
    key,
    overlapped: overlapped(outcomes),
    outcomes,
    winner: stored === undefined ? undefined : parseRecord(stored.text),
  };
}

async function runUpdateRace(
  files: ConditionalFiles,
  runId: string,
): Promise<RaceBatchResult["update"]> {
  const key = diagnosticPath(runId, "update");
  const seed: RaceRecord = { runId, kind: "update", principal: "seed", value: "seed" };
  const created = await conditionalWrite(files, key, JSON.stringify(seed), null);
  if (!created.won) {
    throw new ConditionalStoreError("Diagnostic update seed was not created.");
  }
  const first = await readRecord(files, key);
  const second = await readRecord(files, key);
  if (first === undefined || second === undefined || first.etag !== second.etag) {
    throw new ConditionalStoreError("Diagnostic update contenders did not observe the same ETag.");
  }
  const wait = await barrier(2);
  const principals = ["contender-a", "contender-b"] as const;
  const outcomes = await Promise.all(
    principals.map(async (principal) => {
      await wait();
      const startedAt = Date.now();
      const body: RaceRecord = { runId, kind: "update", principal, value: `${principal}-update` };
      const result = await conditionalWrite(files, key, JSON.stringify(body), first.etag);
      return {
        principal,
        startedAt,
        finishedAt: Date.now(),
        won: result.won,
        conflict: !result.won,
      } satisfies ContenderOutcome;
    }),
  );
  const stored = await readRecord(files, key);
  return {
    key,
    overlapped: overlapped(outcomes),
    sharedEtag: first.etag,
    outcomes,
    winner: stored === undefined ? undefined : parseRecord(stored.text),
  };
}

/** Leave a record unless this run owns it. Guarded delete is not available on host.files.remove. */
export async function cleanupOwnedRecord(
  files: ConditionalFiles,
  path: string,
  runId: string,
): Promise<"left" | "refused"> {
  const stored = await readRecord(files, path);
  if (stored === undefined) return "refused";
  const record = parseRecord(stored.text);
  if (record.runId !== runId) return "refused";
  return "left";
}

export async function runReservationRace(files: ConditionalFiles): Promise<RaceBatchResult> {
  if (!files.capabilities.conflictDetection) {
    throw new ConditionalStoreError("Diagnostic requires a file store with conflict detection.");
  }
  const runId = randomUUID();
  const create = await runCreateRace(files, runId);
  const update = await runUpdateRace(files, runId);
  const leftInPlace: string[] = [];
  const refused: string[] = [];
  for (const key of [create.key, update.key]) {
    const status = await cleanupOwnedRecord(files, key, runId);
    if (status === "left") leftInPlace.push(key);
    else refused.push(key);
  }
  return {
    runId,
    conflictDetection: true,
    create,
    update,
    cleanup: {
      guardedDeleteAvailable: false,
      leftInPlace,
      refused,
    },
  };
}
