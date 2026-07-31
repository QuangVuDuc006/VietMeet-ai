import { useSyncExternalStore } from "react";

const NAVIGATION_EVENT = "vietmeet:navigation";

function subscribe(listener: () => void) {
  window.addEventListener("popstate", listener);
  window.addEventListener(NAVIGATION_EVENT, listener);
  return () => {
    window.removeEventListener("popstate", listener);
    window.removeEventListener(NAVIGATION_EVENT, listener);
  };
}

function snapshot(): string {
  return `${window.location.pathname}${window.location.search}`;
}

export function useAppLocation(): string {
  return useSyncExternalStore(subscribe, snapshot, () => "/");
}

export function navigate(to: string, options?: { replace?: boolean }): void {
  if (snapshot() === to) {
    return;
  }
  if (options?.replace) {
    window.history.replaceState(null, "", to);
  } else {
    window.history.pushState(null, "", to);
  }
  window.dispatchEvent(new Event(NAVIGATION_EVENT));
}

export function meetingPath(meetingId: string): string {
  return `/recordings/${encodeURIComponent(meetingId)}`;
}

export function meetingIdFromPath(pathname: string): string | null {
  const match = pathname.match(/^\/(recordings|meetings)\/([^/]+)\/?$/);
  if (!match) {
    return null;
  }
  if (match[1] === "recordings" && match[2] === "new") {
    return null;
  }
  try {
    return decodeURIComponent(match[2]);
  } catch {
    return null;
  }
}

export function appPathname(location: string): string {
  return location.split("?")[0].replace(/\/$/, "") || "/";
}

export function legacyRedirect(pathname: string): string | null {
  if (pathname === "/") return "/dashboard";
  if (pathname === "/meetings") return "/recordings";
  const legacyMeetingId = pathname.match(/^\/meetings\/([^/]+)\/?$/)?.[1];
  return legacyMeetingId ? `/recordings/${legacyMeetingId}` : null;
}

export function isKnownAppPath(pathname: string): boolean {
  return (
    [
      "/dashboard",
      "/recordings",
      "/recordings/new",
      "/processing",
      "/archive",
      "/settings",
      "/style-guide",
    ].includes(pathname) || meetingIdFromPath(pathname) !== null
  );
}
