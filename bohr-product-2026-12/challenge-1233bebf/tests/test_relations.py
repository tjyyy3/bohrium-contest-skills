import unittest
import selftest
from relations import baseline, normalize_relations, parse_edge_string, relations_table


class Relations(unittest.TestCase):
    def test_symbol_tokens(self):
        for kind, symbols in {
            "forward": ["->", "-->", "→"],
            "backward": ["<-", "<--", "←"],
            "both": ["<->", "<-->", "↔", "⇄", "⇌"],
            "none": ["---", "--", "—", "–", "——", " - "],
            "inhibit": ["-|", "--|", "⊣"],
            "reverse_inhibit": ["|-", "⊢"],
        }.items():
            for token in symbols:
                with self.subTest(token=token):
                    self.assertEqual(parse_edge_string("TNF-α"+token+"B(aq)"), ("TNF-α", "B(aq)", kind, ""))

    def test_verbs_passive_and_annotations(self):
        for s in ("指向", "作用于", "激活", "促进", "生成"):
            self.assertEqual(parse_edge_string(f"A {s} B"), ("A", "B", "forward", s))
        self.assertEqual(parse_edge_string("B由A生成"), ("A", "B", "forward", "生成"))
        self.assertEqual(parse_edge_string("B 由 A 抑制"), ("A", "B", "inhibit", "抑制"))
        self.assertEqual(parse_edge_string("B来源于A")[2], "backward")
        self.assertEqual(parse_edge_string("A <- B （label -> X）"), ("A", "B", "backward", "label -> X"))
        self.assertEqual(parse_edge_string("A→B (pH (7))")[-1], "pH (7)")
        self.assertEqual(parse_edge_string("A→B (aq)", {"B (aq)"})[1], "B (aq)")

    def test_structured(self):
        for extra, expected in [
            ({"direction":"two-way"}, "both"), ({"方向":"反向"}, "backward"),
            ({"directed":False}, "none"), ({"directed":"false"}, "none"),
            ({"arrow":"<-"}, "backward"), ({"arrow":"-|"}, "inhibit"),
            ({"directed":True, "direction":"bidirectional"}, "both"),
            ({"type":"inhibition", "direction":"reverse"}, "reverse_inhibit"),
            ({"label":"抑制"}, "inhibit"), ({"relation":"抑制"}, "inhibit"),
            ({"label":"<- text"}, "forward"), ({"bidirectional":True}, "both"),
            ({"inhibitory":True}, "inhibit"), ({"arrow":"↔"}, "both")]:
            with self.subTest(extra=extra):
                _, edges = normalize_relations([dict(source="A", target="B", **extra)])
                self.assertEqual(edges[0]["direction"], expected)

    def test_no_loss(self):
        raw = {"nodes": {"n2":"same", "n3":"same", "0":"zero", "X":"isolated"},
               "edges": [{"源":0, "目标":"n3", "关系":"促进", "meaning":"exact", "label":"|x|\n<y>"},
                         "n2 -> n3", "n2 -> n3", "n3 ↔ n2"]}
        n,e = normalize_relations(raw)
        self.assertEqual(baseline(n,e), {"n_nodes":4, "n_relations":4, "n_both":1})
        self.assertEqual(e[0]["from"], "0")
        self.assertEqual(e[0]["raw"]["meaning"], "exact")
        self.assertIn("&#124;x&#124;<br>&lt;y&gt;", relations_table(n,e))
        self.assertEqual(normalize_relations({"nodes":n, "relations":e})[0], n)
        self.assertEqual([a["direction"] for a in normalize_relations({"nodes":n, "relations":e})[1]],
                         [a["direction"] for a in e])

    def test_adjacency_and_pairs(self):
        n,e = normalize_relations({"edges":{"n2":["A", "B", {"to":"C","arrow":"<-"}]}})
        self.assertEqual([x["id"] for x in n], ["n2","A","B","C"])
        self.assertEqual(e[-1]["direction"], "backward")
        self.assertEqual(normalize_relations([[0,1]])[1][0]["from"],"0")
        self.assertEqual(normalize_relations({"nodes":["A"], "edges":[]})[1], [])

    def test_no_silent_guess_or_partial_graph(self):
        for raw in [
            {}, [], ["A -> B", "unparsed"], ["A -> B -> C"], ["ATP-ADP"], ["A:B"],
            [{"from":"A","label":"B→C"}], [{"to":"B","from":[]}],
            {"nodes":["A","A"],"edges":[]}, {"nodes":["A"],"edges":["A->X"]},
            {"nodes":{"X":"A","Y":"A"},"edges":["A->X"]}, {"edges":"A→B"},
            {"edges":["A->B"],"links":["X->Y"]}, {"nodes":[None],"relations":[]},
            {"nodes":[{"id":"B","label":"  "}],"relations":[]},
            [{"from":"A","source":"B","to":"C"}], ["→B"], ["A->"],
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_relations(raw)
        for fields in ({"direction":"unknown"}, {"direction":None}, {"direction":""},
                       {"arrow":"<-","direction":"forward"}, {"directed":False, "arrow":"→"}):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError,"edge 2"):
                normalize_relations(["A->B",{"from":"B","to":"C", **fields}])
