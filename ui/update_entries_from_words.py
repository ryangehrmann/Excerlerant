"""
ui/update_entries_from_words.py
Screen for updating the database: explode new entries, segment new words,
check formatting and rebuild entries from words.
"""

import pandas as pd
import streamlit as st

from tasks import (
    FORMATTING_REQUIRED_COLUMNS,
    UPDATE_OPTIONAL_COLUMNS,
    UPDATE_REQUIRED_COLUMNS,
    detect_columns,
    update_database,
)
from ui.shared import export_session_database, render_colon_locations, render_stop_h_warning
from ui.navigation import Screen, navigate_to, go_back_to_menu


_STATE_KEYS = ["_update_database_params", "_update_database_result"]


def _clear_state():
    for key in _STATE_KEYS:
        st.session_state.pop(key, None)


def _categorical_columns_selector(columns, excluded, key):
    st.markdown("**Additional Categorical Columns (Optional)**")
    st.caption(
        "If your data has multiple speakers or multiple tokens of the same word list item, "
        "select those columns here. Together with index, they identify an item."
    )
    excluded_lower = {col.lower() for col in excluded}
    options = [col for col in columns if col.lower() not in excluded_lower]
    return st.multiselect(
        "Select categorical columns",
        options=options,
        default=[],
        help="Columns like 'speaker', 'token', etc.",
        key=key,
    )


def _render_cleaning_report(report: dict, title: str):
    punct = report.get("punctuation_removed", {})
    ws = report.get("whitespace_changes", 0)
    tone_breaks = report.get("tone_breaks_inserted", 0)
    converted = report.get("precomposed_converted", {})
    if not (punct or ws or tone_breaks or converted):
        return
    with st.expander(title, expanded=False):
        if punct:
            st.markdown("**Punctuation removed:**")
            for char, count in punct.items():
                st.text(f"  '{char}': {count}")
        if tone_breaks:
            st.markdown(f"**Spaces inserted after mid-word tone marks:** {tone_breaks} cells")
        if ws:
            st.markdown(f"**Whitespace normalized:** {ws} cells")
        if converted:
            st.markdown(
                "**Characters converted to Excelerant's form** (they look the "
                "same, but were stored as a different Unicode sequence):"
            )
            for char, count in converted.items():
                st.text(f"  '{char}': {count}")


def _render_success(result):
    summary = result.summary
    seg_errors = summary.get("segmentation_error_count", 0)

    if seg_errors:
        st.warning(
            f"Database updated, but {seg_errors} word(s) couldn't be segmented. "
            "Their segment columns say 'error' (details below)."
        )
    else:
        st.success("Database updated!")

    exploded = summary.get("exploded_entries", [])
    cat_cols = summary.get("categorical_columns", [])
    summary_text = f"""
    **Summary:**
    - New entries split into words: {len(exploded)}
    - Words segmented: {summary.get('words_segmented', 0)}
    - Segmentation errors: {seg_errors}
    - Total rows: {summary.get('total_rows', 'N/A')}
    - Unique indices: {summary.get('unique_indices', 'N/A')}
    - Untranscribed rows kept as-is: {summary.get('untranscribed_rows', 0)}
    - Sub_index auto-fixes: {summary.get('auto_fixes_count', 0)}
    """
    if cat_cols:
        summary_text += f"\n    - Categorical columns: {', '.join(cat_cols)}"
    st.markdown(summary_text)

    archive_column = summary.get("archive_column")
    if archive_column:
        st.info(
            f"{summary.get('entries_changed', 0):,} rows got a new entry. "
            f"The previous entries were saved in `{archive_column}`."
        )
    else:
        st.info("No entries changed, so nothing was archived.")

    if exploded:
        with st.expander(f"New entries split into words ({len(exploded)})", expanded=False):
            for line in exploded[:50]:
                st.text(f"  {line}")
            if len(exploded) > 50:
                st.text(f"  ... and {len(exploded) - 50} more")

    if seg_errors:
        error_words = summary.get("segmentation_errors", {})
        with st.expander(f"Segmentation errors ({seg_errors} words)", expanded=False):
            st.markdown(
                "These words have `'error'` in their segment columns. Fix the word in "
                "its `word` cell and run Update Database again to retry:"
            )
            for word_text, reason in list(error_words.items())[:30]:
                st.text(f"  '{word_text}': {reason}")
            if len(error_words) > 30:
                st.text(f"  ... and {len(error_words) - 30} more")

    ties_added = summary.get("ties_added", [])
    if ties_added:
        with st.expander(f"Tie characters added ({len(ties_added)} words)", expanded=False):
            st.markdown(
                "These affricates are written with a tie elsewhere in the database, so "
                "the tie was added before segmenting:"
            )
            for line in ties_added[:50]:
                st.text(f"  {line}")
            if len(ties_added) > 50:
                st.text(f"  ... and {len(ties_added) - 50} more")

    recovered = summary.get("words_recovered", [])
    if recovered:
        with st.expander(f"Words recovered from entries ({len(recovered)})", expanded=False):
            st.markdown(
                "These words showed 'errorerror...' (the word formula joins the 'error' "
                "segments), so each was taken from its entry and segmented again:"
            )
            for line in recovered[:30]:
                st.text(f"  {line}")
            if len(recovered) > 30:
                st.text(f"  ... and {len(recovered) - 30} more")

    _render_cleaning_report(result.explode_cleaning_report, "Cleaning report: new entries")
    _render_cleaning_report(result.segment_cleaning_report, "Cleaning report: segmented words")

    converted = summary.get("characters_converted", {})
    if converted:
        with st.expander("Characters converted to Excelerant's form", expanded=False):
            st.markdown(
                "These look the same as (or stand for) Excelerant's symbols, "
                "but were stored differently:"
            )
            for char, count in converted.items():
                st.text(f"  '{char}': {count}")

    if result.auto_fixes_applied:
        with st.expander("Sub_index auto-fixes", expanded=False):
            st.markdown("The following sub_index sequences were renumbered to start at 1:")
            for fix in result.auto_fixes_applied[:20]:
                st.text(f"  {fix}")
            if len(result.auto_fixes_applied) > 20:
                st.text(f"  ... and {len(result.auto_fixes_applied) - 20} more")

    st.markdown("---")

    btn_col1, btn_col2 = st.columns(2)
    with btn_col1:
        st.download_button(
            label="Download Updated Database",
            data=export_session_database(result.df),
            file_name="database_updated.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            width="stretch",
        )
    with btn_col2:
        if st.button("Return to Main Menu", width="stretch", key="return_after_update"):
            _clear_state()
            go_back_to_menu()

    st.markdown("---")

    st.markdown("**Updated Database Preview:**")
    col_priority = ["index", "sub_index", "word", "P", "R", "C", "M", "V", "F", "T",
                    archive_column, "entry", "gloss"]
    preview_cols = [col for col in col_priority if col and col in result.df.columns]
    st.dataframe(result.df[preview_cols or list(result.df.columns)].head(20), width="stretch")


def _render_error(error):
    st.error(f"**Error:** {error.message}")

    st.markdown("---")

    if error.colon_locations:
        render_colon_locations(error.colon_locations)
    else:
        st.markdown("**Details:**")
        for detail in error.details:
            st.text(f"  {detail}")

        st.markdown("---")

        st.markdown("**How to fix it:**")
        st.info(error.recommendation)

    st.markdown("---")

    if st.button("Clear Database & Start Over", type="primary", width="stretch"):
        _clear_state()
        st.session_state.database = None
        st.session_state.database_validated = False
        st.session_state.database_filename = None
        st.session_state.database_sheet_name = None
        st.session_state.database_source = None
        st.session_state.selected_task = None
        navigate_to(Screen.UPLOAD_DATABASE)


def _render_instructions():
    st.info("Click **Update Database** to bring your database up to date with your latest transcriptions.")

    st.markdown("---")

    st.markdown("**About This Task**")
    st.markdown(
        """
        Run this whenever you've added or revised transcriptions. Each run does
        only what's needed, so earlier work, including segments you've revised by
        hand, is left alone.

        1. **Split new entries into words.** A row with an `entry` but no `word`
           gets one row per word, numbered by `sub_index`. Punctuation is removed
           and a space is added after a tone mark in the middle of a word.
        2. **Segment new words.** Words with blank segment columns are broken into
           `P` `R` `C` `M` `V` `F` `T`. Words marked `'error'` are tried again,
           in case you've fixed them. If an affricate is written with a tie
           anywhere in the database (`t͡s`), untied spellings of it (`ts`) in
           these words get the tie first (you can turn this off).
        3. **Check formatting.** Index and sub_index must be whole numbers, each
           index + sub_index (+ categorical columns) must be unique, and
           sub_indices must run 1, 2, 3... (gaps are renumbered automatically).
        4. **Rebuild entries from words.** Each `entry` becomes its words joined in
           sub_index order. If any entry changes, the previous entries are saved in
           a column named `entry_before_` plus today's date (for example
           `entry_before_2026-10-22`; a second run on the same day adds `_2`).

        Rows with neither an entry nor a word are untranscribed and are kept as-is.

        **Once an entry is split into words, revise its words or segments, not the
        `entry` cell.** The entry is rebuilt from the words on every run, so an edit
        to the entry itself is replaced (it's kept in the dated column). To
        re-transcribe an item from scratch, delete all of its rows except one, type
        the new transcription into that row's `entry` cell, and clear its `word`
        and segment cells.

        **Categorical columns:** If your data has multiple speakers or multiple
        tokens of the same word list item, select those columns. Together with
        index, they identify an item.
        """
    )

    st.markdown("---")

    st.markdown("**Example:** item 2 was transcribed since the last run.")
    example_before = pd.DataFrame({
        'index': [1, 1, 2],
        'sub_index': [1, 2, 1],
        'word': ['ba', 'di', ''],
        'C': ['b', 'd', ''],
        'V': ['a', 'i', ''],
        'entry': ['ba di', 'ba di', 'pa ku'],
    })
    st.markdown("**Before:**")
    st.dataframe(example_before, width="stretch", hide_index=True)

    example_after = pd.DataFrame({
        'index': [1, 1, 2, 2],
        'sub_index': [1, 2, 1, 2],
        'word': ['ba', 'di', 'pa', 'ku'],
        'C': ['b', 'd', 'p', 'k'],
        'V': ['a', 'i', 'a', 'u'],
        'entry': ['ba di', 'ba di', 'pa ku', 'pa ku'],
    })
    st.markdown("**After:**")
    st.dataframe(example_after, width="stretch", hide_index=True)


def screen_update_entries_from_words():
    """Screen for updating the database from new and revised transcriptions."""

    # Add vertical divider CSS
    st.markdown(
        """
        <style>
        div[data-testid="stHorizontalBlock"] > div[data-testid="stColumn"]:first-child {
            border-right: 1px solid #ccc;
            padding-right: 1.5rem !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    st.title("Update Database")
    st.markdown("---")

    config_col, output_col = st.columns([1, 2])

    df = st.session_state.database
    columns = list(df.columns)

    with config_col:
        st.subheader("Column Detection")

        detection = detect_columns(df, UPDATE_REQUIRED_COLUMNS)
        optional = detect_columns(df, UPDATE_OPTIONAL_COLUMNS)

        if detection.success:
            st.success("All required columns found!")

            st.markdown("**Detected columns:**")
            for req_col, actual_col in {**detection.column_mapping, **optional.column_mapping}.items():
                if req_col == actual_col:
                    st.text(f"  {req_col}")
                else:
                    st.text(f"  {req_col} (from '{actual_col}')")
            for col in optional.missing_columns:
                st.text(f"  {col} (will be created)")

            normalized = detection.normalized_columns + optional.normalized_columns
            if normalized:
                st.info(f"Column names will be normalized to lowercase: {', '.join(normalized)}")

            user_mapping = {**detection.column_mapping, **optional.column_mapping}
            all_mapped = True
        else:
            st.warning(f"Missing required columns: {', '.join(detection.missing_columns)}")

            st.markdown("**Please map the missing columns:**")

            user_mapping = dict(optional.column_mapping)
            for req_col in UPDATE_REQUIRED_COLUMNS:
                if req_col in detection.column_mapping:
                    actual_col = detection.column_mapping[req_col]
                    if req_col == actual_col:
                        st.text(f"  {req_col} - found")
                    else:
                        st.text(f"  {req_col} - found (as '{actual_col}')")
                    user_mapping[req_col] = actual_col
                else:
                    selected = st.selectbox(
                        f"Select column for '{req_col}'",
                        options=["-none-"] + columns,
                        key=f"col_map_{req_col}",
                    )
                    if selected != "-none-":
                        user_mapping[req_col] = selected

            all_mapped = all(col in user_mapping for col in UPDATE_REQUIRED_COLUMNS)

        st.markdown("---")

        categorical_columns = _categorical_columns_selector(
            [col for col in columns if col not in set(user_mapping.values())],
            FORMATTING_REQUIRED_COLUMNS,
            key="cat_cols_update",
        )

        st.markdown("---")

        add_ties = st.checkbox(
            "Add missing tie characters to affricates",
            value=True,
            help=(
                "If an affricate is written with a tie anywhere in the database (e.g. t͡s), "
                "untied spellings of it (ts) in words about to be segmented get the tie, so "
                "you don't have to type it every time. Turn this off if your language has a "
                "sequence like t + s that isn't an affricate."
            ),
        )

        st.markdown("---")

        process_clicked = st.button(
            "Update Database",
            type="primary",
            width="stretch",
            disabled=not all_mapped,
        )
        if not all_mapped:
            st.caption("Please select a column for each required field.")

        if process_clicked and all_mapped:
            st.session_state.pop("_update_database_result", None)
            st.session_state._update_database_params = {
                "column_mapping": user_mapping,
                "categorical_columns": categorical_columns or None,
                "stop_h_confirmed": False,
                "add_ties": add_ties,
            }
            st.rerun()

        st.markdown("---")

        if st.button("Back to Main Menu", width="stretch"):
            _clear_state()
            go_back_to_menu()

    # === OUTPUT COLUMN ===
    with output_col:
        st.subheader("Output")

        if "_update_database_params" in st.session_state:
            params = st.session_state._update_database_params

            with st.spinner("Updating database..."):
                result = update_database(
                    df=df,
                    column_mapping=params["column_mapping"],
                    categorical_columns=params.get("categorical_columns"),
                    stop_h_confirmed=params.get("stop_h_confirmed", False),
                    add_ties=params.get("add_ties", True),
                )

            # Words with stop + h/ɦ: wait for the user to stop or continue
            if result.stop_h is not None:
                render_stop_h_warning(result.stop_h, "_update_database_params")
                return

            del st.session_state._update_database_params
            st.session_state._update_database_result = result
            if result.success:
                st.session_state._scroll_to_top = True
                st.session_state.database = result.df
                st.session_state.database_validated = True
            st.rerun()

        if "_update_database_result" in st.session_state:
            result = st.session_state._update_database_result
            if result.success:
                _render_success(result)
            else:
                _render_error(result.error)
        else:
            _render_instructions()
