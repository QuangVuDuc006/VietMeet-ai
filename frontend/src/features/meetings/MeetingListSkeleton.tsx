import { Skeleton } from "../../components/ui";

const skeletonRows = ["meeting-1", "meeting-2", "meeting-3"];

export function MeetingListSkeleton() {
  return (
    <div
      className="meeting-list-skeleton"
      role="status"
      aria-label="Đang tải lịch sử cuộc họp"
    >
      <span className="visually-hidden">Đang tải lịch sử cuộc họp.</span>
      {skeletonRows.map((row) => (
        <div className="meeting-list-skeleton__row" key={row}>
          <div>
            <Skeleton width="68%" height="14px" />
            <Skeleton width="46%" height="12px" />
          </div>
          <Skeleton width="112px" height="28px" />
          <Skeleton width="72px" height="14px" />
          <Skeleton width="112px" height="14px" />
          <Skeleton width="76px" height="14px" />
        </div>
      ))}
    </div>
  );
}

