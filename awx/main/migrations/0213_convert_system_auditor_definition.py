import logging

from django.db import migrations

logger = logging.getLogger('awx.main.migrations')


def convert_system_auditor_definition(apps, schema_editor):
    """
    AWX 24.6.1 stores the system auditor flag as an assignment of the role definition
    "System Auditor" (set through the API, SSO or the UI). Belfry reads the flag from "Platform Auditor",
    and migrations 0192 and 0210 only copy the pre-24.1 singleton role, so these users were
    left with a global view permission but without is_system_auditor.
    Give every holder of "System Auditor" the "Platform Auditor" definition and remove the old definition.
    Runs for databases that were already migrated with an earlier Belfry version as well, as long as the old definition is still there.
    """
    RoleDefinition = apps.get_model('dab_rbac', 'RoleDefinition')
    RoleUserAssignment = apps.get_model('dab_rbac', 'RoleUserAssignment')
    Permission = apps.get_model('dab_rbac', 'DABPermission')

    old_rd = RoleDefinition.objects.filter(name='System Auditor').first()
    if not old_rd:
        return

    auditor_rd, created = RoleDefinition.objects.get_or_create(
        name='Platform Auditor',
        defaults={'description': 'Migrated singleton role giving read permission to everything', 'managed': True},
    )
    if created:
        auditor_rd.permissions.add(*list(Permission.objects.filter(codename__startswith='view')))

    # Databases migrated with Belfry 1.0 to 1.3.2 got Platform Auditor for members of the stale singleton role by 0210.
    # We cannot tell for sure who was demoted in AWX, so only report them.
    Role = apps.get_model('main', 'Role')
    singleton = Role.objects.filter(singleton_name='system_auditor').first()
    if singleton:
        old_ids = set(RoleUserAssignment.objects.filter(role_definition=old_rd).values_list('user_id', flat=True))
        only_singleton = set(singleton.members.values_list('id', flat=True)) - old_ids
        granted = set(RoleUserAssignment.objects.filter(role_definition=auditor_rd, user_id__in=only_singleton).values_list('user_id', flat=True))
        if granted:
            logger.warning(f'Users {sorted(granted)} are Platform Auditor only through the old system_auditor role; check whether they were auditors in AWX')

    current_user_ids = set(RoleUserAssignment.objects.filter(role_definition=auditor_rd).values_list('user_id', flat=True))
    ct = 0
    for assignment in RoleUserAssignment.objects.filter(role_definition=old_rd):
        if assignment.user_id in current_user_ids:
            continue
        RoleUserAssignment.objects.create(user_id=assignment.user_id, role_definition=auditor_rd)
        current_user_ids.add(assignment.user_id)
        ct += 1

    # cascades to the old assignments
    old_rd.delete()
    logger.info(f'Converted System Auditor to Platform Auditor for {ct} users')


class Migration(migrations.Migration):
    dependencies = [
        ('main', '0212_create_metrics_utility_functions'),
    ]

    operations = [
        migrations.RunPython(convert_system_auditor_definition, migrations.RunPython.noop),
    ]
