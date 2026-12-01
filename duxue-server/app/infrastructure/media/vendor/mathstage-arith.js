/* MathStage Arithmetic Primitives (offline, zero-dependency, deterministic K-12 layout) */
(function (global) {
  "use strict";

  var STYLE_ID = "mathstage-arith-styles";

  function ensureStyles() {
    if (typeof document === "undefined" || document.getElementById(STYLE_ID)) return;
    var style = document.createElement("style");
    style.id = STYLE_ID;
    style.textContent = [
      ".msa-root{font-family:'JetBrains Mono','SFMono-Regular',Menlo,Consolas,'PingFang SC',monospace;color:#1e293b;display:inline-block;user-select:none;}",
      ".msa-grid{display:grid;align-items:center;justify-items:center;row-gap:4px;column-gap:0;}",
      ".msa-cell{width:46px;height:48px;display:flex;align-items:center;justify-content:center;font-size:28px;font-weight:700;position:relative;box-sizing:border-box;border-radius:8px;transition:background-color .22s ease,color .22s ease,transform .22s ease;}",
      ".msa-cell.msa-op{width:38px;font-size:24px;color:#475569;}",
      ".msa-cell.msa-bracket{width:18px;padding:0;overflow:visible;}",
      ".msa-cell.msa-dividend-top{border-top:3px solid #1e293b;border-radius:0;}",
      ".msa-cell.msa-quotient{color:#0f766e;}",
      ".msa-cell.msa-product{color:#1d4ed8;}",
      ".msa-cell.msa-remainder{color:#b45309;}",
      ".msa-cell.msa-active{background:#fef08a;color:#0f172a;box-shadow:0 0 0 2px #eab308 inset;}",
      ".msa-cell.msa-source{background:#dbeafe;color:#1e40af;box-shadow:0 0 0 2px #3b82f6 inset;}",
      ".msa-cell.msa-new{background:#dcfce7;color:#166534;box-shadow:0 0 0 2px #22c55e inset;}",
      ".msa-line-row{height:3px;background:#1e293b;border-radius:2px;width:100%;align-self:center;}",
      ".msa-carry{position:absolute;top:2px;right:3px;font-size:13px;font-weight:700;color:#dc2626;line-height:1;}",
      ".msa-borrow{position:absolute;top:1px;left:50%;transform:translateX(-50%);font-size:16px;font-weight:900;color:#dc2626;line-height:1;}",
      ".msa-drop-arrow{position:absolute;top:-14px;font-size:13px;color:#d97706;font-weight:700;line-height:1;}",
      ".msa-frac{display:flex;align-items:center;gap:12px;font-family:'PingFang SC',sans-serif;}",
      ".msa-frac-bar{display:flex;border:2px solid #334155;border-radius:8px;overflow:hidden;min-width:240px;height:44px;background:#fff;}",
      ".msa-frac-seg{flex:1;border-right:1.5px solid #94a3b8;display:flex;align-items:center;justify-content:center;font-size:13px;font-weight:600;color:#475569;transition:background-color .2s;}",
      ".msa-frac-seg:last-child{border-right:none;}",
      ".msa-frac-seg.msa-filled{background:#38bdf8;color:#0c4a6e;}",
      ".msa-nl-wrap{width:100%;max-width:560px;overflow:visible;}"
    ].join("");
    document.head.appendChild(style);
  }

  function resolveEl(target) {
    if (typeof target === "string") return document.querySelector(target);
    return target;
  }

  function clampInt(val, min, max, fallback) {
    var n = parseInt(val, 10);
    if (!isFinite(n)) return fallback;
    if (n < min) return min;
    if (n > max) return max;
    return n;
  }

  function buildLongDivisionSteps(dividend, divisor) {
    var digits = String(dividend).split("").map(function (c) { return parseInt(c, 10); });
    var n = digits.length;
    var quotient = Math.floor(dividend / divisor);
    var remainder = dividend % divisor;
    var steps = [];
    var placedQuotient = [];
    var rounds = [];

    steps.push({
      kind: "init",
      title: "第 0 步：写好除法竖式",
      explanation: "把被除数 " + dividend + " 写在除号“厂”里面，除数 " + divisor + " 写在左侧，准备从最高位开始除。",
      quotient: [],
      rounds: [],
      highlightDividendCols: [],
      activeCell: null,
      sourceCells: []
    });

    var current = 0;
    var started = false;
    var roundIdx = 0;
    for (var i = 0; i < n; i++) {
      current = current * 10 + digits[i];
      if (!started && current < divisor && i < n - 1) {
        steps.push({
          kind: "look_skip",
          title: "看最高位：" + current + " 不够 " + divisor + " 除",
          explanation: "被除数的第 " + (i + 1) + " 位是 " + current + "，比除数 " + divisor + " 小，不够商 1，把下一位合起来一起看。",
          quotient: placedQuotient.slice(),
          rounds: JSON.parse(JSON.stringify(rounds)),
          highlightDividendCols: [i],
          activeCell: null,
          sourceCells: []
        });
        continue;
      }
      started = true;
      var qDigit = Math.floor(current / divisor);
      var prod = qDigit * divisor;
      var rem = current - prod;

      // Step A: Look / Bring down
      if (roundIdx > 0) {
        rounds[roundIdx - 1].droppedDigit = digits[i];
        rounds[roundIdx - 1].droppedCol = i;
        steps.push({
          kind: "drop",
          title: "落位：把 " + digits[i] + " 落下来合成 " + current,
          explanation: "把被除数的下一位 " + digits[i] + " 落下来，与上次余数合在一起组成 " + current + "。",
          quotient: placedQuotient.slice(),
          rounds: JSON.parse(JSON.stringify(rounds)),
          highlightDividendCols: [i],
          activeCell: { type: "drop", round: roundIdx - 1, col: i },
          sourceCells: []
        });
      } else {
        var lookCols = [];
        for (var c = 0; c <= i; c++) lookCols.push(c);
        steps.push({
          kind: "look",
          title: "看高位：用 " + current + " 除以 " + divisor,
          explanation: "从最高位看起，" + current + " 除以 " + divisor + "，想一想 " + divisor + " 乘几最接近且不超过 " + current + "。",
          quotient: placedQuotient.slice(),
          rounds: JSON.parse(JSON.stringify(rounds)),
          highlightDividendCols: lookCols,
          activeCell: null,
          sourceCells: []
        });
      }

      // Step B: Quotient digit
      placedQuotient.push({ col: i, digit: qDigit });
      steps.push({
        kind: "quotient",
        title: "试商：商 " + qDigit + " 写在横线上方对应数位",
        explanation: current + " ÷ " + divisor + " 商 " + qDigit + "，把 " + qDigit + " 写在除号横线上方、与当前数位对齐的位置。",
        quotient: placedQuotient.slice(),
        rounds: JSON.parse(JSON.stringify(rounds)),
        highlightDividendCols: [],
        activeCell: { type: "quotient", col: i },
        sourceCells: []
      });

      // Step C: Multiply
      rounds.push({
        endCol: i,
        product: prod,
        remainder: null,
        showLine: true,
        droppedDigit: null,
        droppedCol: null
      });
      steps.push({
        kind: "multiply",
        title: "相乘：" + qDigit + " × " + divisor + " = " + prod,
        explanation: "用刚写好的商 " + qDigit + " 乘除数 " + divisor + " 得到 " + prod + "，按数位对齐写在下方并画横线。",
        quotient: placedQuotient.slice(),
        rounds: JSON.parse(JSON.stringify(rounds)),
        highlightDividendCols: [],
        activeCell: { type: "product", round: roundIdx },
        sourceCells: [{ type: "quotient", col: i }]
      });

      // Step D: Subtract -> Remainder
      rounds[roundIdx].remainder = rem;
      var remNote = rem === 0
        ? current + " - " + prod + " = 0，这一步刚好分完。"
        : current + " - " + prod + " = " + rem + "，余数 " + rem + " 小于除数 " + divisor + "，试商正确。";
      steps.push({
        kind: "subtract",
        title: "相减：" + current + " - " + prod + " = " + rem,
        explanation: remNote,
        quotient: placedQuotient.slice(),
        rounds: JSON.parse(JSON.stringify(rounds)),
        highlightDividendCols: [],
        activeCell: { type: "remainder", round: roundIdx },
        sourceCells: []
      });

      current = rem;
      roundIdx++;
    }

    var eq = remainder === 0
      ? dividend + " ÷ " + divisor + " = " + quotient
      : dividend + " ÷ " + divisor + " = " + quotient + " …… " + remainder;
    steps.push({
      kind: "done",
      title: "计算完成：" + eq,
      explanation: "全部数位除完，最终结果为 " + eq + "（验算：" + divisor + " × " + quotient + (remainder ? " + " + remainder : "") + " = " + dividend + "）。",
      quotient: placedQuotient.slice(),
      rounds: JSON.parse(JSON.stringify(rounds)),
      highlightDividendCols: [],
      activeCell: null,
      sourceCells: []
    });

    return {
      digits: digits,
      quotient: quotient,
      remainder: remainder,
      equation: eq,
      steps: steps
    };
  }

  function placeNumberRightAligned(grid, row, rightCol, num, extraClass, activeFlag) {
    var s = String(num);
    for (var k = 0; k < s.length; k++) {
      var col = rightCol - (s.length - 1 - k);
      var cell = document.createElement("div");
      cell.className = "msa-cell " + extraClass + (activeFlag ? " msa-new" : "");
      cell.style.gridRow = String(row);
      cell.style.gridColumn = String(col);
      cell.textContent = s[k];
      grid.appendChild(cell);
    }
  }

  function longDivision(target, opts) {
    ensureStyles();
    var container = resolveEl(target);
    if (!container) return null;
    opts = opts || {};
    var dividend = clampInt(opts.dividend, 0, 99999999, 85);
    var divisor = clampInt(opts.divisor, 1, 9999, 3);
    var plan = buildLongDivisionSteps(dividend, divisor);
    var stepIndex = clampInt(opts.stepIndex, 0, plan.steps.length - 1, 0);
    var st = plan.steps[stepIndex];

    var divDigits = String(divisor).split("");
    var dCount = divDigits.length;
    var n = plan.digits.length;
    var bracketCol = dCount + 1;
    var firstDigitCol = bracketCol + 1;

    var cellW = dCount + n > 6 ? "38px" : "46px";
    var colTracks = [];
    for (var i = 0; i < dCount; i++) colTracks.push(cellW);
    colTracks.push("18px");
    for (var j = 0; j < n; j++) colTracks.push(cellW);

    var root = document.createElement("div");
    root.className = "msa-root";
    var grid = document.createElement("div");
    grid.className = "msa-grid";
    grid.style.gridTemplateColumns = colTracks.join(" ");

    // Row 1: Quotient digits
    for (var q = 0; q < st.quotient.length; q++) {
      var qItem = st.quotient[q];
      var qCell = document.createElement("div");
      var isQActive = st.activeCell && st.activeCell.type === "quotient" && st.activeCell.col === qItem.col;
      var isQSource = st.sourceCells.some(function (sc) { return sc.type === "quotient" && sc.col === qItem.col; });
      qCell.className = "msa-cell msa-quotient" + (isQActive ? " msa-new" : isQSource ? " msa-source" : "");
      qCell.style.gridRow = "1";
      qCell.style.gridColumn = String(firstDigitCol + qItem.col);
      qCell.textContent = String(qItem.digit);
      grid.appendChild(qCell);
    }
    // Keep row 1 height even when quotient is empty at step 0
    if (st.quotient.length === 0) {
      var spacer = document.createElement("div");
      spacer.className = "msa-cell";
      spacer.style.gridRow = "1";
      spacer.style.gridColumn = String(firstDigitCol);
      spacer.innerHTML = "&nbsp;";
      grid.appendChild(spacer);
    }

    // Row 2: Divisor + standard SVG arc bracket + Dividend with top bar
    for (var dv = 0; dv < dCount; dv++) {
      var dvCell = document.createElement("div");
      dvCell.className = "msa-cell";
      dvCell.style.gridRow = "2";
      dvCell.style.gridColumn = String(dv + 1);
      dvCell.textContent = divDigits[dv];
      grid.appendChild(dvCell);
    }

    var bCell = document.createElement("div");
    bCell.className = "msa-cell msa-bracket";
    bCell.style.gridRow = "2";
    bCell.style.gridColumn = String(bracketCol);
    bCell.innerHTML =
      '<svg width="18" height="48" viewBox="0 0 18 48" style="display:block;overflow:visible">' +
      '<path d="M 18 1.5 L 14 1.5 Q 13 30 2 46" fill="none" stroke="#1e293b" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>' +
      "</svg>";
    grid.appendChild(bCell);

    for (var di = 0; di < n; di++) {
      var dCell = document.createElement("div");
      var isLook = st.highlightDividendCols.indexOf(di) !== -1;
      dCell.className = "msa-cell msa-dividend-top" + (isLook ? " msa-active" : "");
      dCell.style.gridRow = "2";
      dCell.style.gridColumn = String(firstDigitCol + di);
      dCell.textContent = String(plan.digits[di]);
      grid.appendChild(dCell);
    }

    // Subsequent rows: each division round (product, horizontal line, remainder + dropped digit)
    var curRow = 3;
    for (var r = 0; r < st.rounds.length; r++) {
      var rd = st.rounds[r];
      var rightCol = firstDigitCol + rd.endCol;
      var prodActive = st.activeCell && st.activeCell.type === "product" && st.activeCell.round === r;
      placeNumberRightAligned(grid, curRow, rightCol, rd.product, "msa-product", prodActive);
      curRow++;

      if (rd.showLine) {
        var line = document.createElement("div");
        line.className = "msa-line-row";
        line.style.gridRow = String(curRow);
        var lineStart = Math.max(firstDigitCol, rightCol - Math.max(String(rd.product).length, 1));
        line.style.gridColumn = lineStart + " / " + (rightCol + 1);
        grid.appendChild(line);
        curRow++;
      }

      if (rd.remainder !== null) {
        var remActive = st.activeCell && st.activeCell.type === "remainder" && st.activeCell.round === r;
        placeNumberRightAligned(grid, curRow, rightCol, rd.remainder, "msa-remainder", remActive);
        if (rd.droppedDigit !== null && rd.droppedCol !== null) {
          var dropCell = document.createElement("div");
          var dropActive = st.activeCell && st.activeCell.type === "drop" && st.activeCell.round === r;
          dropCell.className = "msa-cell msa-remainder" + (dropActive ? " msa-new" : "");
          dropCell.style.gridRow = String(curRow);
          dropCell.style.gridColumn = String(firstDigitCol + rd.droppedCol);
          dropCell.innerHTML = '<span class="msa-drop-arrow">↓</span>' + rd.droppedDigit;
          grid.appendChild(dropCell);
        }
        curRow++;
      }
    }

    root.appendChild(grid);
    container.innerHTML = "";
    container.appendChild(root);

    return {
      totalSteps: plan.steps.length,
      stepIndex: stepIndex,
      title: st.title,
      explanation: st.explanation,
      quotient: plan.quotient,
      remainder: plan.remainder,
      equation: plan.equation
    };
  }

  var PLACE_NAMES = ["个位", "十位", "百位", "千位", "万位", "十万位"];

  function verticalMul(target, opts) {
    ensureStyles();
    var container = resolveEl(target);
    if (!container) return null;
    opts = opts || {};
    var a = clampInt(opts.a, 0, 999999, 23);
    var b = clampInt(opts.b, 0, 9999, 14);
    var total = a * b;
    var bDigits = String(b).split("").reverse().map(function (c) { return parseInt(c, 10); });
    var partials = bDigits.map(function (d, shift) {
      return { digit: d, shift: shift, value: a * d };
    });

    var steps = [
      {
        title: "第 0 步：数位对齐写好乘法竖式",
        explanation: "把 " + a + " 写在上方，" + b + " 写在下方，个位与个位对齐。",
        shownPartials: 0,
        showSum: false
      }
    ];
    for (var i = 0; i < partials.length; i++) {
      var placeName = PLACE_NAMES[i] || ("第 " + (i + 1) + " 位");
      steps.push({
        title: "第 " + (i + 1) + " 步：用 " + b + " 的" + placeName + " " + partials[i].digit + " 乘 " + a,
        explanation: partials[i].digit + " × " + a + " = " + partials[i].value + (i > 0 ? "（表示 " + (partials[i].value * Math.pow(10, i)) + "，末位与" + placeName + "对齐）" : "，末位与个位对齐") + "。",
        shownPartials: i + 1,
        showSum: false
      });
    }
    if (partials.length > 1) {
      steps.push({
        title: "最后一步：把各层部分积相加",
        explanation: "将各层部分积按数位对齐相加，得到 " + a + " × " + b + " = " + total + "。",
        shownPartials: partials.length,
        showSum: true
      });
    }

    var stepIndex = clampInt(opts.stepIndex, 0, steps.length - 1, 0);
    var st = steps[stepIndex];
    var cols = Math.max(String(total).length, String(a).length, String(b).length) + 1;
    var root = document.createElement("div");
    root.className = "msa-root";
    var grid = document.createElement("div");
    grid.className = "msa-grid";
    var cellW = cols > 7 ? "36px" : "46px";
    grid.style.gridTemplateColumns = "38px repeat(" + (cols - 1) + ", " + cellW + ")";

    placeNumberRightAligned(grid, 1, cols, a, "", false);
    var opCell = document.createElement("div");
    opCell.className = "msa-cell msa-op";
    opCell.style.gridRow = "2";
    opCell.style.gridColumn = "1";
    opCell.textContent = "×";
    grid.appendChild(opCell);
    placeNumberRightAligned(grid, 2, cols, b, "", false);

    var line1 = document.createElement("div");
    line1.className = "msa-line-row";
    line1.style.gridRow = "3";
    line1.style.gridColumn = "1 / " + (cols + 1);
    grid.appendChild(line1);

    var curRow = 4;
    for (var p = 0; p < st.shownPartials; p++) {
      var part = partials[p];
      var isNew = !st.showSum && p === st.shownPartials - 1;
      placeNumberRightAligned(grid, curRow, cols - part.shift, part.value, "msa-product", isNew);
      curRow++;
    }
    if (st.showSum) {
      var line2 = document.createElement("div");
      line2.className = "msa-line-row";
      line2.style.gridRow = String(curRow);
      line2.style.gridColumn = "1 / " + (cols + 1);
      grid.appendChild(line2);
      curRow++;
      placeNumberRightAligned(grid, curRow, cols, total, "msa-quotient", true);
    }

    root.appendChild(grid);
    container.innerHTML = "";
    container.appendChild(root);

    return {
      totalSteps: steps.length,
      stepIndex: stepIndex,
      title: st.title,
      explanation: st.explanation,
      result: total,
      equation: a + " × " + b + " = " + total
    };
  }

  function verticalAddSub(target, opts) {
    ensureStyles();
    var container = resolveEl(target);
    if (!container) return null;
    opts = opts || {};
    var op = opts.op === "-" ? "-" : "+";
    var a = clampInt(opts.a, 0, 99999999, 46);
    var b = clampInt(opts.b, 0, 99999999, 39);
    if (op === "-" && a < b) { var tmp = a; a = b; b = tmp; }
    var res = op === "+" ? a + b : a - b;
    var width = Math.max(String(a).length, String(b).length, String(res).length);
    var aStr = String(a).padStart(width, " ");
    var bStr = String(b).padStart(width, " ");
    var rStr = String(res).padStart(width, " ");

    var carries = {};
    var borrows = {};
    var carry = 0;
    for (var idx = width - 1; idx >= 0; idx--) {
      var da = aStr[idx] === " " ? 0 : parseInt(aStr[idx], 10);
      var db = bStr[idx] === " " ? 0 : parseInt(bStr[idx], 10);
      if (op === "+") {
        var s = da + db + carry;
        carry = s >= 10 ? 1 : 0;
        if (carry && idx > 0) carries[idx - 1] = 1;
      } else {
        if (da - carry < db) {
          carry = 1;
          if (idx > 0) borrows[idx - 1] = true;
        } else {
          carry = 0;
        }
      }
    }

    var totalSteps = width + 1;
    var stepIndex = clampInt(opts.stepIndex, 0, totalSteps - 1, 0);
    var cols = width + 1;
    var root = document.createElement("div");
    root.className = "msa-root";
    var grid = document.createElement("div");
    grid.className = "msa-grid";
    grid.style.gridTemplateColumns = "38px repeat(" + width + ", 46px)";

    for (var i = 0; i < width; i++) {
      var cellA = document.createElement("div");
      cellA.className = "msa-cell";
      cellA.style.gridRow = "1";
      cellA.style.gridColumn = String(i + 2);
      cellA.textContent = aStr[i].trim();
      var stepPosFromRight = width - i;
      if (borrows[i] && stepIndex >= stepPosFromRight - 1) {
        cellA.innerHTML += '<span class="msa-borrow">·</span>';
      }
      grid.appendChild(cellA);
    }
    var opCell = document.createElement("div");
    opCell.className = "msa-cell msa-op";
    opCell.style.gridRow = "2";
    opCell.style.gridColumn = "1";
    opCell.textContent = op;
    grid.appendChild(opCell);

    for (var j = 0; j < width; j++) {
      var cellB = document.createElement("div");
      cellB.className = "msa-cell";
      cellB.style.gridRow = "2";
      cellB.style.gridColumn = String(j + 2);
      cellB.textContent = bStr[j].trim();
      var cStepFromRight = width - j;
      if (carries[j] && stepIndex >= cStepFromRight - 1) {
        cellB.innerHTML += '<span class="msa-carry">1</span>';
      }
      grid.appendChild(cellB);
    }

    var line = document.createElement("div");
    line.className = "msa-line-row";
    line.style.gridRow = "3";
    line.style.gridColumn = "1 / " + (cols + 1);
    grid.appendChild(line);

    for (var k = 0; k < stepIndex; k++) {
      var colIdx = width - 1 - k;
      if (colIdx < 0) break;
      var rCell = document.createElement("div");
      rCell.className = "msa-cell msa-quotient" + (k === stepIndex - 1 ? " msa-new" : "");
      rCell.style.gridRow = "4";
      rCell.style.gridColumn = String(colIdx + 2);
      rCell.textContent = rStr[colIdx].trim();
      grid.appendChild(rCell);
    }

    root.appendChild(grid);
    container.innerHTML = "";
    container.appendChild(root);

    return {
      totalSteps: totalSteps,
      stepIndex: stepIndex,
      title: stepIndex === 0 ? "第 0 步：数位对齐写好竖式" : "第 " + stepIndex + " 步：从右向左逐位计算",
      explanation: stepIndex === totalSteps - 1 ? "计算完成：" + a + " " + op + " " + b + " = " + res : "按数位从个位起逐位计算，注意进位与退位标记。",
      result: res,
      equation: a + " " + op + " " + b + " = " + res
    };
  }

  function fractionBar(target, opts) {
    ensureStyles();
    var container = resolveEl(target);
    if (!container) return null;
    opts = opts || {};
    var den = clampInt(opts.denominator, 1, 12, 4);
    var num = clampInt(opts.numerator, 0, den, 1);
    var wrap = document.createElement("div");
    wrap.className = "msa-frac";
    var bar = document.createElement("div");
    bar.className = "msa-frac-bar";
    for (var i = 0; i < den; i++) {
      var seg = document.createElement("div");
      seg.className = "msa-frac-seg" + (i < num ? " msa-filled" : "");
      seg.textContent = "1/" + den;
      bar.appendChild(seg);
    }
    wrap.appendChild(bar);
    if (opts.label) {
      var lbl = document.createElement("strong");
      lbl.textContent = String(opts.label);
      wrap.appendChild(lbl);
    }
    container.innerHTML = "";
    container.appendChild(wrap);
    return { numerator: num, denominator: den };
  }

  function numberLine(target, opts) {
    ensureStyles();
    var container = resolveEl(target);
    if (!container) return null;
    opts = opts || {};
    var min = isFinite(Number(opts.min)) ? Number(opts.min) : 0;
    var max = isFinite(Number(opts.max)) ? Number(opts.max) : 10;
    if (max <= min) max = min + 10;
    var step = isFinite(Number(opts.step)) && Number(opts.step) > 0 ? Number(opts.step) : 1;
    var marks = Array.isArray(opts.marks) ? opts.marks : [];
    var W = 520, H = 90, padL = 32, padR = 36, axisY = 54;
    function xOf(v) { return padL + ((v - min) / (max - min)) * (W - padL - padR); }

    var parts = [
      '<svg class="msa-nl-wrap" viewBox="0 0 ' + W + ' ' + H + '">',
      '<line x1="' + padL + '" y1="' + axisY + '" x2="' + (W - padR + 12) + '" y2="' + axisY + '" stroke="#1e293b" stroke-width="2.5"/>',
      '<polygon points="' + (W - padR + 18) + ',' + axisY + ' ' + (W - padR + 8) + ',' + (axisY - 5) + ' ' + (W - padR + 8) + ',' + (axisY + 5) + '" fill="#1e293b"/>'
    ];
    for (var v = min; v <= max + 1e-9; v += step) {
      var x = xOf(v);
      parts.push('<line x1="' + x.toFixed(1) + '" y1="' + (axisY - 6) + '" x2="' + x.toFixed(1) + '" y2="' + (axisY + 6) + '" stroke="#334155" stroke-width="2"/>');
      parts.push('<text x="' + x.toFixed(1) + '" y="' + (axisY + 24) + '" text-anchor="middle" font-size="13" font-weight="600" fill="#334155">' + Number(v.toFixed(2)) + '</text>');
    }
    for (var m = 0; m < marks.length; m++) {
      var mk = marks[m];
      var mv = typeof mk === "number" ? mk : Number(mk.value);
      if (!isFinite(mv)) continue;
      var mx = xOf(mv);
      var ml = typeof mk === "object" && mk.label ? String(mk.label) : String(mv);
      parts.push('<circle cx="' + mx.toFixed(1) + '" cy="' + axisY + '" r="6" fill="#dc2626"/>');
      parts.push('<text x="' + mx.toFixed(1) + '" y="' + (axisY - 14) + '" text-anchor="middle" font-size="13" font-weight="700" fill="#dc2626">' + ml + '</text>');
    }
    parts.push("</svg>");
    container.innerHTML = parts.join("");
    return { min: min, max: max };
  }

  global.MathStageArith = {
    longDivision: longDivision,
    verticalMul: verticalMul,
    verticalAddSub: verticalAddSub,
    fractionBar: fractionBar,
    numberLine: numberLine
  };
})(typeof window !== "undefined" ? window : globalThis);
