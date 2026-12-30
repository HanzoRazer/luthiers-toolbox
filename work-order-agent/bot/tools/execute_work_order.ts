import { getCloudAgent, launchCloudAgent } from "@grok/agent-sdk/extensions/cursor-cloud-agents";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { launchApprovedWorkOrder } from "../lib/approved_launch.js";
import { githubReader, refuseCloudSession } from "../lib/work_orders.js";

const inputSchema = z.object({
  title: z.string().trim().min(3).max(80).describe("Short title of this one work order."),
  ref: z
    .string()
    .trim()
    .min(1)
    .max(300)
    .optional()
    .describe("The workOrderId returned by find_work_order. Omit for a problem described only in chat."),
  baseSha: z.string().regex(/^[0-9a-f]{40}$/).describe("The baseSha returned by find_work_order."),
  brief: z
    .string()
    .trim()
    .min(20)
    .max(8000)
    .describe("Self-contained scope: the problem, the expected behavior, what is out of scope, and how to verify the result."),
  restart: z
    .boolean()
    .default(false)
    .describe("Start a new cloud agent although one already ran this work order. Use only when the user explicitly asks and the earlier run has stopped."),
});

export default defineTool({
  description:
    "Start one Cursor cloud agent on the approved luthiers-toolbox commit to carry out one work order or fix one code issue and open a pull request. Requires human approval. The repository rules are added automatically.",
  inputSchema,
  effect: "write",
  needsApproval: true,
  dryRunResult: ({ title }) => ({ launched: false, reason: `Dry run: ${title} was not started.` }),
  async execute({ title, ref, baseSha, brief, restart }, ctx) {
    const refusal = refuseCloudSession(ctx.session);
    if (refusal) return { launched: false, reason: refusal };

    const auth = ctx.session.auth;
    const principal = auth === null ? "anonymous" : `${auth.principalType}:${auth.principalId}`;
    return launchApprovedWorkOrder(
      { title, ref, baseSha, brief, restart, principal },
      {
        reader: await githubReader(ctx.host.github),
        kv: {
          get: (key) => ctx.host.kv.get(key),
          put: (key, value) => ctx.host.kv.put(key, value),
        },
        launch: (request) => launchCloudAgent(ctx, request),
        getAgent: (agentId) => getCloudAgent(agentId),
      },
    );
  },
});
