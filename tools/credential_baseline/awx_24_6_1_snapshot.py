"""Builds the AWX 24.6.1 side of the comparison from the AWX 24.6.1 source tree, without Django models.

usage: python awx_24_6_1_snapshot.py <awx-24.6.1 checkout> <out.json>
It evaluates the managed credential types and credential plugins of that tree and replays AWX 24.6.1's CredentialType.inject_credential
(copied logic) for deterministic sample inputs.
"""

import importlib.util, json, os, re, sys, tempfile, types
from jinja2 import sandbox
import yaml

root, outfile = sys.argv[1], sys.argv[2]
cred_dir = os.path.join(root, 'awx/main/models/credential')


def gettext_noop(s):
    return s


# ---- stubs so that the AWX modules import without Django models
def mod(name, **attrs):
    m = types.ModuleType(name)
    m.__dict__.update(attrs)
    sys.modules[name] = m
    return m


class _Settings:
    DEBUG = False
    VMWARE_VALIDATE_CERTS = False
    VMWARE_ESXI_VALIDATE_CERTS = False


mod('django')
mod('django.conf', settings=_Settings())
mod('django.utils')
mod('django.utils.translation', gettext_lazy=gettext_noop, gettext_noop=gettext_noop)
mod('awx')
mod('awx.main')
mod('awx.main.utils')
mod('awx.main.utils.execution_environments', to_container_path=lambda path, private_data_dir: path)

# injectors.py
spec = importlib.util.spec_from_file_location('awx_injectors', os.path.join(cred_dir, 'injectors.py'))
builtin_injectors = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builtin_injectors)

# type definitions: evaluate the ManagedCredentialType(...) statements of __init__.py
src = open(os.path.join(cred_dir, '__init__.py'), encoding='utf-8').read()
start = src.index("ManagedCredentialType(\n    namespace='ssh'")
end = src.index('class CredentialInputSource')
registry = {}


class ManagedCredentialType(types.SimpleNamespace):
    def __init__(self, namespace, **kw):
        kw.setdefault('inputs', {})
        kw.setdefault('injectors', {})
        super().__init__(namespace=namespace, **kw)
        registry[namespace] = self


exec(
    compile(src[start:end], 'awx-24.6.1-credential-types', 'exec'),
    {'ManagedCredentialType': ManagedCredentialType, 'gettext_noop': gettext_noop, 'builtin_injectors': builtin_injectors},
)

# credential plugins (external lookups)
pkg_dir = os.path.join(root, 'awx/main/credential_plugins')
pkg = mod('awx.main.credential_plugins')
pkg.__path__ = [pkg_dir]
plugin_eps = {
    'conjur': ('conjur', 'conjur_plugin'),
    'hashivault_kv': ('hashivault', 'hashivault_kv_plugin'),
    'hashivault_ssh': ('hashivault', 'hashivault_ssh_plugin'),
    'azure_kv': ('azure_kv', 'azure_keyvault_plugin'),
    'aim': ('aim', 'aim_plugin'),
    'centrify_vault_kv': ('centrify_vault', 'centrify_plugin'),
    'thycotic_dsv': ('dsv', 'dsv_plugin'),
    'thycotic_tss': ('tss', 'tss_plugin'),
    'aws_secretsmanager_credential': ('aws_secretsmanager', 'aws_secretmanager_plugin'),
}
plugins = {}
for ns, (m, attr) in plugin_eps.items():
    plugins[ns] = getattr(importlib.import_module('awx.main.credential_plugins.' + m), attr)

# ---- inventory sources
inv_src = open(os.path.join(root, 'awx/main/models/inventory.py'), encoding='utf-8').read()
m = re.search(r"SOURCE_CHOICES = \[(.*?)\n    \]", inv_src, re.S)
inventory_sources = re.findall(r"\('(\w+)',", m.group(1))

# ---- sample inputs and replay of inject_credential
KEY = '-----BEGIN PRIVATE KEY-----\nxyz==\n-----END PRIVATE KEY-----'


def sample_inputs(inputs):
    out = {}
    for f in inputs.get('fields', []):
        if f['type'] == 'boolean':
            out[f['id']] = True
        elif f.get('choices'):
            out[f['id']] = f['choices'][0]
        elif f.get('format') == 'ssh_private_key':
            out[f['id']] = KEY
        else:
            out[f['id']] = 'V_' + f['id']
    return out


class FakeCred:
    def __init__(self, ct, inputs):
        self.ct, self.inputs, self.dynamic_input_fields = ct, inputs, []

    def get_input(self, name, **kw):
        if name in self.inputs:
            return self.inputs[name]
        if 'default' in kw:
            return kw['default']
        raise AttributeError(name)

    def has_input(self, name):
        return name in self.inputs


ENV_BLOCKLIST = (
    'VIRTUAL_ENV',
    'PATH',
    'PYTHONPATH',
    'JOB_ID',
    'INVENTORY_ID',
    'INVENTORY_SOURCE_ID',
    'INVENTORY_UPDATE_ID',
    'AD_HOC_COMMAND_ID',
    'REST_API_URL',
    'REST_API_TOKEN',
    'MAX_EVENT_RES',
    'CALLBACK_QUEUE',
    'CALLBACK_CONNECTION',
    'CACHE',
    'JOB_CALLBACK_DEBUG',
    'INVENTORY_HOSTVARS',
    'AWX_HOST',
    'PROJECT_REVISION',
    'SUPERVISOR_CONFIG_PATH',
)


def awx_inject(ct, cred, env, safe_env, args, d):
    """copy of AWX 24.6.1 CredentialType.inject_credential"""
    if not ct.injectors:
        if getattr(ct, 'managed', True) and ct.namespace in dir(builtin_injectors):
            injected = {}
            getattr(builtin_injectors, ct.namespace)(cred, injected, d)
            env.update(injected)
        return

    class TowerNamespace:
        pass

    tower = TowerNamespace()
    ns = {'tower': tower}
    [f['id'] for f in ct.inputs.get('fields', []) if f.get('secret')]
    for fn in list(set(list(cred.inputs.keys()))):
        v = cred.get_input(fn)
        if type(v) is bool:
            ns[fn] = v
            continue
        if len(v):
            ns[fn] = v
    for f in ct.inputs.get('fields', []):
        if f['type'] == 'boolean' and f['id'] not in cred.inputs:
            ns[f['id']] = False
        if f.get('format') == 'ssh_private_key' and f['id'] in ns and not ns[f['id']].endswith('\n'):
            ns[f['id']] += '\n'
    sb = sandbox.ImmutableSandboxedEnvironment()
    for label, tmpl in ct.injectors.get('file', {}).items():
        data = sb.from_string(tmpl).render(**ns)
        _, path = tempfile.mkstemp(dir=os.path.join(d, 'env'))
        open(path, 'w').write(data)
        if label.find('.') == -1:
            tower.filename = path
        else:
            if not hasattr(tower, 'filename'):
                tower.filename = TowerNamespace()
            setattr(tower.filename, label.split('.')[1], path)
    for k, tmpl in ct.injectors.get('env', {}).items():
        if k.startswith('ANSIBLE_') or k in ENV_BLOCKLIST:
            continue
        env[k] = sb.from_string(tmpl).render(**ns)

    def bev(node):
        if isinstance(node, dict):
            return {bev(k): bev(v) for k, v in node.items()}
        if isinstance(node, list):
            return [bev(x) for x in node]
        return sb.from_string(node).render(**ns)

    ev = bev(ct.injectors.get('extra_vars', {}))
    if ev:
        handle, path = tempfile.mkstemp(dir=os.path.join(d, 'env'))
        f = os.fdopen(handle, 'w')
        f.write(yaml.safe_dump(ev))
        f.close()
        args.extend(['-e', '@%s' % path])


def normalise(env, args, d):
    """replace temp file paths by their content so that runs can be compared"""

    def sub(v):
        if isinstance(v, str) and v.startswith(d):
            return 'FILE<<' + open(v).read() + '>>'
        return v

    return {k: sub(v) for k, v in sorted(env.items())}, [sub(a[1:]) if a.startswith('@') and a[1:].startswith(d) else a for a in args]


def describe_fields(inputs):
    return [
        {
            'id': f['id'],
            'type': f.get('type'),
            'secret': bool(f.get('secret')),
            'multiline': bool(f.get('multiline')),
            'choices': f.get('choices'),
            'format': f.get('format'),
            'default': f.get('default'),
            'ask_at_runtime': bool(f.get('ask_at_runtime')),
        }
        for f in inputs.get('fields', [])
    ]


result = {'types': {}, 'lookups': {}, 'inventory_sources': inventory_sources}
for ns, ct in registry.items():
    inputs = sample_inputs(ct.inputs)
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, 'env'))
        env, args = {}, []
        awx_inject(ct, FakeCred(ct, inputs), env, {}, args, d)
        env, args = normalise(env, args, d)
    result['types'][ns] = {
        'name': ct.name,
        'kind': ct.kind,
        'fields': describe_fields(ct.inputs),
        'required': ct.inputs.get('required', []),
        'sample_inputs': inputs,
        'env': env,
        'args': args,
        'has_declarative_injectors': bool(ct.injectors),
    }
for ns, p in plugins.items():
    result['lookups'][ns] = {
        'name': p.name,
        'fields': describe_fields(p.inputs),
        'metadata': describe_fields({'fields': p.inputs.get('metadata', [])}),
        'required': p.inputs.get('required', []),
        'has_backend': callable(p.backend),
    }
json.dump(result, open(outfile, 'w'), indent=1, sort_keys=True, default=str)
print(len(result['types']), 'types', len(result['lookups']), 'lookups', len(inventory_sources), 'inventory sources')
