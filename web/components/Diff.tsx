export default function Diff({ text, max = 400 }: { text: string; max?: number }) {
  const lines = text.split("\n");
  return <pre className="diff">{lines.slice(0, max).map((l, i) => (
    <div key={i} className={/^\+(?!\+\+)/.test(l) ? "add" : /^-(?!--)/.test(l) ? "del" : /^(\+\+\+|---|@@)/.test(l) ? "meta" : ""}>{l || " "}</div>))}
    {lines.length > max && <div className="meta">{lines.length - max} more lines in the investigation</div>}</pre>;
}
