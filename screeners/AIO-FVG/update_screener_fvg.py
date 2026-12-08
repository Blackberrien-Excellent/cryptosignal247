with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\screener.py', 'r', encoding='utf-8') as f:
    lines = f.readlines()

new_lines = []
skip = False
for idx, line in enumerate(lines):
    if line.strip().startswith('def _build_fvg_rows(items:'):
        # find where this function ends
        end_idx = idx
        while end_idx < len(lines) and not lines[end_idx].strip().startswith('def generate_html_report('):
            end_idx += 1
        
        replacement = """def _build_fvg_rows(items: list[tuple[str, dict]]) -> str:
    if not items:
        return ('<tr><td colspan="7" style="padding:24px;text-align:center;'
                'color:#55556a;font-style:italic;font-size:13px">'
                'No FVGs found with selected filters</td></tr>')

    rows = []
    for sym, fvg in items:
        g = fvg['gap']
        fp = fvg['fill_pct']
        fc = _fill_color(fp)
        s = sym.replace('/USDT:USDT', '')
        sym_clean = s.upper().replace('/', '').replace(':', '').replace('-', '')
        tc = '#00e676' if g.is_bull else '#ff1744'
        typ = '▲ BULL' if g.is_bull else '▼ BEAR'
        live_badge = (
            '<span style="margin-left:5px;padding:2px 6px;border-radius:4px;'
            'background:rgba(255,196,0,.18);color:#ffc400;'
            'font-size:9px;font-weight:700">LIVE</span>'
            if g.is_live else ''
        )
        cur_p = fvg.get('price', 0.0)
        p_str = format_live_price(cur_p) if cur_p > 0 else fmt_price(g.hi)
        rows.append(
            f'<tr>'
            f'<td class="sym-cell" style="font-weight:800;font-size:13px">{s}{live_badge}</td>'
            f'<td class="price-cell" data-sym-clean="{sym_clean}" style="font-weight:bold;font-size:13px;">{p_str}</td>'
            f'<td style="color:{tc};font-weight:700">{typ}</td>'
            f'<td>{fmt_price(g.hi)}</td>'
            f'<td>{fmt_price(g.lo)}</td>'
            f'<td style="color:{fc};font-weight:700">{fp:.1f}%</td>'
            f'<td style="color:#7f7fa8;font-size:11px">{fvg["age"]}</td>'
            f'</tr>'
        )
    return '\\n'.join(rows)


"""
        new_lines.append(replacement)
        skip = True
    elif skip and line.strip().startswith('def generate_html_report('):
        skip = False
        new_lines.append(line)
    elif not skip:
        new_lines.append(line)

with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\screener.py', 'w', encoding='utf-8') as f:
    f.writelines(new_lines)

print("UPDATED screener.py SUCCESS")
