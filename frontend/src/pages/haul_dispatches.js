import {request} from '../api.js';
import {actionForm} from '../controls.js';
import {el, display} from '../dom.js';
import {dataView, status, titleBlock} from '../widgets.js';

const page = {
  title: '限载派车与卸苗回签',
  module: '派车与卸苗回单',
  caption: '派车与卸苗回单',
  detail: '一车装不下时按路线与班次预排多辆车，整盘拆分、当班复检、槽位与签认限载逐车校验，并最小化最颠车辆的预测 RMS。',
  path: '/haul_dispatches',
};

const boardColumns = [
  {name: 'truck', label: '车架'},
  {name: 'stage', label: '占用状态'},
  {name: 'rack_type', label: '架型'},
  {name: 'strap_cycle', label: '复检班次'},
  {name: 'trays', label: '在途盘数'},
  {name: 'load_kg', label: '载重 kg'},
  {name: 'predicted_rms', label: '预测 RMS'},
  {name: 'dispatch', label: '派车单'},
  {name: 'lot', label: '苗盘批'},
];

const dispatchColumns = [
  {name: 'code', label: '编号'},
  {name: 'truck', label: '车架'},
  {name: 'advisory', label: '签认建议'},
  {name: 'lot', label: '苗盘批号'},
  {name: 'plan', label: '所属预排'},
  {name: 'strap_snapshot', label: '派车时固定带凭证'},
  {name: 'stage', label: '作业状态'},
  {name: 'receipt', label: '对方签收号'},
];

const itemColumns = [
  {name: 'truck', label: '车架'},
  {name: 'advisory', label: '签认建议'},
  {name: 'trays', label: '分配盘数'},
  {name: 'load_kg', label: '毛重 kg'},
  {name: 'predicted_rms', label: '预测 RMS'},
];

const actions = [
  {
    name: 'plan_haul',
    label: '多车预排（选路线与班次）',
    path: '/haul_dispatches/plan-haul',
    fields: [
      {name: 'code', label: '预排单号', kind: 'text', initial: 'PLAN-QA'},
      {name: 'lot', label: '苗盘批号', kind: 'text', initial: 'LOT-QA'},
      {name: 'route', label: '场内路线', kind: 'text', initial: 'EAST-REEF'},
      {name: 'cycle', label: '班次', kind: 'text', initial: 'PM-02'},
    ],
    help: '整盘拆分到多辆车，盘数与毛重不超槽位和签认限载，并让最颠一辆车的预测 RMS 最低；凑不齐则整批待装。',
    roles: ['operator', 'reviewer'],
    success: '已预排',
  },
  {
    name: 'confirm_plan',
    label: '确认预排派车',
    path: '/haul_plans/confirm',
    fields: [
      {name: 'plan', label: '预排单号', kind: 'text', initial: 'PLAN-QA'},
    ],
    help: '确认时若固定带凭证失效或余车被其他批占用，自动用余车重算；凑不齐则整批待装。',
    roles: ['operator', 'reviewer'],
    success: '已确认',
  },
  {
    name: 'plan_dispatch',
    label: '单车直派（整批一车装下时）',
    path: '/haul_dispatches/plan-dispatch',
    fields: [
      {name: 'code', label: '派车单号', kind: 'text', initial: 'RUN-QA'},
      {name: 'advisory', label: '签认建议号', kind: 'text', initial: 'AD-QA'},
      {name: 'lot', label: '苗盘批号', kind: 'text', initial: 'LOT-QA'},
      {name: 'truck', label: '计划车架号', kind: 'text', initial: 'TRUCK-23'},
    ],
    help: '先复检车架，再结合签认建议校验槽位与限载。',
    roles: ['operator', 'reviewer'],
    success: '已写入',
  },
  {
    name: 'sign_receipt',
    label: '回收卸苗签收凭证',
    path: '/haul_dispatches/sign-receipt',
    fields: [
      {name: 'dispatch', label: '派车单号', kind: 'text', initial: 'RUN-QA'},
      {name: 'receipt', label: '卸苗签收号', kind: 'text', initial: 'UNLOAD-018'},
    ],
    help: '车架卸苗回签后才能再用；预排内最后一车回签才算整批交接。',
    roles: ['reviewer'],
    success: '已写入',
  },
];

function planCard(plan) {
  const summary = [
    ['苗盘批号', plan.lot],
    ['路线 / 班次', `${plan.route} / ${plan.cycle}`],
    ['状态', plan.stage],
    ['用车数', plan.truck_count],
    ['总盘数', plan.tray_total],
    ['最颠车辆预测 RMS', plan.worst_rms],
    ['待装原因', plan.reason],
  ];
  return el('article', {class: 'record'},
    el('h3', {}, plan.code),
    el('dl', {}, summary.flatMap(([label, value]) => [
      el('dt', {}, label), el('dd', {}, display(value)),
    ])),
    plan.items.length ? el('div', {class: 'scroll'}, dataView(plan.items, itemColumns, 'table')) : null);
}

export const {title} = page;
export const key = 'haul_dispatches';

export async function render(root, role) {
  const ledger = el('section', {class: 'ledger', 'aria-label': page.caption});
  const refresh = async () => {
    try {
      const [board, plans, dispatches] = await Promise.all([
        request('/haul_dispatches/board'),
        request('/haul_plans'),
        request('/haul_dispatches'),
      ]);
      ledger.replaceChildren(
        el('h2', {}, page.caption),
        el('h3', {}, '派车台账：各车盘数与振动预测'),
        dataView(board, boardColumns, 'table'),
        el('h3', {style: 'margin-top:1.2rem'}, '多车预排方案'),
        plans.length ? el('div', {class: 'records grid'}, plans.map(planCard))
          : status('暂无预排方案。'),
        el('h3', {style: 'margin-top:1.2rem'}, '派车与回签单'),
        dataView(dispatches, dispatchColumns, 'table'),
      );
    } catch (error) {
      ledger.replaceChildren(status(error.message, 'error'));
    }
  };
  const allowed = actions.filter(action => action.roles.includes(role));
  root.replaceChildren(
    titleBlock(page.module, page.title, page.detail),
    el('div', {class: 'work flip'}, ledger,
      el('section', {class: 'actions'}, allowed.map(action => actionForm(action, refresh)))),
  );
  await refresh();
}
