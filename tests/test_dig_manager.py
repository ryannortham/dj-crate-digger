import asyncio

from crate_digger.api import DigManager


def test_dig_manager_replays_events_and_broadcasts_to_all_subscribers() -> None:
    manager = DigManager()
    manager.start()
    manager.publish({"type": "section_start", "title": "Import"})

    history_one, subscriber_one = manager.subscribe()
    history_two, subscriber_two = manager.subscribe()

    assert history_one == [{"type": "section_start", "title": "Import"}]
    assert history_two == history_one
    assert subscriber_one is not None
    assert subscriber_two is not None

    complete = {"type": "complete", "summary": {"extracted": 3}}
    manager.publish(complete)

    assert asyncio.run(subscriber_one.get()) == complete
    assert asyncio.run(subscriber_two.get()) == complete

    manager.unsubscribe(subscriber_one)
    manager.unsubscribe(subscriber_two)


def test_dig_manager_returns_history_after_a_completed_run() -> None:
    manager = DigManager()
    manager.start()
    manager.publish({"type": "success", "message": "Imported library"})
    manager.publish({"type": "complete", "summary": {}})
    manager.finish()

    history, subscriber = manager.subscribe()

    assert [event["type"] for event in history] == ["success", "complete"]
    assert subscriber is None
