.. _ug_scheduling:

Schedules
=========

.. index::
   pair: projects; scheduling
   pair: job templates; scheduling
   pair: workflow templates; scheduling
   pair: inventory source; scheduling

A schedule starts a job template, a workflow job template, a project update, an inventory sync or a management job at the times you define. Open **Schedules** in the navigation to see all schedules you can see. You can sort the list by name, related resource and next run, and search it, see :ref:`ug_search`.

Each row shows the name of the schedule, the resource it starts (**Related resource**) and the **Next run**. The row has a toggle (**Schedule enabled** or **Schedule disabled**) to turn the schedule on or off, and actions to edit and delete it. A disabled schedule has no next run. To delete several schedules, select them and use **Delete schedules**.

The **Schedules** tab of a job template, workflow job template, project, inventory source or management job shows the schedules of that resource only.

Create a schedule
-----------------

.. index::
   single: scheduling; add new

You can create a schedule in two ways:

- On the **Schedules** page, click **Create schedule**, and select the resource type and the resource.
- On the **Schedules** tab of a template, project, inventory source or management job, click **Create schedule**. The resource is already known.

A schedule cannot be created for a template that is missing resources, such as a job template without a project. A project with source control type **Manual** cannot have a schedule.

The form is a wizard with these steps:

1. **Details**
2. **Prompts** (only for job templates and workflow job templates that prompt on launch)
3. **Survey** (only if the template has a survey enabled)
4. **Rules**
5. **Exceptions**
6. **Review**

Details
~~~~~~~

On the **Details** step, enter:

- **Resource type** (only when you create the schedule from the **Schedules** page): **Job template**, **Workflow job template**, **Inventory source**, **Project sync** or **Management job template**. For an inventory source, first select the inventory, then the source in it.
- **Resource**: The template, project, source or management job to run.
- **Schedule name** (required) and **Description**.
- **Start date/time** (required): When the schedule starts. No run happens before this time.
- **Time zone** (required): The time zone of the start time. It defaults to the time zone of your browser. The rules of the schedule are applied in this time zone.
- **Days of data to keep**: Only for the cleanup management jobs that remove old job details or activity stream entries. It tells the job how many days of data to keep.

Prompts and survey
~~~~~~~~~~~~~~~~~~

If the template has **Prompt on launch** selected for some fields, the **Prompts** step lets you set the values that the scheduled jobs use. If the template has a survey, the **Survey** step asks the questions. The answers are saved with the schedule.

A schedule can only set extra variables if the template has **Prompt on launch** selected for **Extra variables**, or has a survey. A schedule cannot supply passwords. If a credential of the template asks for a password at launch, the schedule is refused, unless the template prompts for credentials and you select credentials that need no password.

Rules
~~~~~

A schedule needs at least one rule. Click **Add rule** to define one. A rule has these fields:

- **Frequency** (required): **Yearly**, **Monthly**, **Weekly**, **Daily**, **Hourly** or **Minutely**.
- **Interval**: Run every N periods of the frequency. For example, frequency **Daily** and interval 2 runs every second day.
- **Week start**: The first day of the week.
- **Weekdays**: The days of the week to run on.
- **Months**: The months of the year to run in.
- **Annual week(s) number**: The weeks of the year to run in.
- **Minute(s) of hour** and **Hour of day**: The minutes and hours to run at.
- **Month day(s)**: The days of the month to run on.
- **Day(s) of year**: The days of the year to run on.
- **Occurrences**: Selects one or more of the matching dates within each interval, for example the first or the last one. This is the ``BYSETPOS`` part of an iCalendar rule.
- **Schedule ending type**: **Never**, **Count** (stop after a number of runs) or **Until** (stop on a date and time).

Which fields appear depends on the frequency. You can add as many rules as you like. The schedule runs at all the times that any of its rules produce. The rules list shows the rule in iCalendar (RFC 5545) syntax and the next occurrences. Use the row actions to edit or delete a rule.

Belfry accepts these iCalendar rules:

- Each rule needs an interval of 1 or more.
- ``SECONDLY`` is not supported.
- ``COUNT`` is at most 999, and a rule cannot have both ``COUNT`` and ``UNTIL``.
- ``BYDAY`` values cannot have a numeric prefix. Use **Occurrences** with **Weekdays** instead (for example the last Friday of the month).
- ``EXDATE`` and ``RDATE`` are not used. Use exceptions to exclude dates.

Exceptions
~~~~~~~~~~

On the **Exceptions** step, click **Add exception** to define rules in the same way as above, for times at which the schedule must **not** run. An occurrence that matches an exception is left out. Exceptions are optional.

Review
~~~~~~

The **Review** step shows what you entered, the rules and the exceptions, with the timestamps of their next occurrences. Use the time zone toggle to show these times in the time zone of the schedule, or in UTC. Confirm the last step of the wizard to save the schedule.

Time zones
~~~~~~~~~~

.. caution::

   The time zone is part of the schedule. A rule such as daily at 09:00 runs at 09:00 on the clock of that time zone, also when daylight saving time starts or ends, so its time in UTC moves by an hour. If you want a fixed UTC time, select the time zone **UTC**. If a time does not exist because the clock skips it at a daylight saving change, that occurrence is skipped.

The details of a schedule show the **First run**, **Next run**, **Last run**, the **Time zone** and the full rule set, with a toggle that switches the displayed times between the time zone of the schedule and UTC. The times that Belfry stores are in UTC.

The API uses the iCalendar format. The ``rrule`` of a schedule starts with ``DTSTART;TZID=<time zone>:<date>T<time>``, followed by the ``RRULE`` lines and optional ``EXRULE`` lines for the exceptions. A start time without a time zone is refused. An ``UNTIL`` without a ``Z`` is taken to be in the time zone of ``DTSTART``.

Jobs that a schedule starts
---------------------------

A job that a schedule starts has launch type ``scheduled``. Its details show the schedule it came from. Playbook runs get the variables ``awx_schedule_id`` and ``awx_schedule_name``, see :ref:`ug_JobTemplates`.
