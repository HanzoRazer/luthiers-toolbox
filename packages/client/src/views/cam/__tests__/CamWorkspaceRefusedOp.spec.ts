/**
 * Owner ruling 2026-12-09: a failed OP10, OP40, OP45 or OP50 regeneration
 * clears that operation's active program. Its G-code, cycle time, playback
 * and .nc download go; the rejection reason shows; other operations stay.
 * A kept "last successful program" belongs in explicit history, not here.
 */
import { describe, it, expect, vi, afterEach } from "vitest";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia } from "pinia";
import CamWorkspaceView from "@/views/cam/CamWorkspaceView.vue";

const GREEN = {
  overall_risk: "GREEN",
  checks: [],
  warnings: [],
  hard_failures: [],
  z_ceiling_ok: true,
  z_ceiling_msg: "",
};

const OPS = [
  { op: "truss_rod", step: "OP10 Truss", button: "OP10" },
  { op: "profile_rough", step: "OP40 Rough", button: "OP40" },
  { op: "profile_finish", step: "OP45 Finish", button: "OP45" },
  { op: "fret_slots", step: "OP50 Frets", button: "OP50" },
] as const;

type Refusal = { status: number; body: unknown };

/** The real readiness refusal, as POST /neck/generate/{op} returns it on main. */
const READINESS_422: Refusal = {
  status: 422,
  body: {
    detail: {
      code: "GENERATOR_READINESS_BLOCKED",
      route: "neck_pipeline_full",
      generator_readiness: "BLOCKED",
      reason: "Witnessed defect capable of damaging stock.",
    },
  },
};
const GATE_409: Refusal = {
  status: 409,
  body: { detail: { message: "Gate RED — fix hard failures before generating G-code" } },
};

function programFor(op: string) {
  return `G21\nG90\n(${op})\nG1 X${op.length}.500 F300\n`;
}

function install(refuse: Record<string, Refusal | undefined>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo) => {
      const url = String(input);
      const ok = (data: unknown) => ({ ok: true, status: 200, json: async () => data });
      if (url.includes("/machines")) return ok({ machines: [] });
      if (url.includes("/evaluate")) {
        return ok({ gates: Object.fromEntries(OPS.map((o) => [o.op, GREEN])) });
      }
      const m = url.match(/\/generate\/(\w+)/);
      if (m) {
        const r = refuse[m[1]];
        if (r) return { ok: false, status: r.status, json: async () => r.body };
        return ok({ gcode: programFor(m[1]), cycle_time_seconds: 42, gcode_line_count: 4, warnings: [] });
      }
      return { ok: false, status: 404, json: async () => ({}) };
    }),
  );
}

const wrappers: VueWrapper[] = [];
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount());
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function workspace() {
  const w = mount(CamWorkspaceView, { global: { plugins: [createPinia()] } });
  wrappers.push(w);
  await flushPromises();
  await vi.waitFor(() => {
    const b = w.findAll("button").find((x) => x.text().includes("Generate OP10"));
    expect(b?.exists()).toBe(true);
    expect(b?.attributes("disabled")).toBeUndefined();
  }, { timeout: 3000 });
  return w;
}

/** The panel for one operation: every step's panel stays in the DOM (v-show). */
function panel(w: VueWrapper, o: (typeof OPS)[number]) {
  return w.findAll(".caw-op-split")[OPS.indexOf(o)];
}

async function generate(w: VueWrapper, o: (typeof OPS)[number]) {
  await w.findAll(".step-lbl").find((x) => x.text() === o.step)?.trigger("click");
  await flushPromises();
  const b = panel(w, o).findAll("button").find((x) => x.text().includes(`Generate ${o.button}`));
  await b!.trigger("click");
  await flushPromises();
}

describe("a refused regeneration clears that operation", () => {
  it.each(OPS.flatMap((o) => [
    [o.button, "gate 409", o, GATE_409, "Gate RED — fix hard failures before generating G-code"],
    [o.button, "readiness 422", o, READINESS_422, "GENERATOR_READINESS_BLOCKED: Witnessed defect capable of damaging stock."],
  ] as const))("%s after a %s", async (_b, _kind, o, refusal, reason) => {
    const refuse: Record<string, Refusal | undefined> = {};
    install(refuse);
    const w = await workspace();

    // Every operation first generates successfully.
    for (const each of OPS) await generate(w, each);
    expect(panel(w, o).text()).toContain(`(${o.op})`);
    expect(panel(w, o).text()).toContain("↓ .nc");

    // Then this one operation is refused.
    refuse[o.op] = refusal;
    await generate(w, o);

    expect(panel(w, o).text()).not.toContain(`(${o.op})`);
    expect(panel(w, o).text()).not.toContain("↓ .nc");
    expect(panel(w, o).find(".gen-error").text()).toBe(reason);
    if (o.op === "truss_rod") {
      expect(w.get("[data-testid=preview-toolpath]").attributes("disabled")).toBeDefined();
    }

    // The other operations keep their programs.
    for (const other of OPS.filter((x) => x.op !== o.op)) {
      expect(panel(w, other).text()).toContain(`(${other.op})`);
      expect(panel(w, other).text()).toContain("↓ .nc");
    }

    // The summary no longer counts the refused operation as done.
    await w.findAll(".step-lbl").find((x) => x.text() === "Summary")?.trigger("click");
    await flushPromises();
    const step = w.findAll(".step-lbl").find((x) => x.text() === o.step)!;
    expect(step.element.parentElement?.className ?? "").not.toMatch(/\bdone\b/);
  });

  it("shows the status when a refusal carries no readable reason", async () => {
    const refuse: Record<string, Refusal | undefined> = {};
    install(refuse);
    const w = await workspace();
    await generate(w, OPS[1]);
    vi.mocked(fetch).mockImplementationOnce(async () => ({
      ok: false,
      status: 500,
      json: async () => {
        throw new SyntaxError("Unexpected token");
      },
    }) as unknown as Response);
    await generate(w, OPS[1]);
    expect(panel(w, OPS[1]).find(".gen-error").text()).toBe("Server error 500");
    expect(panel(w, OPS[1]).text()).not.toContain("(profile_rough)");
  });
});
