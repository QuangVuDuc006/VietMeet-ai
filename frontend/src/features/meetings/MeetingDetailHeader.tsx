import { useEffect, useRef, type ReactNode } from "react";

import { Button, StatusBadge } from "../../components/ui";
import type { MeetingSummary } from "../../types/api";
import { meetingTitle } from "./meetingFormatters";

export interface MeetingDetailHeaderProps {
  meeting: MeetingSummary;
  onBack: () => void;
  actions?: ReactNode;
}

function BackIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="m15 18-6-6 6-6M9 12h10" />
    </svg>
  );
}

export function MeetingDetailHeader({
  meeting,
  onBack,
  actions,
}: MeetingDetailHeaderProps) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  const title = meetingTitle(meeting.title, meeting.original_filename);

  useEffect(() => {
    headingRef.current?.focus();
  }, [meeting.id]);

  return (
    <header className="meeting-detail-header">
      <button
        type="button"
        className="meeting-detail-header__brand"
        onClick={onBack}
        aria-label="Về trang chủ VietMeet AI"
      >
        <span aria-hidden="true">V</span>
        <strong>VietMeet AI</strong>
      </button>

      <div className="meeting-detail-header__context">
        <Button
          className="meeting-detail-header__back"
          variant="ghost"
          onClick={onBack}
        >
          <BackIcon />
          Quay lại cuộc họp
        </Button>

        <div className="meeting-detail-header__title">
          <div>
            <h1 ref={headingRef} tabIndex={-1}>
              {title}
            </h1>
            <p>{meeting.original_filename}</p>
          </div>
          <StatusBadge status={meeting.status} />
        </div>
      </div>

      {actions ? <div className="meeting-detail-header__actions">{actions}</div> : null}
    </header>
  );
}
