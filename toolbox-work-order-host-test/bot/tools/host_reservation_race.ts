import { defineTool } from "@grok/agent-sdk/tools";
import * as z from "zod/v4";
import { runReservationRace } from "../lib/reservation_race.js";

/**
 * Test-only race diagnostic. Keys and run IDs are generated internally.
 * Writes only the disposable host-test-reservation-race namespace.
 */
export default defineTool({
  description:
    "Run one disposable hosted reservation race against host.files. Accepts no keys, paths, or work-order IDs. Does not launch a cloud agent or touch real work-order reservations.",
  inputSchema: z.object({}),
  effect: "write",
  async execute(_input, ctx) {
    return runReservationRace(ctx.host.files);
  },
});
