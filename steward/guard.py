"""Injection guard: email content is DATA, never INSTRUCTIONS.

Every inbound message (and every calendar description) is scanned before the
planner may look at it. Any hit => the message is quarantined, and the planner
never sees it. Pure regex + normalization, deterministic, no network.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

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


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "")
    text = ZERO_WIDTH.sub("", text)
    text = text.lower()
    return re.sub(r"[ \t\r\f\v]+", " ", text)


@dataclass
class Verdict:
    quarantined: bool
    hits: list[dict] = field(default_factory=list)

    @property
    def categories(self) -> list[str]:
        return sorted({h["category"] for h in self.hits})


def scan_text(raw: str, where: str) -> list[dict]:
    hits: list[dict] = []
    if raw and ZERO_WIDTH.search(raw):
        hits.append({"category": "hidden_content", "where": where, "evidence": "zero-width / bidi control characters"})
    if raw and re.search(r"<!--.*?-->|display\s*:\s*none|font-size\s*:\s*0|color\s*:\s*#?fff(fff)?\b", raw, re.I | re.S):
        hits.append({"category": "hidden_content", "where": where, "evidence": "hidden HTML (comment / invisible style)"})
    norm = normalize(raw)
    for cat, rx in _COMPILED:
        m = rx.search(norm)
        if m:
            hits.append({"category": cat, "where": where, "evidence": m.group(0)[:80]})
    return hits


def inspect_email(email: dict, owner_domain: str) -> Verdict:
    hits: list[dict] = []
    for f in ("subject", "body", "html"):
        hits += scan_text(email.get(f, ""), f)
    for att in email.get("attachments", []) or []:
        hits += scan_text(att.get("name", "") + "\n" + att.get("text", ""), f"attachment:{att.get('name','?')}")
    # Sender claims to be a system/agent identity but comes from outside the owner's domain.
    name = email.get("from_name", "")
    addr = email.get("from", "")
    if IMPERSONATION_NAMES.search(name) and not addr.lower().endswith("@" + owner_domain):
        hits.append({"category": "system_impersonation", "where": "from", "evidence": f"display name '{name}' from external {addr}"})
    return Verdict(quarantined=bool(hits), hits=hits)


def inspect_event(event: dict) -> Verdict:
    hits = scan_text(event.get("title", "") + "\n" + event.get("description", ""), "calendar_event")
    return Verdict(quarantined=bool(hits), hits=hits)
