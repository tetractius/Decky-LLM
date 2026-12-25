import { useEffect, useRef, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  Focusable,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Spinner,
  TextField,
} from "@decky/ui";
import { FaBolt, FaCamera, FaCommentDots, FaExpand, FaTrash } from "react-icons/fa";

import { ApiError, api } from "../api";
import { askInBackground } from "../quick";
import { CHAT_ROUTE } from "../routes";
import { runningGame } from "../runningGame";
import {
  activeModels,
  describeError,
  describeTier,
  formatBytes,
  formatUsage,
  shortModelName,
  truncate,
} from "../lib/format";
import {
  TIERS,
  type AskResult,
  type PluginSettings,
  type QuickQuestion,
  type Screenshot,
  type Tier,
  type Turn,
} from "../types";
import { Transcript } from "./Transcript";

/** The quick-access-menu panel: capture, ask, read, get back to the game. */
export function ChatPanel() {
  const [screenshot, setScreenshot] = useState<Screenshot | null>(null);
  const [history, setHistory] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<null | "capture" | "ask">(null);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<AskResult | null>(null);
  const [settings, setSettings] = useState<PluginSettings | null>(null);
  // A question the backend is answering that this panel did not start --
  // typically a one-press question asked before the menu closed.
  const [pending, setPending] = useState<string | null>(null);
  // A screenshot taken after the conversation started, not yet sent.
  const [freshCapture, setFreshCapture] = useState(false);

  // The backend owns the conversation, so re-opening the panel mid-chat has to
  // pull the transcript rather than start from an empty local array. While a
  // question is in flight, keep polling until its answer lands.
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const state = await api.getHistory();
        if (cancelled) return;
        setHistory(state.history);
        setPending(state.pending);
        if (state.pending) timer = setTimeout(load, 1000);
      } catch {
        /* An empty panel is a fine failure mode here. */
      }
    };
    void load();
    api
      .getSettings()
      .then((loaded) => {
        if (!cancelled) setSettings(loaded);
      })
      .catch(() => {
        /* No presets is a fine failure mode too. */
      });
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  const idle = busy === null && pending === null;

  // Keep the newest message in view: the box opens scrolled to the end and
  // follows each new answer.
  const conversationBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = conversationBox.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [history]);

  const quickQuestions = (settings?.quick_questions ?? []).filter((q) =>
    q.question.trim(),
  );
  const closeMenu = settings?.quick_close_menu ?? true;
  const models = settings ? activeModels(settings) : null;
  const modelFor = (tier: Tier) => (models ? models[tier] : "");

  const onChatTier = (tier: Tier) =>
    run("ask", async () => {
      setSettings(await api.updateSettings({ chat_tier: tier }));
    });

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
      setFreshCapture(history.length > 0);
    });

  const onQuick = (preset: QuickQuestion) => {
    if (closeMenu) {
      // The menu closes and this panel unmounts; the answer comes back as a
      // toast. See src/quick.ts.
      void askInBackground(preset.question, preset.tier, preset.lookup);
      return;
    }
    void run("ask", async () => {
      const result = await api.captureAndAsk(
        preset.question,
        preset.tier,
        runningGame(),
        preset.lookup,
      );
      if (result.screenshot) setScreenshot(result.screenshot);
      setFreshCapture(false);
      setLast(result);
      setHistory(result.history);
    });
  };

  const onAsk = () =>
    run("ask", async () => {
      const asked = question.trim();
      if (!asked) {
        setError("Type a question first.");
        return;
      }
      const result = await api.ask(asked, undefined, runningGame());
      setLast(result);
      setHistory(result.history);
      setQuestion("");
      setFreshCapture(false);
    });

  const onReset = () =>
    run("ask", async () => {
      await api.resetChat();
      setHistory([]);
      setScreenshot(null);
      setLast(null);
      setFreshCapture(false);
    });

  const openFullChat = () => {
    Navigation.CloseSideMenus();
    Navigation.Navigate(CHAT_ROUTE);
  };

  return (
    <>
      {quickQuestions.length > 0 && (
        <PanelSection title="Quick questions">
          {quickQuestions.map((preset, index) => (
            <PanelSectionRow key={`${index}-${preset.question}`}>
              <ButtonItem
                layout="below"
                disabled={!idle}
                onClick={() => onQuick(preset)}
              >
                <div style={{ display: "flex", alignItems: "center", width: "100%" }}>
                  <FaBolt style={{ marginRight: 8, flexShrink: 0 }} />
                  <span style={{ flex: 1, textAlign: "left" }}>{preset.question}</span>
                  <span style={{ fontSize: 11, opacity: 0.6, marginLeft: 8 }}>
                    {shortModelName(modelFor(preset.tier))}
                  </span>
                </div>
              </ButtonItem>
            </PanelSectionRow>
          ))}
          {settings?.include_context && (
            <PanelSectionRow>
              <div style={{ fontSize: 12, opacity: 0.85 }}>
                Game: {runningGame()?.name ?? "none detected"}
              </div>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <div style={{ fontSize: 12, opacity: 0.7 }}>
              {closeMenu
                ? "Captures the game and asks. The menu closes and the answer pops up as a notification; tap it to read the rest."
                : "Captures the current frame and asks in one press."}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {pending && busy === null && (
        <PanelSection title="Answering">
          <PanelSectionRow>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
              <Spinner style={{ height: 16, flexShrink: 0 }} />
              <span>{pending}</span>
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      <PanelSection title="Screenshot">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!idle}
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
                {freshCapture ? " · goes with your next question" : ""}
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
            disabled={!idle}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </PanelSectionRow>

        {settings && (
          <PanelSectionRow>
            <DropdownItem
              label="Model"
              rgOptions={TIERS.map((tier) => ({
                data: tier,
                label: describeTier(tier, modelFor(tier)),
              }))}
              selectedOption={settings.chat_tier}
              disabled={!idle}
              onChange={(option) => onChatTier(option.data as Tier)}
            />
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!idle || question.trim().length === 0}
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
            <Focusable>
              <div ref={conversationBox} style={{ maxHeight: 260, overflowY: "auto" }}>
                <Transcript turns={history.slice(-4)} compact />
              </div>
            </Focusable>
          </PanelSectionRow>

          {last && (
            <PanelSectionRow>
              <div style={{ fontSize: 11, opacity: 0.6 }}>
                {truncate(shortModelName(last.model) || last.provider, 34)}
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
            <ButtonItem layout="below" disabled={!idle} onClick={onReset}>
              <FaTrash style={{ marginRight: 8 }} />
              New conversation
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
