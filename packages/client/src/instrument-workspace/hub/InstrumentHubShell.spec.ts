// packages/client/src/instrument-workspace/hub/InstrumentHubShell.spec.ts
// SPINE-005: activation behavior of the existing Instrument Hub at the Project route.
//
// Proves the Hub loads exactly the route-supplied Project, reloads on prop change,
// renders no stale content across a failed load, performs no automatic write on mount
// or input, and still delegates explicit "Apply to Project" to the existing composable
// commit path. Assertions are on rendered behavior and API call shape only.

import { describe, it, expect, beforeEach, afterEach, vi, type Mock } from "vitest";
import { nextTick } from "vue";
import { mount, flushPromises } from "@vue/test-utils";
import InstrumentHubShell from "./InstrumentHubShell.vue";
import { useInstrumentProject } from "../shared-state/useInstrumentProject";
import type {
  DesignStateResponse,
  InstrumentProjectData,
  ProjectBodyPreviewGeometry,
} from "@/api/projects";

vi.mock("@/services/apiBase", () => ({
  api: vi.fn(),
}));

vi.mock("@/api/projects", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/projects")>();
  return {
    ...actual,
    getDesignState: vi.fn(),
    putDesignState: vi.fn(),
  };
});

import { api } from "@/services/apiBase";
const mockApi = api as unknown as Mock;

import { getDesignState, putDesignState } from "@/api/projects";
const mockGet = getDesignState as unknown as Mock;
const mockPut = putDesignState as unknown as Mock;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function response(id: string): DesignStateResponse {
  return {
    project_id: id,
    name: `Project ${id}`,
    instrument_type: "electric_guitar",
    design_state: {
      schema_version: "1.0",
      instrument_type: "electric_guitar",
      spec: {
        scale_length_mm: 648,
        fret_count: 22,
        string_count: 6,
        nut_width_mm: 42,
        heel_width_mm: 56,
        neck_angle_degrees: 0,
        neck_joint_type: "bolt_on",
        body_join_fret: 14,
        tremolo_style: "hardtail",
      },
    } as InstrumentProjectData,
    created_at: "created",
    updated_at: "updated",
  };
}

// A Project whose design_state exists (so isLoaded is true and the editor renders) but
// carries no committed spec yet — the case that used to leak the prior Project's draft.
function responseNoSpec(id: string): DesignStateResponse {
  return {
    project_id: id,
    name: `Project ${id}`,
    instrument_type: "electric_guitar",
    design_state: {
      schema_version: "1.0",
      instrument_type: "electric_guitar",
    } as InstrumentProjectData,
    created_at: "created",
    updated_at: "updated",
  };
}

const liveMounts: Array<{ unmount: () => void }> = [];

function mountHub(projectId: string) {
  const wrapper = mount(InstrumentHubShell, { props: { projectId } });
  liveMounts.push(wrapper);
  return wrapper;
}

beforeEach(() => {
  vi.clearAllMocks();
  useInstrumentProject().clearProject();
});

afterEach(() => {
  while (liveMounts.length > 0) liveMounts.pop()!.unmount();
});

describe("SPINE-005 Instrument Hub activation", () => {
  it("loads exactly the supplied Project ID on mount", async () => {
    mockGet.mockResolvedValue(response("P1"));
    const wrapper = mountHub("P1");
    await flushPromises();

    expect(mockGet).toHaveBeenCalledTimes(1);
    expect(mockGet).toHaveBeenCalledWith("P1");
    expect(wrapper.find(".ihs-project-name").text()).toBe("Project P1");
  });

  it("performs no automatic commit on mount or load", async () => {
    mockGet.mockResolvedValue(response("P1"));
    mountHub("P1");
    await flushPromises();

    expect(mockPut).not.toHaveBeenCalled();
  });

  it("reloads with the new Project when the route prop changes A -> B", async () => {
    mockGet.mockResolvedValue(response("A"));
    const wrapper = mountHub("A");
    await flushPromises();

    mockGet.mockClear();
    mockGet.mockResolvedValue(response("B"));
    await wrapper.setProps({ projectId: "B" });
    await flushPromises();

    expect(mockGet).toHaveBeenCalledWith("B");
    expect(wrapper.find(".ihs-project-name").text()).toBe("Project B");
  });

  it("shows a controlled error and no stale content when a later load fails", async () => {
    mockGet.mockResolvedValueOnce(response("A"));
    const wrapper = mountHub("A");
    await flushPromises();
    expect(wrapper.find(".ihs-project-name").text()).toBe("Project A");

    const b = deferred<DesignStateResponse>();
    mockGet.mockReturnValueOnce(b.promise);
    await wrapper.setProps({ projectId: "B" });
    b.reject(new Error("unauthorized"));
    await flushPromises();

    expect(wrapper.find(".ihs-error").exists()).toBe(true);
    expect(wrapper.find(".ihs-content").exists()).toBe(false); // A no longer rendered
    expect(wrapper.text()).toContain("unauthorized");
  });

  it("retry re-requests the current prop after a failed load", async () => {
    const a = deferred<DesignStateResponse>();
    mockGet.mockReturnValueOnce(a.promise);
    const wrapper = mountHub("B");
    a.reject(new Error("network"));
    await flushPromises();
    expect(wrapper.find(".ihs-error").exists()).toBe(true);

    mockGet.mockClear();
    mockGet.mockResolvedValueOnce(response("B"));
    await wrapper.find(".ihs-error button").trigger("click"); // Retry
    await flushPromises();

    expect(mockGet).toHaveBeenCalledTimes(1);
    expect(mockGet).toHaveBeenCalledWith("B");
  });

  it("delegates explicit Apply to Project to the existing commit path", async () => {
    mockGet.mockResolvedValue(response("P1"));
    mockPut.mockResolvedValue(response("P1"));
    const wrapper = mountHub("P1");
    await flushPromises();

    // No write yet — the Hub never auto-commits.
    expect(mockPut).not.toHaveBeenCalled();

    // Make an explicit edit: pick an instrument type other than the loaded one.
    const typeButtons = wrapper.findAll(".ihs-type-btn");
    const unselected = typeButtons.find(
      (b) => !b.classes().includes("ihs-type-btn--selected"),
    );
    expect(unselected).toBeTruthy();
    await unselected!.trigger("click"); // sets a local buffer + marks dirty

    // Explicit user action commits through useInstrumentProject.
    await wrapper.find(".ihs-btn--primary").trigger("click");
    await flushPromises();

    expect(mockPut).toHaveBeenCalled();
    expect(mockPut.mock.calls[0][0]).toBe("P1"); // committed to the active Project
  });

  it("does not carry an edited spec draft into a Project that has no committed spec (§5.1)", async () => {
    // Load A (has a committed spec) and make an uncommitted local draft edit.
    mockGet.mockResolvedValueOnce(response("A"));
    const wrapper = mountHub("A");
    await flushPromises();
    const vm = wrapper.vm as unknown as { localSpec: Record<string, unknown> };
    expect(vm.localSpec.scale_length_mm).toBe(648);
    vm.localSpec.scale_length_mm = 700; // uncommitted draft under A
    await nextTick();

    // Switch to B, whose state exists but has NO spec section.
    mockGet.mockResolvedValueOnce(responseNoSpec("B"));
    await wrapper.setProps({ projectId: "B" });
    await flushPromises();

    // The editor renders for B (state present), but A's draft must not survive: the spec
    // buffer resets to the empty baseline rather than presenting 700 as B's value.
    expect(wrapper.find(".ihs-content").exists()).toBe(true);
    expect(vm.localSpec.scale_length_mm).toBeUndefined();
  });

  it("disables Apply while a commit is in flight so it cannot be double-submitted (§4.1)", async () => {
    mockGet.mockResolvedValueOnce(response("P1"));
    const wrapper = mountHub("P1");
    await flushPromises();
    const vm = wrapper.vm as unknown as { markDirty: () => void };

    // Dirty without changing the instrument type, so Apply takes the single material-commit
    // path (one PUT) and the button is enabled (dirty, not saving).
    vm.markDirty();
    await nextTick();
    const applyBtn = () => wrapper.find(".ihs-btn--primary");
    expect(applyBtn().attributes("disabled")).toBeUndefined();

    // Begin a commit that stays in flight — the button must go disabled so a second Apply
    // (which the composable would refuse via single-flight) can never be issued from the UI.
    const put = deferred<DesignStateResponse>();
    mockPut.mockReturnValueOnce(put.promise);
    await applyBtn().trigger("click");
    await nextTick();
    expect(applyBtn().attributes("disabled")).toBeDefined();

    put.resolve(response("P1"));
    await flushPromises();
  });
});

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function j45Response(id: string, record: unknown = { revision: "brunel-2009-v5" }): DesignStateResponse {
  return {
    project_id: id,
    name: `Project ${id}`,
    instrument_type: "acoustic_guitar",
    design_state: {
      schema_version: "1.1",
      instrument_type: "acoustic_guitar",
      analyzer_observations: [],
      spec: {
        scale_length_mm: 648,
        fret_count: 22,
        string_count: 6,
        nut_width_mm: 42,
        heel_width_mm: 56,
        neck_angle_degrees: 0,
        neck_joint_type: "bolt_on",
        body_join_fret: 14,
        tremolo_style: "hardtail",
      },
      custom_data: { j45_starting_geometry: record },
    } as unknown as InstrumentProjectData,
    created_at: "created",
    updated_at: "updated",
  };
}

function previewGeometry(id: string, y: number, status: string): ProjectBodyPreviewGeometry {
  return {
    ok: true,
    project_id: id,
    style: "j45",
    width_mm: 405.3,
    length_mm: 511.2,
    point_count: 30,
    points: [[0, 0]],
    vertex_count: 30,
    arc_count: 28,
    soundhole: { center: { x: 0, y }, diameter_mm: 101.6 },
    geometry_source: {
      revision: "brunel-2009-v5",
      status,
      edited_fields: status === "drawing" ? [] : ["soundhole_center_y_mm"],
    },
    svg: `<svg xmlns="http://www.w3.org/2000/svg"><circle cy="${y}" r="2"/></svg>`,
  };
}

function sentPreview(call: unknown[]): { project_id: string; scale: number; style: string; include_svg: boolean } {
  return JSON.parse(String((call[1] as { body: string }).body));
}

describe("saved J-45 body on the Body stage", () => {
  it("requests the loaded project at scale 1 and shows the returned contour", async () => {
    mockGet.mockResolvedValueOnce(j45Response("J"));
    mockApi.mockResolvedValueOnce(jsonResponse(200, previewGeometry("J", 152.4, "drawing")));
    const wrapper = mountHub("J");
    await flushPromises();

    expect(mockApi).toHaveBeenCalledTimes(1);
    expect(mockApi.mock.calls[0][0]).toBe("/api/cam/guitar/acoustic/preview");
    expect(sentPreview(mockApi.mock.calls[0])).toEqual({
      style: "j45",
      scale: 1,
      include_svg: true,
      include_mould_review: true,
      project_id: "J",
    });
    expect(wrapper.find(".pbp-label").text()).toBe("Brunel v5 drawing");
    expect(wrapper.text()).toContain("152.4 mm");
    expect(wrapper.find("img").attributes("src")).toMatch(/^data:image\/svg\+xml/);
    expect(wrapper.find(".pbp svg").exists()).toBe(false);
  });

  it("shows an edited saved body with the edited label", async () => {
    mockGet.mockResolvedValueOnce(j45Response("J", { soundhole_center_y_mm: 150 }));
    mockApi.mockResolvedValueOnce(jsonResponse(200, previewGeometry("J", 150, "edited_from_drawing")));
    const wrapper = mountHub("J");
    await flushPromises();

    expect(sentPreview(mockApi.mock.calls[0]).project_id).toBe("J");
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");
  });

  it("shows the server reason for a malformed record and does not drop project_id", async () => {
    mockGet.mockResolvedValueOnce(j45Response("J", "not-an-object"));
    mockApi.mockResolvedValueOnce(
      jsonResponse(422, {
        detail: {
          code: "DATUM_CONTRACT_REFUSED",
          reason: "j45_starting_geometry is not an object",
        },
      }),
    );
    const wrapper = mountHub("J");
    await flushPromises();

    expect(mockApi).toHaveBeenCalledTimes(1);
    expect(sentPreview(mockApi.mock.calls[0]).project_id).toBe("J");
    expect(wrapper.find(".pbp-error").text()).toBe("j45_starting_geometry is not an object");
    expect(wrapper.find(".pbp img").exists()).toBe(false);
  });
});

describe("saved J-45 body stays on the loaded project", () => {
  it("does not preview a project that has no starting-geometry record", async () => {
    mockGet.mockResolvedValueOnce(response("E"));
    const wrapper = mountHub("E");
    await flushPromises();
    expect(mockApi).not.toHaveBeenCalled();
    expect(wrapper.find(".pbp").exists()).toBe(false);

    const dreadnought = response("D");
    dreadnought.instrument_type = "acoustic_guitar";
    dreadnought.design_state = {
      schema_version: "1.0",
      instrument_type: "acoustic_guitar",
    } as InstrumentProjectData;
    mockGet.mockResolvedValueOnce(dreadnought);
    await wrapper.setProps({ projectId: "D" });
    await flushPromises();

    expect(mockApi).not.toHaveBeenCalled();
    expect(wrapper.find(".pbp").exists()).toBe(false);
    expect(wrapper.find(".ihs-project-name").text()).toBe("Project D");
  });

  it("leaves manufacturing controls in place and ignores unsaved keystrokes", async () => {
    mockGet.mockResolvedValueOnce(j45Response("J"));
    mockApi.mockResolvedValue(jsonResponse(200, previewGeometry("J", 152.4, "drawing")));
    const wrapper = mountHub("J");
    await flushPromises();
    expect(mockApi).toHaveBeenCalledTimes(1);

    await wrapper.find(".ihs-material-input").setValue("spruce_adirondack");
    await flushPromises();
    expect(mockApi).toHaveBeenCalledTimes(1);
    expect(wrapper.find(".pbp-label").text()).toBe("Brunel v5 drawing");

    const cnc = wrapper.findAll(".ihs-stage-btn").find((button) => button.text().includes("CNC"));
    expect(cnc).toBeTruthy();
    await cnc!.trigger("click");
    expect(wrapper.text()).toContain("Open Fret Slotting");
    expect(wrapper.find(".pbp").exists()).toBe(false);
    expect(mockApi).toHaveBeenCalledTimes(1);
  });

  it("refetches after a save that changes the stored geometry", async () => {
    mockGet.mockResolvedValueOnce(j45Response("J"));
    mockApi
      .mockResolvedValueOnce(jsonResponse(200, previewGeometry("J", 152.4, "drawing")))
      .mockResolvedValueOnce(jsonResponse(200, previewGeometry("J", 150, "edited_from_drawing")));
    mockPut.mockResolvedValueOnce(j45Response("J", { soundhole_center_y_mm: 150 }));
    const wrapper = mountHub("J");
    await flushPromises();

    await wrapper.find(".ihs-material-input").setValue("mahogany");
    await wrapper.find(".ihs-btn--primary").trigger("click");
    await flushPromises();

    expect(mockPut).toHaveBeenCalledTimes(1);
    expect(mockPut.mock.calls[0][0]).toBe("J");
    expect(mockApi).toHaveBeenCalledTimes(2);
    expect(sentPreview(mockApi.mock.calls[1]).project_id).toBe("J");
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");
  });

  it("does not let a late preview for project A replace project B", async () => {
    const previewA = deferred<Response>();
    const previewB = deferred<Response>();
    mockApi.mockImplementation(async (_url: string, init: { body: string }) => {
      const id = JSON.parse(init.body).project_id as string;
      return id === "A" ? previewA.promise : previewB.promise;
    });
    mockGet.mockResolvedValueOnce(j45Response("A"));
    const wrapper = mountHub("A");
    await flushPromises();
    expect(sentPreview(mockApi.mock.calls[0]).project_id).toBe("A");

    mockGet.mockResolvedValueOnce(j45Response("B"));
    await wrapper.setProps({ projectId: "B" });
    await flushPromises();
    expect(sentPreview(mockApi.mock.calls[1]).project_id).toBe("B");

    previewB.resolve(jsonResponse(200, previewGeometry("B", 150, "edited_from_drawing")));
    await flushPromises();
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");

    previewA.resolve(jsonResponse(200, previewGeometry("A", 152.4, "drawing")));
    await flushPromises();
    expect(wrapper.find(".ihs-project-name").text()).toBe("Project B");
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");
    expect(wrapper.text()).not.toContain("152.4");
  });
});
