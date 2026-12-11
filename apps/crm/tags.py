# apps/crm/tags.py
import re

from django.db import transaction

from .models import PatientTag, PatientTagAssignment
from .services import log_event

HEX = re.compile(r'^#[0-9a-fA-F]{6}$')
DEFAULT_COLOR = '#6366f1'


class TagError(ValueError):
    """خطای قابل‌نمایش به کاربر."""


def get_or_create_tag(name, color=''):
    name = ' '.join((name or '').split())
    if not name:
        raise TagError('نام برچسب را بنویسید.')
    if len(name) > 40:
        raise TagError('نام برچسب حداکثر ۴۰ کاراکتر است.')
    tag = PatientTag.objects.filter(name__iexact=name).first()
    if tag:
        if not tag.is_active:
            raise TagError('این برچسب غیرفعال است.')
        return tag
    return PatientTag.objects.create(name=name, color=color if HEX.match(color or '') else DEFAULT_COLOR)


def _uid(user):
    return user if user is not None and getattr(user, 'is_authenticated', False) else None


@transaction.atomic
def add_tag(patient, tag, user=None):
    if not tag.is_active:
        raise TagError('این برچسب غیرفعال است.')
    _, created = PatientTagAssignment.objects.get_or_create(
        patient=patient, tag=tag, defaults={'created_by': _uid(user)})
    if created:
        log_event(event_type='tag_added', patient=patient, user=user,
                  title=f'برچسب «{tag.name}» افزوده شد', data={'tag_id': tag.pk})
    return created


@transaction.atomic
def remove_tag(patient, tag, user=None):
    deleted, _ = PatientTagAssignment.objects.filter(patient=patient, tag=tag).delete()
    if deleted:
        log_event(event_type='tag_removed', patient=patient, user=user,
                  title=f'برچسب «{tag.name}» حذف شد', data={'tag_id': tag.pk})
    return bool(deleted)


def tag_context(patient):
    assigned = list(PatientTagAssignment.objects
                    .filter(patient=patient, tag__is_active=True).select_related('tag')
                    .order_by('tag__sort_order', 'tag__name'))
    used = {a.tag_id for a in assigned}
    available = [t for t in PatientTag.objects.filter(is_active=True) if t.pk not in used]
    return {'patient': patient, 'assigned': assigned, 'available': available}