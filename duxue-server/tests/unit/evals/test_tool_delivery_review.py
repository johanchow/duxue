import base64
import json
from html.parser import HTMLParser

from evals.review import digest
from evals.review.page import render


class ItemData(HTMLParser):
    script_id = None

    def handle_starttag(self, tag, attrs):
        self.script_id = dict(attrs).get("id") if tag == "script" else None

    def handle_endtag(self, tag):
        if tag == "script":
            self.script_id = None

    def handle_data(self, data):
        if self.script_id == "cases":
            self.items = json.loads(data)
        elif self.script_id == "offline-files":
            self.files = json.loads(data)


def test_review_binds_evidence_to_input_and_escapes_model_output(tmp_path):
    row = {
        "id": "abc",
        "key": "marks-1",
        "input": {"messages": []},
        "expected": {"checks": []},
    }
    items = tmp_path / "items.json"
    items.write_text(json.dumps([row]))
    runs = tmp_path / "runs"
    runs.mkdir()
    raw = {
        "item_id": "abc",
        "input_digest": digest(row["input"]),
        "answer": {"content": "</script><script>alert(1)</script>"},
        "artifacts": [],
    }
    (runs / "marks-1.json").write_text(json.dumps(raw))
    render(tmp_path)
    parser = ItemData()
    parser.feed((tmp_path / "index.html").read_text())
    assert parser.items[0]["reply"] == raw["answer"]["content"]
    assert parser.items[0]["raw"] == "runs/marks-1.json"

    offline = tmp_path / "duxue-tool-review-offline.html"
    parser.feed(offline.read_text())
    assert json.loads(base64.b64decode(parser.files["runs/marks-1.json"][1])) == raw

    row["input"]["messages"].append({"role": "user", "content": "改过的输入"})
    items.write_text(json.dumps([row]))
    render(tmp_path)
    parser.feed((tmp_path / "index.html").read_text())
    assert not parser.items[0]["raw"] and not parser.items[0]["reply"]
    parser.feed(offline.read_text())
    assert not parser.files
