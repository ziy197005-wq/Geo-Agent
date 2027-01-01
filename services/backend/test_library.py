import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject

from documents import extract, split
from library import Library


class Documents(unittest.TestCase):
    def test_formats(self):
        doc = io.BytesIO()
        with zipfile.ZipFile(doc, "w") as z:
            z.writestr("word/document.xml",
                       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                       '<w:p><w:r><w:t>滑坡</w:t></w:r></w:p></w:document>')
        self.assertEqual(extract("a.docx", doc.getvalue()), ["滑坡"])
        self.assertEqual(extract("a.md", b"# title"), ["# title"])
        self.assertEqual(extract("a.txt", "中文".encode("gb18030")), ["中文"])
        pdf = PdfWriter()
        page = pdf.add_blank_page(width=200, height=200)
        face = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): face})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 50 Td (Slope) Tj ET")
        page[NameObject("/Contents")] = stream
        output = io.BytesIO()
        pdf.write(output)
        self.assertIn("Slope", extract("a.pdf", output.getvalue())[0])

    def test_boundaries(self):
        chunks = split(["a"*256], dict(size=64,overlap=16,parent=128))
        self.assertEqual([c["start"] for c in chunks], [0,48,96,128,176,224])
        self.assertTrue(all(c["stop"] <= c["parentEnd"] for c in chunks))
        with self.assertRaises(ValueError):
            split(["a"],dict(size=64,overlap=64,parent=0))
        with self.assertRaises(ValueError):
            extract("empty.txt", b"  ")


def workspace(path):
    path.mkdir()
    (path/".georag-root").touch()
    for name in ["originals","tmp","backups","exports","logs","manifests"]:
        (path/name).mkdir()
    return path


class Storage(unittest.TestCase):
    def test_lifecycle(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = workspace(base/"one")
            service = Library()
            def call(action, selected=None, **args):
                data = service.command(root, action, args, selected)
                return json.loads(json.dumps(data, default=str))
            try:
                a = call("create", name="崩塌", note="")["current"]
                b = call("create", name="滑坡", note="")["current"]
                call("edit", kb=a, name="崩塌调查", note="资料")
                file = base/"样例.md"
                opts = dict(size=128,overlap=32,parent=512)
                file.write_text("演示资料"*150,encoding="utf8")
                prev = call("preview",file,kb=a,options=opts)
                updated = dict(size=64,overlap=16,parent=0)
                changed = call("resplit",kb=a,key=prev["key"],options=updated)
                self.assertGreater(changed["count"],prev["count"])
                with self.assertRaises(ValueError):
                    call("commit",kb=a,key=prev["key"],options=opts)
                call("resplit",kb=a,key=prev["key"],options=opts)
                doc = call("commit",kb=a,key=prev["key"],options=opts)["files"][0]["doc"]
                with self.assertRaises(ValueError):
                    call("preview",file,kb=a,options=opts)
                call("link",kb=a,doc=doc,target=b)
                file.write_text("第二版",encoding="utf8")
                prev = call("preview",file,kb=a,doc=doc,options=opts)
                result = call("commit",kb=a,key=prev["key"],options=opts)
                self.assertEqual({r["kb"]:r["rev"] for r in result["files"]},{a:2,b:1})
                hist = call("history",doc=doc)["history"]
                call("version",kb=a,doc=doc,id=hist[-1]["id"])
                call("trashFile",kb=b,doc=doc,deleted=True)
                call("trashFile",kb=b,doc=doc,deleted=False)
                call("trashLibrary",kb=a,deleted=True)
                service.close()
                data = call("list")
                self.assertEqual(len(data["files"]),2)
                self.assertEqual(len(list((root/"originals").iterdir())),2)
                archive = root/"backups"/call("backup")["filename"]
                with self.assertRaises(ValueError):
                    call("restore",archive)
                service.close()
                root = workspace(base/"two")
                broken = base/"broken.grb"
                with zipfile.ZipFile(archive) as original, zipfile.ZipFile(broken,"x") as copy:
                    for entry in original.namelist():
                        raw = original.read(entry)
                        copy.writestr(entry, b"invalid" if entry.startswith("originals/") else raw)
                with self.assertRaises(ValueError):
                    call("restore",broken)
                self.assertEqual(call("list")["libraries"],[])
                restored = call("restore",archive)
                self.assertEqual(len(restored["files"]),2)
                self.assertEqual(len(call("history",doc=doc)["history"]),2)
                call("trashLibrary",kb=a,deleted=False)
            finally:
                service.close()
