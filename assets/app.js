"use strict";
const $ = (id) => document.getElementById(id),
  icon = (name) =>
    '<svg class="icon" aria-hidden="true"><use href="/assets/icons.svg#' +
    name +
    '"/></svg>',
  esc = (x) =>
    String(x)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
document
  .querySelectorAll("[data-icon]")
  .forEach((i) => (i.outerHTML = icon(i.dataset.icon)));
let token = sessionStorage.token,
  me,
  restaurants = [],
  foods = [],
  tab = "picks",
  filter = "All",
  limit = 8,
  view = "",
  busy = false,
  writing = false,
  loading = 0;
const dialog = $("drawer"),
  panel = $("panel"),
  cities = $("city").innerHTML;
function notify(text) {
  const el = $(dialog.open ? "notice" : "toast");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(el.timer);
  el.timer = setTimeout(() => (el.hidden = true), 4800);
}
async function api(path, data, method) {
  const r = await fetch(path, {
    method: method || (data ? "POST" : "GET"),
    headers: {
      ...(token ? { Authorization: "Bearer " + token } : {}),
      "Content-Type": "application/json",
    },
    body: JSON.stringify(data),
  });
  if (r.status === 401 && token) {
    sessionStorage.removeItem("token");
    location.reload();
    throw Error("Session expired");
  }
  if (!r.ok) {
    const err = await r.json().catch(() => ({}));
    throw Error(
      typeof err.detail === "string"
        ? err.detail.replace(/^Error executing tool [^:]+: /, "")
        : "Check your details and try again.",
    );
  }
  return path === "/api/chat" ? r : r.json();
}
const tool = (name, args = {}) => api("/api/tools/" + name, args);
function show(name, title, content = "") {
  view = name;
  $("panelTitle").textContent = title;
  panel.hidden = name === "chat";
  $("chat").hidden = !panel.hidden;
  panel.innerHTML = content;
  panel.scrollTop = 0;
  $("notice").hidden = true;
  if (!dialog.open) dialog.showModal();
  if (name === "chat") $("feed").scrollTop = $("feed").scrollHeight;
}
$("close").onclick = () => dialog.close();
dialog.onclick = (e) => {
  if (e.target === dialog && e.clientX < dialog.getBoundingClientRect().left)
    dialog.close();
};
dialog.onclose = () => {
  view = "";
  stopVoice();
  window.speechSynthesis?.cancel();
};
function requireAccount(fn) {
  if (me) return fn();
  auth("signup", fn);
}
function auth(mode = "login", next = () => {}) {
  const signup = mode === "signup";
  show(
    "auth",
    signup ? "Set up your profile" : "Welcome back",
    '<p class="muted">' +
      (signup
        ? "Genie uses these details to filter the menu before you order."
        : "Sign in to see your saved dishes and past orders.") +
      "</p>" +
      '<form id="authForm"><label>Email<input name="email" type="email" autocomplete="email" required></label><label>Password<input name="password" type="password" minlength="8" autocomplete="' +
      (signup ? "new-password" : "current-password") +
      '" placeholder="8 or more characters" required></label>' +
      (signup
        ? '<label>Delivery city<select name="city">' +
          cities +
          '</select></label><label>Delivery address<input name="address" placeholder="Street and locality"></label><details><summary>Coordinates for a more precise ETA</summary><label>Latitude<input name="lat" type="number" min="-90" max="90" step="any"></label><label>Longitude<input name="lng" type="number" min="-180" max="180" step="any"></label></details><label>Diet<select name="diet"><option value="veg">Vegetarian</option><option value="jain">Jain</option><option value="eggetarian">Eggetarian</option><option value="nonveg">All foods</option></select></label><label>Allergens, separated by commas<input name="allergens" placeholder="peanut, dairy, gluten"></label><label>Default budget (₹)<input name="budget" type="number" min="1" value="500" required></label>'
        : "") +
      '<button class="orange">' +
      (signup ? "Create account" : "Sign in") +
      '</button></form><button id="switch">' +
      (signup ? "Already registered? Sign in" : "Create an account") +
      '</button><button id="demo" class="dark">Try a vegetarian demo</button><small>Demo starts in ' +
      esc($("city").value) +
      " with ₹500 and no allergen exclusions. Use a personal profile for dietary restrictions.</small>",
  );
  if (signup) $("authForm").elements.city.value = $("city").value;
  $("switch").onclick = () => auth(signup ? "login" : "signup", next);
  async function enter(path, data) {
    try {
      const result = await api("/api/" + path, data);
      token = sessionStorage.token = result.token;
      await refresh();
      reset();
      await browse();
      if (dialog.open) dialog.close();
      setTimeout(
        () => Promise.resolve(next()).catch((e) => notify(e.message)),
        50,
      );
    } catch (e) {
      notify(e.message);
    }
  }
  $("demo").onclick = () =>
    enter("eval/token", { city: $("city").value, diet: "veg" });
  $("authForm").onsubmit = (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target));
    if (signup) {
      data.budget = Number(data.budget);
      data.allergens = data.allergens
        .split(",")
        .map((a) => a.trim())
        .filter(Boolean);
      for (const k of ["lat", "lng"]) if (!data[k]) delete data[k];
    }
    enter(mode, data);
  };
}
$("account").onclick = () => {
  if (!me) return auth();
  const p = me.profile;
  show(
    "profile",
    "Your profile",
    "<h3>" +
      esc(p.city) +
      "</h3><p>" +
      esc(p.address || "No street address supplied") +
      '</p><div class="note">' +
      esc(
        {
          veg: "Vegetarian",
          nonveg: "All foods",
          jain: "Jain",
          eggetarian: "Eggetarian",
        }[p.diet],
      ) +
      " · ₹" +
      p.budget +
      " default budget<br>Excluded allergens: " +
      esc(p.allergens.join(", ") || "None") +
      "</div><p>" +
      me.saved.length +
      " saved dishes · " +
      me.orders.length +
      " orders</p><small>ETA uses your coordinates or a city centre estimate. Food restrictions are based on catalogue labels. " +
      (me.live_model ? "Gemini enabled" : "Local ordering mode") +
      '</small><button id="logout" class="dark">' +
      icon("log-out") +
      " Sign out</button>",
  );
  $("logout").onclick = async () => {
    try {
      await api("/api/logout", {});
    } finally {
      sessionStorage.removeItem("token");
      location.reload();
    }
  };
};
function imageIndex(x) {
  const name = x.name.toLowerCase();
  const extra = [
    /kathi roll/,
    /dal makhani/,
    /pav bhaji|vada pav/,
    /lemon rice|jeera rice/,
    /chilli paneer/,
    /bhature/,
    /brownie/,
    /medu vada/,
    /thali|paratha/,
  ].findIndex((rule) => rule.test(name));
  if (extra >= 0) return 9 + extra;
  if (/dosa/.test(name)) return 0;
  if (/idli|vada|upma/.test(name)) return 1;
  if (/biryani|rice|khichdi/.test(name)) return 2;
  if (/salad|bowl|sprout/.test(name)) return 4;
  if (/noodle|manchurian/.test(name)) return 5;
  if (/puri|pav|chaat|dabeli|bhature/.test(name)) return 6;
  if (/jamun|brownie|chikki|malai|custard/.test(name)) return 7;
  if (/chicken|mutton|prawn|fish|crab/.test(name)) return 8;
  return 3;
}
function photo(x) {
  const index = imageIndex(x),
    n = index % 9;
  return (
    '<div aria-hidden="true" class="photo ' +
    (index >= 9 ? "extra" : "") +
    '" style="--x:' +
    (n % 3) * 50 +
    "%;--y:" +
    Math.floor(n / 3) * 50 +
    '%"></div>'
  );
}
function veg(x) {
  return (
    '<span title="' + x.veg_type + '" class="veg ' + x.veg_type + '"></span>'
  );
}
function row(x, buttons = "") {
  return (
    '<div class="row line">' +
    photo(x) +
    '<div class="spacer"><strong>' +
    veg(x) +
    esc(x.name) +
    "</strong><small>₹" +
    x.price +
    " · " +
    x.eta +
    " min</small></div>" +
    buttons +
    "</div>"
  );
}
const addButton = (x) =>
  '<button data-add="' +
  x.id +
  '" aria-label="Add ' +
  esc(x.name) +
  '">' +
  icon("plus") +
  "</button>";
function card(x, restaurant) {
  const f = me?.saved.includes(x.id),
    pic = restaurant ? x.matches[0] : x;
  return (
    '<article class="card"><div class="picture">' +
    photo(pic) +
    '<span class="rate">' +
    icon("star") +
    x.rating.toFixed(1) +
    "</span>" +
    (restaurant
      ? ""
      : '<button class="fav ' +
        (f ? "on" : "") +
        '" data-save="' +
        x.id +
        '" aria-pressed="' +
        !!f +
        '" aria-label="Save ' +
        esc(x.name) +
        '">' +
        icon("heart") +
        '</button><div class="add">' +
        addButton(x) +
        "</div>") +
    '</div><button class="open" data-open="' +
    x.id +
    '"><h3>' +
    (restaurant ? "" : veg(x)) +
    esc(x.name) +
    '</h3><div class="meta">' +
    (restaurant
      ? esc(x.cuisine) + " · " + x.matches.length + " dishes"
      : esc(x.restaurant)) +
    '</div><div class="meta"><b class="price">' +
    (restaurant
      ? "From ₹" + Math.min(...x.matches.map((d) => d.price))
      : "₹" + x.price) +
    "</b> · " +
    icon("clock-3") +
    (restaurant ? Math.min(...x.matches.map((d) => d.eta)) : x.eta) +
    " min</div></button></article>"
  );
}
function reset() {
  limit = 8;
  filter = "All";
  $("search").value = "";
  $("sort").selectedIndex = 0;
}
async function browse() {
  const seq = ++loading;
  try {
    const data = me
      ? await tool("search_restaurants")
      : await api("/browse?city=" + encodeURIComponent($("city").value));
    if (seq !== loading) return;
    restaurants = data.restaurants;
    foods = restaurants.flatMap((r) =>
      r.matches.map((d) => ({ ...d, cuisine: r.cuisine })),
    );
    render();
  } catch (e) {
    $("grid").textContent = "Unable to load the catalogue. Refresh to retry.";
    notify(e.message);
  }
}
function render() {
  const budget = me?.profile.budget || 300,
    filters = [
      "All",
      "Veg only",
      "Under ₹" + budget,
      "Under 30 min",
      "Spicy",
      ...new Set(foods.map((x) => x.cuisine)),
    ];
  $("filters").innerHTML = filters
    .map(
      (x, i) =>
        '<button data-filter="' +
        esc(x) +
        '" class="' +
        (x === filter ? "selected" : "") +
        '">' +
        (["", "leaf", "", "clock-3", "flame"][i]
          ? icon(["", "leaf", "", "clock-3", "flame"][i])
          : "") +
        esc(x) +
        "</button>",
    )
    .join("");
  for (const key of ["picks", "venues", "saved"])
    $(key).classList.toggle("active", key === tab);
  const q = $("search").value.trim().toLowerCase(),
    venue = tab === "venues";
  let list = foods.filter(
    (x) =>
      (tab !== "saved" || me?.saved.includes(x.id)) &&
      [x.name, x.restaurant, x.cuisine].some((t) =>
        t.toLowerCase().includes(q),
      ) &&
      (filter === "All" ||
        filter === x.cuisine ||
        (filter === "Veg only" && x.veg_type === "veg") ||
        (filter === filters[2] && x.price < budget) ||
        (filter === "Under 30 min" && x.eta < 30) ||
        (filter === "Spicy" && x.spice_level >= 4)),
  );
  const previous = new Set(
    me?.orders
      .filter((o) => o.status !== "CANCELLED")
      .flatMap((o) => o.items.map((x) => x.id)),
  );
  const hour = new Date().getHours(),
    daypart =
      hour < 11
        ? [0, 1]
        : hour < 16
          ? [2, 3, 4, 10, 17]
          : hour < 19
            ? [6, 7, 11, 15]
            : [3, 5, 8, 9, 13];
  const score = (x) =>
    x.rating +
    (daypart.includes(imageIndex(x)) ? 0.35 : 0) +
    (me && x.price <= budget ? 0.5 : 0) +
    (me?.saved.includes(x.id) ? 2 : 0) +
    (previous.has(x.id) ? 1 : 0);
  list.sort(
    [
      (a, b) => score(b) - score(a),
      (a, b) => a.price - b.price,
      (a, b) => a.eta - b.eta,
      (a, b) => b.rating - a.rating,
    ][$("sort").selectedIndex],
  );
  if (venue) {
    const grouped = new Map();
    for (const x of list) {
      if (!grouped.has(x.restaurant_id))
        grouped.set(x.restaurant_id, {
          ...restaurants.find((r) => r.id === x.restaurant_id),
          matches: [],
        });
      grouped.get(x.restaurant_id).matches.push(x);
    }
    list = [...grouped.values()];
  } else if (!$("sort").selectedIndex) {
    const used = new Set(),
      unique = [],
      rest = [];
    for (const x of list) {
      const n = imageIndex(x);
      (used.has(n) ? rest : unique).push(x);
      used.add(n);
    }
    list = unique.concat(rest);
  }
  $("heading").textContent = venue
    ? "Open near you"
    : tab === "saved"
      ? "Saved dishes"
      : q
        ? "Search results"
        : me
          ? "Picked for you"
          : "Top picks near you";
  $("grid").innerHTML =
    list
      .slice(0, limit)
      .map((x) => card(x, venue))
      .join("") ||
    '<p class="empty">Nothing here yet. Try a different filter or save a dish with the heart.</p>';
  $("more").hidden = limit >= list.length;
}
$("city").onchange = () => {
  reset();
  browse();
};
$("more").onclick = () => {
  limit += 8;
  render();
};
$("sort").onchange = $("search").oninput = () => {
  limit = 8;
  render();
};
for (const key of ["picks", "venues", "saved"])
  $(key).onclick = () => {
    const open = () => {
      tab = key;
      reset();
      render();
    };
    key === "saved" ? requireAccount(open) : open();
  };
function detail(id) {
  const r = restaurants.find((x) => x.id === id);
  if (r)
    return show(
      "menu",
      r.name,
      "<p>" +
        esc(r.cuisine) +
        " · ★ " +
        r.rating +
        " · " +
        r.matches.length +
        " dishes</p>" +
        r.matches.map((x) => row(x, addButton(x))).join(""),
    );
  const x = foods.find((d) => d.id === id);
  if (!x) return notify("Unavailable for this profile.");
  show(
    "dish",
    x.name,
    photo(x) +
      '<button data-open="' +
      x.restaurant_id +
      '">' +
      icon("store") +
      esc(x.restaurant) +
      icon("chevron-right") +
      "</button><p>" +
      veg(x) +
      x.veg_type +
      " · " +
      x.eta +
      " min · ★ " +
      x.rating +
      " · Spice " +
      x.spice_level +
      "/5</p><p>Listed allergens: " +
      esc(x.allergens.join(", ") || "None listed") +
      '</p><small>Illustrative image. Labels cannot guarantee absence of allergens.</small><button class="orange" data-add="' +
      id +
      '">Add to cart · ₹' +
      x.price +
      "</button>",
  );
}
function cartPanel() {
  if (!me) return requireAccount(cartPanel);
  const c = me.cart;
  show(
    "cart",
    "Your cart",
    c.items.length
      ? "<h3>" +
          esc(c.items[0].restaurant) +
          "</h3>" +
          c.items
            .map((x) =>
              row(
                x,
                '<button aria-label="Decrease ' +
                  esc(x.name) +
                  '" data-set="' +
                  x.id +
                  '" data-n="' +
                  (x.quantity - 1) +
                  '">' +
                  icon("minus") +
                  "</button><b>" +
                  x.quantity +
                  '</b><button aria-label="Increase ' +
                  esc(x.name) +
                  '" data-set="' +
                  x.id +
                  '" data-n="' +
                  (x.quantity + 1) +
                  '">' +
                  icon("plus") +
                  "</button>",
              ),
            )
            .join("") +
          '<div class="row"><strong>Total</strong><div class="spacer"></div><h2>₹' +
          c.total +
          "</h2></div><p>Estimated delivery · " +
          c.eta +
          " min</p><p>" +
          (c.total > me.budget
            ? "Above your ₹" + me.budget + " budget. "
            : "") +
          (c.total > 2000 ? "Two confirmations required." : "") +
          '</p><button class="orange" data-ask="review">Review with Genie ' +
          icon("arrow-right") +
          "</button><button data-back>Keep browsing</button>"
      : '<p>Choose a dish or tell Genie what you’re in the mood for.</p><button class="dark" data-back>Browse dishes</button>',
  );
}
$("bag").onclick = $("miniCart").onclick = cartPanel;
async function update(id, n) {
  if (writing || busy) return notify("Wait for the current request to finish.");
  if (!foods.some((x) => x.id === id) && n == null)
    return notify("This dish isn’t available for your profile. Try another.");
  writing = true;
  try {
    const c = await tool(
      "add_to_cart",
      n == null ? { dish_id: id } : { dish_id: id, quantity: n, mode: "set" },
    );
    $("choices").replaceChildren();
    if (!c.items.length) me.budget = me.profile.budget;
    syncCart(c);
    cartPanel();
  } catch (e) {
    notify(e.message);
  } finally {
    writing = false;
  }
}
function syncCart(c) {
  me.cart = c;
  const n = c.items.reduce((a, x) => a + x.quantity, 0);
  $("count").textContent = n;
  $("miniCart").textContent = "Cart (" + n + ")";
}
const stages = [
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
  ],
  labels = ["Placed", "Accepted", "Preparing", "Out for delivery", "Delivered"];
const label = (o) => labels[stages.indexOf(o.status)] || "Cancelled";
const active = (o) => stages.slice(0, 4).includes(o.status);
function orderPanel() {
  if (!me) return requireAccount(orderPanel);
  const html = me.orders
    .map(
      (o) =>
        '<article class="order"><h3>' +
        esc(o.items[0].restaurant) +
        " · ₹" +
        o.total +
        "</h3><small>#" +
        o.order_id +
        " · " +
        new Date(o.created * 1000).toLocaleString() +
        "</small><p>" +
        o.items.map((x) => x.quantity + " × " + esc(x.name)).join(", ") +
        "</p>" +
        (active(o)
          ? labels
              .map(
                (x, i) =>
                  '<div class="step ' +
                  (i <= stages.indexOf(o.status) ? "done" : "") +
                  '">' +
                  x +
                  "</div>",
              )
              .join("")
          : "<strong>" + label(o) + "</strong>") +
        (stages.slice(0, 3).includes(o.status)
          ? '<button data-cancel="' + o.order_id + '">Cancel order</button>'
          : "") +
        "</article>",
    )
    .join("");
  show(
    "orders",
    "Your orders",
    '<p class="muted">Demo delivery · Stages advance every 30 seconds.</p>' +
      (me.orders.some((o) => o.status !== "CANCELLED")
        ? '<button class="dark" data-ask="my usual">' +
          icon("rotate-ccw") +
          " Repeat last meal</button>"
        : "") +
      (html || "<p>No orders yet.</p>"),
  );
}
$("tracking").onclick = $("orders").onclick = orderPanel;
let streaming = false,
  watchdog;
function syncOrders(orders, announce = true) {
  if (announce)
    for (const o of orders) {
      const old = me.orders.find((x) => x.order_id === o.order_id);
      if (old && old.status !== o.status) {
        const msg = o.items[0].restaurant + " · " + label(o);
        bubble(msg, "delivery");
        if (view !== "chat") notify(msg);
      }
    }
  me.orders = orders;
  const o = orders.find(active);
  $("tracking").hidden = !o;
  if (o)
    $("tracking").innerHTML =
      icon("bike") +
      esc(o.items[0].restaurant) +
      " · " +
      label(o) +
      " · Track order " +
      icon("chevron-right");
  if (view === "orders") orderPanel();
  if (o && !streaming) watch();
}
async function watch() {
  streaming = true;
  clearTimeout(watchdog);
  try {
    const r = await fetch("/api/orders/events", {
      headers: { Authorization: "Bearer " + token },
    });
    if (!r.ok) throw Error("Stream unavailable");
    let pending = "";
    for await (const piece of r.body.pipeThrough(new TextDecoderStream())) {
      pending += piece;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines)
        if (line.startsWith("data: ")) syncOrders(JSON.parse(line.slice(6)));
    }
  } catch {
    notify("Reconnecting to delivery updates…");
  } finally {
    streaming = false;
    if (me.orders.some(active))
      watchdog = setTimeout(() => refresh().catch(() => watch()), 4500);
  }
}
async function refresh() {
  const data = await api("/api/me"),
    old = me?.orders;
  me = { ...data, orders: old || [] };
  $("accountLabel").textContent = "Profile";
  $("city").value = me.profile.city;
  $("city").disabled = true;
  syncCart(data.cart);
  syncOrders(data.orders, !!old);
}
function bubble(text, cls = "") {
  const el = document.createElement(cls === "trace" ? "small" : "div");
  el.textContent = text;
  el.className = cls;
  $("feed").append(el);
  $("feed").scrollTop = $("feed").scrollHeight;
  return el;
}
function openChat() {
  if (!me) return requireAccount(openChat);
  show("chat", "Twiggy Genie");
  if (!$("feed").children.length)
    bubble(
      "What would you like in " +
        me.profile.city +
        "? I’ll check your profile and show the order before checkout.",
    );
}
$("chatToggle").onclick = openChat;
function action(title, msg) {
  const b = document.createElement("button");
  b.textContent = title;
  b.dataset.ask = msg;
  $("choices").append(b);
}
async function ask(text) {
  text = text.trim();
  if (!me) return requireAccount(() => ask(text));
  if (!text) {
    openChat();
    return;
  }
  if (busy || writing) return notify("Please wait for the current request.");
  stopVoice();
  window.speechSynthesis?.cancel();
  openChat();
  busy = true;
  $("choices").replaceChildren();
  $("reply").value = "";
  $("prompt").value = "";
  bubble(text, "user");
  const progress = bubble("Checking…", "trace");
  try {
    const response = await api("/api/chat", { text });
    let pending = "",
      answer,
      final,
      offer,
      checkout,
      model,
      tools = [];
    for await (const chunk of response.body.pipeThrough(
      new TextDecoderStream(),
    )) {
      pending += chunk;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        const ev = JSON.parse(line);
        if (ev.checkout) checkout = ev.checkout;
        if (ev.model) model = ev.model + " · " + ev.status;
        if (ev.tool) tools.push(ev.tool);
        if (ev.alternatives || ev.minimum_total) offer = ev;
        if (ev.delta) {
          answer ??= bubble("");
          answer.textContent += ev.delta;
        }
        if (ev.reply) final = ev.reply;
        progress.textContent = [model, ...tools].filter(Boolean).join(" → ");
        $("feed").scrollTop = $("feed").scrollHeight;
      }
    }
    if (!final)
      throw Error("Incomplete reply. Review the cart before retrying.");
    if (offer) {
      if (offer.alternatives)
        offer.alternatives.forEach((x, i) =>
          action(
            "Option " + (i + 1) + " · ₹" + x.price * offer.quantity,
            "option " + (i + 1),
          ),
        );
      else
        action(
          "Show dishes up to ₹" + offer.minimum_total,
          "budget ₹" + offer.minimum_total,
        );
      action("Skip", "no");
    } else if (checkout === "review" || checkout === "again") {
      action(
        checkout === "again" ? "Confirm again" : "Yes, place order",
        "yes",
      );
      action("No", "no");
    } else if (checkout === "placed") {
      const b = document.createElement("button");
      b.textContent = "Track order";
      b.onclick = orderPanel;
      $("choices").append(b);
    }
    if (readAloud && view === "chat") speak(final);
    await refresh();
    render();
  } catch (e) {
    bubble(e.message);
    await refresh().catch(() => {});
  } finally {
    busy = false;
    progress.textContent =
      progress.textContent === "Checking…" ? "" : progress.textContent;
  }
}
for (const [form, input] of [
  ["heroForm", "prompt"],
  ["send", "reply"],
])
  $(form).onsubmit = (e) => {
    e.preventDefault();
    ask($(input).value);
  };
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) {
    const picture = e.target.closest(".card .photo");
    if (picture)
      detail(picture.closest(".card").querySelector(".open").dataset.open);
    return;
  }
  const d = b.dataset;
  try {
    if (d.filter) {
      filter = d.filter;
      limit = 8;
      render();
    }
    if (d.open) detail(d.open);
    if (d.add) requireAccount(() => update(d.add));
    if (d.set) await update(d.set, Number(d.n));
    if (d.ask) await ask(d.ask);
    if (d.back !== undefined) dialog.close();
    if (d.save)
      await requireAccount(async () => {
        const result = await api(
          "/api/saved/" + d.save + "?saved=" + !me.saved.includes(d.save),
          undefined,
          "PUT",
        );
        me.saved = result.saved;
        render();
        notify(
          me.saved.includes(d.save)
            ? "Saved to your profile"
            : "Removed from saved",
        );
      });
    if (d.cancel && confirm("Cancel this simulated order?")) {
      await tool("cancel_order", { order_id: d.cancel });
      await refresh();
      render();
    }
  } catch (err) {
    notify(err.message);
  }
});
let recognition,
  readAloud = false;
function stopVoice() {
  if (recognition) {
    recognition.abort();
    recognition = null;
  }
  document
    .querySelectorAll(".mic")
    .forEach((b) => b.classList.remove("listening"));
}
function speak(text) {
  const u = new SpeechSynthesisUtterance(text);
  u.lang = $("language").value;
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(u);
}
$("read").onclick = () => {
  if (!window.speechSynthesis)
    return notify("Speech output unavailable in this browser.");
  readAloud = !readAloud;
  $("read").innerHTML =
    icon(readAloud ? "volume-2" : "volume-x") +
    (readAloud ? "Read aloud on" : "Read aloud off");
  if (readAloud) speak("Voice replies enabled");
  else speechSynthesis.cancel();
};
document.querySelectorAll(".mic").forEach(
  (btn) =>
    (btn.onclick = () => {
      if (recognition) {
        stopVoice();
        return;
      }
      const Speech = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!Speech)
        return notify(
          "Voice input unavailable. Try Chrome over HTTPS or type your request.",
        );
      if (!window.isSecureContext)
        return notify("Voice input needs HTTPS or localhost.");
      window.speechSynthesis?.cancel();
      const input = btn.closest("form").querySelector("input"),
        r = (recognition = new Speech());
      r.lang = $("language").value;
      r.interimResults = false;
      r.continuous = false;
      btn.classList.add("listening");
      notify("Listening… tap the microphone to stop.");
      r.onresult = (e) => {
        if (r !== recognition) return;
        input.value = e.results[0][0].transcript;
        input.focus();
        notify("Review your words before sending.");
      };
      r.onerror = (e) => {
        if (r === recognition && e.error !== "aborted")
          notify(
            "Voice input: " +
              e.error +
              ". Check microphone access or type instead.",
          );
      };
      r.onend = () => {
        if (recognition === r) recognition = null;
        btn.classList.remove("listening");
      };
      try {
        r.start();
      } catch {
        stopVoice();
        notify("Unable to start the microphone.");
      }
    }),
);
(async () => {
  if (token) await refresh();
  await browse();
})().catch((e) => notify(e.message));
