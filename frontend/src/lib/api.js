const API_BASE = import.meta.env.VITE_API_BASE_URL || "/api/v1";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function getStoredToken() {
  return (
    localStorage.getItem("satyzen_access_token") ||
    sessionStorage.getItem("satyzen_access_token")
  );
}

export function setStoredToken(token, remember = true) {
  localStorage.removeItem("satyzen_access_token");
  sessionStorage.removeItem("satyzen_access_token");
  if (token) {
    if (remember) {
      localStorage.setItem("satyzen_access_token", token);
    } else {
      sessionStorage.setItem("satyzen_access_token", token);
    }
  }
}

export async function apiRequest(path, options = {}) {
  const token = getStoredToken();
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (resp.status === 204) {
    return undefined;
  }

  const isJson = resp.headers.get("content-type")?.includes("application/json");
  const data = isJson ? await resp.json().catch(() => null) : await resp.text();

  if (!resp.ok) {
    const detail =
      typeof data === "object" && data && "detail" in data
        ? String(data.detail)
        : typeof data === "string" && data
          ? data
          : `Request failed (${resp.status})`;
    throw new ApiError(resp.status, detail);
  }

  return data;
}

export async function streamSSE(path, body, handlers, signal) {
  const token = getStoredToken();
  const headers = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const resp = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    headers,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });

  if (!resp.ok || !resp.body) {
    let errText = `Stream error (${resp.status})`;
    try {
      const json = await resp.json();
      if (json.detail) errText = String(json.detail);
    } catch {
      // ignore parse failure
    }
    throw new ApiError(resp.status, errText);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() || "";

    for (const chunk of chunks) {
      let eventType = "message";
      const dataLines = [];
      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) {
          eventType = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trim());
        }
      }
      if (!dataLines.length) continue;
      const rawJson = dataLines.join("\n");
      try {
        const parsed = JSON.parse(rawJson);
        if (eventType === "meta") handlers.onMeta?.(parsed);
        else if (eventType === "token") handlers.onToken?.(parsed.text || "");
        else if (eventType === "tool_start") handlers.onToolStart?.(parsed);
        else if (eventType === "tool_result") handlers.onToolResult?.(parsed);
        else if (eventType === "firewall_scan") handlers.onFirewallScan?.(parsed);
        else if (eventType === "firewall_alert") handlers.onFirewallAlert?.(parsed);
        else if (eventType === "workflow_draft") handlers.onWorkflowDraft?.(parsed.draft);
        else if (eventType === "email_draft") handlers.onEmailDraft?.(parsed.draft);
        else if (eventType === "calendar_draft") handlers.onCalendarDraft?.(parsed.draft);
        else if (eventType === "calendar_draft_cancelled") handlers.onCalendarDraftCancelled?.();
        else if (eventType === "done") handlers.onDone?.(parsed);
        else if (eventType === "error") handlers.onError?.(parsed.message || "Unknown stream error");
      } catch {
        // ignore malformed partial frame
      }
    }
  }
}
