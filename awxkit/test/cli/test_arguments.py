import pytest

from awxkit.cli import CLI


@pytest.fixture
def cli():
    cli = CLI()
    cli.parse_args(['awx', 'users', 'list'])
    return cli


@pytest.fixture
def options():
    fields = {'id': {}, 'username': {'filterable': True}, 'password': {'filterable': False}, 'organization': {}}
    return type('Opts', (), {'options': {'GET': fields, 'POST': fields}})()


def test_filters_of_the_api_are_passed_on_for_list(cli, options):
    filters, unknown = cli._split_extra_arguments(['--username__startswith', 'pl', '--organization__name=x', '--not__username', 'a'], 'list', options)
    assert filters == {'username__startswith': 'pl', 'organization__name': 'x', 'not__username': 'a'}
    assert unknown == []


def test_options_that_do_not_exist_are_reported(cli, options):
    filters, unknown = cli._split_extra_arguments(['--usernam', 'pl', '--foo=1', '-z'], 'list', options)
    assert filters == {}
    assert unknown == ['--usernam', '--foo=1', '-z']


def test_a_field_with_a_lookup_is_no_filter_outside_list(cli, options):
    filters, unknown = cli._split_extra_arguments(['--username__startswith', 'pl'], 'create', options)
    assert filters == {} and unknown == ['--username__startswith']


def test_global_options_after_the_resource_are_not_unknown(cli, options):
    filters, unknown = cli._split_extra_arguments(['--conf.host', 'http://x', '-v', '--conf.insecure'], 'list', options)
    assert filters == {} and unknown == []


def test_negative_numbers_are_values(cli, options):
    assert cli._split_extra_arguments(['--verbosity', '-1'], 'create', options) == ({}, ['--verbosity'])
