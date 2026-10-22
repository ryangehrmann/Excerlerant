"""
Update Database Task
====================

One pass that brings a lexical database up to date as transcription
progresses: new entries are exploded into words, new words are segmented,
and the whole database is checked and its entries rebuilt from words.

Only rows that need a step get it, so the task can be run again after each
round of transcription without touching earlier work (hand-revised segments
in particular):

1. Explode: a row with an entry but no word, alone in its group (index +
   categorical columns), is split into one row per word with sub_index 1..n
   (Explode Entries' cleaning applies).
2. Segment: a row with a word whose segment columns are all blank, or all
   'error' (a retry, in case the word has been fixed), is segmented. If an
   affricate is written with a tie anywhere in the database (t͡s), untied
   spellings of it (ts) in these words get the tie first (optional).
3. Check & rebuild: check_database_formatting validates everything and
   rebuilds entries from words, archiving changed entries.

Required columns: index, entry, gloss. 'sub_index' and 'word' are created if
missing (a database that has never been exploded).

A blank word in a group that already has words can't be filled in
automatically, so it stops the task with a list of the rows and how to fix
them.

Segmentation-error rows in a downloaded spreadsheet from before 2026-10-22
have 'errorerror...' in their word column (the word formula joined the
'error' segments). Those words are recovered from the entry where it splits
into exactly one word per row; otherwise the user is asked to retype them.
"""

import datetime

import pandas as pd
from dataclasses import dataclass, field

from tasks.check_database_formatting import (
    ValidationError,
    _is_blank,
    check_database_formatting,
    normalize_dataframe_columns,
    validate_entry_strings,
    validate_index_integers,
    validate_no_blanks,
    validate_no_colons,
)
from tasks.colon_check import SEGMENT_COLUMNS, format_row_id
from tasks.explode_entries import explode_entries
from tasks.segment_words import (
    StopHCheck,
    add_missing_ties,
    check_stop_h,
    find_tied_affricates,
    segment_words,
)


UPDATE_REQUIRED_COLUMNS = ["index", "entry", "gloss"]
# Created (blank) if the database doesn't have them yet
UPDATE_OPTIONAL_COLUMNS = ["sub_index", "word"]

SEGMENTATION_ERROR = "error"

_MAX_DETAILS = 20


@dataclass
class UpdateDatabaseResult:
    """Result of the update database task."""
    success: bool
    df: pd.DataFrame | None = None
    error: ValidationError | None = None
    # Set (with success False and no df) when words to segment contain
    # stop + h/ɦ and the user hasn't confirmed yet
    stop_h: StopHCheck | None = None
    auto_fixes_applied: list[str] = field(default_factory=list)
    explode_cleaning_report: dict = field(default_factory=dict)
    segment_cleaning_report: dict = field(default_factory=dict)
    summary: dict = field(default_factory=dict)


def _group_keys(df: pd.DataFrame, cat_cols: list[str]) -> list[pd.Series]:
    return [df[col].astype(str) for col in ["index"] + cat_cols]


def _format_value(value) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _limit(details: list[str]) -> list[str]:
    if len(details) <= _MAX_DETAILS:
        return details
    return details[:_MAX_DETAILS] + [f"... and {len(details) - _MAX_DETAILS} more"]


def _missing_words_error(
    df: pd.DataFrame,
    gap_mask: pd.Series,
    wordless_mask: pd.Series,
    cat_cols: list[str],
) -> ValidationError:
    """Blank words that can't be filled in automatically: gaps in items that
    already have words, and items with several rows but no words at all."""
    word_blank = _is_blank(df["word"])
    details = []

    for label in df.index[gap_mask | wordless_mask]:
        row_id = format_row_id(df, label)
        group = df
        for col in ["index"] + cat_cols:
            group = group[group[col].astype(str) == str(df.at[label, col])]

        if gap_mask[label]:
            words = group[~word_blank[group.index]]
            others = ", ".join(
                f"{_format_value(si)} '{w}'" for si, w in zip(words["sub_index"], words["word"])
            )
            line = f"Row {label + 2} (ID {row_id}): 'word' is blank. Other words in this item (sub_index word): {others}"
        else:
            line = (
                f"Row {label + 2} (ID {row_id}): 'word' is blank, and none of this "
                f"item's {len(group)} rows has a word yet"
            )

        entry = df.at[label, "entry"]
        if not _is_blank(pd.Series([entry])).iloc[0]:
            line += f". Entry: '{entry}'"
        details.append(line)

    return ValidationError(
        error_type="missing_words",
        message="Blank words found in items that have already been split into words",
        details=_limit(details),
        recommendation=(
            "Excelerant splits an entry into words only when the item has a single row "
            "and no words yet. The rows above belong to items that already have several "
            "rows, so Excelerant can't tell what the missing word should be. For each row:\n\n"
            "- **If a word is missing,** type it into the row's `word` cell. Excelerant will "
            "segment it the next time you run Update Database.\n"
            "- **If the row is no longer needed** (the item has fewer words than before), "
            "delete the row.\n"
            "- **To re-split the whole item from scratch,** delete all of its rows except one, "
            "type the full transcription into that row's `entry` cell, and clear its `word` "
            "cell and segment cells.\n\n"
            "Then clear the database and re-upload."
        ),
    )


def _recover_error_words(
    df: pd.DataFrame,
    cat_cols: list[str],
) -> tuple[pd.DataFrame, list[str], ValidationError | None]:
    """Restore words that a downloaded spreadsheet's word formula replaced
    with 'errorerror...' (all segment columns 'error'), taking each from its
    item's entry when the entry has exactly one word per row."""
    if not all(col in df.columns for col in SEGMENT_COLUMNS):
        return df, [], None

    all_error = (df[SEGMENT_COLUMNS].astype(str).apply(lambda s: s.str.strip()) == SEGMENTATION_ERROR).all(axis=1)
    word_text = df["word"].astype(str)
    lost = all_error & ~_is_blank(df["word"]) & (word_text.str.replace(SEGMENTATION_ERROR, "").str.strip() == "")
    if not lost.any():
        return df, [], None

    df = df.copy()
    keys = _group_keys(df, cat_cols)
    sub_index = pd.to_numeric(df["sub_index"], errors="coerce")
    position = sub_index.groupby(keys).rank(method="first") - 1
    group_size = sub_index.groupby(keys).transform("size")

    recovered, unrecoverable = [], []
    for label in df.index[lost]:
        entry_words = str(df.at[label, "entry"]).split()
        pos = position[label]
        word = None
        if pd.notna(pos) and len(entry_words) == group_size[label]:
            word = entry_words[int(pos)]
            if word.replace(SEGMENTATION_ERROR, "") == "":
                word = None

        if word is None:
            unrecoverable.append(label)
        else:
            df.at[label, "word"] = word
            recovered.append(f"{format_row_id(df, label)}: {word}")

    if unrecoverable:
        details = [
            f"Row {label + 2} (ID {format_row_id(df, label)}): word shows '{df.at[label, 'word']}'"
            for label in unrecoverable
        ]
        return df, recovered, ValidationError(
            error_type="lost_error_words",
            message="Words replaced by 'error' text in a downloaded spreadsheet",
            details=_limit(details),
            recommendation=(
                "These words couldn't be segmented, so all their segment columns say 'error'. "
                "In spreadsheets downloaded from older versions of Excelerant, the `word` "
                "column is a formula that joins the segments, so it shows 'errorerror...' "
                "instead of the word, and the word couldn't be recovered from the entry. "
                "Type each word into its `word` cell (replacing the formula). Excelerant will "
                "try to segment it again. Then clear the database and re-upload."
            ),
        )

    return df, recovered, None


def _explode_new_entries(
    df: pd.DataFrame,
    unexploded: pd.Series,
    cat_cols: list[str],
) -> tuple[pd.DataFrame, list[str], dict, ValidationError | None]:
    """Explode the unexploded rows. Other rows keep their labels, so row
    numbers in later error messages still match the spreadsheet; the new
    word rows get labels after the last row."""
    to_explode = df[unexploded].drop(columns=["word", "sub_index"])
    to_explode["_source_row"] = to_explode.index

    result = explode_entries(to_explode, categorical_columns=cat_cols)
    if not result.success:
        return df, [], {}, ValidationError(
            error_type="explode_failed",
            message="Some new entries couldn't be split into words",
            details=[result.error],
            recommendation=(
                "Fix the entries in your Excel file, then clear the database and re-upload."
            ),
        )

    exploded = result.df
    # Keep the entries as typed (cleaning removes punctuation, etc.); the
    # entry rebuild archives them if the rebuilt entry differs
    for col in ["entry", "entry_orig"]:
        if col in df.columns:
            exploded[col] = exploded["_source_row"].map(df[col])
    if "entry_orig" not in df.columns:
        exploded = exploded.drop(columns=["entry_orig"], errors="ignore")

    word_counts = exploded["_source_row"].value_counts()
    exploded_entries = [
        f"{format_row_id(df, label, include_sub_index=False)}: {df.at[label, 'entry']} "
        f"({word_counts[label]} {'word' if word_counts[label] == 1 else 'words'})"
        for label in df.index[unexploded]
    ]

    exploded = exploded.drop(columns=["_source_row"])
    exploded.index = range(df.index.max() + 1, df.index.max() + 1 + len(exploded))
    df = pd.concat([df[~unexploded], exploded])
    return df, exploded_entries, result.cleaning_report, None


def _words_to_segment(df: pd.DataFrame) -> pd.Series:
    """Rows with a word whose segment columns are all blank or all 'error'."""
    has_word = ~_is_blank(df["word"])
    if not all(col in df.columns for col in SEGMENT_COLUMNS):
        return has_word
    segments = df[SEGMENT_COLUMNS]
    all_blank = segments.apply(_is_blank).all(axis=1)
    all_error = (segments.astype(str).apply(lambda s: s.str.strip()) == SEGMENTATION_ERROR).all(axis=1)
    return has_word & (all_blank | all_error)


def _segment_new_words(
    df: pd.DataFrame,
    to_segment: pd.Series,
    cat_cols: list[str],
) -> tuple[pd.DataFrame, dict, dict, ValidationError | None]:
    """Segment the selected rows in place. A word that segmentation splits at
    an internal tone mark becomes extra rows, and its group's sub_indices are
    renumbered."""
    df = df.copy()
    for col in SEGMENT_COLUMNS:
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].astype(object)
    df["word"] = df["word"].astype(object)

    subset = df.loc[to_segment, ["index", "sub_index", "word"]].copy()
    subset["_label"] = subset.index
    result = segment_words(subset)
    if not result.success:
        return df, {}, {}, ValidationError(
            error_type="segment_failed",
            message="Some words couldn't be segmented",
            details=[result.error],
            recommendation=(
                "Fix the words in your Excel file, then clear the database and re-upload."
            ),
        )
    out = result.df

    first = ~out["_label"].duplicated()
    for col in ["word"] + SEGMENT_COLUMNS:
        df.loc[out.loc[first, "_label"], col] = out.loc[first, col].values

    extras = out[~first]
    if len(extras):
        new_rows = df.loc[extras["_label"]].copy()
        for col in ["word"] + SEGMENT_COLUMNS:
            new_rows[col] = extras[col].values
        new_rows["_occurrence"] = extras.groupby("_label").cumcount().values + 1
        new_rows.index = range(df.index.max() + 1, df.index.max() + 1 + len(new_rows))
        df["_occurrence"] = 0
        df = pd.concat([df, new_rows])

        # Renumber sub_index in the groups that gained rows
        keys = _group_keys(df, cat_cols)
        key = keys[0].str.cat(keys[1:], sep="_") if len(keys) > 1 else keys[0]
        affected = key.isin(set(key[new_rows.index]))
        order = df.loc[affected].assign(
            _key=key[affected],
            _si=pd.to_numeric(df.loc[affected, "sub_index"], errors="coerce"),
        ).sort_values(["_key", "_si", "_occurrence"])
        df.loc[order.index, "sub_index"] = order.groupby("_key").cumcount().values + 1
        df = df.drop(columns=["_occurrence"])

    return df, result.summary, result.cleaning_report, None


def update_database(
    df: pd.DataFrame,
    column_mapping: dict[str, str] | None = None,
    categorical_columns: list[str] | None = None,
    stop_h_confirmed: bool = False,
    add_ties: bool = True,
    today: datetime.date | None = None,
) -> UpdateDatabaseResult:
    """
    Explode new entries, segment new words, then check formatting and
    rebuild entries from words.

    Args:
        df: DataFrame to update
        column_mapping: Optional mapping of standard column names to actual names
        categorical_columns: Optional categorical columns (speaker, token, ...)
            that, with index, identify an item
        stop_h_confirmed: Segment words containing stop + h/ɦ without asking.
            If False and there are any, the result carries stop_h and nothing
            is changed.
        add_ties: Before segmenting, add the tie to untied spellings of
            affricates written with a tie elsewhere in the database
        today: Date used in the archive column name (default: today's date)

    Returns:
        UpdateDatabaseResult
    """
    df = df.copy().reset_index(drop=True)
    cat_cols = categorical_columns or []

    if column_mapping:
        df = normalize_dataframe_columns(df, column_mapping)
    for col in UPDATE_OPTIONAL_COLUMNS:
        if col not in df.columns:
            df[col] = None

    # Checks needed before rows can be grouped and exploded
    for check in (validate_no_colons, lambda d: validate_no_blanks(d[["index"]]), validate_index_integers):
        error = check(df)
        if error:
            return UpdateDatabaseResult(success=False, error=error)

    df, words_recovered, error = _recover_error_words(df, cat_cols)
    if error:
        return UpdateDatabaseResult(success=False, error=error)

    # Classify blank words by what the rest of their group looks like
    word_blank = _is_blank(df["word"])
    entry_blank = _is_blank(df["entry"])
    keys = _group_keys(df, cat_cols)
    group_has_word = (~word_blank).groupby(keys).transform("any")
    group_has_entry = (~entry_blank).groupby(keys).transform("any")
    group_size = word_blank.groupby(keys).transform("size")

    unexploded = ~entry_blank & word_blank & ~group_has_word & (group_size == 1)
    gaps = word_blank & group_has_word
    wordless = word_blank & ~group_has_word & group_has_entry & (group_size > 1)
    if gaps.any() or wordless.any():
        return UpdateDatabaseResult(
            success=False,
            error=_missing_words_error(df, gaps, wordless, cat_cols),
        )

    exploded_entries, explode_cleaning = [], {}
    if unexploded.any():
        error = validate_entry_strings(df[unexploded])
        if error:
            return UpdateDatabaseResult(success=False, error=error)
        df, exploded_entries, explode_cleaning, error = _explode_new_entries(df, unexploded, cat_cols)
        if error:
            return UpdateDatabaseResult(success=False, error=error)

    to_segment = _words_to_segment(df)
    ties_added = []
    if add_ties and to_segment.any():
        text_columns = [col for col in ["entry", "word"] + SEGMENT_COLUMNS if col in df.columns]
        tied = find_tied_affricates(df[text_columns].stack())
        before = df.loc[to_segment, "word"]
        df.loc[to_segment, "word"], _ = add_missing_ties(before, tied)
        changed = before[before != df.loc[to_segment, "word"]].index
        ties_added = [
            f"{format_row_id(df, label)}: {before[label]} -> {df.at[label, 'word']}"
            for label in changed
        ]

    segment_summary, segment_cleaning = {}, {}
    if to_segment.any():
        if not stop_h_confirmed:
            stop_h = check_stop_h(df[to_segment])
            if stop_h.row_ids:
                return UpdateDatabaseResult(success=False, stop_h=stop_h)
        df, segment_summary, segment_cleaning, error = _segment_new_words(df, to_segment, cat_cols)
        if error:
            return UpdateDatabaseResult(success=False, error=error)

    formatting = check_database_formatting(df, categorical_columns=cat_cols, today=today)
    if not formatting.success:
        return UpdateDatabaseResult(success=False, error=formatting.error)

    summary = {
        **formatting.summary,
        "exploded_entries": exploded_entries,
        "words_segmented": int(segment_summary.get("words_segmented", 0)),
        "segmentation_errors": segment_summary.get("error_words", {}),
        "segmentation_error_count": int(segment_summary.get("error_count", 0)),
        "words_recovered": words_recovered,
        "ties_added": ties_added,
    }

    return UpdateDatabaseResult(
        success=True,
        df=formatting.df,
        auto_fixes_applied=formatting.auto_fixes_applied,
        explode_cleaning_report=explode_cleaning,
        segment_cleaning_report=segment_cleaning,
        summary=summary,
    )
