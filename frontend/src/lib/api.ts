/**
 * Browser-safe API client for the AutoSafety Intelligence FastAPI backend.
 *
 * All public endpoints use ``NEXT_PUBLIC_API_BASE_URL``. Admin metrics are
 * NEVER called directly from the browser; instead ``fetchAdminMetrics`` calls
 * the Next.js server-side proxy at ``/api/admin/metrics``.
 */

import type {
  ChatRequest,
  ChatResponse,
  CitationClickRequest,
  CitationClickResponse,
  DeleteSessionResponse,
  FeedbackRequest,
  FeedbackResponse,
  HealthResponse,
  MetricsSummaryResponse,
  SessionResponse,
  StreamErrorEvent,
  StreamStatusEvent,
  VehicleCatalogResponse,
  VehicleCompareRequest,
  VehicleCompareResponse,
} from "@/types/rag";

export function getPublicApiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
  return raw.replace(/\/+$/, "");
}

export interface StreamChatCallbacks {
  onStatus?: (event: StreamStatusEvent) => void;
  onFinal: (response: ChatResponse) => void;
  onError?: (message: string) => void;
}

/**
 * Parse SSE frames incrementally from a Fetch ``ReadableStream``.
 * Handles chunks split across frame boundaries and supports ``\r\n`` or ``\n``.
 */
export async function streamChatTurn(
  payload: ChatRequest,
  callbacks: StreamChatCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const response = await fetch(`${getPublicApiBaseUrl()}/api/v1/chat/stream`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "text/event-stream",
    },
    body: JSON.stringify(payload),
    signal,
  });

  if (!response.ok) {
    let detail = `Request failed with HTTP ${response.status}`;
    try {
      const errBody = (await response.json()) as { detail?: string };
      if (errBody.detail) {
        detail = errBody.detail;
      }
    } catch {
      // Fall back to status text when response body is not JSON
    }
    throw new Error(detail);
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";
  let receivedFinal = false;

  const processFrame = (rawFrame: string): void => {
    const trimmed = rawFrame.trim();
    if (!trimmed) return;

    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice("event:".length).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice("data:".length).trimStart());
      }
    }

    if (dataLines.length === 0) return;
    const dataText = dataLines.join("\n");

    if (eventName === "status") {
      const parsed = JSON.parse(dataText) as StreamStatusEvent;
      callbacks.onStatus?.(parsed);
    } else if (eventName === "final") {
      receivedFinal = true;
      const parsed = JSON.parse(dataText) as ChatResponse;
      callbacks.onFinal(parsed);
    } else if (eventName === "error") {
      const parsed = JSON.parse(dataText) as StreamErrorEvent;
      const msg = parsed.detail || "An error occurred during streaming.";
      callbacks.onError?.(msg);
      throw new Error(msg);
    }
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) {
        buffer += decoder.decode();
        break;
      }
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? "";

      for (const frame of frames) {
        processFrame(frame);
      }
    }

    if (buffer.trim()) {
      processFrame(buffer);
    }
  } finally {
    reader.releaseLock();
  }

  if (!receivedFinal) {
    throw new Error("Stream ended before a validated final response arrived.");
  }
}

/**
 * Synchronous fallback chat endpoint (``POST /api/v1/chat``).
 */
export async function sendChatTurn(payload: ChatRequest): Promise<ChatResponse> {
  const response = await fetch(`${getPublicApiBaseUrl()}/api/v1/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let detail = `Chat request failed with HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  return (await response.json()) as ChatResponse;
}

/**
 * Fetch checkpointed session state (``GET /api/v1/sessions/{session_id}``).
 * Returns ``null`` if the session does not exist (404).
 */
export async function fetchSession(
  sessionId: string,
): Promise<SessionResponse | null> {
  const response = await fetch(
    `${getPublicApiBaseUrl()}/api/v1/sessions/${encodeURIComponent(sessionId)}`,
    { method: "GET" },
  );
  if (response.status === 404) {
    return null;
  }
  if (!response.ok) {
    throw new Error(`Failed to fetch session (${response.status})`);
  }
  return (await response.json()) as SessionResponse;
}

/**
 * Clear checkpointed session state (``DELETE /api/v1/sessions/{session_id}``).
 */
export async function deleteSession(
  sessionId: string,
): Promise<DeleteSessionResponse> {
  const response = await fetch(
    `${getPublicApiBaseUrl()}/api/v1/sessions/${encodeURIComponent(sessionId)}`,
    { method: "DELETE" },
  );
  if (!response.ok) {
    throw new Error(`Failed to delete session (${response.status})`);
  }
  return (await response.json()) as DeleteSessionResponse;
}

/**
 * Submit thumbs up / thumbs down helpfulness feedback (``POST /api/v1/feedback``).
 */
export async function submitFeedback(
  payload: FeedbackRequest,
): Promise<FeedbackResponse> {
  const response = await fetch(`${getPublicApiBaseUrl()}/api/v1/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(`Failed to submit feedback (${response.status})`);
  }
  return (await response.json()) as FeedbackResponse;
}

/**
 * Record an official citation link click (``POST /api/v1/metrics/citation-click``).
 */
export async function recordCitationClick(
  payload: CitationClickRequest,
): Promise<CitationClickResponse> {
  const response = await fetch(
    `${getPublicApiBaseUrl()}/api/v1/metrics/citation-click`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
  );
  if (!response.ok) {
    throw new Error(`Failed to record citation click (${response.status})`);
  }
  return (await response.json()) as CitationClickResponse;
}

/**
 * Check backend health (``GET /health``).
 */
export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch(`${getPublicApiBaseUrl()}/health`, {
    method: "GET",
  });
  if (!response.ok) {
    throw new Error(`Health check failed (${response.status})`);
  }
  return (await response.json()) as HealthResponse;
}

/**
 * Fetch aggregated usage metrics via the Next.js server-side proxy
 * (``GET /api/admin/metrics?days=...``), keeping ``ADMIN_METRICS_TOKEN`` off
 * the browser.
 */
export async function fetchAdminMetrics(
  days = 7,
): Promise<MetricsSummaryResponse> {
  const response = await fetch(`/api/admin/metrics?days=${days}`, {
    method: "GET",
    cache: "no-store",
  });
  if (!response.ok) {
    let detail = `Failed to load admin metrics (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  return (await response.json()) as MetricsSummaryResponse;
}

/**
 * Fetch selectable vehicles from the Neo4j Knowledge Graph catalog
 * (``GET /api/v1/vehicles``).
 */
export async function fetchVehicles(params?: {
  make?: string;
  year?: number;
  q?: string;
  limit?: number;
}): Promise<VehicleCatalogResponse> {
  const qs = new URLSearchParams();
  if (params?.make) qs.set("make", params.make);
  if (params?.year) qs.set("year", String(params.year));
  if (params?.q) qs.set("q", params.q);
  if (params?.limit) qs.set("limit", String(params.limit));
  const queryStr = qs.toString();
  const url = `${getPublicApiBaseUrl()}/api/v1/vehicles${queryStr ? `?${queryStr}` : ""}`;

  const response = await fetch(url, { method: "GET" });
  if (!response.ok) {
    let detail = `Failed to load vehicle catalog (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  return (await response.json()) as VehicleCatalogResponse;
}

/**
 * Run a side-by-side used-car safety comparison backed by Neo4j
 * (``POST /api/v1/compare``).
 */
export async function compareVehicles(
  payload: VehicleCompareRequest,
): Promise<VehicleCompareResponse> {
  const response = await fetch(`${getPublicApiBaseUrl()}/api/v1/compare`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let detail = `Comparison request failed (${response.status})`;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      // ignore non-JSON body
    }
    throw new Error(detail);
  }
  return (await response.json()) as VehicleCompareResponse;
}
