/* Duxue MathStage v4 StageShell: unified offline L1/L2 interaction shell + DOM integrity guardrail. */
(function (global) {
  'use strict';

  var STYLE_ID = 'dx-stage-shell-style';
  var SHELL_CSS = [
    'body.dx-stage{margin:0;padding:12px;background:var(--dx-bg,#f8fafc);color:var(--dx-text,#0f172a);font-family:system-ui,-apple-system,"Segoe UI","Noto Sans SC",sans-serif;font-size:14px;line-height:1.5;box-sizing:border-box;}',
    '.dx-shell{max-width:1120px;margin:0 auto;display:flex;flex-direction:column;gap:10px;box-sizing:border-box;}',
    '.dx-shell *{box-sizing:border-box;}',
    '.dx-shell-progress{display:flex;align-items:center;gap:6px;flex-wrap:wrap;padding:8px 12px;background:var(--dx-surface,#fff);border:1px solid var(--dx-border,#e2e8f0);border-radius:12px;}',
    '.dx-shell-step{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;font-size:12px;color:var(--dx-muted,#64748b);background:#f1f5f9;user-select:none;}',
    '.dx-shell-step.is-done{color:#15803d;background:#dcfce7;}',
    '.dx-shell-step.is-active{color:#fff;background:var(--dx-primary,#4f46e5);font-weight:700;}',
    '.dx-shell-main{display:grid;grid-template-columns:minmax(0,1.45fr) minmax(240px,1fr);gap:12px;align-items:start;}',
    '@media(max-width:640px){.dx-shell-main{grid-template-columns:1fr;}}',
    '.dx-shell-stage-card{background:var(--dx-surface,#fff);border:1px solid var(--dx-border,#e2e8f0);border-radius:14px;overflow:hidden;display:flex;flex-direction:column;}',
    '.dx-shell-stage-root{position:relative;width:100%;min-height:260px;background:#fff;}',
    '.dx-shell-stage-root svg{display:block;width:100%;height:auto;touch-action:none;}',
    '.dx-shell-caption{padding:10px 14px;background:#0f172a;color:#f8fafc;font-size:13px;line-height:1.5;}',
    '.dx-shell-caption strong{color:#93c5fd;margin-right:6px;}',
    '.dx-shell-caption .katex{color:inherit;font-size:1.02em;}',
    '.dx-shell-side{display:flex;flex-direction:column;gap:10px;}',
    '.dx-shell-panel{background:var(--dx-surface,#fff);border:1px solid var(--dx-border,#e2e8f0);border-radius:14px;padding:12px 14px;display:flex;flex-direction:column;gap:10px;}',
    '.dx-shell-heading{font-size:13px;font-weight:700;color:var(--dx-text,#0f172a);margin:0;}',
    '.dx-shell-readouts{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px;}',
    '.dx-shell-metric{background:#f8fafc;border:1px solid #e2e8f0;border-radius:10px;padding:8px 10px;}',
    '.dx-shell-metric-lbl{font-size:11px;color:var(--dx-muted,#64748b);}',
    '.dx-shell-metric-val{font-size:16px;font-weight:700;font-variant-numeric:tabular-nums;color:var(--dx-text,#0f172a);margin-top:2px;}',
    '.dx-shell-metric-unit{font-size:12px;font-weight:400;color:var(--dx-muted,#64748b);margin-left:2px;}',
    '.dx-shell-ctrl{display:flex;flex-direction:column;gap:5px;}',
    '.dx-shell-ctrl-top{display:flex;justify-content:space-between;align-items:center;font-size:13px;color:var(--dx-muted,#475569);}',
    '.dx-shell-ctrl-top b{color:var(--dx-text,#0f172a);font-variant-numeric:tabular-nums;}',
    '.dx-shell-ctrl input[type="range"]{width:100%;accent-color:var(--dx-primary,#4f46e5);cursor:pointer;min-height:28px;}',
    '.dx-shell-actions{display:flex;flex-wrap:wrap;gap:8px;}',
    '.dx-shell-btn{border:1px solid var(--dx-border,#cbd5e1);background:#fff;color:var(--dx-text,#0f172a);border-radius:10px;padding:8px 14px;font-size:13px;font-weight:600;cursor:pointer;min-height:38px;transition:background .12s;}',
    '.dx-shell-btn:hover:not(:disabled){background:#f1f5f9;}',
    '.dx-shell-btn.is-primary{background:var(--dx-primary,#4f46e5);border-color:var(--dx-primary,#4f46e5);color:#fff;}',
    '.dx-shell-btn.is-primary:hover:not(:disabled){background:#4338ca;}',
    '.dx-shell-btn:disabled{opacity:.42;cursor:not-allowed;}',
    '.dx-shell-stepper{display:inline-flex;align-items:center;gap:8px;}',
    '.dx-shell-stepper-val{min-width:64px;text-align:center;font-weight:700;font-variant-numeric:tabular-nums;}',
    '.dx-shell-footer{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding-top:4px;border-top:1px solid #f1f5f9;}',
    '.dx-shell-status{font-size:12px;color:var(--dx-muted,#475569);padding:8px 10px;border-radius:8px;background:#f8fafc;border-left:3px solid var(--dx-primary,#4f46e5);}',
    '.dx-shell-status.is-ok{background:#f0fdf4;border-left-color:#16a34a;color:#166534;}',
    '.dx-shell-status.is-warn{background:#fffbeb;border-left-color:#d97706;color:#92400e;}',
    '.dx-shell-presets{display:flex;flex-wrap:wrap;gap:6px;}',
    '.dx-shell-preset{border:1px solid #cbd5e1;background:#eef2ff;color:#3730a3;border-radius:8px;padding:5px 10px;font-size:12px;font-weight:600;cursor:pointer;min-height:32px;}',
    '.dx-shell-preset.is-on{background:#4f46e5;color:#fff;border-color:#4f46e5;}',
    '.dx-wt-topbar{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:8px 12px;background:var(--dx-surface,#fff);border:1px solid var(--dx-border,#e2e8f0);border-radius:12px;}',
    '.dx-wt-tabs{display:inline-flex;gap:4px;background:#f1f5f9;padding:3px;border-radius:10px;flex-wrap:wrap;}',
    '.dx-wt-tab{border:none;background:transparent;color:var(--dx-muted,#475569);padding:6px 12px;border-radius:8px;font-size:13px;font-weight:600;cursor:pointer;}',
    '.dx-wt-tab.is-active{background:#fff;color:var(--dx-primary,#4f46e5);box-shadow:0 1px 2px rgba(15,23,42,.08);}',
    '.dx-wt-qbar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;}',
    '.dx-wt-qbtn{border:1px solid var(--dx-border,#cbd5e1);background:#fff;color:var(--dx-text,#0f172a);border-radius:999px;padding:5px 12px;font-size:12px;font-weight:600;cursor:pointer;}',
    '.dx-wt-qbtn.is-active{background:var(--dx-primary,#4f46e5);border-color:var(--dx-primary,#4f46e5);color:#fff;}',
    '.dx-wt-qstem{padding:8px 12px;background:#eff6ff;border-left:3px solid var(--dx-primary,#4f46e5);border-radius:8px;font-size:13px;color:#1e293b;}',
    '.dx-wt-steps{display:flex;flex-direction:column;gap:8px;max-height:440px;overflow-y:auto;}',
    '.dx-wt-step{text-align:left;border:1px solid #e2e8f0;background:#f8fafc;color:#0f172a;border-radius:10px;padding:9px 11px;cursor:pointer;transition:border-color .12s,background .12s;width:100%;}',
    '.dx-wt-step.is-current{border-color:var(--dx-primary,#4f46e5);background:#eef2ff;color:#0f172a;box-shadow:0 0 0 2px rgba(79,70,229,.12);}',
    '.dx-wt-step-head{display:flex;align-items:center;gap:6px;font-size:12px;font-weight:700;color:#475569;margin-bottom:4px;}',
    '.dx-wt-step.is-current .dx-wt-step-head{color:var(--dx-primary,#4f46e5);}',
    '.dx-wt-step-body{font-size:13px;color:#0f172a;line-height:1.55;}',
    '.dx-wt-step-formula{margin-top:6px;padding:6px 8px;background:#fff;color:#0f172a;border-radius:6px;border:1px dashed #cbd5e1;font-size:13px;overflow-x:auto;}',
    '.dx-wt-step-formula .katex,.dx-wt-step-body .katex{color:#0f172a;}',
    '.dx-wt-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;padding:10px 12px;background:var(--dx-surface,#fff);border-top:1px solid #e2e8f0;}',
    '.dx-wt-hidden{display:none!important;}',
  ].join('\n');

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    var st = document.createElement('style');
    st.id = STYLE_ID;
    st.textContent = SHELL_CSS;
    (document.head || document.documentElement).appendChild(st);
  }

  function el(tag, attrs, text) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (k) {
        if (attrs[k] !== undefined && attrs[k] !== null) node.setAttribute(k, String(attrs[k]));
      });
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function renderRichText(node, text) {
    if (!node) return;
    var str = text === undefined || text === null ? '' : String(text);
    node.textContent = str;
    if (!str) return;
    if (typeof global.renderMathInElement === 'function') {
      try {
        global.renderMathInElement(node, {
          delimiters: [
            { left: '$$', right: '$$', display: true },
            { left: '\\[', right: '\\]', display: true },
            { left: '$', right: '$', display: false },
            { left: '\\(', right: '\\)', display: false },
          ],
          throwOnError: false,
        });
      } catch (_) {}
    }
  }

  function formatStepHeading(stepIdx, title) {
    var raw = title === undefined || title === null ? '' : String(title).trim();
    var cleaned = raw.replace(/^(?:第\s*\d+\s*步|步骤\s*\d+|Step\s*\d+)\s*[：:·.\-—\s]*/i, '').trim();
    var prefix = '第 ' + (stepIdx + 1) + ' 步';
    return cleaned ? (prefix + ' · ' + cleaned) : prefix;
  }

  function renderFormula(node, tex) {
    if (!tex) return;
    var raw = String(tex).trim();
    var displayMode = false;
    if (raw.slice(0, 2) === '$$' && raw.slice(-2) === '$$' && raw.length > 4) {
      raw = raw.slice(2, -2).trim();
      displayMode = true;
    } else if (raw.charAt(0) === '$' && raw.charAt(raw.length - 1) === '$' && raw.length > 2) {
      raw = raw.slice(1, -1).trim();
    }
    if (global.katex && typeof global.katex.render === 'function') {
      try {
        global.katex.render(raw, node, { throwOnError: false, displayMode: displayMode });
        return;
      } catch (_) {}
    }
    node.textContent = String(tex);
  }

  // Only the isolated preflight reads the text. Hosts receive positions, never speech from postMessage.
  var teaching = null;
  var guides = [];
  var guideIndex = 0;
  var readValues = null;
  function questionId(q, i) { return q.id || ('q' + (i + 1)); }
  function teachingPosition() {
    var state = teaching && teaching.snapshot();
    if (!state || state.view !== 'walkthrough') return {};
    var pos = {view: state.view, subquestionId: state.subquestionId, currentStep: state.currentStep};
    var timeline = global.__MATHSTAGE_TIMELINE__;
    if (timeline && timeline.getProgress) pos.progress = timeline.getProgress();
    return pos;
  }
  function pauseTeaching() {
    if (teaching) teaching.pause();
    else if (global.__MATHSTAGE_TIMELINE__) global.__MATHSTAGE_TIMELINE__.pause();
  }
  function teachingManifest() {
    var questions = Object.create(null);
    if (teaching) {
      for (const [i,q] of teaching.questions.entries()) {
        const id = questionId(q,i);
        if (Object.hasOwn(questions,id) || !Array.isArray(q.steps)) return null;
        questions[id] = q.steps.map(s => ({
          text: s.caption || s.text || s.title || '', wait: s.waitForStudent === true,
          ...(typeof s.progress === 'number' ? {progress:s.progress} : {})
        }));
      }
    }
    var caption = document.querySelector('.dx-shell-caption span');
    return {questions: questions, guides: teaching ? [] : guides, intro: !teaching && caption ? caption.innerText.trim() : ''};
  }
  global.addEventListener('message', function (event) {
    if (event.source !== global.parent || event.data?.type !== 'mathstage:control' || event.ports.length !== 1) return;
    const request = event.data;
    let ok = false;
    if (request.op === 'pause') { pauseTeaching(); ok = true; }
    if (request.op === 'guide' && !teaching && Number.isInteger(guideIndex) && guides[guideIndex]) {
      pauseTeaching();
      ok = true;
    }
    if (request.op === 'intro' && !teaching && request.caption && teachingManifest()?.intro === request.caption) {
      pauseTeaching();
      ok = true;
    }
    if (request.op === 'gotoStep' && teaching) ok = teaching.go(request.subquestionId, request.currentStep);
    if (request.op === 'seek' && Number.isFinite(request.progress) &&
        request.progress >= 0 && request.progress <= 1 && global.__MATHSTAGE_TIMELINE__) {
      pauseTeaching();
      global.__MATHSTAGE_TIMELINE__.seek(request.progress);
      ok = true;
    }
    const port = event.ports[0];
    port.postMessage({status: ok ? 'applied' : 'rejected', ...teachingPosition(),
      ...(ok && request.op === 'guide' ? {guideIndex} : {})});
    port.close();
  });

  function mountWalkthrough(host, config) {
    var root = el('div', {
      class: 'dx-shell',
      'data-dx-shell-root': '1',
      'data-dx-teaching-mode': 'problem_walkthrough',
      'data-dx-composition': config.composition || 'guided_sequence',
    });
    var subquestions = Array.isArray(config.subquestions) && config.subquestions.length
      ? config.subquestions
      : [{ id: 'q1', label: '第 (1) 问', prompt: '', steps: [] }];
    var hasExplicitFullSolution = Array.isArray(config.fullSolution) && config.fullSolution.length > 0;
    var hasStepDerivedSolution = subquestions.some(function (sq) {
      return Array.isArray(sq.steps) && sq.steps.length > 0;
    });
    var hasFullSolution = config.allowFullSolution !== false
      && (hasExplicitFullSolution || hasStepDerivedSolution);
    var extCfg = config.extension && config.extension.enabled ? config.extension : null;
    var onChange = typeof config.onChange === 'function' ? config.onChange : function () {};
    var onExtAction = typeof config.onExtensionAction === 'function' ? config.onExtensionAction : function () {};

    var progressByQ = subquestions.map(function () { return { currentStep: 0, revealedUntil: 0 }; });
    var activeView = 'walkthrough'; // 'problem' | 'walkthrough' | 'solution' | 'extension'
    var activeQ = 0;

    // Top bar: segmented [原题 | 分步讲解 | 完整解题] + optional [拓展探究 ↗]
    var topbar = el('div', { class: 'dx-wt-topbar', 'data-dx-shell-progress': '1' });
    var tabs = el('div', { class: 'dx-wt-tabs', role: 'tablist', 'aria-label': '讲题视图' });
    var btnProblem = el('button', { type: 'button', class: 'dx-wt-tab', id: 'dx-view-problem', role: 'tab' }, '原题');
    var btnWalkthrough = el('button', { type: 'button', class: 'dx-wt-tab is-active', id: 'dx-view-walkthrough', role: 'tab' }, '分步讲解');
    tabs.appendChild(btnProblem);
    tabs.appendChild(btnWalkthrough);
    var btnSolution = null;
    if (hasFullSolution) {
      btnSolution = el('button', { type: 'button', class: 'dx-wt-tab', id: 'dx-view-solution', role: 'tab' }, '完整解题');
      tabs.appendChild(btnSolution);
    }
    topbar.appendChild(tabs);

    var btnEnterExt = null;
    if (extCfg) {
      btnEnterExt = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-enter-extension' }, (extCfg.label || '拓展探究') + ' ↗');
      topbar.appendChild(btnEnterExt);
    }
    root.appendChild(topbar);

    // Panel 1: Problem statement panel
    var panelProblem = el('div', { class: 'dx-shell-panel dx-wt-hidden', id: 'dx-panel-problem' });
    panelProblem.appendChild(el('div', { class: 'dx-shell-heading' }, '完整原题'));
    if (config.problem && config.problem.stem) {
      var stemP = el('p', { style: 'margin:0;font-size:13px;line-height:1.65;' });
      renderRichText(stemP, config.problem.stem);
      panelProblem.appendChild(stemP);
    }
    var probList = el('ol', { style: 'margin:0;padding-left:18px;font-size:13px;line-height:1.65;' });
    subquestions.forEach(function (sq) {
      var li = el('li');
      renderRichText(li, sq.prompt || sq.label);
      probList.appendChild(li);
    });
    panelProblem.appendChild(probList);
    root.appendChild(panelProblem);

    // Panel 2: Full Solution panel (only created when authorized & provided or derivable from steps)
    var panelSolution = null;
    if (hasFullSolution) {
      panelSolution = el('div', { class: 'dx-shell-panel dx-wt-hidden', id: 'dx-panel-solution' });
      panelSolution.appendChild(el('div', { class: 'dx-shell-heading' }, hasExplicitFullSolution ? '完整解题（独立核验）' : '完整解题（全步骤汇总）'));
      if (hasExplicitFullSolution) {
        config.fullSolution.forEach(function (item) {
          var box = el('div', { class: 'dx-shell-metric' });
          var tNode = el('div', { style: 'font-weight:700;margin-bottom:4px;' });
          renderRichText(tNode, item.title || '');
          box.appendChild(tNode);
          if (item.body) {
            var bNode = el('div', { style: 'font-size:13px;line-height:1.6;margin-bottom:4px;' });
            renderRichText(bNode, item.body);
            box.appendChild(bNode);
          }
          if (item.formula) {
            var fnode = el('div', { class: 'dx-wt-step-formula' });
            renderFormula(fnode, item.formula);
            box.appendChild(fnode);
          }
          if (item.answer) {
            var ansNode = el('div', { class: 'dx-shell-status is-ok', style: 'margin-top:6px;' });
            renderRichText(ansNode, '结论：' + item.answer);
            box.appendChild(ansNode);
          }
          panelSolution.appendChild(box);
        });
      } else {
        subquestions.forEach(function (sq, qIdx) {
          var steps = Array.isArray(sq.steps) ? sq.steps : [];
          if (!steps.length) return;
          var group = el('div', { class: 'dx-shell-metric', style: 'display:flex;flex-direction:column;gap:8px;' });
          var qHead = el('div', { style: 'font-weight:700;font-size:14px;color:var(--dx-primary,#4f46e5);' });
          renderRichText(qHead, sq.label || ('第 (' + (qIdx + 1) + ') 问'));
          group.appendChild(qHead);
          if (sq.prompt && sq.prompt !== sq.label) {
            var qPromptNode = el('div', { class: 'dx-wt-qstem' });
            renderRichText(qPromptNode, sq.prompt);
            group.appendChild(qPromptNode);
          }
          steps.forEach(function (st, sIdx) {
            var row = el('div', { style: 'padding:8px 10px;background:#fff;border:1px solid #e2e8f0;border-radius:8px;' });
            var rowHead = el('div', { style: 'display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px;' });
            var sTitle = el('div', { style: 'font-size:12px;font-weight:700;color:#334155;' });
            renderRichText(sTitle, formatStepHeading(sIdx, st.title));
            rowHead.appendChild(sTitle);
            var jumpBtn = el('button', {
              type: 'button',
              class: 'dx-shell-btn',
              style: 'min-height:26px;padding:2px 8px;font-size:11px;',
            }, '舞台演示 ↗');
            jumpBtn.addEventListener('click', function () {
              pauseActiveTimeline();
              activeQ = qIdx;
              progressByQ[qIdx].currentStep = sIdx;
              if (sIdx > progressByQ[qIdx].revealedUntil) progressByQ[qIdx].revealedUntil = sIdx;
              activeView = 'walkthrough';
              renderShellUI();
              onChange(snapshot());
            });
            rowHead.appendChild(jumpBtn);
            row.appendChild(rowHead);
            if (st.text) {
              var sBody = el('div', { class: 'dx-wt-step-body' });
              renderRichText(sBody, st.text);
              row.appendChild(sBody);
            }
            if (st.formula) {
              var sf = el('div', { class: 'dx-wt-step-formula' });
              renderFormula(sf, st.formula);
              row.appendChild(sf);
            }
            group.appendChild(row);
          });
          panelSolution.appendChild(group);
        });
      }
      root.appendChild(panelSolution);
    }

    // Panel 3: Walkthrough panel (Subquestion pills + Stage left + Progressive Append Derivation right)
    var panelWalkthrough = el('div', { id: 'dx-panel-walkthrough', style: 'display:flex;flex-direction:column;gap:10px;' });
    var qBtns = [];
    if (subquestions.length > 1) {
      var qBar = el('div', { class: 'dx-wt-qbar', role: 'group', 'aria-label': '小问切换' });
      subquestions.forEach(function (sq, idx) {
        var qb = el('button', { type: 'button', class: 'dx-wt-qbtn', id: 'dx-q-' + idx, 'data-dx-q': sq.id || ('q' + (idx + 1)) }, sq.label || ('第 (' + (idx + 1) + ') 问'));
        qb.addEventListener('click', function () { selectQuestion(idx); });
        qBtns.push(qb);
        qBar.appendChild(qb);
      });
      panelWalkthrough.appendChild(qBar);
    }
    var qStem = el('div', { class: 'dx-wt-qstem', id: 'dx-current-question' });
    panelWalkthrough.appendChild(qStem);

    var main = el('div', { class: 'dx-shell-main' });
    var stageCard = el('div', { class: 'dx-shell-stage-card', 'data-dx-shell-stage': '1' });
    var stageRoot = el('div', { class: 'dx-shell-stage-root', id: 'dx-stage-root' });
    var captionBar = el('div', { class: 'dx-shell-caption', id: 'dx-stage-caption', 'data-dx-shell-caption': '1' });
    var ctrlBar = el('div', { class: 'dx-wt-bar', 'data-dx-shell-controls': '1' });
    var btnPrev = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-step-prev' }, '◀ 上一步');
    var btnPlay = config.enablePlayback !== false
      ? el('button', { type: 'button', class: 'dx-shell-btn is-primary', id: 'dx-step-play' }, '▶ 播放')
      : null;
    var btnNext = el('button', { type: 'button', class: 'dx-shell-btn is-primary', id: 'dx-step-next' }, '下一步 ▶');
    var btnReplayQ = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-step-replay', 'data-dx-shell-reset': '1' }, '本问重讲');
    var stepCounter = el('span', { id: 'dx-step-counter', style: 'margin-left:auto;font-size:12px;color:#64748b;' }, '');
    ctrlBar.appendChild(btnPrev);
    if (btnPlay) ctrlBar.appendChild(btnPlay);
    ctrlBar.appendChild(btnNext);
    ctrlBar.appendChild(btnReplayQ);
    ctrlBar.appendChild(stepCounter);
    stageCard.appendChild(stageRoot);
    stageCard.appendChild(captionBar);
    stageCard.appendChild(ctrlBar);

    var side = el('div', { class: 'dx-shell-side' });
    var derivPanel = el('div', { class: 'dx-shell-panel' });
    derivPanel.appendChild(el('div', { class: 'dx-shell-heading' }, '分步推导（点击已读步可回看）'));
    var derivList = el('div', { class: 'dx-wt-steps', id: 'dx-derivation-list' });
    derivPanel.appendChild(derivList);
    side.appendChild(derivPanel);
    main.appendChild(stageCard);
    main.appendChild(side);
    panelWalkthrough.appendChild(main);
    root.appendChild(panelWalkthrough);

    // Panel 4: Isolated Extension View (optional, off by default)
    var panelExt = null;
    var extCard = null;
    var extStageRoot = null;
    var extReadoutEls = Object.create(null);
    var extControlRefs = Object.create(null);
    if (extCfg) {
      panelExt = el('div', { id: 'dx-panel-extension', class: 'dx-wt-hidden', style: 'display:flex;flex-direction:column;gap:10px;' });
      var extHead = el('div', { class: 'dx-wt-topbar' });
      var btnExitExt = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-exit-extension' }, '← 返回原题讲解');
      extHead.appendChild(btnExitExt);
      extHead.appendChild(el('strong', { style: 'font-size:13px;' }, extCfg.title || '拓展探究'));
      panelExt.appendChild(extHead);

      var extMain = el('div', { class: 'dx-shell-main' });
      extCard = el('div', { class: 'dx-shell-stage-card' });
      extStageRoot = el('div', { class: 'dx-shell-stage-root', id: 'dx-ext-stage-root' });
      var extCaption = el('div', { class: 'dx-shell-caption', id: 'dx-ext-caption' }, extCfg.caption || '调整参数并观察现象变化，返回原题不改变原题条件。');
      extCard.appendChild(extStageRoot);
      extCard.appendChild(extCaption);

      var extSide = el('div', { class: 'dx-shell-side' });
      var extReadCard = el('div', { class: 'dx-shell-panel' });
      var extReadGrid = el('div', { class: 'dx-shell-readouts' });
      (extCfg.readouts || []).forEach(function (r) {
        var box = el('div', { class: 'dx-shell-metric' });
        box.appendChild(el('div', { class: 'dx-shell-metric-lbl' }, r.label));
        var valWrap = el('div', { class: 'dx-shell-metric-val' });
        var vAttrs = { id: 'dx-ext-out-' + r.key };
        if (r.outputKey) vAttrs['data-dx-output'] = r.outputKey;
        if (r.unit) vAttrs['data-dx-unit'] = r.unit;
        var valSpan = el('span', vAttrs, '—');
        valWrap.appendChild(valSpan);
        if (r.unit) valWrap.appendChild(el('span', { class: 'dx-shell-metric-unit' }, r.unit));
        box.appendChild(valWrap);
        extReadGrid.appendChild(box);
        extReadoutEls[r.key] = { val: valSpan, spec: r };
      });
      extReadCard.appendChild(extReadGrid);
      var extCtrlCard = el('div', { class: 'dx-shell-panel' });
      extCtrlCard.appendChild(el('div', { class: 'dx-shell-heading' }, '拓展参数'));
      (extCfg.controls || []).forEach(function (c) {
        var wrap = el('div', { class: 'dx-shell-ctrl' });
        if (c.kind === 'slider') {
          var top = el('div', { class: 'dx-shell-ctrl-top' });
          top.appendChild(el('label', { for: c.id }, c.label));
          var disp = el('b', { id: c.id + '-val' }, String(c.value != null ? c.value : c.min));
          top.appendChild(disp);
          var inpAttrs = { id: c.id, type: 'range', min: c.min, max: c.max, step: c.step != null ? c.step : 1, value: c.value != null ? c.value : c.min, 'aria-label': c.label };
          if (c.paramKey) inpAttrs['data-dx-param'] = c.paramKey;
          if (c.unit) inpAttrs['data-dx-unit'] = c.unit;
          var inp = el('input', inpAttrs);
          inp.addEventListener('input', function () {
            onExtAction({ type: 'set', key: c.stateKey || c.id, value: Number(inp.value) });
            syncExtensionStage();
          });
          wrap.appendChild(top);
          wrap.appendChild(inp);
          extControlRefs[c.id] = { input: inp, display: disp, spec: c };
        }
        extCtrlCard.appendChild(wrap);
      });
      var btnExtReset = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-ext-reset' }, '恢复拓展初值');
      btnExtReset.addEventListener('click', function () {
        onExtAction({ type: 'reset_extension' });
        syncExtensionStage();
      });
      extCtrlCard.appendChild(btnExtReset);
      extSide.appendChild(extReadCard);
      extSide.appendChild(extCtrlCard);
      extMain.appendChild(extCard);
      extMain.appendChild(extSide);
      panelExt.appendChild(extMain);
      root.appendChild(panelExt);

      btnEnterExt.addEventListener('click', function () { setView('extension'); });
      btnExitExt.addEventListener('click', function () { setView('walkthrough'); });
    }

    host.appendChild(root);

    var autoPlayTimer = null;

    function stopAutoPlay() {
      if (autoPlayTimer !== null) {
        global.clearInterval(autoPlayTimer);
        autoPlayTimer = null;
      }
      if (btnPlay) btnPlay.textContent = '▶ 播放';
    }

    function pauseActiveTimeline() {
      stopAutoPlay();
      if (global.__MATHSTAGE_TIMELINE__ && typeof global.__MATHSTAGE_TIMELINE__.pause === 'function') {
        global.__MATHSTAGE_TIMELINE__.pause();
      }
    }

    function snapshot() {
      var pq = progressByQ[activeQ];
      var qId = subquestions[activeQ].id || ('q' + (activeQ + 1));
      var inExt = activeView === 'extension';
      return {
        view: activeView,
        subquestionIndex: activeQ,
        subquestionId: qId,
        subquestion: qId,
        currentStep: pq.currentStep,
        step: pq.currentStep,
        stepIndex: pq.currentStep,
        revealedUntil: pq.revealedUntil,
        inExtension: inExt,
        extension: inExt,
      };
    }

    function renderShellUI() {
      var sq = subquestions[activeQ];
      var steps = Array.isArray(sq.steps) ? sq.steps : [];
      var pq = progressByQ[activeQ];
      if (steps.length > 0) {
        pq.currentStep = Math.max(0, Math.min(steps.length - 1, pq.currentStep));
        pq.revealedUntil = Math.max(pq.currentStep, Math.min(steps.length - 1, pq.revealedUntil));
      } else {
        pq.currentStep = 0;
        pq.revealedUntil = 0;
      }

      btnProblem.classList.toggle('is-active', activeView === 'problem');
      btnWalkthrough.classList.toggle('is-active', activeView === 'walkthrough');
      if (btnSolution) btnSolution.classList.toggle('is-active', activeView === 'solution');
      topbar.classList.toggle('dx-wt-hidden', activeView === 'extension');
      panelProblem.classList.toggle('dx-wt-hidden', activeView !== 'problem');
      panelWalkthrough.classList.toggle('dx-wt-hidden', activeView !== 'walkthrough');
      if (panelSolution) panelSolution.classList.toggle('dx-wt-hidden', activeView !== 'solution');
      if (panelExt) panelExt.classList.toggle('dx-wt-hidden', activeView !== 'extension');
      if (activeView !== 'extension' && extStageRoot && extCard) {
        extStageRoot.classList.remove('dx-wt-hidden');
        if (stageRoot.parentNode === extCard) {
          stageCard.insertBefore(stageRoot, captionBar);
        }
      }

      qBtns.forEach(function (qb, idx) { qb.classList.toggle('is-active', idx === activeQ); });
      var stemText = sq.prompt || sq.label || '';
      renderRichText(qStem, stemText);
      qStem.style.display = stemText ? '' : 'none';

      // Progressive append derivation list: render 0..revealedUntil, highlight currentStep, never discard revealed steps.
      derivList.innerHTML = '';
      for (var i = 0; i <= pq.revealedUntil && i < steps.length; i++) {
        (function (stepIdx) {
          var st = steps[stepIdx];
          var card = el('button', {
            type: 'button',
            class: 'dx-wt-step' + (stepIdx === pq.currentStep ? ' is-current' : ''),
            'data-dx-step-idx': String(stepIdx),
          });
          var stepHead = el('div', { class: 'dx-wt-step-head' });
          renderRichText(stepHead, (stepIdx === pq.currentStep ? '▶ ' : '') + formatStepHeading(stepIdx, st.title));
          card.appendChild(stepHead);
          if (st.text) {
            var stepBody = el('div', { class: 'dx-wt-step-body' });
            renderRichText(stepBody, st.text);
            card.appendChild(stepBody);
          }
          if (st.formula) {
            var fn = el('div', { class: 'dx-wt-step-formula' });
            renderFormula(fn, st.formula);
            card.appendChild(fn);
          }
          card.addEventListener('click', function () {
            pauseActiveTimeline();
            pq.currentStep = stepIdx;
            renderShellUI();
            onChange(snapshot());
          });
          derivList.appendChild(card);
        })(i);
      }

      var cur = steps[pq.currentStep] || {};
      captionBar.innerHTML = '';
      captionBar.appendChild(el('strong', null, (sq.label || '') + ' · 第 ' + (pq.currentStep + 1) + ' 步'));
      var capSpan = el('span');
      renderRichText(capSpan, cur.caption || cur.text || '');
      captionBar.appendChild(capSpan);
      btnPrev.disabled = pq.currentStep <= 0;
      btnNext.disabled = steps.length === 0 || pq.currentStep >= steps.length - 1;
      stepCounter.textContent = steps.length ? ('第 ' + (pq.currentStep + 1) + ' / ' + steps.length + ' 步') : '';
      if (
        activeView === 'walkthrough' &&
        typeof cur.progress === 'number' &&
        global.__MATHSTAGE_TIMELINE__ &&
        typeof global.__MATHSTAGE_TIMELINE__.seek === 'function'
      ) {
        try { global.__MATHSTAGE_TIMELINE__.seek(cur.progress); } catch (_) {}
      }
    }

    function syncExtensionStage() {
      if (!extStageRoot || !extCard) return;
      if (activeView === 'extension') {
        var hasOwnExt = extStageRoot.childNodes.length > 0;
        if (hasOwnExt) {
          extStageRoot.classList.remove('dx-wt-hidden');
          if (stageRoot.parentNode === extCard) {
            stageCard.insertBefore(stageRoot, captionBar);
          }
        } else {
          extStageRoot.classList.add('dx-wt-hidden');
          if (stageRoot.parentNode !== extCard) {
            extCard.insertBefore(stageRoot, extStageRoot);
          }
        }
      } else {
        extStageRoot.classList.remove('dx-wt-hidden');
        if (stageRoot.parentNode === extCard) {
          stageCard.insertBefore(stageRoot, captionBar);
        }
      }
    }

    function setView(v) {
      pauseActiveTimeline();
      activeView = v;
      renderShellUI();
      onChange(snapshot());
      syncExtensionStage();
    }

    function selectQuestion(idx) {
      if (idx < 0 || idx >= subquestions.length) return;
      pauseActiveTimeline();
      activeQ = idx;
      renderShellUI();
      onChange(snapshot());
    }

    btnProblem.addEventListener('click', function () { setView('problem'); });
    btnWalkthrough.addEventListener('click', function () { setView('walkthrough'); });
    if (btnSolution) btnSolution.addEventListener('click', function () { setView('solution'); });
    btnPrev.addEventListener('click', function () {
      var pq = progressByQ[activeQ];
      if (pq.currentStep > 0) {
        pauseActiveTimeline();
        pq.currentStep -= 1;
        renderShellUI();
        onChange(snapshot());
      }
    });
    btnNext.addEventListener('click', function () {
      var steps = subquestions[activeQ].steps || [];
      var pq = progressByQ[activeQ];
      if (pq.currentStep < steps.length - 1) {
        pauseActiveTimeline();
        pq.currentStep += 1;
        if (pq.currentStep > pq.revealedUntil) pq.revealedUntil = pq.currentStep;
        renderShellUI();
        onChange(snapshot());
      }
    });
    btnReplayQ.addEventListener('click', function () {
      pauseActiveTimeline();
      progressByQ[activeQ] = { currentStep: 0, revealedUntil: 0 };
      renderShellUI();
      onChange(snapshot());
    });
    if (btnPlay) {
      btnPlay.addEventListener('click', function () {
        if (global.__MATHSTAGE_TIMELINE__ && typeof global.__MATHSTAGE_TIMELINE__.toggle === 'function') {
          global.__MATHSTAGE_TIMELINE__.toggle();
          return;
        }
        if (autoPlayTimer !== null) {
          stopAutoPlay();
          return;
        }
        var steps = subquestions[activeQ].steps || [];
        if (steps.length <= 1) return;
        var pq = progressByQ[activeQ];
        if (pq.currentStep >= steps.length - 1) {
          pq.currentStep = 0;
          renderShellUI();
          onChange(snapshot());
        }
        btnPlay.textContent = '⏸ 暂停';
        autoPlayTimer = global.setInterval(function () {
          var curSteps = subquestions[activeQ].steps || [];
          var curPq = progressByQ[activeQ];
          if (activeView !== 'walkthrough' || curPq.currentStep >= curSteps.length - 1) {
            stopAutoPlay();
            return;
          }
          curPq.currentStep += 1;
          if (curPq.currentStep > curPq.revealedUntil) curPq.revealedUntil = curPq.currentStep;
          renderShellUI();
          onChange(snapshot());
          if (curPq.currentStep >= curSteps.length - 1) {
            stopAutoPlay();
          }
        }, 1800);
      });
    }

    global.__MATHSTAGE_SHELL_INTACT__ = function () {
      if (!document.body.contains(root)) return { ok: false, reason: 'shell root removed' };
      if (!root.contains(topbar) || !root.contains(stageRoot) || !root.contains(derivList) || !root.contains(btnReplayQ)) {
        return { ok: false, reason: 'walkthrough shell core regions missing' };
      }
      return { ok: true };
    };

    {
      var readWtState = function () {
        var params = Object.create(null);
        Object.keys(extControlRefs).forEach(function (id) {
          var ref = extControlRefs[id];
          if (!ref.spec.paramKey || !ref.input.getClientRects().length) return;
          var n = ref.input.valueAsNumber;
          if (Number.isFinite(n) && n >= Number(ref.spec.min) && n <= Number(ref.spec.max)) {
            params[ref.spec.paramKey] = n;
          }
        });
        var obs = Object.create(null);
        Object.keys(extReadoutEls).forEach(function (k) {
          var item = extReadoutEls[k];
          if (!item.spec.outputKey || !item.val.getClientRects().length) return;
          var text = (item.val.textContent || '').trim();
          if (text === '未定义' || text === 'undefined') obs[item.spec.outputKey] = null;
          else if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(text) && Math.abs(Number(text)) <= 1e12) {
            obs[item.spec.outputKey] = Number(text);
          }
        });
        return { version: 2, parameters: params, observations: obs };
      };
      readValues = readWtState;
    }

    function gotoStep(id, index) {
      var qi = subquestions.findIndex((q,i) => questionId(q,i) === id);
      if (qi < 0 || !Number.isInteger(index) || index < 0 || !subquestions[qi].steps?.[index]) return false;
      pauseActiveTimeline();
      activeView = 'walkthrough';
      activeQ = qi;
      progressByQ[qi].currentStep = index;
      renderShellUI();
      onChange(snapshot());
      return true;
    }
    teaching = {snapshot, pause: pauseActiveTimeline, go: gotoStep, questions: subquestions};
    renderShellUI();
    onChange(snapshot());

    return {
      gotoStep: gotoStep,
      stageRoot: stageRoot,
      extensionStageRoot: extStageRoot,
      getSnapshot: snapshot,
      setView: setView,
      selectQuestion: selectQuestion,
      setPlayButtonLabel: function (playing) {
        if (btnPlay) btnPlay.textContent = playing ? '⏸ 暂停' : '▶ 播放';
      },
      renderExtension: function (extDerived) {
        if (!panelExt || !extDerived) return;
        var kit = global.MathStageKit;
        var readouts = extDerived.readouts || {};
        Object.keys(extReadoutEls).forEach(function (k) {
          var item = extReadoutEls[k];
          var raw = readouts[k];
          item.val.textContent = kit && typeof kit.formatValue === 'function'
            ? kit.formatValue(raw, { digits: item.spec.digits, key: k })
            : (raw == null ? '—' : String(raw));
        });
        var ctrls = extDerived.controls || {};
        Object.keys(extControlRefs).forEach(function (id) {
          var ref = extControlRefs[id];
          var cs = ctrls[id] || {};
          if (cs.value !== undefined) ref.input.value = String(cs.value);
          var u = ref.spec.unit ? (' ' + ref.spec.unit) : '';
          ref.display.textContent = (cs.display !== undefined ? cs.display : ref.input.value) + u;
        });
        if (extDerived.caption) {
          var cap = document.getElementById('dx-ext-caption');
          if (cap) renderRichText(cap, extDerived.caption);
        }
      },
      setReadouts: function (map) {
        if (!map || typeof map !== 'object') return;
        var kit = global.MathStageKit;
        Object.keys(extReadoutEls).forEach(function (k) {
          if (!Object.prototype.hasOwnProperty.call(map, k)) return;
          var item = extReadoutEls[k];
          var raw = map[k];
          item.val.textContent = kit && typeof kit.formatValue === 'function'
            ? kit.formatValue(raw, { digits: item.spec.digits, key: k })
            : (raw == null ? '—' : String(raw));
        });
      },
    };
  }

  function mount(container, config) {
    ensureStyle();
    var host = typeof container === 'string' ? document.querySelector(container) : container;
    if (!host) throw new Error('StageShell mount target not found');
    document.body.classList.add('dx-stage');
    host.innerHTML = '';
    if (config && config.teachingMode === 'problem_walkthrough') {
      return mountWalkthrough(host, config);
    }
    teaching = null;
    var composition = config.composition || 'single_stage';
    var stages = Array.isArray(config.stages) ? config.stages : [{ id: 'main', label: '探究' }];
    guides = stages.map(s => s.narration || '');
    guideIndex = 0;
    var onAction = typeof config.onAction === 'function' ? config.onAction : function () {};

    var root = el('div', { class: 'dx-shell', 'data-dx-shell-root': '1', 'data-dx-composition': composition });

    var progressBar = null;
    var stageChips = [];
    if (composition === 'continuous_scene' && stages.length > 1) {
      progressBar = el('div', { class: 'dx-shell-progress', 'data-dx-shell-progress': '1', 'aria-label': '实验进度' });
      stages.forEach(function (st, idx) {
        var chip = el('span', { class: 'dx-shell-step', 'data-dx-stage-chip': st.id || String(idx) }, (idx + 1) + '. ' + st.label);
        stageChips.push(chip);
        progressBar.appendChild(chip);
      });
      root.appendChild(progressBar);
    }

    var main = el('div', { class: 'dx-shell-main' });
    var stageCard = el('div', { class: 'dx-shell-stage-card', 'data-dx-shell-stage': '1' });
    var stageRoot = el('div', { class: 'dx-shell-stage-root', id: 'dx-stage-root' });
    var captionBar = el('div', { class: 'dx-shell-caption', id: 'dx-stage-caption', 'data-dx-shell-caption': '1' });
    stageCard.appendChild(stageRoot);
    stageCard.appendChild(captionBar);

    var side = el('div', { class: 'dx-shell-side', 'data-dx-shell-controls': '1' });
    var readoutsCard = el('div', { class: 'dx-shell-panel', 'data-dx-shell-readouts-panel': '1' });
    var readoutsGrid = el('div', { class: 'dx-shell-readouts' });
    readoutsCard.appendChild(readoutsGrid);

    var controlsCard = el('div', { class: 'dx-shell-panel', 'data-dx-shell-actions-panel': '1' });
    var controlsHeading = el('div', { class: 'dx-shell-heading' }, config.controlsTitle || '操作');
    var controlsBody = el('div', { style: 'display:flex;flex-direction:column;gap:10px;' });
    var statusBox = el('div', { class: 'dx-shell-status', id: 'dx-stage-status' });
    var footer = el('div', { class: 'dx-shell-footer', 'data-dx-shell-reset': '1' });

    var retryBtn = null;
    if (composition === 'continuous_scene') {
      retryBtn = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-retry-stage' }, '重试本阶段');
      retryBtn.addEventListener('click', function () { onAction({ type: 'retry_stage' }); });
      footer.appendChild(retryBtn);
    }
    var resetBtn = el('button', { type: 'button', class: 'dx-shell-btn', id: 'dx-reset-all' }, '全部重置');
    resetBtn.addEventListener('click', function () { onAction({ type: 'reset_all' }); });
    footer.appendChild(resetBtn);

    controlsCard.appendChild(controlsHeading);
    controlsCard.appendChild(controlsBody);
    controlsCard.appendChild(statusBox);
    controlsCard.appendChild(footer);

    side.appendChild(readoutsCard);
    side.appendChild(controlsCard);
    main.appendChild(stageCard);
    main.appendChild(side);
    root.appendChild(main);
    host.appendChild(root);

    // Pre-build declared readouts & controls so DOM IDs stay stable across frames (zero re-mount flicker).
    var readoutEls = Object.create(null);
    (config.readouts || []).forEach(function (r) {
      var box = el('div', { class: 'dx-shell-metric' });
      box.appendChild(el('div', { class: 'dx-shell-metric-lbl' }, r.label));
      var valWrap = el('div', { class: 'dx-shell-metric-val' });
      var valAttrs = { id: 'dx-out-' + r.key };
      if (r.outputKey) valAttrs['data-dx-output'] = r.outputKey;
      if (r.unit) valAttrs['data-dx-unit'] = r.unit;
      var valSpan = el('span', valAttrs, '—');
      valWrap.appendChild(valSpan);
      if (r.unit) valWrap.appendChild(el('span', { class: 'dx-shell-metric-unit' }, r.unit));
      box.appendChild(valWrap);
      readoutsGrid.appendChild(box);
      readoutEls[r.key] = { box: box, val: valSpan, spec: r };
    });
    if (!(config.readouts || []).length) readoutsCard.style.display = 'none';

    var controlRefs = Object.create(null);
    (config.controls || []).forEach(function (c) {
      var wrap = el('div', { class: 'dx-shell-ctrl', 'data-dx-ctrl-wrap': c.id });
      if (c.kind === 'slider') {
        var top = el('div', { class: 'dx-shell-ctrl-top' });
        top.appendChild(el('label', { for: c.id }, c.label));
        var disp = el('b', { id: c.id + '-val' }, String(c.value != null ? c.value : c.min));
        top.appendChild(disp);
        var inpAttrs = {
          id: c.id,
          type: 'range',
          min: c.min,
          max: c.max,
          step: c.step != null ? c.step : 1,
          value: c.value != null ? c.value : c.min,
          'aria-label': c.label,
        };
        if (c.paramKey) inpAttrs['data-dx-param'] = c.paramKey;
        if (c.unit) inpAttrs['data-dx-unit'] = c.unit;
        var inp = el('input', inpAttrs);
        inp.addEventListener('input', function () {
          onAction({ type: 'set', key: c.stateKey || c.id, value: Number(inp.value) });
        });
        wrap.appendChild(top);
        wrap.appendChild(inp);
        controlRefs[c.id] = { wrap: wrap, input: inp, display: disp, spec: c };
      } else if (c.kind === 'stepper') {
        var stop = el('div', { class: 'dx-shell-ctrl-top' });
        stop.appendChild(el('span', null, c.label));
        var row = el('div', { class: 'dx-shell-stepper' });
        var dec = el('button', { type: 'button', class: 'dx-shell-btn', id: c.decId || (c.id + '-dec') }, c.decLabel || '− 1');
        var sval = el('span', { class: 'dx-shell-stepper-val', id: c.id + '-val' }, '0');
        var inc = el('button', { type: 'button', class: 'dx-shell-btn is-primary', id: c.incId || (c.id + '-inc') }, c.incLabel || '+ 1');
        dec.addEventListener('click', function () { onAction({ type: c.decAction || 'dec', key: c.stateKey || c.id }); });
        inc.addEventListener('click', function () { onAction({ type: c.incAction || 'inc', key: c.stateKey || c.id }); });
        row.appendChild(dec);
        row.appendChild(sval);
        row.appendChild(inc);
        wrap.appendChild(stop);
        wrap.appendChild(row);
        controlRefs[c.id] = { wrap: wrap, dec: dec, inc: inc, display: sval, spec: c };
      } else if (c.kind === 'action') {
        var btn = el('button', { type: 'button', class: 'dx-shell-btn' + (c.primary ? ' is-primary' : ''), id: c.id }, c.label);
        btn.addEventListener('click', function () { onAction({ type: c.action || c.id }); });
        wrap.appendChild(btn);
        controlRefs[c.id] = { wrap: wrap, button: btn, spec: c };
      } else if (c.kind === 'presets') {
        wrap.appendChild(el('div', { class: 'dx-shell-ctrl-top' }, c.label));
        var prow = el('div', { class: 'dx-shell-presets' });
        var pbtns = [];
        (c.options || []).forEach(function (opt, idx) {
          var pb = el('button', { type: 'button', class: 'dx-shell-preset', id: opt.id || (c.id + '-opt-' + idx) }, opt.label);
          pb.addEventListener('click', function () { onAction({ type: 'set', key: c.stateKey || c.id, value: opt.value }); });
          prow.appendChild(pb);
          pbtns.push({ btn: pb, value: opt.value });
        });
        wrap.appendChild(prow);
        controlRefs[c.id] = { wrap: wrap, buttons: pbtns, spec: c };
      }
      controlsBody.appendChild(wrap);
    });

    // Engineering guardrail: verify shell outer structure was not removed or overwritten by stage logic.
    global.__MATHSTAGE_SHELL_INTACT__ = function () {
      if (!document.body.contains(root)) return { ok: false, reason: 'shell root removed' };
      if (!root.contains(stageRoot) || !root.contains(controlsBody) || !root.contains(resetBtn)) {
        return { ok: false, reason: 'shell core regions missing' };
      }
      if (progressBar && !root.contains(progressBar)) return { ok: false, reason: 'progress bar removed' };
      return { ok: true };
    };

    // Bridge StageShell-declared slider params & visible readouts into __DX_STAGE_STATE__ for data-dx-checks.
    {
      var readShellState = function () {
        var params = Object.create(null);
        Object.keys(controlRefs).forEach(function (id) {
          var ref = controlRefs[id];
          if (ref.spec.kind !== 'slider' || !ref.spec.paramKey || !ref.input.getClientRects().length) return;
          var n = ref.input.valueAsNumber;
          var lo = Number(ref.spec.min);
          var hi = Number(ref.spec.max);
          if (Number.isFinite(n) && n >= lo && n <= hi) params[ref.spec.paramKey] = n;
        });
        var obs = Object.create(null);
        Object.keys(readoutEls).forEach(function (k) {
          var item = readoutEls[k];
          var outKey = item.spec.outputKey;
          if (!outKey) return;
          var elNode = item.val;
          if (!elNode.getClientRects().length || getComputedStyle(elNode).visibility !== 'visible') return;
          var text = (elNode.textContent || '').trim();
          if (text === '未定义' || text === 'undefined') obs[outKey] = null;
          else if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(text) && Math.abs(Number(text)) <= 1e12) {
            obs[outKey] = Number(text);
          }
        });
        return { version: 2, parameters: params, observations: obs };
      };
      readValues = readShellState;
    }

    return {
      stageRoot: stageRoot,
      setActionHandler: function (fn) { onAction = fn; },
      dispatch: function (action) { if (typeof onAction === 'function') onAction(action); },
      setReadouts: function (map) {
        if (!map || typeof map !== 'object') return;
        var kit = global.MathStageKit;
        Object.keys(readoutEls).forEach(function (k) {
          if (!Object.prototype.hasOwnProperty.call(map, k)) return;
          var item = readoutEls[k];
          var raw = map[k];
          item.val.textContent = kit && typeof kit.formatValue === 'function'
            ? kit.formatValue(raw, { digits: item.spec.digits, key: k })
            : (raw === undefined || raw === null ? '—' : String(raw));
        });
      },
      render: function (state, derived) {
        var stageIndex = typeof derived.stageIndex === 'number' ? derived.stageIndex : 0;
        guideIndex = stageIndex;
        stageChips.forEach(function (chip, idx) {
          chip.classList.toggle('is-active', idx === stageIndex);
          chip.classList.toggle('is-done', idx < stageIndex);
        });
        captionBar.innerHTML = '';
        if (derived.stageTitle) captionBar.appendChild(el('strong', null, derived.stageTitle));
        var expCapSpan = el('span');
        renderRichText(expCapSpan, derived.caption || '');
        captionBar.appendChild(expCapSpan);

        if (derived.controlsTitle) controlsHeading.textContent = derived.controlsTitle;
        renderRichText(statusBox, derived.statusText || '');
        statusBox.style.display = derived.statusText ? '' : 'none';
        statusBox.className = 'dx-shell-status' + (derived.statusTone === 'ok' ? ' is-ok' : derived.statusTone === 'warn' ? ' is-warn' : '');

        var kit = global.MathStageKit;
        var readouts = derived.readouts || {};
        Object.keys(readoutEls).forEach(function (k) {
          var item = readoutEls[k];
          var raw = readouts[k];
          var txt = kit && typeof kit.formatValue === 'function'
            ? kit.formatValue(raw, { digits: item.spec.digits, key: k })
            : (raw === undefined || raw === null ? '—' : String(raw));
          item.val.textContent = txt;
        });

        var ctrlState = derived.controls || {};
        Object.keys(controlRefs).forEach(function (id) {
          var ref = controlRefs[id];
          var cs = ctrlState[id] || {};
          var visible = cs.visible !== undefined ? Boolean(cs.visible) : true;
          ref.wrap.style.display = visible ? '' : 'none';
          if (ref.spec.kind === 'slider') {
            if (cs.value !== undefined) ref.input.value = String(cs.value);
            if (cs.disabled !== undefined) ref.input.disabled = Boolean(cs.disabled);
            var u = ref.spec.unit ? (' ' + ref.spec.unit) : '';
            ref.display.textContent = (cs.display !== undefined ? cs.display : ref.input.value) + u;
          } else if (ref.spec.kind === 'stepper') {
            ref.dec.disabled = Boolean(cs.decDisabled);
            ref.inc.disabled = Boolean(cs.incDisabled);
            ref.display.textContent = cs.display !== undefined ? String(cs.display) : String(cs.value != null ? cs.value : 0);
          } else if (ref.spec.kind === 'action') {
            if (cs.label) ref.button.textContent = cs.label;
            ref.button.disabled = Boolean(cs.disabled);
          } else if (ref.spec.kind === 'presets') {
            ref.buttons.forEach(function (pb) {
              pb.btn.classList.toggle('is-on', pb.value === cs.value);
              pb.btn.disabled = Boolean(cs.disabled);
            });
          }
        });

        if (retryBtn) {
          retryBtn.style.display = derived.canRetryStage ? '' : 'none';
        }
      },
    };
  }

  global.MathStageShell = {
    version: 'v4-proto-2',
    mount: mount,
    teachingPosition: teachingPosition,
    teachingManifest: teachingManifest,
    readValues: function () { return readValues && readValues(); },
  };
})(window);
