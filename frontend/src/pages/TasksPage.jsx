import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Circle,
  Clock,
  Edit3,
  Plus,
  RefreshCw,
  Trash2,
  X,
} from "lucide-react";
import { ConfirmDialog } from "../components/ui/ConfirmDialog.jsx";
import { EmptyState } from "../components/ui/EmptyState.jsx";
import { SkeletonList } from "../components/ui/Skeleton.jsx";
import { StatusBadge } from "../components/ui/StatusBadge.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { apiRequest } from "../lib/api.js";
import "./TasksPage.css";

const FILTER_TABS = ["all", "pending", "in_progress", "overdue", "completed"];

function toDatetimeLocal(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (v) => String(v).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function TasksPage({ refreshTrigger = 0 }) {
  const { pushToast } = useToast();
  const [tasks, setTasks] = useState([]);
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [updatingId, setUpdatingId] = useState(null);

  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState("medium");
  const [dueAt, setDueAt] = useState("");

  const [editingTask, setEditingTask] = useState(null);
  const [editTitle, setEditTitle] = useState("");
  const [editDesc, setEditDesc] = useState("");
  const [editPriority, setEditPriority] = useState("medium");
  const [editStatus, setEditStatus] = useState("pending");
  const [editDueAt, setEditDueAt] = useState("");
  const [savingEdit, setSavingEdit] = useState(false);

  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadTasks = useCallback(async () => {
    try {
      const qs =
        filter === "overdue"
          ? "?overdue_only=true"
          : filter !== "all"
            ? `?status=${filter}`
            : "";
      const list = await apiRequest(`/tasks${qs}`);
      setTasks(list);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load tasks", "error");
    } finally {
      setLoading(false);
    }
  }, [filter, pushToast]);

  useEffect(() => {
    loadTasks();
  }, [loadTasks, refreshTrigger]);

  const handleCreate = async (e) => {
    e.preventDefault();
    if (!title.trim()) return;
    try {
      await apiRequest("/tasks", {
        method: "POST",
        body: JSON.stringify({
          title: title.trim(),
          description: description.trim(),
          priority,
          due_at: dueAt ? new Date(dueAt).toISOString() : null,
        }),
      });
      setTitle("");
      setDescription("");
      setDueAt("");
      pushToast("Task created.", "success");
      await loadTasks();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to create task", "error");
    }
  };

  const handleStatusChange = async (task, nextStatus) => {
    setUpdatingId(task.id);
    try {
      const updated = await apiRequest(`/tasks/${task.id}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadTasks();
      pushToast(
        updated.status === "completed"
          ? `Marked "${updated.title}" as completed.`
          : `Updated "${updated.title}" to ${updated.status.replace("_", " ")}.`,
        "success"
      );
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not update task", "error");
    } finally {
      setUpdatingId(null);
    }
  };

  const toggleComplete = async (task) => {
    const nextStatus = task.status === "completed" ? "pending" : "completed";
    await handleStatusChange(task, nextStatus);
  };

  const openEditTask = (task) => {
    setEditingTask(task);
    setEditTitle(task.title);
    setEditDesc(task.description || "");
    setEditPriority(task.priority || "medium");
    setEditStatus(task.status === "cancelled" ? "pending" : task.status);
    setEditDueAt(toDatetimeLocal(task.due_at));
  };

  const handleSaveTaskEdit = async (e) => {
    e.preventDefault();
    if (!editingTask || !editTitle.trim()) return;
    setSavingEdit(true);
    try {
      await apiRequest(`/tasks/${editingTask.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: editTitle.trim(),
          description: editDesc.trim(),
          priority: editPriority,
          status: editStatus,
          due_at: editDueAt ? new Date(editDueAt).toISOString() : null,
        }),
      });
      setEditingTask(null);
      pushToast("Task updated.", "success");
      await loadTasks();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not update task", "error");
    } finally {
      setSavingEdit(false);
    }
  };

  const confirmDeleteTask = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      await apiRequest(`/tasks/${deleteTarget.id}`, { method: "DELETE" });
      pushToast("Task deleted.", "info");
      setDeleteTarget(null);
      await loadTasks();
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "error");
    } finally {
      setDeleting(false);
    }
  };

  return (
    <div className="page-scroll">
      <div className="page-container page-container--medium">
        <div className="page-header">
          <div>
            <h1 className="page-title">Tasks</h1>
            <p className="page-subtitle">
              Track action items, statuses, deadlines, and automated reminders.
            </p>
          </div>
          <button type="button" onClick={() => loadTasks()} className="btn btn-secondary btn-sm">
            <RefreshCw size={13} />
            <span>Refresh</span>
          </button>
        </div>

        <form onSubmit={handleCreate} className="card task-creator">
          <div className="task-creator__grid">
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="New task title..."
              className="input"
            />
            <select
              value={priority}
              onChange={(e) => setPriority(e.target.value)}
              className="select"
            >
              <option value="low">Low Priority</option>
              <option value="medium">Medium Priority</option>
              <option value="high">High Priority</option>
              <option value="urgent">Urgent</option>
            </select>
            <input
              type="datetime-local"
              value={dueAt}
              onChange={(e) => setDueAt(e.target.value)}
              className="input"
            />
          </div>
          <div className="task-creator__bottom">
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional notes or context..."
              className="input"
              style={{ flex: 1 }}
            />
            <button type="submit" className="btn btn-primary">
              <Plus size={14} />
              <span>Add Task</span>
            </button>
          </div>
        </form>

        <div className="task-tabs" role="tablist">
          {FILTER_TABS.map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setFilter(tab)}
              className={`task-tab ${filter === tab ? "task-tab--active" : ""}`}
            >
              {tab.replace("_", " ")}
            </button>
          ))}
        </div>

        {loading ? (
          <SkeletonList count={4} height={74} />
        ) : tasks.length === 0 ? (
          <EmptyState
            icon={CheckCircle2}
            title="No tasks in this view"
            description="Create a task above or ask Satyzen AI in AI Assistant to create or complete tasks for you."
          />
        ) : (
          <div className="task-list">
            {tasks.map((task) => (
              <div
                key={task.id}
                className={`card task-row ${task.is_overdue ? "task-row--overdue" : ""}`}
              >
                <div className="task-row__left">
                  <button
                    type="button"
                    disabled={updatingId === task.id}
                    onClick={() => toggleComplete(task)}
                    className="task-check-btn"
                    title={task.status === "completed" ? "Reopen task" : "Mark completed"}
                  >
                    {task.status === "completed" ? (
                      <CheckCircle2 size={18} style={{ color: "var(--success)" }} />
                    ) : (
                      <Circle size={18} />
                    )}
                  </button>

                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: "flex", flexWrap: "wrap", alignItems: "center", gap: "8px" }}>
                      <span
                        className={`task-row__title ${
                          task.status === "completed" ? "task-row__title--done" : ""
                        }`}
                      >
                        {task.title}
                      </span>
                      <StatusBadge status={task.status} />
                    </div>
                    {task.description && <p className="task-row__desc">{task.description}</p>}
                    <div className="task-row__meta">
                      <span className="tag" style={{ textTransform: "capitalize" }}>
                        {task.priority}
                      </span>
                      {task.due_at && (
                        <span style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
                          <Clock size={12} />
                          <span>Due {new Date(task.due_at).toLocaleString()}</span>
                        </span>
                      )}
                      {task.completed_at && (
                        <span style={{ color: "var(--success)" }}>
                          Completed {new Date(task.completed_at).toLocaleString()}
                        </span>
                      )}
                      {task.is_overdue && (
                        <span style={{ display: "inline-flex", alignItems: "center", gap: "4px", color: "var(--danger)", fontWeight: 600 }}>
                          <AlertTriangle size={12} />
                          <span>Overdue</span>
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <div className="task-row__controls">
                  <select
                    disabled={updatingId === task.id}
                    value={task.status === "cancelled" ? "pending" : task.status}
                    onChange={(e) => handleStatusChange(task, e.target.value)}
                    className="select"
                    style={{ width: "128px", height: "30px", fontSize: "0.75rem" }}
                  >
                    <option value="pending">Pending</option>
                    <option value="in_progress">In Progress</option>
                    <option value="completed">Completed</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => openEditTask(task)}
                    className="btn-icon"
                    title="Edit task"
                  >
                    <Edit3 size={14} />
                  </button>
                  <button
                    type="button"
                    onClick={() => setDeleteTarget(task)}
                    className="btn-icon btn-icon--danger"
                    title="Delete task"
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Edit Task Modal */}
      {editingTask && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={() => !savingEdit && setEditingTask(null)}
        >
          <form
            className="modal-card modal-card--wide"
            onClick={(e) => e.stopPropagation()}
            onSubmit={handleSaveTaskEdit}
          >
            <div className="modal-header">
              <div className="modal-title-wrap">
                <div className="modal-icon-badge modal-icon-badge--brand">
                  <Edit3 size={15} />
                </div>
                <h3 className="modal-title">Edit Task</h3>
              </div>
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingTask(null)}
                className="btn-icon"
              >
                <X size={16} />
              </button>
            </div>

            <div className="modal-body">
              <div className="field-group">
                <label className="field-label">Task Title</label>
                <input
                  required
                  value={editTitle}
                  onChange={(e) => setEditTitle(e.target.value)}
                  className="input"
                />
              </div>

              <div className="modal-grid-2">
                <div className="field-group">
                  <label className="field-label">Status</label>
                  <select
                    value={editStatus}
                    onChange={(e) => setEditStatus(e.target.value)}
                    className="select"
                  >
                    <option value="pending">Pending</option>
                    <option value="in_progress">In Progress</option>
                    <option value="completed">Completed</option>
                  </select>
                </div>
                <div className="field-group">
                  <label className="field-label">Priority</label>
                  <select
                    value={editPriority}
                    onChange={(e) => setEditPriority(e.target.value)}
                    className="select"
                  >
                    <option value="low">Low Priority</option>
                    <option value="medium">Medium Priority</option>
                    <option value="high">High Priority</option>
                    <option value="urgent">Urgent</option>
                  </select>
                </div>
              </div>

              <div className="field-group">
                <label className="field-label">Due Date & Time</label>
                <input
                  type="datetime-local"
                  value={editDueAt}
                  onChange={(e) => setEditDueAt(e.target.value)}
                  className="input"
                />
              </div>

              <div className="field-group">
                <label className="field-label">Description</label>
                <textarea
                  rows={3}
                  value={editDesc}
                  onChange={(e) => setEditDesc(e.target.value)}
                  className="textarea"
                />
              </div>
            </div>

            <div className="modal-footer">
              <button
                type="button"
                disabled={savingEdit}
                onClick={() => setEditingTask(null)}
                className="btn btn-secondary"
              >
                Cancel
              </button>
              <button type="submit" disabled={savingEdit} className="btn btn-primary">
                {savingEdit ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Task Confirmation */}
      <ConfirmDialog
        open={Boolean(deleteTarget)}
        title="Delete task?"
        description={`Are you sure you want to delete "${deleteTarget?.title || ""}"? This cannot be undone.`}
        confirmLabel="Delete Task"
        busy={deleting}
        onConfirm={confirmDeleteTask}
        onCancel={() => !deleting && setDeleteTarget(null)}
      />
    </div>
  );
}
