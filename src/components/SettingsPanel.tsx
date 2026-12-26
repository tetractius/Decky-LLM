import { useCallback, useEffect, useState } from "react";
import {
  ButtonItem,
  DialogButton,
  Navigation,
  DropdownItem,
  Focusable,
  PanelSection,
  PanelSectionRow,
  SliderField,
  Spinner,
  TextField,
  ToggleField,
} from "@decky/ui";
import {
  FaFlask,
  FaPlay,
  FaPlus,
  FaSave,
  FaStop,
  FaSync,
  FaTimes,
  FaUndo,
} from "react-icons/fa";

import { ApiError, api } from "../api";
import { runningGame } from "../runningGame";
import {
  parseSites,
  activeModels,
  describeError,
  describeLocalStatus,
  describeTier,
  localIsBusy,
  looksMasked,
  PROVIDER_ORDER,
  providerLabel,
  shortModelName,
  tierLabel,
  toPositiveInt,
} from "../lib/format";
import {
  TIERS,
  type CaptureDiagnostics,
  type CaptureStrategy,
  type ClaudeCodeSettings,
  type ClaudeCodeStatus,
  type GuidesSettings,
  type LocalSettings,
  type LocalStatus,
  type OpenAISettings,
  type PluginSettings,
  type ProviderName,
  type QuickQuestion,
  type SettingsPatch,
  type Tier,
  type TierModels,
} from "../types";

// Regression: this list was hard-coded and missed "claudecode" and "local"
// in 0.1.2, so neither provider could be picked. It now comes from one place.
const PROVIDER_OPTIONS = PROVIDER_ORDER.map((data) => ({ data, label: providerLabel(data) }));

/** Current Claude models, cheapest first. A model set by hand in the settings
 *  file that is not listed here still shows up in the dropdowns. */
const CLAUDE_MODELS = ["claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"];

const TIER_HINTS: Record<Tier, string> = {
  fast: "Quick questions use this unless you pick another level.",
  balanced: "",
  best: "",
};

/** Edit which model each level uses. With `choices`, a dropdown per level
 *  (saved at once); without, a text field per level (saved with the draft). */
function TierModelsEditor({
  models,
  choices,
  placeholder,
  onPick,
  onType,
}: {
  models: TierModels;
  choices?: string[];
  placeholder?: string;
  onPick: (models: TierModels) => void;
  onType: (models: TierModels) => void;
}) {
  return (
    <>
      {TIERS.map((tier) => (
        <PanelSectionRow key={tier}>
          {choices && choices.length > 0 ? (
            <DropdownItem
              label={`${tierLabel(tier)} model`}
              description={TIER_HINTS[tier] || undefined}
              rgOptions={Array.from(new Set([...choices, models[tier]]))
                .filter(Boolean)
                .map((data) => ({ data, label: shortModelName(data) }))}
              selectedOption={models[tier]}
              onChange={(option) =>
                onPick({ ...models, [tier]: option.data as string })
              }
            />
          ) : (
            <TextField
              label={`${tierLabel(tier)} model`}
              description={TIER_HINTS[tier] || placeholder}
              value={models[tier]}
              onChange={(e) => onType({ ...models, [tier]: e.target.value })}
            />
          )}
        </PanelSectionRow>
      ))}
    </>
  );
}

const STRATEGY_OPTIONS: { data: CaptureStrategy; label: string }[] = [
  { data: "auto", label: "Auto (try each in turn)" },
  { data: "gamescopectl", label: "gamescopectl" },
  { data: "gamescope-atom", label: "gamescope X11 property" },
  { data: "grim", label: "grim (Wayland)" },
  { data: "spectacle", label: "Spectacle (KDE)" },
  { data: "import", label: "ImageMagick import (X11)" },
];

/** Must match MAX_QUICK_QUESTIONS in py_modules/decky_llm/settings.py. */
const MAX_QUICK_QUESTIONS = 8;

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
      llamacpp: { ...draft.llamacpp, ...(patch.llamacpp ?? {}) },
      local: { ...draft.local, ...(patch.local ?? {}) },
      claudecode: { ...draft.claudecode, ...(patch.claudecode ?? {}) },
      guides: { ...draft.guides, ...(patch.guides ?? {}) },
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
      quick_questions: draft.quick_questions
        .map((q) => ({ ...q, question: q.question.trim() }))
        .filter((q) => q.question),
      game_guides: Object.fromEntries(
        Object.entries(draft.game_guides).map(([game, url]) => [game, url.trim()]),
      ),
      anthropic: withoutMask(draft.anthropic),
      openai: withoutMask(draft.openai),
      llamacpp: withoutMask(draft.llamacpp),
      local: draft.local,
      claudecode: draft.claudecode,
      guides: draft.guides,
      ollama: withoutMask(draft.ollama),
      capture: draft.capture,
    });

  const testProvider = async () => {
    setBusy(true);
    setError(null);
    setStatus(null);
    try {
      // One request per distinct model, so a typo in any level shows up here
      // rather than on the first quick question.
      const models = activeModels(draft);
      const seen = new Set<string>();
      const lines: string[] = [];
      for (const tier of TIERS) {
        if (seen.has(models[tier])) continue;
        seen.add(models[tier]);
        const result = await api.testProvider(tier);
        lines.push(`${describeTier(tier, result.model || models[tier])}: replied "${result.reply}"`);
      }
      setStatus(lines.join("\n"));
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
            <TierModelsEditor
              models={draft.anthropic.models}
              choices={CLAUDE_MODELS}
              onPick={(models) => apply({ anthropic: { models } })}
              onType={(models) => edit({ anthropic: { models } })}
            />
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
                description="If the safety classifiers decline, let Anthropic re-serve the request on another model. Sonnet and Opus only."
                checked={draft.anthropic.server_side_fallbacks}
                onChange={(value) =>
                  apply({ anthropic: { server_side_fallbacks: value } })
                }
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <ToggleField
                label="Request thinking"
                description="Current Claude models always think; Effort controls how much. Only matters for older models."
                checked={draft.anthropic.thinking}
                onChange={(value) => apply({ anthropic: { thinking: value } })}
              />
            </PanelSectionRow>
            <PanelSectionRow>
              <SliderField
                label="Max reply tokens"
                description="Includes thinking. Raise it if answers get cut off."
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

        {provider === "claudecode" && (
          <ClaudeCodeFields
            config={draft.claudecode}
            onPick={(models) => apply({ claudecode: { models } })}
            onEdit={(patch) => edit({ claudecode: patch })}
          />
        )}

        {provider === "openai" && (
          <OpenAIStyleFields
            config={draft.openai}
            keyDescription={
              settings._configured.openai
                ? "A key is stored. Type a new one to replace it."
                : "Create one at platform.openai.com."
            }
            urlLabel="Base URL"
            urlDescription="Change this to use an OpenAI-compatible gateway."
            modelPlaceholder="Must accept images, e.g. gpt-5-mini."
            onEdit={(patch) => edit({ openai: patch })}
            onApply={(patch) => apply({ openai: patch })}
          />
        )}

        {provider === "llamacpp" && (
          <OpenAIStyleFields
            config={draft.llamacpp}
            keyDescription="Only if llama-server was started with --api-key."
            urlLabel="Server URL"
            urlDescription="llama-server, reachable from the handheld, e.g. http://192.168.1.10:8080"
            modelPlaceholder="Leave empty to use whatever llama-server loaded."
            onEdit={(patch) => edit({ llamacpp: patch })}
            onApply={(patch) => apply({ llamacpp: patch })}
            urlFirst
          />
        )}

        {provider === "local" && (
          <LocalModelFields
            local={draft.local}
            onPick={(model) => apply({ local: { model } })}
            onEdit={(patch) => edit({ local: patch })}
          />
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
            <TierModelsEditor
              models={draft.ollama.models}
              choices={ollamaModels}
              placeholder="A vision model, e.g. llama3.2-vision or qwen2.5vl."
              onPick={(models) => apply({ ollama: { models } })}
              onType={(models) => edit({ ollama: { models } })}
            />
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={busy} onClick={refreshOllama}>
                <FaSync style={{ marginRight: 8 }} />
                {ollamaModels.length > 0
                  ? "Refresh models from the server"
                  : "Pick from the server's models"}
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

      <GameGuideSection
        settings={draft.guides}
        guides={draft.game_guides}
        claude={provider === "anthropic" || provider === "claudecode"}
        onApply={(guides) => apply({ guides })}
        onEditSettings={(guides) => edit({ guides })}
        onEdit={(game_guides) => edit({ game_guides })}
        onSave={saveDraft}
        busy={busy}
      />

      <PanelSection title="Quick questions">
        <PanelSectionRow>
          <ToggleField
            label="Close menu to capture"
            description="Keeps the menu out of the screenshot; the answer arrives as a notification. Turn off to stay in the menu and read the answer there."
            checked={draft.quick_close_menu}
            onChange={(value) => apply({ quick_close_menu: value })}
          />
        </PanelSectionRow>
        {draft.quick_questions.map((preset, index) => (
          <QuickQuestionRow
            key={index}
            index={index}
            preset={preset}
            models={activeModels(draft)}
            onChange={(next) => {
              const list = [...draft.quick_questions];
              list[index] = next;
              edit({ quick_questions: list });
            }}
            onRemove={() =>
              edit({
                quick_questions: draft.quick_questions.filter((_, i) => i !== index),
              })
            }
          />
        ))}
        {draft.quick_questions.length < MAX_QUICK_QUESTIONS && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              onClick={() =>
                edit({
                  quick_questions: [
                    ...draft.quick_questions,
                    { question: "", tier: "fast", lookup: true },
                  ],
                })
              }
            >
              <FaPlus style={{ marginRight: 8 }} />
              Add a quick question
            </ButtonItem>
          </PanelSectionRow>
        )}
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={busy} onClick={saveDraft}>
            <FaSave style={{ marginRight: 8 }} />
            Save quick questions
          </ButtonItem>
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
            label="Tell the AI the game and device"
            description="Sends the running game's name, your playtime in it, and your device and OS with each question, so answers are about your game, not just the picture."
            checked={draft.include_context}
            onChange={(value) => apply({ include_context: value })}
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

/** Fields shared by OpenAI and llama.cpp: both speak chat completions. */
function OpenAIStyleFields({
  config,
  keyDescription,
  urlLabel,
  urlDescription,
  modelPlaceholder,
  onEdit,
  onApply,
  urlFirst = false,
}: {
  config: OpenAISettings;
  keyDescription: string;
  urlLabel: string;
  urlDescription: string;
  modelPlaceholder: string;
  onEdit: (patch: Partial<OpenAISettings>) => void;
  onApply: (patch: Partial<OpenAISettings>) => void;
  urlFirst?: boolean;
}) {
  const url = (
    <PanelSectionRow>
      <TextField
        label={urlLabel}
        description={urlDescription}
        value={config.base_url}
        onChange={(e) => onEdit({ base_url: e.target.value })}
      />
    </PanelSectionRow>
  );
  return (
    <>
      {urlFirst && url}
      <PanelSectionRow>
        <TextField
          label="API key"
          description={keyDescription}
          bIsPassword
          value={config.api_key}
          onChange={(e) => onEdit({ api_key: e.target.value })}
        />
      </PanelSectionRow>
      <TierModelsEditor
        models={config.models}
        placeholder={modelPlaceholder}
        onPick={(models) => onApply({ models })}
        onType={(models) => onEdit({ models })}
      />
      {!urlFirst && url}
      <PanelSectionRow>
        <SliderField
          label="Max reply tokens"
          value={config.max_tokens}
          min={256}
          max={16384}
          step={256}
          showValue
          onChange={(value) => onEdit({ max_tokens: value })}
        />
      </PanelSectionRow>
    </>
  );
}

/** One quick question: its text, which model level answers it, and remove. */
function QuickQuestionRow({
  index,
  preset,
  models,
  onChange,
  onRemove,
}: {
  index: number;
  preset: QuickQuestion;
  models: TierModels;
  onChange: (next: QuickQuestion) => void;
  onRemove: () => void;
}) {
  return (
    <>
      <PanelSectionRow>
        <TextField
          label={`Question ${index + 1}`}
          value={preset.question}
          onChange={(e) => onChange({ ...preset, question: e.target.value })}
        />
      </PanelSectionRow>
      {/* One control per line: side by side, the labels wrapped into
          "Answere / d by" and "Lo / ok / up" in the narrow side menu. */}
      <PanelSectionRow>
        <DropdownItem
          label="Answered by"
          rgOptions={TIERS.map((tier) => ({
            data: tier,
            label: describeTier(tier, models[tier]),
          }))}
          selectedOption={preset.tier}
          onChange={(option) => onChange({ ...preset, tier: option.data as Tier })}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <Focusable style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <div style={{ flex: 1 }}>
            <ToggleField
              label="Look things up"
              checked={preset.lookup}
              onChange={(value) => onChange({ ...preset, lookup: value })}
            />
          </div>
          <DialogButton
            style={{ minWidth: 0, width: 40, padding: 0 }}
            onClick={onRemove}
          >
            <FaTimes />
          </DialogButton>
        </Focusable>
      </PanelSectionRow>
    </>
  );
}

/** The on-device model: pick from models that suit a handheld, start or stop
 *  the container, and watch a first-time download. */
function LocalModelFields({
  local,
  onPick,
  onEdit,
}: {
  local: LocalSettings;
  onPick: (model: string) => Promise<void> | void;
  onEdit: (patch: Partial<LocalSettings>) => void;
}) {
  const [status, setStatus] = useState<LocalStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [acting, setActing] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setStatus(await api.localStatus());
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    }
  }, []);

  // Poll while the state moves on by itself (download, load), and after the
  // model choice changes.
  useEffect(() => {
    void refresh();
  }, [refresh, local.model]);
  useEffect(() => {
    if (!status || !localIsBusy(status.phase)) return;
    const timer = setTimeout(() => void refresh(), 2000);
    return () => clearTimeout(timer);
  }, [status, refresh]);

  const act = async (work: () => Promise<LocalStatus>) => {
    setActing(true);
    try {
      setStatus(await work());
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setActing(false);
    }
  };

  const catalog = status?.catalog ?? [];
  const selected = catalog.find((m) => m.id === local.model);
  const phase = status?.phase;
  const running = phase !== undefined && !["stopped", "error", "unavailable"].includes(phase);

  return (
    <>
      <PanelSectionRow>
        <DropdownItem
          label="Model"
          description={selected?.notes}
          rgOptions={catalog.map((m) => ({
            data: m.id,
            label: `${m.label} · ~${m.approxGb.toFixed(1)} GB${m.recommended ? " · recommended" : ""}`,
          }))}
          selectedOption={local.model}
          onChange={(option) => void onPick(option.data as string)}
        />
      </PanelSectionRow>

      {status && (
        <PanelSectionRow>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            {localIsBusy(status.phase) && <Spinner style={{ height: 16, flexShrink: 0 }} />}
            <span style={{ color: status.phase === "ready" ? "#8fd18f" : undefined }}>
              {describeLocalStatus(status)}
            </span>
          </div>
        </PanelSectionRow>
      )}
      {(status?.detail || error) && (
        <PanelSectionRow>
          <div style={{ fontSize: 11, opacity: 0.8, whiteSpace: "pre-wrap", color: phase === "error" || error ? "#ff8080" : undefined }}>
            {error ?? status?.detail}
          </div>
        </PanelSectionRow>
      )}

      {phase !== "unavailable" && (
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={acting || !status}
            onClick={() => void act(running ? api.localStop : api.localStart)}
          >
            {running ? <FaStop style={{ marginRight: 8 }} /> : <FaPlay style={{ marginRight: 8 }} />}
            {running ? "Stop (frees memory)" : `Start ${selected?.label ?? "model"}`}
          </ButtonItem>
        </PanelSectionRow>
      )}

      <PanelSectionRow>
        <div style={{ fontSize: 12, opacity: 0.7, lineHeight: 1.4 }}>
          Runs on this handheld in a container (podman). The first start
          downloads llama.cpp and the model, which takes a while; after that it
          starts in seconds. The game slows down while it answers; stop it when
          you are done to free memory. For quicker answers, lower Capture →
          Longest edge to 896.
        </div>
      </PanelSectionRow>

      <PanelSectionRow>
        <SliderField
          label="Max reply tokens"
          value={local.max_tokens}
          min={256}
          max={4096}
          step={256}
          showValue
          onChange={(value) => onEdit({ max_tokens: value })}
        />
      </PanelSectionRow>
    </>
  );
}

/** Game guides, shared by both Claude providers: whether to look things up,
 *  which sites to prefer, and a guide link for the game running now. */
function GameGuideSection({
  settings,
  guides,
  claude,
  onApply,
  onEditSettings,
  onEdit,
  onSave,
  busy,
}: {
  settings: GuidesSettings;
  guides: Record<string, string>;
  claude: boolean;
  onApply: (patch: Partial<GuidesSettings>) => void;
  onEditSettings: (patch: Partial<GuidesSettings>) => void;
  onEdit: (guides: Record<string, string>) => void;
  onSave: () => void;
  busy: boolean;
}) {
  const game = runningGame();
  const key = game
    ? Object.keys(guides).find((name) => name.toLowerCase() === game.name.toLowerCase()) ??
      game.name
    : null;

  return (
    <PanelSection title="Game guides">
      {!claude && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.7 }}>
            Lookups work with Claude and Claude Code; this provider answers from the
            screenshot alone.
          </div>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ToggleField
          label="Look things up"
          description="Let Claude search the web and read walkthroughs and wikis for game-specific answers. Adds some seconds. With the Claude API each search costs about one cent; with Claude Code it uses your subscription."
          checked={settings.enabled}
          onChange={(value) => onApply({ enabled: value })}
        />
      </PanelSectionRow>
      {settings.enabled && (
        <>
          <PanelSectionRow>
            <TextField
              label="Preferred sites"
              description="Separated by commas; subdomains included."
              value={settings.sites.join(", ")}
              onChange={(e) => onEditSettings({ sites: parseSites(e.target.value) })}
            />
          </PanelSectionRow>
          <PanelSectionRow>
            <ToggleField
              label="Only use these sites"
              description="Off: prefer them but read any relevant page (the best walkthrough is often elsewhere). On: never leave them."
              checked={settings.only_these_sites}
              onChange={(value) => onApply({ only_these_sites: value })}
            />
          </PanelSectionRow>
        </>
      )}
      {game && key ? (
        <PanelSectionRow>
          <TextField
            label={`Guide for ${game.name}`}
            description="A walkthrough or wiki link, e.g. https://www.ign.com/wikis/... Claude reads it first."
            value={guides[key] ?? ""}
            onChange={(e) => onEdit({ ...guides, [key]: e.target.value })}
          />
        </PanelSectionRow>
      ) : (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.7 }}>
            Start a game to set its guide link.
          </div>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={onSave}>
          <FaSave style={{ marginRight: 8 }} />
          Save guide settings
        </ButtonItem>
      </PanelSectionRow>
    </PanelSection>
  );
}

/** Claude Code on this device, with your own subscription. */
function ClaudeCodeFields({
  config,
  onPick,
  onEdit,
}: {
  config: ClaudeCodeSettings;
  onPick: (models: TierModels) => void;
  onEdit: (patch: Partial<ClaudeCodeSettings>) => void;
}) {
  const [status, setStatus] = useState<ClaudeCodeStatus | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState(false);

  const check = useCallback(async () => {
    setChecking(true);
    setError(null);
    try {
      setStatus(await api.claudeCodeStatus());
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void check();
  }, [check]);

  // While installing or waiting for sign-in, re-check every few seconds.
  const waiting = Boolean(status?.install.running) || (signingIn && !status?.signedIn);
  useEffect(() => {
    if (!waiting) return;
    const timer = setTimeout(() => void check(), 3000);
    return () => clearTimeout(timer);
  }, [waiting, status, check]);
  useEffect(() => {
    if (status?.signedIn || (status && !status.login.running)) setSigningIn(false);
  }, [status]);

  const install = async () => {
    setError(null);
    try {
      await api.claudeCodeInstall();
      await check();
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    }
  };

  const signIn = async () => {
    setError(null);
    try {
      const job = await api.claudeCodeLogin();
      if (!job.url) {
        setError("Claude Code did not print a sign-in link. Sign in in a terminal: claude auth login");
        return;
      }
      setSigningIn(true);
      // Anthropic's own sign-in page, in Steam's browser on this device.
      Navigation.NavigateToExternalWeb(job.url);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    }
  };

  const summary = (): string => {
    if (!status) return "";
    if (status.install.running) return "Installing Claude Code… (about a minute, no progress shown)";
    if (!status.installed)
      return status.install.ok === false
        ? `Install failed:\n${(status.install.output ?? "").slice(-300)}`
        : "Claude Code is not installed on this device.";
    const who = status.signedIn ? "Signed in" : "Not signed in";
    return `${status.version || "Installed"} · ${who}\n${status.signedIn ? status.auth : ""}`.trim();
  };

  return (
    <>
      <PanelSectionRow>
        <div style={{ fontSize: 12, opacity: 0.75, lineHeight: 1.4 }}>
          Runs Claude Code on this device with your own Claude plan instead of an API
          key. Answers take 20-40 seconds. The plugin never reads your login.
        </div>
      </PanelSectionRow>
      {(status || error) && (
        <PanelSectionRow>
          <div
            style={{
              fontSize: 12,
              whiteSpace: "pre-wrap",
              color: error || !status?.installed || !status?.signedIn ? "#ff8080" : "#8fd18f",
            }}
          >
            {error ?? summary()}
          </div>
        </PanelSectionRow>
      )}
      {status && !status.installed && !status.install.running && (
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={install}>
            <FaPlay style={{ marginRight: 8 }} />
            Install Claude Code
          </ButtonItem>
        </PanelSectionRow>
      )}
      {status?.installed && !status.signedIn && (
        <>
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={signingIn} onClick={signIn}>
              <FaPlay style={{ marginRight: 8 }} />
              Sign in (experimental)
            </ButtonItem>
          </PanelSectionRow>
          <PanelSectionRow>
            <div style={{ fontSize: 11, opacity: 0.75, lineHeight: 1.4 }}>
              Opens Anthropic's sign-in page in Steam's browser. If it finishes by
              itself, this turns green. If the page shows a code to paste instead,
              run claude auth login over SSH or in Desktop Mode and paste it there:
              the plugin does not handle sign-in codes.
            </div>
          </PanelSectionRow>
        </>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={checking} onClick={() => void check()}>
          {checking ? <Spinner style={{ height: 16, marginRight: 8 }} /> : <FaFlask style={{ marginRight: 8 }} />}
          Check Claude Code
        </ButtonItem>
      </PanelSectionRow>
      <TierModelsEditor
        models={config.models}
        choices={["haiku", "sonnet", "opus"]}
        onPick={onPick}
        onType={(models) => onEdit({ models })}
      />
      <PanelSectionRow>
        <SliderField
          label="Max steps per question"
          description="Reads and searches it may do before answering."
          value={config.max_turns}
          min={2}
          max={20}
          step={1}
          showValue
          onChange={(value) => onEdit({ max_turns: value })}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <SliderField
          label="Timeout (seconds)"
          value={config.timeout}
          min={60}
          max={600}
          step={30}
          showValue
          onChange={(value) => onEdit({ timeout: value })}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <TextField
          label="Path to claude (optional)"
          description="Leave empty to find it automatically."
          value={config.path}
          onChange={(e) => onEdit({ path: e.target.value })}
        />
      </PanelSectionRow>
    </>
  );
}
