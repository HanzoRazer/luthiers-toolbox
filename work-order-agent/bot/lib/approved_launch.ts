import { createHash, randomUUID } from "node:crypto";
import type { AgentCloudOptions } from "@grok/agent-sdk";
import * as z from "zod/v4";
import {
  buildPrompt,
  pinnedCloudTarget,
  resolveWorkOrder,
  summarizePullRequests,
  WorkOrderError,
  type RepoReader,
} from "./work_orders.js";

const recordSchema = z.object({ agentId: z.string(), launched: z.boolean() });

export type LaunchRecordStore = {
  get(key: string): Promise<unknown>;
  put(key: string, value: { agentId: string; launched: boolean }): Promise<void>;
};

export type CloudLaunchRequest = {
  agentId: string;
  name: string;
  prompt: string;
  cloud: AgentCloudOptions;
};

export type CloudLaunchResult = {
  agentId: string;
  url: string;
  status: string;
  watching: boolean;
};

export type PreviousCloudAgent = {
  agentId: string;
  url: string;
  status: string;
  archived: boolean;
  prUrl?: string | null;
};

export type ApprovedLaunchInput = {
  title: string;
  ref?: string;
  baseSha: string;
  brief: string;
  restart: boolean;
  principal: string;
};

export type ApprovedLaunchDeps = {
  reader: RepoReader;
  kv: LaunchRecordStore;
  launch(request: CloudLaunchRequest): Promise<CloudLaunchResult>;
  getAgent(agentId: string): Promise<PreviousCloudAgent>;
};

/** Launch one approved work order. Cloud and GitHub calls come from the caller. */
export async function launchApprovedWorkOrder(input: ApprovedLaunchInput, deps: ApprovedLaunchDeps) {
  const sha = await deps.reader.mainSha();
  if (sha !== input.baseSha) {
    return { launched: false as const, reason: `main moved to ${sha}. Look up the work order again before starting.` };
  }

  let order;
  try {
    order = input.ref === undefined ? undefined : await resolveWorkOrder(deps.reader, input.ref, sha);
  } catch (error) {
    if (error instanceof WorkOrderError) return { launched: false as const, reason: error.message };
    throw error;
  }

  if (order) {
    const { matching } = summarizePullRequests(await deps.reader.openPullRequests(), order);
    if (matching.length > 0) {
      return {
        launched: false as const,
        reason: `An open pull request already covers ${order.key}.`,
        matchingPullRequests: matching,
      };
    }
  }

  const orderId = order?.key ?? `CHAT-${createHash("sha256").update(input.title.toLowerCase()).digest("hex").slice(0, 8).toUpperCase()}`;
  const key = `work-order:${input.principal}:${orderId.toLowerCase()}`;

  const stored = recordSchema.safeParse(await deps.kv.get(key));
  let agentId = `bc-${randomUUID()}`;
  if (stored.success && stored.data.launched) {
    const previous = await deps.getAgent(stored.data.agentId);
    const stopped = previous.archived || ["finished", "error", "expired"].includes(previous.status);
    if (!input.restart || !stopped) {
      return {
        launched: false as const,
        reason: `${orderId} already has a cloud agent (${previous.status}).`,
        agentId: previous.agentId,
        url: previous.url,
        status: previous.status,
        prUrl: previous.prUrl ?? null,
      };
    }
  } else if (stored.success) {
    agentId = stored.data.agentId;
  }

  let cloud: AgentCloudOptions;
  try {
    cloud = pinnedCloudTarget(input.baseSha);
  } catch (error) {
    if (error instanceof WorkOrderError) return { launched: false as const, reason: error.message };
    throw error;
  }
  if (cloud.repos?.[0]?.startingRef !== input.baseSha || cloud.repos[0].startingRef === "main") {
    return { launched: false as const, reason: "Launch checkout is not pinned to the approved commit." };
  }

  const prompt = buildPrompt({ orderId, title: input.title, brief: input.brief, sha: input.baseSha, order });
  await deps.kv.put(key, { agentId, launched: false });
  const launch = await deps.launch({
    agentId,
    name: `${orderId}: ${input.title}`.slice(0, 100),
    prompt,
    cloud,
  });
  await deps.kv.put(key, { agentId: launch.agentId, launched: true });
  return {
    launched: true as const,
    workOrderId: orderId,
    baseSha: input.baseSha,
    agentId: launch.agentId,
    url: launch.url,
    status: launch.status,
    watching: launch.watching,
    startingRef: cloud.repos[0].startingRef,
  };
}
