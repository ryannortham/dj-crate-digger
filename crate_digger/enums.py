from enum import Enum


class OutputFormatEnum(str, Enum):  # noqa: UP042
    TABLE = "table"
    CSV = "csv"
    JSON = "json"
    PRETTY_JSON = "pretty-json"


class TrackSortEnum(str, Enum):  # noqa: UP042
    DATE_ADDED = "date-added"
    YEAR = "year"
    PLAYS = "plays"
    ARTIST = "artist"
    RATING = "rating"
