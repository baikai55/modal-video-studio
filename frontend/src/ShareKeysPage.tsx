import { Ban, Check, CheckCircle2, Copy, KeyRound, LoaderCircle, Pencil, Plus, RefreshCw, Trash2, X } from 'lucide-react';
import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { errorMessage, request } from './api';
import { SHARE_KEY_MIN_LENGTH, SHARE_KEY_MAX_LENGTH, type ShareKey } from './types';
import './sharing.css';

const RANDOM_KEY_BYTES = 8;

export default function ShareKeysPage() {
  const [keys, setKeys] = useState<ShareKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [name, setName] = useState('');
  const [secret, setSecret] = useState('');
  const [editing, setEditing] = useState<{ id: string; name: string; key: string } | null>(null);
  const [deleting, setDeleting] = useState<ShareKey | null>(null);
  const [issued, setIssued] = useState<{ id: string; name: string; key: string } | null>(null);
  const [copied, setCopied] = useState(false);

  const loadKeys = useCallback(async () => {
    setLoading(true);
    setError('');
    try { setKeys((await request<{ keys: ShareKey[] }>('/share-keys')).keys); }
    catch (failure) { setError(errorMessage(failure)); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void loadKeys(); }, [loadKeys]);

  async function create(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy('create');
    setError('');
    try {
      const result = await request<ShareKey>('/share-keys', { method: 'POST', body: JSON.stringify({ name, key: secret }) });
      setKeys(current => [result, ...current]);
      setIssued({ id: result.id, name: result.name, key: secret });
      setCopied(false);
      setName('');
      setSecret('');
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(''); }
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!editing || busy) return;
    setBusy(editing.id);
    setError('');
    try {
      const result = await request<ShareKey>('/share-keys/' + editing.id, {
        method: 'PATCH', body: JSON.stringify({ name: editing.name, ...(editing.key ? { key: editing.key } : {}) }),
      });
      setKeys(current => current.map(item => item.id === result.id ? result : item));
      if (editing.key) { setIssued({ id: result.id, name: result.name, key: editing.key }); setCopied(false); }
      else if (issued?.id === result.id) setIssued({ ...issued, name: result.name });
      setEditing(null);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(''); }
  }

  async function toggle(item: ShareKey) {
    if (busy) return;
    setBusy(item.id);
    setError('');
    try {
      const result = await request<ShareKey>('/share-keys/' + item.id, { method: 'PATCH', body: JSON.stringify({ enabled: !item.enabled }) });
      setKeys(current => current.map(key => key.id === result.id ? result : key));
      if (!result.enabled && issued?.id === result.id) setIssued(null);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(''); }
  }

  async function copy() {
    if (!issued) return;
    try { await navigator.clipboard.writeText(issued.key); setCopied(true); }
    catch { setError('无法复制 Key，请检查浏览器的剪贴板权限。'); }
  }

  function generate(forEdit: boolean) {
    try {
      const values = crypto.getRandomValues(new Uint8Array(RANDOM_KEY_BYTES));
      const value = Array.from(values, byte => byte.toString(16).padStart(2, '0')).join('');
      if (forEdit) setEditing({ ...editing!, key: value });
      else setSecret(value);
      setError('');
    } catch { setError('当前浏览器无法生成随机 Key。'); }
  }

  async function remove() {
    if (!deleting || busy) return;
    setBusy(deleting.id);
    setError('');
    try {
      await request('/share-keys/' + deleting.id, { method: 'DELETE' });
      setKeys(current => current.filter(item => item.id !== deleting.id));
      if (issued?.id === deleting.id) setIssued(null);
      if (editing?.id === deleting.id) setEditing(null);
      setDeleting(null);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setBusy(''); }
  }

  return <section className="sharing-page" aria-label="分享 Key 管理">
    <header className="workspace-intro">
      <div><span className="eyebrow"><span /> SHARE YOUR SPACE</span><h1>让朋友，也开始创作。</h1><p>每个 Key 对应一个独立作品库，你可以管理全部作品。</p></div>
      <span className="sharing-count"><KeyRound size={17} /> {keys.length} 个分享 Key</span>
    </header>
    {error && <div className="notice-banner error-banner" role="alert">{error}</div>}
    {issued && <div className="issued-key" role="status">
      <div><strong>{issued.name}的 Key 已保存</strong><p>复制并发送给朋友。离开此页后，已保存的 Key 不会回显。</p></div>
      <div className="issued-key-copy">
        <input aria-label="刚保存的分享 Key" readOnly value={issued.key} onFocus={event => event.target.select()} />
        <button type="button" className="secondary-button" onClick={() => void copy()}>{copied ? <Check size={15} /> : <Copy size={15} />}{copied ? '已复制' : '复制 Key'}</button>
        <button type="button" className="icon-button" aria-label="隐藏刚保存的 Key" onClick={() => setIssued(null)}><X size={16} /></button>
      </div>
    </div>}
    <div className="sharing-layout">
      <aside className="sharing-create">
        <h2><Plus size={18} /> 新建分享 Key</h2>
        <form onSubmit={create}>
          <label htmlFor="share-name">备注</label>
          <input id="share-name" value={name} onChange={event => setName(event.target.value)} placeholder="例如：小王" required maxLength={80} disabled={!!busy} />
          <div className="share-key-label"><label htmlFor="share-secret">自定义 Key</label><button type="button" className="text-button" disabled={!!busy} onClick={() => generate(false)}><RefreshCw size={13} />随机生成</button></div>
          <input id="share-secret" value={secret} onChange={event => setSecret(event.target.value)} placeholder="4–128 个字符，不含空白" required minLength={SHARE_KEY_MIN_LENGTH} maxLength={SHARE_KEY_MAX_LENGTH} autoComplete="off" spellCheck={false} disabled={!!busy} />
          <button className="primary-button" disabled={!!busy}>{busy === 'create' ? <LoaderCircle className="spin" size={16} /> : <Plus size={16} />}创建 Key</button>
        </form>
        <div className="sharing-note">
          <p>把网站地址和 Key 发给朋友，对方在登录页选择“分享 Key”即可进入。</p>
          <p>朋友只管理自己的作品和素材；费用使用你的 Modal 账户，所有任务共用生成队列。</p>
          <p>禁用或更换 Key 会使已有登录失效。已经提交的任务继续按队列处理，历史作品保留。</p>
          <p>删除 Key 后，其作品和素材保留，归管理员管理。</p>
        </div>
      </aside>
      <div className="sharing-list">
        <div className="sharing-list-heading"><h2>已创建的 Key</h2><button type="button" className="icon-button" aria-label="刷新分享 Key" disabled={loading || !!busy} onClick={() => void loadKeys()}><RefreshCw size={16} className={loading ? 'spin' : ''} /></button></div>
        {loading ? <div className="sharing-empty"><LoaderCircle className="spin" size={25} /><p>正在载入分享 Key</p></div>
          : keys.length === 0 ? <div className="sharing-empty"><KeyRound size={32} /><h3>还没有分享 Key</h3><p>为朋友创建一个 Key，就可以分享创作空间。</p></div>
            : keys.map(item => <article className="sharing-key-card" key={item.id}>
              <div className="sharing-key-heading">
                <div><h3 title={item.name}>{item.name}</h3><p>创建于 {new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</p></div>
                <span className={item.enabled ? 'key-state enabled' : 'key-state'}>{item.enabled ? '已启用' : '已禁用'}</span>
              </div>
              <div className="sharing-key-actions">
                <button type="button" className="text-button" disabled={!!busy} onClick={() => { setEditing({ id: item.id, name: item.name, key: '' }); setDeleting(null); setError(''); }}><Pencil size={14} />修改备注 / Key</button>
                <button type="button" className="secondary-button" disabled={!!busy} onClick={() => void toggle(item)}>{busy === item.id ? <LoaderCircle className="spin" size={14} /> : item.enabled ? <Ban size={14} /> : <CheckCircle2 size={14} />}{item.enabled ? '禁用' : '启用'}</button>
                <button type="button" className="text-button key-delete-button" disabled={!!busy} onClick={() => { setDeleting(item); setEditing(null); setError(''); }}><Trash2 size={14} />删除 Key</button>
              </div>
              {editing?.id === item.id && <form className="sharing-edit" aria-label={'修改 ' + item.name} onSubmit={save}>
                <div><label htmlFor={'edit-name-' + item.id}>备注</label><input id={'edit-name-' + item.id} value={editing.name} onChange={event => setEditing({ ...editing, name: event.target.value })} required maxLength={80} disabled={!!busy} /></div>
                <div><div className="share-key-label"><label htmlFor={'edit-key-' + item.id}>新 Key</label><button type="button" className="text-button" disabled={!!busy} onClick={() => generate(true)}><RefreshCw size={13} />随机生成</button></div><input id={'edit-key-' + item.id} value={editing.key} onChange={event => setEditing({ ...editing, key: event.target.value })} placeholder="留空保留原 Key" minLength={SHARE_KEY_MIN_LENGTH} maxLength={SHARE_KEY_MAX_LENGTH} autoComplete="off" spellCheck={false} disabled={!!busy} /></div>
                <div className="sharing-edit-actions"><button type="button" className="secondary-button" disabled={!!busy} onClick={() => setEditing(null)}>取消</button><button className="primary-button" disabled={!!busy}>{busy === item.id ? <LoaderCircle className="spin" size={15} /> : <Check size={15} />}保存修改</button></div>
              </form>}
              {deleting?.id === item.id && <div className="sharing-delete" role="alert"><p>删除“{item.name}”的 Key？该 Key 和已有登录将立即失效，作品与素材保留并归管理员管理。</p><div className="sharing-delete-actions"><button type="button" className="secondary-button" disabled={!!busy} onClick={() => setDeleting(null)}>保留 Key</button><button type="button" className="danger-button" disabled={!!busy} onClick={() => void remove()}>{busy === item.id ? <LoaderCircle className="spin" size={15} /> : <Trash2 size={15} />}确认删除 Key</button></div></div>}
            </article>)}
      </div>
    </div>
  </section>;
}
