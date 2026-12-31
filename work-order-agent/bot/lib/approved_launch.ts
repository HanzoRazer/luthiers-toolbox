import { createHash, randomUUID } from "node:crypto";
import type { AgentCloudOptions } from "@grok/agent-sdk";
import {
  claimReservation,
  isReservationConflict,
  readReservation,
  ReservationStoreError,
  updateReservation,
  type LaunchReservation,
  type ReservationFiles,
  type StoredReservation,
} from "./launch_reservations.js";
import {
  buildPrompt,
  pinnedCloudTarget,
  REPOSITORY,
  resolveWorkOrder,
  summarizePullRequests,
  WorkOrderError,
  type RepoReader,
} from "./work_orders.js";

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
  files: ReservationFiles;
  launch(request: CloudLaunchRequest): Promise<CloudLaunchResult>;
  getAgent(agentId: string): Promise<PreviousCloudAgent>;
};

const STOPPED = new Set(["finished", "error", "expired"]);

function newAttemptId(): string {
  return `bc-${randomUUID()}`;
}

function stopped(agent: PreviousCloudAgent): boolean {
  return agent.archived || STOPPED.has(agent.status);
}

function isNotFound(error: unknown): boolean {
  return typeof error === "object" && error !== null && "status" in error && error.status === 404;
}

async function record(
  files: ReservationFiles,
  stored: StoredReservation,
  patch: Partial<LaunchReservation>,
): Promise<StoredReservation> {
  return updateReservation(files, { ...stored.reservation, ...patch }, stored.etag);
}

async function reconcile(
  deps: ApprovedLaunchDeps,
  stored: StoredReservation,
): Promise<
  | { kind: "found"; agent: PreviousCloudAgent; stored: StoredReservation }
  | { kind: "absent" }
  | { kind: "unknown"; reason: string }
> {
  try {
    const agent = await deps.getAgent(stored.reservation.attemptId);
    const next = await record(deps.files, stored, {
      state: stopped(agent) ? "stopped" : "launched",
      agentId: agent.agentId,
    });
    return { kind: "found", agent, stored: next };
  } catch (error) {
    if (isNotFound(error)) return { kind: "absent" };
    return { kind: "unknown", reason: "The previous launch outcome could not be verified." };
  }
}

/** Launch one approved work order. Cloud, GitHub, and reservation calls come from the caller. */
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

  if (!deps.files.capabilities.conflictDetection) {
    return {
      launched: false as const,
      reason: "Launch dispatch is disabled because the file store cannot claim a reservation atomically.",
    };
  }

  let stored: StoredReservation;
  try {
    const existing = await readReservation(deps.files, orderId);
    if (existing !== undefined) {
      const reconciled = await reconcile(deps, existing);
      if (reconciled.kind === "unknown") {
        return { launched: false as const, reason: reconciled.reason, attemptId: existing.reservation.attemptId };
      }
      if (reconciled.kind === "found" && !stopped(reconciled.agent)) {
        return {
          launched: false as const,
          reason: `${orderId} already has a cloud agent (${reconciled.agent.status}).`,
          agentId: reconciled.agent.agentId,
          url: reconciled.agent.url,
          status: reconciled.agent.status,
          prUrl: reconciled.agent.prUrl ?? null,
          attemptId: existing.reservation.attemptId,
        };
      }
      if (reconciled.kind === "found" && stopped(reconciled.agent) && !input.restart) {
        return {
          launched: false as const,
          reason: `${orderId} already has a cloud agent (${reconciled.agent.status}).`,
          agentId: reconciled.agent.agentId,
          url: reconciled.agent.url,
          status: reconciled.agent.status,
          prUrl: reconciled.agent.prUrl ?? null,
          attemptId: existing.reservation.attemptId,
        };
      }
      if (reconciled.kind === "absent" && existing.reservation.state === "reserved") {
        // The attempt id was stored, and the provider was not called yet.
        stored = existing;
      } else if (reconciled.kind === "absent") {
        return {
          launched: false as const,
          reason: `${orderId} has an unresolved launch attempt (${existing.reservation.attemptId}).`,
          attemptId: existing.reservation.attemptId,
        };
      } else {
        // Confirmed stopped and the user asked to restart: claim a new attempt.
        const current = reconciled.stored;
        const replacement: LaunchReservation = {
          repository: REPOSITORY,
          workOrderId: orderId,
          attemptId: newAttemptId(),
          approver: input.principal,
          approvedSha: input.baseSha,
          state: "reserved",
        };
        const claimed = await claimReservation(deps.files, replacement, current.etag);
        if (!claimed.claimed) {
          return {
            launched: false as const,
            reason: `${orderId} already has a launch reservation.`,
            attemptId: claimed.stored?.reservation.attemptId ?? current.reservation.attemptId,
          };
        }
        stored = claimed.stored;
      }
    } else {
      const reservation: LaunchReservation = {
        repository: REPOSITORY,
        workOrderId: orderId,
        attemptId: newAttemptId(),
        approver: input.principal,
        approvedSha: input.baseSha,
        state: "reserved",
      };
      const claimed = await claimReservation(deps.files, reservation);
      if (!claimed.claimed) {
        return {
          launched: false as const,
          reason: `${orderId} already has a launch reservation.`,
          attemptId: claimed.stored?.reservation.attemptId,
        };
      }
      stored = claimed.stored;
    }
  } catch (error) {
    if (error instanceof ReservationStoreError) return { launched: false as const, reason: error.message };
    if (isReservationConflict(error)) {
      return { launched: false as const, reason: `${orderId} already has a launch reservation.` };
    }
    throw error;
  }

  const prompt = buildPrompt({ orderId, title: input.title, brief: input.brief, sha: input.baseSha, order });
  try {
    stored = await record(deps.files, stored, {
      state: "launching",
      approver: input.principal,
      approvedSha: input.baseSha,
    });
  } catch (error) {
    if (isReservationConflict(error) || error instanceof ReservationStoreError) {
      return {
        launched: false as const,
        reason: `${orderId} already has a launch reservation.`,
        attemptId: stored.reservation.attemptId,
      };
    }
    throw error;
  }
  try {
    const launch = await deps.launch({
      agentId: stored.reservation.attemptId,
      name: `${orderId}: ${input.title}`.slice(0, 100),
      prompt,
      cloud,
    });
    stored = await record(deps.files, stored, { state: "launched", agentId: launch.agentId });
    return {
      launched: true as const,
      workOrderId: orderId,
      baseSha: input.baseSha,
      agentId: launch.agentId,
      url: launch.url,
      status: launch.status,
      watching: launch.watching,
      startingRef: cloud.repos[0].startingRef,
      attemptId: stored.reservation.attemptId,
    };
  } catch (error) {
    try {
      await record(deps.files, stored, { state: "uncertain" });
    } catch {
      // The reservation stays in place even if the uncertain mark cannot be written.
    }
    throw error;
  }
}
