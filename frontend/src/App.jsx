import React, { useCallback, useEffect, useRef, useState } from "react";
import { AppShell } from "./components/layout/AppShell.jsx";
import { CommandPalette } from "./components/ui/CommandPalette.jsx";
import { ErrorBoundary } from "./components/ui/ErrorBoundary.jsx";
import {
  LiveAlertTray,
  playSoftAlertChime,
  showBrowserDesktopNotification,
} from "./components/ui/LiveAlertTray.jsx";
import { ToastProvider, useToast } from "./components/ui/ToastContext.jsx";
import { AuthProvider, useAuth } from "./context/AuthContext.jsx";
import { ThemeProvider } from "./context/ThemeContext.jsx";
import { apiRequest } from "./lib/api.js";
import { ActivityPage } from "./pages/ActivityPage.jsx";
import { AuthPage } from "./pages/AuthPage.jsx";
import { ChatPage } from "./pages/ChatPage.jsx";
import { HomePage } from "./pages/HomePage.jsx";
import { IntegrationsPage } from "./pages/IntegrationsPage.jsx";
import { SettingsPage } from "./pages/SettingsPage.jsx";
import { TasksPage } from "./pages/TasksPage.jsx";
import { WorkflowsPage } from "./pages/WorkflowsPage.jsx";

const POLL_INTERVAL_MS = 5000;
const ALERT_DURATION_MS = 16000;
const RECENT_STARTUP_WINDOW_MS = 15 * 60 * 1000;

function readSeenIds(storageKey) {
  try {
    const raw = localStorage.getItem(storageKey);
    const arr = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}

function writeSeenIds(storageKey, idsSet) {
  try {
    const trimmed = Array.from(idsSet).slice(-120);
    localStorage.setItem(storageKey, JSON.stringify(trimmed));
  } catch {
    // ignore storage quota errors
  }
}

function SatyzenWorkspace() {
  const { user, loading } = useAuth();
  const { pushToast } = useToast();
  const [activeTab, setActiveTab] = useState(() => {
    return window.location.pathname.includes("integrations") ? "integrations" : "home";
  });
  const [pendingApprovals, setPendingApprovals] = useState(0);
  const [unreadNotifications, setUnreadNotifications] = useState(0);
  const [notificationsList, setNotificationsList] = useState([]);
  const [liveAlerts, setLiveAlerts] = useState([]);
  const [tasksVersion, setTasksVersion] = useState(0);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [pendingChatPrompt, setPendingChatPrompt] = useState(null);
  const [newChatSignal, setNewChatSignal] = useState(0);
  const [notifPermission, setNotifPermission] = useState(() =>
    typeof window !== "undefined" && "Notification" in window ? Notification.permission : "unsupported"
  );

  const initializedRef = useRef(false);
  const seenNotifIdsRef = useRef(new Set());
  const seenApprovalIdsRef = useRef(new Set());
  const alertTimersRef = useRef(new Map());

  const dismissLiveAlert = useCallback((uid) => {
    const timer = alertTimersRef.current.get(uid);
    if (timer) {
      clearTimeout(timer);
      alertTimersRef.current.delete(uid);
    }
    setLiveAlerts((prev) => prev.filter((item) => item.uid !== uid));
  }, []);

  const scheduleAlertAutoDismiss = useCallback(
    (uid, delay = ALERT_DURATION_MS) => {
      const prevTimer = alertTimersRef.current.get(uid);
      if (prevTimer) clearTimeout(prevTimer);
      const timer = setTimeout(() => {
        dismissLiveAlert(uid);
      }, delay);
      alertTimersRef.current.set(uid, timer);
    },
    [dismissLiveAlert]
  );

  const handleAlertHover = useCallback(
    (uid, isHovering) => {
      if (isHovering) {
        const timer = alertTimersRef.current.get(uid);
        if (timer) {
          clearTimeout(timer);
          alertTimersRef.current.delete(uid);
        }
      } else {
        scheduleAlertAutoDismiss(uid, 6000);
      }
    },
    [scheduleAlertAutoDismiss]
  );

  const enqueueLiveAlert = useCallback(
    (alertItem) => {
      setLiveAlerts((prev) => {
        if (prev.some((a) => a.uid === alertItem.uid)) return prev;
        return [alertItem, ...prev].slice(0, 3);
      });
      scheduleAlertAutoDismiss(alertItem.uid);
    },
    [scheduleAlertAutoDismiss]
  );

  useEffect(() => {
    initializedRef.current = false;
    seenNotifIdsRef.current = user
      ? new Set(readSeenIds(`satyzen_alerted_notifs_${user.id}`))
      : new Set();
    seenApprovalIdsRef.current = new Set();
    setLiveAlerts([]);
    const timers = alertTimersRef.current;
    return () => {
      timers.forEach((t) => clearTimeout(t));
      timers.clear();
    };
  }, [user]);

  const refreshCounts = useCallback(async () => {
    if (!user) return;
    try {
      const [approvals, notifs] = await Promise.all([
        apiRequest("/activity/approvals"),
        apiRequest("/activity/notifications"),
      ]);
      const safeApprovals = Array.isArray(approvals) ? approvals : [];
      const safeNotifs = Array.isArray(notifs) ? notifs : [];

      setPendingApprovals(safeApprovals.filter((a) => a.status === "pending").length);
      setUnreadNotifications(safeNotifs.filter((n) => !n.is_read).length);
      setNotificationsList(safeNotifs);

      // Clear any live notification popup once marked read elsewhere (e.g. Activity page)
      const readSet = new Set(safeNotifs.filter((n) => n.is_read).map((n) => `notif-${n.id}`));
      if (readSet.size > 0) {
        setLiveAlerts((prev) => prev.filter((a) => !readSet.has(a.uid)));
      }

      const nowMs = Date.now();
      const storageKey = `satyzen_alerted_notifs_${user.id}`;
      const newPopups = [];

      if (!initializedRef.current) {
        // On first load: surface unread notifications from the last 15 minutes not yet popped in this browser
        for (const n of safeNotifs) {
          if (!seenNotifIdsRef.current.has(n.id)) {
            const createdMs = n.created_at ? new Date(n.created_at).getTime() : 0;
            const isRecent = nowMs - createdMs <= RECENT_STARTUP_WINDOW_MS;
            if (!n.is_read && isRecent) {
              newPopups.push({
                uid: `notif-${n.id}`,
                kind: "notification",
                sourceId: n.id,
                title: n.title,
                message: n.message,
                level: n.level || "info",
                createdAt: n.created_at,
              });
            }
            seenNotifIdsRef.current.add(n.id);
          }
        }
        for (const a of safeApprovals) {
          seenApprovalIdsRef.current.add(a.id);
        }
        writeSeenIds(storageKey, seenNotifIdsRef.current);
        initializedRef.current = true;
      } else {
        // Subsequent polls: pop up EVERY newly created unread notification or new pending approval
        let added = false;
        for (const n of safeNotifs) {
          if (!seenNotifIdsRef.current.has(n.id)) {
            seenNotifIdsRef.current.add(n.id);
            added = true;
            if (!n.is_read) {
              newPopups.push({
                uid: `notif-${n.id}`,
                kind: "notification",
                sourceId: n.id,
                title: n.title,
                message: n.message,
                level: n.level || "info",
                createdAt: n.created_at,
              });
            }
          }
        }
        if (added) {
          writeSeenIds(storageKey, seenNotifIdsRef.current);
        }

        for (const a of safeApprovals) {
          if (!seenApprovalIdsRef.current.has(a.id)) {
            seenApprovalIdsRef.current.add(a.id);
            if (a.status === "pending") {
              newPopups.push({
                uid: `approval-${a.id}`,
                kind: "approval",
                sourceId: a.id,
                title: a.title,
                message: `Action "${a.action_type}" requires your explicit confirmation before execution.`,
                level: "warn",
                createdAt: a.created_at,
              });
            }
          }
        }
      }

      if (newPopups.length > 0) {
        playSoftAlertChime();
        newPopups
          .slice(0, 3)
          .reverse()
          .forEach((popup) => {
            enqueueLiveAlert(popup);
            showBrowserDesktopNotification(popup.title, popup.message, () => {
              setActiveTab("activity");
              dismissLiveAlert(popup.uid);
            });
          });
      }
    } catch {
      // ignore transient polling failure
    }
  }, [dismissLiveAlert, enqueueLiveAlert, user]);

  useEffect(() => {
    refreshCounts();
    const timer = setInterval(refreshCounts, POLL_INTERVAL_MS);
    const onVisibility = () => {
      if (document.visibilityState === "visible") {
        refreshCounts();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [refreshCounts]);

  useEffect(() => {
    const onGlobalKey = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener("keydown", onGlobalKey);
    return () => window.removeEventListener("keydown", onGlobalKey);
  }, []);

  const handleMarkOneRead = async (notifId) => {
    try {
      await apiRequest(`/activity/notifications/${notifId}/read`, { method: "POST" });
      dismissLiveAlert(`notif-${notifId}`);
      await refreshCounts();
    } catch {
      // ignore transient failure
    }
  };

  const handleMarkAllRead = async () => {
    try {
      await apiRequest("/activity/notifications/read-all", { method: "POST" });
      setLiveAlerts((prev) => prev.filter((a) => a.kind !== "notification"));
      await refreshCounts();
    } catch {
      // ignore transient failure
    }
  };

  const handleEnableDesktopPopups = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) {
      pushToast("Browser desktop notifications are not supported in this browser.", "error");
      return;
    }
    try {
      const result = await Notification.requestPermission();
      setNotifPermission(result);
      if (result === "granted") {
        pushToast("Desktop popup alerts enabled! Workflows will notify you even in background tabs.", "success");
        showBrowserDesktopNotification(
          "Satyzen AI Alerts Active",
          "You will now receive live popup alerts for scheduled workflows and reminders."
        );
      } else if (result === "denied") {
        pushToast("Desktop notifications were blocked in browser site settings.", "error");
      }
    } catch {
      pushToast("Could not request desktop notification permission.", "error");
    }
  };

  const handleLaunchPromptFromHome = (promptText) => {
    setPendingChatPrompt(promptText);
    setActiveTab("chat");
  };

  if (loading) {
    return (
      <div className="app-boot-screen">
        <div className="skeleton" style={{ width: "36px", height: "36px", borderRadius: "10px" }} />
        <span>Initializing Satyzen AI...</span>
      </div>
    );
  }

  if (!user) {
    return <AuthPage />;
  }

  return (
    <>
      <AppShell
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        pendingApprovalsCount={pendingApprovals}
        unreadNotificationsCount={unreadNotifications}
        notifications={notificationsList}
        onMarkOneRead={handleMarkOneRead}
        onMarkAllRead={handleMarkAllRead}
        notifPermission={notifPermission}
        onEnableDesktopPopups={handleEnableDesktopPopups}
        onOpenPalette={() => setPaletteOpen(true)}
      >
        <ErrorBoundary key={activeTab}>
          {activeTab === "home" && (
            <HomePage onLaunchPrompt={handleLaunchPromptFromHome} />
          )}
          {activeTab === "chat" && (
            <ChatPage
              onWorkflowChanged={refreshCounts}
              onTasksChanged={() => setTasksVersion((v) => v + 1)}
              pendingPrompt={pendingChatPrompt}
              onPendingPromptConsumed={() => setPendingChatPrompt(null)}
              newChatSignal={newChatSignal}
            />
          )}
          {activeTab === "workflows" && <WorkflowsPage onActivityChanged={refreshCounts} />}
          {activeTab === "tasks" && <TasksPage refreshTrigger={tasksVersion} />}
          {activeTab === "integrations" && <IntegrationsPage />}
          {activeTab === "activity" && <ActivityPage onCountsUpdated={refreshCounts} />}
          {activeTab === "settings" && <SettingsPage />}
        </ErrorBoundary>
      </AppShell>

      <LiveAlertTray
        alerts={liveAlerts}
        onDismiss={dismissLiveAlert}
        onPauseHover={handleAlertHover}
        onMarkRead={(alert) => handleMarkOneRead(alert.sourceId)}
        onOpenActivity={(alert) => {
          if (alert.kind === "notification" && alert.sourceId) {
            handleMarkOneRead(alert.sourceId);
          } else {
            dismissLiveAlert(alert.uid);
          }
          setActiveTab("activity");
        }}
      />

      <CommandPalette
        open={paletteOpen}
        onClose={() => setPaletteOpen(false)}
        onNavigate={setActiveTab}
        onNewChat={() => setNewChatSignal((s) => s + 1)}
      />
    </>
  );
}

export default function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <ErrorBoundary>
            <SatyzenWorkspace />
          </ErrorBoundary>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}
