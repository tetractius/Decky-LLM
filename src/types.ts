/** Shapes shared between the Python backend and the React frontend.
 *
 * These mirror `py_modules/decky_llm/`. When you change a backend payload,
 * change it here too -- there is no codegen keeping them in sync.
 */

export type ProviderName = "anthropic" | "openai" | "ollama";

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
  model: string;
  max_tokens: number;
  thinking: boolean;
  effort: "low" | "medium" | "high" | "xhigh" | "max";
  server_side_fallbacks: boolean;
}

export interface OpenAISettings {
  api_key: string;
  base_url: string;
  model: string;
  max_tokens: number;
}

export interface OllamaSettings {
  api_key: string;
  base_url: string;
  model: string;
  max_tokens: number;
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
  history_limit: number;
  resend_image_each_turn: boolean;
  request_timeout: number;
  /** One-press buttons: each captures the frame and asks this question. */
  quick_questions: string[];
  /** Close the quick-access menu before a one-press capture. */
  quick_close_menu: boolean;
  anthropic: AnthropicSettings;
  openai: OpenAISettings;
  ollama: OllamaSettings;
  capture: CaptureSettings;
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
  provider: string;
  stopReason: string;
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
