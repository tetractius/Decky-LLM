import { describe, expect, it } from "vitest";
import {
  compactNumber,
  describeError,
  formatBytes,
  formatUsage,
  looksMasked,
  activeModels,
  describeLocalStatus,
  describeTier,
  localIsBusy,
  parseSites,
  PROVIDER_ORDER,
  sourceLabel,
  sourcesLine,
  providerLabel,
  shortModelName,
  toastPreview,
  toPositiveInt,
  truncate,
} from "./format";

describe("formatBytes", () => {
  it("uses bytes below a kilobyte", () => {
    expect(formatBytes(0)).toBe("0 B");
    expect(formatBytes(999)).toBe("999 B");
  });

  it("switches unit at each thousand", () => {
    expect(formatBytes(1000)).toBe("1.0 KB");
    expect(formatBytes(250_000)).toBe("250.0 KB");
    expect(formatBytes(1_500_000)).toBe("1.5 MB");
  });

  it("does not pretend to know about nonsense input", () => {
    expect(formatBytes(-1)).toBe("-");
    expect(formatBytes(Number.NaN)).toBe("-");
  });
});

describe("formatUsage", () => {
  it("is empty when there is nothing to report", () => {
    expect(formatUsage(null)).toBe("");
    expect(formatUsage({})).toBe("");
    expect(formatUsage({ input_tokens: 0, output_tokens: 0 })).toBe("");
  });

  it("reports both directions", () => {
    expect(formatUsage({ input_tokens: 1834, output_tokens: 210 })).toBe(
      "1.8k in / 210 out",
    );
  });

  it("treats a missing side as zero rather than dropping the line", () => {
    expect(formatUsage({ output_tokens: 42 })).toBe("0 in / 42 out");
  });
});

describe("compactNumber", () => {
  it("rounds small values and abbreviates large ones", () => {
    expect(compactNumber(999)).toBe("999");
    expect(compactNumber(1000)).toBe("1.0k");
    expect(compactNumber(12_345)).toBe("12.3k");
  });
});

describe("describeError", () => {
  it("returns the message alone when there is no detail", () => {
    expect(describeError({ message: "Nope." })).toBe("Nope.");
    expect(describeError({ message: "Nope.", detail: null })).toBe("Nope.");
  });

  it("appends a distinct detail", () => {
    expect(describeError({ message: "Rate limited.", detail: "retry in 5s" })).toBe(
      "Rate limited. (retry in 5s)",
    );
  });

  it("does not repeat a detail identical to the message", () => {
    expect(describeError({ message: "Boom", detail: "Boom" })).toBe("Boom");
  });

  it("has a fallback for an empty error", () => {
    expect(describeError({})).toBe("Something went wrong.");
  });
});

describe("truncate", () => {
  it("leaves short strings alone", () => {
    expect(truncate("abc", 10)).toBe("abc");
    expect(truncate("abcde", 5)).toBe("abcde");
  });

  it("ellipsizes at the limit", () => {
    expect(truncate("abcdef", 5)).toBe("abcd…");
    expect(truncate("abcdef", 5)).toHaveLength(5);
  });
});

describe("looksMasked", () => {
  it("recognises the backend's mask format", () => {
    expect(looksMasked("****abcd")).toBe(true);
    expect(looksMasked("****")).toBe(true);
  });

  it("does not flag a real key or an empty field", () => {
    expect(looksMasked("")).toBe(false);
    expect(looksMasked("sk-ant-api03-realkey")).toBe(false);
  });
});

describe("toPositiveInt", () => {
  it("parses valid input", () => {
    expect(toPositiveInt("42", 7)).toBe(42);
    expect(toPositiveInt("  8 ", 7)).toBe(8);
  });

  it("falls back on anything unusable", () => {
    expect(toPositiveInt("", 7)).toBe(7);
    expect(toPositiveInt("0", 7)).toBe(7);
    expect(toPositiveInt("-3", 7)).toBe(7);
    expect(toPositiveInt("banana", 7)).toBe(7);
  });
});

describe("providerLabel", () => {
  it("names the providers we know", () => {
    expect(providerLabel("anthropic")).toBe("Claude (Anthropic)");
    expect(providerLabel("llamacpp")).toBe("llama.cpp (self-hosted)");
    expect(providerLabel("local")).toBe("On this device (llama.cpp)");
    expect(providerLabel("ollama")).toBe("Ollama (self-hosted)");
  });

  it("passes through anything else unchanged", () => {
    expect(providerLabel("mystery")).toBe("mystery");
  });
});

describe("toastPreview", () => {
  it("flattens Markdown and whitespace into one line", () => {
    expect(toastPreview("## Boss\n\n**Malenia** -- dodge   the\nwaterfowl")).toBe(
      "Boss Malenia -- dodge the waterfowl",
    );
  });

  it("cuts long replies with an ellipsis", () => {
    const preview = toastPreview("word ".repeat(100), 40);
    expect(preview.length).toBe(40);
    expect(preview.endsWith("…")).toBe(true);
  });

  it("says so when the reply is empty", () => {
    expect(toastPreview("   ")).toBe("(empty reply)");
  });
});

describe("shortModelName", () => {
  it("turns Claude IDs into names", () => {
    expect(shortModelName("claude-haiku-5-5")).toBe("Haiku 5.5");
    expect(shortModelName("claude-opus-5")).toBe("Opus 5");
  });

  it("leaves other models alone", () => {
    expect(shortModelName("gpt-5-mini")).toBe("gpt-5-mini");
    expect(shortModelName("llama3.2-vision")).toBe("llama3.2-vision");
  });

  it("says the server picks when no model is set", () => {
    expect(shortModelName("  ")).toBe("server default");
  });
});

describe("describeTier", () => {
  it("pairs the level with the model", () => {
    expect(describeTier("fast", "claude-haiku-5-5")).toBe("Fast · Haiku 5.5");
    expect(describeTier("best", "")).toBe("Best · server default");
  });
});

describe("activeModels", () => {
  const base = {
    local: { model: "gemma-4-e4b", port: 8181, image: "i", context: 8192, max_tokens: 1024 },
    anthropic: { models: { fast: "claude-haiku-5-5", balanced: "claude-sonnet-5-5", best: "claude-opus-5-5" } },
  };

  it("uses the provider's own levels", () => {
    expect(activeModels({ ...base, provider: "anthropic" }).fast).toBe("claude-haiku-5-5");
  });

  it("puts the one on-device model on every level, by name", () => {
    expect(activeModels({ ...base, provider: "local", _local_label: "Gemma 4 E4B" })).toEqual({
      fast: "Gemma 4 E4B",
      balanced: "Gemma 4 E4B",
      best: "Gemma 4 E4B",
    });
  });

  it("falls back to the id without a name", () => {
    expect(activeModels({ ...base, provider: "local" }).best).toBe("gemma-4-e4b");
  });
});

describe("describeLocalStatus", () => {
  const status = { label: "Gemma 4 E4B", approxGb: 4.5, downloadedBytes: 1_234_000_000 };

  it("shows download progress", () => {
    expect(describeLocalStatus({ ...status, phase: "downloading" })).toBe(
      "Downloading Gemma 4 E4B: 1.2 of ~4.5 GB",
    );
  });

  it("names the model when ready", () => {
    expect(describeLocalStatus({ ...status, phase: "ready" })).toBe("Ready: Gemma 4 E4B");
  });

  it("knows which phases move on by themselves", () => {
    expect(localIsBusy("downloading")).toBe(true);
    expect(localIsBusy("ready")).toBe(false);
    expect(localIsBusy("error")).toBe(false);
  });
});

describe("sources", () => {
  it("labels a source by its site", () => {
    expect(sourceLabel("https://www.ign.com/wikis/control-resonant/Theater")).toBe("ign.com");
    expect(sourceLabel("https://control.fandom.com/wiki/Boss")).toBe("control.fandom.com");
  });

  it("lists each site once", () => {
    expect(
      sourcesLine([
        { url: "https://www.ign.com/wikis/a" },
        { url: "https://www.ign.com/wikis/b" },
        { url: "https://control.fandom.com/wiki/c" },
      ]),
    ).toBe("ign.com · control.fandom.com");
    expect(sourcesLine(undefined)).toBe("");
  });

  it("parses typed site lists forgivingly", () => {
    expect(parseSites("ign.com, https://www.Fandom.com/wiki ,game8.co")).toEqual([
      "ign.com",
      "www.fandom.com",
      "game8.co",
    ]);
  });
});

describe("PROVIDER_ORDER", () => {
  // Regression: the Settings dropdown missed Claude Code and the on-device
  // model in 0.1.2.
  it("lists every provider the backend supports, once", () => {
    expect([...PROVIDER_ORDER].sort()).toEqual(
      ["anthropic", "claudecode", "llamacpp", "local", "ollama", "openai"].sort(),
    );
    for (const name of PROVIDER_ORDER) expect(providerLabel(name)).not.toBe(name);
  });
});

describe("toastPreview links", () => {
  it("keeps only a link's text", () => {
    expect(toastPreview("See [powerpyx.com](https://www.powerpyx.com/x/) for **all six**.")).toBe(
      "See powerpyx.com for all six.",
    );
  });
});
