"""Bounded catalogue IO; callers consume results and persist on their own thread."""

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait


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
    iterator = iter(items)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="catalogue") as executor:
        # Keep earlier selections ahead of the backlog while keeping all workers busy.
        pending = {}
        for _ in range(workers):
            try:
                item = next(iterator)
            except StopIteration:
                break
            pending[executor.submit(lookup, item)] = item
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for result in done:
                finished = pending.pop(result)
                try:
                    next_item = next(iterator)
                except StopIteration:
                    pass
                else:
                    pending[executor.submit(lookup, next_item)] = next_item
                yield finished, result
