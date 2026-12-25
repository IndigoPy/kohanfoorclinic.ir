import os
import subprocess
import tarfile
import time
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = 'پشتیبان‌گیری از دیتابیس و (با --media) فایل‌ها'

    def add_arguments(self, parser):
        parser.add_argument('--media', action='store_true')
        parser.add_argument('--keep-days', type=int, default=14)

    def handle(self, *args, **opts):
        os.umask(0o077)      # فقط صاحب حساب بتواند بخواند
        folder = Path(settings.BACKUP_DIR)
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M')
        db = settings.DATABASES['default']

        target = folder / f'db-{stamp}.dump'
        part = Path(f'{target}.part')
        command = ['pg_dump', '-Fc', '-h', db['HOST'], '-p', str(db['PORT']),
                   '-U', db['USER'], '-f', str(part), db['NAME']]
        try:
            subprocess.run(command, check=True,
                           env={**os.environ, 'PGPASSWORD': db['PASSWORD']})
        except (OSError, subprocess.CalledProcessError) as exc:
            part.unlink(missing_ok=True)
            raise CommandError(f'پشتیبان دیتابیس ناموفق بود: {exc}')
        part.replace(target)

        if opts['media']:
            archive = folder / f'media-{stamp}.tar.gz'
            part = Path(f'{archive}.part')
            with tarfile.open(part, 'w:gz') as tar:
                tar.add(settings.MEDIA_ROOT, arcname='media')
            part.replace(archive)
            for old in sorted(folder.glob('media-*.tar.gz'))[:-4]:
                old.unlink()

        # پاک کردن قدیمی‌ها فقط بعد از موفقیت
        limit = time.time() - opts['keep_days'] * 86400
        for old in folder.glob('db-*.dump'):
            if old.stat().st_mtime < limit:
                old.unlink()

        self.stdout.write(self.style.SUCCESS(f'ذخیره شد: {target}'))