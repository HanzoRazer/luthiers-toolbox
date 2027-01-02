import type { ReservationFiles } from "./launch_reservations.js";
import { reservationPath } from "./launch_reservations.js";

/** Real Work Order Agent reservation namespace. The diagnostic must never write here. */
export const REAL_RESERVATION_PREFIX = "work-order-reservations/";

/** Dedicated diagnostic namespace, outside real reservation keys. */
export const DIAGNOSTIC_PREFIX = "host-test-reservation-race/";

export type HostFiles = {
  capabilities: { conflictDetection: boolean };
  read(path: string, options?: { scope: "deployment" }): Promise<string | undefined>;
  write(
    path: string,
    data: string,
    options?: { scope: "deployment"; ifMatch?: string | null },
  ): Promise<void>;
  stat(path: string, options?: { scope: "deployment" }): Promise<{ etag?: string } | undefined>;
};

export class ConditionalStoreError extends Error {}

export function diagnosticWorkOrderId(runId: string, kind: "create" | "update"): string {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(runId)) {
    throw new ConditionalStoreError("Diagnostic run ID is not a UUID.");
  }
  return `host-test-${runId}-${kind}`;
}

export function diagnosticStoragePath(runId: string, kind: "create" | "update"): string {
  return `${DIAGNOSTIC_PREFIX}${runId}/${kind}.json`;
}

export function productionPathFor(runId: string, kind: "create" | "update"): string {
  return reservationPath(diagnosticWorkOrderId(runId, kind));
}

/**
 * Map only the exact production paths generated for this run onto the
 * disposable namespace. Every other path is refused before host.files is touched.
 */
export function scopedDiagnosticFiles(
  host: HostFiles,
  runId: string,
): ReservationFiles & { mappedWrites: string[] } {
  const mapping = new Map<string, string>([
    [productionPathFor(runId, "create"), diagnosticStoragePath(runId, "create")],
    [productionPathFor(runId, "update"), diagnosticStoragePath(runId, "update")],
  ]);
  const mappedWrites: string[] = [];

  const resolve = (path: string): string => {
    const mapped = mapping.get(path);
    if (mapped === undefined) {
      throw new ConditionalStoreError("Diagnostic refused a path outside this run.");
    }
    if (mapped.startsWith(REAL_RESERVATION_PREFIX) || !mapped.startsWith(DIAGNOSTIC_PREFIX)) {
      throw new ConditionalStoreError("Diagnostic mapping left the disposable namespace.");
    }
    return mapped;
  };

  return {
    mappedWrites,
    capabilities: host.capabilities,
    async read(path, options) {
      return host.read(resolve(path), options);
    },
    async write(path, data, options) {
      const mapped = resolve(path);
      mappedWrites.push(mapped);
      await host.write(mapped, data, options);
    },
    async stat(path, options) {
      return host.stat(resolve(path), options);
    },
  };
}
