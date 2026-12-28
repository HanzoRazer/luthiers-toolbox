import cursorCloudAgents from "@grok/agent-sdk/extensions/cursor-cloud-agents";
import { CLOUD_TARGET, refuseCloudSession } from "../../lib/work_orders.js";

export default cursorCloudAgents({
  cloud: CLOUD_TARGET,
  needsApproval: true,
  refuseSession: refuseCloudSession,
});
