"use strict";

const workspace = document.querySelector("#workspace");
const content = document.querySelector("#content");
const feedback = document.querySelector("#feedback");
const csrf = document.querySelector("#csrf input").value;
const rubles = new Intl.NumberFormat("ru-RU", {style: "currency", currency: "RUB"});
const stamp = new Intl.DateTimeFormat("ru-RU", {dateStyle: "medium", timeStyle: "short"});
const money = value => rubles.format(Number(value));
const time = value => stamp.format(new Date(value));
const escape = value => String(value ?? "").replace(/[&<>"']/g, char => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[char]);
const cardUrl = id => `/requests/${id}/`;
const requestUrl = id => `/api/requests/${id}/`;

const descriptions = {
  equipment: "Компьютеры, мониторы и другая техника",
  virtual: "vCPU, RAM, HDD и период проекта",
  software: "Покупка и продление лицензий",
  waf: "Защита опубликованных сервисов",
  llm: "Пользователи, токены и рабочие дни",
  neuro: "Именные лицензии на Нейрошлюз",
};

const labels = {
  title: "Тема заявки", description: "Обоснование", planning_year: "Год планирования",
  item_name: "Наименование", quantity: "Количество", unit_price: "Цена за единицу",
  purchase_quarter: "Квартал закупки", is_domestic: "Отечественный реестр",
  equipment_type: "Вид оборудования", software_type: "Тип ПО", start_date: "Дата начала",
  end_date: "Дата окончания", virtual_resource_details: "Конфигурация ВМ", resource_pool: "Пул ресурсов",
  vcpu: "vCPU", ram_gb: "RAM", hdd_gb: "HDD", tokens_per_day: "Токенов в день",
  working_days: "Рабочие дни", comment: "Комментарий", fulfilled_quantity: "Фактическое количество",
};

let metadata;
let requestId = workspace.dataset.requestId;
let requestRow;
let draft;
let quoteResult;
let step = 0;
const selected = new Set();

function errorLines(value, path = "") {
  if (typeof value === "string") return [path ? `${path} — ${value}` : value];
  if (Array.isArray(value)) {
    return value.flatMap((entry, index) => errorLines(entry, path === "items" ? `Позиция ${index + 1}` : path));
  }
  return Object.entries(value ?? {}).flatMap(([key, entry]) => {
    const label = labels[key] ?? (["detail", "non_field_errors", "resources"].includes(key) ? "" : key);
    return errorLines(entry, [path, label].filter(Boolean).join(" · "));
  });
}

async function api(url, method = "GET", data) {
  const options = {method, headers: {Accept: "application/json"}};
  if (data !== undefined) {
    options.headers["Content-Type"] = "application/json";
    options.headers["X-CSRFToken"] = csrf;
    options.body = JSON.stringify(data);
  }
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body ? errorLines(body).join("\n") : "Сервис недоступен. Повторите попытку.");
  }
  return response.json();
}

function notice(message = "", tone = "") {
  feedback.textContent = message;
  feedback.className = `notice ${tone}`;
  feedback.hidden = !message;
  if (tone === "error") feedback.scrollIntoView({block: "nearest"});
}

function navigate(id, message) {
  sessionStorage.setItem("planning-feedback", message);
  location.assign(cardUrl(id));
}

function pill(code, label) {
  return `<span class="status ${escape(code)}">${escape(label)}</span>`;
}

function categoryName(code) {
  return metadata.categories.find(([key]) => key === code)?.[1] ?? code;
}

function rowsTable(headers, rows) {
  return `<div class="table-wrap"><table><thead><tr>${headers.map(label => `<th scope="col">${label}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(cells => `<tr>${cells.map(cell => `<td>${cell}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

async function renderList() {
  const rows = await api("/api/requests/");
  content.innerHTML = `<div class="flow">
    <div class="between"><div><p class="eyebrow">Рабочий кабинет</p><h1>Заявки</h1>
      <p class="muted">Планирование ресурсов, согласование и контроль исполнения.</p></div>
      ${workspace.dataset.canCreate === "true" ? '<a class="button primary" href="/requests/new/">Создать заявку</a>' : ""}
    </div>
    <section class="panel stack" aria-label="Реестр заявок">
      <div class="filters">
        <label>Поиск<input id="search" type="search" placeholder="Номер, тема или заявитель"></label>
        <label>Статус<select id="status-filter"><option value="">Все статусы</option>
          ${metadata.statuses.map(([code, label]) => `<option value="${escape(code)}">${escape(label)}</option>`).join("")}
        </select></label>
      </div>
      <div id="results"></div>
    </section>
  </div>`;
  const search = document.querySelector("#search");
  const filter = document.querySelector("#status-filter");
  const update = () => {
    const term = search.value.trim().toLocaleLowerCase("ru");
    const matches = rows.filter(row => (!filter.value || row.status_code === filter.value) &&
      `${row.request_number} ${row.title} ${row.author_name}`.toLocaleLowerCase("ru").includes(term));
    document.querySelector("#results").innerHTML = matches.length
      ? rowsTable(["Заявка", "Статус", "Стоимость", "Обновлена"], matches.map(row => [
        `<a class="text-link" href="${cardUrl(row.request_id)}">${escape(row.title)}</a>
          <small>${escape(row.request_number)} · ${escape(row.author_name)} · ${escape(row.planning_year)}</small>`,
        pill(row.status_code, row.status_name), `<span class="money">${money(row.total_cost)}</span>`, time(row.updated_at),
      ]))
      : `<p class="muted">${rows.length ? "По этим фильтрам заявок нет." : "Доступных заявок пока нет."}</p>`;
  };
  search.addEventListener("input", update);
  filter.addEventListener("change", update);
  update();
}

function resourceReport(rows) {
  if (!rows.length) return "";
  const shortage = rows.some(row => !row.ok);
  return `<div class="stack"><h3>Доступность виртуальных ресурсов</h3>
    ${shortage ? '<p class="notice warning">Ресурсов не хватает. ИТ сможет вернуть заявку с замечаниями.</p>' : '<p class="muted">Свободных ресурсов достаточно на момент проверки.</p>'}
    ${rowsTable(["Пул и ресурс", "Запрошено", "Свободно", "Дефицит"], rows.map(row => [
      `${escape(row.pool_name)}<small>${escape(row.resource)}</small>`,
      escape(Number(row.requested)), escape(Number(row.available)), escape(Number(row.shortage)),
    ]))}</div>`;
}

function breakdown(item) {
  const entries = Object.entries(item.cost_breakdown ?? {});
  return entries.map(([label, value]) => typeof value === "object"
    ? `${escape(label)} · ${money(value.price)} за единицу · ${money(value.subtotal)}`
    : `${escape(label)} · ${escape(value)}`).join("<br>");
}

function renderDetail(row) {
  const approvalPanel = row.actions.length ? `<section class="panel stack"><h2>Действия по заявке</h2>
    <div class="inline">${row.actions.map(action => `<button type="button" class="button ${["return", "reject"].includes(action.code) ? "danger" : "secondary"}" data-action="${escape(action.code)}">${escape(action.label)}</button>`).join("")}</div>
    <div id="action-form"></div></section>` : "";
  const execution = row.execution;
  content.innerHTML = `<div class="flow">
    <a class="text-link" href="/">Все заявки</a>
    <header class="between"><div><p class="eyebrow">${escape(row.request_number)}</p><h1>${escape(row.title)}</h1></div>
      <div class="inline">${pill(row.status_code, row.status_name)}
        ${row.editable ? `<a class="button secondary" href="${cardUrl(row.request_id)}edit/">Редактировать</a>` : ""}</div></header>
    <div class="details-grid">
      <section class="panel stack"><h2>Состав заявки</h2>
        ${row.items.map(item => {
          const vm = item.virtual_resource_details;
          const extras = [
            item.purchase_quarter && `${item.purchase_quarter} квартал`,
            item.recipients && `Получатели · ${item.recipients}`,
            item.equipment_type, item.manufacturer, item.model, item.specifications,
            item.software_type, item.license_type, item.license_term,
            item.is_domestic && "Подтверждён отечественный реестр",
            vm && `vCPU ${vm.vcpu} · RAM ${vm.ram_gb} ГБ · HDD ${vm.hdd_gb} ГБ на ВМ`,
            vm && item.start_date && item.end_date && `${item.start_date} — ${item.end_date}`,
            item.tokens_per_day && `${item.tokens_per_day} токенов в день на человека · ${item.working_days} рабочих дней`,
            item.expected_savings && `Экономия · ${item.expected_savings}`,
          ].filter(Boolean);
          return `<article class="item stack"><div class="between"><strong>${escape(item.item_name)}</strong><strong class="money">${money(item.estimated_total)}</strong></div>
            <p class="muted">${escape(categoryName(item.category))} · ${escape(item.quantity)} ${escape(item.unit)}</p>
            <p>${escape(item.description)}</p>${extras.length ? `<p class="muted">${extras.map(escape).join("<br>")}</p>` : ""}
            ${breakdown(item) ? `<p class="muted">${breakdown(item)}</p>` : ""}</article>`;
        }).join("")}
        <div class="total between"><span>Плановая стоимость</span><strong>${money(row.total_cost)}</strong></div>
        ${resourceReport(row.resources)}
      </section>
      <section class="panel stack"><h2>Сведения</h2><dl>
        <dt>Подразделение</dt><dd>${escape(row.department_name)}</dd>
        <dt>Заявитель</dt><dd>${escape(row.author_name)}</dd>
        <dt>Год планирования</dt><dd>${escape(row.planning_year)}</dd>
        <dt>Создана</dt><dd>${time(row.created_at)}</dd>
        ${row.submitted_at ? `<dt>Последняя отправка</dt><dd>${time(row.submitted_at)}</dd>` : ""}
        ${row.closed_at ? `<dt>Закрыта</dt><dd>${time(row.closed_at)}</dd>` : ""}
        ${row.pending_owners.length ? `<dt>Ожидается решение</dt><dd>${row.pending_owners.map(escape).join(", ")}</dd>` : ""}
        ${row.description ? `<dt>Описание</dt><dd>${escape(row.description)}</dd>` : ""}
      </dl></section>
    </div>
    ${approvalPanel}
    ${execution ? `<section class="panel stack"><h2>Исполнение</h2>
      <p>${escape(execution.executor)} · начато ${time(execution.started_at)}
      ${execution.completed_at ? ` · завершено ${time(execution.completed_at)}` : ""}</p>
      ${execution.comment ? `<p>${escape(execution.comment)}</p>` : ""}
      ${execution.items.length ? rowsTable(["Позиция", "Исполнено", "Комментарий"], execution.items.map(item => [
        escape(item.name), `${Number(item.quantity)} из ${Number(item.requested)}`, escape(item.comment),
      ])) : ""}</section>` : ""}
    <div class="details-grid"><section class="panel stack"><h2>История изменений</h2>
      <ol class="history">${row.history.map(entry => `<li><strong>${escape(entry.old_status && entry.old_status !== entry.new_status ? `${entry.old_status} → ${entry.new_status}` : entry.new_status)}</strong>
        <p class="muted">${escape(entry.user)} · ${time(entry.changed_at)}</p><p>${escape(entry.comment)}</p></li>`).join("")}</ol>
    </section><section class="panel stack"><h2>Комментарии</h2>
      ${row.comments.length ? row.comments.map(comment => `<article class="item"><strong>${escape(comment.user)}</strong>
        <p>${escape(comment.text)}</p><p class="muted">${time(comment.created_at)}</p></article>`).join("") : '<p class="muted">Комментариев пока нет.</p>'}
    </section></div>
  </div>`;
  content.querySelectorAll("[data-action]").forEach(button => button.addEventListener("click", () => {
    showActionForm(row, row.actions.find(action => action.code === button.dataset.action));
  }));
}

function showActionForm(row, action) {
  const area = document.querySelector("#action-form");
  const complete = action.code === "complete";
  const required = ["return", "reject"].includes(action.code);
  area.innerHTML = `<form class="stack item">
    <h3>${escape(action.label)}</h3>
    ${complete ? row.items.map(item => `<div class="grid">
      <label>${escape(item.item_name)} · фактически из ${item.quantity}<input required type="number" min="0" max="${item.quantity}" step="1" value="${item.quantity}" name="qty-${item.request_item_id}"></label>
      <label>Комментарий к позиции<input maxlength="4000" name="comment-${item.request_item_id}"></label>
    </div>`).join("") : ""}
    <label>${required ? "Причина решения *" : "Комментарий"}<textarea name="comment" maxlength="4000" ${required ? "required" : ""}></textarea></label>
    ${complete ? '<p class="muted">При неполном исполнении укажите причину в общем комментарии.</p>' : ""}
    <div class="actions"><button type="button" class="button secondary" data-cancel>Отмена</button><button class="button primary">Подтвердить</button></div>
  </form>`;
  const form = area.querySelector("form");
  form.querySelector("[data-cancel]").onclick = () => { area.innerHTML = ""; };
  form.querySelector("textarea").focus();
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const values = new FormData(form);
    const data = {action: action.code, comment: values.get("comment")};
    if (complete) data.items = row.items.map(item => ({
      request_item: item.request_item_id, fulfilled_quantity: values.get(`qty-${item.request_item_id}`),
      execution_comment: values.get(`comment-${item.request_item_id}`),
    }));
    const button = form.querySelector("button:not([type])");
    button.disabled = true;
    try {
      const updated = await api(`${requestUrl(row.request_id)}transition/`, "POST", data);
      renderDetail(updated);
      notice(`Решение сохранено. Статус заявки — «${updated.status_name}».`);
      window.scrollTo(0, 0);
    } catch (error) {
      notice(error.message, "error");
    } finally {
      button.disabled = false;
    }
  });
}

function input(name, label, value, options = {}) {
  const {type = "text", required = false, extra = "", choices, wide = false} = options;
  const attrs = `name="${name}" ${required ? "required" : ""} ${extra}`;
  let control;
  if (choices) {
    control = `<select ${attrs}><option value="">Выберите</option>${choices.map(([code, text]) =>
      `<option value="${escape(code)}" ${String(value) === String(code) ? "selected" : ""}>${escape(text)}</option>`).join("")}</select>`;
  } else if (type === "textarea") {
    control = `<textarea ${attrs}>${escape(value)}</textarea>`;
  } else {
    control = `<input type="${type}" ${attrs} value="${escape(value)}">`;
  }
  return `<label class="${wide ? "wide" : ""}">${label}${required ? " *" : ""}${control}</label>`;
}

function newItem(category) {
  const defaults = {
    virtual: {item_name: "Виртуальная машина", virtual_resource_details: {resource_pool: metadata.pools[0]?.pk}},
    waf: {item_name: "Публикации с WAF", quantity: Math.max(1, metadata.current_waf)},
    llm: {item_name: "Локальная LLM", working_days: 22},
    neuro: {item_name: "Нейрошлюз", quantity: Math.max(1, metadata.current_neuro)},
  };
  return {category, quantity: 1, ...defaults[category]};
}

function itemEditor(item, index) {
  const {category} = item;
  const text = (name, label, required = false, length = 200) =>
    input(name, label, item[name], {required, extra: `maxlength="${length}"`});
  const number = (name, label, min = 1, stepSize = 1) =>
    input(name, label, item[name], {type: "number", required: true, extra: `min="${min}" step="${stepSize}"`});
  const count = {virtual: "Количество ВМ", waf: "Всего сервисов с учётом текущих", llm: "Количество сотрудников",
    neuro: "Всего лицензий с учётом текущих", software: "Количество лицензий"};
  const purchase = category === "software" || category === "equipment";
  const vm = item.virtual_resource_details ?? {};
  const vmFields = [
    input("resource_pool", "Пул ресурсов", vm.resource_pool, {required: true, choices: metadata.pools.map(pool => [pool.pk, pool.pool_name])}),
    ...[["vcpu", "vCPU на ВМ"], ["ram_gb", "RAM на ВМ, ГБ"], ["hdd_gb", "HDD на ВМ, ГБ"]].map(([name, label]) =>
      input(name, label, vm[name], {type: "number", required: true, extra: 'min="0" step="0.01"'})),
    '<p class="muted wide">Можно указать 0 для ненужных ресурсов. Хотя бы одно из полей vCPU, RAM или HDD должно быть больше нуля.</p>',
    ...[["start_date", "Дата начала"], ["end_date", "Дата окончания"]].map(([name, label]) =>
      input(name, label, item[name], {type: "date", required: true})),
  ].join("");
  return `<article class="item stack" data-item="${index}"><div class="between"><h3>${escape(categoryName(category))}</h3>
    <button type="button" class="button danger compact" data-remove="${index}">Удалить позицию</button></div>
    <div class="grid">
      ${text("item_name", "Наименование", true)}
      ${number("quantity", count[category] ?? "Количество", category === "waf" ? Math.max(1, metadata.current_waf) : category === "neuro" ? Math.max(1, metadata.current_neuro) : 1)}
      ${purchase ? `${input("unit_price", "Цена за единицу, ₽ (или тариф)", item.unit_price, {type: "number", extra: 'min="0" step="0.01"'})}
        ${input("purchase_quarter", "Квартал закупки", item.purchase_quarter, {required: true, choices: [1, 2, 3, 4].map(q => [q, `${q} квартал`])})}
        ${text("recipients", "ФИО получателей через запятую", false, 500)}
        ${category === "equipment" ? `${text("equipment_type", "Вид оборудования", true, 100)}${text("manufacturer", "Производитель", false, 100)}
          ${text("model", "Модель", false, 150)}${text("specifications", "Характеристики", false, 4000)}` :
          `${text("software_type", "Тип ПО", true, 100)}${text("license_type", "Тип лицензии", false, 100)}
          ${text("license_term", "Срок лицензии", false, 50)}`}
        <label class="inline wide"><input name="is_domestic" type="checkbox" required ${item.is_domestic ? "checked" : ""}>
        Подтверждаю включение в отечественный реестр *</label>` : ""}
      ${category === "virtual" ? vmFields : ""}
      ${category === "llm" ? `${number("tokens_per_day", "Токенов в день на сотрудника")}
        ${number("working_days", "Рабочих дней за период")}${text("expected_savings", "Плановая экономия", false, 500)}` : ""}
      ${["waf", "neuro"].includes(category) ? `<p class="muted wide">Текущее количество в подразделении — ${category === "waf" ? metadata.current_waf : metadata.current_neuro}. Ставку подставит система.</p>` : ""}
      ${input("description", "Обоснование", item.description, {type: "textarea", required: true, wide: true, extra: 'maxlength="4000"'})}
    </div></article>`;
}

function captureStep(form) {
  if (step === 0) {
    for (const [key, value] of new FormData(form)) draft[key] = value;
  }
  if (step === 1) {
    selected.clear();
    form.querySelectorAll("input:checked").forEach(control => selected.add(control.value));
  }
  if (step === 2) {
    form.querySelectorAll("[data-item]").forEach(block => {
      const index = Number(block.dataset.item);
      const item = draft.items[index];
      const result = {category: item.category};
      const vm = {};
      block.querySelectorAll("input, textarea, select").forEach(control => {
        if (control.type === "checkbox") result[control.name] = control.checked;
        else if (["resource_pool", "vcpu", "ram_gb", "hdd_gb"].includes(control.name)) vm[control.name] = control.value;
        else if (control.value !== "" || control.required) result[control.name] = control.value;
      });
      if (item.category === "virtual") result.virtual_resource_details = vm;
      draft.items[index] = result;
    });
  }
}

function review() {
  return `<div class="stack">
    <p>${escape(draft.title)} · ${escape(draft.planning_year)}<br><span class="muted">${escape(metadata.department)} · ${escape(metadata.author)}</span></p>
    ${rowsTable(["Позиция", "Количество", "Стоимость"], quoteResult.items.map(item => [
      `${escape(item.item_name)}<small>${escape(categoryName(item.category))}</small>`,
      `${item.quantity} ${escape(item.unit)}`, `<span class="money">${money(item.estimated_total)}</span>`,
    ]))}
    <div class="total between"><span>Предварительная стоимость</span><strong>${money(quoteResult.total_cost)}</strong></div>
    ${resourceReport(quoteResult.resources)}
    <p class="muted">После отправки заявка поступит руководителю подразделения.</p>
  </div>`;
}

function renderWizard() {
  const titles = ["Данные заявки", "Категории потребностей", "Позиции заявки", "Проверьте заявку"];
  const subtitles = ["Заявитель и подразделение берутся из вашей учётной записи.",
    "Выберите одну или несколько категорий.", "Заполните обязательные поля каждой позиции.", ""];
  const steps = ["Данные", "Категории", "Позиции", "Проверка"];
  let body;
  if (step === 0) body = `<div class="grid">
    ${input("department_display", "Подразделение", metadata.department, {extra: "readonly"})}
    ${input("author_display", "ФИО заявителя", metadata.author, {extra: "readonly"})}
    ${input("title", "Тема заявки", draft.title, {required: true, extra: 'maxlength="200"'})}
    ${input("planning_year", "Год планирования", draft.planning_year, {required: true, type: "number", extra: 'min="2000" max="2100"'})}
    ${input("description", "Описание заявки", draft.description, {type: "textarea", wide: true, extra: 'maxlength="4000"'})}
  </div>`;
  if (step === 1) body = `<div class="categories">
    ${metadata.categories.map(([code, label]) => `<label class="category"><input type="checkbox" value="${escape(code)}" ${selected.has(code) ? "checked" : ""}>
      <span><strong>${escape(label)}</strong><small>${escape(descriptions[code])}</small></span></label>`).join("")}
  </div>`;
  if (step === 2) body = `<div class="stack">${metadata.categories.filter(([code]) => selected.has(code)).map(([code, label]) => {
    const single = ["waf", "neuro"].includes(code);
    const positions = draft.items.flatMap((item, index) => item.category === code ? [itemEditor(item, index)] : []);
    return `<section class="stack"><h2>${escape(label)}</h2>${positions.join("")}
      ${single && positions.length ? "" : `<button class="button secondary add-item" type="button" data-add="${escape(code)}">Добавить позицию</button>`}</section>`;
  }).join("")}</div>`;
  if (step === 3) body = review();

  content.innerHTML = `<div class="wizard flow">
    <a class="text-link" href="${requestId ? cardUrl(requestId) : "/"}">${requestId ? "К карточке заявки" : "Все заявки"}</a>
    <section class="panel flow">
      <div><p class="eyebrow">${requestId ? "Редактирование заявки" : "Новая заявка"}</p>
        <ol class="steps" aria-label="Этапы заполнения">${steps.map((label, index) =>
          `<li class="${index <= step ? "done" : ""}" ${index === step ? 'aria-current="step"' : ""}>${label}</li>`).join("")}</ol>
        <h1 tabindex="-1">${titles[step]}</h1>${subtitles[step] ? `<p class="muted">${subtitles[step]}</p>` : ""}</div>
      <form class="flow" id="wizard-form">
        ${body}
        <div class="between">
          ${step ? '<button class="button secondary" type="button" data-back>Назад</button>' : "<span></span>"}
          <div class="actions">${step === 3 ? '<button class="button secondary" type="submit" value="save">Сохранить без отправки</button>' : ""}
            <button type="submit" class="button primary" value="next">${step === 3 ? "Отправить заявку" : step === 2 ? "Проверить и рассчитать" : "Далее"}</button>
          </div>
        </div>
      </form>
    </section></div>`;
  const form = document.querySelector("#wizard-form");
  form.querySelectorAll("[data-item]").forEach(block => {
    const fields = ["vcpu", "ram_gb", "hdd_gb"].map(name => block.querySelector(`[name="${name}"]`));
    if (fields.some(field => !field)) return;
    const validateResources = () => {
      const allZero = fields.every(field => field.value !== "" && field.valueAsNumber === 0);
      fields[0].setCustomValidity(allZero ? "Хотя бы одно из полей vCPU, RAM или HDD должно быть больше нуля." : "");
    };
    fields.forEach(field => field.addEventListener("input", validateResources));
    validateResources();
  });
  form.querySelector("[data-back]")?.addEventListener("click", () => {
    captureStep(form);
    showStep(step - 1);
  });
  form.querySelectorAll("[data-add], [data-remove]").forEach(button => button.addEventListener("click", () => {
    captureStep(form);
    if (button.dataset.add) draft.items.push(newItem(button.dataset.add));
    else draft.items.splice(Number(button.dataset.remove), 1);
    const scroll = window.scrollY;
    renderWizard();
    window.scrollTo(0, scroll);
  }));
  form.addEventListener("submit", submitWizard);
}

function showStep(next) {
  step = next;
  notice();
  renderWizard();
  content.querySelector("h1").focus();
  window.scrollTo(0, 0);
}

async function submitWizard(event) {
  event.preventDefault();
  const form = event.currentTarget;
  captureStep(form);
  if (step === 0) {
    showStep(1);
    return;
  }
  if (step === 1) {
    if (!selected.size) {
      notice("Выберите хотя бы одну категорию потребностей.", "error");
      return;
    }
    draft.items = draft.items.filter(item => selected.has(item.category));
    for (const category of selected) {
      if (!draft.items.some(item => item.category === category)) draft.items.push(newItem(category));
    }
    showStep(2);
    return;
  }
  if (step === 2 && [...selected].some(code => !draft.items.some(item => item.category === code))) {
    notice("Добавьте позицию для каждой выбранной категории или снимите выбор на предыдущем шаге.", "error");
    return;
  }
  const buttons = [...form.querySelectorAll("button")];
  buttons.forEach(button => { button.disabled = true; });
  try {
    if (step === 2) {
      quoteResult = await api("/api/requests/quote/", "POST", draft);
      showStep(3);
      return;
    }
    const row = await api(requestId ? requestUrl(requestId) : "/api/requests/", requestId ? "PUT" : "POST", draft);
    requestId = row.request_id;
    history.replaceState(null, "", `${cardUrl(requestId)}edit/`);
    if (event.submitter?.value !== "save") {
      await api(`${requestUrl(requestId)}transition/`, "POST", {action: "submit"});
      navigate(requestId, "Заявка отправлена руководителю.");
    } else {
      navigate(requestId, "Заявка сохранена.");
    }
  } catch (error) {
    notice(error.message, "error");
  } finally {
    buttons.forEach(button => { button.disabled = false; });
  }
}

async function initialize() {
  metadata = await api("/api/metadata/");
  const mode = workspace.dataset.mode;
  if (mode === "list") {
    await renderList();
    return;
  }
  if (requestId) requestRow = await api(requestUrl(requestId));
  if (mode === "detail") {
    renderDetail(requestRow);
    const message = sessionStorage.getItem("planning-feedback");
    if (message) {
      sessionStorage.removeItem("planning-feedback");
      notice(message);
    }
    return;
  }
  if (workspace.dataset.canCreate !== "true" || (requestRow && !requestRow.editable)) {
    content.innerHTML = '<p><a href="/">Все заявки</a></p>';
    notice("Ваша роль или текущий статус заявки не позволяют редактировать форму.", "error");
    return;
  }
  draft = requestRow ? {
    title: requestRow.title, description: requestRow.description,
    planning_year: requestRow.planning_year, items: requestRow.items,
  } : {title: "", description: "", planning_year: 2027, items: []};
  draft.items.forEach(item => selected.add(item.category));
  renderWizard();
}

initialize().catch(error => {
  content.innerHTML = '<p><a href="/">Вернуться к заявкам</a></p>';
  notice(error.message, "error");
}).finally(() => content.setAttribute("aria-busy", "false"));
