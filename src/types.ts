/** Shapes shared between the Python backend and the React frontend.
 *
 * These mirror `py_modules/decky_llm/`. When you change a backend payload,
 * change it here too -- there is no codegen keeping them in sync.
 */

export type ProviderName =
  | "anthropic"
  | "claudecode"
  | "openai"
  | "llamacpp"
  | "local"
  | "ollama";

/** Model levels. Each provider maps every level to one of its models. */
export type Tier = "fast" | "balanced" | "best";
export const TIERS: Tier[] = ["fast", "balanced", "best"];
export type TierModels = Record<Tier, string>;

/** The running game, sent with each question as context. */
export interface GameInfo {
  name: string;
  appid: number | null;
  playtimeMinutes: number | null;
  /** False for a non-Steam game added to the library. */
  steam: boolean;
}

export interface QuickQuestion {
  question: string;
  tier: Tier;
  /** Look things up in game guides for this question (Claude providers). */
  lookup: boolean;
}

/** Looking things up in game guides, shared by both Claude providers. */
export interface GuidesSettings {
  enabled: boolean;
  sites: string[];
  only_these_sites: boolean;
  max_searches: number;
  max_fetches: number;
}

/** Claude Code on this device, with your own subscription. */
export interface ClaudeCodeSettings {
  path: string;
  models: TierModels;
  max_turns: number;
  timeout: number;
}

export interface ClaudeCodeJob {
  running: boolean;
  ok: boolean | null;
  output?: string;
  url?: string | null;
}

export interface ClaudeCodeStatus {
  installed: boolean;
  path: string | null;
  version: string;
  signedIn: boolean;
  auth: string;
  detail: string | null;
  install: ClaudeCodeJob;
  login: ClaudeCodeJob;
}

export type CaptureStrategy =
  | "auto"
  | "gamescopectl"
  | "gamescope-atom"
  | "grim"
  | "spectacle"
  | "import";

/** Every backend method resolves to this envelope; it never rejects. */
export type Envelope<T> =
  | { ok: true; data: T }
  | { ok: false; error: BackendError };

export interface BackendError {
  code: string;
  message: string;
  detail?: string | null;
  status?: number | null;
  retryable?: boolean;
}

export interface AnthropicSettings {
  api_key: string;
  base_url: string;
  models: TierModels;
  max_tokens: number;
  thinking: boolean;
  effort: "low" | "medium" | "high" | "xhigh" | "max";
  server_side_fallbacks: boolean;
}

/** OpenAI, llama.cpp and Ollama all share this shape. */
export interface OpenAISettings {
  api_key: string;
  base_url: string;
  models: TierModels;
  max_tokens: number;
}

export type LlamaCppSettings = OpenAISettings;
export type OllamaSettings = OpenAISettings;

/** The on-device model: one catalog model serves every level. */
export interface LocalSettings {
  model: string;
  port: number;
  image: string;
  context: number;
  max_tokens: number;
}

export interface LocalModel {
  id: string;
  label: string;
  approxGb: number;
  notes: string;
  recommended: boolean;
}

export type LocalPhase =
  | "unavailable"
  | "stopped"
  | "pulling"
  | "starting"
  | "downloading"
  | "loading"
  | "ready"
  | "error";

export interface LocalStatus {
  phase: LocalPhase;
  model: string;
  label: string;
  approxGb: number;
  downloadedBytes: number;
  cached: boolean;
  detail: string | null;
  catalog: LocalModel[];
}

export interface CaptureSettings {
  strategy: CaptureStrategy;
  max_edge: number;
  format: "png" | "jpeg";
  jpeg_quality: number;
  display: string;
  wayland_display: string;
}

export interface PluginSettings {
  provider: ProviderName;
  system_prompt: string;
  /** The level typed questions and follow-ups use. */
  chat_tier: Tier;
  /** Send the running game, playtime, device and OS with each question. */
  include_context: boolean;
  /** A guide link per game, keyed by the name Steam reports. */
  game_guides: Record<string, string>;
  guides: GuidesSettings;
  claudecode: ClaudeCodeSettings;
  history_limit: number;
  resend_image_each_turn: boolean;
  request_timeout: number;
  /** One-press buttons: each captures the frame and asks on its own level. */
  quick_questions: QuickQuestion[];
  /** Close the quick-access menu before a one-press capture. */
  quick_close_menu: boolean;
  anthropic: AnthropicSettings;
  openai: OpenAISettings;
  llamacpp: LlamaCppSettings;
  local: LocalSettings;
  ollama: OllamaSettings;
  capture: CaptureSettings;
  /** Display name of the on-device model. Read-only, backend-computed. */
  _local_label: string;
  /** Which providers currently hold credentials. Read-only, backend-computed. */
  _configured: Record<ProviderName, boolean>;
}

/** A deep-partial patch sent to `update_settings`. */
export type SettingsPatch = {
  [K in keyof PluginSettings]?: PluginSettings[K] extends object
    ? Partial<PluginSettings[K]>
    : PluginSettings[K];
};

export interface Turn {
  role: "user" | "assistant";
  text: string;
  hasImage: boolean;
  createdAt: number;
  /** The model that wrote an assistant turn; empty for the user's turns. */
  model: string;
  /** The game a user turn was asked about; empty when unknown. */
  game: string;
  /** Guide pages an answer drew on. */
  sources?: Source[];
}

export interface Source {
  url: string;
  title: string;
}

export interface Screenshot {
  path: string;
  strategy: string;
  sizeBytes: number;
  mediaType: string;
  /** A small `data:` URL for the preview, or null when no converter exists. */
  preview: string | null;
  notes: string[];
}

export interface Usage {
  input_tokens?: number;
  output_tokens?: number;
  cache_read_input_tokens?: number;
  cache_creation_input_tokens?: number;
}

export interface AskResult {
  reply: string;
  model: string;
  tier: Tier;
  provider: string;
  stopReason: string;
  sources?: Source[];
  usage: Usage;
  history: Turn[];
  /** Present only for `capture_and_ask`. */
  screenshot?: Screenshot;
}

export interface HistoryState {
  history: Turn[];
  hasScreenshot: boolean;
  /** The question being answered right now, or null when idle. */
  pending: string | null;
}

export interface CaptureDiagnostics {
  display: string | null;
  wayland_display: string | null;
  xdg_runtime_dir: string | null;
  x_displays: string[];
  gamescope_display: string | null;
  binaries: Record<string, boolean>;
  converter: string;
}
