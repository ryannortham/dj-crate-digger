"""Interactions shared by the shadcn/Radix browser acceptance tests."""


def choose(control, value):
    labels = {
        "": "Normal",
        "favourite": "Favourite",
        "more": "More",
        "less": "Less",
        "block": "Block",
        "dj": "People to search",
        "producer": "Original producers",
        "remixer": "Remixers / editors",
        "up": "Liked",
        "down": "Disliked",
        "dismiss": "Skipped",
    }
    control.click()
    control.page.get_by_role("option", name=labels.get(value, value), exact=True).click()
