import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeHighlight from "rehype-highlight";
import {
  Bot,
  Calendar,
  Edit3,
  History,
  Mail,
  MessageSquarePlus,
  Paperclip,
  Search,
  Send,
  Sparkles,
  Square,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { CalendarEventPopup } from "../components/chat/CalendarEventPopup.jsx";
import { EmailFirewallAlert } from "../components/chat/EmailFirewallAlert.jsx";
import { GmailComposePopup } from "../components/chat/GmailComposePopup.jsx";
import { MessageBubble } from "../components/chat/MessageBubble.jsx";
import { WorkflowDraftCard } from "../components/chat/WorkflowDraftCard.jsx";
import { ConfirmDialog } from "../components/ui/ConfirmDialog.jsx";
import { ModelSelector } from "../components/ui/ModelSelector.jsx";
import { SatyzenLogoMark } from "../components/ui/SatyzenLogoMark.jsx";
import { SkeletonList } from "../components/ui/Skeleton.jsx";
import { useToast } from "../components/ui/ToastContext.jsx";
import { useAuth } from "../context/AuthContext.jsx";
import { apiRequest, streamSSE } from "../lib/api.js";
import { fetchModelsCatalog, pickInitialModel } from "../lib/models.js";
import "./ChatPage.css";

const STARTER_CARDS = [
  {
    tag: "Calendar Composer",
    prompt: "Schedule my exam on December 21 at 6 PM.",
  },
  {
    tag: "Gmail Compose",
    prompt: "Send an invitation email to devivijayapaila@gmail.com.",
  },
  {
    tag: "Workflow Automation",
    prompt:
      "Every morning at 8 AM, check my important emails, prepare a summary of my calendar and notify me.",
  },
];

function groupConversations(convs) {
  const now = new Date();
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const weekStart = todayStart - 6 * 86_400_000;

  const groups = { Today: [], "Previous 7 Days": [], Earlier: [] };
  for (const c of convs) {
    const ts = new Date(c.updated_at || c.created_at).getTime();
    if (ts >= todayStart) groups.Today.push(c);
    else if (ts >= weekStart) groups["Previous 7 Days"].push(c);
    else groups.Earlier.push(c);
  }
  return groups;
}

export function ChatPage({
  onWorkflowChanged,
  onTasksChanged,
  pendingPrompt,
  onPendingPromptConsumed,
  newChatSignal,
}) {
  const { user } = useAuth();
  const { pushToast } = useToast();

  const [conversations, setConversations] = useState([]);
  const [convsLoading, setConvsLoading] = useState(true);
  const [convSearch, setConvSearch] = useState("");
  const [mobileRailOpen, setMobileRailOpen] = useState(false);

  const [activeConvId, setActiveConvId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [messagesLoading, setMessagesLoading] = useState(false);

  const [models, setModels] = useState([]);
  const [modelsLoading, setModelsLoading] = useState(true);
  const [modelsError, setModelsError] = useState(null);
  const [selectedModel, setSelectedModel] = useState("");

  const [input, setInput] = useState("");
  const [attachment, setAttachment] = useState(null);
  const [streaming, setStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [streamingTools, setStreamingTools] = useState([]);
  const [streamingDraft, setStreamingDraft] = useState(null);
  const [streamingFirewall, setStreamingFirewall] = useState(null);

  const [composeOpen, setComposeOpen] = useState(false);
  const [composeDraft, setComposeDraft] = useState(null);
  const [composeBaseline, setComposeBaseline] = useState(null);
  const [pendingEmailDraft, setPendingEmailDraft] = useState(null);

  const [calendarOpen, setCalendarOpen] = useState(false);
  const [calendarDraft, setCalendarDraft] = useState(null);
  const [calendarBaseline, setCalendarBaseline] = useState(null);
  const [pendingCalendarDraft, setPendingCalendarDraft] = useState(null);

  const [editingTitleId, setEditingTitleId] = useState(null);
  const [titleInput, setTitleInput] = useState("");
  const [deleteTargetConv, setDeleteTargetConv] = useState(null);
  const [deletingConv, setDeletingConv] = useState(false);

  const abortRef = useRef(null);
  const bottomRef = useRef(null);
  const fileInputRef = useRef(null);
  const sendingLockRef = useRef(false);
  const lastDispatchedPendingRef = useRef(null);

  const loadConversations = useCallback(async () => {
    try {
      const list = await apiRequest("/chat/conversations");
      setConversations(list);
      return list;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Failed to load conversations", "error");
      return [];
    } finally {
      setConvsLoading(false);
    }
  }, [pushToast]);

  const loadConversationMessages = useCallback(
    async (convId) => {
      setMessagesLoading(true);
      try {
        const detail = await apiRequest(`/chat/conversations/${convId}`);
        setMessages(detail.messages || []);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to load messages", "error");
      } finally {
        setMessagesLoading(false);
      }
    },
    [pushToast]
  );

  const loadAvailableModels = useCallback(
    async (refresh = false) => {
      setModelsLoading(true);
      setModelsError(null);
      try {
        const catalog = await fetchModelsCatalog(refresh);
        setModels(catalog.models);
        if (catalog.error) {
          setModelsError(catalog.error);
        }
        setSelectedModel((prev) => pickInitialModel(prev || user?.preferred_model, catalog));
      } catch (err) {
        setModels([]);
        setSelectedModel("");
        setModelsError(err instanceof Error ? err.message : "Failed to load models from Groq");
      } finally {
        setModelsLoading(false);
      }
    },
    [user?.preferred_model]
  );

  useEffect(() => {
    loadAvailableModels(false);
    loadConversations().then((list) => {
      if (list.length > 0 && !activeConvId && !pendingPrompt) {
        setActiveConvId(list[0].id);
        loadConversationMessages(list[0].id);
      }
    });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText, streamingDraft]);

  const handleNewConversation = useCallback(async () => {
    try {
      const conv = await apiRequest("/chat/conversations", {
        method: "POST",
        body: JSON.stringify({ title: "New Conversation", model_name: selectedModel || undefined }),
      });
      setConversations((prev) => [conv, ...prev]);
      setActiveConvId(conv.id);
      setMessages([]);
      setMobileRailOpen(false);
      return conv;
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Could not create conversation", "error");
      return null;
    }
  }, [pushToast, selectedModel]);

  useEffect(() => {
    if (newChatSignal > 0) {
      handleNewConversation();
    }
  }, [newChatSignal, handleNewConversation]);

  const handleSelectConversation = async (id) => {
    setActiveConvId(id);
    setMobileRailOpen(false);
    const conv = conversations.find((c) => c.id === id);
    if (conv?.model_name && models.some((m) => m.id === conv.model_name)) {
      setSelectedModel(conv.model_name);
    }
    await loadConversationMessages(id);
  };

  const confirmDeleteConversation = async () => {
    if (!deleteTargetConv) return;
    setDeletingConv(true);
    try {
      await apiRequest(`/chat/conversations/${deleteTargetConv.id}`, { method: "DELETE" });
      const remaining = conversations.filter((c) => c.id !== deleteTargetConv.id);
      setConversations(remaining);
      if (activeConvId === deleteTargetConv.id) {
        if (remaining.length > 0) {
          setActiveConvId(remaining[0].id);
          loadConversationMessages(remaining[0].id);
        } else {
          setActiveConvId(null);
          setMessages([]);
        }
      }
      pushToast("Conversation deleted.", "info");
      setDeleteTargetConv(null);
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Delete failed", "error");
    } finally {
      setDeletingConv(false);
    }
  };

  const handleRenameSubmit = async (id) => {
    if (!titleInput.trim()) {
      setEditingTitleId(null);
      return;
    }
    try {
      const updated = await apiRequest(`/chat/conversations/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ title: titleInput.trim() }),
      });
      setConversations((prev) => prev.map((c) => (c.id === id ? { ...c, title: updated.title } : c)));
    } catch (err) {
      pushToast(err instanceof Error ? err.message : "Rename failed", "error");
    } finally {
      setEditingTitleId(null);
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    setStreaming(false);
  };

  const isComposeDirty = Boolean(
    composeOpen &&
      composeDraft &&
      composeBaseline &&
      (composeDraft.to !== composeBaseline.to ||
        composeDraft.cc !== composeBaseline.cc ||
        composeDraft.bcc !== composeBaseline.bcc ||
        composeDraft.subject !== composeBaseline.subject ||
        composeDraft.body !== composeBaseline.body)
  );

  const openEmailDraftFromAI = useCallback(
    (incoming) => {
      if (isComposeDirty) {
        setPendingEmailDraft(incoming);
        setComposeOpen(true);
      } else {
        setComposeDraft(incoming);
        setComposeBaseline(incoming);
        setPendingEmailDraft(null);
        setComposeOpen(true);
      }
    },
    [isComposeDirty]
  );

  const isCalendarDirty = Boolean(
    calendarOpen &&
      calendarDraft &&
      calendarBaseline &&
      (calendarDraft.title !== calendarBaseline.title ||
        calendarDraft.start_date !== calendarBaseline.start_date ||
        (calendarDraft.start_time || "") !== (calendarBaseline.start_time || "") ||
        calendarDraft.end_date !== calendarBaseline.end_date ||
        (calendarDraft.end_time || "") !== (calendarBaseline.end_time || "") ||
        calendarDraft.all_day !== calendarBaseline.all_day ||
        calendarDraft.timezone !== calendarBaseline.timezone ||
        calendarDraft.location !== calendarBaseline.location ||
        calendarDraft.description !== calendarBaseline.description ||
        calendarDraft.calendar_id !== calendarBaseline.calendar_id ||
        (calendarDraft.recurrence_rule || "") !== (calendarBaseline.recurrence_rule || "") ||
        JSON.stringify(calendarDraft.attendees) !== JSON.stringify(calendarBaseline.attendees) ||
        JSON.stringify(calendarDraft.reminders) !== JSON.stringify(calendarBaseline.reminders))
  );

  const openCalendarDraftFromAI = useCallback(
    (incoming) => {
      if (isCalendarDirty) {
        setPendingCalendarDraft(incoming);
        setCalendarOpen(true);
      } else {
        setCalendarDraft(incoming);
        setCalendarBaseline(incoming);
        setPendingCalendarDraft(null);
        setCalendarOpen(true);
      }
    },
    [isCalendarDirty]
  );

  const runStream = useCallback(
    async (convId, endpoint, body) => {
      const controller = new AbortController();
      abortRef.current = controller;
      setStreaming(true);
      setStreamingText("");
      setStreamingTools([]);
      setStreamingDraft(null);
      setStreamingFirewall(null);

      try {
        await streamSSE(
          endpoint,
          body,
          {
            onToken: (txt) => setStreamingText((prev) => prev + txt),
            onToolStart: (d) =>
              setStreamingTools((prev) => [...prev, { tool: d.tool, status: "running" }]),
            onToolResult: (d) => {
              setStreamingTools((prev) =>
                prev.map((item) =>
                  item.tool === d.tool && item.status === "running"
                    ? { ...item, status: d.status }
                    : item
                )
              );
              if (
                d.status === "completed" &&
                (d.tool === "task_create" || d.tool === "task_update")
              ) {
                onTasksChanged?.();
              }
            },
            onFirewallScan: (fw) =>
              setStreamingFirewall((prev) =>
                prev && prev.flagged_count > 0 ? prev : fw
              ),
            onFirewallAlert: (fw) => {
              setStreamingFirewall(fw);
              onWorkflowChanged?.();
            },
            onWorkflowDraft: (draft) => setStreamingDraft(draft),
            onEmailDraft: (draft) => openEmailDraftFromAI(draft),
            onCalendarDraft: (draft) => openCalendarDraftFromAI(draft),
            onCalendarDraftCancelled: () => {
              setCalendarOpen(false);
              setCalendarDraft(null);
              setCalendarBaseline(null);
              setPendingCalendarDraft(null);
            },
            onError: (msg) => pushToast(msg, "error"),
            onDone: async () => {
              await loadConversationMessages(convId);
              await loadConversations();
            },
          },
          controller.signal
        );
      } catch (err) {
        if (err?.name !== "AbortError") {
          pushToast(err instanceof Error ? err.message : "Streaming interrupted", "error");
        } else {
          await loadConversationMessages(convId);
        }
      } finally {
        setStreaming(false);
        setStreamingText("");
        setStreamingTools([]);
        setStreamingDraft(null);
        setStreamingFirewall(null);
        abortRef.current = null;
      }
    },
    [
      loadConversationMessages,
      loadConversations,
      onTasksChanged,
      onWorkflowChanged,
      openCalendarDraftFromAI,
      openEmailDraftFromAI,
      pushToast,
    ]
  );

  const handleSend = useCallback(
    async (promptOverride) => {
      const text = (promptOverride ?? input).trim();
      if (!text || streaming || sendingLockRef.current) return;
      sendingLockRef.current = true;

      let convId = activeConvId;
      try {
        if (!convId || promptOverride) {
          // When launching from Home chip or fresh state with no active conversation, ensure valid target
          if (!convId) {
            const conv = await apiRequest("/chat/conversations", {
              method: "POST",
              body: JSON.stringify({ title: "New Conversation", model_name: selectedModel || undefined }),
            });
            setConversations((prev) => [conv, ...prev]);
            convId = conv.id;
            setActiveConvId(convId);
          }
        }

        const optimisticUser = {
          id: `temp-${Date.now()}`,
          conversation_id: convId,
          role: "user",
          content: attachment ? `${text}\n\n[Attached: ${attachment.name}]` : text,
          created_at: new Date().toISOString(),
        };
        setMessages((prev) => [...prev, optimisticUser]);
        if (!promptOverride) setInput("");

        const bodyPayload = {
          message: text,
          model: selectedModel || undefined,
          enable_tools: true,
          attachment_text: attachment?.text || null,
          attachment_name: attachment?.name || null,
          active_email_draft: composeOpen && composeDraft ? composeDraft : null,
          active_calendar_draft: calendarOpen && calendarDraft ? calendarDraft : null,
        };
        setAttachment(null);
        await runStream(convId, `/chat/conversations/${convId}/stream`, bodyPayload);
      } catch (err) {
        pushToast(err instanceof Error ? err.message : "Failed to send message", "error");
      } finally {
        sendingLockRef.current = false;
      }
    },
    [
      activeConvId,
      attachment,
      calendarDraft,
      calendarOpen,
      composeDraft,
      composeOpen,
      input,
      pushToast,
      runStream,
      selectedModel,
      streaming,
    ]
  );

  useEffect(() => {
    if (!pendingPrompt) {
      lastDispatchedPendingRef.current = null;
      return;
    }
    if (streaming || sendingLockRef.current || lastDispatchedPendingRef.current === pendingPrompt) {
      return;
    }
    lastDispatchedPendingRef.current = pendingPrompt;
    const toSend = pendingPrompt;
    onPendingPromptConsumed?.();
    handleSend(toSend);
  }, [pendingPrompt, streaming, onPendingPromptConsumed, handleSend]);

  const handleRegenerate = async () => {
    if (!activeConvId || streaming) return;
    setMessages((prev) =>
      prev.length && prev[prev.length - 1].role === "assistant" ? prev.slice(0, -1) : prev
    );
    await runStream(
      activeConvId,
      `/chat/conversations/${activeConvId}/regenerate?model=${encodeURIComponent(selectedModel)}`,
      null
    );
  };

  const handleFileChange = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setAttachment({ name: file.name, text: text.slice(0, 18000) });
    e.target.value = "";
  };

  const filteredConversations = useMemo(() => {
    const q = convSearch.trim().toLowerCase();
    if (!q) return conversations;
    return conversations.filter((c) => c.title.toLowerCase().includes(q));
  }, [conversations, convSearch]);

  const groupedConvs = useMemo(() => groupConversations(filteredConversations), [filteredConversations]);

  const lastAssistantIdx = (() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === "assistant") return i;
    }
    return -1;
  })();

  const renderRailContent = (showClose = false) => (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      <div className="chat-rail__top">
        <div style={{ display: "flex", gap: "6px", alignItems: "center" }}>
          <button
            type="button"
            onClick={handleNewConversation}
            className="btn btn-primary"
            style={{ flex: 1 }}
          >
            <MessageSquarePlus size={14} />
            <span>New Chat</span>
          </button>
          {showClose && (
            <button
              type="button"
              onClick={() => setMobileRailOpen(false)}
              className="btn-icon"
              aria-label="Close history"
            >
              <X size={16} />
            </button>
          )}
        </div>

        <div className="chat-rail__search">
          <Search size={13} className="chat-rail__search-icon" />
          <input
            type="text"
            value={convSearch}
            onChange={(e) => setConvSearch(e.target.value)}
            placeholder="Search conversations..."
            className="chat-rail__search-input"
          />
        </div>
      </div>

      <div className="chat-rail__list">
        {convsLoading ? (
          <SkeletonList count={4} height={34} />
        ) : filteredConversations.length === 0 ? (
          <div style={{ padding: "24px 10px", textAlign: "center", fontSize: "0.75rem", color: "var(--text-muted)" }}>
            {convSearch ? "No matching chats." : "Start a new conversation above."}
          </div>
        ) : (
          Object.entries(groupedConvs).map(([groupLabel, items]) => {
            if (items.length === 0) return null;
            return (
              <React.Fragment key={groupLabel}>
                <div className="chat-rail__group">{groupLabel}</div>
                {items.map((conv) => (
                  <div
                    key={conv.id}
                    onClick={() => handleSelectConversation(conv.id)}
                    className={`chat-conv-item ${
                      activeConvId === conv.id ? "chat-conv-item--active" : ""
                    }`}
                  >
                    {editingTitleId === conv.id ? (
                      <input
                        autoFocus
                        value={titleInput}
                        onChange={(e) => setTitleInput(e.target.value)}
                        onBlur={() => handleRenameSubmit(conv.id)}
                        onKeyDown={(e) => e.key === "Enter" && handleRenameSubmit(conv.id)}
                        onClick={(e) => e.stopPropagation()}
                        className="chat-conv-rename-input"
                      />
                    ) : (
                      <>
                        <span className="chat-conv-item__title">{conv.title}</span>
                        <div className="chat-conv-item__actions">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setEditingTitleId(conv.id);
                              setTitleInput(conv.title);
                            }}
                            className="btn-icon"
                            style={{ width: "22px", height: "22px" }}
                            title="Rename conversation"
                          >
                            <Edit3 size={12} />
                          </button>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setDeleteTargetConv(conv);
                            }}
                            className="btn-icon btn-icon--danger"
                            style={{ width: "22px", height: "22px" }}
                            title="Delete conversation"
                          >
                            <Trash2 size={12} />
                          </button>
                        </div>
                      </>
                    )}
                  </div>
                ))}
              </React.Fragment>
            );
          })
        )}
      </div>
    </div>
  );

  return (
    <div className="chat-layout">
      <aside className="chat-rail">{renderRailContent(false)}</aside>

      {mobileRailOpen && (
        <div className="chat-mobile-rail-backdrop">
          <div className="chat-mobile-rail-panel">{renderRailContent(true)}</div>
          <div className="chat-mobile-rail-scrim" onClick={() => setMobileRailOpen(false)} />
        </div>
      )}

      <div className="chat-main">
        <div className="chat-header">
          <div className="chat-header__left">
            <div className="chat-header__mobile-actions">
              <button
                type="button"
                onClick={() => setMobileRailOpen(true)}
                className="btn btn-secondary btn-sm"
                title="Conversation history"
              >
                <History size={13} />
                <span>Chats</span>
              </button>
              <button
                type="button"
                onClick={handleNewConversation}
                className="btn btn-secondary btn-sm"
                title="New chat"
              >
                <MessageSquarePlus size={13} />
              </button>
            </div>
            <h2 className="chat-header__title">
              {conversations.find((c) => c.id === activeConvId)?.title || "Satyzen Assistant"}
            </h2>
          </div>

          <ModelSelector
            models={models}
            selectedModel={selectedModel}
            onSelect={(id) => setSelectedModel(id)}
            onRefresh={() => loadAvailableModels(true)}
            loading={modelsLoading}
            error={modelsError}
          />
        </div>

        {modelsError && (
          <div className="alert alert--error" style={{ borderRadius: 0, borderLeft: 0, borderRight: 0 }}>
            <span>{modelsError}</span>
          </div>
        )}

        <div className="chat-feed">
          <div className="chat-feed__inner">
            {messagesLoading ? (
              <SkeletonList count={3} height={82} />
            ) : messages.length === 0 && !streaming ? (
              <div className="chat-welcome">
                <div className="chat-welcome__icon">
                  <SatyzenLogoMark size={34} />
                </div>
                <h1 className="chat-welcome__title">How can Satyzen AI execute your work?</h1>
                <p className="chat-welcome__sub">
                  Draft emails in Gmail, create timed events in Google Calendar, manage tasks, or
                  automate recurring schedules through MCP tools.
                </p>

                <div className="chat-starter-grid">
                  {STARTER_CARDS.map((card) => (
                    <button
                      key={card.prompt}
                      type="button"
                      onClick={() => handleSend(card.prompt)}
                      className="chat-starter-card"
                    >
                      <span className="chat-starter-card__tag">{card.tag}</span>
                      <span className="chat-starter-card__text">"{card.prompt}"</span>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              messages.map((msg, idx) => (
                <MessageBubble
                  key={msg.id}
                  message={msg}
                  isLastAssistant={idx === lastAssistantIdx}
                  onRegenerate={handleRegenerate}
                  onWorkflowSaved={() => onWorkflowChanged?.()}
                  onOpenEmailCompose={(d) => openEmailDraftFromAI(d)}
                  onOpenCalendarComposer={(d) => openCalendarDraftFromAI(d)}
                />
              ))
            )}

            {streaming && (
              <div className="chat-stream-row">
                <div className="msg-avatar msg-avatar--bot">
                  <Bot size={15} className="pulse-soft" />
                </div>
                <div className="msg-bubble msg-bubble--assistant">
                  {streamingTools.length > 0 && (
                    <div className="msg-tools">
                      {streamingTools.map((tc, i) => (
                        <span key={`${tc.tool}-${i}`} className="msg-tool-badge">
                          <Wrench size={11} className={tc.status === "running" ? "spin" : ""} style={{ color: "var(--brand)" }} />
                          <span>{tc.tool}</span>
                          <span className={`msg-tool-status--${tc.status}`}>({tc.status})</span>
                        </span>
                      ))}
                    </div>
                  )}
                  <EmailFirewallAlert firewall={streamingFirewall} />
                  <div className="satyzen-prose">
                    {streamingText ? (
                      <ReactMarkdown remarkPlugins={[remarkGfm]} rehypePlugins={[rehypeHighlight]}>
                        {streamingText}
                      </ReactMarkdown>
                    ) : (
                      <span style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>
                        Thinking & checking workspace tools...
                      </span>
                    )}
                  </div>
                  {streamingDraft && (
                    <WorkflowDraftCard draft={streamingDraft} onSaved={() => onWorkflowChanged?.()} />
                  )}
                </div>
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        <div className="chat-composer-dock">
          <div className="chat-composer-inner">
            {(attachment || (composeOpen && composeDraft) || (calendarOpen && calendarDraft)) && (
              <div className="chat-composer-context">
                {attachment && (
                  <span className="chat-context-pill">
                    <Paperclip size={12} />
                    <span>{attachment.name}</span>
                    <button
                      type="button"
                      onClick={() => setAttachment(null)}
                      className="btn-icon btn-icon--danger"
                      style={{ width: "16px", height: "16px" }}
                    >
                      <X size={11} />
                    </button>
                  </span>
                )}
                {composeOpen && composeDraft && (
                  <button
                    type="button"
                    onClick={() => setComposeOpen(true)}
                    className="chat-context-pill chat-context-pill--mail"
                  >
                    <Mail size={12} />
                    <span>Active Email Draft: {composeDraft.subject || "Untitled"}</span>
                  </button>
                )}
                {calendarOpen && calendarDraft && (
                  <button
                    type="button"
                    onClick={() => setCalendarOpen(true)}
                    className="chat-context-pill chat-context-pill--cal"
                  >
                    <Calendar size={12} />
                    <span>Active Calendar Event: {calendarDraft.title || "Untitled"}</span>
                  </button>
                )}
              </div>
            )}

            <div className="chat-composer-box">
              <input
                ref={fileInputRef}
                type="file"
                accept=".txt,.md,.csv,.json,.log"
                style={{ display: "none" }}
                onChange={handleFileChange}
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="btn-icon"
                title="Attach text, markdown, CSV or JSON file"
              >
                <Paperclip size={16} />
              </button>

              <textarea
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    handleSend();
                  }
                }}
                placeholder="Ask Satyzen AI, schedule an event, draft an email, or automate a workflow..."
                className="chat-composer-textarea"
              />

              {streaming ? (
                <button type="button" onClick={handleStop} className="btn btn-danger">
                  <Square size={13} fill="currentColor" />
                  <span>Stop</span>
                </button>
              ) : (
                <button
                  type="button"
                  disabled={!input.trim()}
                  onClick={() => handleSend()}
                  className="btn btn-primary"
                  title="Send message"
                >
                  <Send size={14} />
                </button>
              )}
            </div>

            <div className="chat-composer-hint">
              <span>Enter to send · Shift+Enter for new line</span>
              <span>Sensitive actions always ask before execution</span>
            </div>
          </div>
        </div>
      </div>

      <GmailComposePopup
        open={composeOpen}
        draft={composeDraft}
        aiBaseline={composeBaseline}
        pendingIncomingDraft={pendingEmailDraft}
        selectedModel={selectedModel}
        onUpdateDraft={(next) => setComposeDraft(next)}
        onApplyAiDraft={(next) => {
          setComposeDraft(next);
          setComposeBaseline(next);
          setPendingEmailDraft(null);
        }}
        onDiscardPendingIncoming={() => setPendingEmailDraft(null)}
        onClose={() => {
          setComposeOpen(false);
          setPendingEmailDraft(null);
        }}
        onSent={() => onWorkflowChanged?.()}
      />

      <CalendarEventPopup
        open={calendarOpen}
        draft={calendarDraft}
        aiBaseline={calendarBaseline}
        pendingIncomingDraft={pendingCalendarDraft}
        selectedModel={selectedModel}
        onUpdateDraft={(next) => setCalendarDraft(next)}
        onApplyAiDraft={(next) => {
          setCalendarDraft(next);
          setCalendarBaseline(next);
          setPendingCalendarDraft(null);
        }}
        onDiscardPendingIncoming={() => setPendingCalendarDraft(null)}
        onClose={() => {
          setCalendarOpen(false);
          setPendingCalendarDraft(null);
        }}
        onCreated={() => onWorkflowChanged?.()}
      />

      <ConfirmDialog
        open={Boolean(deleteTargetConv)}
        title="Delete conversation?"
        description={`This will permanently delete "${deleteTargetConv?.title || ""}" and all of its messages from your history.`}
        confirmLabel="Delete Conversation"
        busy={deletingConv}
        onConfirm={confirmDeleteConversation}
        onCancel={() => !deletingConv && setDeleteTargetConv(null)}
      />
    </div>
  );
}
