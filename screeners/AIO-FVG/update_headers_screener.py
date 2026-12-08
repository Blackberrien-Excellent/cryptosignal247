with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\screener.py', 'r', encoding='utf-8') as f:
    text = f.read()

# Replace any TF column headers in table_id_bull and table_id_bear
old_bull = "<th onclick=\"sortTable('{table_id_bull}', 1, 'str')\">TF"
new_bull = "<th onclick=\"sortTable('{table_id_bull}', 1, 'num')\">Price"
old_bear = "<th onclick=\"sortTable('{table_id_bear}', 1, 'str')\">TF"
new_bear = "<th onclick=\"sortTable('{table_id_bear}', 1, 'num')\">Price"

text = text.replace(old_bull, new_bull).replace(old_bear, new_bear)

with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\screener.py', 'w', encoding='utf-8') as f:
    f.write(text)

print("screener.py header update done")
