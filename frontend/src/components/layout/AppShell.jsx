import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  Bell,
  BellRing,
  Check,
  CheckSquare,
  ChevronUp,
  Command,
  Home,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plug,
  Settings,
  Sun,
  Workflow,
  X,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext.jsx";
import { useTheme } from "../../context/ThemeContext.jsx";
import { SatyzenLogoMark } from "../ui/SatyzenLogoMark.jsx";
import "./AppShell.css";

const NAV_ITEMS = [
  { id: "home", label: "Home", icon: Home },
  { id: "chat", label: "AI Assistant", icon: MessageSquare },
  { id: "workflows", label: "Workflows", icon: Workflow },
  { id: "tasks", label: "Tasks", icon: CheckSquare },
  { id: "integrations", label: "Integrations", icon: Plug },
  { id: "activity", label: "Activity", icon: Activity },
];

const PAGE_META = [...NAV_ITEMS, { id: "settings", label: "Settings", icon: Settings }];

function getInitials(name, email) {
  const source = (name || email || "S").trim();
  const parts = source.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) {
    return `${parts[0][0]}${parts[1][0]}`.toUpperCase();
  }
  return source.slice(0, 2).toUpperCase();
}

export function AppShell({
  activeTab,
  onSelectTab,
  pendingApprovalsCount = 0,
  unreadNotificationsCount = 0,
  notifications = [],
  onMarkOneRead,
  onMarkAllRead,
  notifPermission = "unsupported",
  onEnableDesktopPopups,
  onOpenPalette,
  children,
}) {
  const { user, logout } = useAuth();
  const { theme, setTheme, toggleTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);

  const profileRef = useRef(null);
  const notifRef = useRef(null);

  useEffect(() => {
    const onOutside = (e) => {
      if (profileRef.current && !profileRef.current.contains(e.target)) {
        setProfileOpen(false);
      }
      if (notifRef.current && !notifRef.current.contains(e.target)) {
        setNotifOpen(false);
      }
    };
    const onEsc = (e) => {
      if (e.key === "Escape") {
        setProfileOpen(false);
        setNotifOpen(false);
      }
    };
    document.addEventListener("mousedown", onOutside);
    window.addEventListener("keydown", onEsc);
    return () => {
      document.removeEventListener("mousedown", onOutside);
      window.removeEventListener("keydown", onEsc);
    };
  }, []);

  const badgeFor = (id) => {
    if (id === "activity") {
      const total = pendingApprovalsCount + unreadNotificationsCount;
      return total > 0 ? total : null;
    }
    return null;
  };

  const activeItem = PAGE_META.find((n) => n.id === activeTab) || NAV_ITEMS[0];
  const ActiveIcon = activeItem.icon;

  const renderSidebar = (isMobileDrawer = false) => {
    const isNarrow = collapsed && !isMobileDrawer;
    return (
      <div className="sidebar">
        <div>
          <div className="sidebar__header">
            <div className="sidebar__brand">
              <SatyzenLogoMark size={30} />
              {!isNarrow && (
                <div className="sidebar__brand-text">
                  <div className="sidebar__brand-name">Satyzen AI</div>
                  <div className="sidebar__brand-tag">Your AI. Your Work.</div>
                </div>
              )}
            </div>

            {!isMobileDrawer && (
              <button
                type="button"
                onClick={() => setCollapsed((c) => !c)}
                className="btn-icon sidebar__collapse-btn"
                title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
                aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              >
                {collapsed ? <PanelLeftOpen size={15} /> : <PanelLeftClose size={15} />}
              </button>
            )}

            {isMobileDrawer && (
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="btn-icon mobile-close-btn"
                aria-label="Close navigation"
              >
                <X size={16} />
              </button>
            )}
          </div>

          <nav className="sidebar__nav" aria-label="Primary navigation">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === item.id;
              const badge = badgeFor(item.id);
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    onSelectTab(item.id);
                    setMobileOpen(false);
                  }}
                  title={isNarrow ? item.label : undefined}
                  className={`sidebar__nav-item ${
                    isActive ? "sidebar__nav-item--active" : ""
                  } ${isNarrow ? "sidebar__nav-item--collapsed" : ""}`}
                >
                  <span className="sidebar__nav-left">
                    <Icon size={15} className="sidebar__nav-icon" />
                    {!isNarrow && <span>{item.label}</span>}
                  </span>
                  {!isNarrow && badge !== null && <span className="sidebar__badge">{badge}</span>}
                </button>
              );
            })}
          </nav>
        </div>

        {/* Footer Profile Menu */}
        <div className="sidebar__footer" ref={!isMobileDrawer ? profileRef : undefined}>
          {profileOpen && !isMobileDrawer && user && (
            <div className="profile-menu" role="menu">
              <div className="profile-menu__info">
                <div className="profile-meta__name">{user.full_name}</div>
                <div className="profile-meta__email">{user.email}</div>
                <div className="profile-menu__tz">Timezone: {user.timezone || "Asia/Kolkata"}</div>
              </div>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  toggleTheme();
                  setProfileOpen(false);
                }}
                className="profile-menu__item"
              >
                {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
                <span>{theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode"}</span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  onSelectTab("settings");
                  setProfileOpen(false);
                }}
                className="profile-menu__item"
              >
                <Settings size={14} />
                <span>Preferences & Settings</span>
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setProfileOpen(false);
                  logout();
                }}
                className="profile-menu__item profile-menu__item--danger"
              >
                <LogOut size={14} />
                <span>Sign Out</span>
              </button>
            </div>
          )}

          {user && (
            <button
              type="button"
              onClick={() => {
                if (isMobileDrawer) {
                  onSelectTab("settings");
                  setMobileOpen(false);
                } else {
                  setProfileOpen((o) => !o);
                }
              }}
              aria-expanded={profileOpen}
              className={`profile-trigger ${isNarrow ? "profile-trigger--collapsed" : ""}`}
              title={user.email}
            >
              <div className="profile-avatar">{getInitials(user.full_name, user.email)}</div>
              {!isNarrow && (
                <>
                  <div className="profile-meta">
                    <div className="profile-meta__name">{user.full_name}</div>
                    <div className="profile-meta__email">{user.email}</div>
                  </div>
                  <ChevronUp size={14} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
                </>
              )}
            </button>
          )}
        </div>
      </div>
    );
  };

  return (
    <div className="shell">
      <aside className={`shell__desktop-aside ${collapsed ? "shell__desktop-aside--collapsed" : ""}`}>
        {renderSidebar(false)}
      </aside>

      {mobileOpen && (
        <div className="mobile-drawer-overlay">
          <div className="mobile-drawer-panel">{renderSidebar(true)}</div>
          <div className="mobile-drawer-scrim" onClick={() => setMobileOpen(false)} />
        </div>
      )}

      <div className="shell__main-wrap">
        <header className="topbar">
          <div className="topbar__left">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="btn-icon mobile-menu-btn"
              aria-label="Open menu"
            >
              <Menu size={18} />
            </button>
            <div className="topbar__crumb">
              <ActiveIcon size={15} style={{ color: "var(--brand)" }} />
              <span>{activeItem.label}</span>
            </div>
          </div>

          <div className="topbar__actions">
            <button
              type="button"
              onClick={onOpenPalette}
              className="topbar__cmd-btn"
              title="Open Command Palette (Ctrl+K)"
            >
              <Command size={13} />
              <span className="topbar__cmd-text">Search or jump...</span>
              <span className="kbd">Ctrl+K</span>
            </button>

            <div className="notif-wrap" ref={notifRef}>
              <button
                type="button"
                onClick={() => setNotifOpen((o) => !o)}
                className="btn-icon notif-trigger-btn"
                title="Notifications"
                aria-label="Notifications"
              >
                <Bell size={16} />
                {unreadNotificationsCount > 0 && (
                  <span className="notif-count-badge">
                    {unreadNotificationsCount > 9 ? "9+" : unreadNotificationsCount}
                  </span>
                )}
              </button>

              {notifOpen && (
                <div className="notif-popover">
                  <div className="notif-popover__header">
                    <span>Notifications ({unreadNotificationsCount} unread)</span>
                    {unreadNotificationsCount > 0 && onMarkAllRead && (
                      <button
                        type="button"
                        onClick={() => onMarkAllRead()}
                        className="btn btn-ghost btn-sm"
                      >
                        <Check size={12} />
                        Mark read
                      </button>
                    )}
                  </div>
                  {notifPermission === "default" && onEnableDesktopPopups && (
                    <div className="notif-desktop-bar">
                      <span>Want popups even when minimized?</span>
                      <button
                        type="button"
                        onClick={onEnableDesktopPopups}
                        className="btn btn-primary btn-sm"
                      >
                        <BellRing size={12} />
                        <span>Enable Desktop Alerts</span>
                      </button>
                    </div>
                  )}
                  {notifPermission === "denied" && (
                    <div className="notif-desktop-bar notif-desktop-bar--muted">
                      <span>Desktop popups blocked in browser settings (in-app popups still active).</span>
                    </div>
                  )}
                  <div className="notif-popover__list">
                    {notifications.length === 0 ? (
                      <div style={{ padding: "20px 10px", textAlign: "center", fontSize: "0.76rem", color: "var(--text-muted)" }}>
                        No notifications yet.
                      </div>
                    ) : (
                      notifications.slice(0, 6).map((n) => (
                        <button
                          key={n.id}
                          type="button"
                          onClick={() => {
                            if (!n.is_read) onMarkOneRead?.(n.id);
                          }}
                          className={`notif-popover__item ${
                            !n.is_read ? "notif-popover__item--unread" : ""
                          }`}
                        >
                          <div className="notif-popover__title">{n.title}</div>
                          <div className="notif-popover__msg">{n.message}</div>
                        </button>
                      ))
                    )}
                  </div>
                  <div className="notif-popover__footer">
                    <span style={{ fontSize: "0.7rem", color: "var(--text-muted)" }}>
                      {pendingApprovalsCount} pending approval{pendingApprovalsCount === 1 ? "" : "s"}
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        setNotifOpen(false);
                        onSelectTab("activity");
                      }}
                      className="btn btn-ghost btn-sm"
                    >
                      View Activity
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="shell-theme-pill" role="group" aria-label="Color theme toggle">
              <button
                type="button"
                onClick={() => setTheme("light")}
                className={`shell-theme-pill__btn ${theme === "light" ? "shell-theme-pill__btn--active" : ""}`}
                title="Light mode"
                aria-label="Light mode"
              >
                <Sun size={14} />
              </button>
              <button
                type="button"
                onClick={() => setTheme("dark")}
                className={`shell-theme-pill__btn ${theme === "dark" ? "shell-theme-pill__btn--active" : ""}`}
                title="Dark mode"
                aria-label="Dark mode"
              >
                <Moon size={14} />
              </button>
            </div>
          </div>
        </header>

        <main className="shell__main">{children}</main>
      </div>
    </div>
  );
}
