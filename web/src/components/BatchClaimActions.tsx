/** 批量确认 + 撤销/重做工具栏（从 Numbers 页拆出，保持单文件可读）。 */

export default function BatchClaimActions(props: {
  claimIds: number[];
  onConfirm: () => void;
  onUndo: () => void;
  onRedo: () => void;
}) {
  const { claimIds, onConfirm, onUndo, onRedo } = props;
  return (
    <>
      <button
        className="btn btn--sm"
        type="button"
        disabled={claimIds.length === 0}
        data-testid="batch-confirm"
        onClick={onConfirm}
      >
        批量确认选中（{claimIds.length}）
      </button>
      <button
        className="btn btn--ghost btn--sm"
        type="button"
        onClick={onUndo}
      >
        撤销
      </button>
      <button
        className="btn btn--ghost btn--sm"
        type="button"
        onClick={onRedo}
      >
        重做
      </button>
    </>
  );
}
