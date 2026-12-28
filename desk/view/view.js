"use strict";
// Shows debug.json of "town-desk debug". All text of the file is set as text, never as HTML.

const KIND = { read: "читает", search: "ищет", run: "запускает", write: "пишет", wait: "ждёт", done: "закончил ход" };
const STATE = { open: "не начато", taken: "в работе", sent: "сдано", asked: "есть вопрос" };
const WHAT = { take: "начал", back: "вернул", send: "сдал", add: "дополнил", ask: "получил вопрос", accept: "принято", refuse: "отклонено", note: "записка",
  request: "попросил помочь", agree: "взял просьбу", help: "помог", cannot: "отказал в просьбе", late: "не ответил в срок", lapse: "никто не взял просьбу" };
const REFRESH = 30000, STALE = 5 * 60000;

const byId = (id) => document.getElementById(id);
const el = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
const clock = (at) => at ? new Date(at).toLocaleString("ru", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "нет записей";

function doing(move) {
  if (move.what !== "step") return [WHAT[move.what] || move.what, move.id, move.to && "для " + move.to].filter(Boolean).join(" ");
  return [KIND[move.kind] || move.kind, move.text, move.id && "(" + move.id + ")"].filter(Boolean).join(" ");
}

const WHY = { limit: "кончился лимит", refused: "отказ", access: "нет доступа", other: "другое", silent: "молчание", none: "без причины" };
const ENOUGH = 5; // a share of fewer read reports is chance
const span = (s) => s === null ? "нет данных" : s < 5400 ? `${Math.round(s / 60)} мин` : s < 172800 ? `${Math.round(s / 3600)} ч` : `${Math.round(s / 86400)} дн`;

function queues(q) {
  const back = Object.entries(q.back).map(([why, n]) => `${WHY[why] || why}: ${n}`).join(", ");
  byId("queues").replaceChildren(...[
    `Свободные задачи пула: ${q.free}`,
    `В работе: ${q.held.jobs}` + (q.held.jobs ? `, самая давняя взята ${span(q.held.oldest)} назад` : ""),
    `Работа, медиана: ${span(q.work.median)} (по ${q.work.of})`,
    `Проверка отчёта, медиана: ${span(q.checked.median)} (по ${q.checked.of})`,
    `Возвраты за 30 дней: ${back || "нет"}`,
  ].map((text) => el("li", text)));
  const names = [...new Set([...q.check, ...q.share].map((r) => r.name))];
  byId("check").replaceChildren(...names.map((name) => {
    const c = q.check.find((r) => r.name === name), s = q.share.find((r) => r.name === name);
    const share = !s ? "не проверено" : `${s.accepted} из ${s.read}` + (s.read < ENOUGH ? " (мало)" : "");
    const row = el("tr");
    row.append(el("th", name), el("td", c ? c.jobs : 0), el("td", c ? span(c.oldest) : ""), el("td", share));
    return row;
  }));
}

function agent(a) {
  const row = el("tr");
  const jobs = el("ul");
  for (const j of a.jobs) jobs.append(el("li", `${STATE[j.state] || j.state}: ${j.title}`));
  const cell = el("td");
  cell.append(a.jobs.length ? jobs : "нет");
  row.append(el("th", a.name), el("td", a.step ? `${doing(a.step)}, ${clock(a.step.at)}` : "шагов не присылал"), cell, el("td", clock(a.seen)));
  return row;
}

async function load() {
  try {
    const answer = await fetch("debug.json", { cache: "no-store" });
    if (!answer.ok) throw new Error(answer.status);
    const data = await answer.json();
    queues(data.queues);
    byId("agents").replaceChildren(...data.agents.map(agent));
    byId("moves").replaceChildren(...data.moves.slice().reverse().map((m) => el("li", `${clock(m.at)} ${m.bot}: ${doing(m)}`)));
    const stale = Date.now() - Date.parse(data.at) > STALE;
    byId("state").textContent = `Данные на ${clock(data.at)}.` + (stale ? " Они старые: проверьте, пишется ли файл." : "");
    byId("state").className = stale ? "stale" : "";
  } catch (why) {
    byId("state").textContent = `Не удалось прочитать debug.json (${why.message}).`;
    byId("state").className = "stale";
  }
}

load();
setInterval(load, REFRESH);
