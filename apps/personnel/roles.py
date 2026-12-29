from django.contrib.auth.models import User
from django.db.models import Q

from .rubric import RUBRIC, SECTIONS, PENALTIES

ROLES = {'WorkshopLead': 'سرپرست کارگاه', 'Content': 'تولید محتوا',
         'Workshop': 'عضو کارگاه', 'Reception': 'پذیرش'}


def staff_users():
    query = Q()
    for name in ROLES:
        query |= Q(groups__name__iexact=name)
    return User.objects.filter(query).distinct()


def role_for(user):
    groups = {g.lower() for g in user.groups.values_list('name', flat=True)}
    return next((r for r in ROLES if r.lower() in groups), 'Reception')


def axis(title, prefix, labels, weights, kind='check'):
    return title, [(f'{prefix}{i}', label, weight, kind)
                   for i, (label, weight) in enumerate(zip(labels.split('|'), weights, strict=True))]


LEAD = [
    axis('تولید تیمی', 'team', 'کفی طبی|کفش و صندل|اصلاح و تعمیر|برش، چسب و وج|مونتاژ نهایی', [15,5,4,6,5]),
    axis('کیفیت', 'quality', 'استاندارد ساخت|کنترل مراحل|کنترل نهایی|کاهش دوباره‌کاری|کاهش ضایعات|انطباق ابعاد', [5,4,4,3,2,2]),
    axis('مدیریت سفارش', 'order', 'بررسی سفارش باز|اولویت|پایش زمان|پیشگیری از تأخیر|اعلام مشکل', [2]*5),
    axis('سرپرستی', 'lead', 'برنامه روز|تقسیم کار|پیگیری پیشرفت|کنترل کیفیت|کنترل تأخیر|نظم تیم|موجودی|ابزار|حل مشکل|گزارش مدیر', [2]*5+[1]*5),
    axis('تحویل', 'delivery', 'تحویل صحیح|آموزش استفاده|نگهداری|رضایت و تناسب|اصلاحات|ارجاع شکایت', [2,2,1,2,2,1]),
    axis('نظم و تجهیزات', 'tools', 'نظافت|نگهداری ابزار|اعلام کسری|کنترل مصرف|ایمنی', [1]*5),
    axis('همکاری', 'coop', 'انجام به‌موقع|همکاری|پاسخگویی|کار ارجاعی', [2,1,1,1]),
]
MEMBER = [axis('عملکرد فردی پیشنهادی', 'worker',
               'تکمیل کار محول‌شده|کیفیت ساخت|تحویل شیفت|ایمنی و نظم|همکاری', [35,30,15,10,10])]
CONTENT = [axis('ارزیابی تخصصی با شاهد • امتیاز از ۴', 'media',
                'مقاله|سئو و سایت|فیلم و تدوین|گرافیک|شبکه اجتماعی|تبلیغات|تحلیل آمار|مدیریت پروژه|استاندارد علمی و اخلاقی|شناخت خدمات',
                [20,15,15,10,10,10,5,5,5,5], 'quarter')]
RUBRICS = dict(Reception=RUBRIC, WorkshopLead=LEAD, Workshop=MEMBER, Content=CONTENT)
WORK = [('فعالیت ثبت‌شده به نام شما', [
    ('items', 'اقلام تغییر وضعیت یافته', 'int'), ('ready', 'اقلام آماده‌شده', 'int'),
    ('measure', 'تکمیل اندازه‌گیری', 'int'), ('revision', 'ارجاع به اصلاح', 'int')]),
    ('گزارش تولید و تحویل شیفت', [
        ('insoles', 'کفی تکمیل‌شده', 'int'), ('shoes', 'کفش و صندل', 'int'),
        ('repairs', 'تعمیرات', 'int'), ('quality', 'کنترل کیفیت و دوباره‌کاری', 'text'),
        ('handover', 'سفارش باز، موعد و مسئول ادامه کار', 'text'),
        ('is_short', 'کمبود مواد یا خرابی تجهیزات', 'bool')])]
EXTRA = [('سایر وظایف', [('extra_work', 'کار محول‌شده، نتیجه و مستندات', 'text'),
                          ('blockers', 'موانع و اقدام بعدی', 'text')])]
FORMS = dict(Reception=SECTIONS + EXTRA, Workshop=WORK + EXTRA,
             WorkshopLead=WORK + [('سرپرستی', [('team_output', 'خروجی مشترک تیم و شناسه سفارش‌های تکمیل‌شده', 'text'),
                                               ('plan', 'تقسیم کار، کنترل‌ها و تأخیرها', 'text')])] + EXTRA,
             Content=[('خروجی و نشانی نمونه کار', [(k, label, 'text') for k,label,*_ in CONTENT[0][1]])] + EXTRA)
WORK_PENALTIES = {
    'miss': ('فراموشی پیگیری',2,3), 'false': ('ثبت خلاف واقع',10,10),
    'hide': ('پنهان کردن ایراد یا تأخیر',5,5), 'qc': ('بی‌توجهی به کنترل کیفیت',3,3),
    'redo': ('دوباره‌کاری قابل پیشگیری',2,5), 'waste': ('مصرف غیرموجه',2,5),
    'mess': ('بی‌نظمی مکرر',2,2), 'task': ('ترک وظیفه بدون دلیل',3,5),
    'respect': ('بی‌احترامی',3,5), 'issue': ('عدم گزارش مشکل مهم',3,3),
}
DEDUCTIONS = dict(Reception=PENALTIES, WorkshopLead=WORK_PENALTIES, Workshop={}, Content={})
