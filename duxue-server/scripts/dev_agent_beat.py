"""Run only Agent delivery ticks for the local worker pair."""
import argparse


def delivery_schedule(schedule, *, skip_solving=False):
    names = ["dispatch-adult-tasks", "dispatch-pending-courseware", "dispatch-pending-grading"]
    if not skip_solving:
        names.append("dispatch-pending-solves")
    return {name: schedule[name] for name in names}


def main():
    from app.workers.celery_tasks import celery_app

    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-solving", action="store_true")
    args = parser.parse_args()
    celery_app.conf.beat_schedule = delivery_schedule(
        celery_app.conf.beat_schedule, skip_solving=args.skip_solving
    )
    # In-memory schedule. Recovery positions live in the business database.
    celery_app.Beat(scheduler="celery.beat:Scheduler", loglevel="WARNING").run()


if __name__ == "__main__":
    main()
