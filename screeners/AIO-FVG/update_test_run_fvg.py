with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\test_run_fvg.py', 'r', encoding='utf-8') as f:
    text = f.read()

# 1. Update CSS to include live price classes if not already present
price_css = """
  .price-cell { font-weight: bold; transition: color 0.4s ease, background 0.4s ease; border-radius: 4px; padding: 2px 4px; }
  .sym-cell { font-weight: bold; transition: color 0.4s ease, text-shadow 0.4s ease; }
  .price-up { color: #00ff88 !important; text-shadow: 0 0 8px rgba(0,255,136,0.6); }
  .price-down { color: #ff3366 !important; text-shadow: 0 0 8px rgba(255,51,102,0.6); }
"""
if ".price-up" not in text:
    text = text.replace('fvg_extra_css = """', 'fvg_extra_css = """' + price_css)

# 2. Update Table Headers: Replace TF column with Price column in both bull-table and bear-table
old_th_bull = '<th style="cursor:pointer" onclick="sortTable(\'bull-table\', 1, \'str\')">TF &#8645;</th>'
new_th_bull = '<th style="cursor:pointer" onclick="sortTable(\'bull-table\', 1, \'num\')">Price &#8645;</th>'

old_th_bear = '<th style="cursor:pointer" onclick="sortTable(\'bear-table\', 1, \'str\')">TF &#8645;</th>'
new_th_bear = '<th style="cursor:pointer" onclick="sortTable(\'bear-table\', 1, \'num\')">Price &#8645;</th>'

text = text.replace(old_th_bull, new_th_bull).replace(old_th_bear, new_th_bear)

# 3. Add live price update javascript (Binance + Bybit fallback) before </script>
live_js = """
function formatLivePrice(val) {
  if (isNaN(val)) return "";
  if (val >= 100) return val.toFixed(2);
  if (val >= 1) return val.toFixed(4);
  return val.toFixed(5);
}

var lastPrices = {};

function applyLivePrice(sym, newPrice) {
  var clean = sym.toUpperCase();
  var candidates = [clean, clean + "USDT", clean.replace("USDT", "")];
  var cells = document.querySelectorAll("td.price-cell[data-sym-clean]");
  cells.forEach(function(cell) {
    var cSym = (cell.getAttribute("data-sym-clean") || "").toUpperCase();
    if (candidates.indexOf(cSym) !== -1 || candidates.indexOf(cSym + "USDT") !== -1) {
      var oldPrice = lastPrices[cSym];
      if (oldPrice !== undefined && oldPrice !== newPrice) {
        cell.classList.remove("price-up", "price-down");
        var row = cell.closest("tr");
        var symCell = row ? row.querySelector(".sym-cell") : null;
        if (symCell) symCell.classList.remove("price-up", "price-down");
        
        void cell.offsetWidth;
        var dirClass = (newPrice > oldPrice) ? "price-up" : "price-down";
        cell.classList.add(dirClass);
        if (symCell) symCell.classList.add(dirClass);
        
        setTimeout(function() {
          cell.classList.remove("price-up", "price-down");
          if (symCell) symCell.classList.remove("price-up", "price-down");
        }, 1200);
      }
      lastPrices[cSym] = newPrice;
      cell.textContent = formatLivePrice(newPrice);
    }
  });
}

function updateLivePrices() {
  // 1. Fetch from Binance
  fetch("https://api.binance.com/api/v3/ticker/price")
    .then(function(res) { return res.json(); })
    .then(function(data) {
      if (Array.isArray(data)) {
        for (var i = 0; i < data.length; i++) {
          var s = data[i].symbol;
          var p = parseFloat(data[i].price);
          if (s.endsWith("USDT")) {
            var base = s.slice(0, -4);
            applyLivePrice(base, p);
          }
          applyLivePrice(s, p);
        }
      }
    })
    .catch(function(e) {});

  // 2. Fallback / supplement from Bybit
  fetch("https://api.bybit.com/v5/market/tickers?category=spot")
    .then(function(res) { return res.json(); })
    .then(function(data) {
      if (data && data.result && Array.isArray(data.result.list)) {
        var list = data.result.list;
        for (var j = 0; j < list.length; j++) {
          var s = list[j].symbol;
          var p = parseFloat(list[j].lastPrice);
          if (s.endsWith("USDT")) {
            var base = s.slice(0, -4);
            applyLivePrice(base, p);
          }
          applyLivePrice(s, p);
        }
      }
    })
    .catch(function(e) {});
}

setInterval(updateLivePrices, 3000);
window.addEventListener("DOMContentLoaded", function() {
  setTimeout(updateLivePrices, 500);
});
"""

# Replace {{ with { and }} with } if needed, but in Python f-string double curlies are required!
# In test_run_fvg.py, html is an f-string: html = f\"\"\"...\"\"\".
# So inside the f-string, JS curly brackets MUST be doubled: {{ and }}
live_js_escaped = live_js.replace("{", "{{").replace("}", "}}")

if "updateLivePrices" not in text:
    text = text.replace("</script>", live_js_escaped + "\n</script>")

with open(r'C:\Users\Blueberrien\Desktop\Crypto-Master-Workspace\AIO-FVG\test_run_fvg.py', 'w', encoding='utf-8') as f:
    f.write(text)

print("test_run_fvg.py successfully updated with Price column and live ticker websocket/polling blink!")
