import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from selftest import RELATIONS, SCRIPTS
import g02_tools
from contracts import contract, load_json, sha256


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root/"output"
        self.out.mkdir()
        self.case = self.root/"case.json"
        self.result = self.out/"result.json"
        self.figure = self.out/"图.png"
        self.notes = self.out/"notes.md"
        self.rel = self.root/"relations.json"
        self.task = self.root/"nested"/"case.md"
        self.task.parent.mkdir()
        self.task.write_text("横版改为竖排 Portrait",encoding="utf8")
        self.rel.write_text(json.dumps(RELATIONS),encoding="utf8")
        self.notes.write_text("修订一条箭头",encoding="utf8")
        im = Image.new("RGB",(40,64),"white")
        im.putpixel((10,15),(5,5,5))
        im.save(self.figure)
        self.desc = {"case_id":"demo","task_file":"/input/nested/case.md",
                     "input_files":[{"path":"/input/relations.json","sha256":sha256(self.rel),
                                     "bytes":self.rel.stat().st_size},{"path":"output/图.png"}],
                     "output_contract":{"figure":{"type":"path","value":"图.png","required":True},
                                        "changes":{"type":"path","value":"notes.md","required":True},
                                        "optional":{"type":"path","value":"extra.md","required":False}}}
        self.meta = {"case_id":"demo","figure":"图.png","changes":"notes.md"}
        self.save()

    def save(self):
        self.case.write_text(json.dumps(self.desc),encoding="utf8")
        self.result.write_text(json.dumps(self.meta),encoding="utf8")

    def cli(self,code,*args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys,"argv",["g02",*map(str,args)]), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = g02_tools.main() or 0
        self.assertEqual(status,code,(stdout.getvalue(),stderr.getvalue()))
        return json.loads(stdout.getvalue()) if stdout.getvalue() else stderr.getvalue()

    def check(self,ok,*extra):
        report = self.cli(int(not ok),"check",self.out,self.case,*extra)
        self.assertEqual(report["ok"],ok)
        return report

    def test_cli_end_to_end(self):
        work = self.root/"work"
        p = subprocess.run([sys.executable,"-B","-X","utf8",SCRIPTS/"g02_tools.py",
                            "relations",self.rel,"--out",work,"--layout","vertical"],
                           capture_output=True,text=True,encoding="utf8")
        self.assertEqual(p.returncode,0,p.stderr)
        data = json.loads(p.stdout)
        self.assertEqual([e["direction"] for e in data["relations"]],["forward","forward","both","inhibit","none"])
        self.assertIn("中间体", (work/"relations_table.md").read_text(encoding="utf8"))
        self.figure.write_bytes(Path(data["diagram"]["png"]).read_bytes())
        self.result.unlink()
        self.cli(0,"result",self.case,self.out,"--write")
        self.assertEqual(load_json(self.result),self.meta)
        self.check(True,self.rel,"--layout","vertical")
        self.cli(2,"result",self.case,self.out,"--write")
        self.assertEqual(load_json(self.result),self.meta)
        self.check(False,"--layout","horizontal")
        for flag in (["--layout","auto"],["--layout","horizontal","--no-diagram"]):
            self.assertNotIn("diagram",self.cli(0,"relations",self.rel,"--out",self.root,*flag))

    def test_inspect_and_integrity(self):
        args = ("inspect",self.case,"--input-root",self.root,"--out",self.root)
        r = self.cli(0,*args)
        self.assertEqual(r["baseline"],{"n_nodes":4,"n_relations":5,"n_both":1})
        self.assertEqual(r["input_files"]["图.png"]["width"],40)
        self.assertEqual(r["layout_hints"],["横版","竖排","portrait"])
        self.assertTrue((self.root/"case_brief.md").exists())
        self.desc["input_files"][0].update(bytes=0,sha256="0"*64)
        self.desc["input_files"].append({"path":"/input/other/图.png"})
        self.save()
        r = self.cli(1,*args)
        self.assertEqual(len(r["problems"]),3)
        self.assertFalse(r["input_files"]["/input/other/图.png"]["found"])

    def test_wrong_fields_and_malformed_result(self):
        for val in [None, True, [], {}, {"case_id":"demo","nested":self.meta},
                    {**self.meta,"case_id":"wrong"}, {**self.meta,"figure":None},
                    {**self.meta,"changes":"bad.md"}, {**self.meta,"optional":"extra.md"},
                    {**self.meta,"case_id":None}, {**self.meta,"figure":["图.png"]}]:
            self.result.write_text(json.dumps(val),encoding="utf8")
            self.check(False)
        for raw in ('{','{"a":1,"a":2}', '{"x":NaN}', '{"x":1e900}'):
            self.result.write_text(raw,encoding="utf8")
            self.check(False)
            with self.assertRaises(ValueError):
                load_json(self.result)
        self.result.unlink()
        self.check(False)

    def test_artifact_failures(self):
        data = self.figure.read_bytes()
        for bad in (b"",b"not a png",data[:8],data[:28],data[:-20],data[:45]+b"XXXX"+data[49:]):
            self.figure.write_bytes(bad)
            self.assertIn("图.png",str(self.check(False)["problems"]))
        for color in ("white",(5,80,5,0)):
            Image.new("RGBA",(32,32),color).save(self.figure)
            self.check(False)
        Image.new("RGB",(16,16)).save(self.figure,format="JPEG")
        self.check(False)
        self.figure.write_bytes(data)
        for text in (b"",b" \t\n",b"\xff"):
            self.notes.write_bytes(text)
            self.check(False)
        self.notes.unlink()
        self.check(False)
        self.figure.unlink()
        self.check(False)

    def test_typed_output_and_exact_values(self):
        self.desc["output_contract"]["summary"] = {"type":"string"}
        self.desc["output_contract"]["count"] = {"type":"integer","value":0}
        self.save()
        r = self.cli(0,"result",self.case,self.out)
        self.assertEqual(r["manual_fields"],["summary"])
        self.assertNotIn("status",r["suggested_result"])
        self.cli(2,"result",self.case,self.out,"--write")
        self.check(False)
        self.meta.update(summary="verified manually",count=0)
        self.save()
        self.check(True)
        self.meta.update(count=False)
        self.save()
        self.check(False)
        self.desc["output_contract"]["figure"]["width"]=100
        self.meta.update(count=0)
        self.save()
        self.check(False)

    def test_contract_rejections(self):
        for bad in (None, {}, [],["a.png","a.md"],{"case_id":"x"}, {"x":{"type":"unknown"}},
                    {"x":{"path":"a","value":"b"}},{"x":{"type":"path"}},{"x":{"required":"true"}},
                    {"x":"a","y":"a"},{"x":"result.json"},{"x":"../x"},{"x":"C:/temp"},
                    {"x":"/app/output/x"},{"x":"y\\z"},{"x":"a//b"},{"x":"."}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                contract({"case_id":0,"output_contract":bad})
        specs=contract({"case_id":0,"output_contract":["a.png",{"key":"notes","filename":"dir/notes.md"}]})
        self.assertEqual(specs["notes"]["value"],"dir/notes.md")
        with self.assertRaises(ValueError):
            contract({"output_contract":{"x":"a"}})

    def test_multiset_observation(self):
        raw = ["A→B (x)","A→B (x)","B↔C"]
        self.rel.write_text(json.dumps(raw),encoding="utf8")
        observed = self.root/"observed.json"
        for edge in ("B→A (x)","A→B (y)","A⊣B","C→B","A→B (x)"):
            observed.write_text(json.dumps([*raw[1:],edge]),encoding="utf8")
            self.check(edge==raw[0],self.rel,"--observed",observed)
        self.check(False,"--observed",observed)
        self.meta["baseline"] = {"n_nodes":3,"n_relations":3,"n_both":True}
        self.save()
        self.check(False,self.rel)
