import { ConfirmDialog } from "@/components/ConfirmDialog";

export function ModelReloadConfirm({ model, onCancel, onConfirm }: {
  model: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  return <ConfirmDialog open={model !== null} title={`Switch this chat to ${model ?? ""}?`}
    description="History and memory carry over; foreign reasoning is stripped for safety."
    confirmLabel="Switch in this chat" onConfirm={onConfirm} onCancel={onCancel} />;
}
