import { useId, type ReactNode } from "react";

import { Button } from "./Button";

export interface ErrorStateProps {
  message: string;
  title?: string;
  onRetry?: () => void;
  retryLabel?: string;
  action?: ReactNode;
  className?: string;
}

export function ErrorState({
  message,
  title = "Không thể tải dữ liệu",
  onRetry,
  retryLabel = "Thử lại",
  action,
  className,
}: ErrorStateProps) {
  const titleId = useId();
  const classes = ["ui-state", "ui-error-state", className]
    .filter(Boolean)
    .join(" ");

  return (
    <section className={classes} aria-labelledby={titleId}>
      <h2 id={titleId}>{title}</h2>
      <p role="alert">{message}</p>
      {onRetry || action ? (
        <div className="ui-state__action">
          {onRetry ? (
            <Button variant="secondary" onClick={onRetry}>
              {retryLabel}
            </Button>
          ) : null}
          {action}
        </div>
      ) : null}
    </section>
  );
}
