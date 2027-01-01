from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy.orm import sessionmaker

from app.agent_specs.definitions import use_definitions
from app.agent_specs.worksheet_review import MixedPage
from app.application.agent_entry.ward_turn import WardReadResults, plan_ward_turn
from app.application.commands import ward_grading as jobs
from app.application.queries.ward_messages import thread_messages_payload
from app.application.services.workspace import education_workspace as ws
from app.application.services.tutoring import worksheet_delivery as sheets
from app.infrastructure.persistence.models import (
    CompanionCommand, CompanionMessage, ConversationThread, OutboxEvent, now,
)
from tests.support.factories import create_ward
from tests.support.mathstage import _catalog


def test_multi_page_routes_once(monkeypatch):
    def propose(unit, payload, images):
        assert "多图已作答" in payload["ward_policy_instruction"]
        return ws.MainAgentStep(action="run_skill", skill="edu.worksheet_review",
                                     teaching_policy="homework", sub_goal="核对")
    monkeypatch.setattr(ws, "proposal", propose)
    with use_definitions(_catalog()):
        reads = WardReadResults()
        step = plan_ward_turn(owner="w", content="核对", keys=["p", "q"], previous={},
                              preloaded_images=["a", "b"], reads=reads)
        assert step.answer == reads.reviewed_page
        assert reads.worksheet == {"status": "pending", "total": 2, "pages": []}


def test_only_approved_marks_no_private_answers(monkeypatch):
    page = MixedPage(total=2, written=[dict(number=n, expression="600-20", submitted="581") for n in (1, 2)],
                     positions=[dict(number=1, bbox=[0, 0, .5, .5]), dict(number=2, bbox=[1, 1, 0, 0])])
    monkeypatch.setattr(sheets, "_check_text_leak", lambda *a, **kw: {"leaks": False, "approved_rows": [2]})
    marks = []
    text = sheets.review_page(page, image="img", question="核对", previous={}, marks=marks,
                              engine=SimpleNamespace(check_arithmetic=lambda pairs, seconds: ["not_equal"] * 2),
                              judge=None)
    assert len(marks) == 1 and marks[0]["number"] == 2 and marks[0]["bbox"] is None
    assert marks[0]["status"] == "incorrect" and "580" not in str(marks) + text


def test_progress_survives_retries_and_clear(db_engine, monkeypatch):
    from app.workers.celery_tasks import grade_ward_page
    wakes = []
    monkeypatch.setattr(grade_ward_page, "apply_async", lambda **kw: wakes.append(kw))
    factory = sessionmaker(db_engine, join_transaction_mode="create_savepoint")
    with factory.begin() as db:
        owner = create_ward(db).id
        thread = ConversationThread(ward_id=owner, version=2)
        db.add(thread)
        db.flush()
        command = str(uuid4())
        db.add(CompanionCommand(id=command, ward_id=owner, thread_id=thread.id, payload_digest="x"))
        db.flush()
        for i, author in enumerate(("ward", "companion"), 1):
            db.add(CompanionMessage(thread_id=thread.id, ward_id=owner, command_id=command, author_type=author,
                                    thread_version=i, content="核对", attachment_refs=["a", "b", "c"] if i == 1 else [],
                                    interaction_ref=None if i == 1 else {"worksheet": {"status": "pending"}}))
        jobs.enqueue(db, thread, command, 3)
        assert not wakes
    assert len(wakes) == 1
    def review(owner, key, question):
        if key == "b":
            raise TimeoutError("private")
        return {"text": "第 1 题正确。", "marks": []}
    monkeypatch.setattr(jobs, "_review", review)
    assert jobs.grade_next(factory) == "progress"
    assert jobs.grade_next(factory) == "retry"
    assert len(wakes) == 2
    with factory.begin() as db:
        db.query(OutboxEvent).filter_by(event_type=jobs.EVENT).one().available_at = now()
    assert jobs.grade_next(factory) == "progress"
    with factory.begin() as db:
        thread = db.query(ConversationThread).filter_by(ward_id=owner).one()
        response = thread_messages_payload(db, ward_id=owner, thread=thread, before_thread_version=None, limit=10)
        pages = response["messages"][-1]["interaction_ref"]["worksheet"]["pages"]
        assert len(pages) == 2 and "正确" in pages[0]["text"] and "未能核验" in pages[1]["text"]
        assert "private" not in str(response)
        thread.clear_version = 2
    assert jobs.grade_next(factory) == "obsolete"
    assert len(wakes) == 3


def test_single_page_parallel_crops_preserve_original_gate(monkeypatch):
    import base64
    import io
    from threading import Barrier
    from PIL import Image
    from app.agent_runtime.read_batch import ReadCall
    from app.application.services.tutoring import worksheet_read

    data = io.BytesIO()
    Image.new("RGB", (100, 100), "white").save(data, format="PNG")
    image = "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()
    written = dict(number=1, expression="1+1", submitted="2")
    page = dict(total=3, written=[written], unreadable=[2, 3],
                positions=[dict(number=2, bbox=[0, .3, 1, .6]), dict(number=3, bbox=[0, .6, 1, 1])])
    batch = ws.ReadBatch((ReadCall("r", "check_written_page", page),))
    monkeypatch.setattr(ws, "proposal", lambda *a, **kw: batch)
    barrier = Barrier(2)
    def crop(url, instruction):
        assert url != image
        barrier.wait(timeout=2)
        if "第 3 题" in instruction:
            raise TimeoutError
        return MixedPage(total=3, written=[{**written, "number": 2}])
    monkeypatch.setattr(worksheet_read, "submit_page", crop)
    def gate(result, **kw):
        assert kw["image"] == image
        assert [q.number for q in result.written] == [1, 2]
        assert result.unreadable == [3]
        return "已复核"
    monkeypatch.setattr(sheets, "review_page", gate)
    with use_definitions(_catalog()):
        step = plan_ward_turn(owner="w", content="核对", keys=["p"], previous={},
                              preloaded_images=[image], reads=WardReadResults())
    assert step.answer == "已复核"


def test_no_reread_when_reserve_is_near(monkeypatch):
    from app.application.services.tutoring import worksheet_read
    page = MixedPage(total=2, written=[dict(number=1, expression="1+1", submitted="2")],
                     unreadable=[2], positions=[dict(number=2, bbox=[0, .5, 1, 1])])
    monkeypatch.setattr(worksheet_read, "reread", lambda *a, **kw: 1/0)
    assert worksheet_read.refine_page("img", page, seconds=1) is page


def test_rollback_skips_wake_and_broker_failure_keeps_commit(db_engine, monkeypatch):
    from app.workers.celery_tasks import grade_ward_page
    wakes = []
    def offline(**kwargs):
        wakes.append(kwargs)
        raise OSError("offline")
    monkeypatch.setattr(grade_ward_page, "apply_async", offline)
    factory = sessionmaker(db_engine, join_transaction_mode="create_savepoint")
    with factory() as db:
        db.begin()
        jobs.wake_after_commit(db, ward=True)
        db.rollback()
        db.commit()
        assert not wakes
        jobs.wake_after_commit(db, ward=True)
        db.commit()
        assert len(wakes) == 1


def test_partition_boxes_and_coordinate_mapping():
    import base64
    import io
    from PIL import Image
    from app.application.services.workspace.worksheet_regions import (
        in_primary_zone,
        map_crop_box,
        partition_boxes,
    )

    def _png(w, h):
        buf = io.BytesIO()
        Image.new("RGB", (w, h), "white").save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    wide_tiles = partition_boxes(_png(200, 100))
    assert len(wide_tiles) == 2
    assert wide_tiles[0][0] == [0.0, 0.0, 0.525, 1.0]
    assert wide_tiles[1][0] == [0.475, 0.0, 1.0, 1.0]

    tall_tiles = partition_boxes(_png(100, 140))
    assert len(tall_tiles) == 4

    mapped = map_crop_box([0.475, 0.0, 1.0, 1.0], [0.2, 0.1, 0.8, 0.3])
    assert mapped == [0.58, 0.1, 0.895, 0.3]
    assert in_primary_zone(mapped, (0.5, 0.0, 1.0, 1.0)) is True
    assert in_primary_zone(mapped, (0.0, 0.0, 0.5, 1.0)) is False


def test_read_page_partitioned_partial_delivery_and_dedupe(monkeypatch):
    import base64
    import io
    from PIL import Image
    from app.application.services.tutoring import worksheet_read

    img = Image.new("RGB", (200, 100), "white")
    img.paste((255, 0, 0), (0, 0, 100, 100))   # left half red
    img.paste((0, 0, 255), (100, 0, 200, 100))  # right half blue
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    image = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def fake_submit(crop, instruction):
        raw = base64.b64decode(crop.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as tile:
            r, _, b = tile.getpixel((0, 0))
        if r > b:  # left tile
            return MixedPage(
                total=2,
                written=[
                    dict(number=1, expression="2+3", submitted="5"),
                    dict(number=2, expression="4+5", submitted="9"),
                ],
                positions=[
                    dict(number=1, bbox=[0.1, 0.1, 0.4, 0.3]),
                    dict(number=2, bbox=[0.96, 0.1, 0.99, 0.3]),  # maps to x>0.5 -> dropped on left tile
                ],
            )
        return MixedPage(
            total=1,
            written=[dict(number=2, expression="4+5", submitted="9")],
            positions=[dict(number=2, bbox=[0.2, 0.1, 0.6, 0.3])],
        )

    monkeypatch.setattr(worksheet_read, "submit_page", fake_submit)
    merged = worksheet_read.read_page_partitioned(image, seconds=10)
    assert merged is not None
    assert [q.number for q in merged.written] == [1, 2]
    assert len(merged.positions) == 2
    assert merged.positions[0].bbox[2] < 0.5
    assert merged.positions[1].bbox[0] > 0.5


def test_worker_review_falls_back_to_partitioned_on_timeout(monkeypatch):
    monkeypatch.setattr(jobs, "current_turn_images", lambda owner, keys: ["img"])
    monkeypatch.setattr(jobs, "submit_page", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("too dense")))
    recovered = MixedPage(total=1, written=[dict(number=1, expression="1+1", submitted="2")])
    monkeypatch.setattr(jobs, "read_page_partitioned", lambda image, seconds=50: recovered)
    monkeypatch.setattr(jobs, "review_page", lambda page, **kw: (kw["receipt"].extend([1, 1, 0]), "第 1 题正确。")[1])
    out = jobs._review("w", "k", "核对")
    assert "第 1 题正确" in out["text"]


def test_single_page_sync_timeout_promotes_to_async(monkeypatch):
    from app.agent_runtime.read_batch import ReadCall
    from app.application.gates.delivery import UNVERIFIED

    assert "请稍后再试" not in UNVERIFIED
    page = dict(total=1, written=[dict(number=1, expression="1+1", submitted="2")])
    batch = ws.ReadBatch((ReadCall("r", "check_written_page", page),))
    monkeypatch.setattr(ws, "proposal", lambda *a, **kw: batch)
    monkeypatch.setattr(sheets, "review_page", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError()))
    with use_definitions(_catalog()):
        reads = WardReadResults()
        step = plan_ward_turn(
            owner="w", content="核对", keys=["p"], previous={},
            preloaded_images=["img"], reads=reads,
        )
    assert reads.worksheet == {"status": "pending", "total": 1, "pages": []}
    assert "后台" in step.answer
