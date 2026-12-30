import { githubChannel } from "@grok/agent-sdk/channels/github";
import { REPOSITORY } from "../lib/work_orders.js";

// Mounted only so server tools can read the repository. No event starts a turn.
export default githubChannel({
  botName: "work-order-agent",
  webhookEvents: [],
  cursorAccount: { repos: [REPOSITORY], permissions: "read" },
  deliverReplies: false,
  onPullRequest: () => null,
  onComment: () => null,
});
