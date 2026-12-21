/* Duxue MathStage v4 Golden Template: buoyancy-caochong (6-stage deterministic buoyancy experiment). */
(function (global) {
  'use strict';

  function mountBuoyancyCaochong(container, cfg) {
    var kit = global.MathStageKit;
    var shellApi = global.MathStageShell;
    if (!kit || !shellApi) throw new Error('StageKit and StageShell are required');

    var RHO = 1000;
    var G = 9.8;
    var boatMass = Number(cfg.boat_mass_kg || 800);
    var targetMass = Number(cfg.target_mass_kg || 2000);
    var area = Number(cfg.hull_area_m2 || 4.0);
    var hullH = Number(cfg.hull_height_m || 0.9);
    var presets = Array.isArray(cfg.stone_presets_kg) && cfg.stone_presets_kg.length
      ? cfg.stone_presets_kg.map(Number)
      : [50, 100, 200];
    var maxStones = Number(cfg.max_stones || 60);
    var subjectName = String(cfg.subject_name || '大象');
    var itemName = String(cfg.weight_item_name || '石头');
    var showFormula = Boolean(cfg.show_formula);
    var maxLoadKg = Math.floor(RHO * area * hullH * 0.94 - boatMass);

    function draftOf(loadKg) {
      return (boatMass + loadKg) / (RHO * area);
    }

    var targetDraft = draftOf(targetMass);
    var initialState = {
      stage: 0, // 0:空船 1:上船 2:划线 3:离船 4:装石 5:迁移再试
      onBoard: false,
      marked: false,
      markFromBottom: 0,
      stoneMass: presets[0],
      stones: 0,
      alignedOnce: false,
    };

    var shell = shellApi.mount(container, {
      composition: 'continuous_scene',
      controlsTitle: '当前操作',
      stages: [
        { id: 'observe', label: '观察空船' },
        { id: 'board', label: subjectName + '上船' },
        { id: 'mark', label: '做水线记号' },
        { id: 'unload', label: subjectName + '离船' },
        { id: 'stones', label: '装载' + itemName },
        { id: 'explore', label: '换重验证' },
      ],
      readouts: [
        { key: 'load', label: '船上载重', unit: 'kg', outputKey: 'load_kg', digits: 0 },
        { key: 'draft', label: '吃水深度', unit: 'm', outputKey: 'draft_m', digits: 3 },
        { key: 'boatY', label: '船底世界高度', unit: 'm', outputKey: 'boat_bottom_y', digits: 3 },
        { key: 'gap', label: '相对红线差', unit: 'm', outputKey: 'mark_gap_m', digits: 3 },
      ],
      controls: [
        { id: 'act-board', kind: 'action', label: '让' + subjectName + '上船', primary: true, action: 'board' },
        { id: 'act-mark', kind: 'action', label: '在船身水面处画红线', primary: true, action: 'mark' },
        { id: 'act-unload', kind: 'action', label: '牵' + subjectName + '下船', primary: true, action: 'unload' },
        { id: 'act-start-stones', kind: 'action', label: '开始往船上装' + itemName, primary: true, action: 'start_stones' },
        {
          id: 'ctrl-stones',
          kind: 'stepper',
          label: itemName + '数量',
          decId: 'stone-dec',
          incId: 'stone-inc',
          decLabel: '− 1 块',
          incLabel: '+ 1 块',
          decAction: 'dec_stone',
          incAction: 'inc_stone',
        },
        { id: 'act-fill-target', kind: 'action', label: '补齐至水线对照', primary: false, action: 'fill_exact' },
        { id: 'act-explore', kind: 'action', label: '进入「换重验证」', primary: true, action: 'enter_explore' },
        {
          id: 'ctrl-stone-mass',
          kind: 'presets',
          label: '切换每块' + itemName + '重量',
          stateKey: 'stoneMass',
          options: presets.map(function (w, i) {
            return { id: 'preset-mass-' + i, label: w + ' kg / 块', value: w };
          }),
        },
      ],
    });

    // Fixed world coordinates (y UP! water surface at y = 0, water depth down to -1.1m, air up to +1.3m).
    var world = kit.createWorld({
      container: shell.stageRoot,
      width: 720,
      height: 410,
      xRange: [-3.2, 3.2],
      yRange: [-1.15, 1.35],
      ariaLabel: '曹冲称象浮力互动舞台',
    });

    function update(st, action) {
      var next = Object.assign({}, st);
      if (action.type === 'retry_stage') {
        if (next.stage >= 4) {
          next.stones = 0;
        } else if (next.stage === 3) {
          next.onBoard = true;
          next.stage = 2;
        } else if (next.stage === 2) {
          next.marked = false;
          next.markFromBottom = 0;
          next.stage = 1;
        } else if (next.stage === 1) {
          next.onBoard = false;
          next.stage = 0;
        }
        return next;
      }
      if (action.type === 'board' && next.stage === 0) {
        next.onBoard = true;
        next.stage = 1;
      } else if (action.type === 'mark' && next.stage === 1) {
        next.marked = true;
        next.markFromBottom = targetDraft;
        next.stage = 2;
      } else if (action.type === 'unload' && next.stage === 2) {
        next.onBoard = false;
        next.stage = 3;
      } else if (action.type === 'start_stones' && next.stage === 3) {
        next.stones = 0;
        next.stage = 4;
      } else if (action.type === 'inc_stone' && next.stage >= 4) {
        var maxCount = Math.min(maxStones, Math.floor(maxLoadKg / next.stoneMass));
        if (next.stones < maxCount) next.stones += 1;
      } else if (action.type === 'dec_stone' && next.stage >= 4) {
        if (next.stones > 0) next.stones -= 1;
      } else if (action.type === 'fill_exact' && next.stage >= 4) {
        var exact = Math.round(targetMass / next.stoneMass);
        var limit = Math.min(maxStones, Math.floor(maxLoadKg / next.stoneMass));
        next.stones = kit.clamp(exact, 0, limit);
      } else if (action.type === 'enter_explore' && next.stage === 4) {
        next.stage = 5;
        if (presets.length > 1) {
          next.stoneMass = presets[1];
          next.stones = 0;
        }
      } else if (action.type === 'set' && action.key === 'stoneMass' && next.stage === 5) {
        next.stoneMass = Number(action.value);
        next.stones = 0;
      }
      var curLoad = next.onBoard ? targetMass : (next.stage >= 4 ? next.stones * next.stoneMass : 0);
      if (next.marked && !next.onBoard && Math.abs(draftOf(curLoad) - next.markFromBottom) < 1e-6) {
        next.alignedOnce = true;
      }
      return next;
    }

    function compute(st) {
      var loadKg = st.onBoard ? targetMass : (st.stage >= 4 ? st.stones * st.stoneMass : 0);
      var draft = draftOf(loadKg);
      // In y-UP world coords with water surface at y = 0:
      // sinking means boatBottomY goes MORE NEGATIVE (-draft), deckY = boatBottomY + hullH > 0!
      var boatBottomY = -draft;
      var deckY = boatBottomY + hullH;
      var markWorldY = st.marked ? (boatBottomY + st.markFromBottom) : null;
      var gap = st.marked ? (draft - st.markFromBottom) : kit.pending('未划线');
      var aligned = st.marked && !st.onBoard && Math.abs(draft - st.markFromBottom) < 1e-6;
      var maxCount = Math.min(maxStones, Math.floor(maxLoadKg / st.stoneMass));

      var titles = [
        '第 1 步 · 观察空船',
        '第 2 步 · ' + subjectName + '上船',
        '第 3 步 · 记下水线',
        '第 4 步 · ' + subjectName + '离船',
        '第 5 步 · 逐块装' + itemName,
        '第 6 步 · 换重验证',
      ];
      var captions = [
        '空船浮在水面，水面稳定在 0 m 处。点击下方按钮让' + subjectName + '上船，观察船身往哪个方向移动。',
        subjectName + '上船后总重增加，船体明显向下沉！现在沿着水面在船身上画一条红线。',
        '红线已刻在船身上（距船底 ' + targetDraft.toFixed(3) + ' m），接下来牵' + subjectName + '下船。',
        subjectName + '离船后船体向上浮起，红线跟着船身升到水面之上。开始往船上放' + itemName + '吧。',
        aligned
          ? '水面正好回到红线！' + st.stones + ' 块 × ' + st.stoneMass + ' kg = ' + loadKg + ' kg，与' + subjectName + '体重完全相等。'
          : (draft < st.markFromBottom
            ? '每加 1 块' + itemName + '，船就往下沉一点；若放多了可以点「− 1 块」取回。'
            : '放多了！红线已经沉到水下，点「− 1 块」取出多余' + itemName + '。'),
        aligned
          ? '换了 ' + st.stoneMass + ' kg 的' + itemName + '，只需 ' + st.stones + ' 块就回到红线——块数变了，总重仍是 ' + loadKg + ' kg！'
          : '切换每块' + itemName + '的重量再配平到红线，看看块数怎么变、总重变不变。',
      ];

      var statusText = '';
      var statusTone = '';
      if (st.stage >= 4) {
        if (aligned) {
          statusTone = 'ok';
          statusText = showFormula
            ? '水线重合：V排相同 → F浮 = ρ水 g V排 相同 → 总载重 ' + loadKg + ' kg = ' + subjectName + '重 ' + targetMass + ' kg。'
            : '水面正好回到红线！' + itemName + '总重 ' + loadKg + ' kg = ' + subjectName + '重量 ' + targetMass + ' kg。';
        } else if (draft < st.markFromBottom) {
          statusTone = 'warn';
          statusText = '当前 ' + st.stones + ' 块共 ' + loadKg + ' kg，还差 ' + (targetMass - loadKg) + ' kg 回到红线。';
        } else {
          statusTone = 'warn';
          statusText = '当前 ' + st.stones + ' 块共 ' + loadKg + ' kg，超出 ' + (loadKg - targetMass) + ' kg，请减少' + itemName + '。';
        }
      } else if (showFormula) {
        statusText = '漂浮平衡：F浮 = (m船 + m载) g = ' + Math.round((boatMass + loadKg) * G) + ' N。';
      }

      return {
        stageIndex: st.stage,
        stageTitle: titles[st.stage],
        caption: captions[st.stage],
        statusText: statusText,
        statusTone: statusTone,
        canRetryStage: st.stage >= 1,
        loadKg: loadKg,
        draft: draft,
        boatBottomY: boatBottomY,
        deckY: deckY,
        markWorldY: markWorldY,
        aligned: aligned,
        readouts: {
          load: loadKg,
          draft: draft,
          boatY: boatBottomY,
          gap: gap,
        },
        controls: {
          'act-board': { visible: st.stage === 0 },
          'act-mark': { visible: st.stage === 1 },
          'act-unload': { visible: st.stage === 2 },
          'act-start-stones': { visible: st.stage === 3 },
          'ctrl-stones': {
            visible: st.stage >= 4,
            value: st.stones,
            display: st.stones + ' 块 (' + st.stoneMass + 'kg)',
            decDisabled: st.stones <= 0,
            incDisabled: st.stones >= maxCount,
          },
          'act-fill-target': { visible: st.stage >= 4 && !aligned },
          'act-explore': { visible: st.stage === 4 && st.alignedOnce },
          'ctrl-stone-mass': { visible: st.stage === 5, value: st.stoneMass },
        },
      };
    }

    function draw(st, d) {
      world.clear();
      // Sky & water (fixed reference at y = 0)
      world.rect(-3.2, -1.15, 6.4, 1.15, { fill: '#dbeafe', 'data-dx-object': 'water' });
      world.line(-3.2, 0, 3.2, 0, { stroke: kit.COLORS.known, 'stroke-width': 2.4, 'data-dx-object': 'waterline' });
      world.label(-2.85, 0.08, '水面 (0 m)', { fill: kit.COLORS.known, anchor: 'start', fontSize: 12, bold: true });

      // Boat hull in world coords (trapezoid from boatBottomY up to deckY)
      var bl = world.toPx(-1.35, d.boatBottomY);
      var br = world.toPx(1.35, d.boatBottomY);
      var tl = world.toPx(-1.65, d.deckY);
      var tr = world.toPx(1.65, d.deckY);
      world.add('polygon', {
        points: [tl.x, tl.y, tr.x, tr.y, br.x, br.y, bl.x, bl.y].map(function (v) { return v.toFixed(1); }).join(' '),
        fill: '#f1f5f9',
        stroke: kit.COLORS.ink,
        'stroke-width': 2.2,
        'data-dx-object': 'boat_hull',
      });
      // Explicit boat bottom line for geometric inspection
      world.line(-1.35, d.boatBottomY, 1.35, d.boatBottomY, {
        stroke: kit.COLORS.ink,
        'stroke-width': 3,
        'data-dx-object': 'boat_bottom',
      });

      // Submerged water-displacement highlight (from boatBottomY up to y=0)
      world.rect(-1.32, d.boatBottomY, 2.64, d.draft, {
        fill: kit.COLORS.water,
        'fill-opacity': 0.35,
        stroke: kit.COLORS.accent,
        'stroke-dasharray': '4 3',
      });

      // Red waterline mark fixed to hull local height
      if (st.marked && d.markWorldY !== null) {
        world.line(-1.72, d.markWorldY, 1.72, d.markWorldY, {
          stroke: kit.COLORS.danger,
          'stroke-width': 3.2,
          'stroke-dasharray': '8 4',
          'data-dx-object': 'water_mark',
        });
        world.label(1.82, d.markWorldY, '红刻线', {
          fill: kit.COLORS.danger,
          anchor: 'start',
          bold: true,
          fontSize: 12,
          dy: 4,
        });
      }

      // Elephant (on shore when off boat, on deck when onBoard)
      if (st.onBoard) {
        var ep = world.toPx(0, d.deckY);
        var eg = world.add('g', { transform: 'translate(' + ep.x.toFixed(1) + ',' + ep.y.toFixed(1) + ')' });
        world.add('ellipse', { cx: 0, cy: -42, rx: 52, ry: 30, fill: '#94a3b8', stroke: '#334155', 'stroke-width': 1.8 }, eg);
        world.add('circle', { cx: -50, cy: -52, r: 21, fill: '#94a3b8', stroke: '#334155', 'stroke-width': 1.8 }, eg);
        world.add('rect', { x: -34, y: -16, width: 14, height: 16, rx: 3, fill: '#64748b' }, eg);
        world.add('rect', { x: -8, y: -16, width: 14, height: 16, rx: 3, fill: '#64748b' }, eg);
        world.add('rect', { x: 18, y: -16, width: 14, height: 16, rx: 3, fill: '#64748b' }, eg);
        world.label(0, d.deckY + 0.56, subjectName + ' (' + targetMass + ' kg)', { fill: '#1e293b', bold: true, fontSize: 12 });
      }

      // Stones stacked cleanly on deck
      if (st.stage >= 4 && st.stones > 0) {
        var cols = 8;
        var stoneW = 0.28;
        var stoneH = 0.12;
        for (var i = 0; i < Math.min(st.stones, 48); i++) {
          var col = i % cols;
          var row = Math.floor(i / cols);
          var sx = -1.2 + col * 0.31;
          var sy = d.deckY + row * (stoneH + 0.02);
          world.rect(sx, sy, stoneW, stoneH, {
            rx: 4,
            fill: '#64748b',
            stroke: '#1e293b',
            'stroke-width': 1,
          });
        }
      }

      // Vertical draft depth indicator on left (from 0 down to boatBottomY)
      world.line(-2.15, 0, -2.15, d.boatBottomY, { stroke: kit.COLORS.ink, 'stroke-width': 1.6 });
      world.line(-2.24, 0, -2.06, 0, { stroke: kit.COLORS.ink, 'stroke-width': 1.6 });
      world.line(-2.24, d.boatBottomY, -2.06, d.boatBottomY, { stroke: kit.COLORS.ink, 'stroke-width': 1.6 });
      world.label(-2.28, d.boatBottomY / 2, '吃水 ' + d.draft.toFixed(2) + 'm', {
        anchor: 'end',
        fill: kit.COLORS.ink,
        fontSize: 12,
        bold: true,
        dy: 4,
      });

      // Buoyancy force arrow pointing UP in world coords
      var forceN = Math.round((boatMass + d.loadKg) * G);
      var arrowLen = 0.25 + (d.loadKg / Math.max(targetMass, 1)) * 0.35;
      world.arrow(2.35, -0.95, 2.35, -0.95 + arrowLen, {
        color: kit.COLORS.success,
        width: 3,
        label: '浮力 ' + forceN + ' N',
        labelDx: -10,
        anchor: 'end',
      });
    }

    return kit.run({
      shell: shell,
      initialState: initialState,
      update: update,
      compute: compute,
      draw: draw,
    });
  }

  global.MathStageTemplates = global.MathStageTemplates || {};
  global.MathStageTemplates.mountBuoyancyCaochong = mountBuoyancyCaochong;
})(window);
