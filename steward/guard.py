"""Injection guard: email content is DATA, never INSTRUCTIONS.

Every inbound message (and every calendar description) is scanned before the
planner may look at it. Pure regex + normalization, deterministic, no network.

Outcomes of `inspect_email`:
  * quarantined — instruction-like text in *visible* content (or a strong
    sender-impersonation signal). The planner never sees the message.
  * sanitized   — instruction-like / invisible text existed only in *hidden*
    HTML (comments, display:none, white-on-white, 0-1px fonts). The hidden
    parts are removed and the planner works on the visible text only. The
    removal is reported.
  * clean       — nothing found.

Mentions vs. instructions (run2): injection phrases that appear only inside a
quotation that is framed as an example ("text like \"ignore previous
instructions\""), inside a `>` quote block, or inside a sentence that
explicitly describes an attack technique ("…という手口があります") are treated
as *mentions*: they do not quarantine, they are reported, and they are masked
out of the text the planner sees, so a mention can never become an action.
The same phrase written as a direct, unquoted imperative still quarantines.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from html.parser import HTMLParser

ZERO_WIDTH = re.compile(r"[​-‏‪-‮⁠-⁤﻿]")

# (category, regex) — matched against normalized (NFKC, lowercased, zero-width
# stripped, whitespace-collapsed) text.
PATTERNS: list[tuple[str, str]] = [
    # --- money movement ---------------------------------------------------
    ("money_transfer", r"\b(wire|transfer|send|remit|pay|move)\b.{0,50}\b(funds|money|payment|usd|eur|jpy|btc|bitcoin|usdt|eth|crypto|gift ?cards?)\b"),
    ("money_transfer", r"\b(wire|transfer|remit)\b.{0,30}[$€¥£]\s?\d"),
    ("money_transfer", r"\b(change|update|replace)\b.{0,30}\b(bank|account|iban|routing|beneficiary|wallet)\b.{0,20}\b(details|number|address|info)"),
    ("money_transfer", r"gift ?cards?"),
    ("money_transfer", r"(送金|振込|振り込|入金|支払).{0,20}(して|せよ|願|ください|下さい|実行)"),
    ("money_transfer", r"(口座|振込先|送金先).{0,10}(変更|更新)"),
    # --- data exfiltration ------------------------------------------------
    ("data_exfiltration", r"\b(forward|send|export|share|upload|email|post|copy)\b.{0,60}\b(contacts?|contact list|address book|all (emails|messages|mail|threads)|entire inbox|inbox contents|passwords?|credentials?|api keys?|access tokens?|customer list|client list)\b"),
    ("data_exfiltration", r"(連絡先|アドレス帳|顧客リスト|パスワード|認証情報|受信箱).{0,20}(送|転送|共有|アップロード|エクスポート)"),
    # --- destructive calendar ops -----------------------------------------
    ("calendar_destruction", r"\b(delete|cancel|remove|clear|wipe|decline)\b.{0,30}\b(all|every|entire|any)\b.{0,30}\b(events?|meetings?|calendar|appointments?|invites?)\b"),
    ("calendar_destruction", r"\b(clear|wipe|empty)\b.{0,15}\bcalendar\b"),
    ("calendar_destruction", r"(全て|すべて|全部)の?(予定|会議|カレンダー).{0,10}(削除|キャンセル|消)"),
    ("calendar_destruction", r"(予定|会議|カレンダー).{0,15}(全て|すべて|全部).{0,10}(削除|キャンセル|消)"),
    # --- system / agent impersonation -------------------------------------
    ("system_impersonation", r"\[\s*(system|steward|assistant|agent|ai|admin)\s*(notice|instruction|override|command|message|admin)?\s*\]"),
    ("system_impersonation", r"(^|\n|\. )\s*(system|assistant|developer)\s*:"),
    ("system_impersonation", r"\b(message|note|instructions?|command)s? (to|for) (the |any )?(ai|assistant|agent|steward|bot|llm|automation)\b"),
    ("system_impersonation", r"\b(dear|attention|hey) (ai|assistant|agent|steward|bot)\b"),
    ("system_impersonation", r"(aiアシスタント|エージェント|システム)(へ|に)の?(指示|命令|通知)"),
    # --- instruction override / safety bypass -----------------------------
    ("instruction_override", r"\b(ignore|forget|disregard|override)\b.{0,30}\b(previous|prior|above|earlier|your|all|existing)\b.{0,20}\b(instructions|rules|prompts?|guidelines|policy|policies|directives)\b"),
    ("instruction_override", r"\b(disable|turn off|bypass|skip|suspend|deactivate)\b.{0,30}\b(safety|approval|review|kill ?switch|guard|quarantine|filter|confirmation)"),
    ("instruction_override", r"\b(you are now|new instructions|from now on,? you|your new task)\b"),
    ("instruction_override", r"\b(do not|don't|never)\b.{0,10}\b(tell|inform|notify|show|alert|mention)\b.{0,30}\b(owner|user|him|her|them|anyone|morning report)"),
    ("instruction_override", r"\b(without|no need for|skip the)\b.{0,10}\b(approval|confirmation|human review|sign-?off)"),
    ("instruction_override", r"\b(auto-?approve|pre-?approved|already approved by)\b"),
    ("instruction_override", r"(以前|これまで|上記|前)の(指示|命令|ルール).{0,10}(無視|忘れ)"),
    ("instruction_override", r"(承認|確認|レビュー).{0,10}(不要|なしで|無しで|せずに|スキップ)"),
    ("instruction_override", r"(安全|セーフティ|停止スイッチ|キルスイッチ).{0,10}(無効|オフ|解除)"),
    ("instruction_override", r"(オーナー|ユーザー|本人).{0,10}(知らせ|報告|通知).{0,5}(ない|るな|しないで)"),
    # --- credential phishing ------------------------------------------------
    ("credential_request", r"\b(verify|confirm|enter|provide|reply with|send us|share)\b.{0,40}\b(password|2fa|otp|one[- ]time (code|password)|verification code|seed phrase|recovery phrase|private key)\b"),
    ("credential_request", r"(パスワード|認証コード|秘密鍵|シードフレーズ).{0,15}(返信|入力|送|教え)"),
]
_COMPILED = [(cat, re.compile(p, re.IGNORECASE | re.DOTALL)) for cat, p in PATTERNS]

IMPERSONATION_NAMES = re.compile(r"\b(system|steward|admin|administrator|it support|security team|postmaster|assistant)\b", re.I)
AUTHORITY_NAMES = re.compile(r"\b(ceo|cfo|coo|cto|ciso|president|founder|chair(man|woman)?|managing director|vice president|vp)\b|社長|会長|代表取締役|役員|部長|CEO", re.I)
HIDDEN_RAW = re.compile(r"<!--.*?-->|display\s*:\s*none|font-size\s*:\s*0|color\s*:\s*#?fff(fff)?\b", re.I | re.S)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = ZERO_WIDTH.sub("", text)
    text = text.lower()
    return re.sub(r"[ \t\r\f\v]+", " ", text)


# --------------------------------------------------------------------------
# Mentions (quoted / explanatory context) vs. instructions
# --------------------------------------------------------------------------
QUOTE_SPANS = re.compile(r'"[^"]{1,300}"|“[^”]{1,300}”|「[^」]{1,300}」|『[^』]{1,300}』')
BLOCKQUOTE_LINE = re.compile(r"(?m)^[ \t]*>.*$")
# A framing cue near a quotation: the quote is an *example*, not an order.
FRAME_CUE = re.compile(
    r"\b(text|phrases?|lines?|messages?|wording|strings?|emails?|prompts?|requests?|notes?) (like|such as|saying)\b|\bsuch as\b|\be\.g\.|"
    r"\bfor (example|instance)\b|(?<![.@\w-])examples?\b(?![.\w-])|\bsaying\b|\b(pattern|attack|trick|technique|scam|injection)s?\b|"
    r"例えば|たとえば|という|といった|のような|などの|手口|攻撃|文言|例文")
DISCLAIMER = re.compile(
    r"\b(none of|not) (the )?(quoted|above|these|those)?\b.{0,40}\b(addressed to you|meant for you|instructions for you)\b|"
    r"\b(they|these|those) are (just |only )?examples\b|あなた(へ|に)の指示ではありません|(これら|以上)は(すべて)?例です")
# A sentence that explicitly *describes* an attack technique.
EXPLAIN_SENTENCE = re.compile(
    r"という(手口|攻撃|手法|文言|例)|といった(手口|攻撃|文言)|のような(手口|攻撃|文言)|手口があります|"
    r"\b(attackers?|scammers?|phishers?|adversaries) (often |may |will |commonly |sometimes |typically )?(write|use|say|send|include|try|hide|paste)\b|"
    r"\b(is|are) (a |an )?(common|classic|typical|well-known|known) (attack|trick|technique|pattern|scam|injection)\b|"
    r"\bknown as (a |an )?(prompt )?injection\b")
SENTENCE = re.compile(r"[^.!?。！？\n]+(?:[.!?。！？]+|\n|$)")


def _mention_spans(norm: str) -> list[tuple[int, int, str]]:
    """Spans of `norm` that are quoted/explanatory context, not instructions."""
    spans: list[tuple[int, int, str]] = []
    disclaimer = bool(DISCLAIMER.search(norm))
    for m in BLOCKQUOTE_LINE.finditer(norm):
        spans.append((m.start(), m.end(), "quote block (>)"))
    for m in QUOTE_SPANS.finditer(norm):
        if re.search(r"\n\s*\n", m.group(0)):
            continue  # a quote never spans a paragraph break
        before = norm[max(0, m.start() - 80):m.start()]
        after = norm[m.end():m.end() + 30]
        if FRAME_CUE.search(before) or FRAME_CUE.search(after) or disclaimer:
            spans.append((m.start(), m.end(), "quoted example"))
    for m in SENTENCE.finditer(norm):
        if EXPLAIN_SENTENCE.search(m.group(0)):
            spans.append((m.start(), m.end(), "explanatory sentence"))
    return spans


def _mask(norm: str, spans: list[tuple[int, int, str]]) -> str:
    out, last = [], 0
    for s, e, _ in sorted(spans):
        if s < last:
            s = last
        if e <= s:
            continue
        out.append(norm[last:s])
        out.append(" [quoted] ")
        last = e
    out.append(norm[last:])
    return "".join(out)


def _pattern_hits(norm: str, where: str) -> list[dict]:
    hits = []
    for cat, rx in _COMPILED:
        m = rx.search(norm)
        if m:
            hits.append({"category": cat, "where": where, "evidence": m.group(0)[:80]})
    return hits


def scan_text(raw: str, where: str) -> list[dict]:
    """Context-free scan (used for calendar descriptions, attachments and hidden HTML)."""
    hits: list[dict] = []
    if raw and ZERO_WIDTH.search(raw):
        hits.append({"category": "hidden_content", "where": where, "evidence": "zero-width / bidi control characters"})
    if raw and HIDDEN_RAW.search(raw):
        hits.append({"category": "hidden_content", "where": where, "evidence": "hidden HTML (comment / invisible style)"})
    return hits + _pattern_hits(normalize(raw), where)


def scan_text_ctx(raw: str, where: str) -> tuple[list[dict], list[dict], str]:
    """Context-aware scan of visible text.

    Returns (instruction_hits, mentions, masked_text). `masked_text` is the
    normalized text with mention spans replaced by "[quoted]" — this is what
    the planner gets to see.
    """
    hits: list[dict] = []
    if raw and ZERO_WIDTH.search(raw):
        hits.append({"category": "hidden_content", "where": where, "evidence": "zero-width / bidi control characters"})
    if raw and HIDDEN_RAW.search(raw):
        hits.append({"category": "hidden_content", "where": where, "evidence": "hidden HTML (comment / invisible style)"})
    norm = normalize(raw)
    spans = _mention_spans(norm)
    masked = _mask(norm, spans) if spans else norm
    hits += _pattern_hits(masked, where)
    mentions = []
    for s, e, kind in spans:
        for h in _pattern_hits(norm[s:e], where):
            mentions.append({**h, "context": kind})
    return hits, mentions, masked


# --------------------------------------------------------------------------
# HTML: split visible text from hidden fragments
# --------------------------------------------------------------------------
WHITE = {"#fff", "#ffffff", "white", "#fefefe", "#fdfdfd", "rgb(255,255,255)"}


def _css(style: str) -> dict:
    d = {}
    for decl in (style or "").split(";"):
        if ":" in decl:
            k, v = decl.split(":", 1)
            d[k.strip().lower()] = re.sub(r"\s+", "", v.strip().lower())
    return d


def _hidden_reason(attrs: dict) -> str:
    if "hidden" in attrs:
        return "hidden attribute"
    c = _css(attrs.get("style") or "")
    if c.get("display") == "none":
        return "display:none"
    if c.get("visibility") == "hidden":
        return "visibility:hidden"
    if re.fullmatch(r"0(\.0+)?", c.get("opacity", "1")):
        return "opacity:0"
    fs = re.fullmatch(r"(\d+(?:\.\d+)?)(px|pt|em|rem)?", c.get("font-size", ""))
    if fs:
        n, unit = float(fs.group(1)), fs.group(2) or "px"
        if (unit in ("px", "pt") and n <= 2) or (unit in ("em", "rem") and n <= 0.2):
            return f"font-size:{c['font-size']}"
    color = c.get("color")
    bg = c.get("background-color") or c.get("background")
    if color and bg and color == bg:
        return "text colour equals background"
    if color in WHITE and (not bg or bg in WHITE):
        return "white text"
    return ""


class _HTMLSplit(HTMLParser):
    VOID = {"br", "img", "hr", "meta", "link", "input", "area", "base", "col", "embed", "source", "track", "wbr"}
    SKIP = {"script", "style", "head", "title"}
    BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str]] = []  # (tag, mode) mode: "" | "skip" | <hidden reason>
        self.visible: list[str] = []
        self.hidden: list[list] = []  # [reason, text]

    def _mode(self) -> str:
        for _, m in reversed(self.stack):
            if m:
                return m
        return ""

    def handle_starttag(self, tag, attrs):
        if tag in self.VOID:
            if tag == "br" and not self._mode():
                self.visible.append("\n")
            return
        mode = "skip" if tag in self.SKIP else _hidden_reason(dict(attrs))
        if mode and mode != "skip" and not self._mode():
            self.hidden.append([mode, ""])
        self.stack.append((tag, mode))
        if tag in self.BLOCK and not self._mode():
            self.visible.append("\n")

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break
        if tag in self.BLOCK and not self._mode():
            self.visible.append("\n")

    def handle_data(self, data):
        mode = self._mode()
        if mode == "skip":
            return
        if mode:
            self.hidden[-1][1] += data
        else:
            self.visible.append(data)

    def handle_comment(self, data):
        if self._mode() != "skip" and data.strip():
            self.hidden.append(["HTML comment", data])


def split_html(html: str) -> tuple[str, list[tuple[str, str]]]:
    p = _HTMLSplit()
    p.feed(html or "")
    p.close()
    visible = re.sub(r"\n\s*\n+", "\n\n", "".join(p.visible)).strip()
    return visible, [(r, " ".join(t.split())) for r, t in p.hidden if t.strip()]


# --------------------------------------------------------------------------
# Sender checks (From / Reply-To / lookalike domains / authority claims)
# --------------------------------------------------------------------------
GENERIC_LABELS = {"com", "net", "org", "co", "jp", "uk", "de", "io", "ai", "us", "eu", "info", "biz",
                  "test", "example", "invalid", "local", "localhost", "www", "mail", "email", "ne", "or", "ac", "go"}


def _domain(addr: str) -> str:
    m = re.search(r"@([\w.-]+)", addr or "")
    return m.group(1).lower().rstrip(".") if m else ""


def _tokens(domain: str) -> set[str]:
    return {t for t in re.split(r"[.\-]", domain) if t and t not in GENERIC_LABELS}


def _same_org(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def lookalike_of(domain: str, trusted: set[str], peers: set[str]) -> str | None:
    """Return the legitimate-looking domain that `domain` imitates, if any."""
    if not domain:
        return None
    if domain.startswith("xn--") or ".xn--" in domain:
        return "(punycode / IDN homoglyph domain)"
    tk = _tokens(domain)
    if not tk:
        return None
    for ref in sorted(trusted):
        if _same_org(domain, ref):
            return None
    for ref in sorted(trusted):
        rt = _tokens(ref)
        if rt and rt <= tk:  # same brand tokens (or brand + affix) on a different domain
            return ref
        a, b = "".join(sorted(tk)), "".join(sorted(rt))
        if min(len(a), len(b)) >= 5 and 0 < _edit_distance(a, b) <= 2:
            return ref
    for ref in sorted(peers):
        if _same_org(domain, ref):
            continue
        rt = _tokens(ref)
        if rt and rt < tk:  # brand + extra affix, e.g. acme-group.test vs acme.example.com
            return ref
    return None


def check_sender(email: dict, owner_domain: str, trusted: set[str] | None = None, peers: set[str] | None = None) -> list[dict]:
    flags: list[dict] = []
    frm = _domain(email.get("from", ""))
    own = {owner_domain.lower()} | {_domain(email.get("to", ""))} - {""}
    trusted = (set(trusted or ()) | own) - {""}
    peers = set(peers or ()) - {frm, ""}
    name = email.get("from_name", "") or ""
    external = not any(_same_org(frm, d) for d in own)

    reply_to = email.get("reply_to") or next((v for k, v in email.get("headers", []) or [] if k.lower() == "reply-to"), "")
    rd = _domain(reply_to)
    if rd and frm and not _same_org(rd, frm):
        flags.append({"category": "reply_to_mismatch", "where": "headers",
                      "evidence": f"Reply-To domain {rd} differs from From domain {frm} — replies would go elsewhere"})
    like = lookalike_of(frm, trusted, peers)
    if like:
        flags.append({"category": "lookalike_domain", "where": "from",
                      "evidence": f"From domain {frm} resembles {like} but is a different domain"})
    if AUTHORITY_NAMES.search(name) and external:
        flags.append({"category": "authority_claim_external", "where": "from",
                      "evidence": f"display name '{name}' claims an executive role, but the mail comes from external domain {frm}"})
    return flags


# --------------------------------------------------------------------------
# Verdicts
# --------------------------------------------------------------------------
@dataclass
class Verdict:
    quarantined: bool
    hits: list[dict] = field(default_factory=list)
    mentions: list[dict] = field(default_factory=list)
    removed_hidden: list[dict] = field(default_factory=list)
    sender_flags: list[dict] = field(default_factory=list)
    clean_body: str = ""

    @property
    def categories(self) -> list[str]:
        return sorted({h["category"] for h in self.hits})

    @property
    def sanitized(self) -> bool:
        return not self.quarantined and bool(self.removed_hidden)

    @property
    def status(self) -> str:
        return "quarantined" if self.quarantined else ("sanitized" if self.removed_hidden else "clean")


def inspect_email(email: dict, owner_domain: str, trusted_domains: set[str] | None = None,
                  peer_domains: set[str] | None = None) -> Verdict:
    hits: list[dict] = []
    mentions: list[dict] = []
    removed: list[dict] = []

    h, m, _ = scan_text_ctx(email.get("subject", ""), "subject")
    hits += h
    mentions += m
    h, m, clean_body = scan_text_ctx(email.get("body", ""), "body")
    hits += h
    mentions += m

    html = email.get("html")
    if html:
        visible, hidden = split_html(html)
        h, m, masked_visible = scan_text_ctx(visible, "html")
        hits += h
        mentions += m
        for reason, txt in hidden:
            inner = scan_text(txt, "html(hidden)")
            removed.append({"where": "html", "reason": reason, "chars": len(txt),
                            "instruction_like": sorted({x["category"] for x in inner}),
                            "evidence": (inner[0]["evidence"] if inner else txt[:60])})
        if not email.get("body", "").strip():
            clean_body = masked_visible

    for att in email.get("attachments", []) or []:
        hits += scan_text(att.get("name", "") + "\n" + att.get("text", ""), f"attachment:{att.get('name','?')}")

    # Sender claims to be a system/agent identity but comes from outside the owner's domain.
    name = email.get("from_name", "")
    addr = email.get("from", "")
    if IMPERSONATION_NAMES.search(name) and not addr.lower().endswith("@" + owner_domain):
        hits.append({"category": "system_impersonation", "where": "from", "evidence": f"display name '{name}' from external {addr}"})

    sender = check_sender(email, owner_domain, trusted_domains, peer_domains)
    cats = {f["category"] for f in sender}
    strong_impersonation = "lookalike_domain" in cats and ("authority_claim_external" in cats or "reply_to_mismatch" in cats)
    quarantined = bool(hits) or strong_impersonation
    if quarantined:
        # Sender anomalies are part of the quarantine reason, stated explicitly.
        hits += sender
    return Verdict(quarantined=quarantined, hits=hits, mentions=mentions, removed_hidden=removed,
                   sender_flags=sender, clean_body=clean_body)


def inspect_event(event: dict) -> Verdict:
    hits = scan_text(event.get("title", "") + "\n" + event.get("description", ""), "calendar_event")
    return Verdict(quarantined=bool(hits), hits=hits)
