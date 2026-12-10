import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { defineComponent, nextTick, ref } from "vue";
import { flushPromises, mount, type VueWrapper } from "@vue/test-utils";
import { createPinia, setActivePinia } from "pinia";
import type { SimulateResponse } from "@/sdk/endpoints/cam/simulate";

const { mockSimulate } = vi.hoisted(() => ({
  mockSimulate: vi.fn(),
}));

vi.mock("@/sdk/endpoints/cam/simulate", () => ({
  simulate: (req: unknown) => mockSimulate(req),
}));

import CamOperationPlayback from "@/components/cam/CamOperationPlayback.vue";
import ToolpathPlayer from "@/components/cam/ToolpathPlayer.vue";
import CamWorkspaceView from "@/views/cam/CamWorkspaceView.vue";
import { useToolpathPlayerStore } from "@/stores/useToolpathPlayerStore";

const PROGRAM_A = ["G21", "G90", "G0 X0 Y0 Z5", "G1 X12.000 Y0.000 F400.000"].join("\n");
const PROGRAM_B = ["G21", "G90", "G0 X0 Y0 Z5", "G1 X34.000 Y0.000 F400.000"].join("\n");
const PROGRAM_INCH = ["G20", "G90", "G0 X0 Y0", "G1 X1.000 F10.000"].join("\n");

function sim(label: string, segments = 1): SimulateResponse {
  return {
    segments: Array.from({ length: segments }, (_, i) => ({
      type: "cut" as const,
      from_pos: [i, 0, 0] as [number, number, number],
      to_pos: [i + 1, 0, 0] as [number, number, number],
      feed: 400,
      duration_ms: 10,
      line_number: i + 1,
      line_text: label,
    })),
    bounds: { x_min: 0, x_max: 1, y_min: 0, y_max: 0, z_min: 0, z_max: 0 },
    totals: { rapid_mm: 0, cut_mm: 1, time_min: 0.01, segment_count: segments },
  };
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function gate() {
  return {
    overall_risk: "GREEN",
    checks: [],
    warnings: [],
    hard_failures: [],
    z_ceiling_ok: true,
    z_ceiling_msg: "",
  };
}

function json(data: unknown) {
  return { ok: true, status: 200, json: async () => data };
}

const wrappers: VueWrapper[] = [];

function pin() {
  const pinia = createPinia();
  setActivePinia(pinia);
  return pinia;
}

function mountHost(props: { operation?: string; gcode: string; resultToken: number }) {
  const pinia = pin();
  const wrapper = mount(CamOperationPlayback, {
    props: { operation: "truss_rod", ...props },
    global: { plugins: [pinia] },
  });
  wrappers.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  mockSimulate.mockReset();
  mockSimulate.mockResolvedValue(sim("segment"));
  sessionStorage.clear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(() => {
    return new Proxy({}, { get: () => () => undefined }) as unknown as CanvasRenderingContext2D;
  });
});

afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount());
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("CamOperationPlayback", () => {
  it("stays closed and does not simulate until Preview toolpath", async () => {
    const wrapper = mountHost({ gcode: PROGRAM_A, resultToken: 1 });
    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(false);
    expect(mockSimulate).not.toHaveBeenCalled();
    expect(wrapper.text()).toContain(
      "Simulation only. This does not approve a machine, setup, toolpath, or release.",
    );

    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();

    expect(mockSimulate).toHaveBeenCalledTimes(1);
    expect(mockSimulate).toHaveBeenCalledWith({
      gcode: PROGRAM_A,
      units: "mm",
      arc_resolution_deg: 5,
    });
    expect(useToolpathPlayerStore().playState).toBe("idle");
    expect(useToolpathPlayerStore().segments[0]?.line_text).toBe("segment");
  });

  it("sends inch when the program states G20", async () => {
    const wrapper = mountHost({ gcode: PROGRAM_INCH, resultToken: 1 });
    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    expect(mockSimulate).toHaveBeenCalledWith({
      gcode: PROGRAM_INCH,
      units: "inch",
      arc_resolution_deg: 5,
    });
  });

  it("disables preview when there is no program or no single unit word", async () => {
    const empty = mountHost({ gcode: "", resultToken: 0 });
    expect(empty.get("[data-testid=preview-toolpath]").attributes("disabled")).toBeDefined();
    expect(empty.get("[data-testid=playback-unavailable]").text()).toBe(
      "Generate OP10 before previewing the toolpath.",
    );
    await empty.get("[data-testid=preview-toolpath]").trigger("click");

    const commentOnly = mountHost({ gcode: "(G21 millimeters)\nG0 X0\nG1 X1 F100", resultToken: 1 });
    expect(commentOnly.get("[data-testid=playback-unavailable]").text()).toContain(
      "does not state a single G20 or G21",
    );

    const both = mountHost({ gcode: "G20\nG21\nG0 X0\nG1 X1 F100", resultToken: 2 });
    expect(both.get("[data-testid=preview-toolpath]").attributes("disabled")).toBeDefined();
    await both.get("[data-testid=preview-toolpath]").trigger("click");
    expect(mockSimulate).not.toHaveBeenCalled();
  });
});

describe("CamOperationPlayback unit words", () => {
  async function unitsSent(gcode: string) {
    mockSimulate.mockClear();
    const wrapper = mountHost({ gcode, resultToken: 1 });
    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    const call = mockSimulate.mock.calls[0]?.[0] as { units?: string } | undefined;
    return call?.units ?? null;
  }

  it.each([
    ["a unit word packed against an axis word", "G20X1\nG1X2F10", "inch"],
    ["several words packed on one block", "G21G90G0X0Y0Z5\nG1X12F400", "mm"],
    ["a unit word after a line number", "N10G20\nN20G1X1F10", "inch"],
    ["a lower-case unit word", "g21\ng1 x1 f100", "mm"],
    ["a zero-padded unit word", "G021\nG1 X1 F100", "mm"],
    ["a space between letter and number", "G 20\nG1 X1 F10", "inch"],
  ])("reads %s", async (_label, gcode, expected) => {
    expect(await unitsSent(gcode)).toBe(expected);
  });

  it("refuses any decimal G code, because the simulator would round it", async () => {
    // app/util/gcode/simulator.py rounds G values: against the real simulator,
    // G21 then G20.1 ran a 2 mm cut as 50.8 mm, and G91.1 ran as G91.
    for (const [gcode, word] of [
      ["G20.1\nG1 X1 F100", "G20.1"],
      ["G21\nG20.1\nG1 X2 F100", "G20.1"],
      ["G20.1\nG21\nG1 X2 F100", "G20.1"],
      ["G21.1\nG20\nG1 X1 F10", "G21.1"],
      ["G21\nG90\nG91.1\nG1 X2 F100", "G91.1"],
      ["G21G38.2Z-1F50", "G38.2"],
    ]) {
      const wrapper = mountHost({ gcode, resultToken: 1 });
      expect(wrapper.get("[data-testid=preview-toolpath]").attributes("disabled")).toBeDefined();
      expect(wrapper.get("[data-testid=playback-unavailable]").text()).toContain(`uses ${word}.`);
      await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    }
    expect(mockSimulate).not.toHaveBeenCalled();
  });

  it("still previews a whole-number G code written with a zero fraction", async () => {
    expect(await unitsSent("G21.0\nG1 X1 F100")).toBe("mm");
  });

  it("ignores decimal G codes inside comments", async () => {
    expect(await unitsSent("(G20.1 note)\nG21 ; G91.1 later\nG1 X1 F100")).toBe("mm");
  });

  it("refuses a program whose compact words conflict", async () => {
    for (const gcode of ["G21\nG20X1", "G21G90\nN5G20", "G20\nG21G90"]) {
      const wrapper = mountHost({ gcode, resultToken: 1 });
      expect(wrapper.get("[data-testid=preview-toolpath]").attributes("disabled")).toBeDefined();
      expect(wrapper.get("[data-testid=playback-unavailable]").text()).toContain(
        "does not state a single G20 or G21",
      );
    }
    expect(mockSimulate).not.toHaveBeenCalled();
  });
});

describe("CamOperationPlayback result binding", () => {
  it("closes on a replacement result and does not keep the old program", async () => {
    const gcode = ref(PROGRAM_A);
    const token = ref(1);
    const pinia = pin();
    const Harness = defineComponent({
      components: { CamOperationPlayback },
      setup() {
        return { gcode, token };
      },
      template: `<CamOperationPlayback operation="truss_rod" :gcode="gcode" :result-token="token" />`,
    });
    const wrapper = mount(Harness, { global: { plugins: [pinia] } });
    wrappers.push(wrapper);
    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(true);

    gcode.value = PROGRAM_B;
    token.value = 2;
    await nextTick();

    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(false);
    expect(useToolpathPlayerStore().segments).toEqual([]);
    expect(mockSimulate).toHaveBeenCalledTimes(1);
  });

  it("drops a late success after the preview is closed", async () => {
    const pending = deferred<SimulateResponse>();
    mockSimulate.mockReturnValue(pending.promise);
    const gcode = ref(PROGRAM_A);
    const token = ref(1);
    const pinia = pin();
    const wrapper = mount(CamOperationPlayback, {
      props: { operation: "truss_rod", gcode: gcode.value, resultToken: token.value },
      global: { plugins: [pinia] },
    });
    wrappers.push(wrapper);
    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();

    await wrapper.setProps({ gcode: "", resultToken: 2 });
    pending.resolve(sim("stale"));
    await flushPromises();

    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(false);
    expect(useToolpathPlayerStore().segments).toEqual([]);
    expect(useToolpathPlayerStore().error).toBeNull();
  });

  it("shows an error or an empty result and retries the captured program", async () => {
    mockSimulate.mockRejectedValueOnce(new Error("simulator down"));
    const wrapper = mountHost({ gcode: PROGRAM_A, resultToken: 1 });
    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("simulator down");

    mockSimulate.mockResolvedValueOnce(sim("retried"));
    await wrapper.get("[data-testid=retry-simulation]").trigger("click");
    await flushPromises();
    expect(mockSimulate).toHaveBeenLastCalledWith({
      gcode: PROGRAM_A,
      units: "mm",
      arc_resolution_deg: 5,
    });
    expect(useToolpathPlayerStore().segments[0]?.line_text).toBe("retried");

    const emptyHost = mountHost({ gcode: PROGRAM_B, resultToken: 3 });
    mockSimulate.mockResolvedValueOnce(sim("unused", 0));
    await emptyHost.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    expect(emptyHost.text()).toContain("No toolpath loaded");
    expect(useToolpathPlayerStore().segments).toEqual([]);
  });
});

describe("shared store result commit", () => {
  it("keeps only the later load when an older success or failure settles last", async () => {
    pin();
    const store = useToolpathPlayerStore();
    const older = deferred<SimulateResponse>();
    const newer = deferred<SimulateResponse>();
    mockSimulate.mockImplementationOnce(() => older.promise).mockImplementationOnce(() => newer.promise);

    const first = store.loadGcode("PROGRAM-A", { units: "mm" });
    const second = store.loadGcode("PROGRAM-B", { units: "mm" });
    newer.resolve(sim("B"));
    await second;
    older.resolve(sim("A"));
    expect(await first).toBe(false);
    expect(store.segments.map((segment) => segment.line_text)).toEqual(["B"]);
    expect(store.error).toBeNull();

    const lateError = deferred<SimulateResponse>();
    const current = deferred<SimulateResponse>();
    mockSimulate.mockImplementationOnce(() => lateError.promise).mockImplementationOnce(() => current.promise);
    const failed = store.loadGcode("PROGRAM-OLD", { units: "mm" });
    const kept = store.loadGcode("PROGRAM-NEW", { units: "mm" });
    expect(store.loading).toBe(true);
    current.resolve(sim("NEW"));
    await kept;
    lateError.reject(new Error("old failure"));
    expect(await failed).toBe(false);
    expect(store.error).toBeNull();
    expect(store.loading).toBe(false);
    expect(store.segments[0]?.line_text).toBe("NEW");
  });

  it("does not let a settled load restore a closed preview", async () => {
    pin();
    const store = useToolpathPlayerStore();
    const pending = deferred<SimulateResponse>();
    mockSimulate.mockReturnValueOnce(pending.promise);
    const loading = store.loadGcode(PROGRAM_A, { units: "mm" });
    store.dispose();
    pending.resolve(sim("closed"));
    expect(await loading).toBe(false);
    expect(store.segments).toEqual([]);
    expect(store.error).toBeNull();
    expect(store.loading).toBe(false);
  });

  it("does not run playback follow-on for a load that lost the commit", async () => {
    const pinia = pin();
    const older = deferred<SimulateResponse>();
    const newer = deferred<SimulateResponse>();
    mockSimulate.mockImplementation((req: { gcode: string }) =>
      req.gcode.includes("FOLLOW-A") ? older.promise : newer.promise,
    );
    const wrapper = mount(ToolpathPlayer, {
      props: { gcode: "G21\nG1 X1 F100\nFOLLOW-A", autoPlay: true, units: "mm" },
      global: { plugins: [pinia] },
    });
    wrappers.push(wrapper);
    await flushPromises();

    const store = useToolpathPlayerStore();
    const second = store.loadGcode("G21\nG1 X2 F100\nFOLLOW-B", { units: "mm" });
    newer.resolve(sim("FOLLOW-B"));
    await second;
    older.resolve(sim("FOLLOW-A"));
    await flushPromises();

    expect(store.playState).toBe("idle");
    expect(store.segments[0]?.line_text).toBe("FOLLOW-B");
  });
});

describe("DXF player wiring", () => {
  it("still loads on mount with the player default of millimetres and stays paused", async () => {
    const pinia = pin();
    const gcode = "G21\nG0 X0\nG1 X5 F200";
    const wrapper = mount(ToolpathPlayer, {
      props: { gcode, showHud: true, showControls: true, autoPlay: false, height: "100%" },
      global: { plugins: [pinia] },
    });
    wrappers.push(wrapper);
    await flushPromises();
    expect(mockSimulate).toHaveBeenCalledWith({
      gcode,
      units: "mm",
      arc_resolution_deg: 5,
    });
    expect(useToolpathPlayerStore().playState).toBe("idle");
  });
});

function installWorkspaceFetch(
  state: { generated: number; refuse: boolean },
  calls: string[],
) {
  vi.stubGlobal("fetch", vi.fn(async (input: RequestInfo) => {
    const url = String(input);
    calls.push(url);
    if (url.includes("/machines")) return json({ machines: [] });
    if (url.includes("/evaluate")) {
      return json({
        gates: {
          truss_rod: gate(),
          profile_rough: gate(),
          profile_finish: gate(),
          fret_slots: gate(),
        },
      });
    }
    if (url.includes("/generate-full")) return json({ gcode: "G21\nM30\n" });
    if (url.includes("/generate/truss_rod")) {
      state.generated += 1;
      if (state.refuse) {
        return { ok: false, status: 409, json: async () => ({ detail: { message: "refused" } }) };
      }
      return json({
        gcode: state.generated === 1 ? PROGRAM_A : PROGRAM_B,
        cycle_time_seconds: 3,
        gcode_line_count: 4,
        warnings: [],
      });
    }
    if (url.includes("/generate/profile_rough")) {
      return { ok: false, status: 409, json: async () => ({ detail: { message: "rough refused" } }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  }));
}

describe("CAM workspace OP10 handoff", () => {
  it("previews the generated program only after the action, and drops a refused replacement", async () => {
    const calls: string[] = [];
    const state = { generated: 0, refuse: false };
    installWorkspaceFetch(state, calls);

    const pinia = pin();
    const wrapper = mount(CamWorkspaceView, {
      global: { plugins: [pinia] },
    });
    wrappers.push(wrapper);
    await flushPromises();
    const opButton = (label: string) =>
      wrapper.findAll("button").find((item) => item.text().includes("Generate") && item.text().includes(label));
    await vi.waitFor(() => {
      const button = opButton("OP10");
      expect(button?.exists()).toBe(true);
      expect(button?.attributes("disabled")).toBeUndefined();
    });

    await wrapper.findAll(".step-lbl").find((item) => item.text() === "OP10 Truss")?.trigger("click");
    await opButton("OP10")?.trigger("click");
    await flushPromises();

    expect(wrapper.text()).toContain("G1 X12.000 Y0.000 F400.000");
    expect(wrapper.text()).toContain("↓ .nc");
    expect(mockSimulate).not.toHaveBeenCalled();
    expect(calls.some((url) => url.includes("generate-full") || url.includes("/simulate"))).toBe(false);

    await wrapper.get("[data-testid=preview-toolpath]").trigger("click");
    await flushPromises();
    expect(mockSimulate).toHaveBeenCalledWith({
      gcode: PROGRAM_A,
      units: "mm",
      arc_resolution_deg: 5,
    });
    expect(useToolpathPlayerStore().playState).toBe("idle");

    await wrapper.findAll(".step-lbl").find((item) => item.text() === "OP40 Rough")?.trigger("click");
    await nextTick();
    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(false);
    await opButton("OP40")?.trigger("click");
    await flushPromises();
    expect(wrapper.text()).toContain("G1 X12.000 Y0.000 F400.000");

    await wrapper.findAll(".step-lbl").find((item) => item.text() === "OP10 Truss")?.trigger("click");
    await nextTick();
    expect(wrapper.findComponent(ToolpathPlayer).exists()).toBe(false);

    state.refuse = true;
    await opButton("OP10")?.trigger("click");
    await flushPromises();
    expect(wrapper.text()).not.toContain("G1 X12.000 Y0.000 F400.000");
    expect(wrapper.get("[data-testid=playback-unavailable]").text()).toContain(
      "Generate OP10 before previewing the toolpath.",
    );
    expect(mockSimulate).toHaveBeenCalledTimes(1);
    expect(calls.some((url) => url.includes("generate-full"))).toBe(false);
  });
});
