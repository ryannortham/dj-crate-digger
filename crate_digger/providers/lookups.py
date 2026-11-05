"""Bounded catalogue IO; callers consume results and persist on their own thread."""

from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from itertools import batched


def lookups(provider, items, lookup):
    workers = provider.lookup_workers
    if workers == 1:
        for item in items:
            result = Future()
            try:
                result.set_result(lookup(item))
            except Exception as error:
                result.set_exception(error)
            yield item, result
        return
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="catalogue") as executor:
        # Keep earlier selections ahead of the backlog, and publish arrivals without
        # waiting for a slower lookup in the same batch.
        for batch in batched(items, workers):
            pending = {executor.submit(lookup, item): item for item in batch}
            for result in as_completed(pending):
                yield pending[result], result
