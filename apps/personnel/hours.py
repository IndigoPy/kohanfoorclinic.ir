"""Jalali shift calendar and minute-accurate monthly balances."""
from collections import defaultdict
from datetime import timedelta

import jdatetime
from django.utils import timezone

from apps.reception.utils import to_persian_date_str
from .models import AnnualPolicy, Payroll, Attendance, DailyReport, MonthlyApproval, Shift, StaffRequest

WEEK = ('شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه')


def bounds(year, month):
    return (jdatetime.date(year, month, 1).togregorian(),
            jdatetime.date(year + month // 12, month % 12 + 1, 1).togregorian())


def clock_minutes(t):
    return t.hour * 60 + t.minute


def duration(minutes):
    return f'{minutes // 60:02d}:{minutes % 60:02d}'


def merged_minutes(intervals):
    total = last = 0
    for start, end in sorted(intervals):
        total += max(0, end - max(start, last))
        last = max(end, last)
    return total


def net_minutes(intervals, exclusions):
    # Union of both sets minus the excluded set avoids double subtraction.
    return merged_minutes(intervals + exclusions) - merged_minutes(exclusions)


def locked(user, day):
    date = jdatetime.date.fromgregorian(date=day)
    return (MonthlyApproval.objects.filter(user=user, year=date.year, month=date.month).exists()
            or Payroll.objects.filter(user=user, year=date.year, month=date.month, approved_at__isnull=False).exists()
            or overtime_approved(user, day))


def validate_leave(item):
    if locked(item.user, item.date):
        return 'ماه تأیید شده است.'
    others = StaffRequest.objects.filter(user=item.user, date=item.date, kind__in=['hourly', 'leave'],
                                         status__in=['pending', 'approved']).exclude(pk=item.pk)
    if item.kind == 'hourly':
        if not item.start or not item.end or item.start >= item.end:
            return 'زمان شروع و پایان مرخصی معتبر نیست.'
        shift = Shift.objects.filter(user=item.user, date=item.date).first()
        if not shift or not shift.start or not shift.start <= item.start < item.end <= shift.end:
            return 'مرخصی ساعتی باید داخل شیفت ثبت‌شده باشد.'
        if item.start == shift.start and item.end == shift.end:
            return 'برای کل شیفت، مرخصی روزانه انتخاب کنید.'
        others = others.exclude(kind='hourly', end__lte=item.start).exclude(kind='hourly', start__gte=item.end)
    if others.exists():
        return 'این بازه با مرخصی دیگری تداخل دارد.'


def annual_leave(user, year, policy):
    start, stop = bounds(year, 1)[0], bounds(year+1, 1)[0]
    scope = dict(user=user, date__gte=start, date__lt=stop)
    shifts = {s.date: s for s in Shift.objects.filter(**scope, start__isnull=False)}
    used = pending = unknown = 0
    for req in StaffRequest.objects.filter(**scope, status__in=['approved', 'pending'], kind__in=['hourly', 'leave']):
        span = req if req.kind == 'hourly' else shifts.get(req.date)
        if not span:
            unknown += 1
            continue
        minutes = clock_minutes(span.end) - clock_minutes(span.start)
        if req.status == 'approved':
            used += minutes
        else:
            pending += minutes
    remaining = policy.allowance - used if policy and not unknown else None
    return dict(used=duration(used), pending=duration(pending), unknown=unknown,
                allowance=duration(policy.allowance) if policy else None,
                remaining=duration(abs(remaining)) if remaining is not None else None,
                over=remaining is not None and remaining < 0)


def balance(user, year, month, reports=None):
    start, stop = bounds(year, month)
    scope = dict(user=user, date__gte=start, date__lt=stop)
    shifts = {s.date: s for s in Shift.objects.filter(**scope)}
    if reports is None:
        reports = DailyReport.objects.filter(**scope)
    reports = {r.date: r for r in reports}
    leave, extras = set(), defaultdict(list)
    hourly, punches = defaultdict(list), defaultdict(list)
    for entry in Attendance.objects.filter(**scope):
        punches[entry.date].append(entry)
    open_entries = any(not row.end for entries in punches.values() for row in entries)
    policy = AnnualPolicy.objects.filter(user=user, year=year).first()
    late_total = early_total = 0
    hourly_total = 0
    pending_extra = pending_leave = False
    for req in StaffRequest.objects.filter(**scope, kind__in=['extra', 'leave', 'hourly']):
        if req.kind == 'leave' and req.status == 'approved':
            leave.add(req.date)
        elif req.kind == 'hourly' and req.status == 'approved':
            hourly[req.date].append((clock_minutes(req.start), clock_minutes(req.end)))
        elif req.kind in ('leave', 'hourly') and req.status == 'pending':
            pending_leave = True
        elif req.kind == 'extra':
            if req.status == 'completed' and req.start and req.end:
                extras[req.date].append((clock_minutes(req.start), clock_minutes(req.end)))
            elif req.status in ('pending', 'approved'):
                pending_extra = True

    today = timezone.localdate()
    required = worked = missing = unplanned = 0
    cells = [None] * ((start.weekday() + 2) % 7)
    for i in range((stop - start).days):
        day = start + timedelta(days=i)
        shift = shifts.get(day)
        report = reports.get(day)
        intervals = extras[day]
        planned = 0
        if not shift:
            unplanned += 1
        elif shift.start and day not in leave:
            planned = net_minutes([(clock_minutes(shift.start), clock_minutes(shift.end))], hourly[day])
        hourly_total += merged_minutes(hourly[day])
        valid = (report and report.status == DailyReport.APPROVED and report.start_time
                 and report.end_time and report.end_time > report.start_time)
        if punches[day]:
            intervals.extend((clock_minutes(p.start), clock_minutes(p.end)) for p in punches[day] if p.end)
            incomplete = any(not p.end for p in punches[day])
        else:
            if valid:
                intervals.append((clock_minutes(report.start_time), clock_minutes(report.end_time)))
            incomplete = day <= today and not valid and bool(planned or report)
        late = early = 0
        if planned and not incomplete and punches[day] and day <= today:
            first = min(clock_minutes(p.start) for p in punches[day])
            last = max(clock_minutes(p.end) for p in punches[day])
            begin, end = clock_minutes(shift.start), clock_minutes(shift.end)
            late = net_minutes([(begin, min(first, end))], hourly[day]) if first > begin else 0
            early = net_minutes([(max(last, begin), end)], hourly[day]) if last < end else 0
            late = max(0, late - (policy.late_grace if policy else 0))
            if day == today and timezone.localtime().time() < shift.end:
                early = 0
            early = max(0, early - (policy.early_grace if policy else 0))
            late_total += late
            early_total += early
        missing += int(incomplete)
        minutes = net_minutes(intervals, hourly[day])
        worked += minutes
        required += planned
        cells.append(dict(number=i+1, date=to_persian_date_str(day), shift=shift,
                          late=late, early=early, entries=punches[day], hourly=duration(merged_minutes(hourly[day])) if hourly[day] else '',
                          leave=day in leave, today=day == today, incomplete=incomplete,
                          worked=duration(minutes) if minutes else '', report=report))
    cells.extend([None] * (-len(cells) % 7))
    return dict(late=duration(late_total), early=duration(early_total),
                overtime_minutes=max(0, worked-required), open_entries=open_entries, hourly=duration(hourly_total), required=duration(required), worked=duration(worked),
                overtime=duration(max(0, worked-required)) if not unplanned else None,
                deficit=duration(max(0, required-worked)) if not unplanned else None,
                missing=missing, unplanned=unplanned, pending_extra=pending_extra, pending_leave=pending_leave,
                provisional=bool(unplanned or missing or pending_extra or pending_leave or today < stop),
                weeks=[cells[i:i+7] for i in range(0, len(cells), 7)])


def overtime_approved(user, day):
    date = jdatetime.date.fromgregorian(date=day)
    start, stop = bounds(date.year, date.month)
    return StaffRequest.objects.filter(user=user, kind='overtime', status='approved',
                                       date__gte=start, date__lt=stop).exists()


def request_hours(item):
    date = jdatetime.date.fromgregorian(date=item.date)
    return balance(item.user, date.year, date.month)
