import {
  ArrowUpRight, CalendarDays, ChevronDown, ChevronLeft, ChevronRight,
  CircleAlert, Clock3, Coins, FileClock, Info, LoaderCircle, ReceiptText,
  RefreshCw, Server, Sparkles, WalletCards,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage, request } from './api';
import { currentMonth, duration, modalUrl, monthName, timestamp, usd } from './usage-format';
import type { BillingResponse, UsageRecord, UsageResponse } from './usage-types';
import './usage.css';

const PAGE_SIZE = 20;
const jobLabels: Record<string, string> = {
  queued: '排队中', starting: '启动中', running: '处理中', recovering: '取回成片中',
  succeeded: '已完成', failed: '失败', cancelled: '已取消',
};
const measurementLabels: Record<UsageRecord['measurement_status'], string> = {
  complete: '分段已记录', partial: '部分计量', unknown: '计量缺失', not_started: '未启动',
};

export default function UsagePage({ active, provider, activityKey }: {
  active: boolean; provider?: 'modal' | 'fake'; activityKey: string;
}) {
  const [month, setMonth] = useState(currentMonth);
  const [offset, setOffset] = useState(0);
  const [usage, setUsage] = useState<UsageResponse | null>(null);
  const [billing, setBilling] = useState<BillingResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [billingLoading, setBillingLoading] = useState(false);
  const [usageError, setUsageError] = useState('');
  const [billingError, setBillingError] = useState('');
  const [cooldown, setCooldown] = useState(0);
  const mounted = useRef(true);
  const usageSequence = useRef(0);
  const usageBusy = useRef(false);
  const usagePending = useRef<(() => Promise<void>) | null>(null);
  const billingBusy = useRef(false);
  const nextBillingRefresh = useRef(0);

  const loadUsage = useCallback(async function loadMonthUsage(): Promise<void> {
    if (usageBusy.current) { usagePending.current = loadMonthUsage; return; }
    usageBusy.current = true;
    const sequence = ++usageSequence.current;
    setRefreshing(true);
    try {
      const result = await request<UsageResponse>(`/usage?month=${encodeURIComponent(month)}&limit=${PAGE_SIZE}&offset=${offset}`);
      if (!mounted.current || sequence !== usageSequence.current) return;
      setUsage(result);
      setUsageError('');
    } catch (error) {
      if (mounted.current && sequence === usageSequence.current) setUsageError(errorMessage(error));
    } finally {
      usageBusy.current = false;
      if (mounted.current && sequence === usageSequence.current) {
        setLoading(false);
        setRefreshing(false);
      }
      if (mounted.current && usagePending.current) {
        const pending = usagePending.current;
        usagePending.current = null;
        void pending();
      }
    }
  }, [month, offset]);

  const loadBilling = useCallback(async (force = false) => {
    if (billingBusy.current || (force && Date.now() < nextBillingRefresh.current)) return;
    billingBusy.current = true;
    setBillingLoading(true);
    try {
      const result = await request<BillingResponse>(`/usage/billing${force ? '?refresh=true' : ''}`);
      if (!mounted.current) return;
      setBilling(previous => previous?.available && !result.available && previous.period_month === result.period_month
        ? { ...previous, stale: true, refreshing: result.refreshing, retry_after_seconds: result.retry_after_seconds, message: result.message }
        : result);
      setBillingError('');
      nextBillingRefresh.current = Date.now() + Math.max(0, result.retry_after_seconds) * 1000;
      setCooldown(Math.max(0, Math.ceil(result.retry_after_seconds)));
    } catch (error) {
      if (mounted.current) setBillingError(errorMessage(error));
    } finally {
      billingBusy.current = false;
      if (mounted.current) setBillingLoading(false);
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; usageSequence.current += 1; };
  }, []);

  useEffect(() => {
    if (!active) return;
    void loadUsage();
  }, [active, activityKey, loadUsage]);

  useEffect(() => {
    if (!active) return;
    void loadBilling();
    const timer = window.setInterval(() => setCooldown(Math.max(0, Math.ceil((nextBillingRefresh.current - Date.now()) / 1000))), 1000);
    return () => window.clearInterval(timer);
  }, [active, loadBilling]);

  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => void loadUsage(), 15_000);
    return () => window.clearInterval(timer);
  }, [active, loadUsage]);

  useEffect(() => {
    if (!active || !billing?.refreshing) return;
    const timer = window.setTimeout(() => void loadBilling(), 6000);
    return () => window.clearTimeout(timer);
  }, [active, billing, loadBilling]);

  const selectedUsage = usage?.period.month === month ? usage : null;
  const summary = selectedUsage?.summary;
  const officialAvailable = billing?.available === true;
  const billingStale = billing?.stale || !!billingError;
  const billingLink = modalUrl(billing?.billing_url || usage?.billing_url);
  const periodMonth = billing?.period_month || currentMonth();
  const monthChanging = !selectedUsage && refreshing;
  const shownOffset = selectedUsage?.pagination.offset || 0;
  const totalRecords = selectedUsage?.pagination.total || 0;
  const rows = selectedUsage?.records || [];

  function changePage(nextOffset: number) {
    // A failed navigation retains the displayed page; repeating it retries the request.
    if (nextOffset === offset) void loadUsage();
    else setOffset(nextOffset);
  }

  return <section className="usage-page" aria-label="余额与用量">
    <div className="usage-intro">
      <div><span className="eyebrow"><span /> COST & USAGE</span><h1>余额与用量</h1><p>查看账户已入账用量，以及每次创作的耗时与费用估算。</p></div>
      <a className="secondary-button billing-link" href={billingLink} target="_blank" rel="noopener noreferrer"><ReceiptText size={15} /> Modal 官方账单<ArrowUpRight size={14} /></a>
    </div>

    {provider === 'fake' && <div className="notice-banner demo-banner"><Info size={17} /><span>当前使用测试执行器。本页仅展示可取得的数据，不将测试任务当作真实 GPU 消耗。</span></div>}

    <div className="usage-summary-grid">
      <article className="usage-stat balance-stat">
        <div className="usage-stat-top"><span><WalletCards size={16} /> 本月免费额度参考余量</span><span className="source-tag">参考</span></div>
        <strong className="usage-amount">{officialAvailable ? usd(billing.included_credit_reference_remaining_usd) : '—'}<span>USD</span></strong>
        <p>{monthName(periodMonth)} · 以已入账额度抵扣计算</p>
        <div className="stat-divider" />
        <div className="stat-small-row"><span>每月参考额度</span><strong>{officialAvailable ? usd(billing.included_credit_reference_usd) : '—'}</strong></div>
        <div className="stat-small-row"><span>已入账额度抵扣</span><strong>{officialAvailable ? usd(billing.credits_applied_usd, 4) : '—'}</strong></div>
      </article>

      <article className="usage-stat">
        <div className="usage-stat-top"><span><ReceiptText size={16} /> Modal 已入账用量</span><span className="source-tag official-tag">官方</span></div>
        <strong className="usage-amount">{officialAvailable ? usd(billing.metered_cost_usd, 4) : '—'}<span>USD</span></strong>
        <p>账户范围 · {monthName(periodMonth)}</p>
        <div className="stat-divider" />
        <div className="stat-small-row"><span>抵扣后费用</span><strong>{officialAvailable ? usd(billing.billed_cost_usd, 4) : '—'}</strong></div>
        <div className="stat-small-row"><span>数据状态</span><strong className={billingStale ? 'amount-muted' : ''}>{billingLoading && !officialAvailable ? '正在取回' : !officialAvailable ? '暂不可用' : billingStale ? '保留上次数据' : '已取得账单'}</strong></div>
      </article>

      <article className="usage-stat project-stat">
        <div className="usage-stat-top"><span><Coins size={16} /> 本项目即时估算</span><span className="source-tag estimate-tag">估算</span></div>
        <strong className="usage-amount">{summary ? usd(summary.estimated_total_usd, 4) : '—'}<span>USD</span></strong>
        <p>{monthName(month)} · 仅包括已记录费用与空闲预留</p>
        <div className="stat-divider" />
        <div className="stat-small-row"><span>已知计算估算</span><strong>{summary ? usd(summary.estimated_compute_usd, 4) : '—'}</strong></div>
        <div className="stat-small-row"><span>空闲预留估算</span><strong>{summary ? usd(summary.idle_reserve_usd, 4) : '—'}</strong></div>
      </article>
    </div>

    <div className="billing-meta">
      <div><span className={`billing-state-dot ${officialAvailable && !billingStale ? 'fresh' : ''}`} />
        <span>{officialAvailable && billing.updated_at ? <>账单取回于 {timestamp(billing.updated_at)}<span className="billing-delay"> · 入账可能延迟，参考余量不含额外赠送额度</span></> : billingLoading ? '正在读取 Modal 官方账单…' : '尚未取得官方账单，金额暂不显示。'}</span>
      </div>
      <button type="button" className="text-button" onClick={() => void loadBilling(true)} disabled={billingLoading || cooldown > 0}><RefreshCw size={13} className={billingLoading ? 'spin' : ''} />{billingLoading ? '取回中' : cooldown > 0 ? `${cooldown} 秒后可刷新` : '刷新账单'}</button>
    </div>
    {(billingError || billing?.stale || (!officialAvailable && billing?.message)) && <div className="usage-inline-message" role="status"><Info size={14} /><span>{billingError || billing?.message || '账单暂时无法更新，已保留上次取回的数据。'}</span></div>}

    {usageError && <div className="notice-banner error-banner" role="alert"><CircleAlert size={17} /><span>{usageError}{selectedUsage ? ' 当前保留上次加载的项目记录。' : ''}</span><button className="text-button" onClick={() => void loadUsage()} disabled={refreshing}>重试<RefreshCw size={13} className={refreshing ? 'spin' : ''} /></button></div>}

    <div className="usage-section-top">
      <div><h2>每次创作的消耗</h2><p>服务启动、工作流生成与其它处理分别记录，未记录的阶段不会补成零。</p></div>
      <div className="usage-controls"><label className="month-control"><CalendarDays size={14} /><span className="sr-only">选择项目用量月份</span><input type="month" value={month} max={currentMonth()} onChange={event => { if (/^\d{4}-\d{2}$/.test(event.target.value)) { setMonth(event.target.value); setOffset(0); } }} /></label><button className="icon-button refresh-button" type="button" aria-label="刷新项目用量" title="刷新项目用量" onClick={() => void loadUsage()} disabled={refreshing}><RefreshCw size={16} className={refreshing ? 'spin' : ''} /></button></div>
    </div>

    {summary && <div className="project-budget-line"><span>项目月预算 <strong>{usd(summary.budget_usd)}</strong></span><span>预算估算剩余 <strong className={summary.estimated_remaining_usd < 0 ? 'negative-amount' : ''}>{usd(summary.estimated_remaining_usd)}</strong></span><span>{summary.jobs_total} 条任务 · {summary.jobs_with_measurements} 条有计量</span>{summary.jobs_unknown_cost > 0 && <span className="unknown-cost-note"><Info size={12} />{summary.jobs_unknown_cost} 条费用未记录</span>}</div>}

    {loading || monthChanging ? <div className="usage-empty"><LoaderCircle size={25} className="spin" /><h3>正在读取用量</h3><p>历史记录与估算会一起显示在这里。</p></div>
      : !selectedUsage ? <div className="usage-empty"><FileClock size={30} strokeWidth={1.2} /><h3>项目用量暂未载入</h3><p>连接恢复后可重新读取，作品和创作表单不受影响。</p><button className="secondary-button" onClick={() => void loadUsage()} disabled={refreshing}><RefreshCw size={14} />重新加载</button></div>
        : rows.length === 0 ? <div className="usage-empty"><span className="usage-empty-icon"><ReceiptText size={29} strokeWidth={1.2} /></span><h3>这个月还没有用量记录</h3><p>任务开始后，已测耗时与费用估算会保存在这里。<br />删除作品也不会抹去已产生的用量记录。</p></div>
          : <div className="usage-table-shell" aria-busy={refreshing}>
            <table className="usage-table"><thead><tr><th>任务</th><th>服务启动<span>ComfyUI 进程</span></th><th>工作流生成<span>含模型加载</span></th><th>其它处理</th><th>已知计算估算</th><th>空闲预留<span>非实际费用</span></th><th>含预留估算</th></tr></thead><tbody>{rows.map(record => <UsageRow key={record.job_id} record={record} />)}</tbody></table>
          </div>}

    {selectedUsage && totalRecords > 0 && <div className="usage-pagination"><span>第 {shownOffset + 1}–{Math.min(shownOffset + rows.length, totalRecords)} 条，共 {totalRecords} 条</span><div><button className="icon-button" aria-label="上一页用量" title="上一页" onClick={() => changePage(Math.max(0, shownOffset - PAGE_SIZE))} disabled={refreshing || shownOffset === 0}><ChevronLeft size={18} /></button><span>{Math.floor(shownOffset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(totalRecords / PAGE_SIZE))}</span><button className="icon-button" aria-label="下一页用量" title="下一页" onClick={() => changePage(shownOffset + PAGE_SIZE)} disabled={refreshing || shownOffset + PAGE_SIZE >= totalRecords}><ChevronRight size={18} /></button></div></div>}

    <div className="metering-guide">
      <div><span className="guide-icon"><Server size={17} /></span><h3>服务启动 ≠ 完整冷启动</h3><p>这里只记录 ComfyUI 进程启动。云容器引导等平台开销未必包含，热服务复用会单独标记。</p></div>
      <div><span className="guide-icon"><Sparkles size={17} /></span><h3>生成时间包含模型加载</h3><p>整段工作流包括权重加载、编码、采样与解码，当前不把模型加载拆成无法证实的独立费用。</p></div>
      <div><span className="guide-icon"><Clock3 size={17} /></span><h3>空闲费用先做预留</h3><p>可识别的同一容器只在最后一条已计量任务上预留 {selectedUsage?.rates.idle_reserve_seconds ?? 60} 秒，不对每条任务重复加算。实际空闲费以账单为准。</p></div>
    </div>

    {selectedUsage && <details className="usage-methodology"><summary><span><Info size={15} /> 计量口径与价格</span><ChevronDown size={16} /></summary><div className="methodology-content"><div className="rate-grid"><div><span>GPU</span><strong>{selectedUsage.rates.gpu}</strong><small>{usd(selectedUsage.rates.gpu_usd_per_second * 3600, 4)} / 小时</small></div><div><span>配套资源</span><strong>{selectedUsage.rates.cpu_cores} 核 / {selectedUsage.rates.memory_gib} GiB</strong><small>按配置请求量估算</small></div><div><span>综合估算单价</span><strong>{usd(selectedUsage.rates.combined_usd_per_second * 3600, 4)} / 小时</strong><small>价格核对：{selectedUsage.rates.verified_at}</small></div></div><ul>{selectedUsage.notes.map((note, index) => <li key={index}>{note}</li>)}</ul><p>月份按 UTC 自然月统计，列表时间以香港时间显示。项目预算估算不等于账户余额，也不会从官方参考余量再次扣减。</p><a href={modalUrl(selectedUsage.rates.source_url, 'https://modal.com/pricing')} target="_blank" rel="noopener noreferrer" className="text-button">查看 Modal 定价<ArrowUpRight size={13} /></a></div></details>}

    {officialAvailable && <details className="usage-methodology billing-breakdown"><summary><span><ReceiptText size={15} /> 官方账单分项</span><ChevronDown size={16} /></summary><div className="methodology-content"><p>以下为 Modal 已入账数据，包含账户内其它项目；与上方单个项目的即时估算是不同口径。</p><dl className="billing-breakdown-list">{Object.entries(billing.breakdown).map(([key, value]) => <div key={`cost-${key}`}><dt>{billingFieldName(key)}</dt><dd>{usd(value, 4)}</dd></div>)}{Object.entries(billing.adjustments).map(([key, value]) => <div key={`adjustment-${key}`}><dt>{billingFieldName(key)}</dt><dd>{usd(value, 4)}</dd></div>)}</dl></div></details>}
  </section>;
}

function UsageRow({ record }: { record: UsageRecord }) {
  const notStarted = record.measurement_status === 'not_started';
  const startupLabel = notStarted ? '未启动' : record.is_cold_start === true ? '冷启动（服务）' : record.is_cold_start === false ? '热服务复用' : '启动情况未记录';
  return <tr>
    <td className="usage-task-cell" data-label="任务"><div className="usage-task-title"><strong>#{record.job_id.slice(0, 8)}</strong><span className={`usage-job-label job-label-${record.status}`}>{jobLabels[record.status] || record.status}</span></div><time dateTime={record.created_at}>{timestamp(record.created_at)}</time><div className="usage-record-tags"><span>{record.gpu}</span><span className={record.measurement_status === 'unknown' ? 'unknown-tag' : ''}>{measurementLabels[record.measurement_status]}</span>{record.deleted && <span>作品已删除</span>}</div></td>
    <td data-label="服务启动"><Stage seconds={record.startup_seconds} cost={record.estimated_startup_usd} notStarted={notStarted} /><span className="stage-note">{startupLabel}</span></td>
    <td data-label="工作流生成 · 含模型加载"><Stage seconds={record.generation_seconds} cost={record.estimated_generation_usd} notStarted={notStarted} /></td>
    <td data-label="其它处理"><Stage seconds={record.other_seconds} cost={record.estimated_other_usd} notStarted={notStarted} /></td>
    <td data-label="已知计算估算"><strong className="record-amount">{usd(record.estimated_compute_usd, 4)}</strong><span className="stage-note">方法耗时 {record.total_seconds === null ? '未记录' : duration(record.total_seconds)}</span></td>
    <td data-label="空闲预留 · 非实际费用"><strong className={`record-amount ${record.idle_reserve_seconds > 0 ? '' : 'amount-muted'}`}>{record.idle_reserve_seconds > 0 ? usd(record.idle_reserve_usd, 4) : '—'}</strong><span className="stage-note">{record.idle_reserve_seconds > 0 ? `预留 ${duration(record.idle_reserve_seconds)}` : '本条未分配'}</span></td>
    <td className="usage-total-cell" data-label="含预留估算"><strong className="record-total">{usd(record.estimated_total_usd, 4)}</strong><span className="stage-note">{record.measurement_status === 'partial' ? '仅已知部分' : record.measurement_status === 'unknown' ? '等待计量记录' : notStarted ? '尚未启动' : '项目估算'}</span></td>
  </tr>;
}

function Stage({ seconds, cost, notStarted }: { seconds: number | null; cost: number | null; notStarted: boolean }) {
  return <div className="stage-values"><strong className={seconds === null ? 'amount-muted' : ''}>{seconds === null && notStarted ? '未启动' : duration(seconds)}</strong><span>{cost === null ? '费用未记录' : usd(cost, 4)}</span></div>;
}

function billingFieldName(key: string): string {
  const names: Record<string, string> = {
    deployed_apps: '已部署应用', ephemeral_apps: '临时应用', network_egress: '网络出站',
    credits: '额度抵扣', network_egress_allowance: '免费网络额度抵扣',
    volumes: '持久化存储', storage: '存储', sandboxes: '沙箱', shared_endpoints: '共享端点',
    llm_tokens: '语言模型用量', free_storage: '免费存储抵扣',
    plan_cost: '套餐费用', reservation_adjustment: '预留资源调整',
  };
  return names[key] || key.replaceAll('_', ' ');
}
