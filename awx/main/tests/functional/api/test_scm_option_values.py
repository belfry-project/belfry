"""A branch, refspec or address that starts with a dash would be read as an option by git: it is refused when it is saved or asked for at launch, and not used when it was saved earlier."""

from unittest import mock

import pytest

from awx.api.versioning import reverse
from awx.main.models import Credential, CredentialType, JobTemplate, Project, ProjectUpdate, WorkflowJob
from awx.main.tasks import jobs


@pytest.fixture
def ssh_credential(organization):
    # the managed types exist after migrations, and not without them
    kind = CredentialType.objects.filter(kind='ssh', managed=True).first() or CredentialType.defaults['ssh']()
    if kind.pk is None:
        kind.save()
    return Credential.objects.create(name='ssh', credential_type=kind, organization=organization, inputs={'username': 'u'})


@pytest.mark.django_db
class TestSaved:
    @pytest.mark.parametrize(
        'field, value',
        [('scm_branch', '--detach'), ('scm_branch', ' -x'), ('scm_refspec', '--upload-pack=touch /tmp/x'), ('scm_url', '--upload-pack=touch /tmp/x:y')],
    )
    def test_refused_for_a_project(self, post, admin, organization, field, value):
        data = {'name': 'p', 'organization': organization.pk, 'scm_type': 'git', 'scm_url': 'https://example.org/r.git'}
        data[field] = value
        response = post(reverse('api:project_list'), data, admin, expect=400)
        assert field in response.data

    @pytest.mark.parametrize(
        'field, value',
        [
            ('scm_branch', 'feature/a-b'),
            ('scm_branch', 'release-1.2'),
            ('scm_refspec', '+refs/heads/*:refs/remotes/origin/*'),
            ('scm_refspec', 'refs/pull/1/head:pr-1'),
            ('scm_url', 'git@example.org:group/r-1.git'),
        ],
    )
    def test_normal_values_still_work(self, post, admin, organization, field, value):
        data = {'name': 'p', 'organization': organization.pk, 'scm_type': 'git', 'scm_url': 'https://example.org/r.git'}
        data[field] = value
        post(reverse('api:project_list'), data, admin, expect=201)

    def test_refused_for_a_job_template(self, post, admin, project, inventory):
        project.allow_override = True
        project.save()
        data = {'name': 'jt', 'project': project.pk, 'inventory': inventory.pk, 'playbook': 'helloworld.yml', 'scm_branch': '--detach'}
        response = post(reverse('api:job_template_list'), data, admin, expect=400)
        assert 'scm_branch' in response.data

    def test_refused_for_an_ad_hoc_limit(self, post, admin, inventory, ssh_credential):
        data = {'inventory': inventory.pk, 'credential': ssh_credential.pk, 'module_name': 'ping', 'limit': '--connection=local'}
        response = post(reverse('api:inventory_ad_hoc_commands_list', kwargs={'pk': inventory.pk}), data, admin, expect=400)
        assert 'limit' in response.data

    def test_limit_patterns_are_not_refused(self, post, admin, inventory, ssh_credential):
        for limit in ('web1:web2', '!dbs', '~web[0-9]+'):
            data = {'inventory': inventory.pk, 'credential': ssh_credential.pk, 'module_name': 'ping', 'limit': limit}
            post(reverse('api:inventory_ad_hoc_commands_list', kwargs={'pk': inventory.pk}), data, admin, expect=201)


@pytest.mark.django_db
class TestLaunch:
    def test_branch_with_a_dash_in_front_is_refused_at_launch(self, project, inventory):
        deploy_jobtemplate = JobTemplate.objects.create(job_type='run', project=project, inventory=inventory, name='deploy-job-template')
        deploy_jobtemplate.ask_scm_branch_on_launch = True
        deploy_jobtemplate.save()
        deploy_jobtemplate.project.allow_override = True
        deploy_jobtemplate.project.save()
        prompted, ignored, errors = deploy_jobtemplate._accept_or_ignore_job_kwargs(scm_branch='--detach')
        assert 'scm_branch' in ignored and 'dash' in str(errors['scm_branch'])
        prompted, ignored, errors = deploy_jobtemplate._accept_or_ignore_job_kwargs(scm_branch='feature/a-b')
        assert prompted['scm_branch'] == 'feature/a-b' and not ignored


@pytest.mark.django_db
class TestSavedEarlier:
    @pytest.mark.parametrize('field, value', [('scm_branch', '--detach'), ('scm_refspec', '--upload-pack=touch /tmp/x')])
    def test_not_used_by_the_project_update(self, organization, field, value):
        # saved without the API, as a version before the check could have saved it
        project = Project.objects.create(name='old', organization=organization, scm_type='git', scm_url='https://example.org/r.git')
        Project.objects.filter(pk=project.pk).update(**{field: value})
        update = ProjectUpdate(project=Project.objects.get(pk=project.pk), scm_type='git', scm_url='https://example.org/r.git', **{field: value})
        with pytest.raises(RuntimeError, match='starts with a dash'):
            jobs.RunProjectUpdate().build_extra_vars_file(update, '/nonexistent')


@pytest.mark.django_db
class TestMore:
    def test_playbook_with_a_dash_in_front_is_refused_when_a_branch_may_be_chosen(self, post, admin, project, inventory):
        project.allow_override = True
        project.save()
        data = {'name': 'jt', 'project': project.pk, 'inventory': inventory.pk, 'playbook': '--list-hosts'}
        response = post(reverse('api:job_template_list'), data, admin, expect=400)
        assert 'playbook' in response.data

    def test_saved_playbook_with_a_dash_is_not_launched_nor_run(self, post, admin, project, inventory):
        jt = JobTemplate.objects.create(job_type='run', project=project, inventory=inventory, name='old', playbook='helloworld.yml')
        JobTemplate.objects.filter(pk=jt.pk).update(playbook='--list-hosts')
        response = post(reverse('api:job_template_launch', kwargs={'pk': jt.pk}), {}, admin, expect=400)
        assert 'playbook' in response.data
        job = JobTemplate.objects.get(pk=jt.pk).create_unified_job()
        with pytest.raises(RuntimeError, match='dash'):
            jobs.RunJob().build_playbook_path_relative_to_cwd(job, '/nonexistent')

    def test_bulk_launch_with_a_branch_at_the_top_level(self, post, admin, project, inventory):
        project.allow_override = True
        project.save()
        jt = JobTemplate.objects.create(
            job_type='run', project=project, inventory=inventory, name='bulk', playbook='helloworld.yml', ask_scm_branch_on_launch=True
        )
        url = reverse('api:bulk_job_launch')
        response = post(url, {'jobs': [{'unified_job_template': jt.pk}], 'scm_branch': 'feature/a-b'}, admin, expect=201)
        workflow_job = WorkflowJob.objects.get(pk=response.data['id'])
        assert workflow_job.scm_branch == 'feature/a-b'  # saved, not only accepted
        response = post(url, {'jobs': [{'unified_job_template': jt.pk}], 'scm_branch': '--detach'}, admin, expect=400)
        assert 'scm_branch' in response.data


class TestAddresses:
    @pytest.mark.parametrize(
        'url',
        [
            'git@-oProxyCommand=x:path/r.git',
            'ssh://-oProxyCommand=x/r.git',
            'ssh://git@-oProxyCommand=x/r.git',
            '-oProxyCommand=x@host:path',
            'ssh://-user@host/r.git',
        ],
    )
    def test_a_host_or_user_that_ssh_reads_as_an_option_is_refused(self, url):
        from awx.main.utils.common import update_scm_url

        with pytest.raises(ValueError):
            update_scm_url('git', url, scp_format=True)

    def test_a_user_name_of_the_credential_that_starts_with_a_dash_is_refused(self):
        from awx.main.utils.common import update_scm_url

        with pytest.raises(ValueError):
            update_scm_url('git', 'ssh://host/r.git', '-oProxyCommand=x', False, scp_format=True)
        assert update_scm_url('git', 'ssh://host/r.git', 'git', False, scp_format=True) == 'ssh://git@host/r.git'

    @pytest.mark.parametrize('url', ['git@example.org:group/r.git', 'ssh://git@example.org/r.git', 'https://example.org/r-1.git', '/srv/git/r.git'])
    def test_normal_addresses_still_work(self, url):
        from awx.main.utils.common import update_scm_url

        assert update_scm_url('git', url, scp_format=True)


class TestSourcePath:
    def test_inside_the_project_only(self, tmp_path):
        from awx.main.utils.common import scm_source_path

        project = tmp_path / 'p'
        (project / 'inv').mkdir(parents=True)
        outside = tmp_path / 'secret'
        outside.mkdir()
        (project / 'link').symlink_to(outside)
        (project / 'inv' / 'hosts').write_text('h')
        assert scm_source_path(str(project), '') == '' and scm_source_path(str(project), '/') == ''
        assert scm_source_path(str(project), 'inv/hosts') == 'inv/hosts' and scm_source_path(str(project), 'inv/../inv') == 'inv/../inv'
        assert scm_source_path(str(project), 'not/yet/there') == 'not/yet/there'
        for bad in ('/etc/passwd', '/runner/project/inv', '../secret', 'inv/../../secret', 'link', 'link/x'):
            with pytest.raises(ValueError):
                scm_source_path(str(project), bad)

    @pytest.mark.django_db
    def test_the_run_checks_the_copy_of_the_project_and_not_the_shared_directory(self, tmp_path):
        from awx.main.tasks.jobs import RunInventoryUpdate

        shared, private = tmp_path / 'shared', tmp_path / 'private'
        shared.mkdir()
        (private / 'project').mkdir(parents=True)
        (tmp_path / 'secret').write_text('s')
        (private / 'project' / 'hosts').symlink_to(tmp_path / 'secret')  # only on the branch of this inventory source
        (private / 'project' / 'good').write_text('h')
        update = mock.Mock(source='scm', source_path='hosts')
        update.inventory_source.source_project.get_project_path.return_value = str(shared)
        with pytest.raises(RuntimeError):
            RunInventoryUpdate().pseudo_build_inventory(update, str(private))
        update.source_path = 'good'
        assert RunInventoryUpdate().pseudo_build_inventory(update, str(private)) == 'project/good'

    @pytest.mark.django_db
    def test_refused_when_saved(self, post, admin, inventory, project):
        project.scm_type = 'git'
        project.save()
        data = {'name': 's', 'source': 'scm', 'source_project': project.pk, 'source_path': '/etc/passwd', 'inventory': inventory.pk}
        response = post(reverse('api:inventory_source_list'), data, admin, expect=400)
        assert 'source_path' in response.data
