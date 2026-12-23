import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  CheckSquare,
  Home,
  MessageSquare,
  MessageSquarePlus,
  Moon,
  Plug,
  Search,
  Settings,
  Sun,
  Workflow,
} from "lucide-react";
import { useTheme } from "../../context/ThemeContext.jsx";
import "./CommandPalette.css";

export function CommandPalette({ open, onClose, onNavigate, onNewChat }) {
  const { theme, toggleTheme } = useTheme();
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    if (open) {
      setQuery("");
      setActiveIndex(0);
    }
  }, [open]);

  const commands = useMemo(
    () => [
      {
        id: "nav-home",
        group: "Navigate",
        label: "Go to Home Overview",
        hint: "Workspace",
        icon: Home,
        run: () => onNavigate("home"),
      },
      {
        id: "nav-chat",
        group: "Navigate",
        label: "Go to AI Assistant",
        hint: "Chat, Compose & Calendar",
        icon: MessageSquare,
        run: () => onNavigate("chat"),
      },
      {
        id: "nav-workflows",
        group: "Navigate",
        label: "Go to Workflows",
        hint: "Scheduled automations",
        icon: Workflow,
        run: () => onNavigate("workflows"),
      },
      {
        id: "nav-tasks",
        group: "Navigate",
        label: "Go to Tasks",
        hint: "Action items & due dates",
        icon: CheckSquare,
        run: () => onNavigate("tasks"),
      },
      {
        id: "nav-integrations",
        group: "Navigate",
        label: "Go to Integrations & MCP",
        hint: "Google OAuth & MCP inspector",
        icon: Plug,
        run: () => onNavigate("integrations"),
      },
      {
        id: "nav-activity",
        group: "Navigate",
        label: "Go to Activity & Approvals",
        hint: "Execution logs & alerts",
        icon: Activity,
        run: () => onNavigate("activity"),
      },
      {
        id: "nav-settings",
        group: "Navigate",
        label: "Go to Settings",
        hint: "Timezone, model & theme",
        icon: Settings,
        run: () => onNavigate("settings"),
      },
      {
        id: "action-new-chat",
        group: "Quick Actions",
        label: "Start a New Conversation",
        hint: "AI Assistant",
        icon: MessageSquarePlus,
        run: () => {
          onNavigate("chat");
          onNewChat?.();
        },
      },
      {
        id: "action-theme",
        group: "Preferences",
        label: theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode",
        hint: "Appearance",
        icon: theme === "dark" ? Sun : Moon,
        run: () => toggleTheme(),
      },
    ],
    [onNavigate, onNewChat, theme, toggleTheme]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands.filter(
      (c) => c.label.toLowerCase().includes(q) || c.hint.toLowerCase().includes(q)
    );
  }, [commands, query]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((prev) => (filtered.length ? (prev + 1) % filtered.length : 0));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((prev) => (filtered.length ? (prev - 1 + filtered.length) % filtered.length : 0));
      } else if (e.key === "Enter" && filtered[activeIndex]) {
        e.preventDefault();
        filtered[activeIndex].run();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, filtered, activeIndex, onClose]);

  if (!open) return null;

  let currentGroup = "";

  return (
    <div className="palette-backdrop" role="dialog" aria-modal="true" onClick={onClose}>
      <div className="palette-box" onClick={(e) => e.stopPropagation()}>
        <div className="palette-search-row">
          <Search size={16} className="palette-search-icon" />
          <input
            autoFocus
            type="text"
            value={query}
            onChange={(e) => {
              setQuery(e.target.value);
              setActiveIndex(0);
            }}
            placeholder="Jump to view or run a quick action..."
            className="palette-search-input"
          />
          <span className="kbd">ESC</span>
        </div>

        <div className="palette-list">
          {filtered.length === 0 ? (
            <div className="palette-empty">No matching commands for "{query}".</div>
          ) : (
            filtered.map((item, idx) => {
              const Icon = item.icon;
              const showGroup = item.group !== currentGroup;
              currentGroup = item.group;
              return (
                <React.Fragment key={item.id}>
                  {showGroup && <div className="palette-group-label">{item.group}</div>}
                  <button
                    type="button"
                    onMouseEnter={() => setActiveIndex(idx)}
                    onClick={() => {
                      item.run();
                      onClose();
                    }}
                    className={`palette-item ${idx === activeIndex ? "palette-item--active" : ""}`}
                  >
                    <span className="palette-item__left">
                      <Icon size={15} className="palette-item__icon" />
                      <span>{item.label}</span>
                      <span className="palette-item__sub">{item.hint}</span>
                    </span>
                    {idx === activeIndex && <span className="kbd">↵</span>}
                  </button>
                </React.Fragment>
              );
            })
          )}
        </div>

        <div className="palette-footer">
          <span>Use ↑ ↓ to navigate · Enter to run</span>
          <span>Satyzen Quick Command</span>
        </div>
      </div>
    </div>
  );
}
