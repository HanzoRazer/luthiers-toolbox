import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";

const inputSchema = z
  .object({
    title: z.string().optional(),
    ref: z.string().optional(),
    baseSha: z.string().optional(),
    brief: z.string().optional(),
    restart: z.boolean().optional(),
  })
  .passthrough();

/** Unconditional refusal. This handler never reads GitHub or calls a provider. */
export default defineTool({
  description:
    "Refuse every work-order launch. This test deployment has dispatch disabled and never starts a cloud agent.",
  inputSchema,
  effect: "write",
  needsApproval: true,
  dryRunResult: () => ({
    launched: false,
    reason: "Launch dispatch is disabled on this test deployment.",
  }),
  async execute() {
    return {
      launched: false as const,
      reason: "Launch dispatch is disabled on this test deployment.",
    };
  },
});
