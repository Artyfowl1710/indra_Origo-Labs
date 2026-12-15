// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";

import { ServerSettingsModal } from "./ServerSettingsModal";

it("sends the dashboard session token when saving settings", async () => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  vi.stubGlobal("__HERMES_SESSION_TOKEN__", "test-session");
  const onClose = vi.fn();
  const fetchMock = vi.fn<typeof fetch>(async (url, init) => {
    if (String(url).endsWith("/api/indra/server-status")) {
      return Response.json({ context_length: 4096, rag_enabled: true });
    }
    const token = new Headers(init?.headers).get("X-Hermes-Session-Token");
    return token === "test-session"
      ? Response.json({ ok: true })
      : Response.json({ detail: "Unauthorized" }, { status: 401 });
  });
  vi.stubGlobal("fetch", fetchMock);
  const container = document.createElement("div");
  document.body.append(container);
  const root = createRoot(container);
  try {
    await act(async () => {
      root.render(<ServerSettingsModal isOpen onClose={onClose} />);
    });
    const save = Array.from(container.querySelectorAll("button")).find(
      (button) => button.textContent?.includes("Save & Apply Settings"),
    );
    expect(save).toBeDefined();
    await act(async () => { save?.click(); });

    const request = fetchMock.mock.calls.find(([url]) =>
      String(url).endsWith("/api/indra/configure-server"),
    );
    expect(request?.[1]?.method).toBe("POST");
    expect(new Headers(request?.[1]?.headers).get("X-Hermes-Session-Token")).toBe("test-session");
    expect(onClose).toHaveBeenCalledOnce();
  } finally {
    await act(async () => root.unmount());
    container.remove();
    vi.unstubAllGlobals();
  }
});
