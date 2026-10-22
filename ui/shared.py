"""
ui/shared.py
Helpers shared across the main-menu screens.
"""

import streamlit as st

from tasks import COLON_RECOMMENDATION, export_database, reorder_columns
from ui.navigation import Screen, navigate_to, go_back_to_menu
from ui.tasks_registry import TASKS


STOP_H_WARNING = (
    "**Warning:** Excelerant will interpret sequences of stop/affricate + h/ɦ "
    "as a single aspirated segment (see examples below). If the \"h\" or \"ɦ\" "
    "characters in these "
    "examples actually represent a separate segment, you should either "
    "(1) quit now and update the transcription in your database before running "
    "Excelerant again or (2) allow Excelerant to continue, understanding that "
    "you will need to fix the segmentation of words like this later."
)


def render_stop_h_warning(stop_h, params_key: str):
    """Warning shown before segmenting when words contain stop + plain 'h'.
    'Continue anyway' sets stop_h_confirmed in st.session_state[params_key]."""
    st.warning(STOP_H_WARNING)

    n = len(stop_h.row_ids)
    st.markdown(
        f"**{n:,} {'word contains' if n == 1 else 'words contain'}** "
        "a stop or affricate followed by `h` or `ɦ`."
    )
    if stop_h.examples is not None:
        shown = len(stop_h.examples)
        caption = "How Excelerant will segment them"
        if shown < len(stop_h.row_ids):
            caption += f" (first {shown})"
        st.markdown(f"**{caption}:**")
        st.dataframe(stop_h.examples, width="stretch", hide_index=True)

    st.caption("IDs of all affected words (index.sub_index; use the copy button):")
    st.code(", ".join(stop_h.row_ids), language=None, wrap_lines=True)

    stop_col, continue_col = st.columns(2)
    with stop_col:
        if st.button("Stop and fix my database", width="stretch"):
            st.session_state.pop(params_key, None)
            go_back_to_menu()
    with continue_col:
        if st.button("Continue anyway", type="primary", width="stretch"):
            st.session_state[params_key]["stop_h_confirmed"] = True
            st.rerun()


def export_session_database(df, platform: str = "windows") -> bytes:
    """Export df as the database sheet of the uploaded spreadsheet, keeping
    the upload's other sheets."""
    return export_database(
        df,
        platform=platform,
        source_file=st.session_state.get("database_source"),
        sheet_name=st.session_state.get("database_sheet_name"),
    )


def _render_main_menu_banner():
    """Render the centered banner used on main menu screens."""
    import base64

    with open("assets/excelerant_banner.png", "rb") as f:
        banner_data = base64.b64encode(f.read()).decode()

    st.markdown(
        f'<div style="display: flex; justify-content: center; margin-bottom: 1rem;"><img src="data:image/png;base64,{banner_data}" width="600"></div>',
        unsafe_allow_html=True,
    )


def _render_task_detail(right_col):
    """Render the right-column task detail view (shared by all main menus)."""
    with right_col:
        if st.session_state.selected_task is None:
            # No task selected - show hint, then preview
            st.info("Select a task from the left panel to see details and begin.")

            st.markdown("---")

            st.subheader("Database Preview")

            df = reorder_columns(st.session_state.database)
            st.markdown(f"**Rows:** {len(df):,} · **Columns:** {len(df.columns)}")

            with st.expander("Columns", expanded=False):
                for col in df.columns:
                    st.text(f"• {col}")

            with st.expander("Data Preview", expanded=True):
                st.dataframe(df.head(10), width="stretch", height=300)

        else:
            # Show selected task info
            task = TASKS[st.session_state.selected_task]

            # Navigation buttons at top
            col1, col2 = st.columns([1, 1])

            with col1:
                if st.button("Back to Preview", width="stretch"):
                    st.session_state.selected_task = None
                    st.rerun()

            with col2:
                if st.button("Begin", type="primary", width="stretch"):
                    # Navigate to task screen based on selected task
                    task_screens = {
                        "create_data_collection_script": Screen.TASK_CREATE_DATA_COLLECTION_SCRIPT,
                        "create_prompts_list": Screen.TASK_CREATE_PROMPTS_LIST,
                        "add_audio_links": Screen.TASK_ADD_AUDIO_LINKS,
                        "update_entries_from_words": Screen.TASK_UPDATE_ENTRIES_FROM_WORDS,
                        "explode_entries": Screen.TASK_EXPLODE_ENTRIES,
                        "segment_words": Screen.TASK_SEGMENT_WORDS,
                        "generate_cards": Screen.TASK_GENERATE_CARDS,
                        "process_cards": Screen.TASK_PROCESS_CARDS,
                        "sort_cards": Screen.TASK_SORT_CARDS,
                    }
                    target_screen = task_screens.get(task.id, Screen.TASK_PLACEHOLDER)
                    navigate_to(target_screen)

            st.subheader(task.name)

            st.markdown("---")

            st.markdown("**Description:**")
            st.markdown(task.description)

            st.markdown("---")

            st.markdown("**Requirements:**")
            for req in task.requirements:
                st.markdown(f"- {req}")

            st.markdown("---")

            st.markdown("**Example:**")
            st.code(task.example, language=None)

            st.markdown("---")

            # Tutorial link
            if task.youtube_url:
                st.markdown(f"[Watch Tutorial]({task.youtube_url})")
            else:
                st.markdown("*Tutorial video coming soon*")


def render_colon_locations(locations: dict[str, list[str]]):
    """Show where colons were found, one copyable list of row IDs per column,
    plus the Find & Replace reminder."""
    for col, row_ids in locations.items():
        st.markdown(f"**`{col}` column** - {len(row_ids):,} row(s):")
        st.code(", ".join(row_ids), language=None, wrap_lines=True)
    st.caption(
        "Row IDs are index values for `entry`, and index.sub_index for words and "
        "segments (the same IDs printed on cards)."
    )
    st.info(COLON_RECOMMENDATION)
