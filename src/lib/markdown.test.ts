import { describe, expect, it } from "vitest";

import { parseInline, parseMarkdown, stripMarkdown } from "./markdown";

// The answer seen on the ROG Ally X, shortened.
const ANSWER = [
  "For the side quest **Unsupervised Science**. This is a **Soda Dispenser** room:",
  "",
  "- Use the switch (the **LB** prompt beside you).",
  "- Put all five machines in the `yellow` squares.",
  "",
  "Sources: [powerpyx.com](https://www.powerpyx.com/control-resonant-walkthrough/), [allthings.how](https://allthings.how/x/)",
].join("\n");

describe("parseInline", () => {
  it("finds bold, code and links", () => {
    expect(parseInline("a **b** `c` [d](https://e.com/f) g")).toEqual([
      { kind: "text", text: "a " },
      { kind: "bold", text: "b" },
      { kind: "text", text: " " },
      { kind: "code", text: "c" },
      { kind: "text", text: " " },
      { kind: "link", text: "d", url: "https://e.com/f" },
      { kind: "text", text: " g" },
    ]);
  });

  it("reads italic with stars or underscores, but not inside words", () => {
    expect(parseInline("an *odd* one")[1]).toEqual({ kind: "italic", text: "odd" });
    expect(parseInline("_quiet_ room")[0]).toEqual({ kind: "italic", text: "quiet" });
    expect(parseInline("snake_case_name stays")).toEqual([
      { kind: "text", text: "snake_case_name stays" },
    ]);
  });

  it("leaves stray markers and non-web links alone", () => {
    expect(parseInline("5 * 3 = 15")).toEqual([{ kind: "text", text: "5 * 3 = 15" }]);
    expect(parseInline("[x](javascript:alert(1))")).toEqual([
      { kind: "text", text: "[x](javascript:alert(1))" },
    ]);
  });
});

describe("parseMarkdown", () => {
  it("splits an answer into paragraphs, bullets and blanks", () => {
    const blocks = parseMarkdown(ANSWER);
    expect(blocks.map((b) => b.kind)).toEqual([
      "paragraph",
      "blank",
      "bullet",
      "bullet",
      "blank",
      "paragraph",
    ]);
    const sources = blocks[5];
    expect(sources.kind === "paragraph" && sources.inlines.filter((i) => i.kind === "link")).toEqual([
      { kind: "link", text: "powerpyx.com", url: "https://www.powerpyx.com/control-resonant-walkthrough/" },
      { kind: "link", text: "allthings.how", url: "https://allthings.how/x/" },
    ]);
  });

  it("turns headings and numbered lists into blocks", () => {
    expect(parseMarkdown("## Next steps")[0]).toEqual({
      kind: "heading",
      inlines: [{ kind: "text", text: "Next steps" }],
    });
    expect(parseMarkdown("2. Roll toward it")[0].kind).toBe("bullet");
  });
});

describe("stripMarkdown", () => {
  it("leaves readable plain text for notifications", () => {
    expect(stripMarkdown(ANSWER)).toBe(
      [
        "For the side quest Unsupervised Science. This is a Soda Dispenser room:",
        "",
        "• Use the switch (the LB prompt beside you).",
        "• Put all five machines in the yellow squares.",
        "",
        "Sources: powerpyx.com, allthings.how",
      ].join("\n"),
    );
  });
});
