import type { MeetingSummary } from "../types/api";

export interface MeetingPageActions {
  onOpenMeeting: (meeting: MeetingSummary) => void;
  onRetryAccepted: (meetingId: string, jobId: string) => void;
  onRetryMissing: (meetingId: string) => void;
  onDeleted: (meetingId: string, wasAlreadyDeleted: boolean) => void;
  onArchived: (meetingId: string, archivedAt: string) => void;
  onRestored: (meetingId: string) => void;
}
