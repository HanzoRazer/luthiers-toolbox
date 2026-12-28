import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { githubReader, resolveWorkOrder, summarizePullRequests, WorkOrderError } from "../lib/work_orders.js";

export default defineTool({
  description:
    "Look up a luthiers-toolbox work order or GitHub issue on current main. Returns the main commit, the source text, and the open pull requests. Omit ref for a problem described only in chat, to get the main commit and the open pull requests.",
  inputSchema: z.object({
    ref: z
      .string()
      .trim()
      .min(1)
      .max(300)
      .optional()
      .describe("Work order id such as MAINT-DEFER-016, repository file path, GitHub issue number such as #399, or a github.com link to one."),
  }),
  effect: "read",
  async execute({ ref }, ctx) {
    const reader = await githubReader(ctx.host.github);
    const baseSha = await reader.mainSha();
    try {
      const [order, prs] = await Promise.all([
        ref === undefined ? undefined : resolveWorkOrder(reader, ref, baseSha),
        reader.openPullRequests(),
      ]);
      const { matching, open, totalOpen } = summarizePullRequests(prs, order);
      return {
        found: true,
        baseSha,
        workOrderId: order?.key ?? null,
        sources: order?.sources ?? [],
        matchingPullRequests: matching,
        openPullRequests: open,
        totalOpenPullRequests: totalOpen,
      };
    } catch (error) {
      if (error instanceof WorkOrderError) return { found: false, baseSha, reason: error.message };
      throw error;
    }
  },
});
