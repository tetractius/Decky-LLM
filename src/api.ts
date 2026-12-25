/** Typed wrappers around the Python backend's callables.
 *
 * The backend never rejects -- it resolves to an `Envelope`. `unwrap` turns a
 * failed envelope into a thrown `ApiError` so callers can use plain
 * try/catch instead of checking `ok` at every site.
 */

import { callable } from "@decky/api";
import type {
  AskResult,
  BackendError,
  CaptureDiagnostics,
  Envelope,
  HistoryState,
  LocalStatus,
  PluginSettings,
  Screenshot,
  ClaudeCodeJob,
  ClaudeCodeStatus,
  GameInfo,
  SettingsPatch,
  Tier,
  Turn,
} from "./types";

export class ApiError extends Error {
  readonly code: string;
  readonly detail: string | null;
  readonly status: number | null;
  readonly retryable: boolean;

  constructor(error: BackendError) {
    super(error.message);
    this.name = "ApiError";
    this.code = error.code;
    this.detail = error.detail ?? null;
    this.status = error.status ?? null;
    this.retryable = Boolean(error.retryable);
  }
}

async function unwrap<T>(promise: Promise<Envelope<T>>): Promise<T> {
  const envelope = await promise;
  if (!envelope || typeof envelope !== "object") {
    throw new ApiError({
      code: "internal",
      message: "The plugin backend returned nothing. Check the Decky logs.",
    });
  }
  if (!envelope.ok) throw new ApiError(envelope.error);
  return envelope.data;
}

// -- raw callables (names must match the Python method names) --------------

const _getSettings = callable<[], Envelope<PluginSettings>>("get_settings");
const _updateSettings = callable<[patch: SettingsPatch], Envelope<PluginSettings>>(
  "update_settings",
);
const _resetSettings = callable<[], Envelope<PluginSettings>>("reset_settings");
const _takeScreenshot = callable<[], Envelope<Screenshot>>("take_screenshot");
const _captureDiagnostics = callable<[], Envelope<CaptureDiagnostics>>(
  "capture_diagnostics",
);
const _ask = callable<
  [question: string, tier: Tier | null, game: GameInfo | null, lookup: boolean | null],
  Envelope<AskResult>
>("ask");
const _captureAndAsk = callable<
  [question: string, tier: Tier | null, game: GameInfo | null, lookup: boolean | null],
  Envelope<AskResult>
>("capture_and_ask");
const _claudeCodeStatus = callable<[], Envelope<ClaudeCodeStatus>>("claude_code_status");
const _claudeCodeInstall = callable<[], Envelope<ClaudeCodeJob>>("claude_code_install");
const _claudeCodeLogin = callable<[], Envelope<ClaudeCodeJob>>("claude_code_login");
const _claudeCodeLoginCancel = callable<[], Envelope<ClaudeCodeJob>>(
  "claude_code_login_cancel",
);
const _getHistory = callable<[], Envelope<HistoryState>>("get_history");
const _resetChat = callable<[], Envelope<{ history: Turn[] }>>("reset_chat");
const _testProvider = callable<
  [tier: Tier | null],
  Envelope<{ provider: string; model: string; reply: string }>
>("test_provider");
const _localStatus = callable<[], Envelope<LocalStatus>>("local_status");
const _localStart = callable<[], Envelope<LocalStatus>>("local_start");
const _localStop = callable<[], Envelope<LocalStatus>>("local_stop");
const _listOllamaModels = callable<[], Envelope<{ models: string[] }>>(
  "list_ollama_models",
);

// -- public API -------------------------------------------------------------

export const api = {
  getSettings: () => unwrap(_getSettings()),
  updateSettings: (patch: SettingsPatch) => unwrap(_updateSettings(patch)),
  resetSettings: () => unwrap(_resetSettings()),
  takeScreenshot: () => unwrap(_takeScreenshot()),
  captureDiagnostics: () => unwrap(_captureDiagnostics()),
  /** `tier` omitted means the typed-question level from settings. `game` is
   *  the running game, sent as context. */
  ask: (question: string, tier?: Tier, game?: GameInfo | null) =>
    unwrap(_ask(question, tier ?? null, game ?? null, null)),
  /** `lookup: false` skips guide lookups for this question. */
  captureAndAsk: (question: string, tier?: Tier, game?: GameInfo | null, lookup?: boolean) =>
    unwrap(_captureAndAsk(question, tier ?? null, game ?? null, lookup ?? null)),
  claudeCodeStatus: () => unwrap(_claudeCodeStatus()),
  claudeCodeInstall: () => unwrap(_claudeCodeInstall()),
  claudeCodeLogin: () => unwrap(_claudeCodeLogin()),
  claudeCodeLoginCancel: () => unwrap(_claudeCodeLoginCancel()),
  getHistory: () => unwrap(_getHistory()),
  resetChat: () => unwrap(_resetChat()),
  testProvider: (tier?: Tier) => unwrap(_testProvider(tier ?? null)),
  listOllamaModels: () => unwrap(_listOllamaModels()),
  localStatus: () => unwrap(_localStatus()),
  localStart: () => unwrap(_localStart()),
  localStop: () => unwrap(_localStop()),
};
