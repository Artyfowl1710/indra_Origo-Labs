import { describe, it, expect, vi } from "vitest";
import { chatControl } from "./chat-controls";
import { ENDPOINT_PRESETS } from "./provider-presets";

describe("chat control forwarding", () => {
  it("preserves goal contracts and returns only the backend's kickoff request", async () => {
    const request = vi.fn().mockResolvedValue({ type: "send", notice: "Goal set", message: "Build the fixture" });
    const text = "/goal Build the fixture\nverify: test suite passes\nboundaries: project only";
    expect(await chatControl({ request }, "live-chat", text)).toEqual({ notice: "Goal set", message: "Build the fixture" });
    expect(request).toHaveBeenCalledWith("command.dispatch", { session_id: "live-chat", name: "goal", arg: text.slice(6) });
  });

  it("does not turn ordinary prose into a command and keeps status display-only", async () => {
    const request = vi.fn().mockResolvedValue({ type: "exec", output: "Paused" });
    expect(await chatControl({ request }, "chat", "Explain /goal to me")).toBeNull();
    expect(request).not.toHaveBeenCalled();
    expect(await chatControl({ request }, "chat", "/goal status")).toEqual({ notice: "Paused" });
  });

  it("ships only loopback local endpoint presets without hardcoded cloud model IDs", () => {
    expect(ENDPOINT_PRESETS.length).toBeGreaterThanOrEqual(1);
    for (const preset of ENDPOINT_PRESETS) {
      expect(new URL(preset.base_url).hostname).toBe("127.0.0.1");
      expect(preset.model).toBe("");
    }
  });
});
