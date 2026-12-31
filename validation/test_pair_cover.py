"""Exhaustive small graphs, plus a deliberate corrupt proof."""
import unittest,itertools,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.pair_cover import solve,verify,classify,check_classification
class TestCover(unittest.TestCase):
    def test_every_five_vertex_graph(self):
        nodes='abcde';all_edges=list(itertools.combinations(nodes,2))
        choices=[set(q)for size in range(6)for q in itertools.combinations(nodes,size)]
        for mask in range(1<<len(all_edges)):
            edges=[e for i,e in enumerate(all_edges)if mask&(1<<i)]
            valid=[a for a in choices if all(x in a or y in a for x,y in edges)]
            n=len(valid[0]);essential=set.intersection(*(s for s in valid if len(s)==n))
            proof=classify(edges)
            self.assertEqual(n,check_classification(edges,proof))
            self.assertEqual(essential,{x for x,t in proof['importance'].items()if t['required']})
    def test_cannot_drop_node_or_add_edge(self):
        e=[('p','q'),('q','r'),('p','s'),('s','r')]
        proof=solve(e)
        with self.assertRaises(ValueError):verify(e+[('q','s')],proof)
        proof['selected'].pop()
        with self.assertRaises(ValueError):verify(e,proof)
    def test_limits(self):
        with self.assertRaises(ValueError):solve([('r','r')])
        with self.assertRaises(ValueError):solve([('p','q')],max_nodes=0)
if __name__=='__main__':unittest.main()
