import csv

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.crm import referrer_linking as rl
from apps.reception.models import Referrer

CSV_HEADER = ['key', 'display', 'count', 'status', 'target_id', 'target_name', 'score',
              'action', 'variants']


class Command(BaseCommand):
    help = ('گروه‌بندی معرف‌های متن آزاد و اتصال به Referrer.\n'
            'مرحله ۱: بدون آرگومان یا با --export گزارش بگیرید.\n'
            'مرحله ۲: --apply (با --from-csv یا --auto-exact) اتصال را انجام دهید.')

    def add_arguments(self, parser):
        parser.add_argument('--export', metavar='FILE', help='گزارش را در CSV بنویس برای ویرایش')
        parser.add_argument('--apply', action='store_true', help='اتصال را واقعاً انجام بده')
        parser.add_argument('--from-csv', metavar='FILE', help='اعمال بر اساس ستون action فایل CSV')
        parser.add_argument('--auto-exact', action='store_true',
                            help='فقط گروه‌های exact (نام کاملاً یکسان) را وصل کن')
        parser.add_argument('--create-missing', action='store_true',
                            help='(با --auto-exact) برای گروه‌های new معرف جدید بساز')
        parser.add_argument('--min-count', type=int, default=1,
                            help='حداقل تعداد برای ساخت معرف جدید (پیش‌فرض ۱)')

    def handle(self, *args, **o):
        rows = rl.classify(rl.collect_groups())
        if not rows:
            self.stdout.write('معرف متن آزادی وجود ندارد.')
            return

        if o['export']:
            self._export(rows, o['export'])
        if o['apply']:
            if o['from_csv']:
                self._apply_csv(rows, o['from_csv'])
            elif o['auto_exact']:
                self._apply_auto(rows, o['create_missing'], o['min_count'])
            else:
                raise CommandError('با --apply یکی از --from-csv یا --auto-exact را بدهید.')
        elif not o['export']:
            self._print(rows)

    # ---------- گزارش ----------
    def _print(self, rows):
        by = {}
        for r in rows:
            by.setdefault(r['status'], []).append(r)
        labels = {'exact': 'هم‌نام دقیق با معرف موجود', 'fuzzy': 'شبیه معرف موجود (نیاز به تأیید)',
                  'new': 'معرف جدید', 'skip': 'رد‌شده'}
        for st in ('exact', 'fuzzy', 'new', 'skip'):
            items = by.get(st, [])
            total = sum(r['count'] for r in items)
            self.stdout.write(self.style.MIGRATE_HEADING(f'{labels[st]}: {len(items)} گروه، {total} رکورد'))
            for r in items[:15]:
                tgt = f' ← {r["target"].full_name} ({r["score"]})' if r['target'] else ''
                self.stdout.write(f'  {r["count"]:4}  {r["display"]}{tgt}')
            if len(items) > 15:
                self.stdout.write(f'  ... و {len(items) - 15} گروه دیگر')
        self.stdout.write('\nبرای ویرایش و تأیید: --export report.csv')

    def _export(self, rows, path):
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(CSV_HEADER)
            for r in rows:
                default = {'exact': 'link', 'fuzzy': '', 'new': '', 'skip': ''}[r['status']]
                w.writerow([r['key'], r['display'], r['count'], r['status'],
                            r['target'].pk if r['target'] else '',
                            r['target'].full_name if r['target'] else '',
                            r['score'], default, ' | '.join(r['variants'])])
        self.stdout.write(self.style.SUCCESS(
            f'{len(rows)} گروه در {path} نوشته شد.\n'
            'ستون action را پر کنید:\n'
            '  link          وصل به معرف موجودِ ستون target_id (یا شماره‌ی دلخواه در target_id)\n'
            '  create        ساخت معرف جدید با نام ستون display (می‌توانید display را ویرایش کنید)\n'
            '  (خالی)        رد شود'))

    # ---------- اعمال ----------
    def _apply_auto(self, rows, create_missing, min_count):
        linked = created = 0
        with transaction.atomic():
            for r in rows:
                if r['status'] == 'exact':
                    p, a = rl.apply_link(r, r['target'])
                    linked += p + a
                elif r['status'] == 'new' and create_missing and r['count'] >= min_count:
                    ref = rl.create_referrer(r['display'])
                    created += 1
                    p, a = rl.apply_link(r, ref)
                    linked += p + a
        self.stdout.write(self.style.SUCCESS(
            f'{linked} رکورد وصل شد، {created} معرف جدید ساخته شد.'))

    def _apply_csv(self, rows, path):
        by_key = {r['key']: r for r in rows}
        linked = created = skipped = 0
        with open(path, newline='', encoding='utf-8-sig') as f, transaction.atomic():
            for line in csv.DictReader(f):
                action = (line.get('action') or '').strip().lower()
                row = by_key.get(line.get('key'))
                if not action or row is None:
                    skipped += 1
                    continue
                if action == 'link':
                    tid = (line.get('target_id') or '').strip()
                    ref = Referrer.objects.filter(pk=int(tid)).first() if tid.isdigit() else None
                    if ref is None:
                        raise CommandError(f'target_id نامعتبر برای «{row["display"]}»')
                elif action == 'create':
                    name = (line.get('display') or row['display']).strip()
                    if not name:
                        raise CommandError('نام معرف جدید خالی است.')
                    ref = rl.create_referrer(name)
                    created += 1
                else:
                    raise CommandError(f'مقدار action نامعتبر: «{action}» (فقط link یا create)')
                p, a = rl.apply_link(row, ref)
                linked += p + a
        self.stdout.write(self.style.SUCCESS(
            f'{linked} رکورد وصل شد، {created} معرف جدید ساخته شد، {skipped} ردیف رد شد.'))