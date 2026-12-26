import { Navigation } from "@decky/ui";
import type { ReactNode } from "react";

import { formatTime, shortModelName, sourcesLine } from "../lib/format";
import { type Inline, parseMarkdown } from "../lib/markdown";
import type { Turn } from "../types";

interface Props {
  turns: Turn[];
  /** Tighter spacing and smaller type, for the narrow quick-access panel. */
  compact?: boolean;
}

/** Renders a conversation as plain text bubbles.
 *
 * Deliberately not a Markdown renderer: pulling a Markdown library into a
 * plugin bundle for text read on a 7" screen is not worth the bytes, and
 * `white-space: pre-wrap` already preserves the list and code layout models
 * produce.
 */
export function Transcript({ turns, compact = false }: Props) {
  if (turns.length === 0) {
    return (
      <div style={{ opacity: 0.6, fontSize: compact ? 12 : 14 }}>
        Nothing here yet.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: compact ? 8 : 14 }}>
      {turns.map((turn, index) => {
        const mine = turn.role === "user";
        return (
          <div
            key={`${turn.createdAt}-${index}`}
            style={{
              padding: compact ? "6px 8px" : "10px 12px",
              borderRadius: 6,
              background: mine ? "rgba(255,255,255,0.06)" : "rgba(103,166,255,0.10)",
              borderLeft: `3px solid ${mine ? "#7d8590" : "#67a6ff"}`,
            }}
          >
            <div
              style={{
                fontSize: compact ? 10 : 11,
                textTransform: "uppercase",
                letterSpacing: 0.5,
                opacity: 0.6,
                marginBottom: 4,
              }}
            >
              {mine ? "You" : "Assistant"}
              {mine && turn.game ? ` · ${turn.game}` : ""}
              {!mine && turn.model ? ` · ${shortModelName(turn.model)}` : ""}
              {turn.hasImage ? " · screenshot attached" : ""}
              {turn.createdAt ? ` · ${formatTime(turn.createdAt)}` : ""}
            </div>
            <div
              style={{
                fontSize: compact ? 13 : 15,
                lineHeight: 1.45,
                whiteSpace: "pre-wrap",
                wordBreak: "break-word",
              }}
            >
              {mine ? turn.text : <Formatted text={turn.text} />}
            </div>
            {!mine && sourcesLine(turn.sources) && (
              <div style={{ fontSize: compact ? 10 : 11, opacity: 0.6, marginTop: 4 }}>
                Sources: {sourcesLine(turn.sources)}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** An answer's Markdown, drawn: bold, italic, code, headings, bullets, and
 *  links that show only their text and open in Steam's browser when tapped. */
function Formatted({ text }: { text: string }) {
  return (
    <>
      {parseMarkdown(text).map((block, index) => {
        if (block.kind === "blank") return <div key={index} style={{ height: "0.6em" }} />;
        const content = block.inlines.map(renderInline);
        if (block.kind === "heading")
          return (
            <div key={index} style={{ fontWeight: 700, marginTop: 4 }}>
              {content}
            </div>
          );
        if (block.kind === "bullet")
          return (
            <div key={index} style={{ display: "flex", gap: 6, paddingLeft: 4 }}>
              <span style={{ opacity: 0.7 }}>•</span>
              <span>{content}</span>
            </div>
          );
        return <div key={index}>{content}</div>;
      })}
    </>
  );
}

function renderInline(inline: Inline, index: number): ReactNode {
  switch (inline.kind) {
    case "bold":
      return <strong key={index}>{inline.text}</strong>;
    case "italic":
      return <em key={index}>{inline.text}</em>;
    case "code":
      return (
        <code
          key={index}
          style={{ background: "rgba(255,255,255,0.08)", borderRadius: 3, padding: "0 3px" }}
        >
          {inline.text}
        </code>
      );
    case "link":
      return (
        <span
          key={index}
          role="link"
          style={{ color: "#67a6ff", textDecoration: "underline", cursor: "pointer" }}
          onClick={() => Navigation.NavigateToExternalWeb(inline.url)}
        >
          {inline.text}
        </span>
      );
    default:
      return <span key={index}>{inline.text}</span>;
  }
}
