# apps/crm/phones.py
"""
نرمال‌سازی شماره و تطبیق با پرونده‌ها.

سیاست شماره‌های مشترک (مراجع کودک / والدین):
  - اگر شماره دقیقاً با یک پرونده تطبیق داشت  -> unique   (خودکار وصل می‌شود)
  - اگر با چند پرونده تطبیق داشت              -> ambiguous (هرگز خودکار وصل نمی‌شود)
  - اگر با هیچ پرونده‌ای تطبیق نداشت          -> none
رویداد ambiguous در فاز ۴ بدون پرونده ذخیره می‌شود و در صف «نیازمند تعیین تکلیف»
می‌آید تا کاربر پرونده درست را انتخاب کند. به این ترتیب هیچ تماسی به‌اشتباه به
پرونده کودک یا والد چسبانده نمی‌شود.
"""
import re
from dataclasses import dataclass, field

from django.db.models import Q

from apps.reception.utils import normalize_digits

_FA_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def normalize_phone(raw):
    """هر قالبی (+98، 0098، 98، بدون صفر، ارقام فارسی، فاصله و خط‌تیره) -> قالب 09123456789"""
    digits = re.sub(r'\D', '', normalize_digits(raw))
    if not digits:
        return ''
    if digits.startswith('0098'):
        digits = '0' + digits[4:]
    elif digits.startswith('98') and len(digits) >= 11:
        digits = '0' + digits[2:]
    elif len(digits) == 10 and digits.startswith('9'):
        digits = '0' + digits
    return digits


@dataclass
class PhoneMatch:
    status: str                       # none | unique | ambiguous
    phone: str = ''
    patients: list = field(default_factory=list)

    @property
    def patient(self):
        return self.patients[0] if self.status == 'unique' else None


def find_patients_by_phone(raw):
    from apps.reception.models import Patient

    phone = normalize_phone(raw)
    if len(phone) < 7:
        return []
    tail = phone[-10:]
    # مقادیر قدیمی ممکن است با ارقام فارسی یا فاصله ذخیره شده باشند؛ اول کاندیدها را
    # با contains می‌گیریم و بعد در پایتون دقیق مقایسه می‌کنیم.
    cond = Q()
    for t in {tail, tail.translate(_FA_DIGITS)}:
        cond |= Q(phone__contains=t) | Q(alternative_phone__contains=t)
    result = []
    for p in Patient.objects.filter(is_active=True).filter(cond):
        if phone in (normalize_phone(p.phone), normalize_phone(p.alternative_phone)):
            result.append(p)
    return result


def match_phone(raw):
    phone = normalize_phone(raw)
    patients = find_patients_by_phone(raw)
    if not patients:
        return PhoneMatch('none', phone, [])
    if len(patients) == 1:
        return PhoneMatch('unique', phone, patients)
    return PhoneMatch('ambiguous', phone, patients)
