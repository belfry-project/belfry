import pytest
from django.db import connection

from awx.main.models import Host, Inventory
from awx.main.utils.filters import SmartFilter
from awx.main.utils.fact_search import FactSearchError, fact_q, split_in_values

BIG = '12345678901234567890123'


@pytest.mark.parametrize(
    'value, expected',
    [
        ('x,y', ['x', 'y']),
        ('a, b ,c', ['a', 'b', 'c']),
        ('"a,b",c', ['a,b', 'c']),
        ('a\\,b,c', ['a,b', 'c']),
        ('\\"a,b\\",c', ['a,b', 'c']),
        ('"x"', ['x']),
        ('5" disk,x', ['5" disk', 'x']),
        ('a,', ['a', '']),
    ],
)
def test_split_in_values(value, expected):
    assert split_in_values(value) == expected


@pytest.mark.parametrize('value', ['abc', '1e999', '9' * 251, 'nan', ''])
def test_number_that_cannot_be_compared_is_refused_with_a_message(value):
    with pytest.raises(FactSearchError, match='expects a number'):
        fact_q(['a'], 'gt', value)


@pytest.mark.django_db
@pytest.mark.skipif(connection.vendor != 'postgresql', reason='fact search needs PostgreSQL')
class TestFactSearchValues:
    @pytest.fixture
    def hosts(self, organization):
        inventory = Inventory.objects.create(name='facts-inv', organization=organization)
        facts = {
            'comma': {'role': 'web,db', 'serial': int(BIG)},
            'plain': {'role': 'web', 'serial': int(BIG) + 1},
            'small': {'role': 'db', 'serial': 5},
            'text': {'role': 'x', 'serial': BIG},
        }
        for name, f in facts.items():
            Host.objects.create(name=name, inventory=inventory, ansible_facts=f)
        return inventory

    def names(self, filter_string):
        return sorted(SmartFilter.query_from_string(filter_string).values_list('name', flat=True))

    def test_in_with_comma_in_value(self, hosts):
        assert self.names('ansible_facts__role__in=web\\,db') == ['comma']
        assert self.names('ansible_facts__role__in="web,db"') == ['plain', 'small']  # a quoted filter value is a list, as before
        assert self.names('ansible_facts__role__in="\\"web,db\\",db"') == ['comma', 'small']
        assert self.names('ansible_facts__role__in=web,db') == ['plain', 'small']

    def test_numbers_of_more_than_15_digits(self, hosts):
        assert self.names('ansible_facts__serial__gt=%s' % BIG) == ['plain']
        assert self.names('ansible_facts__serial__gte=%s' % BIG) == ['comma', 'plain', 'text']
        assert self.names('ansible_facts__serial__lt=%s' % BIG) == ['small']
        assert self.names('ansible_facts__serial__in=%s' % BIG) == ['comma', 'text']
        assert self.names('ansible_facts__serial__gt=1e3') == ['comma', 'plain', 'text']
