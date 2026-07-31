export type StatusBadgeStatus =
  | "pending"
  | "processing"
  | "completed"
  | "failed";

interface StatusDefinition {
  label: string;
  path: string;
}

const statusDefinitions: Record<StatusBadgeStatus, StatusDefinition> = {
  pending: {
    label: "Đang chờ",
    path: "M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0Z",
  },
  processing: {
    label: "Đang xử lý",
    path: "M20 12a8 8 0 1 1-2.34-5.66M20 4v5h-5",
  },
  completed: {
    label: "Hoàn tất",
    path: "m5 12 4 4L19 6",
  },
  failed: {
    label: "Thất bại",
    path: "M12 8v5m0 3h.01M10.3 4.6 3.2 17a2 2 0 0 0 1.73 3h14.14a2 2 0 0 0 1.73-3L13.7 4.6a2 2 0 0 0-3.4 0Z",
  },
};

export interface StatusBadgeProps {
  status: StatusBadgeStatus;
  className?: string;
}

export function StatusBadge({ status, className }: StatusBadgeProps) {
  const definition = statusDefinitions[status];
  const classes = ["ui-status-badge", `ui-status-badge--${status}`, className]
    .filter(Boolean)
    .join(" ");

  return (
    <span className={classes} data-status={status}>
      <svg aria-hidden="true" viewBox="0 0 24 24">
        <path d={definition.path} />
      </svg>
      <span>{definition.label}</span>
    </span>
  );
}

