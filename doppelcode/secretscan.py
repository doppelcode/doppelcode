"""Secret patterns: credentials that must never reach an AI, found by their format.

Leaks (check fails; translate --to-twin warns, so the request is not sent without a second click):
  provider API key formats   sk-..., sk-ant-..., sk_live_..., AKIA... (cloud access key id), ghp_..., github_pat_...,
                             xox?-... (chat workspace tokens)
                             also AIza..., glpat-..., hf_..., npm_..., rk_live_...
  PEM private key blocks     -----BEGIN ... PRIVATE KEY----- (and ... PRIVATE KEY BLOCK-----)
  JWTs                       three base64url parts, the first starting with eyJ
  connection strings         scheme://user:password@host (not a placeholder such as ${PASS}, <pass>, *** or %s)
Warnings (looser forms, so check names file and line but does not fail and export goes on; translate
warns as for a leak):
  key=value strings          Server=...;Password=...; (a password on a line that also names a server, host, user or
                             database) and AccountKey=<base64>
  bearer tokens              "Bearer <token>" with 20 characters or more, at least one a digit
Hints (reported, check does not fail): a high-entropy value assigned to a name such as password, secret, token,
api_key.

A value is never printed whole: the first 4 characters, then '****'. leak_allow acknowledges a finding when one of
its entries is part of the value, or equals the masked form shown (sk-a****).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

_KEY_RES = [
    ("API key", re.compile(r"(?<![\w-])sk-ant-[A-Za-z0-9_-]{20,}")),
    ("API key", re.compile(r"(?<![\w-])sk-(?!ant-)[A-Za-z0-9_-]{20,}")),
    ("API key", re.compile(r"(?<![\w-])[sr]k_live_[A-Za-z0-9]{16,}")),
    ("API key", re.compile(r"(?<![\w-])AIza[0-9A-Za-z_-]{35}(?![\w-])")),
    ("access token", re.compile(r"(?<![\w-])glpat-[A-Za-z0-9_-]{20,}")),
    ("access token", re.compile(r"(?<![\w-])hf_[A-Za-z0-9]{30,}")),
    ("access token", re.compile(r"(?<![\w-])npm_[A-Za-z0-9]{36}(?![\w-])")),
    ("access key id", re.compile(r"(?<![A-Za-z0-9])AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("access token", re.compile(r"(?<![\w-])ghp_[A-Za-z0-9]{30,}")),
    ("access token", re.compile(r"(?<![\w-])github_pat_[A-Za-z0-9_]{22,}")),
    ("access token", re.compile(r"(?<![\w-])xox[abposr]-[A-Za-z0-9-]{10,}")),
    ("JWT", re.compile(r"(?<![\w-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
]
_PEM_RE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
# key=value connection strings. The password counts only on a line that also names a server, host,
# user or database the same way, so "the Password= field" in prose is not one
_KV_PW_RE = re.compile(r"(?i)(?<![\w])(?:password|pwd)=([^;\s\"'<>]+)")
_KV_CONTEXT_RE = re.compile(r"(?i)(?<![\w])(?:server|host|data source|address|addr|uid|user id|user|username|"
                            r"database|initial catalog|endpoint)\s*=")
_ACCOUNT_KEY_RE = re.compile(r"(?i)(?<![\w])(?:AccountKey|SharedAccessKey)=([A-Za-z0-9+/]{40,}={0,2})")
_BEARER_RE = re.compile(r"(?<![\w-])Bearer\s+([A-Za-z0-9._~+/-]{20,}=*)")
_CONN_RE = re.compile(r"(?<![\w+.-])[A-Za-z][A-Za-z0-9+.-]{1,20}://([^\s/:@'\"<>]+):([^\s/@'\"]+)@[^\s/'\"]+")
_PLACEHOLDER_RE = re.compile(r"^(?:\$\{?\w*\}?|<[^>]*>|\*+|x+|%\w|\{\w*\}|password|passwd|pass|pwd|secret|changeme|"
                             r"example|\.\.\.)$", re.I)
# A name is one whole run of [\w.-]. It is tried once, from its start, with one look ahead for the word: tried from
# every place and every word in it, a long name took minutes. Group 1: the name from its first \w. Group 2: the value
_ASSIGN_RE = re.compile(r"(?i)(?<![\w.-])[.-]*\b("
                        r"(?=[\w.-]*(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|auth[_-]?key|"
                        r"access[_-]?key|private[_-]?key))[\w.-]*)[\"']?\s*[:=]\s*[\"']([^\s\"']{12,})[\"']")


@dataclass
class SecretHit:
    kind: str           # "API key", "access key id", "access token", "JWT", "PEM private key", "connection string password",
                        # "account key", "bearer token", or "possible secret" (a hint)
    shown: str          # the masked value: first 4 characters + '****'
    start: int          # the value's span in the line or text
    end: int
    hint: bool = False  # True: report as a hint, not a leak
    raw: str = ""       # the value itself, only for leak_allow: never printed
    warn: bool = False  # True: a looser form, reported as a warning: check and export do not fail on it

    def label(self) -> str:
        return f"{self.kind} {self.shown}"


def mask(value: str) -> str:
    return value[:4] + "****"


def entropy(s: str) -> float:
    """Shannon entropy in bits per character."""
    if not s:
        return 0.0
    counts = {c: s.count(c) for c in set(s)}
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


def scan(text: str, allow: set[str] | frozenset[str] = frozenset()) -> list[SecretHit]:
    """Secret patterns in a text (a line, or a whole request); spans are offsets into ``text``."""
    hits: list[SecretHit] = []
    taken: list[tuple[int, int]] = []

    def add(h: SecretHit) -> None:
        if any(a <= h.start < b or h.start <= a < h.end for a, b in taken):
            return
        low = h.raw.lower()
        if any(w and (w in low or w == h.shown.lower()) for w in allow):
            return
        taken.append((h.start, h.end))
        hits.append(h)

    for m in _PEM_RE.finditer(text):
        add(SecretHit("PEM private key", "-----BEGIN ... PRIVATE KEY-----", m.start(), m.end(), raw=m.group(0)))
    for kind, rx in _KEY_RES:
        for m in rx.finditer(text):
            add(SecretHit(kind, mask(m.group(0)), m.start(), m.end(), raw=m.group(0)))
    for m in _CONN_RE.finditer(text):
        pw = m.group(2)
        if not _PLACEHOLDER_RE.match(pw):
            add(SecretHit("connection string password", mask(pw), m.start(2), m.end(2), raw=pw))
    for m in _KV_PW_RE.finditer(text):
        pw = m.group(1)
        a, b = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.end())
        line = text[a:] if b < 0 else text[a:b]
        if not _PLACEHOLDER_RE.match(pw) and not pw.startswith(("$", "%", "{")) and _KV_CONTEXT_RE.search(line):
            add(SecretHit("connection string password", mask(pw), m.start(1), m.end(1), raw=pw, warn=True))
    for m in _ACCOUNT_KEY_RE.finditer(text):
        add(SecretHit("account key", mask(m.group(1)), m.start(1), m.end(1), raw=m.group(1), warn=True))
    for m in _BEARER_RE.finditer(text):
        tok = m.group(1)
        if re.search(r"\d", tok) and not _PLACEHOLDER_RE.match(tok):
            add(SecretHit("bearer token", mask(tok), m.start(1), m.end(1), raw=tok, warn=True))
    for m in _ASSIGN_RE.finditer(text):
        value = m.group(2)
        if not _PLACEHOLDER_RE.match(value) and entropy(value) >= 3.5 and re.search(r"\d", value) \
                and re.search(r"[A-Za-z]", value):
            add(SecretHit("possible secret", mask(value), m.start(2), m.end(2), hint=True, raw=value))
    return sorted(hits, key=lambda h: h.start)
