import { Button } from "../../components/ui";
import { useRetryMeeting } from "../../hooks/useRetryMeeting";

export interface RetryMeetingActionProps {
  meetingId: string;
  onAccepted: (meetingId: string, jobId: string) => void;
  onMissing: (meetingId: string) => void;
  className?: string;
}

function RetryIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="M20 11a8 8 0 1 0-2.34 5.66M20 4v7h-7" />
    </svg>
  );
}

export function RetryMeetingAction({
  meetingId,
  onAccepted,
  onMissing,
  className,
}: RetryMeetingActionProps) {
  const { status, error, isRetrying, submit } =
    useRetryMeeting(meetingId);
  const classes = ["meeting-retry-action", className]
    .filter(Boolean)
    .join(" ");

  const handleRetry = async () => {
    const result = await submit();
    if (result?.kind === "accepted") {
      onAccepted(result.meetingId, result.jobId);
    } else if (result?.kind === "missing") {
      onMissing(result.meetingId);
    }
  };

  return (
    <div className={classes}>
      <p className="meeting-retry-action__helper">
        Đưa lại vào hàng đợi và xử lý từ audio gốc.
      </p>
      <Button
        variant="secondary"
        isLoading={isRetrying}
        loadingLabel="Đang đưa vào hàng đợi…"
        onClick={() => void handleRetry()}
      >
        <RetryIcon />
        Thử lại xử lý
      </Button>
      <span
        className="meeting-retry-action__status"
        aria-live="polite"
        aria-atomic="true"
      >
        {isRetrying ? "Đang gửi yêu cầu thử lại xử lý." : null}
        {status === "success"
          ? "Đã đưa cuộc họp vào hàng đợi xử lý."
          : null}
      </span>
      {status === "error" && error ? (
        <p className="meeting-retry-action__error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
