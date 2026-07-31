export interface ProgressProps {
  value: number;
  label?: string;
  showValue?: boolean;
  className?: string;
}

function normalizeProgress(value: number): number {
  if (!Number.isFinite(value)) {
    return 0;
  }
  return Math.min(100, Math.max(0, value));
}

export function Progress({
  value,
  label = "Tiến độ",
  showValue = false,
  className,
}: ProgressProps) {
  const normalizedValue = normalizeProgress(value);
  const classes = ["ui-progress", className].filter(Boolean).join(" ");

  return (
    <div className={classes}>
      <progress
        className="ui-progress__track"
        value={normalizedValue}
        max={100}
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={normalizedValue}
      >
        {Math.round(normalizedValue)}%
      </progress>
      {showValue ? (
        <span className="ui-progress__value">
          {Math.round(normalizedValue)}%
        </span>
      ) : null}
    </div>
  );
}

