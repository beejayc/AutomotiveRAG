"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Car,
  CheckCircle2,
  Loader2,
  RotateCcw,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";

import { ResponseCard } from "@/components/ResponseCard";
import { deleteSession, fetchSession, streamChatTurn } from "@/lib/api";
import type {
  ChatResponse,
  StreamStatusEvent,
  VehicleContext,
} from "@/types/rag";

const SESSION_STORAGE_KEY = "autosafety_session_id";
const TURNS_STORAGE_KEY = "autosafety_session_turns";

interface ConversationTurn {
  id: string;
  userMessage: string;
  vin?: string;
  response?: ChatResponse;
  error?: string;
}

const PIPELINE_STAGES = [
  { key: "planning", label: "Planning" },
  { key: "retrieving", label: "Retrieving" },
  { key: "grading", label: "Grading" },
  { key: "drafting", label: "Drafting" },
  { key: "validating", label: "Validating" },
] as const;

type PipelineStageKey = (typeof PIPELINE_STAGES)[number]["key"];

function mapNodeToPipelineStage(node: string): PipelineStageKey {
  switch (node) {
    case "load_state":
    case "intent_understand":
    case "query_planner":
      return "planning";
    case "retrieve_worker":
    case "merge_context":
      return "retrieving";
    case "context_grader":
      return "grading";
    case "response_drafter":
    case "direct_answer":
    case "safe_refusal":
      return "drafting";
    case "response_validator":
    case "persist_state":
    default:
      return "validating";
  }
}

const STARTER_PROMPTS = [
  "Are there any active safety recalls or Do Not Drive advisories for a 2022 Ford F-150?",
  "What does OBD-II code P0300 mean on a 2021 Toyota Camry and are there related TSBs?",
  "Check Hyundai Tucson 2020 fire or ABS recalls and consumer complaint trends.",
];

export default function ChatPage() {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [activeVehicle, setActiveVehicle] = useState<VehicleContext | null>(
    null,
  );
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [message, setMessage] = useState("");
  const [vin, setVin] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [streamStatus, setStreamStatus] = useState<StreamStatusEvent | null>(
    null,
  );
  const [globalError, setGlobalError] = useState<string | null>(null);
  const [hydrated, setHydrated] = useState(false);

  const bottomRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  // Restore session from localStorage and verify active vehicle with backend
  useEffect(() => {
    const savedSessionId = window.localStorage.getItem(SESSION_STORAGE_KEY);
    const savedTurnsRaw = window.localStorage.getItem(TURNS_STORAGE_KEY);

    if (savedSessionId) {
      setSessionId(savedSessionId);
    }

    let restoredTurns: ConversationTurn[] = [];
    if (savedTurnsRaw) {
      try {
        const parsed = JSON.parse(savedTurnsRaw) as ConversationTurn[];
        if (Array.isArray(parsed)) {
          restoredTurns = parsed;
          setTurns(parsed);
          const lastVehicle = [...parsed]
            .reverse()
            .find((t) => t.response?.vehicle_context)?.response
            ?.vehicle_context;
          if (lastVehicle) {
            setActiveVehicle(lastVehicle);
          }
        }
      } catch {
        window.localStorage.removeItem(TURNS_STORAGE_KEY);
      }
    }

    if (savedSessionId) {
      void fetchSession(savedSessionId)
        .then((sessionData) => {
          if (sessionData?.active_vehicle) {
            setActiveVehicle(sessionData.active_vehicle);
          } else if (!sessionData && restoredTurns.length === 0) {
            // Backend no longer has this empty session
            window.localStorage.removeItem(SESSION_STORAGE_KEY);
            setSessionId(null);
          }
        })
        .catch(() => {
          // Backend might be offline during initial render; keep local state
        });
    }

    setHydrated(true);
  }, []);

  // Persist session_id & turns to localStorage
  useEffect(() => {
    if (!hydrated) return;
    if (sessionId) {
      window.localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
    } else {
      window.localStorage.removeItem(SESSION_STORAGE_KEY);
    }
    if (turns.length > 0) {
      window.localStorage.setItem(TURNS_STORAGE_KEY, JSON.stringify(turns));
    } else {
      window.localStorage.removeItem(TURNS_STORAGE_KEY);
    }
  }, [hydrated, sessionId, turns]);

  // Smooth scroll when new messages or status updates arrive
  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, streamStatus]);

  const handleSend = async (overrideMessage?: string): Promise<void> => {
    const textToSend = (overrideMessage ?? message).trim();
    if (!textToSend || isStreaming) return;

    const cleanedVin = vin.trim().toUpperCase();
    if (cleanedVin && cleanedVin.length !== 17) {
      setGlobalError(
        "VIN must be exactly 17 characters (or leave the VIN field blank).",
      );
      return;
    }

    setGlobalError(null);
    setMessage("");
    setIsStreaming(true);
    setStreamStatus({
      node: "load_state",
      stage: "Connecting to AutoSafety backend",
      session_id: sessionId ?? "",
      turn_id: "",
    });

    const tempTurnId = `turn-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      {
        id: tempTurnId,
        userMessage: textToSend,
        vin: cleanedVin || undefined,
      },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChatTurn(
        {
          message: textToSend,
          session_id: sessionId,
          vin: cleanedVin || null,
          include_trace: true,
        },
        {
          onStatus: (evt) => {
            setStreamStatus(evt);
            if (evt.session_id && !sessionId) {
              setSessionId(evt.session_id);
            }
          },
          onFinal: (chatResponse) => {
            setSessionId(chatResponse.session_id);
            if (chatResponse.vehicle_context) {
              setActiveVehicle(chatResponse.vehicle_context);
            }
            setTurns((prev) =>
              prev.map((turn) =>
                turn.id === tempTurnId
                  ? { ...turn, response: chatResponse }
                  : turn,
              ),
            );
            // Clear VIN input once decoded into session context
            if (cleanedVin) {
              setVin("");
            }
          },
          onError: (detail) => {
            setTurns((prev) =>
              prev.map((turn) =>
                turn.id === tempTurnId ? { ...turn, error: detail } : turn,
              ),
            );
          },
        },
        controller.signal,
      );
    } catch (err) {
      const errMsg =
        err instanceof Error
          ? err.message
          : "Unable to reach the AutoSafety backend.";
      setTurns((prev) =>
        prev.map((turn) =>
          turn.id === tempTurnId && !turn.response
            ? { ...turn, error: errMsg }
            : turn,
        ),
      );
    } finally {
      abortRef.current = null;
      setIsStreaming(false);
      setStreamStatus(null);
    }
  };

  const handleNewSession = async (): Promise<void> => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
    }
    const existingId = sessionId;
    setSessionId(null);
    setActiveVehicle(null);
    setTurns([]);
    setVin("");
    setMessage("");
    setGlobalError(null);
    setStreamStatus(null);
    setIsStreaming(false);
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    window.localStorage.removeItem(TURNS_STORAGE_KEY);

    if (existingId) {
      void deleteSession(existingId).catch(() => {
        // Ignore backend cleanup failure if server is offline
      });
    }
  };

  const activeStageKey = streamStatus
    ? mapNodeToPipelineStage(streamStatus.node)
    : null;
  const activeStageIndex = activeStageKey
    ? PIPELINE_STAGES.findIndex((s) => s.key === activeStageKey)
    : -1;

  return (
    <div className="flex min-h-[calc(100vh-8rem)] flex-col gap-5">
      {/* Session & Active Vehicle Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-xs">
        <div className="flex flex-wrap items-center gap-2.5 text-xs text-slate-600">
          <span className="inline-flex items-center gap-1.5 font-semibold text-slate-800">
            <ShieldCheck className="h-4 w-4 text-blue-600" />
            U.S. Safety Scope (2018–2026)
          </span>
          {activeVehicle && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 font-medium text-blue-800">
              <Car className="h-3.5 w-3.5" />
              {[activeVehicle.year, activeVehicle.make, activeVehicle.model]
                .filter(Boolean)
                .join(" ") || activeVehicle.vehicle_key}
              {activeVehicle.vin_decoded && " · VIN"}
            </span>
          )}
          {sessionId && (
            <span className="hidden font-mono text-[11px] text-slate-400 sm:inline">
              Session {sessionId.slice(0, 8)}
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={handleNewSession}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-100"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          New Session
        </button>
      </div>

      {/* Empty State / Conversation Thread */}
      <div className="flex-1 space-y-6">
        {turns.length === 0 ? (
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs sm:p-8">
            <div className="max-w-2xl space-y-3">
              <h1 className="text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
                Ask about NHTSA Recalls, TSBs, Symptoms, or OBD-II Codes
              </h1>
              <p className="text-sm leading-relaxed text-slate-600">
                Enter a vehicle (year, make, model) or optional 17-character VIN
                below. Every answer leads with a plain-language summary, flags
                urgent <strong className="text-red-700">Do Not Drive</strong>{" "}
                and <strong className="text-amber-700">Park Outside</strong>{" "}
                advisories deterministically, and separates official NHTSA
                records from unverified owner complaints.
              </p>
            </div>

            <div className="mt-6 space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <Sparkles className="h-3.5 w-3.5 text-blue-500" />
                Try an example query
              </div>
              <div className="grid gap-2 sm:grid-cols-3">
                {STARTER_PROMPTS.map((prompt) => (
                  <button
                    key={prompt}
                    type="button"
                    disabled={isStreaming}
                    onClick={() => void handleSend(prompt)}
                    className="rounded-xl border border-slate-200 bg-slate-50/70 p-3 text-left text-xs leading-relaxed text-slate-700 transition-colors hover:border-blue-300 hover:bg-blue-50/60"
                  >
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          </section>
        ) : (
          turns.map((turn) => (
            <div key={turn.id} className="space-y-3">
              {/* User Bubble */}
              <div className="flex justify-end">
                <div className="max-w-2xl rounded-2xl rounded-br-sm bg-blue-600 px-4 py-3 text-sm text-white shadow-xs">
                  <p className="whitespace-pre-wrap leading-relaxed">
                    {turn.userMessage}
                  </p>
                  {turn.vin && (
                    <div className="mt-1.5 inline-block rounded bg-blue-700/80 px-2 py-0.5 font-mono text-[11px] text-blue-100">
                      VIN provided (17 chars)
                    </div>
                  )}
                </div>
              </div>

              {/* Assistant Response or Error */}
              {turn.response && (
                <ResponseCard
                  response={turn.response}
                  onSelectFollowUp={(q) => void handleSend(q)}
                />
              )}

              {turn.error && (
                <div
                  role="alert"
                  className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                  <div>
                    <div className="font-semibold">
                      Could not complete safety check
                    </div>
                    <p className="mt-0.5 text-xs text-rose-700">{turn.error}</p>
                  </div>
                </div>
              )}
            </div>
          ))
        )}

        {/* Live SSE Node Progress Indicator */}
        {isStreaming && streamStatus && (
          <div
            className="rounded-2xl border border-blue-200 bg-white p-4 shadow-xs"
            aria-live="polite"
            data-testid="sse-progress-indicator"
          >
            <div className="flex items-center gap-2 text-sm font-semibold text-blue-900">
              <Loader2 className="h-4 w-4 animate-spin text-blue-600" />
              <span>{streamStatus.stage}</span>
            </div>

            <div className="mt-3 flex flex-wrap items-center gap-2">
              {PIPELINE_STAGES.map((stage, idx) => {
                const isDone = idx < activeStageIndex;
                const isCurrent = idx === activeStageIndex;
                return (
                  <div
                    key={stage.key}
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                      isCurrent
                        ? "bg-blue-600 text-white"
                        : isDone
                          ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                          : "bg-slate-100 text-slate-400"
                    }`}
                  >
                    {isDone ? (
                      <CheckCircle2 className="h-3.5 w-3.5" />
                    ) : isCurrent ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : null}
                    {stage.label}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        <div ref={bottomRef} />
      </div>

      {/* Input Form */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void handleSend();
        }}
        className="sticky bottom-3 rounded-2xl border border-slate-200 bg-white p-3 shadow-md"
      >
        {globalError && (
          <div className="mb-2 flex items-center gap-1.5 rounded-lg bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700">
            <AlertCircle className="h-3.5 w-3.5 shrink-0" />
            {globalError}
          </div>
        )}

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            value={vin}
            onChange={(e) => setVin(e.target.value.toUpperCase())}
            maxLength={17}
            placeholder="Optional 17-char VIN"
            aria-label="Optional 17-character VIN"
            className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2.5 font-mono text-xs text-slate-900 placeholder:font-sans placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none sm:w-52"
          />

          <div className="flex flex-1 gap-2">
            <input
              type="text"
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              placeholder="Ask about recalls, TSBs, symptoms, or OBD-II codes (e.g., 2022 Ford F-150 P0300)..."
              aria-label="Vehicle safety question"
              disabled={isStreaming}
              className="flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-500 focus:bg-white focus:outline-none disabled:opacity-60"
            />
            <button
              type="submit"
              disabled={isStreaming || !message.trim()}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isStreaming ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Send className="h-4 w-4" />
              )}
              <span className="hidden sm:inline">Ask</span>
            </button>
          </div>
        </div>
      </form>
    </div>
  );
}
