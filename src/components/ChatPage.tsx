import { useEffect, useRef, useState } from "react";
import { DialogButton, Focusable, Spinner, TextField } from "@decky/ui";

import { ApiError, api } from "../api";
import { describeError, formatUsage } from "../lib/format";
import { runningGame } from "../runningGame";
import type { AskResult, Turn } from "../types";
import { Transcript } from "./Transcript";

/** Full-screen conversation view.
 *
 * The quick-access panel is fine for one question, but reading a long answer
 * in a 300px-wide column is not. This route shows the whole transcript.
 */
export function ChatPage() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<AskResult | null>(null);

  // Open at the latest message, and follow new answers, instead of making
  // the player scroll down every time.
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = scroller.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [turns]);

  useEffect(() => {
    api
      .getHistory()
      .then((state) => setTurns(state.history))
      .catch((err) =>
        setError(err instanceof ApiError ? describeError(err) : String(err)),
      );
  }, []);

  const send = async () => {
    const asked = question.trim();
    if (!asked || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await api.ask(asked, undefined, runningGame());
      setTurns(result.history);
      setLast(result);
      setQuestion("");
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  const reset = async () => {
    setBusy(true);
    try {
      await api.resetChat();
      setTurns([]);
      setLast(null);
      setError(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div
      style={{
        marginTop: 40,
        height: "calc(100% - 40px)",
        display: "flex",
        flexDirection: "column",
        padding: "0 24px 24px",
        gap: 12,
      }}
    >
      <h1 style={{ margin: 0, fontSize: 24 }}>Decky LLM</h1>

      <Focusable style={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
        <div ref={scroller} style={{ flex: 1, overflowY: "auto", paddingRight: 8 }}>
          <Transcript turns={turns} />
        </div>
      </Focusable>

      {error && (
        <div style={{ color: "#ff8080", fontSize: 14, whiteSpace: "pre-wrap" }}>
          {error}
        </div>
      )}

      {last && formatUsage(last.usage) && (
        <div style={{ fontSize: 12, opacity: 0.6 }}>
          {last.model || last.provider} · {formatUsage(last.usage)}
        </div>
      )}

      <Focusable style={{ display: "flex", gap: 12, alignItems: "flex-end" }}>
        <div style={{ flex: 1 }}>
          <TextField
            label="Follow-up"
            placeholder="Ask about the screenshot…"
            value={question}
            disabled={busy}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </div>
        <DialogButton
          style={{ width: 120 }}
          disabled={busy || question.trim().length === 0}
          onClick={send}
        >
          {busy ? <Spinner style={{ height: 16 }} /> : "Send"}
        </DialogButton>
        <DialogButton style={{ width: 120 }} disabled={busy} onClick={reset}>
          New chat
        </DialogButton>
      </Focusable>
    </div>
  );
}
