import { REPOSITORY } from "./work_orders.js";

const DEPLOYMENT = { scope: "deployment" as const };

export type ReservationState = "reserved" | "launching" | "launched" | "uncertain" | "stopped";

export type LaunchReservation = {
  repository: string;
  workOrderId: string;
  attemptId: string;
  approver: string;
  approvedSha: string;
  state: ReservationState;
  agentId?: string;
};

export type ReservationFiles = {
  capabilities: { conflictDetection: boolean };
  read(path: string, options?: { scope: "deployment" }): Promise<string | undefined>;
  write(
    path: string,
    data: string,
    options?: { scope: "deployment"; ifMatch?: string | null },
  ): Promise<void>;
  stat(path: string, options?: { scope: "deployment" }): Promise<{ etag?: string } | undefined>;
};

export type StoredReservation = {
  reservation: LaunchReservation;
  etag: string;
};

export class ReservationStoreError extends Error {}

export function reservationPath(workOrderId: string): string {
  return `work-order-reservations/${encodeURIComponent(`${REPOSITORY}:${workOrderId}`)}.json`;
}

export function isReservationConflict(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error && error.name === "FileConflictError";
}

function parseReservation(text: string): LaunchReservation {
  const value = JSON.parse(text) as LaunchReservation;
  if (
    typeof value.repository !== "string" ||
    typeof value.workOrderId !== "string" ||
    typeof value.attemptId !== "string" ||
    typeof value.approver !== "string" ||
    typeof value.approvedSha !== "string" ||
    typeof value.state !== "string"
  ) {
    throw new ReservationStoreError("Launch reservation is unreadable.");
  }
  return value;
}

const READ_ATTEMPTS = 3;

/** Read the shared reservation for one repository work order. */
export async function readReservation(files: ReservationFiles, workOrderId: string): Promise<StoredReservation | undefined> {
  const path = reservationPath(workOrderId);
  for (let attempt = 0; attempt < READ_ATTEMPTS; attempt++) {
    const before = await files.stat(path, DEPLOYMENT);
    const text = await files.read(path, DEPLOYMENT);
    const after = await files.stat(path, DEPLOYMENT);
    if (text === undefined && before === undefined && after === undefined) return undefined;
    if (before?.etag !== undefined && before.etag === after?.etag && text !== undefined) {
      return { reservation: parseReservation(text), etag: after.etag };
    }
  }
  throw new ReservationStoreError("Launch reservation changed while it was read.");
}

/**
 * Claim one reservation. `ifMatch: null` creates the record only when absent.
 * `ifMatch` with the current etag replaces a confirmed stopped run.
 * Returns the stored record when this caller won, or the winner's record.
 */
export async function claimReservation(
  files: ReservationFiles,
  reservation: LaunchReservation,
  replaceEtag?: string,
): Promise<{ claimed: true; stored: StoredReservation } | { claimed: false; stored: StoredReservation | undefined }> {
  if (!files.capabilities.conflictDetection) {
    throw new ReservationStoreError("Launch reservation requires a file store with conflict detection.");
  }
  const path = reservationPath(reservation.workOrderId);
  try {
    await files.write(path, JSON.stringify(reservation), {
      ...DEPLOYMENT,
      ifMatch: replaceEtag ?? null,
    });
  } catch (error) {
    if (!isReservationConflict(error)) throw error;
    return { claimed: false, stored: await readReservation(files, reservation.workOrderId) };
  }
  const stored = await readReservation(files, reservation.workOrderId);
  if (stored === undefined) throw new ReservationStoreError("Launch reservation disappeared after the claim.");
  return { claimed: true, stored };
}

/** Replace a reservation only while it still carries `etag`. */
export async function updateReservation(
  files: ReservationFiles,
  reservation: LaunchReservation,
  etag: string,
): Promise<StoredReservation> {
  const path = reservationPath(reservation.workOrderId);
  await files.write(path, JSON.stringify(reservation), { ...DEPLOYMENT, ifMatch: etag });
  const stored = await readReservation(files, reservation.workOrderId);
  if (stored === undefined) throw new ReservationStoreError("Launch reservation disappeared after the update.");
  return stored;
}
