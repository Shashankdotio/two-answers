"use client";

import { useMemo, type ReactNode } from "react";
import CodeMirror, { EditorView } from "@uiw/react-codemirror";
import { sql as sqlLanguage } from "@codemirror/lang-sql";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { tags } from "@lezer/highlight";
import { AnswerMark } from "./ui";

// `dark` picks CodeMirror's dark defaults for the parts not styled here, such as the search panel.
const theme = EditorView.theme({
  "&": { backgroundColor: "transparent", color: "var(--ink)" },
  "&.cm-focused": { outline: "none" },
  ".cm-content": { caretColor: "var(--accent-ink)", padding: "12px 0" },
  ".cm-line": { padding: "0 16px 0 10px" },
  ".cm-gutters": { backgroundColor: "transparent", color: "var(--ink-3)", border: "none" },
  ".cm-lineNumbers .cm-gutterElement": { padding: "0 6px 0 16px", minWidth: "36px" },
  ".cm-activeLine, .cm-activeLineGutter": { backgroundColor: "transparent" },
  "&.cm-focused .cm-activeLine, &.cm-focused .cm-activeLineGutter": { backgroundColor: "var(--hover)" },
  ".cm-activeLineGutter": { color: "var(--ink-2)" },
  ".cm-cursor": { borderLeftColor: "var(--accent-ink)" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": { backgroundColor: "var(--accent-soft) !important", color: "inherit" },
  "&.cm-focused .cm-matchingBracket": { backgroundColor: "var(--selected)", outline: "none" },
  ".cm-selectionMatch": { backgroundColor: "var(--hover)" },
  ".cm-placeholder": { color: "var(--ink-3)" },
  ".cm-panels": { backgroundColor: "var(--sunken)", color: "var(--ink)" },
  ".cm-panels .cm-button": { backgroundImage: "none", backgroundColor: "var(--raised)", border: "1px solid var(--line-strong)", borderRadius: "4px" },
  ".cm-panels .cm-textfield": { backgroundColor: "var(--raised)", border: "1px solid var(--line-strong)", borderRadius: "4px" },
  ".cm-panel.cm-search input[type=checkbox]": { margin: "0 4px 0 0", verticalAlign: "-2px" },
}, { dark: true });

const syntax = syntaxHighlighting(HighlightStyle.define([
  { tag: [tags.keyword, tags.operatorKeyword, tags.typeName], color: "var(--syntax-keyword)" },
  { tag: [tags.string, tags.special(tags.string)], color: "var(--syntax-string)" },
  { tag: [tags.number, tags.bool, tags.null], color: "var(--syntax-number)" },
  { tag: [tags.standard(tags.name), tags.function(tags.name)], color: "var(--syntax-function)" },
  { tag: tags.comment, color: "var(--syntax-comment)" },
]));

type Props = { value: string; onChange: (value: string) => void; label: string; placeholder?: string; status?: ReactNode; footer?: ReactNode };

/** The query is the thing under test, so it gets its own framed surface: title bar, code, status line. */
export function SqlEditor({ value, onChange, label, placeholder, status, footer }: Props) {
  const extensions = useMemo(() => [sqlLanguage(), theme, syntax, EditorView.lineWrapping, EditorView.contentAttributes.of({ "aria-label": label })], [label]);
  const lines = value ? value.split("\n").length : 0;
  return <div className="sheet-field overflow-hidden">
    <div className="flex min-h-10 flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 py-2">
      <span className="flex items-center gap-2 text-xs font-medium text-ink-2"><AnswerMark kind="query" />{label}<span className="font-normal text-ink-3">DuckDB, read-only</span></span>
      {status}
    </div>
    <div className="border-y border-line bg-sunken"><CodeMirror indentWithTab={false} value={value} minHeight="160px" maxHeight="480px" theme="none" extensions={extensions} onChange={onChange} placeholder={placeholder} basicSetup={{ lineNumbers: true, foldGutter: false, highlightActiveLine: true, autocompletion: false }} /></div>
    <div className="flex min-h-10 flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2">{footer}<span className="ml-auto text-2xs tabular-nums text-ink-3">{lines} {lines === 1 ? "line" : "lines"} · {value.length} characters</span></div>
  </div>;
}
