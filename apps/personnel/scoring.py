"""محاسبه امتیاز؛ تابع خالص و بدون وابستگی به دیتابیس."""
from decimal import Decimal, ROUND_HALF_UP

from .rubric import RUBRIC

Q = Decimal('0.01')
ITEMS = {code: (label, Decimal(str(mx)), kind) for _, rows in RUBRIC for code, label, mx, kind in rows}


def compute(scores, penalties):
    """-> dict(earned, applicable, coverage, final, missing)"""
    earned, applicable, missing = Decimal('0'), Decimal('0'), []
    for code, (label, mx, kind) in ITEMS.items():
        s = scores.get(code) or {}
        if s.get('na'):
            if not s.get('note'):
                missing.append(f'{label}: برای «فاقد فرصت» دلیل و مدرک بنویسید')
            continue
        applicable += mx
        if kind == 'check':
            if s.get('v') not in ('yes', 'no'):
                missing.append(label)
            elif s['v'] == 'yes':
                earned += mx
        else:
            done, target = s.get('done'), s.get('target')
            if done is None or not target:
                missing.append(label)
            else:
                earned += mx * min(Decimal(done) / Decimal(target), Decimal('1'))
    coverage = applicable  # جمع کل وزن‌ها ۱۰۰ است
    final = None
    if coverage >= 70:
        final = earned / applicable * 100 - sum(Decimal(str(p['points'])) for p in penalties)
        final = max(Decimal('0'), min(Decimal('100'), final)).quantize(Q, ROUND_HALF_UP)
    return {'earned': earned.quantize(Q, ROUND_HALF_UP), 'applicable': applicable,
            'coverage': coverage, 'final': final, 'missing': missing}


def level(score):
    for floor, name, percent in ((95, 'ممتاز', 100), (90, 'عالی', 80), (80, 'خوب', 60),
                                 (70, 'قابل قبول', 30), (60, 'نیازمند اصلاح', 0)):
        if score >= floor:
            return name, percent
    return 'نامطلوب', 0
