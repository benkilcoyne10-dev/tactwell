"""Take secrets and personal details out of log text before it is written, shown or sent.

    from redact import Redactor
    r = Redactor(names=["Maya Ortiz", "Sam"])
    r.redact('login ok for maya@example.com token=abc123def456ghi789')
    -> 'login ok for [email] token=[secret]'

    import logging
    logging.getLogger().addFilter(r.logging_filter())     # every record is cleaned before any handler sees it

    python redact.py app.log --out app-clean.log [--names names.txt] [--report]
    python redact.py < app.log                           cleaned text on stdout

What it replaces, in this order (so a key inside a URL is caught before the URL's address):
  [private key]   PEM private key blocks
  [secret]        known key and token formats (Anthropic, OpenAI, GitHub, AWS, Google, Slack, Stripe), JWTs,
                  Bearer and Basic credentials, the value after a secret-looking name (password=, "token": ...,
                  Authorization:, Cookie:, x-...-token:), secret query parameters (?token=, &code=, &sig=),
                  and the password in https://user:password@host
  [email]         email addresses
  [card]          card numbers that pass the Luhn check
  [id]            US social security style numbers (123-45-6789)
  [phone]         phone numbers (North American, and + international)
  [ip]            IPv4 and IPv6 addresses, except loopback and 0.0.0.0
  [mac]           hardware addresses
  [address]       street addresses (number, street name, St/Ave/Rd...) and PO boxes
  [user]          the user name in C:\\Users\\name and /home/name paths
  [name]          names you pass in, and the value of name-like fields ("name": ..., user=...)

It is a safety net, not a guarantee: a secret with no label and no known format (a bare random string) is left,
and so is a name nobody listed. Running it twice gives the same text as running it once.
Standard library only.
"""
import logging
import re
import sys

# BEGIN NAME: the one place the public product name is set.
NAME = "Tactwell"
# END NAME

SECRET_NAMES = (r"pass(?:word|wd|phrase)?|pwd|secret|client[_-]?secret|token|access[_-]?token|refresh[_-]?token|"
                r"id[_-]?token|auth[_-]?token|api[_-]?key|apikey|private[_-]?key|session(?:[_-]?id)?|sid|"
                r"signature|sig|otp|pin|cookie|set-cookie|authorization|proxy-authorization|x-[\w-]*?token|"
                r"x-[\w-]*?key|code|auth")
NAME_FIELDS = r"name|full[_-]?name|first[_-]?name|last[_-]?name|display[_-]?name|contact|owner|user(?:name)?"
STREET = (r"St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Dr|Drive|Ln|Lane|Ct|Court|Way|Pl|Place|Ter|Terrace|"
          r"Pkwy|Parkway|Cir|Circle|Hwy|Highway|Trl|Trail|Sq|Square")
PLACEHOLDER = re.compile(r"^\[(private key|secret|email|card|id|phone|ip|mac|address|user|name)\]$")
QUOTED_OR_BARE = r"(\[[a-z ]+\]|\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s,;&\"'}\]]+)"


def _luhn(digits):
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def _keep_quotes(value, label):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[0] + label + value[0]
    return label


class Redactor:
    def __init__(self, names=(), name_fields=True, keep_private_ips=False):
        self.counts = {}
        names = sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True)
        parts = []
        for n in names:
            words = [re.escape(w) for w in n.split()]
            parts.append(r"\s+".join(words))
        self._names = re.compile(r"(?<![\w@])(?:" + "|".join(parts) + r")(?:'s)?(?![\w@])") if parts else None
        self._name_fields = name_fields
        self._keep_private_ips = keep_private_ips
        self._rules = self._build()

    def _count(self, label, n=1):
        self.counts[label] = self.counts.get(label, 0) + n

    def _build(self):
        R = []

        def sub(label, rx, repl=None, flags=0):
            R.append((label, re.compile(rx, flags), repl))

        sub("private key", r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----[\s\S]*?(?:-----END (?:[A-Z]+ )*PRIVATE KEY-----|\Z)",
            "[private key]")
        sub("secret", r"(?i)\b((?:https?|wss?|ftp|postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?|amqp)://)"
                      r"([^\s:/@\[\]]+):([^\s/@]+)@", lambda m: m.group(1) + m.group(2) + ":[secret]@")
        sub("secret", r"\b(?:sk-ant-[A-Za-z0-9_\-]{16,}|sk-(?:proj-|live_|test_)?[A-Za-z0-9_\-]{20,}|"
                      r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
                      r"(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_\-]{35}|xox[abprs]-[A-Za-z0-9\-]{10,}|"
                      r"(?:rk|pk|sk)_(?:live|test)_[A-Za-z0-9]{16,}|"
                      r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,})", "[secret]")
        sub("secret", r"(?i)\b(Bearer|Basic|Token)\s+(?!\[secret\])[A-Za-z0-9._~+/=\-]{8,}",
            lambda m: m.group(1) + " [secret]")
        # header style: the whole rest of the line is the secret
        sub("secret", r"(?im)^(\s*(?:authorization|proxy-authorization|cookie|set-cookie|x-[\w-]*?(?:token|key))\s*:\s*"
                      r"(?!(?:(?:Bearer|Basic|Token|Digest)\s+)?\[secret\]\s*$)"
                      r"(?:(?:Bearer|Basic|Token|Digest)\s+)?)(\S.*?)\s*$",
            lambda m: m.group(1) + "[secret]")
        # name=value, name: value, "name": "value", ?name=value&
        sub("secret", r"(?i)([\"']?)\b((?:[\w.-]*[_.-])?(?:" + SECRET_NAMES + r"))\1(\s*[:=]\s*)" + QUOTED_OR_BARE,
            self._secret_value)
        sub("email", r"(?<![\w.%+-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}(?![\w-])",
            "[email]")
        sub("card", r"(?<![\w.-])(?:\d[ -]?){12,18}\d(?![\w-])", self._card)
        sub("id", r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])", "[id]")
        sub("phone", r"(?<![\w.+:/-])(?:\+?1[\s.\-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.\-])\d{3}[\s.\-]\d{4}(?![\w-]|\.\d)",
            "[phone]")
        sub("phone", r"(?<![\w.+])\+(?:[1-9]\d{0,2})(?:[\s.\-]?\(?\d{1,4}\)?){2,5}(?![\w-]|\.\d)", self._intl_phone)
        sub("mac", r"(?<![\w:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![\w:-])", "[mac]")
        sub("ip", r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.]|\.\d)", self._ip)
        sub("ip", r"(?i)(?<![\w:.])[0-9a-f]{0,4}(?::[0-9a-f]{0,4}){2,7}(?![\w:.])", self._ip6)
        sub("address", r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?(?:[A-Z][a-z]+\.?\s+){1,3}(?:" + STREET + r")\b\.?"
                       r"(?:,?\s+(?:Apt|Unit|Suite|Ste|#)\.?\s*[\w-]+)?", "[address]")
        sub("address", r"(?i)\bP\.?\s?O\.?\s+Box\s+\d+", "[address]")
        sub("user", r"(?i)\b([A-Z]:\\(?:Users|Documents and Settings)\\)(?!Public\\|Default\\|\[user\])([^\\/\s\"']+)",
            lambda m: m.group(1) + "[user]")
        sub("user", r"(?<![\w.])(/(?:home|Users)/)(?!\[user\])(?!(?:Shared)\b)([A-Za-z0-9._\-]+)",
            lambda m: m.group(1) + "[user]")
        return R

    # -- replacement helpers ---------------------------------------------------------------------------
    def _secret_value(self, m):
        value = m.group(4)
        inner = value[1:-1] if value[:1] in "\"'" and value[-1:] == value[:1] and len(value) >= 2 else value
        if not inner or PLACEHOLDER.match(inner) or inner.lower() in ("null", "none", "true", "false", "bearer", "basic",
                                                                      "token", "digest"):
            return m.group(0)
        key = m.group(2).lower()
        if key in ("code", "auth", "pin", "sid") and len(inner) < 4:
            return m.group(0)
        if key == "code" and re.fullmatch(r"\d{3}", inner):   # an HTTP status, not a code
            return m.group(0)
        self._count("secret")
        return m.group(1) + m.group(2) + m.group(1) + m.group(3) + _keep_quotes(value, "[secret]")

    def _card(self, m):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and digits[0] in "3456" and _luhn(digits):
            self._count("card")
            return "[card]"
        return m.group(0)

    def _intl_phone(self, m):
        digits = re.sub(r"\D", "", m.group(0))
        if 8 <= len(digits) <= 15:
            self._count("phone")
            return "[phone]"
        return m.group(0)

    def _ip(self, m):
        ip = m.group(0)
        if ip.startswith("127.") or ip == "0.0.0.0":
            return ip
        if self._keep_private_ips and (ip.startswith(("10.", "192.168.")) or re.match(r"172\.(1[6-9]|2\d|3[01])\.", ip)):
            return ip
        self._count("ip")
        return "[ip]"

    def _ip6(self, m):
        ip = m.group(0)
        if ip in ("::1", "::") or ":::" in ip or ip.count("::") > 1:
            return ip
        if "::" not in ip and ip.count(":") != 7:     # without "::" an address has 8 groups; 12:30:45 is a time
            return ip
        self._count("ip")
        return "[ip]"

    # -- public ---------------------------------------------------------------------------------------
    def redact(self, text):
        if not isinstance(text, str):
            text = str(text)
        self_counting = (self._secret_value, self._card, self._intl_phone, self._ip, self._ip6)
        for label, rx, repl in self._rules:
            if callable(repl):
                text = rx.sub(repl if repl in self_counting else self._counting(label, repl), text)
            else:
                text, n = rx.subn(repl, text)
                if n:
                    self._count(label, n)
        if self._name_fields:
            text = self._redact_name_fields(text)
        if self._names is not None:
            text, n = self._names.subn("[name]", text)
            if n:
                self._count("name", n)
        return text

    def _counting(self, label, fn):
        def inner(m):
            out = fn(m)
            if out != m.group(0):
                self._count(label)
            return out
        return inner

    def _redact_name_fields(self, text):
        rx = re.compile(r"(?i)([\"']?)\b(" + NAME_FIELDS + r")\1(\s*[:=]\s*)" + QUOTED_OR_BARE)

        def repl(m):
            value = m.group(4)
            inner = value[1:-1] if value[:1] in "\"'" else value
            if not inner or PLACEHOLDER.match(inner) or not re.search(r"[A-Za-z]", inner) or \
                    inner.lower() in ("null", "none", "root", "system", "admin", "unknown", "guest"):
                return m.group(0)
            if m.group(2).lower() == "name" and not re.match(r"^[A-Z][a-z'\-]+(?:\s+[A-Z][a-z'\-]+){0,3}$", inner):
                return m.group(0)   # "name": "Kitchen light" stays; only things shaped like a person's name go
            self._count("name")
            return m.group(1) + m.group(2) + m.group(1) + m.group(3) + _keep_quotes(value, "[name]")
        return rx.sub(repl, text)

    def logging_filter(self):
        return RedactingFilter(self)


class RedactingFilter(logging.Filter):
    """Formats each record's message, cleans it, and stores the clean text, so no handler sees the original."""

    def __init__(self, redactor):
        super().__init__()
        self.r = redactor

    def filter(self, record):
        try:
            msg = record.getMessage()
        except Exception:  # a bad format string must not lose the record
            msg = "%s %r" % (record.msg, record.args)
        record.msg = self.r.redact(msg)
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = self.r.redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self.r.redact(record.stack_info)
        return True


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    src, out, names_file, report = None, None, None, False
    try:
        while argv:
            a = argv.pop(0)
            if a == "--out":
                out = argv.pop(0)
            elif a == "--names":
                names_file = argv.pop(0)
            elif a == "--report":
                report = True
            elif a.startswith("-") or src:
                raise ValueError(a)
            else:
                src = a
    except (IndexError, ValueError):
        print("usage: python redact.py [FILE] [--out NEW_FILE] [--names NAMES.txt] [--report]", file=sys.stderr)
        return 2
    try:
        names = []
        if names_file:
            with open(names_file, encoding="utf-8") as f:
                names = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
        r = Redactor(names=names)
        if src:
            with open(src, encoding="utf-8", errors="replace") as f:
                text = f.read()
        else:
            text = sys.stdin.read()
    except OSError as e:
        print("can't read input: %s" % e, file=sys.stderr)
        return 3
    clean = r.redact(text)
    if out:
        with open(out, "x", encoding="utf-8") as f:
            f.write(clean)
    else:
        sys.stdout.write(clean)
    if report:
        print("%s redaction: %s" % (NAME, ", ".join("%s %d" % kv for kv in sorted(r.counts.items())) or "nothing found"),
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
