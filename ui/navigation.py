"""
ui/navigation.py
Screen routing constants and the session-state primitives every screen
uses to move around the app.
"""

import streamlit as st
import streamlit.components.v1 as components


class Screen:
    """All possible screens in the app (string constants)."""
    WELCOME = "welcome"
    UPLOAD_DATABASE = "upload_database"
    MAIN_MENU = "main_menu"
    MAIN_MENU_MANAGE = "main_menu_manage"
    MAIN_MENU_PHONOLOGICAL = "main_menu_phonological"
    MAIN_MENU_CARD_SORTING = "main_menu_card_sorting"
    MAIN_MENU_ACOUSTIC = "main_menu_acoustic"
    MAIN_MENU_COLLECT = "main_menu_collect"
    PHONOLOGY_HUB = "phonology_hub"
    ORTHOGRAPHY_HUB = "orthography_hub"
    COLLECT_LEXICAL_DATA_HUB = "collect_lexical_data_hub"
    MANAGE_DATABASE_HUB = "manage_database_hub"
    MANAGE_UPDATE_INFO = "manage_update_info"
    COLLECT_PLATFORM = "collect_platform"
    STANDARD_WORD_LISTS = "standard_word_lists"
    SCRIPT_CONVERTER = "script_converter"
    ABOUT = "about"
    TUTORIAL = "tutorial"
    # Task screens - add as needed
    TASK_PLACEHOLDER = "task_placeholder"
    TASK_CREATE_DATA_COLLECTION_SCRIPT = "task_create_data_collection_script"
    TASK_CREATE_PROMPTS_LIST = "task_create_prompts_list"
    TASK_ADD_AUDIO_LINKS = "task_add_audio_links"
    TASK_UPDATE_ENTRIES_FROM_WORDS = "task_update_entries_from_words"
    TASK_EXPLODE_ENTRIES = "task_explode_entries"
    TASK_SEGMENT_WORDS = "task_segment_words"
    TASK_GENERATE_CARDS = "task_generate_cards"
    TASK_PROCESS_CARDS = "task_process_cards"
    TASK_SORT_CARDS = "task_sort_cards"


def init_session_state():
    """Initialize all session state variables."""
    defaults = {
        "current_screen": Screen.WELCOME,
        "results": {},
        "task_history": [],
        # Database state
        "database": None,
        "database_validated": False,
        "database_filename": None,
        "database_sheet_name": None,
        # Bytes of the uploaded spreadsheet, so downloads keep its other sheets
        "database_source": None,
        # Main menu state
        "selected_task": None,
        # Analysis mode: "collect", "manage", "phonological", "orthography",
        # "card_sorting", or "acoustic". "phonological" and "orthography" are
        # set by their welcome-screen hubs; "card_sorting" by either hub's
        # Participatory Card Sorting button.
        "analysis_mode": None,
        # Manage Database: task screen picked on the Manage Database landing,
        # opened directly once the database is uploaded (then cleared)
        "manage_task_screen": None,
        # Collect Data: "standard" (bundled word list tool) or "custom" (upload)
        "collect_source": None,
        # Collect Data recording platform: "speechrecorder" (PC/Mac) or
        # "prompts" (Android)
        "collection_target": None,
        # Folder id of the standard word list tool being viewed, if any.
        "selected_word_list_tool": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def navigate_to(screen: str):
    """Navigate to a different screen."""
    st.session_state.current_screen = screen
    st.session_state._scroll_to_top = True
    st.rerun()


def go_back_to_menu():
    """Convenience function for returning to main menu."""
    mode = st.session_state.get("analysis_mode", "phonological")
    if mode == "acoustic":
        navigate_to(Screen.MAIN_MENU_ACOUSTIC)
    elif mode == "card_sorting":
        navigate_to(Screen.MAIN_MENU_CARD_SORTING)
    elif mode == "collect":
        navigate_to(Screen.MAIN_MENU_COLLECT)
    elif mode == "manage":
        navigate_to(Screen.MAIN_MENU_MANAGE)
    else:
        navigate_to(Screen.MAIN_MENU_PHONOLOGICAL)


def proceed_after_upload():
    """Where the upload screen sends the user once a database is loaded.
    Collect Data goes on to the recording-platform choice; Manage Database
    opens the task picked on its landing page, if any; every other mode goes
    straight to its task menu."""
    mode = st.session_state.get("analysis_mode")
    manage_task_screen = st.session_state.pop("manage_task_screen", None)
    if mode == "collect":
        navigate_to(Screen.COLLECT_PLATFORM)
    elif mode == "manage" and manage_task_screen:
        navigate_to(manage_task_screen)
    else:
        go_back_to_menu()


def render_scroll_to_top():
    """Render scroll-to-top script if flag is set."""
    if st.session_state.get("_scroll_to_top"):
        del st.session_state._scroll_to_top
        components.html(
            """
            <script>
            setTimeout(function() {
                window.parent.document.querySelector('[data-testid="stMain"]').scrollTo(0, 0);
            }, 100);
            </script>
            """,
            height=0,
        )
