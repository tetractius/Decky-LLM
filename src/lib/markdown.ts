/** A tiny Markdown subset for answers on a handheld screen.
 *
 * Models answer in Markdown; shown raw, `**Unsupervised Science**` and
 * `[powerpyx.com](https://...)` clutter a small screen (seen on a ROG Ally X).
 * This handles what answers actually use -- bold, italic, inline code, links,
 * headings, bullets -- and leaves anything else as plain text. Pure, so it is
 * unit-tested without React or the Steam client.
 */

export type Inline =
  | { kind: "text"; text: string }
  | { kind: "bold"; text: string }
  | { kind: "italic"; text: string }
  | { kind: "code"; text: string }
  | { kind: "link"; text: string; url: string };

export type Block =
  | { kind: "paragraph"; inlines: Inline[] }
  | { kind: "heading"; inlines: Inline[] }
  | { kind: "bullet"; inlines: Inline[] }
  | { kind: "blank" };

// Order matters: links and code first, so their insides aren't re-parsed.
const INLINE = new RegExp(
  [
    String.raw`\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)`, // [text](url)
    "`([^`\\n]+)`", // `code`
    String.raw`\*\*([^*\n]+)\*\*`, // **bold**
    String.raw`__([^_\n]+)__`, // __bold__
    String.raw`(?<![\w*])\*([^*\n]+)\*(?![\w*])`, // *italic*
    String.raw`(?<![\w_])_([^_\n]+)_(?![\w_])`, // _italic_
  ].join("|"),
  "g",
);

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let last = 0;
  for (const match of text.matchAll(INLINE)) {
    const start = match.index ?? 0;
    if (start > last) out.push({ kind: "text", text: text.slice(last, start) });
    const [, linkText, url, code, bold, bold2, italic, italic2] = match;
    if (url) out.push({ kind: "link", text: linkText, url });
    else if (code) out.push({ kind: "code", text: code });
    else if (bold || bold2) out.push({ kind: "bold", text: bold || bold2 });
    else out.push({ kind: "italic", text: italic || italic2 });
    last = start + match[0].length;
  }
  if (last < text.length) out.push({ kind: "text", text: text.slice(last) });
  return out;
}

export function parseMarkdown(text: string): Block[] {
  return text.split("\n").map((line): Block => {
    if (!line.trim()) return { kind: "blank" };
    const heading = /^\s{0,3}#{1,6}\s+(.*)$/.exec(line);
    if (heading) return { kind: "heading", inlines: parseInline(heading[1]) };
    const bullet = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(line);
    if (bullet) return { kind: "bullet", inlines: parseInline(bullet[1]) };
    return { kind: "paragraph", inlines: parseInline(line) };
  });
}

/** Plain text for places that can't show formatting (notifications). */
export function stripMarkdown(text: string): string {
  return parseMarkdown(text)
    .map((block) =>
      block.kind === "blank"
        ? ""
        : (block.kind === "bullet" ? "• " : "") +
          block.inlines.map((inline) => inline.text).join(""),
    )
    .join("\n");
}
