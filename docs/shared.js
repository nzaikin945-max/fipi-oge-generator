const LS_VARIANTS = 'oge_static_variants_v2';
const LS_USED_QIDS = 'oge_static_used_qids_v2';
const LS_USED_ZIDS = 'oge_static_used_zids_v2';

let _bankCache = null;

async function loadBank() {
  if (_bankCache) return _bankCache;
  const res = await fetch('./bank.json');
  if (!res.ok) throw new Error('Не удалось загрузить базу заданий.');
  _bankCache = await res.json();
  return _bankCache;
}

function getStoredVariants() {
  return JSON.parse(localStorage.getItem(LS_VARIANTS) || '[]');
}

function getUsedQids() {
  return new Set(JSON.parse(localStorage.getItem(LS_USED_QIDS) || '[]'));
}

function getUsedZids() {
  return new Set(JSON.parse(localStorage.getItem(LS_USED_ZIDS) || '[]'));
}

function resetStaticHistory() {
  localStorage.removeItem(LS_USED_QIDS);
  localStorage.removeItem(LS_USED_ZIDS);
}

function pickRandom(arr) {
  return arr[Math.floor(Math.random() * arr.length)];
}

function normalizeAnswer(raw, qkind) {
  if (raw == null) return '';
  let s = String(raw).trim()
    .replace(/\./g, ',')
    .replace(/[−–—]/g, '-')
    .replace(/\s+/g, '');
  if (qkind === 'ILI_STD_SELECTN') {
    const digits = s.replace(/[^0-9]/g, '').split('').sort();
    return [...new Set(digits)].join('');
  }
  return s.toLowerCase();
}

function computeOgeGrade(total, geometry) {
  if (geometry < 2) {
    return {
      grade: 2,
      note: 'Не набран минимум по геометрии: нужно ≥ 2 баллов из заданий 15–19.',
    };
  }
  if (total < 8) {
    return {
      grade: 2,
      note: 'Для оценки «3» нужно набрать минимум 8 баллов (из них ≥ 2 по геометрии).',
    };
  }
  if (total <= 14) {
    return {
      grade: 3,
      note: 'Порог пройден. Для оценки «4» нужно от 15 баллов.',
    };
  }
  return {
    grade: 4,
    note: 'Отличный результат по Части 1. Для оценки «5» нужно ≥ 22 баллов с учётом заданий Части 2.',
  };
}

function checkVariantAnswers(variant, savedAnswers) {
  const results = {};
  let total = 0;
  let algebra = 0;
  let geometry = 0;

  for (let n = 1; n <= 19; n++) {
    const t = variant.tasks[String(n)];
    const userRaw = (savedAnswers['q' + n] || '').trim();
    const expectedRaw = t && t.answer != null ? String(t.answer).trim() : '';

    if (!expectedRaw) {
      results[n] = { status: 'unknown', user: userRaw, expected: '' };
      continue;
    }

    if (!userRaw) {
      results[n] = { status: 'empty', user: '', expected: expectedRaw };
      continue;
    }

    const qkind = (t && t.qkind) || 'ILI_STD_SHORT';
    const isCorrect = normalizeAnswer(userRaw, qkind) === normalizeAnswer(expectedRaw, qkind);
    results[n] = {
      status: isCorrect ? 'correct' : 'wrong',
      user: userRaw,
      expected: expectedRaw,
    };

    if (isCorrect) {
      total++;
      if (n <= 14) algebra++;
      else geometry++;
    }
  }

  const gradeInfo = computeOgeGrade(total, geometry);
  return {
    results,
    total,
    algebra,
    geometry,
    grade: gradeInfo.grade,
    note: gradeInfo.note,
  };
}

async function generateStaticVariant(avoidRepeats = true) {
  const bank = await loadBank();
  const usedQids = avoidRepeats ? getUsedQids() : new Set();
  const usedZids = avoidRepeats ? getUsedZids() : new Set();

  let blockPool = bank.blocks.filter(b => !usedZids.has(b.zid));
  if (!blockPool.length) blockPool = bank.blocks;
  const block = pickRandom(blockPool);

  const tasks = {};
  for (let n = 1; n <= 5; n++) {
    const list = block.tasks[String(n)] || [];
    const unused = list.filter(t => !usedQids.has(t.qid));
    const chosen = pickRandom(unused.length ? unused : list);
    tasks[String(n)] = chosen;
    usedQids.add(chosen.qid);
  }

  for (let n = 6; n <= 25; n++) {
    const list = bank.slots[String(n)] || [];
    const unused = list.filter(t => !usedQids.has(t.qid));
    const chosen = pickRandom(unused.length ? unused : list);
    tasks[String(n)] = chosen;
    usedQids.add(chosen.qid);
  }

  const variants = getStoredVariants();
  const nextNum = variants.length ? Math.max(...variants.map(v => v.variant_num)) + 1 : 1;
  const now = new Date();
  const createdAt = now.toLocaleString('ru-RU', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit'
  });

  const variant = {
    id: 'v_' + nextNum + '_' + Date.now(),
    variant_num: nextNum,
    created_at: createdAt,
    zid: block.zid,
    shared_html: block.shared_html,
    tasks,
  };

  variants.unshift(variant);
  localStorage.setItem(LS_VARIANTS, JSON.stringify(variants));
  if (avoidRepeats) {
    localStorage.setItem(LS_USED_QIDS, JSON.stringify([...usedQids]));
    usedZids.add(block.zid);
    localStorage.setItem(LS_USED_ZIDS, JSON.stringify([...usedZids]));
  }
  return variant;
}

function getVariantById(id) {
  const list = getStoredVariants();
  return list.find(v => v.id === id) || list[0] || null;
}

function renderReferenceMaterialsHtml() {
  const rows = [];
  for (let d = 1; d <= 9; d++) {
    let cells = '';
    for (let u = 0; u <= 9; u++) {
      const val = (d * 10 + u) ** 2;
      cells += `<td>${val}</td>`;
    }
    rows.push(`<tr><th>${d}</th>${cells}</tr>`);
  }
  const sqTable = `
    <table class="ref-sq-table">
      <tr><th rowspan="2">Десятки</th><th colspan="10">Единицы</th></tr>
      <tr>${[0,1,2,3,4,5,6,7,8,9].map(u => `<th>${u}</th>`).join('')}</tr>
      ${rows.join('')}
    </table>`;

  return `
    <div class="ref-materials">
      <h2>СПРАВОЧНЫЕ МАТЕРИАЛЫ</h2>
      <div class="ref-grid">
        <div class="ref-col">
          <h3>Алгебра</h3>
          <ul>
            <li>Формула корней квадратного уравнения <math><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi><mo>=</mo><mn>0</mn></math>:
              <math display="block"><mi>x</mi><mo>=</mo><mfrac><mrow><mo>−</mo><mi>b</mi><mo>±</mo><msqrt><mi>D</mi></msqrt></mrow><mrow><mn>2</mn><mi>a</mi></mrow></mfrac></math>, где <math><mi>D</mi><mo>=</mo><msup><mi>b</mi><mn>2</mn></msup><mo>−</mo><mn>4</mn><mi>a</mi><mi>c</mi></math>.
            </li>
            <li>Если квадратный трёхчлен <math><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi></math> имеет два корня <math><msub><mi>x</mi><mn>1</mn></msub></math> и <math><msub><mi>x</mi><mn>2</mn></msub></math>, то
              <math display="block"><mi>a</mi><msup><mi>x</mi><mn>2</mn></msup><mo>+</mo><mi>b</mi><mi>x</mi><mo>+</mo><mi>c</mi><mo>=</mo><mi>a</mi><mo>(</mo><mi>x</mi><mo>−</mo><msub><mi>x</mi><mn>1</mn></msub><mo>)</mo><mo>(</mo><mi>x</mi><mo>−</mo><msub><mi>x</mi><mn>2</mn></msub><mo>)</mo></math>.
            </li>
            <li>Формула <math><mi>n</mi></math>-го члена арифметической прогрессии: <math><msub><mi>a</mi><mi>n</mi></msub><mo>=</mo><msub><mi>a</mi><mn>1</mn></msub><mo>+</mo><mi>d</mi><mo>(</mo><mi>n</mi><mo>−</mo><mn>1</mn><mo>)</mo></math>.</li>
            <li>Сумма первых <math><mi>n</mi></math> членов арифметической прогрессии: <math><msub><mi>S</mi><mi>n</mi></msub><mo>=</mo><mfrac><mrow><mo>(</mo><msub><mi>a</mi><mn>1</mn></msub><mo>+</mo><msub><mi>a</mi><mi>n</mi></msub><mo>)</mo><mi>n</mi></mrow><mn>2</mn></mfrac></math>.</li>
            <li>Формула <math><mi>n</mi></math>-го члена геометрической прогрессии: <math><msub><mi>b</mi><mi>n</mi></msub><mo>=</mo><msub><mi>b</mi><mn>1</mn></msub><mo>⋅</mo><msup><mi>q</mi><mrow><mi>n</mi><mo>−</mo><mn>1</mn></mrow></msup></math>.</li>
            <li>Сумма первых <math><mi>n</mi></math> членов геометрической прогрессии: <math><msub><mi>S</mi><mi>n</mi></msub><mo>=</mo><mfrac><mrow><mo>(</mo><msup><mi>q</mi><mi>n</mi></msup><mo>−</mo><mn>1</mn><mo>)</mo><msub><mi>b</mi><mn>1</mn></msub></mrow><mrow><mi>q</mi><mo>−</mo><mn>1</mn></mrow></mfrac></math>.</li>
          </ul>
          <div class="ref-sub">Таблица квадратов двузначных чисел</div>
          ${sqTable}
        </div>
        <div class="ref-col">
          <h3>Геометрия</h3>
          <ul>
            <li>Средняя линия треугольника параллельна одной из его сторон и равна половине этой стороны.</li>
            <li>Средняя линия трапеции параллельна основаниям и равна их полусумме.</li>
            <li>Радиус описанной около правильного треугольника окружности: <math><mi>R</mi><mo>=</mo><mfrac><msqrt><mn>3</mn></msqrt><mn>3</mn></mfrac><mi>a</mi></math>; вписанной: <math><mi>r</mi><mo>=</mo><mfrac><msqrt><mn>3</mn></msqrt><mn>6</mn></mfrac><mi>a</mi></math>.</li>
            <li>Длина окружности: <math><mi>C</mi><mo>=</mo><mn>2</mn><mi>π</mi><mi>R</mi></math>. Площадь круга: <math><mi>S</mi><mo>=</mo><mi>π</mi><msup><mi>R</mi><mn>2</mn></msup></math>.</li>
            <li>Площадь параллелограмма: <math><mi>S</mi><mo>=</mo><mi>a</mi><mi>h</mi></math> или <math><mi>S</mi><mo>=</mo><mi>a</mi><mi>b</mi><mi>sin</mi><mi>γ</mi></math>.</li>
            <li>Площадь треугольника: <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>a</mi><mi>h</mi></math> или <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><mi>a</mi><mi>b</mi><mi>sin</mi><mi>γ</mi></math>.</li>
            <li>Площадь трапеции: <math><mi>S</mi><mo>=</mo><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mn>2</mn></mfrac><mo>⋅</mo><mi>h</mi></math>. Площадь ромба: <math><mi>S</mi><mo>=</mo><mfrac><mn>1</mn><mn>2</mn></mfrac><msub><mi>d</mi><mn>1</mn></msub><msub><mi>d</mi><mn>2</mn></msub></math>.</li>
            <li>Прямоугольный треугольник: <math><msup><mi>a</mi><mn>2</mn></msup><mo>+</mo><msup><mi>b</mi><mn>2</mn></msup><mo>=</mo><msup><mi>c</mi><mn>2</mn></msup></math>; <math><mi>sin</mi><mi>α</mi><mo>=</mo><mfrac><mi>a</mi><mi>c</mi></mfrac></math>, <math><mi>cos</mi><mi>α</mi><mo>=</mo><mfrac><mi>b</mi><mi>c</mi></mfrac></math>, <math><mi>tg</mi><mi>α</mi><mo>=</mo><mfrac><mi>a</mi><mi>b</mi></mfrac></math>.</li>
            <li>Теорема синусов: <math><mfrac><mi>a</mi><mrow><mi>sin</mi><mi>A</mi></mrow></mfrac><mo>=</mo><mfrac><mi>b</mi><mrow><mi>sin</mi><mi>B</mi></mrow></mfrac><mo>=</mo><mfrac><mi>c</mi><mrow><mi>sin</mi><mi>C</mi></mrow></mfrac><mo>=</mo><mn>2</mn><mi>R</mi></math>.</li>
            <li>Теорема косинусов: <math><msup><mi>a</mi><mn>2</mn></msup><mo>=</mo><msup><mi>b</mi><mn>2</mn></msup><mo>+</mo><msup><mi>c</mi><mn>2</mn></msup><mo>−</mo><mn>2</mn><mi>b</mi><mi>c</mi><mi>cos</mi><mi>A</mi></math>.</li>
          </ul>
          <div class="ref-sub">Значения тригонометрических функций</div>
          <table class="ref-trig-table">
            <tr><th><i>&alpha;</i></th><th>30&deg;</th><th>45&deg;</th><th>60&deg;</th></tr>
            <tr><th>sin <i>&alpha;</i></th><td><math><mfrac><mn>1</mn><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>2</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>2</mn></mfrac></math></td></tr>
            <tr><th>cos <i>&alpha;</i></th><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><msqrt><mn>2</mn></msqrt><mn>2</mn></mfrac></math></td><td><math><mfrac><mn>1</mn><mn>2</mn></mfrac></math></td></tr>
            <tr><th>tg <i>&alpha;</i></th><td><math><mfrac><msqrt><mn>3</mn></msqrt><mn>3</mn></mfrac></math></td><td>1</td><td><math><msqrt><mn>3</mn></msqrt></math></td></tr>
          </table>
        </div>
      </div>
    </div>`;
}

function buildAnswerKeyHtml(variant) {
  const rows = [];
  for (let n = 1; n <= 19; n++) {
    const t = variant.tasks[String(n)];
    const ans = t && t.answer ? t.answer : '—';
    const qid = t ? t.qid : '';
    rows.push(`<tr><td>${n}</td><td><strong>${ans}</strong></td><td class="fipi-id">${qid}</td></tr>`);
  }
  return `
    <div class="answers-section">
      <div class="part-title">Ответы к заданиям Части 1</div>
      <table class="answers-table">
        <tr><th>№ задания</th><th>Ответ</th><th>ФИПИ ID</th></tr>
        ${rows.join('')}
      </table>
    </div>`;
}

function buildKimBodyHtml(variant, includeAnswers = false) {
  const renderTask = (n, isPart2) => {
    const t = variant.tasks[String(n)];
    if (!t) return '';
    const vHtml = t.variants_html ? `<div class="variants-block">${t.variants_html}</div>` : '';
    const ans = isPart2 ? '' : '<div class="answer-line">Ответ: <span class="answer-box"></span></div>';
    return `
      <div class="task">
        <div class="task-head">
          <div><span class="task-num">${n}</span></div>
          <span class="fipi-id">ФИПИ ID: ${t.qid}</span>
        </div>
        <div class="task-body">${t.body_html}</div>
        ${vHtml}
        ${ans}
      </div>`;
  };

  let t15 = '', t619 = '', t2025 = '';
  for (let n = 1; n <= 5; n++) t15 += renderTask(n, false);
  for (let n = 6; n <= 19; n++) t619 += renderTask(n, false);
  for (let n = 20; n <= 25; n++) t2025 += renderTask(n, true);

  return `
    <div class="header-box">
      <div class="sub">Основной государственный экзамен по МАТЕМАТИКЕ</div>
      <h1>КОНТРОЛЬНЫЕ ИЗМЕРИТЕЛЬНЫЕ МАТЕРИАЛЫ</h1>
      <div class="variant-meta">9 класс &bull; Вариант № ${variant.variant_num} (ФИПИ)</div>
    </div>
    <div class="instructions">
      <h2>Инструкция по выполнению работы</h2>
      <p>Экзаменационная работа состоит из двух частей, включающих в себя 25 заданий. Часть 1 содержит 19 заданий, часть 2 содержит 6 заданий с развёрнутым ответом.</p>
      <p>На выполнение экзаменационной работы по математике отводится 3 часа 55 минут (235 минут).</p>
      <p>Ответы к заданиям 7 и 13 запишите в бланк ответов № 1 в виде одной цифры, которая соответствует номеру правильного ответа. Для остальных заданий части 1 ответом является число или последовательность цифр. Если в ответе получена обыкновенная дробь, обратите её в десятичную.</p>
      <p>Решения заданий части 2 и ответы к ним запишите на бланке ответов № 2. Задания можно выполнять в любом порядке. Текст задания переписывать не надо, необходимо только указать его номер.</p>
    </div>
    ${renderReferenceMaterialsHtml()}
    <div class="part-title">Часть 1</div>
    <div class="part-note">Ответами к заданиям 1–19 являются число или последовательность цифр, которые следует записать в БЛАНК ОТВЕТОВ № 1.</div>
    <div class="context-block">${variant.shared_html}</div>
    ${t15}
    ${t619}
    <div class="part-title">Часть 2</div>
    <div class="part-note">При выполнении заданий 20–25 используйте БЛАНК ОТВЕТОВ № 2. Сначала укажите номер задания, а затем запишите его решение и ответ.</div>
    ${t2025}
    ${includeAnswers ? buildAnswerKeyHtml(variant) : ''}
  `;
}

async function downloadStandaloneVariant(variant, includeAnswers = false) {
  const wrapper = document.createElement('div');
  wrapper.innerHTML = buildKimBodyHtml(variant, includeAnswers);

  const imgs = Array.from(wrapper.querySelectorAll('img'));
  await Promise.all(imgs.map(async img => {
    const src = img.getAttribute('src');
    if (!src || src.startsWith('data:')) return;
    try {
      const resp = await fetch(src);
      const blob = await resp.blob();
      const dataUrl = await new Promise(resolve => {
        const fr = new FileReader();
        fr.onload = () => resolve(fr.result);
        fr.readAsDataURL(blob);
      });
      img.setAttribute('src', dataUrl);
    } catch (e) {}
  }));

  const fullDoc = `<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8">
  <title>ОГЭ 2027. Математика. Вариант № ${variant.variant_num}</title>
  <style>
    body { margin: 0; padding: 24px 16px; background: #e5e7eb; color: #111827; font-family: "Times New Roman", serif; font-size: 16px; line-height: 1.48; }
    .page { max-width: 820px; margin: 0 auto; background: #fff; padding: 40px 48px; }
    .header-box { border: 2px solid #1f2937; padding: 14px 18px; text-align: center; margin-bottom: 18px; }
    .header-box .sub { font-size: 13px; text-transform: uppercase; color: #4b5563; }
    .header-box h1 { margin: 4px 0; font-size: 22px; }
    .instructions, .ref-materials { border: 1px solid #1f2937; padding: 14px 18px; margin-bottom: 20px; font-size: 14px; }
    .ref-materials { page-break-after: always; }
    .ref-materials h2, .instructions h2 { margin: 0 0 10px; text-align: center; font-size: 16px; }
    .ref-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .ref-sq-table, .ref-trig-table { width: 100%; border-collapse: collapse; font-size: 11px; text-align: center; }
    .ref-sq-table th, .ref-sq-table td, .ref-trig-table th, .ref-trig-table td { border: 1px solid #1f2937; padding: 2px 4px; }
    .part-title { text-align: center; font-size: 18px; font-weight: bold; margin: 24px 0 8px; padding-top: 10px; border-top: 2px solid #1f2937; text-transform: uppercase; }
    .part-note { font-style: italic; font-size: 14px; margin-bottom: 16px; }
    .context-block { border-left: 3px solid #1f2937; padding: 10px 14px; margin-bottom: 18px; }
    .task { margin-bottom: 18px; padding-bottom: 12px; border-bottom: 1px dashed #d1d5db; break-inside: avoid; }
    .task-head { display: flex; justify-content: space-between; margin-bottom: 6px; }
    .task-num { border: 1.5px solid #1f2937; padding: 1px 8px; font-weight: bold; }
    .fipi-id { font-family: monospace; font-size: 11.5px; color: #6b7280; }
    .answer-line { margin-top: 10px; }
    .answer-box { display: inline-block; min-width: 140px; border-bottom: 1.5px solid #1f2937; height: 18px; }
    .answers-section { page-break-before: always; }
    .answers-table { width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 14px; }
    .answers-table th, .answers-table td { border: 1px solid #1f2937; padding: 6px 10px; text-align: center; }
    img { max-width: 100%; height: auto; }
    @media print { body { background: #fff; padding: 0; } .page { padding: 15mm; } }
  </style>
</head>
<body><div class="page">${wrapper.innerHTML}</div></body>
</html>`;

  const blob = new Blob([fullDoc], { type: 'text/html;charset=utf-8' });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = `OGE_Variant_${variant.variant_num}.html`;
  a.click();
}
