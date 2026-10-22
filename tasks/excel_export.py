"""
Excel Export Module
===================

Provides standardized Excel file formatting for Excelerant database exports.

Formatting conventions:
- Font: Times New Roman, size 9
- Header: Bold, centered, frozen row, auto-filter
- Link column: Blue hyperlinks to audio files
- Path column: Shrink-to-fit
- Gloss column: Left-aligned, italic
- All others: Centered
"""

import pandas as pd
from io import BytesIO
from openpyxl import load_workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter


# =============================================================================
# Column Ordering
# =============================================================================

# Priority columns in preferred order (before link/path columns)
PRIORITY_COLUMNS_BEFORE = [
    'index',
    'sub_index',
    'speaker',
    'token',
    'other',
    'gloss',
    'entry_orig',
    'entry',
    'word',
    'P', 'R', 'C', 'M', 'V', 'F', 'T',  # Segmentation columns
]

# For backwards compatibility
PRIORITY_COLUMNS = PRIORITY_COLUMNS_BEFORE + ['link', 'path']

# Dated archives of previous entries written by Update Entries
# ('entry_before_YYYY-MM-DD', optionally with a '_2', '_3', ... suffix)
ENTRY_ARCHIVE_PREFIX = 'entry_before_'


def _entry_archive_sort_key(col: str) -> tuple[str, int]:
    """Sort entry archive columns oldest first: by date, then run number."""
    date_part, _, run = col[len(ENTRY_ARCHIVE_PREFIX):].partition('_')
    return date_part, int(run) if run.isdigit() else 1


def reorder_columns(df: pd.DataFrame) -> pd.DataFrame:
    """
    Reorder DataFrame columns with priority columns first.

    Column order:
    1. Priority columns (index, sub_index, speaker, token, etc.), with any
       entry_before_* archive columns just before 'entry', oldest first
    2. All link columns grouped together (link, link_*, etc.)
    3. All path columns grouped together (path, path_*, etc.)
    4. Any remaining columns

    Args:
        df: DataFrame to reorder

    Returns:
        DataFrame with reordered columns
    """
    df = df.copy()

    # Get priority columns that exist in the dataframe
    priority_cols = [col for col in PRIORITY_COLUMNS_BEFORE if col in df.columns]

    # Slot entry archive columns in just before 'entry' (newest closest to it)
    archive_cols = sorted(
        (col for col in df.columns if isinstance(col, str) and col.startswith(ENTRY_ARCHIVE_PREFIX)),
        key=_entry_archive_sort_key,
    )
    if archive_cols:
        insert_at = priority_cols.index('entry') if 'entry' in priority_cols else len(priority_cols)
        priority_cols[insert_at:insert_at] = archive_cols

    # Get all link columns (link, link_M1_1, etc.) - sorted for consistency
    link_cols = sorted([col for col in df.columns if col == 'link' or col.startswith('link_')])

    # Get all path columns (path, path_M1_1, etc.) - sorted for consistency
    path_cols = sorted([col for col in df.columns if col == 'path' or col.startswith('path_')])

    # Get remaining columns (not in any of the above)
    used_cols = set(priority_cols + link_cols + path_cols)
    remaining_cols = [col for col in df.columns if col not in used_cols]

    # Combine: priority → links → paths → remaining
    new_order = priority_cols + link_cols + path_cols + remaining_cols

    return df[new_order]


# =============================================================================
# Link Column
# =============================================================================

def add_link_column(df: pd.DataFrame, path_col: str = 'path') -> pd.DataFrame:
    """
    Add a 'link' column with 'listen' text where path exists.

    Args:
        df: DataFrame with path column
        path_col: Name of the path column

    Returns:
        DataFrame with 'link' column added
    """
    df = df.copy()

    if path_col in df.columns:
        df['link'] = df[path_col].apply(lambda x: 'listen' if pd.notna(x) else None)

    return df


# =============================================================================
# Excel Generation
# =============================================================================

def _write_workbook(
    df: pd.DataFrame,
    sheet_name: str,
    source_file: bytes | None = None,
) -> BytesIO:
    """
    Write df to an in-memory workbook as sheet_name.

    With source_file (the originally uploaded spreadsheet), every other sheet
    of that file is kept and sheet_name is replaced in its original position.
    .xlsx sources are edited in place so the other sheets keep their
    formatting; .xls/.ods sources (which openpyxl can't open) are rebuilt
    from their values.
    """
    output = BytesIO()

    if source_file is None:
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name=sheet_name, index=False)
        return output

    try:
        load_workbook(BytesIO(source_file))
    except Exception:
        # Not an .xlsx file - copy the other sheets over value by value
        sheets = pd.read_excel(BytesIO(source_file), sheet_name=None, header=None)
        if sheet_name not in sheets:
            sheets[sheet_name] = None
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            for name, sheet_df in sheets.items():
                if name == sheet_name:
                    df.to_excel(writer, sheet_name=name, index=False)
                else:
                    sheet_df.to_excel(writer, sheet_name=name, index=False, header=False)
        return output

    output.write(source_file)
    output.seek(0)
    with pd.ExcelWriter(output, engine='openpyxl', mode='a', if_sheet_exists='replace') as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)
    return output


def generate_excel_file(
    df: pd.DataFrame,
    path_col: str | None = 'path',
    link_col: str | None = 'link',
    gloss_col: str | None = 'gloss',
    sheet_name: str = 'Lexical Database',
    platform: str = 'windows',
    source_file: bytes | None = None,
) -> bytes:
    """
    Generate a formatted Excel file from DataFrame.

    Applies Excelerant standard formatting:
    - Times New Roman, size 9
    - Bold centered headers with freeze and auto-filter
    - Hyperlinked 'link' column (blue, underlined) - Windows only
    - Italic left-aligned gloss column
    - Shrink-to-fit path column
    - Centered alignment for all other columns

    Args:
        df: DataFrame to export
        path_col: Name of path column (for hyperlinks)
        link_col: Name of link column (gets hyperlinks on Windows)
        gloss_col: Name of gloss column (italic formatting)
        sheet_name: Name for the Excel sheet
        platform: 'windows' or 'mac' - controls hyperlink behavior
        source_file: Originally uploaded spreadsheet; if given, its other
            sheets are kept and sheet_name is replaced with df

    Returns:
        Excel file as bytes
    """
    # Create Excel file in memory
    output = _write_workbook(df, sheet_name, source_file)

    # Load workbook for formatting
    output.seek(0)
    wb = load_workbook(output)
    ws = wb[sheet_name]

    # Open the file on the database sheet (and only that sheet, so Excel
    # doesn't treat several selected tabs as a group)
    for other_ws in wb.worksheets:
        other_ws.sheet_view.tabSelected = False
    wb.active = ws

    # Apply auto filter and freeze top row
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"

    # Define fonts and alignments
    font_regular = Font(name="Times New Roman", size=9)
    font_bold = Font(name="Times New Roman", size=9, bold=True)
    font_italic = Font(name="Times New Roman", size=9, italic=True)
    font_hyperlink = Font(name="Times New Roman", size=9, color="0563C1", underline="single")

    alignment_left = Alignment(horizontal='left', vertical='center')
    alignment_center = Alignment(horizontal='center', vertical='center')
    alignment_shrink = Alignment(horizontal='center', vertical='center', shrink_to_fit=True)

    fill_gray = PatternFill(start_color="D9D9D9", end_color="D9D9D9", fill_type="solid")

    # Find all link and path columns (including multi-column variants like link_M1_1)
    link_cols = [col for col in df.columns if col == 'link' or col.startswith('link_')]
    path_cols = [col for col in df.columns if col == 'path' or col.startswith('path_')]

    # Build mapping of link column -> corresponding path column
    # link_M1_1 -> path_M1_1, link -> path
    link_to_path = {}
    for link_col_name in link_cols:
        if link_col_name == 'link':
            if 'path' in path_cols:
                link_to_path[link_col_name] = 'path'
        else:
            # Extract suffix (e.g., "M1_1" from "link_M1_1")
            suffix = link_col_name[5:]  # Remove "link_"
            path_col_name = f'path_{suffix}'
            if path_col_name in path_cols:
                link_to_path[link_col_name] = path_col_name

    # Get column numbers for special formatting
    link_col_nums = set()
    path_col_nums = set()
    for col in link_cols:
        link_col_nums.add(df.columns.get_loc(col) + 1)
    for col in path_cols:
        path_col_nums.add(df.columns.get_loc(col) + 1)

    gloss_col_num = None
    if gloss_col and gloss_col in df.columns:
        gloss_col_num = df.columns.get_loc(gloss_col) + 1

    # Word column gets gray shading when segmentation columns exist
    word_col_num = None
    seg_col_names = ['P', 'R', 'C', 'M', 'V', 'F', 'T']
    if 'word' in df.columns and all(c in df.columns for c in seg_col_names):
        word_col_num = df.columns.get_loc('word') + 1

    # Add hyperlinks to link columns (Windows only)
    # Mac link columns contain terminal commands, not hyperlinks
    if platform == 'windows':
        for link_col_name, path_col_name in link_to_path.items():
            link_col_idx = df.columns.get_loc(link_col_name) + 1
            path_col_idx = df.columns.get_loc(path_col_name) + 1

            for row_idx in range(2, len(df) + 2):
                path_val = ws.cell(row=row_idx, column=path_col_idx).value

                if path_val is not None:
                    link_cell = ws.cell(row=row_idx, column=link_col_idx)
                    link_cell.value = 'listen'
                    link_cell.hyperlink = str(path_val)
                    link_cell.font = font_hyperlink
                    link_cell.alignment = alignment_center

    # Apply formatting to all cells
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None:
                # Skip link columns (already formatted above for Windows)
                if cell.column in link_col_nums:
                    continue
                # Format path columns with shrink to fit
                elif cell.column in path_col_nums:
                    cell.alignment = alignment_shrink
                    cell.font = font_regular
                # Format word column (gray shading)
                elif word_col_num and cell.column == word_col_num:
                    cell.alignment = alignment_center
                    cell.font = font_regular
                    cell.fill = fill_gray
                # Format gloss column
                elif gloss_col_num and cell.column == gloss_col_num:
                    cell.alignment = alignment_left
                    cell.font = font_italic
                # Format all other columns
                else:
                    cell.alignment = alignment_center
                    cell.font = font_regular

    # Make header row bold and centered
    for cell in ws[1]:
        cell.alignment = alignment_center
        cell.font = font_bold
        if word_col_num and cell.column == word_col_num:
            cell.fill = fill_gray

    # Add word column formulae if segmentation columns exist
    seg_cols = ['P', 'R', 'C', 'M', 'V', 'F', 'T']
    if 'word' in df.columns and all(col in df.columns for col in seg_cols):
        word_col_idx = df.columns.get_loc('word') + 1
        seg_letters = {
            col: get_column_letter(df.columns.get_loc(col) + 1)
            for col in seg_cols
        }
        has_error = (df[seg_cols].astype(str).apply(lambda s: s.str.strip()) == 'error').any(axis=1)
        for row_idx, error_row in zip(range(2, len(df) + 2), has_error):
            # A word that couldn't be segmented keeps its text; a formula
            # would show 'errorerror...' and lose it
            if error_row:
                continue
            concat = '&'.join(f'{seg_letters[col]}{row_idx}' for col in seg_cols)
            formula = f'=SUBSTITUTE({concat},"\u2205","")'
            cell = ws.cell(row=row_idx, column=word_col_idx)
            cell.value = formula
            cell.alignment = alignment_center
            cell.font = font_regular

    # Set column widths based on column name
    COLUMN_WIDTHS = {
        'index': 6,
        'sub_index': 6,
        'speaker': 6,
        'token': 6,
        'gloss': 12,
        'entry': 12,
        'word': 6,
        'P': 3,
        'R': 3,
        'C': 3,
        'M': 3,
        'V': 3,
        'F': 3,
        'T': 3,
        'entry_orig': 12,
        'link': 6,
        'path': 6,
    }

    for col_idx, col_name in enumerate(df.columns, start=1):
        col_letter = get_column_letter(col_idx)
        if col_name in COLUMN_WIDTHS:
            ws.column_dimensions[col_letter].width = COLUMN_WIDTHS[col_name]
        elif col_name.startswith('link_'):
            ws.column_dimensions[col_letter].width = COLUMN_WIDTHS['link']
        elif col_name.startswith('path_'):
            ws.column_dimensions[col_letter].width = COLUMN_WIDTHS['path']
        else:
            ws.column_dimensions[col_letter].width = 12

    # Save to bytes
    formatted_output = BytesIO()
    wb.save(formatted_output)
    return formatted_output.getvalue()


def prepare_and_export(
    df: pd.DataFrame,
    path_col: str | None = 'path',
    gloss_col: str | None = 'gloss',
    add_links: bool = True,
    reorder: bool = True,
    sheet_name: str = 'Lexical Database',
    platform: str = 'windows',
) -> bytes:
    """
    Convenience function to prepare DataFrame and export to Excel.

    Combines column reordering, link column addition, and Excel generation.

    Args:
        df: DataFrame to export
        path_col: Name of path column
        gloss_col: Name of gloss column
        add_links: Whether to add link column
        reorder: Whether to reorder columns
        sheet_name: Name for the Excel sheet
        platform: 'windows' or 'mac' - controls hyperlink behavior

    Returns:
        Excel file as bytes
    """
    df = df.copy()

    # Add link column if paths exist
    if add_links and path_col and path_col in df.columns:
        df = add_link_column(df, path_col)

    # Reorder columns
    if reorder:
        df = reorder_columns(df)

    # Determine link column
    link_col = 'link' if 'link' in df.columns else None

    # Generate Excel
    return generate_excel_file(
        df=df,
        path_col=path_col,
        link_col=link_col,
        gloss_col=gloss_col,
        sheet_name=sheet_name,
        platform=platform,
    )


def export_database(
    df: pd.DataFrame,
    platform: str = 'windows',
    source_file: bytes | None = None,
    sheet_name: str | None = None,
) -> bytes:
    """
    Export database to formatted Excel file with automatic column detection.

    This is the primary function for exporting databases throughout Excelerant.
    It automatically detects which columns exist and applies appropriate formatting.

    All Excel exports should use this function to ensure consistent formatting.
    Update this function to change formatting across the entire application.

    Args:
        df: DataFrame to export
        platform: 'windows' or 'mac' - controls hyperlink behavior
        source_file: Originally uploaded spreadsheet; if given (with
            sheet_name), all its other sheets are kept in the export
        sheet_name: Sheet the database was loaded from

    Returns:
        Excel file as bytes
    """
    if source_file is None or not sheet_name:
        source_file = None
        sheet_name = 'Lexical Database'

    df = df.copy()

    # Auto-detect columns
    has_path = 'path' in df.columns or any(col.startswith('path_') for col in df.columns)
    has_gloss = 'gloss' in df.columns

    # Reorder columns
    df = reorder_columns(df)

    # Determine columns for formatting
    path_col = 'path' if 'path' in df.columns else None
    gloss_col = 'gloss' if has_gloss else None
    link_col = 'link' if 'link' in df.columns else None

    # Generate Excel with standard formatting
    return generate_excel_file(
        df=df,
        path_col=path_col,
        link_col=link_col,
        gloss_col=gloss_col,
        sheet_name=sheet_name,
        platform=platform,
        source_file=source_file,
    )
