import type { MouseEvent, ReactNode } from "react";

import { appPathname, navigate, useAppLocation } from "../../app/navigation";
import type { ServiceHealth } from "../../hooks/useServiceHealth";
import { ThemeToggle } from "../ThemeToggle";

type IconName =
  | "archive"
  | "chevron"
  | "dashboard"
  | "menu"
  | "plus"
  | "recordings"
  | "settings"
  | "spinner";

function NavIcon({ name }: { name: IconName }) {
  const paths: Record<IconName, ReactNode> = {
    archive: (
      <>
        <path d="M4 7h16v13H4Z" />
        <path d="M3 4h18v3H3Zm6 7h6" />
      </>
    ),
    chevron: <path d="m9 6 6 6-6 6" />,
    dashboard: (
      <>
        <rect x="4" y="4" width="6" height="6" rx="1" />
        <rect x="14" y="4" width="6" height="6" rx="1" />
        <rect x="4" y="14" width="6" height="6" rx="1" />
        <rect x="14" y="14" width="6" height="6" rx="1" />
      </>
    ),
    menu: <path d="M4 7h16M4 12h16M4 17h16" />,
    plus: <path d="M12 5v14M5 12h14" />,
    recordings: (
      <>
        <path d="M6 4.5h12v15H6Z" />
        <path d="M9 9h6m-6 3h6m-6 3h4" />
      </>
    ),
    settings: (
      <>
        <circle cx="12" cy="12" r="3" />
        <path d="M19 12l2-1-2-3-2 .5-1.5-1L15 5H9l-.5 2.5-1.5 1L5 8l-2 3 2 1v2l-2 1 2 3 2-.5 1.5 1L9 21h6l.5-2.5 1.5-1 2 .5 2-3-2-1v-2Z" />
      </>
    ),
    spinner: <path d="M20 12a8 8 0 1 1-2.34-5.66M20 4v5h-5" />,
  };
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24">
      {paths[name]}
    </svg>
  );
}

interface NavItem {
  label: string;
  path: string;
  icon: IconName;
  active: boolean;
  badge?: number;
}

export interface SidebarNavSectionProps {
  label: string;
  items: NavItem[];
  collapsed: boolean;
  onNavigate?: () => void;
}

export function SidebarNavSection({
  label,
  items,
  collapsed,
  onNavigate,
}: SidebarNavSectionProps) {
  const navigateTo = (event: MouseEvent<HTMLAnchorElement>, path: string) => {
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
      return;
    event.preventDefault();
    navigate(path);
    onNavigate?.();
  };

  return (
    <section className="sidebar-nav-section" aria-label={label}>
      <p>{label}</p>
      <ul>
        {items.map((item) => (
          <li key={item.path}>
            <a
              className={`sidebar-nav__item ${item.active ? "sidebar-nav__item--active" : ""}`}
              aria-current={item.active ? "page" : undefined}
              aria-label={
                collapsed
                  ? `${item.label}${item.badge ? ` ${item.badge}` : ""}`
                  : undefined
              }
              href={item.path}
              title={collapsed ? item.label : undefined}
              onClick={(event) => navigateTo(event, item.path)}
            >
              <NavIcon name={item.icon} />
              <span>{item.label}</span>
              {typeof item.badge === "number" && item.badge > 0 ? (
                <small aria-label={`${item.badge} mục`}>{item.badge}</small>
              ) : null}
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

export function CreateRecordingButton({
  collapsed,
  onNavigate,
}: {
  collapsed: boolean;
  onNavigate?: () => void;
}) {
  return (
    <a
      className="sidebar-create-button"
      href="/recordings/new"
      aria-label={collapsed ? "Tạo bản ghi mới" : undefined}
      title={collapsed ? "Tạo bản ghi mới" : undefined}
      onClick={(event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        navigate("/recordings/new");
        onNavigate?.();
      }}
    >
      <NavIcon name="plus" />
      <span>Tạo bản ghi mới</span>
    </a>
  );
}

export interface SidebarProps {
  counts?: { processing: number; archive: number };
  collapsed?: boolean;
  mobileOpen?: boolean;
  onNavigate?: () => void;
  onToggleCollapse?: () => void;
  serviceStatus?: ServiceHealth;
}

export function Sidebar({
  counts = { processing: 0, archive: 0 },
  collapsed = false,
  mobileOpen = false,
  onNavigate,
  onToggleCollapse,
  serviceStatus = "checking",
}: SidebarProps) {
  const pathname = appPathname(useAppLocation());
  const isRecordingRoute =
    pathname === "/recordings" ||
    (/^\/recordings\/[^/]+$/.test(pathname) && pathname !== "/recordings/new");
  const healthLabel =
    serviceStatus === "online"
      ? "Dịch vụ đang kết nối"
      : serviceStatus === "offline"
        ? "Dịch vụ chưa kết nối"
        : "Đang kiểm tra dịch vụ";

  const mainItems: NavItem[] = [
    {
      label: "Tổng quan",
      path: "/dashboard",
      icon: "dashboard",
      active: pathname === "/dashboard",
    },
    {
      label: "Bản ghi",
      path: "/recordings",
      icon: "recordings",
      active: isRecordingRoute,
    },
    {
      label: "Đang xử lý",
      path: "/processing",
      icon: "spinner",
      active: pathname === "/processing",
      badge: counts.processing,
    },
    {
      label: "Lưu trữ",
      path: "/archive",
      icon: "archive",
      active: pathname === "/archive",
      badge: counts.archive,
    },
  ];
  const systemItems: NavItem[] = [
    {
      label: "Cài đặt",
      path: "/settings",
      icon: "settings",
      active: pathname === "/settings",
    },
  ];

  return (
    <aside
      className={`product-sidebar ${collapsed ? "product-sidebar--collapsed" : ""} ${mobileOpen ? "product-sidebar--open" : ""}`}
      aria-label="Thanh bên VietMeet AI"
    >
      <div className="sidebar-brand" aria-label="VietMeet AI">
        <span className="sidebar-brand__mark" aria-hidden="true">
          <svg viewBox="0 0 24 24">
            <path d="M4 13h3l2-6 3 11 2-8 2 3h4" />
          </svg>
        </span>
        <span>
          <strong>VietMeet AI</strong>
          <small>Meeting workspace</small>
        </span>
      </div>

      <CreateRecordingButton collapsed={collapsed} onNavigate={onNavigate} />

      <nav className="sidebar-nav" aria-label="Điều hướng chính">
        <SidebarNavSection
          label="Không gian làm việc"
          items={mainItems}
          collapsed={collapsed}
          onNavigate={onNavigate}
        />
        <SidebarNavSection
          label="Hệ thống"
          items={systemItems}
          collapsed={collapsed}
          onNavigate={onNavigate}
        />
      </nav>

      <div className="sidebar-footer">
        <div
          className={`service-status service-status--${serviceStatus}`}
          title={healthLabel}
        >
          <span aria-hidden="true" />
          <div>
            <strong>Local MVP</strong>
            <small>{healthLabel}</small>
          </div>
        </div>
        <div className="workspace-user">
          <span aria-hidden="true">VM</span>
          <div>
            <strong>VietMeet Workspace</strong>
            <small>Thiết bị cục bộ</small>
          </div>
        </div>
        <ThemeToggle />
        <button
          className="sidebar-collapse-button"
          type="button"
          aria-label={collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên"}
          aria-pressed={collapsed}
          onClick={onToggleCollapse}
        >
          <NavIcon name="chevron" />
          <span>{collapsed ? "Mở rộng" : "Thu gọn"}</span>
        </button>
      </div>
    </aside>
  );
}
