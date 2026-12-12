import type { ReactNode } from "react";

// Terraform colours its output (bold, red errors, green +, yellow ~). Render the SGR
// codes as spans; anything else is dropped.
const COLORS: Record<number, string> = { 30: "k", 31: "r", 32: "g", 33: "y", 34: "b", 35: "m", 36: "c", 37: "w", 90: "k", 91: "r", 92: "g", 93: "y", 94: "b", 95: "m", 96: "c", 97: "w" };
const SGR = /\x1b\[([0-9;]*)m/g;

export function stripAnsi(text: string): string {
  return text.replace(/\x1b\[[0-9;]*[A-Za-z]/g, "");
}

export function Ansi({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let bold = false, color = "", last = 0, m: RegExpExecArray | null, key = 0;
  const push = (s: string) => {
    if (!s) return;
    const cls = [bold ? "ansi-bold" : "", color ? `ansi-${color}` : ""].filter(Boolean).join(" ");
    out.push(cls ? <span key={key++} className={cls}>{s}</span> : s);
  };
  SGR.lastIndex = 0;
  while ((m = SGR.exec(text))) {
    push(text.slice(last, m.index).replace(/\x1b\[[0-9;]*[A-Za-z]/g, ""));
    for (const p of (m[1] || "0").split(";").map(Number)) {
      if (p === 0) { bold = false; color = ""; }
      else if (p === 1) bold = true;
      else if (p === 22) bold = false;
      else if (p === 39) color = "";
      else if (COLORS[p]) color = COLORS[p];
    }
    last = SGR.lastIndex;
  }
  push(text.slice(last).replace(/\x1b\[[0-9;]*[A-Za-z]/g, ""));
  return <>{out}</>;
}
