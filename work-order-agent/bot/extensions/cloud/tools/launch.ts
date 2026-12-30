import { disableTool } from "@grok/agent-sdk/extensions";

// execute_work_order is the only launch path, so every launch carries the
// repository rules and the duplicate and base checks.
export default disableTool();
