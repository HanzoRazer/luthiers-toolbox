import { beforeEach, describe, expect, it, vi, type Mock } from "vitest";

vi.mock("@/services/apiBase", () => ({
  api: vi.fn(),
}));

import { api } from "@/services/apiBase";
import {
  PROJECT_BODY_PREVIEW_PATH,
  previewProjectBody,
  ProjectBodyPreviewError,
} from "@/api/projects";

const mockApi = api as unknown as Mock;

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("previewProjectBody", () => {
  it("posts the loaded project id at scale 1 and does not omit it", async () => {
    mockApi.mockResolvedValueOnce(
      jsonResponse(200, {
        ok: true,
        project_id: "proj-1",
        style: "j45",
        width_mm: 1,
        length_mm: 2,
        point_count: 30,
        points: [],
        soundhole: { center: { x: 0, y: 152.4 }, diameter_mm: 101.6 },
        geometry_source: { status: "drawing", edited_fields: [] },
      }),
    );

    const body = await previewProjectBody("proj-1");

    expect(mockApi).toHaveBeenCalledTimes(1);
    expect(mockApi).toHaveBeenCalledWith(PROJECT_BODY_PREVIEW_PATH, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        style: "j45",
        scale: 1,
        include_svg: true,
        include_mould_review: true,
        project_id: "proj-1",
      }),
    });
    expect(body.project_id).toBe("proj-1");
    expect(body.geometry_source?.status).toBe("drawing");
  });

  it("keeps a 422 reason and does not send a second request", async () => {
    mockApi.mockResolvedValueOnce(
      jsonResponse(422, {
        detail: {
          code: "DATUM_CONTRACT_REFUSED",
          datum_code: "bad_stored_geometry",
          reason: "finished_perimeter_mm is not a list of vertices",
        },
      }),
    );

    await expect(previewProjectBody("proj-1")).rejects.toMatchObject({
      name: "ProjectBodyPreviewError",
      status: 422,
      code: "DATUM_CONTRACT_REFUSED",
      reason: "finished_perimeter_mm is not a list of vertices",
    });
    expect(mockApi).toHaveBeenCalledTimes(1);
    const sent = JSON.parse(String(mockApi.mock.calls[0][1].body));
    expect(sent.project_id).toBe("proj-1");
  });

  it("keeps sign-in and access failures as the server wrote them", async () => {
    mockApi.mockResolvedValueOnce(
      jsonResponse(401, { detail: "Sign in to preview a project's body outline." }),
    );
    try {
      await previewProjectBody("proj-1");
      expect.fail("expected a refusal");
    } catch (err) {
      expect(err).toBeInstanceOf(ProjectBodyPreviewError);
      expect((err as ProjectBodyPreviewError).status).toBe(401);
      expect((err as ProjectBodyPreviewError).reason).toBe(
        "Sign in to preview a project's body outline.",
      );
    }

    mockApi.mockResolvedValueOnce(jsonResponse(403, { detail: "Access denied." }));
    try {
      await previewProjectBody("proj-1");
      expect.fail("expected a refusal");
    } catch (err) {
      expect((err as ProjectBodyPreviewError).status).toBe(403);
      expect((err as ProjectBodyPreviewError).reason).toBe("Access denied.");
    }
    expect(mockApi).toHaveBeenCalledTimes(2);
  });
});
