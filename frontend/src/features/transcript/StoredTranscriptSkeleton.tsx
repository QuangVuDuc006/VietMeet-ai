import { Skeleton } from "../../components/ui";

const rows = ["segment-1", "segment-2", "segment-3", "segment-4"];

export function StoredTranscriptSkeleton() {
  return (
    <div
      className="stored-transcript-skeleton"
      role="status"
      aria-label="Đang tải bản ghi cuộc họp"
    >
      <span className="visually-hidden">Đang tải bản ghi cuộc họp.</span>
      {rows.map((row, index) => (
        <div className="stored-transcript-skeleton__row" key={row}>
          <Skeleton width="58px" height="14px" />
          <Skeleton
            width={index % 2 === 0 ? "82%" : "68%"}
            height="18px"
          />
        </div>
      ))}
    </div>
  );
}
