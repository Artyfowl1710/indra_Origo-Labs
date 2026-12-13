import { expect, it, vi } from "vitest";
import { activeChatModelSwitch, registerChatModelSwitch } from "./active-chat-model";

it("keeps model switches scoped to the currently mounted chat and profile", async () => {
  const old = registerChatModelSwitch("work", vi.fn());
  const apply = vi.fn().mockResolvedValue({ confirm_required: true });
  const close = registerChatModelSwitch("work", apply);
  old();
  expect(activeChatModelSwitch("personal")).toBeUndefined();
  const selection = { provider: "ollama", model: "llama3.2:1b" };
  expect(await activeChatModelSwitch("work")?.(selection)).toEqual({ confirm_required: true });
  expect(apply).toHaveBeenCalledWith(selection);
  close();
  expect(activeChatModelSwitch("work")).toBeUndefined();
});
