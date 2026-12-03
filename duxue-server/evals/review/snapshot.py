"""Fetch the proposed first-batch items by stable ID, including archived items."""

import argparse
import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from evals.platform.client import connect

BATCH = "tool-delivery-review-v1"


def snapshot(directory):
    client, resources = connect()
    rows = []
    for group in ("marks", "draw", "search", "crop", "inspect", "slides"):
        for variant in (1, 2):
            key = f"{group}-{variant}"
            ident = str(uuid5(NAMESPACE_URL, f"duxue:{BATCH}:{key}"))
            item = client.api.dataset_items.get(ident)
            if (
                item.metadata["review_batch"] != BATCH
                or item.metadata["case_id"] != key
            ):
                raise ValueError(f"Dataset identity mismatch for {key}")
            url = f"{resources['baseUrl']}/project/{resources['projectId']}/datasets/{item.dataset_id}/items/{ident}"
            rows.append(
                {
                    "id": ident,
                    "key": key,
                    "title": item.metadata["title"],
                    "dataset": item.dataset_name,
                    "label_status": item.metadata.get("label_status"),
                    "input": item.input,
                    "expected": item.expected_output,
                    "url": url,
                }
            )
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "items.json").write_text(json.dumps(rows, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    snapshot(parser.parse_args().directory)
