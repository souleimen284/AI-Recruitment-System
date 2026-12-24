import type { ReactNode } from "react";

/**
 * A small, safe markdown renderer for the assistant's answers: paragraphs, lists, tables,
 * bold, inline code and candidate links ([Name](#c/12)), which open the candidate file.
 * It builds React elements only (no HTML injection), so a CV can't smuggle markup in.
 */
export default function Markdown({ text, onCandidate }: { text: string; onCandidate: (id: number) => void }) {
  const blocks = parseBlocks(text);
  return (
    <div className="space-y-3 text-[15px] leading-[1.6] text-ink">
      {blocks.map((block, i) => renderBlock(block, i, onCandidate))}
    </div>
  );
}

type Block =
  | { kind: "p"; text: string }
  | { kind: "h"; text: string }
  | { kind: "ul" | "ol"; items: string[] }
  | { kind: "table"; head: string[]; rows: string[][] };

function cells(line: string): string[] {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

function parseBlocks(text: string): Block[] {
  const lines = text.replace(/\r/g, "").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    if (/^\s*\|/.test(line) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const head = cells(line);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(cells(lines[i++]));
      blocks.push({ kind: "table", head, rows });
      continue;
    }
    const heading = line.match(/^\s*#{1,4}\s+(.*)$/);
    if (heading) {
      blocks.push({ kind: "h", text: heading[1] });
      i++;
      continue;
    }
    if (/^\s*([-*•])\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
      const ordered = /^\s*\d+[.)]\s+/.test(line);
      const items: string[] = [];
      while (i < lines.length && (ordered ? /^\s*\d+[.)]\s+/ : /^\s*([-*•])\s+/).test(lines[i])) {
        let item = lines[i].replace(ordered ? /^\s*\d+[.)]\s+/ : /^\s*([-*•])\s+/, "");
        i++;
        // Indented continuation or nested bullets join the item.
        while (i < lines.length && /^\s{2,}\S/.test(lines[i]) && !/^\s*\d+[.)]\s+/.test(lines[i])) {
          item += "\n" + lines[i].trim();
          i++;
        }
        items.push(item);
      }
      blocks.push({ kind: ordered ? "ol" : "ul", items });
      continue;
    }
    const para: string[] = [];
    while (i < lines.length && lines[i].trim() && !/^\s*(\||#{1,4}\s|[-*•]\s|\d+[.)]\s)/.test(lines[i])) para.push(lines[i++].trim());
    if (!para.length) para.push(lines[i++].trim());
    blocks.push({ kind: "p", text: para.join(" ") });
  }
  return blocks;
}

function renderBlock(block: Block, key: number, onCandidate: (id: number) => void): ReactNode {
  const inl = (t: string) => inline(t, onCandidate);
  switch (block.kind) {
    case "h":
      return <h3 key={key} className="text-[15.5px] font-bold pt-1">{inl(block.text)}</h3>;
    case "p":
      return <p key={key}>{inl(block.text)}</p>;
    case "ul":
      return (
        <ul key={key} className="space-y-1.5 pl-5 list-disc marker:text-rule-strong">
          {block.items.map((item, j) => (
            <li key={j} className="pl-1">{item.split("\n").map((part, k) => <span key={k} className={k ? "block mt-1 text-ink-soft" : undefined}>{inl(part.replace(/^[-*•]\s+/, ""))}</span>)}</li>
          ))}
        </ul>
      );
    case "ol":
      return (
        <ol key={key} className="space-y-1.5 pl-5 list-decimal marker:text-ink-faint marker:tnum">
          {block.items.map((item, j) => (
            <li key={j} className="pl-1">{item.split("\n").map((part, k) => <span key={k} className={k ? "block mt-1 text-ink-soft" : undefined}>{inl(part.replace(/^[-*•]\s+/, ""))}</span>)}</li>
          ))}
        </ol>
      );
    case "table":
      return (
        <div key={key} className="overflow-x-auto rounded-md border border-rule">
          <table className="w-full text-[14px]">
            <thead className="bg-wash text-ink-soft">
              <tr>{block.head.map((h, j) => <th key={j} className="text-left font-medium px-3 py-2 whitespace-nowrap">{inl(h)}</th>)}</tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r} className="border-t border-rule">
                  {row.map((c, j) => <td key={j} className="px-3 py-2 align-top">{inl(c)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

const INLINE = /(\[([^\]]+)\]\(#c\/(\d+)\))|(\[([^\]]+)\]\(([^)]+)\))|(\*\*([^*]+)\*\*)|(`([^`]+)`)/g;

function inline(text: string, onCandidate: (id: number) => void): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  let match: RegExpExecArray | null;
  const re = new RegExp(INLINE.source, "g"); // own copy: bold text is parsed recursively
  while ((match = re.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const key = match.index;
    if (match[1]) {
      const id = Number(match[3]);
      out.push(
        <button
          key={key}
          type="button"
          onClick={() => onCandidate(id)}
          className="font-medium text-door underline decoration-door/30 underline-offset-[3px] hover:decoration-door cursor-pointer"
          title="Open the candidate file"
        >
          {match[2]}
        </button>,
      );
    } else if (match[4]) {
      out.push(<span key={key}>{match[5]}</span>); // outside links are not followed
    } else if (match[7]) {
      out.push(<strong key={key} className="font-bold">{inline(match[8], onCandidate)}</strong>);
    } else if (match[9]) {
      out.push(<code key={key} className="rounded bg-wash px-1 py-px text-[13.5px]">{match[10]}</code>);
    }
    last = match.index + match[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
