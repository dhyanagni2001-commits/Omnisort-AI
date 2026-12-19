"""Sensitive-data detection: each type with a valid case and near misses. All numbers are fake."""
import pytest

from backend.policy_engine.policy_engine import PolicyEngine
from backend.sensitive_detection.sensitive import SensitiveDetector, _VERHOEFF_D, _VERHOEFF_P

detector, policy = SensitiveDetector(), PolicyEngine()


def aadhaar(first11="23412341234"):
    for digit in "0123456789":
        check = 0
        for i, ch in enumerate(reversed(first11 + digit)):
            check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][int(ch)]]
        if check == 0:
            n = first11 + digit
            return f"{n[:4]} {n[4:8]} {n[8:]}"


VISA_STICKER = ("UNITED STATES OF AMERICA VISA\nIssuing Post Name MUMBAI\nControl Number 20231234\n"
                "Surname SHARMA\nGiven Name ASHA\nSex F\nNationality INDIA\nEntries M\nIssue Date 01JAN2024\n")

SENSITIVE = [
    ("payment_card", "Visa 4111 1111 1111 1111 exp 12/29"),
    ("payment_card", "card number 4111111111111111"),
    ("payment_card", "5555-5555-5555-4444"),
    ("payment_card", "Amex 3782 822463 10005"),
    ("pin_or_password", "ATM PIN: 4821"),
    ("pin_or_password", "my card pin is 4821"),
    ("pin_or_password", "PIN - 9034"),
    ("pin_or_password", "UPI PIN 482193"),
    ("pin_or_password", "CVV: 123"),
    ("pin_or_password", "Your OTP is 448211"),
    ("pin_or_password", "Password: hunter2!x"),
    ("passport", "P<INDSHARMA<<ASHA<<<<<<<<<<<<<<<<<<<<<<<<<<<\nZ1234567<8IND9001011F3001012<<<<<<<<<<<<<<06"),
    ("passport", "Passport No: Z1234567"),
    ("visa", VISA_STICKER),
    ("visa", "VNUSASHARMA<<ASHA<<<<<<<<<<<<<<<<<<<<<<<<<<<\n"),
    ("ssn", "SSN: 123-45-6789"),
    ("ssn", "social security number 123456789"),
    ("aadhaar", "Government of India " + aadhaar()),
    ("pan", "Permanent Account Number ABCPE1234F"),
    ("driving_licence", "Driving Licence No: MH12 20110012345".replace("MH12 ", "MH12")),
    ("iban", "Pay to GB82 WEST 1234 5698 7654 32 today"),
    ("secret_key", "-----BEGIN RSA PRIVATE KEY-----\nabc"),
    ("secret_key", "aws AKIAIOSFODNN7EXAMPLE"),
]

NOT_SENSITIVE = [
    "Order 4111 1111 1111 1112 shipped",                 # fails the checksum
    "Tracking 9400111899223100001234",                   # parcel number
    "PIN code 560001, Bengaluru",                        # postal code
    "PIN: code 560001",
    "Pin the note to the board at 1030",
    "Reference 123456789",                               # bare nine digits
    "Part number 900-45-6789 and 666-12-1234",           # never issued as SSNs
    "ABCPE1234F is a product code",                      # PAN shape without a label
    "GB82 WEST 1234 5698 7654 33",                       # fails the checksum
    "How to apply for a passport and a tourist visa: book an appointment and bring photos.",
    "We accept Visa and Mastercard.",
    "Password: required",
    "password = os.environ['DB']",
    "The password must be 12 characters long.",
    "Invoice 2024-0012 total 1,234,567,890.12",
    "Call +91 98765 43210 or 555-867-5309, mail a.b@example.com",
    "Account number: 987654321012",
    "Date of birth: 01/02/1990",
    "3.14159265358979323846",
]


@pytest.mark.parametrize("kind,text", SENSITIVE)
def test_detected(kind, text):
    found = detector.detect_sensitive_info(text)
    assert kind in found and policy.is_sensitive(found)


@pytest.mark.parametrize("text", NOT_SENSITIVE)
def test_near_miss(text):
    found = detector.detect_sensitive_info(text)
    assert not policy.is_sensitive(found), found


def test_contact_details_are_recorded_only():
    found = detector.detect_sensitive_info("a.b@example.com, 555-867-5309, DOB: 01/02/1990, Account no: 12345678901")
    assert set(found) == {"email", "phone", "date_of_birth", "bank_account"}
    assert not policy.is_sensitive(found)


def test_filename_with_underscores():
    assert "ssn" in detector.detect_in_filename("john_SSN_123456789.pdf")
    assert not policy.is_sensitive(detector.detect_in_filename("IMG_20240512_101112.jpg"))


def test_values_are_never_returned():
    assert "4111" not in str(detector.detect_sensitive_info("Visa 4111 1111 1111 1111"))


def test_user_can_turn_a_type_off():
    assert not PolicyEngine(["visa"]).is_sensitive({"ssn": 1})


def test_large_text_is_fast():
    import time
    text = ("word 1234 5678 a@b " * 50_000) + "-" * 100_000 + "1" * 100_000
    start = time.perf_counter()
    detector.detect_sensitive_info(text)
    assert time.perf_counter() - start < 5
