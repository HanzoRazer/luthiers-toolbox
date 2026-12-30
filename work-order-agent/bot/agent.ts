import { defineAgent } from "@grok/agent-sdk";

export default defineAgent({
  model: {
    id: "grok-4.7",
    params: [
      { id: "reasoning_effort", value: "high" },
      { id: "fast", value: "true" },
    ],
  },
  // The coordinator reads public GitHub issues; coding happens in cloud agents.
  tools: ["read", "grep", "glob", "ls"],
});
