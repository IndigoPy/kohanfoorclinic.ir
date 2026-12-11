# apps/crm/referrer_linking.py
"""گروه‌بندی و اتصال معرف‌های متنِ آزاد به Referrer."""
import re
from collections import defaultdict
from difflib import SequenceMatcher

from django.db import transaction

from apps.appointments.models import Appointment
from apps.reception.models import Patient, Referrer
from apps.reception.utils import normalize_digits

_TITLES = ('دکتر', 'دکترا', 'دکتری', 'د', 'خانم', 'آقای', 'اقای', 'مهندس', 'مهندسه', 'استاد', 'سرکار', 'جناب', 'dr')
_ZW = dict.fromkeys(map(ord, '\u200c\u200f\u200e\u200d'), ' ')
_AR = str.maketrans({'ي': 'ی', 'ك': 'ک', 'ة': 'ه', 'ۀ': 'ه', 'أ': 'ا', 'إ': 'ا', 'ٱ': 'ا'})
_PUNCT = re.compile(r'[^\w\s]', re.UNICODE)
FUZZY_THRESHOLD = 0.88
MIN_LEN = 3


def normalize_name(raw):
    s = normalize_digits(raw or '').translate(_AR).translate(_ZW).lower()
    s = _PUNCT.sub(' ', s)
    words = [w for w in s.split() if w]
    while words and words[0] in _TITLES:
        words.pop(0)
    return ' '.join(words)


def _similar(a, b):
    return SequenceMatcher(None, a, b).ratio()


def _free_text_qs(model):
    return (model.objects.exclude(referrer__isnull=True).exclude(referrer__exact='')
            .filter(referrer_person__isnull=True, referrer_patient__isnull=True))


def collect_groups():
    """{normalized: {'variants': Counter-like dict, 'patients': [ids], 'appts': [ids]}}"""
    groups = defaultdict(lambda: {'variants': defaultdict(int), 'patients': [], 'appts': []})
    for pk, text in _free_text_qs(Patient).values_list('pk', 'referrer'):
        key = normalize_name(text)
        g = groups[key]
        g['variants'][text.strip()] += 1
        g['patients'].append(pk)
    for pk, text in _free_text_qs(Appointment).values_list('pk', 'referrer'):
        key = normalize_name(text)
        g = groups[key]
        g['variants'][text.strip()] += 1
        g['appts'].append(pk)
    return groups


def classify(groups):
    """هر گروه را با Referrerهای موجود مقایسه می‌کند."""
    refs = [(r, normalize_name(r.full_name)) for r in Referrer.objects.filter(is_active=True)]
    by_name = defaultdict(list)
    for r, n in refs:
        by_name[n].append(r)

    rows = []
    for key, g in groups.items():
        display = max(g['variants'].items(), key=lambda kv: kv[1])[0]
        row = {
            'key': key, 'display': display,
            'variants': dict(g['variants']),
            'patients': g['patients'], 'appts': g['appts'],
            'count': len(g['patients']) + len(g['appts']),
            'status': 'new', 'target': None, 'score': 0.0, 'note': '',
        }
        if len(key) < MIN_LEN:
            row.update(status='skip', note='متن خیلی کوتاه یا بی‌معنی')
        elif len(by_name.get(key, [])) == 1:
            row.update(status='exact', target=by_name[key][0], score=1.0)
        elif len(by_name.get(key, [])) > 1:
            row.update(status='skip', note='چند معرف هم‌نام وجود دارد؛ دستی انتخاب کنید')
        else:
            best, best_score = None, 0.0
            for r, n in refs:
                sc = _similar(key, n)
                if sc > best_score:
                    best, best_score = r, sc
            if best is not None and best_score >= FUZZY_THRESHOLD:
                row.update(status='fuzzy', target=best, score=round(best_score, 2))
        rows.append(row)
    rows.sort(key=lambda r: (-r['count'], r['display']))
    return rows


@transaction.atomic
def apply_link(row, referrer):
    """همه‌ی پرونده‌ها و نوبت‌های گروه را به referrer وصل می‌کند. -> (patients, appointments)"""
    # فقط مواردی که هنوز متن آزاد هستند (اگر بین گزارش و اعمال کسی تغییر داده، دست نمی‌خورد)
    p = Patient.objects.filter(pk__in=row['patients'], referrer_person__isnull=True,
                               referrer_patient__isnull=True).update(
        referrer_person=referrer, referrer=referrer.full_name)
    a = Appointment.objects.filter(pk__in=row['appts'], referrer_person__isnull=True,
                                   referrer_patient__isnull=True).update(
        referrer_person=referrer, referrer=referrer.full_name)
    return p, a


def create_referrer(name, category='other'):
    return Referrer.objects.create(full_name=name.strip()[:200], category=category)