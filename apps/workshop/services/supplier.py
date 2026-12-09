from django.utils import timezone

from apps.reception.utils import normalize_digits, parse_jalali_date
from apps.workshop.constants import (
    LOCKED_ORDER_STATUSES,
    SEND_TO_MANUFACTURER,
    SUPPLIER_INFO_EDITABLE_STATUSES,
)
from apps.workshop.models import WorkshopStatusLog
from apps.workshop.services.logging import create_workshop_log

LABELS = {
    'supplier_name': 'نام تولیدکننده',
    'supplier_order_ref': 'شماره/کد سفارش',
    'supplier_expected_date': 'تاریخ دریافت مورد انتظار',
}


def save_supplier_info(*, item, data, user):
    """
    اطلاعات تولیدکننده را ذخیره می‌کند و لیست برچسب فیلدهای تغییرکرده را برمی‌گرداند.
    باید داخل transaction و روی قلم قفل‌شده صدا زده شود.
    """
    if item.send_to != SEND_TO_MANUFACTURER:
        raise ValueError('این قلم برای تولیدکننده ثبت نشده است.')
    if item.status not in SUPPLIER_INFO_EDITABLE_STATUSES:
        raise ValueError('در وضعیت فعلی امکان ویرایش اطلاعات تولیدکننده وجود ندارد.')
    if item.order.status in LOCKED_ORDER_STATUSES:
        raise ValueError('این سفارش قفل است و اطلاعات تولیدکننده قابل ویرایش نیست.')

    name = (data.get('supplier_name') or '').strip()
    ref = (data.get('supplier_order_ref') or '').strip()
    raw_date = normalize_digits(data.get('supplier_expected_date') or '').strip()

    errors = []
    if not name:
        errors.append('نام تولیدکننده الزامی است.')
    elif len(name) > 150:
        errors.append('نام تولیدکننده حداکثر ۱۵۰ کاراکتر است.')
    if len(ref) > 100:
        errors.append('شماره/کد سفارش حداکثر ۱۰۰ کاراکتر است.')

    expected = None
    if raw_date:
        expected = parse_jalali_date(raw_date)
        if expected is None:
            errors.append('فرمت تاریخ معتبر نیست (مثال: 1405/04/30).')
        elif expected < timezone.localdate() and expected != item.supplier_expected_date:
            errors.append('تاریخ دریافت مورد انتظار نمی‌تواند در گذشته باشد.')
    if errors:
        raise ValueError(' | '.join(errors))

    new_values = {
        'supplier_name': name,
        'supplier_order_ref': ref,
        'supplier_expected_date': expected,
    }
    changed = [
        LABELS[field] for field, value in new_values.items()
        if getattr(item, field) != value and not (getattr(item, field) in (None, '') and value in (None, ''))
    ]
    if not changed:
        return []

    for field, value in new_values.items():
        setattr(item, field, value)
    item.save(update_fields=[*new_values.keys(), 'updated_at'])

    create_workshop_log(
        order=item.order, item=item, created_by=user,
        action=WorkshopStatusLog.ACTION_SUPPLIER_UPDATE,
        description='اطلاعات تولیدکننده ثبت/ویرایش شد: ' + '، '.join(changed),
    )
    return changed