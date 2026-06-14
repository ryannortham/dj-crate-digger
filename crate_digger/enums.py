from enum import Enum


class OutputFormatEnum(str, Enum):
    TABLE = "table"
    CSV = "csv"
    JSON = "json"
    PRETTY_JSON = "pretty-json"


class TrackSortEnum(str, Enum):
    DATE_ADDED = "date-added"
    YEAR = "year"
    PLAYS = "plays"
    ARTIST = "artist"
    RATING = "rating"
