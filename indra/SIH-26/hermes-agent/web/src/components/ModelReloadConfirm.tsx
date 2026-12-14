import { ConfirmDialog } from "@/components/ConfirmDialog";

/**
 * Legacy fallback dialog retained for explicit reload requests only.
 * Primary model switches in ConversationPage, ChatSidebar, and ModelsPage now
 * perform live in-place switching via config.set / indra:model-switched
 * without discarding active chat history.
 */
export function ModelReloadConfirm({
  model,
  description,
  onCancel,
  onConfirm,
}: {
  model: string | null;
  description?: string;
  onCancel: () => void;
  onConfirm?: () => void;
}) {
  return (
    <ConfirmDialog
      open={model !== null}
      title="Apply model switch?"
      description={
        description ??
        `Apply ${model ?? ""} to the active session?`
      }
      confirmLabel={onConfirm ? "Reload" : "OK"}
      onConfirm={onConfirm ?? onCancel}
      onCancel={onCancel}
    />
  );
}
