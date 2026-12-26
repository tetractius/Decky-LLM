/** Pure presentation helpers.
 *
 * Everything here is deliberately free of React and of `@decky/*` imports so
 * it can be unit-tested with plain vitest -- no Steam client globals needed.
 * See docs/TESTING.md for why the components themselves are not unit-tested.
 */

import { stripMarkdown } from "./markdown";
import type {
  LocalStatus,
  PluginSettings,
  ProviderName,
  Tier,
  TierModels,
  Usage,
} from "../types";

const PROVIDER_LABELS: Record<ProviderName, string> = {
  anthropic: "Claude (Anthropic)",
  claudecode: "Claude Code (your subscription)",
  openai: "OpenAI",
  llamacpp: "llama.cpp (self-hosted)",
  local: "On this device (llama.cpp)",
  ollama: "Ollama (self-hosted)",
};

const TIER_LABELS: Record<Tier, string> = {
  fast: "Fast",
  balanced: "Balanced",
  best: "Best",
};

export function tierLabel(tier: string): string {
  return TIER_LABELS[tier as Tier] ?? tier;
}

/** Claude IDs read better as names: `claude-haiku-5-5` -> `Haiku 5.5`.
 *  Anything else is returned as-is; an empty name means the server picks. */
export function shortModelName(model: string): string {
  const trimmed = model.trim();
  if (!trimmed) return "server default";
  const claude = /^claude-([a-z]+)-(\d+)(?:-(\d+))?$/.exec(trimmed);
  if (!claude) return trimmed;
  const [, family, major, minor] = claude;
  const name = family.charAt(0).toUpperCase() + family.slice(1);
  return minor ? `${name} ${major}.${minor}` : `${name} ${major}`;
}

/** Which model each level uses for the active provider. The on-device
 *  provider runs one model, so every level shows its name. */
export function activeModels(
  settings: Pick<PluginSettings, "provider" | "local"> &
    Partial<Pick<PluginSettings, "_local_label">> & {
      [K in Exclude<ProviderName, "local">]?: { models: TierModels };
    },
): TierModels {
  if (settings.provider === "local") {
    const name = settings._local_label || settings.local.model;
    return { fast: name, balanced: name, best: name };
  }
  return settings[settings.provider]?.models ?? { fast: "", balanced: "", best: "" };
}

/** Status line for the on-device model, e.g. `Downloading: 1.2 of ~4.5 GB`. */
export function describeLocalStatus(status: Pick<
  LocalStatus,
  "phase" | "label" | "approxGb" | "downloadedBytes"
>): string {
  const gb = (status.downloadedBytes / 1e9).toFixed(1);
  switch (status.phase) {
    case "unavailable":
      return "Not available on this device";
    case "stopped":
      return "Stopped";
    case "pulling":
      return "Setting up: downloading llama.cpp…";
    case "starting":
      return `Starting ${status.label}…`;
    case "downloading":
      return `Downloading ${status.label}: ${gb} of ~${status.approxGb.toFixed(1)} GB`;
    case "loading":
      return `Loading ${status.label} into memory…`;
    case "ready":
      return `Ready: ${status.label}`;
    case "error":
      return "Could not start";
    default:
      return status.phase;
  }
}

/** True while the status will change by itself, so the panel should poll. */
export function localIsBusy(phase: string): boolean {
  return ["pulling", "starting", "downloading", "loading"].includes(phase);
}

/** Where a source came from, short: `https://www.ign.com/wikis/x` -> `ign.com`. */
export function sourceLabel(url: string): string {
  const match = /^https?:\/\/([^/?#]+)/i.exec(url.trim());
  if (!match) return url;
  return match[1].toLowerCase().replace(/^www\./, "");
}

/** The distinct sites behind an answer, e.g. `ign.com · control.fandom.com`. */
export function sourcesLine(sources: { url: string }[] | undefined): string {
  const sites = Array.from(new Set((sources ?? []).map((s) => sourceLabel(s.url))));
  return sites.join(" · ");
}

/** Parse a comma- or space-separated list of sites into hostnames. */
export function parseSites(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((site) => site.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/\/.*$/, ""))
    .filter(Boolean);
}

/** `Fast · Haiku 5.5`, for dropdowns and button captions. */
export function describeTier(tier: string, model: string): string {
  return `${tierLabel(tier)} · ${shortModelName(model)}`;
}

/** Every provider, in the order the Settings dropdown lists them. The labels
 *  above are typed `Record<ProviderName, string>`, so a new provider must get
 *  a label; the test checks this list covers every labelled provider. */
export const PROVIDER_ORDER: ProviderName[] = [
  "anthropic",
  "claudecode",
  "openai",
  "llamacpp",
  "ollama",
  "local",
];

export function providerLabel(name: string): string {
  return PROVIDER_LABELS[name as ProviderName] ?? name;
}

/** Human-readable byte count. Uses KB/MB, not KiB/MiB, to match what users expect. */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "-";
  if (bytes < 1000) return `${bytes} B`;
  if (bytes < 1000 * 1000) return `${(bytes / 1000).toFixed(1)} KB`;
  return `${(bytes / 1000 / 1000).toFixed(1)} MB`;
}

/** Compact token counter, e.g. `1.2k in / 340 out`. Empty when unknown. */
export function formatUsage(usage: Usage | undefined | null): string {
  if (!usage) return "";
  const input = usage.input_tokens ?? 0;
  const output = usage.output_tokens ?? 0;
  if (!input && !output) return "";
  return `${compactNumber(input)} in / ${compactNumber(output)} out`;
}

export function compactNumber(value: number): string {
  if (!Number.isFinite(value)) return "0";
  if (Math.abs(value) < 1000) return String(Math.round(value));
  return `${(value / 1000).toFixed(1)}k`;
}

/** Collapse a backend error into one line, keeping the detail when it adds something. */
export function describeError(error: {
  message?: string;
  detail?: string | null;
}): string {
  const message = (error.message ?? "Something went wrong.").trim();
  const detail = (error.detail ?? "").trim();
  if (!detail || detail === message) return message;
  return `${message} (${truncate(detail, 180)})`;
}

/** A reply squeezed into a toast: whitespace collapsed, Markdown emphasis
 *  and heading markers dropped, cut to `max` characters. */
export function toastPreview(reply: string, max = 140): string {
  // Links keep only their text: a notification can't open them.
  const flat = stripMarkdown(reply).replace(/\s+/g, " ").trim();
  return flat ? truncate(flat, max) : "(empty reply)";
}

export function truncate(text: string, max: number): string {
  if (max <= 1) return text.slice(0, Math.max(0, max));
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}

/**
 * True when `value` looks like the masked form the backend hands out
 * (all asterisks except the last few characters).
 *
 * The UI uses this to avoid sending a mask back as if it were a new key.
 */
export function looksMasked(value: string): boolean {
  return value.length > 0 && /^\*+.{0,4}$/.test(value);
}

/** Parse user input into a positive integer, falling back when it is nonsense. */
export function toPositiveInt(raw: string, fallback: number): number {
  const parsed = Number.parseInt(raw.trim(), 10);
  if (!Number.isFinite(parsed) || parsed <= 0) return fallback;
  return parsed;
}

/** `hh:mm` for a POSIX timestamp in seconds. */
export function formatTime(epochSeconds: number): string {
  const date = new Date(epochSeconds * 1000);
  if (Number.isNaN(date.getTime())) return "";
  const hours = String(date.getHours()).padStart(2, "0");
  const minutes = String(date.getMinutes()).padStart(2, "0");
  return `${hours}:${minutes}`;
}
