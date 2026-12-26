"""A decision on an approval and its time limit do not overwrite each other."""

from datetime import timedelta
from unittest import mock

import pytest
from django.utils.timezone import now

from awx.api.versioning import reverse
from awx.main.models import WorkflowApproval, WorkflowApprovalTemplate
from awx.main.scheduler import TaskManager


@pytest.fixture
def approval(controlplane_instance_group):
    template = WorkflowApprovalTemplate.objects.create(name='appr', timeout=30)
    approval = template.create_unified_job()
    approval.status = 'pending'
    approval.save(update_fields=['status'])
    WorkflowApproval.objects.filter(pk=approval.pk).update(expires=now() - timedelta(seconds=5))
    return WorkflowApproval.objects.get(pk=approval.pk)


@pytest.fixture
def quiet():
    with (
        mock.patch('awx.main.models.unified_jobs.UnifiedJob.websocket_emit_status'),
        mock.patch('awx.main.models.workflow.WorkflowApproval.send_approval_notification'),
    ):
        yield


@pytest.mark.django_db
def test_time_limit_does_not_overwrite_a_decision_made_just_before(approval, admin_user, quiet):
    stale = WorkflowApproval.objects.get(pk=approval.pk)  # what the task manager looked at: still pending
    assert stale.status == 'pending'
    WorkflowApproval.objects.get(pk=approval.pk).approve()
    TaskManager().timeout_approval_node(stale)
    approval.refresh_from_db()
    assert approval.status == 'successful'
    assert not approval.timed_out


@pytest.mark.django_db
def test_decision_after_the_time_limit_does_not_overwrite_it(approval, quiet):
    stale = WorkflowApproval.objects.get(pk=approval.pk)
    TaskManager().timeout_approval_node(approval)
    assert WorkflowApproval.objects.get(pk=approval.pk).status == 'failed'
    assert stale.approve() is None
    assert stale.deny() is None
    final = WorkflowApproval.objects.get(pk=approval.pk)
    assert final.status == 'failed' and final.timed_out


@pytest.mark.django_db
def test_time_limit_still_fails_a_pending_approval(approval, quiet):
    TaskManager().timeout_approval_node(approval)
    approval.refresh_from_db()
    assert approval.status == 'failed' and approval.timed_out
    assert 'has expired' in approval.job_explanation


@pytest.mark.django_db
def test_api_answers_400_when_the_approval_was_decided_in_between(approval, post, admin_user, quiet):
    with mock.patch('awx.main.models.workflow.WorkflowApproval._decide', return_value=False):
        post(reverse('api:workflow_approval_approve', kwargs={'pk': approval.pk}), {}, admin_user, expect=400)
        post(reverse('api:workflow_approval_deny', kwargs={'pk': approval.pk}), {}, admin_user, expect=400)
