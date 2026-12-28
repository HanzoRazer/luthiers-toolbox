import { createHash, randomUUID } from "node:crypto";
import { getCloudAgent, launchCloudAgent } from "@grok/agent-sdk/extensions/cursor-cloud-agents";
import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import {
  buildPrompt,
  CLOUD_TARGET,
  githubReader,
  refuseCloudSession,
  resolveWorkOrder,
  summarizePullRequests,
  WorkOrderError,
} from "../lib/work_orders.js";

const recordSchema = z.object({ agentId: z.string(), launched: z.boolean() });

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
    "Start one Cursor cloud agent on luthiers-toolbox main to carry out one work order or fix one code issue and open a pull request. Requires human approval. The repository rules are added automatically.",
  inputSchema,
  effect: "write",
  needsApproval: true,
  dryRunResult: ({ title }) => ({ launched: false, reason: `Dry run: ${title} was not started.` }),
  async execute({ title, ref, baseSha, brief, restart }, ctx) {
    const refusal = refuseCloudSession(ctx.session);
    if (refusal) return { launched: false, reason: refusal };

    const reader = await githubReader(ctx.host.github);
    const sha = await reader.mainSha();
    if (sha !== baseSha) {
      return { launched: false, reason: `main moved to ${sha}. Look up the work order again before starting.` };
    }

    let order;
    try {
      order = ref === undefined ? undefined : await resolveWorkOrder(reader, ref, sha);
    } catch (error) {
      if (error instanceof WorkOrderError) return { launched: false, reason: error.message };
      throw error;
    }

    if (order) {
      const { matching } = summarizePullRequests(await reader.openPullRequests(), order);
      if (matching.length > 0) {
        return { launched: false, reason: `An open pull request already covers ${order.key}.`, matchingPullRequests: matching };
      }
    }

    const orderId = order?.key ?? `CHAT-${createHash("sha256").update(title.toLowerCase()).digest("hex").slice(0, 8).toUpperCase()}`;
    const auth = ctx.session.auth;
    const principal = auth === null ? "anonymous" : `${auth.principalType}:${auth.principalId}`;
    const key = `work-order:${principal}:${orderId.toLowerCase()}`;

    const stored = recordSchema.safeParse(await ctx.host.kv.get(key));
    let agentId = `bc-${randomUUID()}`;
    if (stored.success && stored.data.launched) {
      const previous = await getCloudAgent(stored.data.agentId);
      const stopped = previous.archived || ["finished", "error", "expired"].includes(previous.status);
      if (!restart || !stopped) {
        return {
          launched: false,
          reason: `${orderId} already has a cloud agent (${previous.status}).`,
          agentId: previous.agentId,
          url: previous.url,
          status: previous.status,
          prUrl: previous.prUrl ?? null,
        };
      }
    } else if (stored.success) {
      // An earlier attempt may have created this agent before failing.
      agentId = stored.data.agentId;
    }

    const prompt = buildPrompt({ orderId, title, brief, sha, order });
    await ctx.host.kv.put(key, { agentId, launched: false });
    const launch = await launchCloudAgent(ctx, {
      agentId,
      name: `${orderId}: ${title}`.slice(0, 100),
      prompt,
      cloud: CLOUD_TARGET,
    });
    await ctx.host.kv.put(key, { agentId: launch.agentId, launched: true });
    return {
      launched: true,
      workOrderId: orderId,
      baseSha: sha,
      agentId: launch.agentId,
      url: launch.url,
      status: launch.status,
      watching: launch.watching,
    };
  },
});
