import { beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import ProjectBodyPreview from "./ProjectBodyPreview.vue";
import type { ProjectBodyPreviewGeometry } from "@/api/projects";

vi.mock("@/services/apiBase", () => ({
  api: vi.fn(),
}));

import { api } from "@/services/apiBase";

const mockApi = api as unknown as Mock;

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function geometry(
  id: string,
  y: number,
  status: "drawing" | "edited_from_drawing",
): ProjectBodyPreviewGeometry {
  return {
    ok: true,
    project_id: id,
    style: "j45",
    width_mm: 405.3,
    length_mm: 511.2,
    point_count: 30,
    points: [[0, 0], [10, 0]],
    vertex_count: 30,
    arc_count: 28,
    soundhole: { center: { x: 0, y }, diameter_mm: 101.6 },
    geometry_source: {
      revision: "brunel-2009-v5",
      status,
      edited_fields: status === "drawing" ? [] : ["soundhole_center_y_mm"],
    },
    svg: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 20"><circle cx="0" cy="${y}" r="2"/></svg>`,
  };
}

function requestId(call: unknown[]): string {
  const init = call[1] as { body?: string };
  return JSON.parse(String(init.body)).project_id as string;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("ProjectBodyPreview", () => {
  it("shows the drawing contour and soundhole from the returned geometry", async () => {
    mockApi.mockResolvedValueOnce(jsonResponse(200, geometry("A", 152.4, "drawing")));
    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { revision: "brunel-2009-v5" } },
    });
    await flushPromises();

    expect(mockApi).toHaveBeenCalledTimes(1);
    const sent = JSON.parse(String(mockApi.mock.calls[0][1].body));
    expect(sent).toEqual({ style: "j45", scale: 1, include_svg: true, include_mould_review: true, project_id: "A" });
    expect(wrapper.find(".pbp-label").text()).toBe("Brunel v5 drawing");
    expect(wrapper.text()).toContain("152.4 mm");
    expect(wrapper.text()).toContain("30 vertices, 28 arcs");
    const img = wrapper.find("img");
    expect(img.attributes("src")).toMatch(/^data:image\/svg\+xml/);
    expect(wrapper.find("svg").exists()).toBe(false);
    expect(wrapper.html()).not.toMatch(/<svg/i);
  });

  it("labels an edited soundhole and shows the returned position", async () => {
    mockApi.mockResolvedValueOnce(jsonResponse(200, geometry("A", 150, "edited_from_drawing")));
    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { soundhole_center_y_mm: 150 } },
    });
    await flushPromises();

    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");
    expect(wrapper.text()).not.toContain("152.4");
  });

  it("shows the server reason for a malformed record and does not substitute an outline", async () => {
    mockApi.mockResolvedValueOnce(
      jsonResponse(422, {
        detail: {
          code: "DATUM_CONTRACT_REFUSED",
          datum_code: "bad_stored_geometry",
          reason: "finished_perimeter_mm is not a list of vertices",
        },
      }),
    );
    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { finished_perimeter_mm: "nope" } },
    });
    await flushPromises();

    expect(mockApi).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(mockApi.mock.calls[0][1].body)).project_id).toBe("A");
    expect(wrapper.find(".pbp-error").text()).toBe("finished_perimeter_mm is not a list of vertices");
    expect(wrapper.find("img").exists()).toBe(false);
    expect(wrapper.find(".pbp-label").exists()).toBe(false);
  });

  it("shows sign-in and access failures from the server", async () => {
    mockApi.mockResolvedValueOnce(
      jsonResponse(401, { detail: "Sign in to preview a project's body outline." }),
    );
    const denied = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { revision: "brunel-2009-v5" } },
    });
    await flushPromises();
    expect(denied.find(".pbp-error").text()).toBe("Sign in to preview a project's body outline.");
    expect(denied.find("img").exists()).toBe(false);

    mockApi.mockResolvedValueOnce(jsonResponse(403, { detail: "Access denied." }));
    const other = mount(ProjectBodyPreview, {
      props: { projectId: "B", savedGeometry: { revision: "brunel-2009-v5" } },
    });
    await flushPromises();
    expect(other.find(".pbp-error").text()).toBe("Access denied.");
  });
});

describe("ProjectBodyPreview request isolation", () => {
  it("ignores a late response from the previous project", async () => {
    const first = deferred<Response>();
    const second = deferred<Response>();
    mockApi.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);

    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { revision: "a" } },
    });
    await flushPromises();
    expect(requestId(mockApi.mock.calls[0])).toBe("A");

    await wrapper.setProps({ projectId: "B", savedGeometry: { revision: "b" } });
    await flushPromises();
    expect(requestId(mockApi.mock.calls[1])).toBe("B");
    expect(wrapper.find(".pbp-label").exists()).toBe(false);

    second.resolve(jsonResponse(200, geometry("B", 150, "edited_from_drawing")));
    await flushPromises();
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");

    first.resolve(jsonResponse(200, geometry("A", 152.4, "drawing")));
    await flushPromises();
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).not.toContain("152.4");
  });

  it("keeps the current project's error when an older success arrives later", async () => {
    const first = deferred<Response>();
    const second = deferred<Response>();
    mockApi.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);

    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { revision: "a" } },
    });
    await wrapper.setProps({ projectId: "B", savedGeometry: "not-an-object" });
    await flushPromises();

    second.resolve(
      jsonResponse(422, {
        detail: { code: "DATUM_CONTRACT_REFUSED", reason: "j45_starting_geometry is not an object" },
      }),
    );
    await flushPromises();
    expect(wrapper.find(".pbp-error").text()).toBe("j45_starting_geometry is not an object");

    first.resolve(jsonResponse(200, geometry("A", 152.4, "drawing")));
    await flushPromises();
    expect(wrapper.find(".pbp-error").text()).toBe("j45_starting_geometry is not an object");
    expect(wrapper.find("img").exists()).toBe(false);
  });

  it("refetches when the saved record changes and not when the same record is passed again", async () => {
    mockApi.mockResolvedValue(jsonResponse(200, geometry("A", 152.4, "drawing")));
    const wrapper = mount(ProjectBodyPreview, {
      props: { projectId: "A", savedGeometry: { soundhole_center_y_mm: 152.4 } },
    });
    await flushPromises();
    expect(mockApi).toHaveBeenCalledTimes(1);

    await wrapper.setProps({ savedGeometry: { soundhole_center_y_mm: 152.4 } });
    await flushPromises();
    expect(mockApi).toHaveBeenCalledTimes(1);

    mockApi.mockResolvedValueOnce(jsonResponse(200, geometry("A", 150, "edited_from_drawing")));
    await wrapper.setProps({ savedGeometry: { soundhole_center_y_mm: 150 } });
    await flushPromises();
    expect(mockApi).toHaveBeenCalledTimes(2);
    expect(wrapper.find(".pbp-label").text()).toBe("Edited from Brunel v5");
    expect(wrapper.text()).toContain("150.0 mm");
  });
});


describe("Integrated instrument mold review", () => {
  it("renders the existing server fixture, without generation controls", async () => {
    const body = geometry("A", 152.4, "drawing");
    body.mould_review = {
      status: "available", operation: "mould_review", instrument_model_id: "j_45",
      emission_allowed: false, units: "mm", datum: "neck_end_centerline; +X bass; +Y tail",
      source_revision: "brunel-2009-v5", clearance_mm: 0,
      cavity_width_mm: 405.314, cavity_length_mm: 511.175,
      hole_diameter_mm: 6.35, view_box_mm: [-10, -10, 20, 40],
      halves: [
        { side: "bass", part: [[0, 0], [10, 0], [10, 20]], cavity: [[0, 0], [10, 20]],
          holes: [[5, 5]], width_mm: 10, length_mm: 20 },
        { side: "treble", part: [[0, 0], [-10, 0], [-10, 20]], cavity: [[0, 0], [-10, 20]],
          holes: [[-5, 5]], width_mm: 10, length_mm: 20 },
      ],
    };
    mockApi.mockResolvedValueOnce(jsonResponse(200, body));
    const wrapper = mount(ProjectBodyPreview, { props: { projectId: "A", savedGeometry: {} } });
    await flushPromises();
    expect(wrapper.find(".pbp-mould").text()).toContain("0 mm clearance");
    expect(wrapper.find(".pbp-mould").text()).toContain("no machining output");
    expect(wrapper.findAll(".pbp-mould polygon")).toHaveLength(2);
    expect(wrapper.findAll(".pbp-mould circle")).toHaveLength(2);
    expect(wrapper.find(".pbp-mould button").exists()).toBe(false);
  });

  it("displays an edited-project refusal and no fixture", async () => {
    const body = geometry("A", 150, "edited_from_drawing");
    body.mould_review = {
      status: "blocked", operation: "mould_review", instrument_model_id: "j_45",
      emission_allowed: false, reason: "Edited fixture requires review.",
    };
    mockApi.mockResolvedValueOnce(jsonResponse(200, body));
    const wrapper = mount(ProjectBodyPreview, { props: { projectId: "A", savedGeometry: {} } });
    await flushPromises();
    expect(wrapper.find(".pbp-mould").text()).toContain("Edited fixture requires review.");
    expect(wrapper.find(".pbp-mould polygon").exists()).toBe(false);
    expect(wrapper.find("img").exists()).toBe(true);
  });
});
