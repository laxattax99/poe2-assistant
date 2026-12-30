// PoE2 dashboard page. Plain JavaScript, no build step. All text goes in with textContent.
(function () {
  "use strict";

  var state = null;
  var prices = null;
  var tab = "leveling";

  function $(id) { return document.getElementById(id); }

  function el(tag, props, children) {
    var node = document.createElement(tag);
    Object.keys(props || {}).forEach(function (key) {
      var value = props[key];
      if (value === undefined || value === null || value === false) return;
      if (key === "text") node.textContent = value;
      else if (key === "checked" || key === "disabled" || key === "value" || key === "onclick" || key === "onchange") node[key] = value;
      else if (key === "target" || key === "href" || key === "rel" || key === "type" || key === "min" || key === "max" || key === "step" || key === "className") {
        node.setAttribute(key === "className" ? "class" : key, value);
      } else node.setAttribute(key, value === true ? "" : value);
    });
    [].concat(children === undefined ? [] : children).forEach(function (child) {
      if (child === null || child === undefined || child === false) return;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    });
    return node;
  }

  function cell(children, className) {
    return el("td", { className: className }, children);
  }

  function emptyRow(columns, text) {
    return el("tr", {}, [el("td", { className: "empty", colspan: columns, text: text })]);
  }

  function amountText(value) {
    return value === null || value === undefined ? "unknown" : String(value);
  }

  function setStatus(message, isError) {
    var node = $("status");
    node.textContent = message || "";
    node.className = isError ? "status error" : "status";
  }

  function request(method, url, body) {
    var options = { method: method, headers: {} };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    return fetch(url, options).then(function (response) {
      return response.json().then(function (data) {
        if (!response.ok) throw new Error(data.error || ("HTTP " + response.status));
        return data;
      });
    });
  }

  function commitText(status) {
    if (status === "committed") return "Saved. Committed to local/.";
    if (status === "no change") return "No change.";
    return "Saved. " + status + ".";
  }

  // Every change goes through here: the server writes the Character or store, then sends the new state back.
  function act(url, body) {
    return request("POST", url, body).then(function (data) {
      state = data;
      render();
      setStatus(commitText(data.commit));
      if (tab === "prices") loadPrices();
    }).catch(function (err) {
      setStatus(err.message, true);
      loadAll();
    });
  }

  function loadAll() {
    return request("GET", "/api/state").then(function (data) {
      state = data;
      render();
    }).catch(function (err) {
      setStatus(err.message, true);
    });
  }

  function loadPrices() {
    return request("GET", "/api/prices").then(function (data) {
      prices = data;
      renderPrices();
    }).catch(function (err) {
      setStatus(err.message, true);
    });
  }

  // ---------------------------------------------------------------- render

  function render() {
    var character = state.character;
    $("notice").textContent = state.message || "";
    $("notice").hidden = !state.message;
    $("workspace").hidden = !character;
    if (!character) {
      $("character-line").textContent = "";
      return;
    }
    $("character-line").textContent = character.name + " · level " + amountText(character.level) +
      " · league " + amountText(character.league) + " · Build Guide " +
      (character.build_guide ? "saved" : "none");
    renderLeveling();
    renderTrade();
    renderCurrencyForm();
  }

  function renderLeveling() {
    var character = state.character;
    var stage = state.stage || {};
    var level = $("level");
    if (document.activeElement !== level) {
      level.value = character.level === null ? "" : character.level;
    }
    $("stage-line").textContent = stage.current
      ? "Stage: " + stage.current.label + " (from level " + stage.current.from_level + ")"
      : "Stage: not set";
    $("next-line").textContent = stage.next
      ? "Next stage: " + stage.next.label + " (from level " + stage.next.from_level + ")."
      : (stage.current ? "This is the last stage in the guide." : "");
    var message = $("leveling-message");
    message.textContent = state.leveling_message || "";
    message.hidden = !state.leveling_message;

    var rows = $("stage-rows");
    rows.textContent = "";
    if (!state.rows.length) rows.appendChild(emptyRow(4, "No gems for this stage."));
    state.rows.forEach(function (skill) {
      rows.appendChild(gemRow(skill, "skill", "-"));
      skill.supports.forEach(function (support) {
        rows.appendChild(gemRow(support, "support", skill.name));
      });
    });

    var ahead = $("lookahead-rows");
    ahead.textContent = "";
    if (!state.lookahead.length) ahead.appendChild(emptyRow(3, "Nothing to show for the next stage."));
    state.lookahead.forEach(function (skill) {
      ahead.appendChild(el("tr", {}, [
        cell(skill.name), cell("skill"), cell(skill.owned ? "yes" : "no")
      ]));
      skill.supports.forEach(function (support) {
        ahead.appendChild(el("tr", { className: "support" }, [
          cell(support.name), cell("support"), cell(support.owned ? "yes" : "no")
        ]));
      });
    });

    var others = $("other-rows");
    others.textContent = "";
    if (!state.other_gems.length) others.appendChild(emptyRow(5, "No other gems."));
    state.other_gems.forEach(function (gem) {
      others.appendChild(gemLine(gem.name, gem.kind, gem.under || "-", gem.level, true, true));
    });
  }

  // A gem row. The tick and the level box save to the Character at once.
  // Unticking removes the gem from the Character. Ticking adds it with the level in the box.
  function gemLine(name, kind, under, level, owned, showUnder) {
    var saved = function (slotted, value) {
      act("/api/gem", {
        name: name, kind: kind, under: under === "-" ? "" : under,
        slotted: slotted, level: value === "" ? null : Number(value)
      });
    };
    var box = el("input", {
      type: "number", min: 1, max: 40, value: level === null || level === undefined ? "" : level,
      disabled: !owned,
      onchange: function (event) { saved(true, event.target.value); }
    });
    var tick = el("input", {
      type: "checkbox", checked: owned,
      onchange: function (event) { saved(event.target.checked, box.value); }
    });
    return el("tr", {}, [].concat(
      [cell([tick]), cell(name), cell(kind)],
      showUnder ? [cell(under)] : [],
      [cell([box])]
    ));
  }

  function gemRow(gem, kind, under) {
    var line = gemLine(gem.name, kind, under || "-", gem.level, gem.owned, false);
    if (kind === "support") line.className = "support";
    return line;
  }

  function renderTrade() {
    var rows = $("search-rows");
    rows.textContent = "";
    var searches = state.searches || [];
    if (!searches.length) rows.appendChild(emptyRow(5, "No saved searches yet. Ask the assistant to build a trade search."));
    searches.forEach(function (search) {
      var link = search.openable
        ? el("a", { href: search.link, target: "_blank", rel: "noopener noreferrer", text: "Open" })
        : el("span", { text: "Link not valid" });
      var remove = el("button", {
        type: "button", text: "Delete",
        onclick: function () { act("/api/trade/remove", { id: search.id }); }
      });
      rows.appendChild(el("tr", {}, [
        cell(search.name), cell(search.created), cell(search.summary), cell([link]), cell([remove])
      ]));
    });
  }

  function renderCurrencyForm() {
    var currency = state.character.currency || {};
    ["divine", "exalted", "chaos"].forEach(function (name) {
      var input = $("cur-" + name);
      if (document.activeElement !== input) {
        input.value = currency[name] === null || currency[name] === undefined ? "" : currency[name];
      }
    });
  }

  function currencyValue(name) {
    var text = $("cur-" + name).value;
    return text === "" ? null : Number(text);
  }

  function saveCurrency() {
    act("/api/character/currency", {
      divine: currencyValue("divine"), exalted: currencyValue("exalted"), chaos: currencyValue("chaos")
    });
  }

  function renderPrices() {
    if (!prices) return;
    var rates = prices.rates;
    $("rates-line").textContent = rates
      ? "Rates: 1 divine = " + rates.exalted + " exalted = " + rates.chaos + " chaos. Age: " + rates.age + "."
      : "No rates cached. Press Refresh prices.";
    $("league-line").textContent = "League: " + amountText(prices.league) + ".";
    var note = $("prices-note");
    note.textContent = prices.message || "";
    note.hidden = !prices.message;

    var rows = $("watch-rows");
    rows.textContent = "";
    if (!prices.items.length) rows.appendChild(emptyRow(7, "Nothing on the watchlist yet. The assistant adds items."));
    prices.items.forEach(function (item) {
      rows.appendChild(priceRow(item));
    });
  }

  function priceRow(item) {
    var values = item.values || {};
    var name = item.matched && item.matched !== item.name ? item.name + " (" + item.matched + ")" : item.name;
    var notes = [];
    if (item.note) notes.push(item.note);
    if (item.thin) notes.push("Low confidence: " + item.thin + ".");
    if (item.stale) notes.push("Warning: data is older than 1 day.");
    if (item.fetch_error) notes.push("Fetch failed: " + item.fetch_error + ". Showing cached data.");
    var affordable = item.affordable === null || item.affordable === undefined ? "-"
      : item.affordable ? "yes" : "no";
    var affordableCell = el("td", { className: item.affordable === true ? "affordable-yes" : item.affordable === false ? "affordable-no" : "" },
      [affordable]);
    var remove = el("button", {
      type: "button", text: "Remove",
      onclick: function () {
        request("POST", "/api/watchlist/remove", { name: item.name }).then(function (data) {
          state = data;
          render();
          setStatus(commitText(data.commit));
          loadPrices();
        }).catch(function (err) { setStatus(err.message, true); });
      }
    });
    return el("tr", {}, [
      cell([name, notes.length ? el("div", { className: "muted", text: notes.join(" ") }) : null]),
      cell(values.divine === undefined ? "-" : values.divine.toFixed(4)),
      cell(values.exalted === undefined ? "-" : values.exalted.toFixed(2)),
      cell(values.chaos === undefined ? "-" : values.chaos.toFixed(2)),
      cell(item.age || "-"),
      affordableCell,
      cell([remove])
    ]);
  }

  // ---------------------------------------------------------------- wiring

  function showTab(name) {
    tab = name;
    document.querySelectorAll("[data-tab]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(button.getAttribute("data-tab") === name));
    });
    document.querySelectorAll("[data-panel]").forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-panel") !== name;
    });
    // Catch up with the agent's changes on every tab switch.
    loadAll().then(function () { if (name === "prices") return loadPrices(); });
  }

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-tab]").forEach(function (button) {
      button.addEventListener("click", function () { showTab(button.getAttribute("data-tab")); });
    });
    $("level").addEventListener("change", function (event) {
      var value = event.target.value;
      act("/api/character/level", { level: value === "" ? null : Number(value) });
    });
    ["divine", "exalted", "chaos"].forEach(function (name) {
      $("cur-" + name).addEventListener("change", saveCurrency);
    });
    $("refresh-prices").addEventListener("click", function () {
      setStatus("Fetching prices from poe.ninja...");
      request("POST", "/api/prices/refresh", {}).then(function (data) {
        prices = data;
        renderPrices();
        setStatus("Prices refreshed.");
      }).catch(function (err) { setStatus(err.message, true); });
    });
    showTab("leveling");
  });
})();
