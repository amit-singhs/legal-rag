import unittest
from legal_ingest.__main__ import structure


class StructureTests(unittest.TestCase):
    def test_contents_amendment_heading_and_children(self):
        texts = [
            "ARRANGEMENT OF SECTIONS", "1. Short title.", "2. Definitions.",
            "An Act to provide an example.", "It is hereby enacted as follows:—",
            "CHAPTER I", "1. Short title.—(1) Example.", "(2) More text.",
            "Provided that an exception applies.", "2[2. Definitions.—Words have meanings."
        ]
        lines = [dict(id=str(i), page=1 if i<3 else 2, text=t, role="body", bold=False)
                 for i,t in enumerate(texts)]
        nodes, flags = structure([{"page":1,"lines":lines[:3],"warnings":[]},{"page":2,"lines":lines[3:],"warnings":[]}],
                                 "test","Example","act",{})
        parents = [n for n in nodes if n["kind"]=="section"]
        self.assertEqual([n["label"] for n in parents],["1","2"])
        self.assertIn("Provided that",parents[0]["text"])
        self.assertTrue(any(n["kind"]=="subsection" and n["label"]=="(1)" for n in nodes))
        self.assertEqual(set(l["id"] for l in lines),{i for n in nodes for i in n["line_ids"]})
        self.assertFalse(flags)

    def test_superscript_prefix_and_reference_are_not_sections(self):
        texts = [
            "ARRANGEMENT OF SECTIONS", "1. Short title.", "2. Duty of the public officer.",
            "It is hereby enacted as follows:—", "1. Short title.—Text.",
            "section 1.—This line is a continuation.", "12. Duty of the public officer.—Text."
        ]
        lines = [dict(id=str(i),page=1 if i<3 else 2,text=t,role="body",bold=i in (4,5,6))
                 for i,t in enumerate(texts)]
        nodes,flags = structure([{"page":1,"lines":lines[:3],"warnings":[]},
                                 {"page":2,"lines":lines[3:],"warnings":[]}],"test","Example","act",{})
        self.assertEqual([n["label"] for n in nodes if n["kind"]=="section"],["1","2"])
        self.assertFalse(flags)


if __name__ == "__main__":
    unittest.main()
