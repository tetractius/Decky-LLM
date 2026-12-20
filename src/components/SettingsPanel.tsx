import { useCallback, useEffect, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  Focusable,
  PanelSection,
  PanelSectionRow,
  SliderField,
  Spinner,
  TextField,
  ToggleField,
} from "@decky/ui";
import { FaFlask, FaSave, FaSync, FaUndo } from "react-icons/fa";

import { ApiError, api } from "../api";
import {
  describeError,
  looksMasked,
  providerLabel,
  toPositiveInt,
} from "../lib/format";
import type {
  CaptureDiagnostics,
  CaptureStrategy,
  PluginSettings,
  ProviderName,
  SettingsPatch,
} from "../types";

const PROVIDER_OPTIONS = (["anthropic", "openai", "ollama"] as ProviderName[]).map(
  (data) => ({ data, label: providerLabel(data) }),
);

const STRATEGY_OPTIONS: { data: CaptureStrategy; label: string }[] = [
  { data: "auto", label: "Auto (try each in turn)" },
  { data: "gamescopectl", label: "gamescopectl" },
  { data: "gamescope-atom", label: "gamescope X11 property" },
  { data: "grim", label: "grim (Wayland)" },
  { data: "spectacle", label: "Spectacle (KDE)" },
  { data: "import", label: "ImageMagick import (X11)" },
];

/** Must match MAX_QUICK_QUESTIONS in py_modules/decky_llm/settings.py. */
const QUICK_QUESTION_SLOTS = 6;

const EFFORT_OPTIONS = ["low", "medium", "high", "xhigh", "max"].map((data) => ({
  data,
  label: data,
}));

/** Settings for the quick-access menu. Secrets are only ever sent upward. */
export function SettingsPanel() {
  const [settings, setSettings] = useState<PluginSettings | null>(null);
  const [draft, setDraft] = useState<PluginSettings | null>(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [diagnostics, setDiagnostics] = useState<CaptureDiagnostics | null>(null);
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);

  useEffect(() => {
    api
      .getSettings()
      .then((loaded) => {
        setSettings(loaded);
        setDraft(loaded);
      })
      .catch((err) =>
        setError(err instanceof ApiError ? describeError(err) : String(err)),
      );
  }, []);

  const apply = useCallback(async (patch: SettingsPatch) => {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const saved = await api.updateSettings(patch);
      setSettings(saved);
      setDraft(saved);
      setStatus("Saved.");
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  }, []);

  if (!draft || !settings) {
    return (
      <PanelSection title="Settings">
        <PanelSectionRow>
          {error ? <span style={{ color: "#ff8080" }}>{error}</span> : <Spinner />}
        </PanelSectionRow>
      </PanelSection>
    );
  }

  const provider = draft.provider;

  /** Update the local draft only. Text fields use this so we do not fire a
   *  request per keystroke; the Save button commits. */
  const edit = (patch: SettingsPatch) =>
    setDraft({
      ...draft,
      ...patch,
      anthropic: { ...draft.anthropic, ...(patch.anthropic ?? {}) },
      openai: { ...draft.openai, ...(patch.openai ?? {}) },
      ollama: { ...draft.ollama, ...(patch.ollama ?? {}) },
      capture: { ...draft.capture, ...(patch.capture ?? {}) },
    } as PluginSettings);

  /** Replace an untouched mask with "" so a secret we never actually held is
   *  not sent back upward. The backend ignores masks too -- this just means the
   *  mask does not leave the panel in the first place. */
  const withoutMask = <T extends { api_key: string }>(config: T): T =>
    looksMasked(config.api_key) ? { ...config, api_key: "" } : config;

  const saveDraft = () =>
    apply({
      system_prompt: draft.system_prompt,
      history_limit: draft.history_limit,
      request_timeout: draft.request_timeout,
      quick_questions: draft.quick_questions.map((q) => q.trim()).filter(Boolean),
      anthropic: withoutMask(draft.anthropic),
      openai: withoutMask(draft.openai),
      ollama: withoutMask(draft.ollama),
      capture: draft.capture,
    });

  const testProvider = async () => {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      const result = await api.testProvider();
      setStatus(`${result.provider} replied with "${result.reply}" (${result.model}).`);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  const testCapture = async () => {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      setDiagnostics(await api.captureDiagnostics());
      const shot = await api.takeScreenshot();
      setStatus(`Captured with "${shot.strategy}".`);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  const refreshOllama = async () => {
    setBusy(true);
    try {
      setOllamaModels((await api.listOllamaModels()).models);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PanelSection title="Provider">
        <PanelSectionRow>
          <DropdownItem
            label="Use"
            rgOptions={PROVIDER_OPTIONS}
            selectedOption={provider}
            onChange={(option) => apply({ provider: option.data as ProviderName })}
          />
        </PanelSectionRow>

        {provider === "anthropic" && (
          <>
            <PanelSectionRow>
              <TextField
                label="API key"
                description={
                  settings._configured.anthropic
                    ? "A key is stored. Type a new one to replace it."
                    : "Create one at console.anthropic.com."
                }
                bIsPassword
                value={draft.anthropic.api_key}
                onChange={(e) => edit({ anthropic: { api_key: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <TextField
                label="Model"
                value={draft.anthropic.model}
                onChange={(e) => edit({ anthropic: { model: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Request thinking"
                description="Claude Opus 5.5 always thinks; Effort controls how much. Only matters for older models."
                checked={draft.anthropic.thinking}
                onChange={(value) => apply({ anthropic: { thinking: value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <DropdownItem
                label="Effort"
                description="How hard Claude thinks. low is fastest; raise it for tricky questions."
                rgOptions={EFFORT_OPTIONS}
                selectedOption={draft.anthropic.effort}
                onChange={(option) =>
                  apply({
                    anthropic: {
                      effort: option.data as PluginSettings["anthropic"]["effort"],
                    },
                  })
                }
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Fall back on refusals"
                description="If the safety classifiers decline, let Anthropic re-serve the request on another model."
                checked={draft.anthropic.server_side_fallbacks}
                onChange={(value) =>
                  apply({ anthropic: { server_side_fallbacks: value } })
                }
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <SliderField
                label="Max reply tokens"
                value={draft.anthropic.max_tokens}
                min={256}
                max={16384}
                step={256}
                showValue
                onChange={(value) => edit({ anthropic: { max_tokens: value } })}
              />
            </PanelSectionRow>
          </>
        )}

        {provider === "openai" && (
          <>
            <PanelSectionRow>
              <TextField
                label="API key"
                description={
                  settings._configured.openai
                    ? "A key is stored. Type a new one to replace it."
                    : "Create one at platform.openai.com."
                }
                bIsPassword
                value={draft.openai.api_key}
                onChange={(e) => edit({ openai: { api_key: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <TextField
                label="Model"
                value={draft.openai.model}
                onChange={(e) => edit({ openai: { model: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <TextField
                label="Base URL"
                description="Change this to use an OpenAI-compatible gateway."
                value={draft.openai.base_url}
                onChange={(e) => edit({ openai: { base_url: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <SliderField
                label="Max reply tokens"
                value={draft.openai.max_tokens}
                min={256}
                max={16384}
                step={256}
                showValue
                onChange={(value) => edit({ openai: { max_tokens: value } })}
              />
            </PanelSectionRow>
          </>
        )}

        {provider === "ollama" && (
          <>
            <PanelSectionRow>
              <TextField
                label="Server URL"
                description="Must be reachable from the handheld, e.g. http://192.168.1.10:11434"
                value={draft.ollama.base_url}
                onChange={(e) => edit({ ollama: { base_url: e.target.value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <TextField
                label="Model"
                description="Needs vision support, e.g. llama3.2-vision or qwen2.5vl."
                value={draft.ollama.model}
                onChange={(e) => edit({ ollama: { model: e.target.value } })}
              />
            </PanelSectionRow>
            {ollamaModels.length > 0 && (
              <PanelSectionRow>
                <DropdownItem
                  label="Pulled models"
                  rgOptions={ollamaModels.map((data) => ({ data, label: data }))}
                  selectedOption={draft.ollama.model}
                  onChange={(option) =>
                    apply({ ollama: { model: option.data as string } })
                  }
                />
              </PanelSectionRow>
            )}
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy} onClick={refreshOllama}>
                <FaSync style={{ marginRight: 8 }} />
                List models on the server
              </ButtonItem>
            </PanelSectionRow>
          </>
        )}

        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={testProvider}>
            <FaFlask style={{ marginRight: 8 }} />
            Test provider
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Capture">
        <PanelSectionRow>
          <DropdownItem
            label="Method"
            description="Leave on Auto unless a specific method is known to work here."
            rgOptions={STRATEGY_OPTIONS}
            selectedOption={draft.capture.strategy}
            onChange={(option) =>
              apply({ capture: { strategy: option.data as CaptureStrategy } })
            }
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <SliderField
            label="Longest edge (px)"
            description="Smaller images send faster and cost less."
            value={draft.capture.max_edge}
            min={640}
            max={2560}
            step={128}
            showValue
            onChange={(value) => edit({ capture: { max_edge: value } })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <DropdownItem
            label="Format"
            rgOptions={[
              { data: "jpeg", label: "JPEG (smaller)" },
              { data: "png", label: "PNG (lossless)" },
            ]}
            selectedOption={draft.capture.format}
            onChange={(option) =>
              apply({ capture: { format: option.data as "png" | "jpeg" } })
            }
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={testCapture}>
            <FaFlask style={{ marginRight: 8 }} />
            Test capture
          </ButtonItem>
        </PanelSectionRow>

        {diagnostics && (
          <PanelSectionRow>
            <Focusable style={{ fontSize: 11, opacity: 0.75, lineHeight: 1.5 }}>
              <div>X display: {diagnostics.display ?? "none"}</div>
              <div>Wayland: {diagnostics.wayland_display ?? "none"}</div>
              <div>gamescope: {diagnostics.gamescope_display ?? "not found"}</div>
              <div>converter: {diagnostics.converter}</div>
              <div>
                found:{" "}
                {Object.entries(diagnostics.binaries)
                  .filter(([, present]) => present)
                  .map(([name]) => name)
                  .join(", ") || "nothing"}
              </div>
            </Focusable>
          </PanelSectionRow>
        )}
      </PanelSection>

      <PanelSection title="Quick questions">
        <PanelSectionRow>
          <ToggleField
            label="Close menu to capture"
            description="Keeps the menu out of the screenshot; the answer arrives as a notification. Turn off to stay in the menu and read the answer there."
            checked={draft.quick_close_menu}
            onChange={(value) => apply({ quick_close_menu: value })}
          />
        </PanelSectionRow>
        {Array.from({ length: QUICK_QUESTION_SLOTS }, (_, index) => (
          <PanelSectionRow key={index}>
            <TextField
              label={`Button ${index + 1}`}
              value={draft.quick_questions[index] ?? ""}
              onChange={(e) => {
                const next = Array.from(
                  { length: QUICK_QUESTION_SLOTS },
                  (_, i) => draft.quick_questions[i] ?? "",
                );
                next[index] = e.target.value;
                edit({ quick_questions: next });
              }}
            />
          </PanelSectionRow>
        ))}
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.7 }}>
            Leave a slot empty to hide it. Save changes at the bottom.
          </div>
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Conversation">
        <PanelSectionRow>
          <TextField
            label="System prompt"
            value={draft.system_prompt}
            onChange={(e) => edit({ system_prompt: e.target.value })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <SliderField
            label="Turns to resend"
            description="How much of the conversation goes back with each question."
            value={draft.history_limit}
            min={2}
            max={40}
            step={2}
            showValue
            onChange={(value) => edit({ history_limit: value })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField
            label="Resend screenshot every turn"
            description="Off is usually right: the image stays in the transcript already."
            checked={draft.resend_image_each_turn}
            onChange={(value) => apply({ resend_image_each_turn: value })}
          />
        </PanelSectionRow>
        <PanelSectionRow>
          <TextField
            label="Request timeout (seconds)"
            value={String(draft.request_timeout)}
            onChange={(e) =>
              edit({ request_timeout: toPositiveInt(e.target.value, 90) })
            }
          />
        </PanelSectionRow>
      </PanelSection>

      <PanelSection title="Apply">
        {status && (
          <PanelSectionRow>
            <div style={{ fontSize: 12, color: "#8fd18f" }}>{status}</div>
          </PanelSectionRow>
        )}
        {error && (
          <PanelSectionRow>
            <div style={{ fontSize: 12, color: "#ff8080", whiteSpace: "pre-wrap" }}>
              {error}
            </div>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={saveDraft}>
            <FaSave style={{ marginRight: 8 }} />
            Save changes
          </ButtonItem>
        </PanelSectionRow>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={busy}
            onClick={async () => {
              const reset = await api.resetSettings();
              setSettings(reset);
              setDraft(reset);
              setStatus("Settings reset to defaults. API keys were cleared.");
            }}
          >
            <FaUndo style={{ marginRight: 8 }} />
            Reset to defaults
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>
    </>
  );
}
