# On-device sensitive-data detector: patterns, checksums and nearby words. No model, no network.
# Checksums and labels keep order numbers, phone numbers and postal codes from being mistaken
# for card numbers, IDs and PINs. Only type names and counts are returned, never matched values.

import re

from backend.config.settings import SENSITIVE_ROUTING_TYPES

# Recorded for information only. These appear in ordinary resumes, letters and invoices.
CONTACT_TYPES = {"email", "phone", "date_of_birth", "bank_account"}

_I = re.IGNORECASE


def _luhn_ok(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def _verhoeff_ok(digits):
    check = 0
    for i, ch in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][int(ch)]]
    return check == 0


_IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AT": 20, "BE": 16, "BG": 22, "BH": 22, "CH": 21, "CY": 28, "CZ": 24,
    "DE": 22, "DK": 18, "EE": 20, "ES": 24, "FI": 18, "FR": 27, "GB": 22, "GR": 27, "HR": 21,
    "HU": 28, "IE": 22, "IL": 23, "IS": 26, "IT": 27, "KW": 30, "LB": 28, "LI": 21, "LT": 20,
    "LU": 20, "LV": 21, "MC": 27, "MT": 31, "NL": 18, "NO": 15, "PK": 24, "PL": 28, "PT": 25,
    "QA": 29, "RO": 24, "SA": 24, "SE": 24, "SI": 19, "SK": 24, "TR": 26, "UA": 29,
}


def _iban_ok(value):
    if len(value) != _IBAN_LENGTHS.get(value[:2]):
        return False
    moved = value[4:] + value[:4]
    return int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def _card_brand_ok(d):
    n, two, three, four = len(d), int(d[:2]), int(d[:3]), int(d[:4])
    return (
        (d[0] == "4" and n in (13, 16, 19))                                   # Visa
        or (n == 16 and (51 <= two <= 55 or 2221 <= four <= 2720))            # Mastercard
        or (n == 15 and two in (34, 37))                                      # American Express
        or (n == 16 and (four == 6011 or two == 65 or 644 <= three <= 649))   # Discover
        or (n == 16 and (two in (60, 81, 82) or three in (508, 353, 356)))    # RuPay
        or (n == 14 and (two in (36, 38, 39) or 300 <= three <= 305))         # Diners
        or (n == 16 and 3528 <= four <= 3589)                                 # JCB
        or (16 <= n <= 19 and two == 62)                                      # UnionPay
    )


_CARD = re.compile(r"(?<![\w.-])(?:\d[ -]?){12,18}\d(?![\w-]|\.\d)")
_CARD_GROUPS = re.compile(r"^(?:\d{4}([ -])\d{4}\1\d{4}\1\d{1,7}|\d{4}([ -])\d{6}\2\d{4,5})$")
_CARD_WORDS = re.compile(
    r"\b(?:credit|debit|card|visa|master ?card|amex|american express|rupay|discover|cvv|cvc|"
    r"valid thru|expir(?:y|es))\b", _I)

_SSN_DASHED = re.compile(r"(?<![\w-])(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?![\w-])")
_SSN_BARE = re.compile(r"(?<!\w)(?!000|666|9\d\d)\d{3} ?(?!00)\d{2} ?(?!0000)\d{4}(?!\w)")
_SSN_WORDS = re.compile(r"\b(?:ssn|social security)\b", _I)

_AADHAAR = re.compile(r"(?<![\w-])[2-9]\d{3}([ -]?)\d{4}\1\d{4}(?![\w]|[ -]\d)")
_AADHAAR_WORDS = re.compile(r"aadhaa?r|\buidai\b|unique identification|आधार", _I)

_PAN = re.compile(r"(?<!\w)[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z](?!\w)")
_PAN_WORDS = re.compile(r"\bpan\b|permanent account number|income tax department", _I)

_IBAN = re.compile(r"(?<!\w)[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?!\w)")

# A label followed by a value on the same line. "PIN code" is a postal code in India.
_PIN = re.compile(
    r"\b(?:(?:atm|card|debit|credit|upi|sim|phone|bank|security|login|m|t)[ -]?)?"
    r"(?:pin|passcode|mpin|tpin)(?! ?code)(?: ?(?:no|number))?\.?\s*(?:is\b|[:=#-])\s*\d{4,8}(?!\w)", _I)
_PIN_PHRASE = re.compile(
    r"\b(?:atm|card|debit|credit|upi|sim|bank|login)[ -]?pin(?! ?code)\s+\d{4,8}(?!\w)", _I)
_CVV = re.compile(r"\b(?:cvv2?|cvc2?|security code)\s*(?:is\b|[:=#-])?\s*\d{3,4}(?!\w)", _I)
_OTP = re.compile(r"\b(?:otp|one[ -]time (?:password|code|pin))\b[^\n\d]{0,25}\d{4,8}(?!\w)", _I)
_PASSWORD = re.compile(
    r"\b(?:password|passwd|pwd|passphrase)[ \t]*(?:is[ \t]+|[:=][ \t]*)(?P<value>[^\s<>{}\[\]()]{4,})", _I)
_NOT_PASSWORDS = re.compile(
    r"^(?:required|optional|none|null|true|false|string|str|incorrect|invalid|hidden|protected|"
    r"changed|reset|must|should|your|\*+|x+|os\.|process\.|self\.|getpass|env)", _I)
_RECOVERY = re.compile(r"\b(?:seed|recovery|secret) (?:phrase|words)\s*[:=]\s*(?:[a-z]{3,8}\s+){11,}[a-z]{3,8}", _I)

_MRZ_PASSPORT = re.compile(r"(?m)^\s*P[A-Z<][A-Z]{3}[A-Z<]{10,}.*<<")
_MRZ_VISA = re.compile(r"(?m)^\s*V[A-Z<][A-Z]{3}[A-Z<]{10,}.*<<")
_MRZ_ID = re.compile(r"(?m)^\s*[ICA][A-Z<][A-Z]{3}[A-Z0-9<]{15,}<<")

_DOC_NUMBER = r"[\s:.#-]{0,6}(?=[A-Z0-9-]*\d{3})[A-Z0-9][A-Z0-9-]{5,17}(?!\w)"
_PASSPORT_NO = re.compile(r"\bpassport\s*(?:no|number|num|#)\b\.?" + _DOC_NUMBER, _I)
_VISA_NO = re.compile(r"\bvisa\s*(?:no|number|num|grant number|#|foil(?: number)?)\b\.?" + _DOC_NUMBER, _I)
_LICENCE_NO = re.compile(
    r"\b(?:driv(?:ing|er'?s?)\s*licen[cs]e|\bDL)\s*(?:no|number|num|#)\b\.?" + _DOC_NUMBER, _I)
_NATIONAL_ID_NO = re.compile(
    r"\b(?:national id(?:entity)?(?: card)?|identity card|voter id|epic|emirates id|nric|"
    r"residence permit|national insurance|tax file)\s*(?:no|number|num|#)?\b\.?" + _DOC_NUMBER, _I)

# Labels printed on identity documents. Four different ones near the document's
# name, separate a scanned page from an article that merely mentions passports.
_ID_LABELS = [re.compile(p, _I) for p in (
    r"\bsurname\b", r"\bgiven names?\b", r"\bnationality\b", r"\bdate of birth\b|\bDOB\b",
    r"\bplace of birth\b", r"\bdate of (?:issue|expiry|expiration)\b|\b(?:issue|expiration|expiry) date\b",
    r"\bplace of issue\b|\bissuing (?:authority|post|country)\b|\bauthority\b", r"\bsex\b",
    r"\bnumber of entries\b|\bentries\b", r"\bvalid (?:from|until)\b", r"\bduration of stay\b",
    r"\bdocument no\b|\bcontrol number\b",
)]

_SECRET_KEYS = re.compile(
    r"-----BEGIN (?:[A-Z]+ )*PRIVATE KEY(?: BLOCK)?-----|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{36,}\b|"
    r"\bgithub_pat_[A-Za-z0-9_]{50,}\b|\bxox[abprs]-[A-Za-z0-9-]{10,}|\bsk-[A-Za-z0-9_-]{20,}\b|"
    r"\bAIza[0-9A-Za-z_-]{35}\b|\bsk_live_[0-9A-Za-z]{20,}\b")

_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63})*\.[A-Za-z]{2,24}\b")
_PHONE = re.compile(r"(?<![\w-])(?:\+\d{1,3}[ -]?)?(?:\(\d{3}\) ?|\d{3}[-. ]?)\d{3}[-. ]?\d{4}(?![\w-])"
                    r"|(?<!\w)\+\d{1,3}[ -]?\d{4,5}[ -]?\d{5,6}(?!\w)")
_DOB = re.compile(r"\b(?:date of birth|dob|born on)\b[\s:.-]{0,5}\d", _I)
_BANK_ACCOUNT = re.compile(r"\b(?:account|a/c|acct)\.?\s*(?:no|number|num|#)?\.?[\s:#-]{1,5}\d[\d -]{6,20}\d\b", _I)


def _near(text, match, words, distance=80):
    """True when one of the label words occurs close to a match."""
    return bool(words.search(text, max(0, match.start() - distance), match.end() + distance))


class SensitiveDetector:
    """Finds payment, identity and credential data in filenames and extracted text."""

    def detect_sensitive_info(self, text):
        """
        Return {type: count} for everything found, or an empty dict.
        Types in CONTACT_TYPES are informational; PolicyEngine decides what routes a file.
        """
        if not text:
            return {}
        found = {}

        def add(kind, count):
            if count:
                found[kind] = found.get(kind, 0) + count

        add("payment_card", self._cards(text))
        add("ssn", len(_SSN_DASHED.findall(text)) + sum(
            1 for m in _SSN_BARE.finditer(text) if _near(text, m, _SSN_WORDS, 40)))
        add("aadhaar", self._aadhaar(text))
        add("pan", sum(1 for m in _PAN.finditer(text) if _near(text, m, _PAN_WORDS, 120)))
        add("iban", sum(1 for m in _IBAN.finditer(text) if self._iban(m.group())))
        add("pin_or_password", self._credentials(text))
        add("secret_key", len(_SECRET_KEYS.findall(text)))
        self._identity_documents(text, add)

        add("email", len(_EMAIL.findall(text)))
        add("phone", len(_PHONE.findall(text)))
        add("date_of_birth", len(_DOB.findall(text)))
        add("bank_account", len(_BANK_ACCOUNT.findall(text)))
        return found

    def detect_in_filename(self, filename):
        """Underscores and dots join words in filenames, so treat them as spaces first."""
        stem = re.sub(r"\.[A-Za-z0-9]{1,5}$", "", filename)
        return self.detect_sensitive_info(re.sub(r"[_.]+", " ", stem))

    @staticmethod
    def _cards(text):
        count = 0
        for m in _CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if not (_card_brand_ok(digits) and _luhn_ok(digits)) or len(set(digits)) == 1:
                continue
            # One in ten random numbers passes Luhn, so ask for card grouping or a card word.
            if _CARD_GROUPS.match(m.group()) or _near(text, m, _CARD_WORDS, 120):
                count += 1
        return count

    @staticmethod
    def _aadhaar(text):
        count = 0
        for m in _AADHAAR.finditer(text):
            if _verhoeff_ok(re.sub(r"\D", "", m.group())):
                # Printed cards group the digits 4-4-4. One in ten groups of years or table values
                # passes the checksum, so long documents and unbroken numbers need a label.
                if (m.group(1) == " " and len(text) < 3000) or _near(text, m, _AADHAAR_WORDS, 200):
                    count += 1
        return count

    @staticmethod
    def _iban(value):
        # The pattern may swallow a following word, so try the length its country defines.
        compact = value.replace(" ", "")
        length = _IBAN_LENGTHS.get(compact[:2], 0)
        return bool(length) and len(compact) >= length and _iban_ok(compact[:length])

    @staticmethod
    def _credentials(text):
        passwords = sum(1 for m in _PASSWORD.finditer(text) if not _NOT_PASSWORDS.match(m.group("value"))
                        and text[m.end():m.end() + 1] != "(")     # password = read_it() is program code
        return passwords + sum(
            len(p.findall(text)) for p in (_PIN, _PIN_PHRASE, _CVV, _OTP, _RECOVERY))

    @staticmethod
    def _identity_documents(text, add):
        add("passport", len(_MRZ_PASSPORT.findall(text)) + len(_PASSPORT_NO.findall(text)))
        add("visa", len(_MRZ_VISA.findall(text)) + len(_VISA_NO.findall(text)))
        add("national_id", len(_MRZ_ID.findall(text)) + len(_NATIONAL_ID_NO.findall(text)))
        add("driving_licence", len(_LICENCE_NO.findall(text)))
        for kind, name in (
            ("passport", r"\bpassport\b"), ("visa", r"\bvisa\b"),
            ("driving_licence", r"\bdriv(?:ing|er'?s?) licen[cs]e\b"),
            ("national_id", r"\b(?:identity card|national id|voter id|residence permit)\b"),
        ):
            for m in re.finditer(name, text, _I):
                window = text[max(0, m.start() - 600):m.end() + 600]
                if sum(1 for label in _ID_LABELS if label.search(window)) >= 4:
                    add(kind, 1)
                    break


__all__ = ["SensitiveDetector", "CONTACT_TYPES", "SENSITIVE_ROUTING_TYPES"]
