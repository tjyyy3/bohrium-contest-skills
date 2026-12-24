import itertools
import tempfile
import unittest
import xml.etree.ElementTree as ET

from PIL import Image
from selftest import RELATIONS
from geometry import endpoints, overlap, plan, rectangle
from relations import normalize_relations
from render import font_for, markers, render_diagram


class Geometry(unittest.TestCase):
    def audit(self, raw, vertical):
        nodes, edges = normalize_relations(raw)
        ids = [n["id"] for n in nodes]
        sizes = [(80, 30) if e["label"] else (0, 0) for e in edges]
        boxes, paths, labels, crossings = plan(ids, edges, [(60, 35)]*len(ids), sizes, vertical)
        self.assertEqual(len(paths), len(edges))
        obstacles = list(boxes.values()) + [b for b in labels if b]
        for a,b in itertools.combinations(obstacles,2):
            self.assertFalse(overlap(a,b,12))
        ports = set()
        segments = []
        hits = []
        for i, (e,path) in enumerate(zip(edges,paths)):
            self.assertEqual(bool(labels[i]), bool(e["label"]))
            for node,pt,nxt in zip(endpoints(e), (path[0],path[-1]),(path[1],path[-2])):
                x,y = pt
                l,t,r,b = boxes[node]
                self.assertNotIn(pt, ports)
                ports.add(pt)
                if l < x < r:
                    self.assertIn(y, (t,b))
                    self.assertEqual(nxt[0],x)
                    self.assertGreaterEqual((nxt[1]-y)*(1 if y==b else -1), 20)
                else:
                    self.assertTrue(t < y < b)
                    self.assertIn(x,(l,r))
                    self.assertEqual(nxt[1],y)
                    self.assertGreaterEqual((nxt[0]-x)*(1 if x==r else -1), 20)
            for j,(a,b) in enumerate(zip(path,path[1:])):
                self.assertNotEqual(a[0]==b[0], a[1]==b[1])
                seg = rectangle(a,b)
                for node,box in boxes.items():
                    if (j==0 and node==endpoints(e)[0]) or (j==len(path)-2 and node==endpoints(e)[1]):
                        continue
                    self.assertFalse(overlap(seg,box,12))
                for label in labels:
                    if label:
                        self.assertFalse(overlap(seg,label,12))
                for k,other in segments:
                    if i!=k and overlap(seg,other):
                        h,v = sorted([seg,other],key=lambda s:s[3]-s[1])
                        self.assertTrue(h[0]<v[0]<h[2] and v[1]<h[1]<v[3])
                        hits.append((v[0],h[1]))
                segments.append((i,seg))
        self.assertCountEqual(hits,crossings)
        return boxes,paths,crossings

    def test_reverse_ranking_skip_and_feedback(self):
        for v in (True,False):
            boxes,p,c = self.audit(["B <- A","B -| C","A -> C"],v)
            self.assertLess(boxes["A"][int(v)], boxes["B"][int(v)])
            self.assertEqual(c,[])
            self.assertLessEqual(len(p[2]),4)
            self.audit(["A → B","B → C","C → A","C → D","A -- E"],v)

    def test_fan_in_and_out(self):
        for v in (True,False):
            for arrow in ("→","←"):
                for n in (2,3,6,9):
                    with self.subTest(vertical=v, arrow=arrow, n=n):
                        self.assertEqual(self.audit([f"{i}{arrow}Q (case {i})" for i in range(n)],v)[2],[])

    def test_self_loop_parallel_reciprocal_disconnected(self):
        for v in (True,False):
            self.audit({"nodes":list("ABCDE"),"relations":["A→B","A→B","B→A","A→A","C↔D"]},v)
            self.audit({"nodes":["single"],"edges":[]},v)

    def test_crossings(self):
        for v in (True,False):
            self.assertTrue(self.audit([f"{a}→{b}" for a in "ABC" for b in "DEF"],v)[2])

    def test_marker_geometry(self):
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
            path=[(0,0),(52*dx,52*dy)]
            self.assertFalse(markers(path,"none"))
            self.assertEqual([m[1][0] for m in markers(path,"both")],path)
            for kind in ("forward","backward"):
                shape, points=markers(path,kind)[0]
                self.assertEqual(shape,"arrow")
                self.assertEqual(points[0],path[-1])
                for x,y in points[1:]:
                    self.assertEqual(dx*x+dy*y,36)
            for kind in ("inhibit","reverse_inhibit"):
                shape, points=markers(path,kind)[0]
                self.assertEqual(shape,"bar")
                self.assertEqual([dx*x+dy*y for x,y in points],[50,50])
                self.assertEqual(abs(points[1][0]-points[0][0])+abs(points[1][1]-points[0][1]),20)

    def test_decoded_graphics(self):
        long = "ATP & ADP <α> " * 6
        complex_graph = ["A -> B (stimulate)","B -> A (return)","A -| B (block)",
                         "A -> A (loop)","A -> C","B -> C","C -> D","D -> B","D ↔ E"]
        for layout in ("vertical","horizontal"):
            for raw in (RELATIONS,complex_graph,{"nodes":{"x":long,"y":"乙\n丙"},"edges":["x→y (A & B)"]}):
                with tempfile.TemporaryDirectory() as tmp:
                    n,e = normalize_relations(raw)
                    meta = render_diagram(n,e,tmp,layout)
                    with Image.open(meta["png"]) as im:
                        im.load()
                        self.assertEqual(im.size,(meta["width"],meta["height"]))
                        self.assertEqual(im.width<im.height,layout=="vertical")
                    svg=ET.parse(meta["svg"])
                    self.assertEqual(len(svg.findall(".//{*}polygon")),sum(
                        {"none":0,"both":2,"inhibit":0}.get(a["direction"],1) for a in e))
                    self.assertEqual(len(svg.findall('.//*[@class="bar"]')),sum(a["direction"]=="inhibit" for a in e))
                    texts=svg.findall(".//*[@aria-label]")
                    self.assertCountEqual([g.get("aria-label") for g in texts],[a["label"] for a in n+e if a["label"]])
                    for g in texts:
                        self.assertEqual("".join(x.text or "" for x in g),g.get("aria-label").replace("\n",""))

    def test_missing_font(self):
        with self.assertRaises(ValueError):
            font_for("A", "no-such-g02-font.ttf")
