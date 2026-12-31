from decimal import Decimal, ROUND_HALF_UP

from django.core.exceptions import ValidationError

from .models import PayrollRule

PARTS = ('salary', 'extra', 'bonus', 'additions')


def validate_rules(rule, rows):
    if rule.insurance_cap is not None and rule.insurance_cap < rule.insurance_floor:
        raise ValidationError('سقف بیمه نباید کمتر از حداقل پایه باشد.')
    if not rule.enabled:
        return
    if not {'employee', 'employer', 'tax'} <= {r.kind for r in rows}:
        raise ValidationError('بیمه کارمند، کارفرما و مالیات لازم‌اند. برای معافیت کامل نرخ صفر ثبت کنید.')
    bands = [r for r in rows if r.kind == 'tax']
    starts = {r.threshold for r in bands}
    if 0 not in starts or len(starts) != len(bands):
        raise ValidationError('اولین پله باید از صفر شروع شود و شروع پله‌ها تکراری نباشد.')
    if len({tuple(getattr(r, k) for k in PARTS) for r in bands}) != 1:
        raise ValidationError('اجزای مشمول مالیات در همه پله‌ها باید یکسان باشند.')
    for row in rows:
        if (row.kind != 'other' and row.amount) or (row.kind != 'tax' and row.threshold):
            raise ValidationError('مبلغ ثابت فقط برای سایر کسورات و شروع پله فقط برای مالیات است.')
        if row.rate and not any(getattr(row, k) for k in PARTS):
            raise ValidationError('برای هر نرخ غیرصفر، اجزای مشمول را انتخاب کنید.')


def percent(value, rate):
    return int((Decimal(value) * rate / 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def deductions(year, month, income):
    rule = PayrollRule.objects.filter(year=year, month__lte=month, enabled=True).order_by('-month').first()
    if not rule:
        raise ValidationError('مقررات فعال این دوره در مدیریت ثبت نشده است. مبلغ نمایش داده‌شده قبل از کسورات قانونی است.')
    rows = list(rule.charges.all())
    validate_rules(rule, rows)
    totals = dict(employee=0, employer=0, tax=0, other=0)
    lines = []
    bands = [r for r in rows if r.kind == 'tax']
    ceilings = {a.pk: b.threshold for a,b in zip(bands, bands[1:])}
    for row in rows:
        parts = [key for key in PARTS if getattr(row, key)]
        base = sum(income[key] for key in parts)
        if row.kind in ('employee','employer'):
            base = max(base, rule.insurance_floor)
            if rule.insurance_cap is not None:
                base = min(base, rule.insurance_cap)
        elif row.kind == 'tax':
            taxable = base - rule.exemption - percent(totals['employee'], rule.deductible)
            base = max(0, min(taxable, ceilings.get(row.pk, taxable)) - row.threshold)
        amount = percent(base, row.rate) + row.amount
        totals[row.kind] += amount
        lines.append(dict(kind=row.kind, label=row.get_kind_display(), title=row.title, parts=parts,
                          base=base, rate=str(row.rate), fixed=row.amount, threshold=row.threshold, amount=amount))
    return dict(rule=str(rule), lines=lines, exemption=rule.exemption, deductible=str(rule.deductible),
                floor=rule.insurance_floor, cap=rule.insurance_cap, **totals,
                withheld=totals['employee']+totals['tax']+totals['other'])
