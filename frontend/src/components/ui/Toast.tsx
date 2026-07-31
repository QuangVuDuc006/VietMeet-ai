import { useCallback, useEffect, useRef, useState } from "react";

import { IconButton } from "./IconButton";

export interface ToastProps {
  message: string | null;
  onDismiss: () => void;
}

const AUTO_DISMISS_DELAY_MS = 2_500;
const EXIT_ANIMATION_DURATION_MS = 220;

export function Toast({ message, onDismiss }: ToastProps) {
  const [renderedMessage, setRenderedMessage] = useState(message);
  const [isExiting, setIsExiting] = useState(false);
  const renderedMessageRef = useRef(message);
  const autoDismissTimerRef = useRef<number | null>(null);
  const exitTimerRef = useRef<number | null>(null);
  const onDismissRef = useRef(onDismiss);

  useEffect(() => {
    onDismissRef.current = onDismiss;
  }, [onDismiss]);

  const clearAutoDismissTimer = useCallback(() => {
    if (autoDismissTimerRef.current !== null) {
      window.clearTimeout(autoDismissTimerRef.current);
      autoDismissTimerRef.current = null;
    }
  }, []);

  const clearExitTimer = useCallback(() => {
    if (exitTimerRef.current !== null) {
      window.clearTimeout(exitTimerRef.current);
      exitTimerRef.current = null;
    }
  }, []);

  const beginExit = useCallback((notifyParent: boolean) => {
    clearAutoDismissTimer();
    if (exitTimerRef.current !== null) return;

    setIsExiting(true);
    exitTimerRef.current = window.setTimeout(() => {
      exitTimerRef.current = null;
      renderedMessageRef.current = null;
      setRenderedMessage(null);
      setIsExiting(false);
      if (notifyParent) onDismissRef.current();
    }, EXIT_ANIMATION_DURATION_MS);
  }, [clearAutoDismissTimer]);

  useEffect(() => {
    clearAutoDismissTimer();
    clearExitTimer();

    if (message) {
      renderedMessageRef.current = message;
      setRenderedMessage(message);
      setIsExiting(false);
      autoDismissTimerRef.current = window.setTimeout(
        () => beginExit(true),
        AUTO_DISMISS_DELAY_MS,
      );
    } else if (renderedMessageRef.current) {
      beginExit(false);
    }
  }, [
    beginExit,
    clearAutoDismissTimer,
    clearExitTimer,
    message,
  ]);

  useEffect(() => () => {
    clearAutoDismissTimer();
    clearExitTimer();
  }, [clearAutoDismissTimer, clearExitTimer]);

  if (!renderedMessage) {
    return null;
  }

  return (
    <div
      className="ui-toast"
      role="status"
      aria-live="polite"
      aria-atomic="true"
      data-state={isExiting ? "closing" : "open"}
    >
      <span className="ui-toast__mark" aria-hidden="true">
        <svg viewBox="0 0 24 24">
          <path d="m6 12 4 4 8-9" />
        </svg>
      </span>
      {renderedMessage}
      <IconButton
        label="Đóng thông báo"
        variant="ghost"
        onClick={() => beginExit(true)}
      >
        <svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="m7 7 10 10M17 7 7 17" />
        </svg>
      </IconButton>
    </div>
  );
}
