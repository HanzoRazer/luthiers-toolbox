import type { ReservationFiles } from "../bot/lib/launch_reservations.js";

type Entry = { text: string; etag: string };

/** In-memory deployment file store with create-if-absent and etag checks. */
export function memoryFiles(conflictDetection = true): ReservationFiles & { entries: Map<string, Entry> } {
  const entries = new Map<string, Entry>();
  let version = 0;
  const nextEtag = () => {
    version += 1;
    return `etag-${version}`;
  };
  return {
    entries,
    capabilities: { conflictDetection },
    async read(path) {
      return entries.get(path)?.text;
    },
    async stat(path) {
      const entry = entries.get(path);
      return entry === undefined ? undefined : { etag: entry.etag };
    },
    async write(path, data, options) {
      if (!conflictDetection) {
        entries.set(path, { text: data, etag: nextEtag() });
        return;
      }
      const current = entries.get(path);
      if (options?.ifMatch === null) {
        if (current !== undefined) {
          const error = new Error("conflict");
          error.name = "FileConflictError";
          throw error;
        }
      } else if (options?.ifMatch !== undefined && current?.etag !== options.ifMatch) {
        const error = new Error("conflict");
        error.name = "FileConflictError";
        throw error;
      }
      entries.set(path, { text: data, etag: nextEtag() });
    },
  };
}
