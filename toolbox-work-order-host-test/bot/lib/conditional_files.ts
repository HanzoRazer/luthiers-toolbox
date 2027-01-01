const DEPLOYMENT = { scope: "deployment" as const };

/** Real Work Order Agent reservation namespace. The diagnostic must never write here. */
export const REAL_RESERVATION_PREFIX = "work-order-reservations/";

/** Dedicated diagnostic namespace, outside real reservation keys. */
export const DIAGNOSTIC_PREFIX = "host-test-reservation-race/";

export type ConditionalFiles = {
  capabilities: { conflictDetection: boolean };
  read(path: string, options?: { scope: "deployment" }): Promise<string | undefined>;
  write(
    path: string,
    data: string,
    options?: { scope: "deployment"; ifMatch?: string | null },
  ): Promise<void>;
  stat(path: string, options?: { scope: "deployment" }): Promise<{ etag?: string } | undefined>;
};

export type StoredRecord = {
  text: string;
  etag: string;
};

export class ConditionalStoreError extends Error {}

export function isStoreConflict(error: unknown): boolean {
  return typeof error === "object" && error !== null && "name" in error && error.name === "FileConflictError";
}

export function diagnosticPath(runId: string, name: "create" | "update"): string {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(runId)) {
    throw new ConditionalStoreError("Diagnostic run ID is not a UUID.");
  }
  const path = `${DIAGNOSTIC_PREFIX}${runId}/${name}.json`;
  assertDiagnosticPath(path);
  return path;
}

export function assertDiagnosticPath(path: string): void {
  if (path.startsWith(REAL_RESERVATION_PREFIX) || path.includes(`/${REAL_RESERVATION_PREFIX}`)) {
    throw new ConditionalStoreError("Diagnostic refused a real reservation path.");
  }
  if (!path.startsWith(DIAGNOSTIC_PREFIX)) {
    throw new ConditionalStoreError("Diagnostic path is outside the disposable namespace.");
  }
}

const READ_ATTEMPTS = 3;

/** Read one deployment record with the same etag-stable loop as launch reservations. */
export async function readRecord(files: ConditionalFiles, path: string): Promise<StoredRecord | undefined> {
  assertDiagnosticPath(path);
  for (let attempt = 0; attempt < READ_ATTEMPTS; attempt++) {
    const before = await files.stat(path, DEPLOYMENT);
    const text = await files.read(path, DEPLOYMENT);
    const after = await files.stat(path, DEPLOYMENT);
    if (text === undefined && before === undefined && after === undefined) return undefined;
    if (before?.etag !== undefined && before.etag === after?.etag && text !== undefined) {
      return { text, etag: after.etag };
    }
  }
  throw new ConditionalStoreError("Diagnostic record changed while it was read.");
}

/**
 * Conditional create or replace. `ifMatch: null` creates only when absent.
 * Same write options as the Work Order Agent reservation adapter.
 */
export async function conditionalWrite(
  files: ConditionalFiles,
  path: string,
  text: string,
  ifMatch: string | null,
): Promise<{ won: true; stored: StoredRecord } | { won: false; stored: StoredRecord | undefined }> {
  if (!files.capabilities.conflictDetection) {
    throw new ConditionalStoreError("Diagnostic requires a file store with conflict detection.");
  }
  assertDiagnosticPath(path);
  try {
    await files.write(path, text, { ...DEPLOYMENT, ifMatch });
  } catch (error) {
    if (!isStoreConflict(error)) throw error;
    return { won: false, stored: await readRecord(files, path) };
  }
  const stored = await readRecord(files, path);
  if (stored === undefined) throw new ConditionalStoreError("Diagnostic record disappeared after the write.");
  return { won: true, stored };
}
