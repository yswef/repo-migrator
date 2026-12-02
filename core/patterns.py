# Developer: Yusuf Al-Hamzi (email not supplied)
"""Detection rules for AI / bot traces in identities, commit messages, branch names and files."""
import re

# ------------------------------------------------------------------ identities ("Name <email>")
_AI_IDENTITY = [
    r"@anthropic\.com", r"\bclaude[ \-_](?:code|opus|sonnet|haiku|ai)\b", r"\bclaude\[bot\]", r"anthropic-code-action",
    r"\bclaude\b.*\banthropic\b",
    r"\bcopilot\b", r"copilot-swe-agent",
    r"\bopenai\b", r"\bchatgpt\b", r"\bcodex\b", r"\bgpt-?\d",
    r"cursoragent", r"cursor\[bot\]", r"\bcursor agent\b", r"@cursor\.(?:com|sh)",
    r"devin-ai-integration", r"\bdevin\[bot\]", r"cognition-ai", r"@cognition\.ai",
    r"\bgemini\b", r"google-labs-jules", r"\bjules\[bot\]",
    r"^aider\b", r"\(aider\)",
    r"windsurf", r"codeium", r"tabnine", r"amazon[ \-]?q\b", r"codewhisperer",
    r"sweep-ai", r"\bsweep\[bot\]", r"coderabbit", r"\bqodo\b", r"codium", r"deepseek", r"\bgrok\b",
    r"\blovable\b", r"bolt\.new", r"\bv0\[bot\]", r"\breplit\b", r"openhands", r"all-hands",
    r"\bai[ \-_]?(?:agent|assistant|bot)\b", r"\bcline\b", r"\broo[ \-]?code\b", r"\bkiro\b", r"\bjunie\b",
]
_BOT_IDENTITY = [
    r"\[bot\]", r"dependabot", r"renovate", r"github-actions", r"-bot@", r"^bot\b", r"\bsnyk\b",
    r"greenkeeper", r"pre-commit-ci", r"allcontributors", r"imgbot", r"semantic-release",
]
AI_IDENTITY_RE = re.compile("|".join("(?:%s)" % p for p in _AI_IDENTITY), re.I)
BOT_IDENTITY_RE = re.compile("|".join("(?:%s)" % p for p in _BOT_IDENTITY), re.I)


def classify_identity(name, email):
    """Return 'ai', 'bot', 'system' (GitHub web UI) or None."""
    if (email or "").strip().lower() == "noreply@github.com":
        return "system"  # committer used by GitHub for commits made in the web UI
    text = "%s <%s>" % (name or "", email or "")
    if AI_IDENTITY_RE.search(text):
        return "ai"
    if BOT_IDENTITY_RE.search(text):
        return "bot"
    return None


def is_noreply(email):
    return bool(re.search(r"(?:@users\.noreply\.github\.com|^noreply@github\.com)$", (email or "").lower()))


# ------------------------------------------------------------------ branch names
AI_BRANCH_RE = re.compile(
    r"(?:^|/)(?:copilot|claude|codex|cursor|devin|jules|gemini|aider|ai|openai|chatgpt|dependabot|renovate|"
    r"sweep|windsurf|bolt|lovable|v0|llm|agent|kiro|junie|openhands|cline|codegen|snyk|imgbot)(?:[/_\-]|$)",
    re.I,
)


def is_ai_branch(name):
    return bool(AI_BRANCH_RE.search(name or ""))


# ------------------------------------------------------------------ commit messages
CO_AUTHOR_RE = re.compile(r"^[ \t]*co-authored-by:", re.I)
CO_AUTHOR_LINE_RE = re.compile(r"^[ \t]*co-authored-by:\s*(.*)$", re.I | re.M)

_AI_LINES = [
    r"generated\s+(?:with|by|using)\b.*\b(?:claude|copilot|chatgpt|openai|gpt|codex|cursor|gemini|devin|windsurf|aider|codeium|jules|llm|ai)\b",
    r"^\s*(?:\U0001F916|\U0001F9BE|\U0001F9E0).*",
    r"claude\.(?:ai|com)/(?:code|claude-code)",
    r"claude[ \-]?code",
    r"@anthropic\.com",
    r"^\s*(?:generated|assisted|created|authored|co-developed)-by:.*",
    r"^\s*(?:signed-off-by|reviewed-by|acked-by|tested-by):.*(?:claude|copilot|chatgpt|openai|codex|cursor|gemini|devin|aider|\[bot\])",
    r"\bai[- ]?(?:generated|assisted|written)\b",
    r"^\s*\(?(?:written|authored|created|made)\s+(?:with|by)\s+(?:the\s+help\s+of\s+)?(?:claude|copilot|chatgpt|cursor|gemini|ai)\b",
]
AI_LINE_RE = re.compile("|".join("(?:%s)" % p for p in _AI_LINES), re.I)
AI_PREFIX_RE = re.compile(r"^(?:\U0001F916\s*|aider:\s*)", re.I)

MERGE_REF_RE = re.compile(
    r"^Merge (?:pull request #\d+ from \S+?/|branch '|remote-tracking branch '(?:[^/']+/)?|tag ')?([^'\s]+)", re.I
)


def merge_ref(subject):
    m = MERGE_REF_RE.match(subject or "")
    return m.group(1) if m else ""


def has_ai_trace(text):
    return bool(AI_LINE_RE.search(text or ""))


def stripspace(text):
    out, pending = [], False
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.rstrip()
        if not line:
            pending = bool(out)
            continue
        if pending:
            out.append("")
            pending = False
        out.append(line)
    return "\n".join(out)


def clean_message(text, strip_co=True, scrub_ai=True):
    lines = (text or "").replace("\r\n", "\n").split("\n")
    kept = []
    for line in lines:
        if strip_co and CO_AUTHOR_RE.match(line):
            continue
        if scrub_ai and AI_LINE_RE.search(line):
            continue
        kept.append(line)
    if scrub_ai and kept:
        kept[0] = AI_PREFIX_RE.sub("", kept[0])
    return stripspace("\n".join(kept))


# ------------------------------------------------------------------ files
DEFAULT_AI_FILES = [
    "CLAUDE.md", "CLAUDE.local.md", ".claude/**", ".claudeignore", ".mcp.json",
    "AGENTS.md", "AGENT.md", "GEMINI.md", ".gemini/**", "codex.md", ".codex/**",
    ".cursorrules", ".cursorignore", ".cursorindexingignore", ".cursor/**",
    ".windsurfrules", ".windsurf/**", ".codeiumignore",
    ".clinerules", ".clinerules/**", ".cline/**", ".roo/**", ".roomodes", ".roorules",
    ".aider*", ".aider/**", ".continue/**", ".kiro/**", ".junie/**", ".devin/**", ".trae/**",
    ".amazonq/**", ".openhands/**",
    ".github/copilot-instructions.md", ".github/instructions/**", ".github/chatmodes/**",
    ".github/prompts/**", ".github/agents/**", ".github/workflows/claude*.y*ml",
    ".github/workflows/copilot*.y*ml", ".github/workflows/codex*.y*ml",
]
BOT_CONFIG_FILES = [".github/dependabot.yml", ".github/dependabot.yaml", "renovate.json", ".renovaterc",
                    ".renovaterc.json", ".github/renovate.json", ".github/renovate.json5"]


def _glob_to_re(pat):
    pat = pat.strip().replace("\\", "/").lstrip("/")
    if pat.endswith("/"):
        pat += "**"
    out, i = "", 0
    while i < len(pat):
        c = pat[i]
        if c == "*":
            if pat[i:i + 2] == "**":
                i += 2
                if pat[i:i + 1] == "/":
                    i += 1
                    out += "(?:.*/)?"
                else:
                    out += ".*"
                continue
            out += "[^/]*"
        elif c == "?":
            out += "[^/]"
        else:
            out += re.escape(c)
        i += 1
    return re.compile(r"^(?:.*/)?" + out + r"$", re.I)


class PathMatcher:
    def __init__(self, patterns):
        self.patterns = [p.strip() for p in (patterns or []) if p and p.strip()]
        self._res = [_glob_to_re(p) for p in self.patterns]

    def __bool__(self):
        return bool(self._res)

    def match(self, path):
        path = path.replace("\\", "/")
        return any(r.match(path) for r in self._res)

    def pathspecs(self):
        return [":(glob)**/" + p.lstrip("/").rstrip("/") + ("/**" if p.endswith("/") else "") for p in self.patterns]
# End developer signature: Yusuf Al-Hamzi (email not supplied)
