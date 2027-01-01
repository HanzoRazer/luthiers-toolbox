import type { ConditionalFiles } from "../bot/lib/conditional_files.js";

type Entry = { text: string; etag: string };

/** In-memory deployment file store with create-if-absent and etag checks. */
export function memoryFiles(conflictDetection = true): ConditionalFiles & {
  entries: Map<string, Entry>;
  writes: string[];
  providerCalls: number;
} {
  const entries = new Map<string, Entry>();
  const writes: string[] = [];
  let version = 0;
  let chain = Promise.resolve();
  const nextEtag = () => {
    version += 1;
    return `etag-${version}`;
  };
  const serialize = async <T>(work: () => T): Promise<T> => {
    const run = chain.then(work);
    chain = run.then(
      () => undefined,
      () => undefined,
    );
    return run;
  };
  return {
    entries,
    writes,
    providerCalls: 0,
    capabilities: { conflictDetection },
    async read(path) {
      return entries.get(path)?.text;
    },
    async stat(path) {
      const entry = entries.get(path);
      return entry === undefined ? undefined : { etag: entry.etag };
    },
    async write(path, data, options) {
      writes.push(path);
      await Promise.resolve();
      await serialize(() => {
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
      });
    },
  };
}
