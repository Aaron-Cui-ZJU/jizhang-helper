(function () {
  "use strict";

  var CMD_LABELS = {
    all: "一键处理",
    fetch: "解析账单",
    learn: "训练模型",
    classify: "生成建议",
    export: "导出 Excel",
    sync: "同步分类",
    sync_dry: "预览同步"
  };

  var state = {
    data: null,
    bills: [],
    current: null,
    usage: [],
    view: "idle",
    busy: false,
    busySnapshot: [],
    busyActive: null,
    busyActiveHtml: ""
  };

  var els = {};

  function $(id) {
    return document.getElementById(id);
  }

  function cacheElements() {
    els.refresh = $("btn-refresh");
    els.btnTheme = $("btn-theme");
    els.chipPending = $("chip-pending");
    els.chipDone = $("chip-done");
    els.chipSkipped = $("chip-skipped");
    els.chipMonths = $("chip-months");
    els.chipInbox = $("chip-inbox");

    els.pickFiles = $("btn-pick-files");
    els.fileInput = $("file-input");
    els.monthFilter = $("month-filter");
    els.monthHint = $("month-hint");
    els.exportList = $("export-list");
    els.btnOpenFolder = $("btn-open-folder");
    els.btnStart = $("btn-start");
    els.btnAcceptAll = $("btn-accept-all");
    els.btnClearPending = $("btn-clear-pending");
    els.btnShutdown = $("btn-shutdown");

    els.viewIdle = $("view-idle");
    els.viewConfirm = $("view-confirm");
    els.viewDone = $("view-done");

    els.idleSummary = $("idle-summary");
    els.idleSummaryText = $("idle-summary-text");
    els.idleEmpty = $("idle-empty");
    els.btnStartBig = $("btn-start-big");

    els.progressCurrent = $("progress-current");
    els.progressTotal = $("progress-total");
    els.progressSub = $("progress-sub");
    els.progressTrack = $("progress-track");
    els.progressBar = $("progress-bar");

    els.billTime = $("bill-time");
    els.billMonth = $("bill-month");
    els.billType = $("bill-type");
    els.billAmount = $("bill-amount");
    els.billMerchant = $("bill-merchant");
    els.billDesc = $("bill-desc");
    els.billPay = $("bill-pay");
    els.billSource = $("bill-source");
    els.suggestBox = $("suggest-box");
    els.suggestText = $("suggest-text");
    els.suggestConfidence = $("suggest-confidence");
    els.suggestReason = $("suggest-reason");
    els.btnAccept = $("btn-accept");

    els.usageChips = $("usage-chips");
    els.selCategory = $("sel-category");
    els.selSubcategory = $("sel-subcategory");
    els.selAccount = $("sel-account");
    els.btnConfirmManual = $("btn-confirm-manual");

    els.btnSkip = $("btn-skip");
    els.btnUndo = $("btn-undo");
    els.btnAcceptRest = $("btn-accept-rest");
    els.btnPause = $("btn-pause");

    els.doneSummary = $("done-summary");
    els.btnDoneBack = $("btn-done-back");

    els.log = $("log");
    els.btnClearLog = $("btn-clear-log");
    els.toasts = $("toasts");
  }

  function bindEvents() {
    els.refresh.addEventListener("click", function () {
      refreshAll(els.refresh);
    });
    els.pickFiles.addEventListener("click", function () {
      if (!state.busy) {
        els.fileInput.click();
      }
    });
    els.fileInput.addEventListener("change", onFilesSelected);
    els.monthFilter.addEventListener("input", updateMonthHint);
    els.btnTheme.addEventListener("click", toggleTheme);

    els.btnStart.addEventListener("click", function () {
      startConfirm(els.btnStart);
    });
    els.btnAcceptAll.addEventListener("click", function () {
      acceptRest(els.btnAcceptAll);
    });
    els.btnClearPending.addEventListener("click", clearPending);
    els.btnShutdown.addEventListener("click", shutdownServer);
    els.btnStartBig.addEventListener("click", function () {
      startConfirm(els.btnStartBig);
    });
    els.btnAccept.addEventListener("click", acceptSuggestion);
    els.btnConfirmManual.addEventListener("click", confirmManual);
    els.btnSkip.addEventListener("click", skipBill);
    els.btnUndo.addEventListener("click", undoBill);
    els.btnAcceptRest.addEventListener("click", function () {
      acceptRest(els.btnAcceptRest);
    });
    els.btnPause.addEventListener("click", pauseReview);
    els.btnDoneBack.addEventListener("click", function () {
      setView("idle");
    });
    els.btnClearLog.addEventListener("click", function () {
      els.log.textContent = "";
    });
    els.btnOpenFolder.addEventListener("click", openOutputFolder);
    els.selCategory.addEventListener("change", function () {
      populateSubSelect(els.selCategory.value, null);
    });

    var commandButtons = document.querySelectorAll("[data-cmd]");
    for (var i = 0; i < commandButtons.length; i += 1) {
      (function (btn) {
        btn.addEventListener("click", function () {
          runCommand(btn.getAttribute("data-cmd"), btn);
        });
      })(commandButtons[i]);
    }

    document.addEventListener("keydown", onKeyDown);
  }

  /* ---------- Theme ---------- */

  var THEME_KEY = "jz.theme";

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme) {
    var isDark = theme === "dark";
    if (isDark) {
      document.documentElement.setAttribute("data-theme", "dark");
    } else {
      document.documentElement.removeAttribute("data-theme");
    }

    if (els.btnTheme) {
      var label = isDark ? "切换到亮色模式" : "切换到暗色模式";
      els.btnTheme.textContent = isDark ? "☀" : "☾";
      els.btnTheme.setAttribute("aria-label", label);
      els.btnTheme.title = label;
    }

    try {
      window.localStorage.setItem(THEME_KEY, isDark ? "dark" : "light");
    } catch (error) {
      /* Ignore storage access failures. */
    }
  }

  function initTheme() {
    var theme = "light";
    try {
      if (window.localStorage.getItem(THEME_KEY) === "dark") {
        theme = "dark";
      }
    } catch (error) {
      /* Ignore storage access failures. */
    }
    applyTheme(theme);
  }

  function toggleTheme() {
    applyTheme(currentTheme() === "dark" ? "light" : "dark");
  }

  /* ---------- API ---------- */

  async function api(method, path, body) {
    var options = { method: method, headers: {} };
    if (body !== undefined) {
      options.headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }

    var response;
    try {
      response = await fetch(path, options);
    } catch (error) {
      throw new Error("无法连接后端服务，请确认程序正在运行");
    }

    var text = await response.text();
    var data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch (error) {
        data = null;
      }
    }

    if (!response.ok) {
      var httpError = new Error(data && data.error ? data.error : "请求失败（HTTP " + response.status + "）");
      httpError.payload = data;
      throw httpError;
    }
    if (!data) {
      throw new Error("服务器返回的不是有效的 JSON");
    }
    if (data.ok === false) {
      var apiError = new Error(data.error || "操作失败");
      apiError.payload = data;
      throw apiError;
    }
    return data;
  }

  /* ---------- Formatting helpers ---------- */

  function num(value) {
    var n = Number(value);
    return isFinite(n) ? n : 0;
  }

  function formatAmount(value) {
    return num(value).toFixed(2);
  }

  function nowTime() {
    return new Date().toTimeString().slice(0, 8);
  }

  function splitPrediction(category, subcategory) {
    var cat = String(category || "").trim();
    var sub = String(subcategory || "").trim();
    if (cat.indexOf("/") !== -1 && !sub) {
      var pos = cat.indexOf("/");
      return { category: cat.slice(0, pos).trim(), subcategory: cat.slice(pos + 1).trim() };
    }
    return { category: cat, subcategory: sub };
  }

  function sourceLabel(bill) {
    var pay = bill && bill.pay_method ? String(bill.pay_method) : "";
    if (pay.indexOf("亲情") !== -1) {
      return "亲情付";
    }
    if (bill && bill.source === "alipay") {
      return "支付宝";
    }
    if (bill && bill.source === "wechat") {
      return "微信";
    }
    return bill && bill.source ? String(bill.source) : "未知来源";
  }

  function sourceClass(label) {
    if (label === "亲情付") {
      return "source-family";
    }
    if (label === "支付宝") {
      return "source-alipay";
    }
    if (label === "微信") {
      return "source-wechat";
    }
    return "";
  }

  function billLabel(bill) {
    var name = bill.merchant || bill.description || "未命名账单";
    return name + " ¥" + formatAmount(bill.amount);
  }

  function addOption(select, value, label) {
    var option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    select.append(option);
  }

  function setOptions(select, items, placeholder) {
    select.textContent = "";
    if (placeholder !== null && placeholder !== undefined) {
      addOption(select, "", placeholder);
    }
    for (var i = 0; i < items.length; i += 1) {
      addOption(select, items[i].value, items[i].label);
    }
  }

  /* ---------- Toast + log ---------- */

  function toast(message, type) {
    var node = document.createElement("div");
    node.className = "toast" + (type === "error" ? " is-error" : "");
    node.setAttribute("role", "status");
    node.textContent = String(message);
    els.toasts.append(node);
    window.setTimeout(function () {
      node.classList.add("is-leaving");
      window.setTimeout(function () {
        if (node.parentNode) {
          node.parentNode.removeChild(node);
        }
      }, 200);
    }, 4000);
  }

  function appendLog(name, text, isError) {
    var entry = document.createElement("div");
    entry.className = "log-entry" + (isError ? " is-error" : "");

    var head = document.createElement("div");
    head.className = "log-entry-head";

    var time = document.createElement("span");
    time.className = "log-time";
    time.textContent = nowTime();

    var tag = document.createElement("span");
    tag.className = "log-name";
    tag.textContent = String(name);

    head.append(time, tag);

    var body = document.createElement("div");
    body.className = "log-body";
    body.textContent = text === null || text === undefined ? "" : String(text);

    entry.append(head, body);
    els.log.append(entry);
    els.log.scrollTop = els.log.scrollHeight;
  }

  /* ---------- Busy state ---------- */

  function setBusy(on, activeButton, label) {
    if (on) {
      state.busy = true;
      state.busySnapshot = [];
      var controls = document.querySelectorAll('button, select, input[type="file"]');
      for (var i = 0; i < controls.length; i += 1) {
        var control = controls[i];
        state.busySnapshot.push([control, control.disabled]);
        control.disabled = true;
      }
      if (activeButton) {
        state.busyActive = activeButton;
        state.busyActiveHtml = activeButton.innerHTML;
        activeButton.innerHTML = '<span class="spinner" aria-hidden="true"></span>' + (label || "处理中…");
      }
    } else {
      for (var j = 0; j < state.busySnapshot.length; j += 1) {
        var pair = state.busySnapshot[j];
        pair[0].disabled = pair[1];
      }
      state.busySnapshot = [];
      if (state.busyActive) {
        state.busyActive.innerHTML = state.busyActiveHtml;
        state.busyActive = null;
        state.busyActiveHtml = "";
      }
      state.busy = false;
      applyConstraints();
    }
  }

  async function withBusy(actionName, activeButton, label, work) {
    if (state.busy) {
      return false;
    }
    setBusy(true, activeButton, label);
    try {
      await work();
      return true;
    } catch (error) {
      var message = error && error.message ? error.message : "操作失败";
      var payload = error && error.payload ? error.payload : null;
      var detail = message;
      if (payload && payload.log) {
        detail += "\n" + payload.log;
      }
      appendLog(actionName, detail, true);
      toast(message, "error");
      if (payload && payload.state) {
        applyState(payload.state);
      }
      return false;
    } finally {
      setBusy(false);
    }
  }

  /* ---------- State rendering ---------- */

  function applyState(nextState) {
    if (!nextState || typeof nextState !== "object") {
      return;
    }
    state.data = nextState;
    renderStatus();
    renderExports();
    if (state.view === "idle") {
      updateIdle();
    }
    applyConstraints();
  }

  function renderStatus() {
    var data = state.data || {};
    els.chipPending.textContent = String(num(data.pending));
    els.chipDone.textContent = String(num(data.done));
    els.chipSkipped.textContent = String(num(data.skipped));

    var months = Array.isArray(data.months) ? data.months : [];
    var monthsText = months.length ? months.join("，") : "—";
    els.chipMonths.textContent = monthsText;
    els.chipMonths.title = monthsText === "—" ? "没有可用月份" : monthsText;

    els.chipInbox.textContent = num(data.inbox_files) + " 个文件";
  }

  function renderExports() {
    var data = state.data || {};
    var exportsList = Array.isArray(data.exports) ? data.exports : [];
    els.exportList.textContent = "";

    if (!exportsList.length) {
      var empty = document.createElement("li");
      empty.className = "export-empty";
      empty.textContent = "还没有导出文件";
      els.exportList.append(empty);
      return;
    }

    for (var i = 0; i < exportsList.length; i += 1) {
      var item = exportsList[i];
      var row = document.createElement("li");
      row.className = "export-item";

      var name = document.createElement("span");
      name.className = "export-name";
      name.textContent = item.name || "未命名文件";
      name.title = item.name || "";

      var meta = document.createElement("span");
      meta.className = "export-meta";
      meta.textContent = item.mtime || "";

      row.append(name, meta);
      els.exportList.append(row);
    }
  }

  function updateIdle() {
    var data = state.data || {};
    var hasPipeline = !!data.pipeline_exists;
    els.idleSummary.hidden = !hasPipeline;
    els.idleEmpty.hidden = hasPipeline;
    if (hasPipeline) {
      els.idleSummaryText.textContent = "共 " + num(data.total) + " 笔，已确认 " + num(data.done) + " 笔";
    }
  }

  function setView(view) {
    state.view = view;
    els.viewIdle.hidden = view !== "idle";
    els.viewConfirm.hidden = view !== "confirm";
    els.viewDone.hidden = view !== "done";
    if (view === "idle") {
      updateIdle();
    }
    if (view === "done") {
      renderDone();
    }
    applyConstraints();
  }

  function renderDone() {
    var data = state.data || {};
    els.doneSummary.textContent =
      "共 " + num(data.total) + " 笔，已确认 " + num(data.done) + " 笔，跳过 " + num(data.skipped) + " 笔";
  }

  function applyConstraints() {
    if (state.busy) {
      return;
    }
    var data = state.data || {};
    var hasPipeline = !!data.pipeline_exists;

    els.btnStart.disabled = !hasPipeline;
    els.btnStart.title = hasPipeline ? "" : "还没有账单数据，请先导入并解析";
    els.btnStartBig.disabled = !hasPipeline;
    els.btnAcceptAll.disabled = !hasPipeline || num(data.pending) === 0;
    els.btnAcceptAll.title = els.btnAcceptAll.disabled
      ? "没有待确认的账单"
      : "接受所有有建议的账单，没有建议的保留";
    els.btnClearPending.disabled = !hasPipeline || num(data.pending) === 0;
    els.btnClearPending.title = els.btnClearPending.disabled
      ? "没有待确认的账单"
      : "删除待确认的账单，已确认的保留";

    var hasSuggestion = !!(state.current && state.current.predict);
    els.btnAccept.disabled = !hasSuggestion;
    els.btnAccept.title = hasSuggestion ? "接受建议（Enter）" : "这笔没有建议，请手动选择分类";

    els.btnSkip.disabled = !state.current;
    els.btnUndo.disabled = !state.current || num(data.done) + num(data.skipped) === 0;
    els.btnAcceptRest.disabled = !state.current || num(data.pending) === 0;
    els.btnConfirmManual.disabled = !state.current;

    // Re-apply the select dependency after a busy cycle restored stale states.
    els.selSubcategory.disabled = !els.selCategory.value;
  }

  /* ---------- Usage chips ---------- */

  function setUsage(items) {
    state.usage = Array.isArray(items) ? items.slice(0, 10) : [];
    renderUsage();
  }

  function renderUsage() {
    els.usageChips.textContent = "";

    if (!state.usage.length) {
      var empty = document.createElement("p");
      empty.className = "usage-empty";
      empty.textContent = "还没有使用记录";
      els.usageChips.append(empty);
      return;
    }

    for (var i = 0; i < state.usage.length; i += 1) {
      (function (item) {
        var labelText =
          item.label ||
          (item.category ? item.category + (item.subcategory ? " / " + item.subcategory : "") : "未命名分类");
        var count = num(item.count);

        var chip = document.createElement("button");
        chip.type = "button";
        chip.className = "usage-chip" + (item.pinned ? " is-pinned" : "");
        chip.title = labelText + "（使用 " + count + " 次）";
        chip.setAttribute(
          "aria-label",
          labelText + "，使用 " + count + " 次" + (item.pinned ? "，常驻" : "")
        );

        if (item.pinned) {
          var star = document.createElement("span");
          star.className = "usage-star";
          star.setAttribute("aria-hidden", "true");
          star.textContent = "★";
          chip.append(star);
        }

        var label = document.createElement("span");
        label.className = "usage-label";
        label.textContent = labelText;

        var badge = document.createElement("span");
        badge.className = "usage-count";
        badge.textContent = "×" + count;

        chip.append(label, badge);
        chip.addEventListener("click", function () {
          useUsageChip(item, chip);
        });
        els.usageChips.append(chip);
      })(state.usage[i]);
    }
  }

  function useUsageChip(item, chip) {
    if (state.busy || !state.current) {
      return;
    }
    if (!item.category) {
      toast("该记录缺少分类，请手动选择", "error");
      return;
    }
    var account =
      els.selAccount.value ||
      state.current.chosen_account ||
      (state.data && state.data.default_account) ||
      "";
    confirmBill(item.category, item.subcategory || "", account, chip);
  }

  /* ---------- Bill rendering ---------- */

  function updateProgress() {
    var data = state.data || {};
    var total = num(data.total);
    if (total <= 0) {
      total = Math.max(state.bills.length, 1);
    }
    var pending = num(data.pending);
    var resolved = Math.max(0, total - pending);
    var currentNo = Math.min(total, resolved + 1);
    if (currentNo < 1) {
      currentNo = 1;
    }
    var percent = total > 0 ? Math.round((resolved / total) * 100) : 0;

    els.progressCurrent.textContent = String(currentNo);
    els.progressTotal.textContent = String(total);
    els.progressSub.textContent = "已确认 " + num(data.done) + " · 跳过 " + num(data.skipped);
    els.progressBar.style.width = percent + "%";
    els.progressTrack.setAttribute("aria-valuenow", String(percent));
    els.progressTrack.setAttribute("aria-valuetext", "第 " + currentNo + " / " + total + " 笔");
  }

  function renderBill(bill) {
    state.current = bill;
    setView("confirm");
    updateProgress();

    els.billTime.textContent = bill.tx_time || "—";
    els.billMonth.textContent = bill.month || "—";

    els.billType.textContent = bill.bill_type || "—";
    els.billType.className = "tag " + (bill.bill_type === "收入" ? "tag-income" : "tag-expense");

    els.billAmount.textContent = "¥" + formatAmount(bill.amount);
    els.billAmount.classList.toggle("is-income", bill.bill_type === "收入");

    els.billMerchant.textContent = bill.merchant || "（无商家）";
    els.billMerchant.title = bill.merchant || "";
    els.billDesc.textContent = bill.description || "无说明";
    els.billDesc.title = bill.description || "";
    els.billPay.textContent = bill.pay_method || "—";

    var sourceText = sourceLabel(bill);
    els.billSource.textContent = sourceText;
    els.billSource.className = "source-badge " + sourceClass(sourceText);

    if (bill.predict) {
      var predicted = splitPrediction(bill.predict, bill.predict_sub);
      els.suggestText.textContent = predicted.category + (predicted.subcategory ? " / " + predicted.subcategory : "");
      els.suggestConfidence.textContent = Math.round(num(bill.confidence) * 100) + "%";
      els.suggestConfidence.hidden = false;
      els.suggestBox.classList.remove("no-suggestion");
    } else {
      els.suggestText.textContent = "无建议，请手动选择";
      els.suggestConfidence.hidden = true;
      els.suggestBox.classList.add("no-suggestion");
    }

    if (bill.reason) {
      els.suggestReason.textContent = "命中：" + bill.reason;
      els.suggestReason.hidden = false;
      els.suggestReason.title = bill.reason;
    } else {
      els.suggestReason.hidden = true;
      els.suggestReason.textContent = "";
      els.suggestReason.title = "";
    }

    populateCategorySelect();
    populateAccountSelect(bill);
    renderUsage();
    applyConstraints();
  }

  function populateCategorySelect() {
    var data = state.data || {};
    var categories = Array.isArray(data.categories) ? data.categories : [];
    var items = [];
    for (var i = 0; i < categories.length; i += 1) {
      items.push({ value: categories[i], label: categories[i] });
    }
    setOptions(els.selCategory, items, "请选择分类");
    els.selCategory.value = "";
    populateSubSelect("", null);
  }

  function populateSubSelect(category, preselect) {
    if (!category) {
      setOptions(els.selSubcategory, [], "先选分类");
      els.selSubcategory.disabled = true;
      return;
    }

    var data = state.data || {};
    var map = data.subcategory_map && typeof data.subcategory_map === "object" ? data.subcategory_map : {};
    var subs = Array.isArray(map[category]) ? map[category] : [];

    els.selSubcategory.disabled = false;

    if (!subs.length) {
      setOptions(els.selSubcategory, [{ value: "", label: "（无子分类）" }], null);
      els.selSubcategory.value = "";
      return;
    }

    var items = [];
    for (var i = 0; i < subs.length; i += 1) {
      items.push({ value: subs[i], label: subs[i] });
    }
    setOptions(els.selSubcategory, items, null);

    var pick = preselect && subs.indexOf(preselect) !== -1 ? preselect : subs[0];
    els.selSubcategory.value = pick;
  }

  function populateAccountSelect(bill) {
    var data = state.data || {};
    var accountMap = data.account_map && typeof data.account_map === "object" ? data.account_map : {};
    var seen = {};
    var accounts = [];

    Object.keys(accountMap).forEach(function (key) {
      var value = accountMap[key];
      if (value && !seen[value]) {
        seen[value] = true;
        accounts.push(value);
      }
    });

    if (data.default_account && !seen[data.default_account]) {
      seen[data.default_account] = true;
      accounts.push(data.default_account);
    }

    if (!accounts.length) {
      setOptions(els.selAccount, [], "（未配置账户）");
      els.selAccount.value = "";
      return;
    }

    var items = [];
    for (var i = 0; i < accounts.length; i += 1) {
      items.push({ value: accounts[i], label: accounts[i] });
    }
    setOptions(els.selAccount, items, null);

    var preferred = (bill && bill.chosen_account) || data.default_account || accounts[0];
    els.selAccount.value = accounts.indexOf(preferred) !== -1 ? preferred : accounts[0];
  }

  /* ---------- Confirm / skip / undo ---------- */

  function acceptSuggestion() {
    var bill = state.current;
    if (!bill || state.busy) {
      return;
    }
    if (!bill.predict) {
      toast("这笔没有建议，请手动选择分类", "error");
      return;
    }
    var data = state.data || {};
    var map = data.subcategory_map && typeof data.subcategory_map === "object" ? data.subcategory_map : {};
    var predicted = splitPrediction(bill.predict, bill.predict_sub);
    var subs = Array.isArray(map[predicted.category]) ? map[predicted.category] : [];
    var subcategory =
      predicted.subcategory && subs.indexOf(predicted.subcategory) !== -1
        ? predicted.subcategory
        : subs[0] || "";
    var account = els.selAccount.value || bill.chosen_account || data.default_account || "";
    confirmBill(predicted.category, subcategory, account, els.btnAccept);
  }

  function confirmManual() {
    var bill = state.current;
    if (!bill || state.busy) {
      return;
    }
    var category = els.selCategory.value;
    if (!category) {
      toast("请先选择分类", "error");
      els.selCategory.focus();
      return;
    }
    var account = els.selAccount.value;
    if (!account) {
      toast("请先选择账户", "error");
      els.selAccount.focus();
      return;
    }
    confirmBill(category, els.selSubcategory.value, account, els.btnConfirmManual);
  }

  function confirmBill(category, subcategory, account, activeButton) {
    var bill = state.current;
    if (!bill || state.busy) {
      return;
    }
    if (!category) {
      toast("请先选择分类", "error");
      return;
    }

    withBusy("确认账单", activeButton, "确认中…", async function () {
      var response = await api("POST", "/api/confirm", {
        index: bill.index,
        category: category,
        subcategory: subcategory || "",
        account: account || ""
      });
      appendLog(
        "确认账单",
        billLabel(bill) + " → " + category + (subcategory ? " / " + subcategory : "")
      );
      await advanceAfterAction(response, bill.index);
    });
  }

  function skipBill() {
    var bill = state.current;
    if (!bill || state.busy) {
      return;
    }
    withBusy("跳过账单", els.btnSkip, "跳过中…", async function () {
      var response = await api("POST", "/api/skip", { index: bill.index });
      appendLog("跳过账单", billLabel(bill));
      await advanceAfterAction(response, bill.index);
    });
  }

  function undoBill() {
    var bill = state.current;
    if (!bill || state.busy) {
      return;
    }
    var data = state.data || {};
    if (num(data.done) + num(data.skipped) === 0) {
      toast("没有可撤销的账单", "error");
      return;
    }

    withBusy("上一笔", els.btnUndo, "撤销中…", async function () {
      var response = await api("POST", "/api/undo", { index: bill.index });
      if (response.state) {
        applyState(response.state);
      }
      if (Array.isArray(response.usage)) {
        setUsage(response.usage);
      }
      appendLog("上一笔", "已撤销上一笔");

      var list = await loadPendingBills();
      var target = null;
      for (var i = 0; i < list.length; i += 1) {
        if (list[i].index === response.index) {
          target = list[i];
          break;
        }
      }
      if (!target) {
        target = list.length ? list[list.length - 1] : null;
      }
      if (!target) {
        showDone();
        return;
      }
      renderBill(target);
    });
  }

  function acceptRest(activeButton) {
    if (state.busy) {
      return;
    }
    if (!window.confirm("确定接受所有有建议的账单吗？没有建议的账单会保留，稍后手动确认。")) {
      return;
    }

    withBusy("接受所有非空建议", activeButton, "处理中…", async function () {
      var response = await api("POST", "/api/accept_rest", {});
      if (response.state) {
        applyState(response.state);
      }
      if (Array.isArray(response.usage)) {
        setUsage(response.usage);
      }
      appendLog("接受所有非空建议", response.log || "已接受所有非空建议");
      toast("已接受所有非空建议", "success");

      state.bills = [];
      var pending = response.state ? num(response.state.pending) : 0;
      if (pending > 0) {
        var remaining = await loadPendingBills();
        if (remaining.length) {
          renderBill(remaining[0]);
          return;
        }
      }
      if (response.state && response.state.pipeline_exists) {
        showDone();
      } else {
        setView("idle");
      }
    });
  }

  async function advanceAfterAction(response, removedIndex) {
    if (response.state) {
      applyState(response.state);
    }
    if (Array.isArray(response.usage)) {
      setUsage(response.usage);
    }

    state.bills = state.bills.filter(function (bill) {
      return bill.index !== removedIndex;
    });

    var nextIndex = response.next_index;
    var next = null;
    if (nextIndex !== null && nextIndex !== undefined) {
      for (var i = 0; i < state.bills.length; i += 1) {
        if (state.bills[i].index === nextIndex) {
          next = state.bills[i];
          break;
        }
      }
    }
    if (!next && state.bills.length) {
      next = state.bills[0];
    }
    if (!next && state.data && num(state.data.pending) > 0) {
      var refreshed = await loadPendingBills();
      next = refreshed.length ? refreshed[0] : null;
    }

    if (next) {
      renderBill(next);
    } else {
      showDone();
    }
  }

  function pauseReview() {
    state.current = null;
    setView("idle");
    toast("已暂停，已确认的记录已保存", "success");
  }

  function showDone() {
    state.current = null;
    setView("done");
  }

  /* ---------- Bills loading ---------- */

  async function loadPendingBills() {
    var data = await api("GET", "/api/bills?status=pending");
    state.bills = Array.isArray(data.bills) ? data.bills : [];

    if (state.data) {
      state.data.pending = typeof data.pending === "number" ? data.pending : state.bills.length;
      if (typeof data.total === "number") {
        state.data.total = data.total;
      }
      if (Array.isArray(data.months)) {
        state.data.months = data.months;
      }
      renderStatus();
    }
    return state.bills;
  }

  async function startConfirm(activeButton) {
    withBusy("开始确认", activeButton, "加载中…", async function () {
      var bills = await loadPendingBills();
      try {
        var usageResponse = await api("GET", "/api/usage");
        setUsage(usageResponse.items);
      } catch (error) {
        setUsage([]);
        appendLog("最近使用", error.message, true);
      }

      if (bills.length) {
        renderBill(bills[0]);
        return;
      }

      var data = state.data || {};
      if (data.pipeline_exists) {
        showDone();
        toast("没有待确认的账单", "success");
      } else {
        setView("idle");
        toast("还没有账单数据，请先导入并解析账单", "error");
      }
    });
  }

  /* ---------- Commands ---------- */

  function shutdownServer() {
    if (state.busy) {
      return;
    }
    if (!window.confirm("退出服务后需要重新运行 gui.py 才能继续使用，确定退出吗？")) {
      return;
    }
    withBusy("退出服务", els.btnShutdown, "退出中…", async function () {
      try {
        await api("POST", "/api/shutdown", {});
      } catch (error) {
        /* The server may close the connection before the reply is read. */
      }
      showShutdownNotice();
    });
  }

  function showShutdownNotice() {
    var overlay = document.createElement("div");
    overlay.className = "shutdown-overlay";

    var card = document.createElement("div");
    card.className = "shutdown-card";

    var title = document.createElement("h2");
    title.textContent = "服务已退出";

    var text = document.createElement("p");
    text.textContent = "可以关闭这个页面。重新使用请再次运行 gui.py（或双击 gui.bat）。";

    card.append(title, text);
    overlay.append(card);
    document.body.append(overlay);
  }

  function clearPending() {
    if (state.busy) {
      return;
    }
    var pending = state.data ? num(state.data.pending) : 0;
    if (pending === 0) {
      toast("没有待确认的账单", "error");
      return;
    }
    if (!window.confirm("确定清空所有待确认的账单吗？\n已确认的会保留，账本文件仍在 data/inbox/done，可随时重新解析。")) {
      return;
    }
    withBusy("清空待确认", els.btnClearPending, "清空中…", async function () {
      var response = await api("POST", "/api/clear_pending", {});
      if (response.state) {
        applyState(response.state);
      }
      appendLog("清空待确认", response.log || "已清空待确认");
      toast("已清空待确认", "success");
      state.current = null;
      setView("idle");
    });
  }

  function openOutputFolder() {
    if (state.busy) {
      return;
    }
    withBusy("打开文件夹", els.btnOpenFolder, "打开中…", async function () {
      var response = await api("POST", "/api/open_output", {});
      appendLog("打开文件夹", response.log || response.path || "已打开");
      toast("已打开导出文件夹", "success");
    });
  }

  function getMonths() {
    var raw = els.monthFilter.value.trim();
    if (!raw) {
      return { months: null, valid: true, raw: raw };
    }
    var tokens = raw.split(/[,，\s]+/).filter(Boolean);
    var months = [];
    for (var i = 0; i < tokens.length; i += 1) {
      var token = tokens[i];
      if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(token)) {
        return { months: null, valid: false, raw: raw };
      }
      if (months.indexOf(token) === -1) {
        months.push(token);
      }
    }
    return { months: months.length ? months : null, valid: true, raw: raw };
  }

  function updateMonthHint() {
    var result = getMonths();
    if (!result.valid) {
      els.monthHint.textContent = "格式应为 YYYY-MM，多个用逗号分隔";
      els.monthHint.className = "hint hint-error";
    } else if (!result.months) {
      els.monthHint.textContent = "不筛选月份，处理全部";
      els.monthHint.className = "hint";
    } else {
      els.monthHint.textContent = "将只处理：" + result.months.join("，");
      els.monthHint.className = "hint";
    }
    try {
      window.localStorage.setItem("jz.monthFilter", els.monthFilter.value);
    } catch (error) {
      /* Storage can be unavailable; the filter still works for this session. */
    }
  }

  function runCommand(command, activeButton) {
    var label = CMD_LABELS[command] || command;
    var monthResult = getMonths();
    if (!monthResult.valid) {
      toast("月份格式应为 YYYY-MM，多个用逗号分隔", "error");
      appendLog(label, "月份格式不正确：" + monthResult.raw, true);
      return;
    }

    withBusy(label, activeButton, "处理中…", async function () {
      var response = await api("POST", "/api/run", {
        command: command,
        months: monthResult.months
      });

      if (response.state) {
        applyState(response.state);
      }
      appendLog(label, response.log || "完成");

      var exportsList = Array.isArray(response.exports) ? response.exports : [];
      if (exportsList.length) {
        var names = [];
        for (var i = 0; i < exportsList.length; i += 1) {
          names.push(exportsList[i].name);
        }
        appendLog(label, "已生成：" + names.join("、"));
      }

      if (exportsList.length) {
        toast("已导出 " + exportsList.length + " 个文件", "success");
      } else {
        toast("已完成：" + label, "success");
      }

      if (state.view === "idle") {
        updateIdle();
      } else if (state.view === "confirm") {
        if (command === "fetch" || command === "all" || command === "classify" || command === "sync") {
          var currentIndex = state.current ? state.current.index : null;
          var remaining = await loadPendingBills();
          var target = null;
          for (var j = 0; j < remaining.length; j += 1) {
            if (remaining[j].index === currentIndex) {
              target = remaining[j];
              break;
            }
          }
          if (!target) {
            target = remaining.length ? remaining[0] : null;
          }
          if (target) {
            renderBill(target);
          } else {
            showDone();
          }
        } else {
          updateProgress();
        }
      }
    });
  }

  function refreshAll(activeButton) {
    withBusy("刷新", activeButton, "刷新中…", async function () {
      var stateResponse = await api("GET", "/api/state");
      applyState(stateResponse.state);

      try {
        var usageResponse = await api("GET", "/api/usage");
        setUsage(usageResponse.items);
      } catch (error) {
        appendLog("最近使用", error.message, true);
      }

      if (state.view === "confirm" && state.current) {
        var currentIndex = state.current.index;
        var remaining = await loadPendingBills();
        var target = null;
        for (var k = 0; k < remaining.length; k += 1) {
          if (remaining[k].index === currentIndex) {
            target = remaining[k];
            break;
          }
        }
        if (!target) {
          target = remaining.length ? remaining[0] : null;
        }
        if (target) {
          renderBill(target);
        } else {
          showDone();
        }
      }
      toast("已刷新", "success");
    });
  }

  /* ---------- Import ---------- */

  function readAsBase64(file) {
    return new Promise(function (resolve, reject) {
      var reader = new FileReader();
      reader.onerror = function () {
        reject(new Error("读取 " + file.name + " 失败"));
      };
      reader.onload = function () {
        var bytes = new Uint8Array(reader.result);
        resolve(bytesToBase64(bytes));
      };
      reader.readAsArrayBuffer(file);
    });
  }

  function bytesToBase64(bytes) {
    // Encode in 32KB slices to avoid exceeding the argument limit of fromCharCode.
    var chunkSize = 0x8000;
    var binary = "";
    for (var offset = 0; offset < bytes.length; offset += chunkSize) {
      var slice = bytes.subarray(offset, offset + chunkSize);
      binary += String.fromCharCode.apply(null, slice);
    }
    return window.btoa(binary);
  }

  function onFilesSelected() {
    if (state.busy) {
      return;
    }
    var fileList = els.fileInput.files;
    if (!fileList || !fileList.length) {
      return;
    }
    var files = Array.prototype.slice.call(fileList);

    withBusy("导入账单", els.pickFiles, "上传中…", async function () {
      try {
        var payload = [];
        for (var i = 0; i < files.length; i += 1) {
          var file = files[i];
          var base64 = await readAsBase64(file);
          payload.push({ name: file.name, data_base64: base64 });
        }

        var response = await api("POST", "/api/import", { files: payload });
        if (response.state) {
          applyState(response.state);
        }

        var saved = Array.isArray(response.saved) ? response.saved : [];
        var count = saved.length || files.length;
        appendLog("导入账单", response.log || "已保存 " + count + " 个文件");
        toast("已导入 " + count + " 个文件", "success");
      } finally {
        els.fileInput.value = "";
      }
    });
  }

  /* ---------- Keyboard ---------- */

  function onKeyDown(event) {
    if (state.view !== "confirm" || state.busy) {
      return;
    }
    if (event.repeat || event.ctrlKey || event.metaKey || event.altKey) {
      return;
    }

    var target = event.target;
    var tagName = target && target.tagName ? target.tagName.toUpperCase() : "";
    var isTyping =
      tagName === "INPUT" ||
      tagName === "SELECT" ||
      tagName === "TEXTAREA" ||
      !!(target && target.isContentEditable);
    if (isTyping) {
      return;
    }

    if (event.key === "Enter") {
      event.preventDefault();
      acceptSuggestion();
    } else if (event.key === "s" || event.key === "S") {
      event.preventDefault();
      skipBill();
    } else if (event.key === "u" || event.key === "U") {
      event.preventDefault();
      undoBill();
    }
  }

  /* ---------- Init ---------- */

  async function loadInitial() {
    try {
      var stateResponse = await api("GET", "/api/state");
      applyState(stateResponse.state);
    } catch (error) {
      appendLog("初始化", error.message, true);
      toast(error.message, "error");
      updateIdle();
      return;
    }

    try {
      var usageResponse = await api("GET", "/api/usage");
      setUsage(usageResponse.items);
    } catch (error) {
      appendLog("最近使用", error.message, true);
    }
  }

  function init() {
    cacheElements();
    bindEvents();
    initTheme();

    try {
      var savedMonth = window.localStorage.getItem("jz.monthFilter");
      if (savedMonth) {
        els.monthFilter.value = savedMonth;
      }
    } catch (error) {
      /* Ignore storage access failures. */
    }

    updateMonthHint();
    setView("idle");
    loadInitial();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
