// The dashboard keeps the chat mounted while the Models page is open.
type Selection = { provider: string; model: string; confirmExpensiveModel?: boolean };
type Result = { confirm_required?: boolean; confirm_message?: string };
type Switch = (selection: Selection) => Promise<Result>;
const chats = new Map<string, Switch>();

export function registerChatModelSwitch(profile: string, apply: Switch) {
  chats.set(profile, apply);
  return () => { if (chats.get(profile) === apply) chats.delete(profile); };
}

export function activeChatModelSwitch(profile: string) {
  return chats.get(profile);
}
