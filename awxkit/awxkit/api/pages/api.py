from collections import defaultdict
import itertools
import logging
import secrets

from awxkit.api.resources import resources
from awxkit.config import config
import awxkit.exceptions as exc
from . import base
from . import page
from .. import utils
from ..mixins import has_create

log = logging.getLogger(__name__)


EXPORTABLE_RESOURCES = [
    'users',
    'organizations',
    'teams',
    'credential_types',
    'credentials',
    'notification_templates',
    'projects',
    'inventory',
    'inventory_sources',
    'job_templates',
    'workflow_job_templates',
    'execution_environments',
    'schedules',
]


EXPORTABLE_RELATIONS = ['Roles', 'NotificationTemplates', 'WorkflowJobTemplateNodes', 'Credentials', 'Hosts', 'Groups', 'ExecutionEnvironments', 'Schedules']


# These are special-case related objects, where we want only in this
# case to export a full object instead of a natural key reference.
DEPENDENT_EXPORT = [
    ('JobTemplate', 'Label'),
    ('JobTemplate', 'SurveySpec'),
    ('JobTemplate', 'Schedule'),
    ('WorkflowJobTemplate', 'Label'),
    ('WorkflowJobTemplate', 'SurveySpec'),
    ('WorkflowJobTemplate', 'Schedule'),
    ('WorkflowJobTemplate', 'WorkflowJobTemplateNode'),
    ('InventorySource', 'Schedule'),
    ('Inventory', 'Group'),
    ('Inventory', 'Host'),
    ('Inventory', 'Label'),
    ('WorkflowJobTemplateNode', 'WorkflowApprovalTemplate'),
]


# This is for related views where it is unneeded to export anything,
# such as because it is a calculated subset of objects covered by a
# different view.
DEPENDENT_NONEXPORT = [
    ('InventorySource', 'groups'),
    ('InventorySource', 'hosts'),
    ('Inventory', 'root_groups'),
    ('Group', 'all_hosts'),
    ('Group', 'potential_children'),
    ('Host', 'all_groups'),
    ('WorkflowJobTemplateNode', 'create_approval_template'),
]


class Api(base.Base):
    pass


page.register_page(resources.api, Api)


class ApiV2(base.Base):
    # Export methods

    def _export(self, _page, post_fields):
        # Drop any (credential_type) assets that are being managed by the instance.
        if _page.json.get('managed'):
            log.debug("%s is managed, skipping.", _page.endpoint)
            return None
        if post_fields is None:  # Deprecated endpoint or insufficient permissions
            log.error("Object export failed: %s", _page.endpoint)
            self._has_error = True
            return None

        # Note: doing _page[key] automatically parses json blob strings, which can be a problem.
        fields = {key: _page.json[key] for key in post_fields if key in _page.json and key not in _page.related and key != 'id'}

        # iterate over direct fields in the object
        for key in post_fields:
            if key in _page.related:
                related = _page.related[key]
            else:
                if post_fields[key]['type'] == 'id' and _page.json.get(key) is not None:
                    log.warning("Related link %r missing from %s, attempting to reconstruct endpoint.", key, _page.endpoint)
                    res_pattern, resource = getattr(resources, key, None), None
                    if res_pattern:
                        try:
                            top_level = res_pattern.split('/')[3]
                            resource = getattr(self, top_level, None)
                        except IndexError:
                            pass
                    if resource is None:
                        log.error("Unable to infer endpoint for %r on %s.", key, _page.endpoint)
                        self._has_error = True
                        continue
                    related = self._filtered_list(resource, _page.json[key]).results[0]
                else:
                    continue

            rel_endpoint = self._cache.get_page(related)
            if rel_endpoint is None:  # This foreign key is unreadable
                if post_fields[key].get('required'):
                    log.error("Foreign key %r export failed for object %s.", key, _page.endpoint)
                    self._has_error = True
                    return None
                log.warning("Foreign key %r export failed for object %s, setting to null", key, _page.endpoint)
                continue

            # Workflow approval templates have a special creation endpoint,
            # therefore we are skipping the export via natural key.
            if rel_endpoint.__item_class__.__name__ == 'WorkflowApprovalTemplate':
                continue

            rel_natural_key = rel_endpoint.get_natural_key(self._cache)
            if rel_natural_key is None:
                log.error("Unable to construct a natural key for foreign key %r of object %s.", key, _page.endpoint)
                self._has_error = True
                return None  # This foreign key has unresolvable dependencies
            fields[key] = rel_natural_key

        # iterate over related fields in the object
        related = {}
        for key, rel_endpoint in _page.related.items():
            # skip if no endpoint for this related object
            if not rel_endpoint:
                continue

            rel = rel_endpoint._create()

            if rel.__item_class__.__name__ != 'WorkflowApprovalTemplate':
                if key in post_fields:
                    continue

            is_relation = rel.__class__.__name__ in EXPORTABLE_RELATIONS

            # determine if the parent object and the related object that we are processing through are related
            # if this tuple is in the DEPENDENT_EXPORT than we output the full object
            # else we output the natural key
            is_dependent = (_page.__item_class__.__name__, rel.__item_class__.__name__) in DEPENDENT_EXPORT

            is_blocked = (_page.__item_class__.__name__, key) in DEPENDENT_NONEXPORT
            if is_blocked or not (is_relation or is_dependent):
                continue

            # if the rel is of WorkflowApprovalTemplate type, get rel_post_fields from create_approval_template endpoint
            rel_option_endpoint = rel_endpoint
            export_key = key
            if rel.__item_class__.__name__ == 'WorkflowApprovalTemplate':
                export_key = 'create_approval_template'
                rel_option_endpoint = _page.related.get('create_approval_template')

            rel_post_fields = utils.get_post_fields(rel_option_endpoint, self._cache)
            if rel_post_fields is None:
                log.debug("%s is a read-only endpoint.", rel_endpoint)
                continue
            is_attach = 'id' in rel_post_fields  # This is not a create-only endpoint.

            if is_dependent:
                by_natural_key = False
            elif is_relation and is_attach and not is_blocked:
                by_natural_key = True
            else:
                continue

            rel_page = self._cache.get_page(rel_endpoint)

            if rel_page is None:
                continue

            if 'results' in rel_page:
                results = (x.get_natural_key(self._cache) if by_natural_key else self._export(x, rel_post_fields) for x in rel_page.results)
                related[export_key] = [x for x in results if x is not None]
            elif rel.__item_class__.__name__ == 'WorkflowApprovalTemplate':
                related[export_key] = self._export(rel_page, rel_post_fields)
            else:
                related[export_key] = rel_page.json

        if related:
            fields['related'] = related

        if _page.__item_class__.__name__ != 'WorkflowApprovalTemplate':
            natural_key = _page.get_natural_key(self._cache)
            if natural_key is None:
                log.error("Unable to construct a natural key for object %s.", _page.endpoint)
                self._has_error = True
                return None
            fields['natural_key'] = natural_key

        return fields

    def _export_list(self, endpoint):
        post_fields = utils.get_post_fields(endpoint, self._cache)
        if post_fields is None:
            return None

        if isinstance(endpoint, page.TentativePage):
            endpoint = self._cache.get_page(endpoint)
            if endpoint is None:
                return None

        assets = (self._export(asset, post_fields) for asset in endpoint.results)
        return [asset for asset in assets if asset is not None]

    def _check_for_int(self, value):
        return isinstance(value, int) or (isinstance(value, str) and value.isdecimal())

    def _filtered_list(self, endpoint, value):
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if self._check_for_int(value):
            return endpoint.get(id=int(value))

        options = self._cache.get_options(endpoint)
        identifier = next(field for field in options['search_fields'] if field in ('name', 'username', 'hostname'))
        if isinstance(value, list):
            if all(self._check_for_int(item) for item in value):
                identifier = 'or__id'
            else:
                identifier = 'or__' + identifier

        return endpoint.get(**{identifier: value}, all_pages=True)

    def export_assets(self, **kwargs):
        self._cache = page.PageCache(self.connection)

        # If no resource kwargs are explicitly used, export everything.
        all_resources = all(kwargs.get(resource) is None for resource in EXPORTABLE_RESOURCES)

        data = {}
        for resource in EXPORTABLE_RESOURCES:
            value = kwargs.get(resource)
            if all_resources or value is not None:
                endpoint = getattr(self, resource)
                if value:
                    endpoint = self._filtered_list(endpoint, value)
                data[resource] = self._export_list(endpoint)

        self._warn_assignments_without_old_form(data)

        return data

    def _warn_assignments_without_old_form(self, data):
        """Roles of users and teams are exported in the old form (the roles of /users/1/roles/). Role assignments
        that have no old form (those of custom role definitions) cannot be exported: say how many, never silently."""
        custom = defaultdict(int)  # (role definition, kind of object) -> number of assignments
        managed = defaultdict(int)  # (kind of subject, name of subject) -> number of managed assignments on an object
        for kind, resource in (('user', 'role_user_assignments'), ('team', 'role_team_assignments')):
            page_number = 1
            while True:
                try:
                    response = self.connection.get(f"{config.api_base_path}v2/{resource}/", {'page': page_number, 'page_size': 200})
                    result = response.json()
                except Exception as e:  # an API without role definitions has no such assignments
                    log.debug("Could not read %s: %s", resource, e)
                    break
                for item in result.get('results', []):
                    summary = item.get('summary_fields', {})
                    definition = summary.get('role_definition', {})
                    subject = summary.get(kind, {})
                    if not definition.get('managed'):
                        custom[(definition.get('name'), item.get('content_type') or 'the whole system')] += 1
                    elif item.get('content_type') and (item.get('object_id') or item.get('object_ansible_id')):
                        managed[(kind, subject.get('username') or subject.get('name'))] += 1
                if not result.get('next'):
                    break
                page_number += 1

        if custom:
            log.warning(
                'Not exported: %d role assignment(s) of custom role definitions have no old form (%s). Give them again after the import.',
                sum(custom.values()),
                ', '.join('{}: {} on {}'.format(name, count, kind) for (name, kind), count in sorted(custom.items(), key=str)),
            )

        exported = defaultdict(int)
        for kind, resource in (('user', 'users'), ('team', 'teams')):
            for item in data.get(resource) or []:
                name = item.get('username') or item.get('name')
                exported[(kind, name)] = len((item.get('related') or {}).get('roles') or [])
        missing = {key: count - exported[key] for key, count in managed.items() if key in exported and count > exported[key]}
        if missing:
            log.warning(
                'Not exported: %d role assignment(s) of %s have no old form.',
                sum(missing.values()),
                ', '.join('{} {}'.format(kind, name) for (kind, name) in sorted(missing, key=str)),
            )

    # Import methods

    def _dependent_resources(self):
        page_resource = {}
        for resource in self.json:
            # The /api/v2/constructed_inventories endpoint is for the UI but will register as an Inventory endpoint
            # We want to map the type to /api/v2/inventories/ which works for constructed too
            if resource == 'constructed_inventory':
                continue
            page_resource[getattr(self, resource)._create().__item_class__] = resource
        data_pages = [getattr(self, resource)._create().__item_class__ for resource in EXPORTABLE_RESOURCES]

        for page_cls in itertools.chain(*has_create.page_creation_order(*data_pages)):
            yield page_resource[page_cls]

    @staticmethod
    def _describe(asset):
        kind = (asset.get('natural_key') or {}).get('type') or 'object'
        identifier = asset.get('name') or asset.get('username') or asset.get('hostname') or asset.get('identifier')
        return '{} "{}"'.format(kind, identifier)

    def _import_error(self, what, error):
        log.error('Import of %s failed: %s.', what, error)
        self._has_error = True

    def _attach_existing(self, endpoint, _page):
        # A shared object (a label) that already exists is not created again,
        # so it must still be attached to the object that names it.
        existing = {item['id'] for item in endpoint.get(all_pages=True).results}
        if _page['id'] in existing:
            return
        try:
            endpoint.post({'id': _page['id']})
        except exc.NoContent:  # desired exception on successful (dis)association
            pass

    def _import_list(self, endpoint, assets, attach=False):
        log.debug("_import_list -- endpoint: %s, assets: %s", endpoint.endpoint, repr(assets))
        post_fields = utils.get_post_fields(endpoint, self._cache)

        changed = False

        for asset in assets:
            what = self._describe(asset)
            try:
                _page = self._import_one(endpoint, post_fields, asset, what, attach)
            except Exception as e:  # one failing object never stops the others
                self._import_error(what, e)
                continue
            if _page is None:
                continue
            changed = True

            # Queue up everything related to be either created or assigned.
            for name, S in asset.get('related', {}).items():
                if not S:
                    continue
                if name == 'roles':
                    indexed_roles = defaultdict(list)
                    for role in S:
                        if role.get('content_object') is None:
                            continue
                        indexed_roles[role['content_object']['type']].append(role)
                    self._roles.append((_page, indexed_roles))
                else:
                    self._related.append((_page, name, S))

        return changed

    def _import_one(self, endpoint, post_fields, asset, what, attach):
        """Create or update one object. Returns its page, or None when it failed."""
        post_data = {}
        for field, value in asset.items():
            if field not in post_fields:
                continue
            if post_fields[field]['type'] in ('id', 'integer') and isinstance(value, dict):
                _page = self._cache.get_by_natural_key(value)
                post_data[field] = _page['id'] if _page is not None else None
            else:
                post_data[field] = utils.remove_encrypted(value)

        kind = asset['natural_key']['type']

        if kind == 'schedule' and post_data.get('inventory') is not None and isinstance(asset.get('unified_job_template'), dict):
            # The export shows the inventory of the template when the schedule has none of its own.
            # Send it only when it differs from the one of the template: a schedule can only
            # choose its own inventory when the template asks for it at launch.
            template = self._cache.get_by_natural_key(asset['unified_job_template'])
            if template is not None and template.json.get('inventory') == post_data['inventory']:
                del post_data['inventory']

        _page = self._cache.get_by_natural_key(asset['natural_key'])
        try:
            if _page is None:
                if kind == 'credential' and (post_data.get('team') or post_data.get('user')):
                    # The export of a credential of a team (or user) also names an organization,
                    # but the API creates a credential with only one of them.
                    post_data.pop('organization', None)
                if kind == 'user' and not post_data.get('password'):
                    # A new user needs a password, and the export never holds one. Use a random one that is
                    # shown nowhere, so nobody can sign in until an administrator sets a password
                    # (or the user signs in with single sign-on).
                    post_data['password'] = secrets.token_urlsafe(32)
                    log.warning(
                        'User "%s" is created with a random password that is not stored anywhere: nobody can sign in with it. '
                        'Set a password for this user, or let the user sign in with single sign-on.',
                        post_data.get('username'),
                    )
                try:
                    _page = endpoint.post(post_data)
                except exc.NoContent:
                    # desired exception under some circumstances, e.g. labels that already exist
                    if _page is None and 'name' in post_data:
                        results = endpoint.get(all_pages=True).results
                        for item in results:
                            if item['name'] == post_data['name']:
                                _page = item.get()
                                break
                        else:
                            raise
                # A manual project has no project update to wait for.
                if kind == 'project' and post_data.get('scm_type'):
                    # When creating a project, we need to wait for its
                    # first project update to finish so that associated
                    # JTs have valid options for playbook names
                    try:
                        _page.wait_until_completed(timeout=300)
                    except AssertionError:
                        # If the project update times out, try to
                        # carry on in the hopes that it will
                        # finish before it is needed.
                        pass
            else:
                # If we are an existing project and our scm_tpye is not changing don't try and import the local_path setting
                if kind == 'project' and 'local_path' in post_data and _page['scm_type'] == post_data['scm_type']:
                    del post_data['local_path']

                if kind == 'workflow_job_template_node' and (asset.get('related') or {}).get('create_approval_template') and self._has_approval(_page):
                    # The approval step of the node is compared and kept in _assign_related.
                    post_data.pop('unified_job_template', None)
                    post_data.pop('timeout', None)

                if kind == 'user':
                    if not post_data.get('password'):
                        post_data.pop('password', None)  # the export holds no password: keep the current one
                    _page = _page.patch(**post_data)
                else:
                    _page = _page.put(post_data)
                if attach and kind == 'label':
                    self._attach_existing(endpoint, _page)
        except (exc.Common, AssertionError) as e:
            self._import_error(what, e)
            log.debug("post_data: %r", post_data)
            return None

        self._cache.set_page(_page)
        return _page

    def _assign_role(self, endpoint, role):
        if 'content_object' not in role:
            return
        obj_page = self._cache.get_by_natural_key(role['content_object'])
        if obj_page is None:
            return
        try:
            role_page = obj_page.get_object_role(role['name'], by_name=True)
            endpoint.post({'id': role_page['id']})
        except exc.NoContent:  # desired exception on successful (dis)association
            pass
        except exc.Common as e:
            log.error("Role assignment failed for %s of %s: %s.", role.get('name'), role.get('content_object'), e)
            self._has_error = True

    def _assign_membership(self):
        for _page, indexed_roles in self._roles:
            role_endpoint = _page.json['related']['roles']
            for content_type in ('organization', 'team'):
                for role in indexed_roles.get(content_type, []):
                    self._assign_role(role_endpoint, role)

    def _assign_roles(self):
        for _page, indexed_roles in self._roles:
            role_endpoint = _page.json['related']['roles']
            for content_type in set(indexed_roles) - {'organization', 'team'}:
                for role in indexed_roles.get(content_type, []):
                    self._assign_role(role_endpoint, role)

    def _survey_spec_for_import(self, endpoint, _page, spec):
        """A survey of a password question is exported with the default "$encrypted$", but the API accepts that
        only when the question already has a default. Make such a question without a default and say so."""
        if not isinstance(spec, dict) or not isinstance(spec.get('spec'), list):
            return spec
        current = None
        questions = []
        for question in spec['spec']:
            default = question.get('default') if isinstance(question, dict) else None
            if isinstance(question, dict) and question.get('type') == 'password' and isinstance(default, str) and default.startswith('$encrypted$'):
                if current is None:
                    try:
                        current = {q.get('variable'): q for q in (endpoint.get().json.get('spec') or [])}
                    except exc.Common:
                        current = {}
                old = current.get(question.get('variable'), {})
                old_default = old.get('default') if old.get('type') == 'password' else None
                if not (isinstance(old_default, str) and (old_default.startswith('$encrypted$') or old_default == '')):
                    question = {k: v for k, v in question.items() if k != 'default'}
                    log.warning(
                        'Survey of %s: the password question "%s" is imported without a default, because the export does not contain secrets.',
                        self._describe_page(_page),
                        question.get('question_name') or question.get('variable'),
                    )
            questions.append(question)
        return dict(spec, spec=questions)

    @staticmethod
    def _describe_page(_page):
        kind = _page.json.get('type') or 'object'
        return '{} "{}"'.format(kind, _page.json.get('name'))

    @staticmethod
    def _has_approval(node):
        template = (node.json.get('summary_fields') or {}).get('unified_job_template') or {}
        return template.get('unified_job_type') == 'workflow_approval'

    def _approval_unchanged(self, node, wanted):
        """True when the approval step of the node is already as in the file: it is replaced by a new one otherwise."""
        if not self._has_approval(node) or wanted.get('execution_environment'):
            return False
        current = node.related['unified_job_template'].get().json
        return all(current.get(field) == wanted.get(field) for field in ('name', 'description', 'timeout'))

    def _assign_related(self):
        for _page, name, related_set in self._related:
            what = '{} of {}'.format(name, self._describe_page(_page))
            try:
                self._assign_related_one(_page, name, related_set)
            except Exception as e:  # one failing relation never stops the others
                self._import_error(what, e)

    def _assign_related_one(self, _page, name, related_set):
        endpoint = _page.related[name]
        if isinstance(related_set, dict):  # Related that are just json blobs, e.g. survey_spec
            if name == 'survey_spec':
                related_set = self._survey_spec_for_import(endpoint, _page, related_set)
            if name == 'create_approval_template' and self._approval_unchanged(_page, related_set):
                return
            endpoint.post(related_set)
            return

        if 'natural_key' not in related_set[0]:  # It is an attach set
            # Try to impedance match
            related = endpoint.get(all_pages=True)
            existing = {rel['id'] for rel in related.results}
            for item in related_set:
                rel_page = self._cache.get_by_natural_key(item)
                if rel_page is None:
                    log.error("Could not find matching object in Tower for imported relation of %s, item: %r", self._describe_page(_page), item)
                    self._has_error = True
                    continue
                if rel_page['id'] in existing:
                    continue
                try:
                    post_data = {'id': rel_page['id']}
                    endpoint.post(post_data)
                except exc.NoContent:  # desired exception on successful (dis)association
                    pass
                except exc.Common as e:
                    log.error("Object association failed for %s (%s): %s.", self._describe_page(_page), name, e)
                    self._has_error = True
                    log.debug("post_data: %r", post_data)
        else:  # It is a create set
            self._cache.get_page(endpoint)
            self._import_list(endpoint, related_set, attach=True)

        # FIXME: deal with pruning existing relations that do not match the import set

    def import_assets(self, data):
        self._cache = page.PageCache(self.connection)
        self._related = []
        self._roles = []

        changed = False

        for resource in self._dependent_resources():
            endpoint = getattr(self, resource)

            imported = self._import_list(endpoint, data.get(resource) or [])
            changed = changed or imported

        self._assign_related()
        self._assign_membership()
        self._assign_roles()

        return changed


page.register_page(resources.v2, ApiV2)
