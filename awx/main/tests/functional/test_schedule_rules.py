"""Schedules: far end dates, letter case of rules, rules that never match."""

import datetime
import time

import dateutil.rrule
import pytest
from django.utils.encoding import smart_str

from awx.api.versioning import reverse
from awx.main.models import JobTemplate, Schedule
from awx.main.models.schedules import UTC_TIMEZONES


def brute_end(rule):
    """The end date the slow way: the last element of the ruleset."""
    rs = dateutil.rrule.rrulestr(Schedule.coerce_naive_until(rule), tzinfos=UTC_TIMEZONES, forceset=True)
    return rs[-1].astimezone(datetime.timezone.utc)


NEAR = 'UNTIL=20271231T120000Z'
END_RULES = [
    f'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=MINUTELY;INTERVAL=7;{NEAR}',
    f'DTSTART;TZID=Europe/Amsterdam:20260101T000000 RRULE:FREQ=HOURLY;INTERVAL=5;{NEAR}',
    f'DTSTART;TZID=America/New_York:20260101T013000 RRULE:FREQ=DAILY;INTERVAL=3;{NEAR}',
    f'DTSTART;TZID=Australia/Lord_Howe:20260105T013000 RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;{NEAR}',
    f'DTSTART;TZID=Europe/Amsterdam:20260101T000000 RRULE:FREQ=HOURLY;INTERVAL=1;{NEAR} EXRULE:FREQ=HOURLY;INTERVAL=1;BYHOUR=9,10,11,12;UNTIL=20271231T000000Z',
    f'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=DAILY;INTERVAL=1;{NEAR} EXRULE:FREQ=WEEKLY;INTERVAL=1;BYDAY=SA,SU;UNTIL=20280101T000000Z',
    f'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=DAILY;INTERVAL=1;{NEAR} RRULE:FREQ=HOURLY;INTERVAL=2;COUNT=20',
    'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=MINUTELY;INTERVAL=5;COUNT=500 RRULE:FREQ=DAILY;INTERVAL=1;UNTIL=20260103T000000Z',
    'DTSTART;TZID=Asia/Kolkata:20260101T000000 RRULE:FREQ=MINUTELY;INTERVAL=13;COUNT=900',
    # the last day is excluded: the end date is before the until
    f'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=DAILY;INTERVAL=1;UNTIL=20260110T000000Z EXRULE:FREQ=DAILY;INTERVAL=1;BYDAY={"TH"};UNTIL=20260110T000000Z',
    'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=YEARLY;INTERVAL=1;UNTIL=20400101T000000Z',
    'DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=DAILY;INTERVAL=1;UNTIL=20251231T000000Z',  # until before the start
]


@pytest.mark.parametrize('rule', END_RULES)
def test_end_date_is_the_last_occurrence(rule):
    try:
        expected = brute_end(rule)
    except IndexError:
        expected = None
    assert Schedule.get_end_date(Schedule.rrulestr(rule, fast_forward=False)) == expected


@pytest.mark.parametrize('freq', ('MINUTELY', 'HOURLY', 'DAILY', 'WEEKLY'))
def test_far_end_date_does_not_walk_all_occurrences(freq):
    rule = f'DTSTART;TZID=America/New_York:20260101T000000 RRULE:FREQ={freq};INTERVAL=1;UNTIL=20991231T000000Z'
    started = time.process_time()
    end = Schedule.get_end_date(Schedule.rrulestr(rule, fast_forward=False))
    assert time.process_time() - started < 1.0  # used to take many seconds and hundreds of megabytes
    assert end is not None and end.year == 2099


def test_far_end_date_with_exception_and_second_rule():
    rule = (
        'DTSTART;TZID=Europe/Amsterdam:20260101T000000 RRULE:FREQ=MINUTELY;INTERVAL=1;UNTIL=20991231T000000Z '
        'RRULE:FREQ=HOURLY;INTERVAL=1;UNTIL=21000105T000000Z EXRULE:FREQ=MINUTELY;INTERVAL=1;UNTIL=20991231T000000Z'
    )
    started = time.process_time()
    end = Schedule.get_end_date(Schedule.rrulestr(rule, fast_forward=False))
    assert time.process_time() - started < 2.0
    assert str(end) == '2100-01-05 00:00:00+00:00'


JT_URL = 'api:job_template_schedules_list'


def make_jt(project, inventory):
    return JobTemplate.objects.create(name='test-jt', project=project, playbook='helloworld.yml', inventory=inventory)


@pytest.mark.django_db
@pytest.mark.parametrize(
    'rrule, error',
    [
        ('DTSTART:20300308T050000Z RRULE:FREQ=DAILY;INTERVAL=1;COUNT=2000', 'COUNT > 999 is unsupported'),
        ('DTSTART:20300308T050000Z RRULE:FREQ=DAILY;INTERVAL=1;count=2000', 'COUNT > 999 is unsupported'),
        ('DTSTART:20300308T050000Z rrule:freq=daily;interval=1;count=2000', 'COUNT > 999 is unsupported'),
        ('DTSTART:20300308T050000Z rrule:freq=daily;count=5', 'INTERVAL required in rrule'),
        ('DTSTART:20300308T050000Z rrule:freq=daily;interval=0', 'INTERVAL must be a positive integer'),
        ('DTSTART:20300308T050000Z rrule:freq=secondly;interval=5;count=6', 'SECONDLY is not supported'),
        ('DTSTART:20300308T050000Z rrule:freq=yearly;interval=1;byday=5MO', 'BYDAY with numeric prefix not supported'),
        ('DTSTART:20300308T050000Z rrule:freq=daily;interval=1;count=5;until=20310101T000000Z', 'RRULE may not contain both COUNT and UNTIL'),
    ],
)
def test_checks_ignore_letter_case(post, admin_user, project, inventory, rrule, error):
    url = reverse(JT_URL, kwargs={'pk': make_jt(project, inventory).id})
    resp = post(url, {'name': 'Some Schedule', 'rrule': rrule}, admin_user, expect=400)
    assert error in smart_str(resp.content)


@pytest.mark.django_db
def test_saved_rule_with_lower_case_count_keeps_working(job_template):
    # saved by an earlier version, that did not check it
    s = Schedule.objects.create(name='old', rrule='DTSTART:20300308T050000Z RRULE:FREQ=DAILY;INTERVAL=1;count=2000', unified_job_template=job_template)
    s.update_computed_fields()
    s.refresh_from_db()
    assert str(s.next_run) == '2030-03-08 05:00:00+00:00'


@pytest.mark.django_db
def test_lower_case_until_is_understood(job_template):
    s = Schedule.objects.create(
        name='lower', rrule='DTSTART;TZID=America/New_York:20300601T120000 RRULE:FREQ=DAILY;INTERVAL=1;until=20300603T170000', unified_job_template=job_template
    )
    s.refresh_from_db()
    assert str(s.dtend) == '2030-06-03 16:00:00+00:00'


NEVER = [
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=YEARLY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=30',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYMONTH=4,6;BYMONTHDAY=31',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=DAILY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=30',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=HOURLY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=30',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MINUTELY;INTERVAL=5;BYMONTH=2;BYMONTHDAY=30;BYDAY=MO',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=WEEKLY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=30',
    'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYDAY=MO;BYSETPOS=6',
]


@pytest.mark.django_db
@pytest.mark.parametrize('rrule', NEVER)
def test_rule_that_never_matches_is_refused_quickly(post, admin_user, project, inventory, rrule):
    url = reverse(JT_URL, kwargs={'pk': make_jt(project, inventory).id})
    started = time.process_time()
    resp = post(url, {'name': 'Some Schedule', 'rrule': rrule}, admin_user, expect=400)
    preview = post(reverse('api:schedule_rrule'), {'rrule': rrule}, admin_user, expect=400)
    assert time.process_time() - started < 2.0  # used to take seconds of CPU per request
    assert 'never matches a date' in smart_str(resp.content)
    assert 'never matches a date' in smart_str(preview.content)


@pytest.mark.parametrize('rrule', NEVER)
def test_saved_rule_that_never_matches_does_no_harm(rrule):
    started = time.process_time()
    rs = Schedule.rrulestr(rrule)
    assert rs.after(datetime.datetime.now(datetime.timezone.utc)) is None
    assert Schedule.get_end_date(rs) is None
    assert time.process_time() - started < 2.0


@pytest.mark.parametrize(
    'rrule',
    [
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=YEARLY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=29',
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYMONTHDAY=31',
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYMONTHDAY=-1',
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYMONTHDAY=5;BYHOUR=9,17;BYSETPOS=2',
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=MONTHLY;INTERVAL=1;BYDAY=MO,TU,WE,TH,FR;BYSETPOS=-1',
        'DTSTART;TZID=UTC:20300101T000000 RRULE:FREQ=HOURLY;INTERVAL=1;BYMONTH=2;BYMONTHDAY=29',
    ],
)
def test_rules_that_can_match_are_not_marked(rrule):
    from awx.main.models.schedules import NeverMatchingRule

    assert not any(isinstance(r, NeverMatchingRule) for r in Schedule.rrulestr(rrule)._rrule)


@pytest.mark.django_db
def test_saving_a_schedule_with_far_end_date_is_quick_and_keeps_the_end_date(job_template):
    started = time.process_time()
    s = Schedule.objects.create(
        name='far', rrule='DTSTART;TZID=UTC:20260101T000000 RRULE:FREQ=MINUTELY;INTERVAL=1;UNTIL=20991231T000000Z', unified_job_template=job_template
    )
    s.update_computed_fields()
    assert time.process_time() - started < 2.0
    s.refresh_from_db()
    assert str(s.dtend) == '2099-12-31 00:00:00+00:00'


@pytest.mark.django_db
def test_end_date_of_a_schedule_that_has_ended(job_template):
    s = Schedule.objects.create(
        name='ended', rrule='DTSTART;TZID=UTC:20200101T000000 RRULE:FREQ=HOURLY;INTERVAL=1;UNTIL=20200102T000000Z', unified_job_template=job_template
    )
    s.refresh_from_db()
    assert s.next_run is None
    assert str(s.dtend) == '2020-01-02 00:00:00+00:00'
