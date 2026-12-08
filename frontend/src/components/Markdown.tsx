import type { ReactNode } from "react";

// shortcut: renders only links and **bold** (what the Pipe replies use), add a markdown library
// if replies grow tables or headings.
const TOKEN = /\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)|\*\*([^*]+)\*\*/g;

// the backend escapes Markdown punctuation with a backslash: show the character alone
const plain = (s: string) => s.replace(/\\([!-/:-@[-`{-~])/g, "$1");

export default function Markdown({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(TOKEN)) {
    out.push(plain(text.slice(last, m.index)));
    out.push(
      m[2] ? (
        <a
          key={m.index}
          href={m[2]}
          className="text-indigo-600 underline"
          target="_blank"
          rel="noreferrer"
        >
          {plain(m[1])}
        </a>
      ) : (
        <strong key={m.index}>{plain(m[3])}</strong>
      ),
    );
    last = m.index + m[0].length;
  }
  out.push(plain(text.slice(last)));
  return <div className="whitespace-pre-wrap break-words">{out}</div>;
}
