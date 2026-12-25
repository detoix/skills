from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'template/tools'))
from chapters import chapters


class Chapters(unittest.TestCase):
    def test_from_current_words(self):
        tl = {'duration':90,'lines':[
            {'id':'s1_01','scene':1,'start':2},
            {'id':'s1_02','scene':1,'start':22.5},
            {'id':'s2_01','scene':2,'start':67.8}]}
        scr = '## 1. Blue\n## 2. Red'
        self.assertEqual(chapters({},tl,scr),'00:00 Blue\n01:07 Red')
        self.assertEqual(chapters({'chapters':[]},tl,scr),'')
        plan=[{'line':'s1_01','title':'A'},{'line':'s1_02','title':'B','lead':1.5}]
        self.assertEqual(chapters({'chapters':plan},tl,scr),'00:00 A\n00:21 B')
        with self.assertRaises(ValueError):
            chapters({'chapters':list(reversed(plan))},tl,scr)
