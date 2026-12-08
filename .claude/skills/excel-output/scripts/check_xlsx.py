"""Excel 出力ルールのチェッカー。使い方: python check_xlsx.py <file.xlsx>

各シートの A1 から始まる表について以下を確認する:
  - 値のあるセルおよび表範囲のフォントが Meiryo UI
  - 2行目が空で、背景色が RGB(90,90,90)
  - オートフィルターが2行目から始まる
  - 表セルに罫線（縦または横）がある
"""
import sys

from openpyxl import load_workbook
from openpyxl.utils import range_boundaries

FONT_NAME = "Meiryo UI"
SEP = "5A5A5A"


def _has_border(cell):
    b = cell.border
    vertical = bool(b.left.style or b.right.style)
    horizontal = bool(b.top.style or b.bottom.style)
    return vertical or horizontal


def check(path):
    wb = load_workbook(path)
    errors = []
    for ws in wb.worksheets:
        name = ws.title
        # フォント（値のあるセルすべて）
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is not None and (cell.font is None or cell.font.name != FONT_NAME):
                    errors.append(f"[{name}] {cell.coordinate}: フォントが {cell.font.name if cell.font else None}")

        if ws.max_row < 2 or ws.cell(1, 1).value is None:
            continue  # 表のないシート

        ncols = 0
        while ws.cell(1, ncols + 1).value is not None:
            ncols += 1

        # 2行目: 空 & 背景色
        for c in range(1, ncols + 1):
            cell = ws.cell(2, c)
            if cell.value is not None:
                errors.append(f"[{name}] {cell.coordinate}: 区切り行に値がある")
            color = (cell.fill.fgColor.rgb or "") if cell.fill and cell.fill.fill_type == "solid" else ""
            if str(color)[-6:].upper() != SEP:
                errors.append(f"[{name}] {cell.coordinate}: 区切り行の背景色が {color or 'なし'}")

        # オートフィルター
        ref = ws.auto_filter.ref
        if not ref:
            errors.append(f"[{name}] オートフィルターが未設定")
            last_row = ws.max_row
        else:
            min_col, min_row, max_col, last_row = range_boundaries(ref)
            if min_row != 2:
                errors.append(f"[{name}] オートフィルターが2行目ではない ({ref})")

        # 罫線
        for r in range(1, last_row + 1):
            for c in range(1, ncols + 1):
                cell = ws.cell(r, c)
                if not _has_border(cell):
                    errors.append(f"[{name}] {cell.coordinate}: 罫線がない")
                if cell.font is None or cell.font.name != FONT_NAME:
                    if cell.value is None:
                        errors.append(f"[{name}] {cell.coordinate}: フォントが {cell.font.name if cell.font else None}")

    return errors


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    errs = check(sys.argv[1])
    if errs:
        print(f"NG: {len(errs)} 件の違反")
        for e in errs[:200]:
            print("  " + e)
        sys.exit(1)
    print("OK: すべてのルールを満たしています")
