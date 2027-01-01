import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";

/** Read-only diagnostic. Reports the host flag and does not touch stored files. */
export default defineTool({
  description:
    "Read host.files.capabilities.conflictDetection. Does not read, write, or delete deployment files.",
  inputSchema: z.object({}),
  effect: "read",
  async execute(_input, ctx) {
    return {
      conflictDetection: ctx.host.files.capabilities.conflictDetection === true,
    };
  },
});
