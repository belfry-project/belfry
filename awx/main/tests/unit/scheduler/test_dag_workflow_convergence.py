import pytest

from awx.main.scheduler.dag_workflow import WorkflowDAG

LINKS = ('success_nodes', 'failure_nodes', 'always_nodes')
# 'deleted' is a node whose job template was deleted: no job, no template
OUTCOMES = ('successful', 'failed', 'error', 'canceled', 'deleted')


class Job:
    def __init__(self, status):
        self.status = status


class Node:
    def __init__(self, id, outcome=None, ujt=True):
        self.id = id
        self.do_not_run = False
        self.job = Job(outcome) if outcome not in (None, 'deleted') else None
        self.unified_job_template = object() if (ujt and outcome != 'deleted') else None
        self.all_parents_must_converge = False


def link_satisfied(outcome, link):
    if link == 'always_nodes':
        return True
    return link == ('success_nodes' if outcome == 'successful' else 'failure_nodes')


def build(outcome1, link1, outcome2, link2, all_parents):
    # 0 -> 1, 0 -> 2 ; 1 -link1-> 3 ; 2 -link2-> 3 ; node 3 has no job yet
    g = WorkflowDAG()
    nodes = [Node(0, 'successful'), Node(1, outcome1), Node(2, outcome2), Node(3, None)]
    for n in nodes:
        g.add_node(n)
    g.add_edge(nodes[0], nodes[1], 'success_nodes')
    g.add_edge(nodes[0], nodes[2], 'success_nodes')
    g.add_edge(nodes[1], nodes[3], link1)
    g.add_edge(nodes[2], nodes[3], link2)
    nodes[3].all_parents_must_converge = all_parents
    return g, nodes


@pytest.mark.parametrize('link2', LINKS)
@pytest.mark.parametrize('outcome2', OUTCOMES)
@pytest.mark.parametrize('link1', LINKS)
@pytest.mark.parametrize('outcome1', OUTCOMES)
@pytest.mark.parametrize('all_parents', (True, False), ids=('ALL', 'ANY'))
def test_convergence_every_combination(all_parents, outcome1, link1, outcome2, link2):
    """error, canceled and a deleted template count as failure; the child runs or is marked do-not-run, never neither."""
    g, nodes = build(outcome1, link1, outcome2, link2, all_parents)
    ok = [link_satisfied(outcome1, link1), link_satisfied(outcome2, link2)]
    should_run = all(ok) if all_parents else any(ok)

    marked = g.mark_dnr_nodes()
    to_run = g.bfs_nodes_to_run()

    child = nodes[3]
    if should_run:
        assert child in to_run
        assert child not in marked
    else:
        assert child not in to_run
        # a workflow can never hang: a child that can not run is decided
        assert child in marked and child.do_not_run is True
        assert g.is_workflow_done()


@pytest.mark.parametrize('outcome', OUTCOMES)
@pytest.mark.parametrize('link', LINKS)
def test_convergence_waits_for_running_parent(outcome, link):
    g, nodes = build('running', link, outcome, 'always_nodes', True)
    nodes[1].job = Job('running')
    nodes[1].unified_job_template = object()
    g.mark_dnr_nodes()
    assert nodes[3] not in g.bfs_nodes_to_run()
