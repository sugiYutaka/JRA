"""このプロジェクトの Excel 出力ルールを適用するヘルパー。

ルール:
  - フォントは Meiryo UI のみ
  - 1行目: ヘッダー / 2行目: 空の区切り行（背景 RGB(90,90,90)）/ 3行目以降: データ
  - オートフィルターは2行目に設定
  - 罫線必須（縦・横・両方のいずれか）
"""
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

FONT_NAME = "Meiryo UI"
SEPARATOR_COLOR = "5A5A5A"  # RGB(90,90,90)
_THIN = Side(style="thin", color="000000")
_NONE = Side(style=None)


def _border(kind):
    if kind == "both":
        return Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
    if kind == "vertical":
        return Border(left=_THIN, right=_THIN, top=_NONE, bottom=_NONE)
    if kind == "horizontal":
        return Border(left=_NONE, right=_NONE, top=_THIN, bottom=_THIN)
    raise ValueError('border は "both" / "vertical" / "horizontal" のいずれか')


def write_table(ws, headers, rows, border="both", font_size=10,
                header_font_size=None, col_widths=None, freeze=True):
    """ws の A1 から表を書き込み、ルールに沿った書式を適用する。"""
    ncols = len(headers)
    header_font_size = header_font_size or font_size
    b = _border(border)

    # 1行目: ヘッダー
    for c, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=c, value=h)
        cell.font = Font(name=FONT_NAME, size=header_font_size, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = b

    # 2行目: 区切り行
    sep_fill = PatternFill(fill_type="solid", start_color=SEPARATOR_COLOR, end_color=SEPARATOR_COLOR)
    for c in range(1, ncols + 1):
        cell = ws.cell(row=2, column=c)
        cell.value = None
        cell.fill = sep_fill
        cell.font = Font(name=FONT_NAME, size=font_size, color="FFFFFF")
        cell.border = b

    # 3行目以降: データ
    for r, row in enumerate(rows, 3):
        for c in range(1, ncols + 1):
            value = row[c - 1] if c - 1 < len(row) else None
            cell = ws.cell(row=r, column=c, value=value)
            cell.font = Font(name=FONT_NAME, size=font_size)
            cell.alignment = Alignment(vertical="center")
            cell.border = b

    last_row = max(2, len(rows) + 2)
    last_col = get_column_letter(ncols)
    ws.auto_filter.ref = f"A2:{last_col}{last_row}"

    if freeze:
        ws.freeze_panes = "A3"

    # 列幅: 指定がなければ内容から概算（全角は2文字分）
    for c in range(1, ncols + 1):
        letter = get_column_letter(c)
        if col_widths and c - 1 < len(col_widths) and col_widths[c - 1]:
            ws.column_dimensions[letter].width = col_widths[c - 1]
            continue
        values = [headers[c - 1]] + [row[c - 1] for row in rows if c - 1 < len(row)]
        longest = max((sum(2 if ord(ch) > 0xFF else 1 for ch in str(v)) for v in values if v is not None), default=4)
        ws.column_dimensions[letter].width = min(max(longest + 2, 6), 60)
    return ws


def apply_font_everywhere(wb):
    """ブック内の値のあるセルすべてのフォントを Meiryo UI に揃える（サイズ等は維持）。"""
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                f = cell.font
                if f is None or f.name != FONT_NAME:
                    cell.font = Font(name=FONT_NAME, size=f.size if f else 10,
                                     bold=f.bold if f else False,
                                     italic=f.italic if f else False,
                                     color=f.color if f else None)
