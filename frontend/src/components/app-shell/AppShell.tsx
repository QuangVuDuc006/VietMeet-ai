import { useEffect, useRef, useState, type ReactNode } from "react";

import { navigate, useAppLocation } from "../../app/navigation";
import type { ServiceHealth } from "../../hooks/useServiceHealth";
import { Sidebar } from "./Sidebar";

export interface AppShellProps {
  children: ReactNode;
  variant?: "dashboard" | "detail";
  navigationCounts?: { processing: number; archive: number };
  serviceStatus?: ServiceHealth;
}

function MenuIcon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      <path d="M4 7h16M4 12h16M4 17h16" />
    </svg>
  );
}

export function AppShell({
  children,
  variant = "dashboard",
  navigationCounts = { processing: 0, archive: 0 },
  serviceStatus = "checking",
}: AppShellProps) {
  const location = useAppLocation();
  const showsWorkspaceNavigation = variant !== "detail";
  const [isMobileOpen, setIsMobileOpen] = useState(false);
  const [isCollapsed, setIsCollapsed] = useState(
    () => window.localStorage.getItem("vietmeet:sidebar-collapsed") === "true",
  );
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    setIsMobileOpen(false);
    window.requestAnimationFrame(() =>
      document.getElementById("main-content")?.focus({ preventScroll: true }),
    );
  }, [location]);

  useEffect(() => {
    if (!isMobileOpen) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setIsMobileOpen(false);
        menuButtonRef.current?.focus();
      }
    };
    document.addEventListener("keydown", handleEscape);
    return () => document.removeEventListener("keydown", handleEscape);
  }, [isMobileOpen]);

  useEffect(() => {
    if (isMobileOpen) {
      window.requestAnimationFrame(() => {
        document
          .querySelector<HTMLAnchorElement>(".sidebar-create-button")
          ?.focus();
      });
    }
  }, [isMobileOpen]);

  const toggleCollapse = () => {
    setIsCollapsed((current) => {
      const next = !current;
      window.localStorage.setItem("vietmeet:sidebar-collapsed", String(next));
      return next;
    });
  };

  return (
    <div
      className={`product-shell product-shell--${variant} ${isCollapsed ? "product-shell--collapsed" : ""}`}
    >
      <a className="skip-link" href="#main-content">
        Chuyển đến nội dung chính
      </a>
      {showsWorkspaceNavigation ? (
        <Sidebar
          counts={navigationCounts}
          collapsed={isCollapsed}
          mobileOpen={isMobileOpen}
          onNavigate={() => setIsMobileOpen(false)}
          onToggleCollapse={toggleCollapse}
          serviceStatus={serviceStatus}
        />
      ) : null}
      {showsWorkspaceNavigation && isMobileOpen ? (
        <button
          className="sidebar-mobile-scrim"
          type="button"
          aria-label="Đóng menu"
          onClick={() => {
            setIsMobileOpen(false);
            menuButtonRef.current?.focus();
          }}
        />
      ) : null}
      <div className="app-workspace">
        {showsWorkspaceNavigation ? (
          <header className="mobile-app-header">
            <button
              ref={menuButtonRef}
              className="mobile-menu-button"
              type="button"
              aria-label="Mở menu"
              aria-expanded={isMobileOpen}
              onClick={() => setIsMobileOpen(true)}
            >
              <MenuIcon />
            </button>
            <a
              href="/dashboard"
              aria-label="VietMeet AI — Tổng quan"
              onClick={(event) => {
                if (
                  event.metaKey ||
                  event.ctrlKey ||
                  event.shiftKey ||
                  event.altKey
                )
                  return;
                event.preventDefault();
                navigate("/dashboard");
              }}
            >
              <span>V</span>
              <strong>VietMeet AI</strong>
            </a>
            <span
              className={`mobile-service-dot mobile-service-dot--${serviceStatus}`}
              title="Trạng thái dịch vụ local"
            />
          </header>
        ) : null}
        <main className="app-main" id="main-content" tabIndex={-1}>
          {children}
        </main>
        {showsWorkspaceNavigation ? (
          <footer className="app-footer">
            <span>VietMeet AI</span>
            <span>Dữ liệu và suy luận được xử lý trong môi trường cục bộ.</span>
          </footer>
        ) : null}
      </div>
    </div>
  );
}
