import { useEffect, useState } from "react";
import {
  ButtonItem,
  Focusable,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Spinner,
  TextField,
} from "@decky/ui";
import { FaCamera, FaCommentDots, FaExpand, FaTrash } from "react-icons/fa";

import { ApiError, api } from "../api";
import { CHAT_ROUTE } from "../routes";
import { describeError, formatBytes, formatUsage, truncate } from "../lib/format";
import type { AskResult, Screenshot, Turn } from "../types";
import { Transcript } from "./Transcript";

/** The quick-access-menu panel: capture, ask, read, get back to the game. */
export function ChatPanel() {
  const [screenshot, setScreenshot] = useState<Screenshot | null>(null);
  const [history, setHistory] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<null | "capture" | "ask">(null);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<AskResult | null>(null);

  // The backend owns the conversation, so re-opening the panel mid-chat has to
  // pull the transcript rather than start from an empty local array.
  useEffect(() => {
    api
      .getHistory()
      .then((state) => setHistory(state.history))
      .catch(() => {
        /* An empty panel is a fine failure mode here. */
      });
  }, []);

  const run = async (kind: "capture" | "ask", work: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? describeError(err)
          : `Unexpected error: ${String(err)}`,
      );
    } finally {
      setBusy(null);
    }
  };

  const onCapture = () =>
    run("capture", async () => {
      setScreenshot(await api.takeScreenshot());
    });

  const onAsk = () =>
    run("ask", async () => {
      const asked = question.trim();
      if (!asked) {
        setError("Type a question first.");
        return;
      }
      const result = await api.ask(asked);
      setLast(result);
      setHistory(result.history);
      setQuestion("");
    });

  const onReset = () =>
    run("ask", async () => {
      await api.resetChat();
      setHistory([]);
      setScreenshot(null);
      setLast(null);
    });

  const openFullChat = () => {
    Navigation.CloseSideMenus();
    Navigation.Navigate(CHAT_ROUTE);
  };

  return (
    <>
      <PanelSection title="Screenshot">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy !== null}
            onClick={onCapture}
          >
            <FaCamera style={{ marginRight: 8 }} />
            {screenshot ? "Capture again" : "Capture current frame"}
          </ButtonItem>
        </PanelSectionRow>

        {screenshot && (
          <PanelSectionRow>
            <Focusable style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {screenshot.preview ? (
                <img
                  src={screenshot.preview}
                  alt="Captured frame"
                  style={{ width: "100%", borderRadius: 4 }}
                />
              ) : (
                <div style={{ fontSize: 12, opacity: 0.7 }}>
                  Captured, but no preview: install ImageMagick or ffmpeg to see
                  a thumbnail here.
                </div>
              )}
              <div style={{ fontSize: 12, opacity: 0.7 }}>
                {screenshot.strategy} · {formatBytes(screenshot.sizeBytes)}
              </div>
            </Focusable>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="Ask">
        <PanelSectionRow>
          <TextField
            label="Your question"
            placeholder="What boss is this and how do I beat it?"
            value={question}
            disabled={busy !== null}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </PanelSectionRow>

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy !== null || question.trim().length === 0}
            onClick={onAsk}
          >
            {busy === "ask" ? (
              <Spinner style={{ height: 16, marginRight: 8 }} />
            ) : (
              <FaCommentDots style={{ marginRight: 8 }} />
            )}
            {history.length === 0 ? "Ask" : "Send follow-up"}
          </ButtonItem>
        </PanelSectionRow>

        {!screenshot && history.length === 0 && (
          <PanelSectionRow>
            <div style={{ fontSize: 12, opacity: 0.7 }}>
              You can ask without a screenshot — capture one first if the
              question is about what is on screen.
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      {error && (
        <PanelSection title="Error">
          <PanelSectionRow>
            <div style={{ fontSize: 13, color: "#ff8080", whiteSpace: "pre-wrap" }}>
              {error}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {history.length > 0 && (
        <PanelSection title="Conversation">
          <PanelSectionRow>
            <Focusable style={{ maxHeight: 260, overflowY: "auto" }}>
              <Transcript turns={history.slice(-4)} compact />
            </Focusable>
          </PanelSectionRow>

          {last && (
            <PanelSectionRow>
              <div style={{ fontSize: 11, opacity: 0.6 }}>
                {truncate(last.model || last.provider, 34)}
                {formatUsage(last.usage) ? ` · ${formatUsage(last.usage)}` : ""}
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <ButtonItem layout="below" onClick={openFullChat}>
              <FaExpand style={{ marginRight: 8 }} />
              Open full chat
            </ButtonItem>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem layout="below" disabled={busy !== null} onClick={onReset}>
              <FaTrash style={{ marginRight: 8 }} />
              New conversation
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
