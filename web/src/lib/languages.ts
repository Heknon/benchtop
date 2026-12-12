// Language support shared by the editor and the static highlighter.
import { LanguageSupport, StreamLanguage, type StreamParser } from "@codemirror/language";
import { pythonLanguage } from "@codemirror/lang-python";
import { yamlLanguage } from "@codemirror/lang-yaml";
import { LanguageType, promQLLanguage } from "@prometheus-io/codemirror-promql";
import type { Parser } from "@lezer/common";

const ESQL_KEYWORDS = new Set(
  "from where stats by eval sort limit keep drop rename dissect grok enrich mv_expand row show metrics and or not as asc desc like rlike in is null nulls first last on with".split(" "),
);

const esqlParser: StreamParser<unknown> = {
  name: "esql",
  token(stream) {
    if (stream.eatSpace()) return null;
    if (stream.match("//")) { stream.skipToEnd(); return "comment"; }
    if (stream.match(/^"(?:[^"\\]|\\.)*"?/)) return "string";
    if (stream.match(/^`[^`]*`?/)) return "variableName";
    if (stream.match(/^-?\d+(\.\d+)?(e[+-]?\d+)?/i)) return "number";
    if (stream.match(/^(true|false)\b/i)) return "bool";
    if (stream.match("|")) return "keyword";
    if (stream.match(/^[=!<>]=?|^[+\-*/%]/)) return "operator";
    if (stream.match(/^[a-z_][\w.@*]*/i)) {
      const word = stream.current().toLowerCase();
      if (ESQL_KEYWORDS.has(word)) return "keyword";
      if (stream.peek() === "(") return "function";
      return "propertyName";
    }
    stream.next();
    return null;
  },
};
export const esqlLanguage = StreamLanguage.define(esqlParser);

// HCL (Terraform) and shell: small stream tokenizers, no network-loaded grammar.
interface HclState { inString: boolean; heredoc: string | null; interp: number; blockComment: boolean }

const KEYWORDS = new Set(["resource", "data", "variable", "output", "locals", "module", "provider", "terraform", "moved", "import", "removed", "check", "run", "mock_provider", "override_resource", "override_data", "dynamic", "content", "lifecycle", "backend", "required_providers", "for", "in", "if", "else", "endif", "endfor", "for_each", "count", "depends_on", "ephemeral", "action"]);
const ATOMS = new Set(["true", "false", "null"]);

const hclParser: StreamParser<HclState> = {
  name: "hcl",
  startState: () => ({ inString: false, heredoc: null, interp: 0, blockComment: false }),
  token(stream, state) {
    if (state.blockComment) {
      if (stream.match(/.*?\*\//)) state.blockComment = false; else stream.skipToEnd();
      return "comment";
    }
    if (state.heredoc) {
      if (stream.sol() && stream.match(new RegExp(`^\\s*${state.heredoc}\\s*$`))) { state.heredoc = null; return "string"; }
      if (stream.match("${")) { return "meta"; }
      stream.next();
      return "string";
    }
    if (state.inString) {
      if (stream.match("${") || stream.match("%{")) { state.interp++; state.inString = false; return "meta"; }
      while (!stream.eol()) {
        const ch = stream.next();
        if (ch === "\\") { stream.next(); continue; }
        if (ch === '"') { state.inString = false; return "string"; }
        if ((ch === "$" || ch === "%") && stream.peek() === "{") { stream.backUp(1); return "string"; }
      }
      return "string";
    }
    if (stream.eatSpace()) return null;
    if (stream.match("#") || stream.match("//")) { stream.skipToEnd(); return "comment"; }
    if (stream.match("/*")) { state.blockComment = true; return "comment"; }
    const heredoc = stream.match(/^<<-?([A-Za-z_]+)/) as RegExpMatchArray | null;
    if (heredoc) { state.heredoc = heredoc[1]; return "string"; }
    if (state.interp > 0 && stream.peek() === "}") { stream.next(); state.interp--; state.inString = true; return "meta"; }
    if (stream.peek() === '"') { stream.next(); state.inString = true; return "string"; }
    if (stream.match(/^-?\d+(\.\d+)?([eE][-+]?\d+)?/)) return "number";
    const word = stream.match(/^[A-Za-z_][\w-]*/) as RegExpMatchArray | null;
    if (word) {
      const w = word[0];
      if (ATOMS.has(w)) return "atom";
      if (KEYWORDS.has(w)) return "keyword";
      if (stream.match(/^\s*=(?!=)/, false)) return "propertyName";
      if (stream.match(/^\s*\(/, false)) return "function";
      return "variableName";
    }
    stream.next();
    return "operator";
  },
  languageData: { commentTokens: { line: "#", block: { open: "/*", close: "*/" } } },
};

const shellParser: StreamParser<{ s: boolean }> = {
  name: "shell",
  startState: () => ({ s: false }),
  token(stream) {
    if (stream.eatSpace()) return null;
    if (stream.match("#")) { stream.skipToEnd(); return "comment"; }
    if (stream.match(/^"([^"\\]|\\.)*"?/) || stream.match(/^'[^']*'?/)) return "string";
    if (stream.match(/^\$\{?[\w]+\}?/)) return "variableName";
    if (stream.match(/^--?[\w-]+/)) return "attributeName";
    if (stream.sol() || stream.string.slice(0, stream.pos).trim() === "") {
      if (stream.match(/^[\w.-]+/)) return "keyword";
    }
    stream.next();
    return null;
  },
};

// Java (Kafka clients and Streams) and JSON (connector configs): small tokenizers too.
const JAVA_KEYWORDS = new Set("abstract assert break case catch class continue default do else enum extends final finally for if implements import instanceof interface native new package private protected public return static super switch synchronized this throw throws transient try var void volatile while record yield sealed permits".split(" "));
const JAVA_TYPES = new Set("boolean byte char double float int long short String Object Integer Long Double Boolean List Map Set Properties Duration".split(" "));

const javaParser: StreamParser<{ blockComment: boolean; textBlock: boolean }> = {
  name: "java",
  startState: () => ({ blockComment: false, textBlock: false }),
  token(stream, state) {
    if (state.blockComment) {
      if (stream.match(/.*?\*\//)) state.blockComment = false; else stream.skipToEnd();
      return "comment";
    }
    if (state.textBlock) {
      if (stream.match(/.*?"""/)) state.textBlock = false; else stream.skipToEnd();
      return "string";
    }
    if (stream.eatSpace()) return null;
    if (stream.match("//")) { stream.skipToEnd(); return "comment"; }
    if (stream.match("/*")) { state.blockComment = true; return "comment"; }
    if (stream.match('"""')) { state.textBlock = true; return "string"; }
    if (stream.match(/^"(?:[^"\\]|\\.)*"?/) || stream.match(/^'(?:[^'\\]|\\.)*'?/)) return "string";
    if (stream.match(/^@[\w.]+/)) return "meta";
    if (stream.match(/^(?:0x[\da-f_]+|\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?)[lfd]?/i)) return "number";
    const word = stream.match(/^[A-Za-z_$][\w$]*/) as RegExpMatchArray | null;
    if (word) {
      const w = word[0];
      if (w === "true" || w === "false" || w === "null") return "atom";
      if (JAVA_KEYWORDS.has(w)) return "keyword";
      if (JAVA_TYPES.has(w) || /^[A-Z]/.test(w)) return "typeName";
      if (stream.match(/^\s*\(/, false)) return "function";
      return "variableName";
    }
    stream.next();
    return "operator";
  },
  languageData: { commentTokens: { line: "//", block: { open: "/*", close: "*/" } } },
};

const jsonParser: StreamParser<unknown> = {
  name: "json",
  token(stream) {
    if (stream.eatSpace()) return null;
    if (stream.match(/^"(?:[^"\\]|\\.)*"?/)) return stream.match(/^\s*:/, false) ? "propertyName" : "string";
    if (stream.match(/^-?\d+(\.\d+)?([eE][-+]?\d+)?/)) return "number";
    if (stream.match(/^(true|false|null)\b/)) return "atom";
    stream.next();
    return "punctuation";
  },
};

export const javaLanguage = StreamLanguage.define(javaParser);
export const jsonLanguage = StreamLanguage.define(jsonParser);
export const java = () => new LanguageSupport(javaLanguage);
export const json = () => new LanguageSupport(jsonLanguage);

export const hclLanguage = StreamLanguage.define(hclParser);
export const shellLanguage = StreamLanguage.define(shellParser);
export const hcl = () => new LanguageSupport(hclLanguage);
export const shell = () => new LanguageSupport(shellLanguage);

export const promqlLanguage = promQLLanguage(LanguageType.PromQL);

export function parserFor(lang: string): Parser | null {
  switch (lang) {
    case "python": case "py": return pythonLanguage.parser;
    case "yaml": case "yml": return yamlLanguage.parser;
    case "promql": case "metricsql": return promqlLanguage.parser;
    case "esql": return esqlLanguage.parser;
    case "hcl": case "terraform": case "tf": return hclLanguage.parser;
    case "bash": case "sh": case "shell": case "console": return shellLanguage.parser;
    case "java": return javaLanguage.parser;
    case "json": return jsonLanguage.parser;
    default: return null;
  }
}
