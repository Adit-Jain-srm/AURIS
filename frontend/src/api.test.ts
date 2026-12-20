import { api, ApiError } from "./api";

function mockFetch(response: Response | Error) {
  const fn = vi.fn(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("returns parsed JSON on success", async () => {
    mockFetch(Response.json({ documents: 3 }));
    await expect(api.stats()).resolves.toEqual({ documents: 3 });
  });

  it("shares identical reads that are in flight, and never reuses one across a write", async () => {
    const fn = vi.fn<(url: string) => Promise<Response>>(async () => Response.json({ documents: 3 }));
    vi.stubGlobal("fetch", fn);
    await Promise.all([api.stats(), api.stats(), api.stats()]);
    expect(fn).toHaveBeenCalledTimes(1);
    // Once it has settled, the next read asks again.
    await api.stats();
    expect(fn).toHaveBeenCalledTimes(2);
    // A read that starts before a write finishes is not handed to a read that starts after it.
    const first = api.stats();
    const write = api.createRun(["a"]).catch(() => undefined);
    const second = api.stats();
    await Promise.all([first, write, second]);
    expect(fn.mock.calls.filter(([url]) => String(url).endsWith("/stats"))).toHaveLength(4);
  });

  it("explains a duplicate upload using the server's message and keeps the existing id", async () => {
    mockFetch(
      Response.json(
        { detail: { message: "this exact file is already registered", document_id: "abc" } },
        { status: 409 },
      ),
    );
    const error = await api.upload(new File(["x"], "a.pdf"), { confidentiality: "internal", is_synthetic: true }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(409);
    expect(error.message).toBe("this exact file is already registered");
    expect(error.detail).toEqual({ message: "this exact file is already registered", document_id: "abc" });
  });

  it("joins validation messages from FastAPI", async () => {
    mockFetch(Response.json({ detail: [{ msg: "too short" }, { msg: "required" }] }, { status: 422 }));
    await expect(api.createRun([])).rejects.toThrow("too short; required");
  });

  it("gives a friendly message when the server is down", async () => {
    mockFetch(new TypeError("Failed to fetch"));
    const error = await api.health().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toMatch(/Cannot reach the AURIS server/);
  });

  it("falls back to the status code when the error body is not JSON", async () => {
    mockFetch(new Response("<html>bad gateway</html>", { status: 502 }));
    await expect(api.documents()).rejects.toThrow("Request failed (502)");
  });

  it("sends only the optional upload fields that were filled in", async () => {
    const fn = mockFetch(Response.json({ id: "1" }, { status: 201 }));
    await api.upload(new File(["x"], "a.pdf"), {
      doc_type: "",
      version_label: "v2",
      owner: "",
      confidentiality: "internal",
      is_synthetic: true,
    });
    const body = (fn.mock.calls[0] as unknown as [string, RequestInit])[1].body as FormData;
    expect(body.get("version_label")).toBe("v2");
    expect(body.get("is_synthetic")).toBe("true");
    expect(body.has("doc_type")).toBe(false);
    expect(body.has("owner")).toBe(false);
  });
});
