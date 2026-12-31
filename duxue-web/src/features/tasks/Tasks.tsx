import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import type { Data } from '../../api/resources';
import styles from './Tasks.module.css';

const labels: Record<string, string> = {
  active: '已开启', paused: '已暂停', auto_paused: '自动暂停', completed: '已结束',
  queued: '排队中', running: '执行中', succeeded: '已完成', failed: '执行失败',
  partial: '部分完成', cancelled: '已取消', skipped: '无新增',
};

function timing(item: Data) {
  const clock = item.schedule;
  if (!clock) return '立即在后台执行';
  const days = clock.weekdays.map((n: number) => '日一二三四五六'[n]).join('、');
  const repeat = clock.frequency === 'once' ? clock.on : clock.frequency === 'weekly' ? '每周' + days : '每天';
  return [repeat, clock.at.slice(0, 5), clock.timezone].join(' ');
}

export function TaskProposal({ preview, edit, onDone }: {
  preview: Data; edit?: Data; onDone?: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState('');
  async function confirm() {
    setBusy(true);
    try {
      if (edit) {
        await api('v1/tasks/' + edit.id, 'PATCH', {
          revision: edit.revision, action: 'edit', proposal: preview.proposal,
        });
      } else {
        await api('v1/tasks', 'POST', {command_id: preview.command_id, proposal: preview.proposal});
      }
      setDone(true);
      onDone?.();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return <section className={styles.proposal}>
    {preview.original && <p>原始要求　{preview.original}</p>}
    {preview.accepted?.map((goal: string, i: number) => <p key={i}>将执行　{goal}</p>)}
    {preview.excluded?.map((item: Data, i: number) => <p key={i}>无法执行「{item.goal}」 · {item.reason}</p>)}
    {preview.proposal && <>
      <strong>{timing(preview)}</strong>
      <p>{preview.next_run_at && '下次执行 ' + new Date(preview.next_run_at).toLocaleString()}</p>
      <button disabled={busy || done} onClick={confirm}>{done ? '已确认' : busy ? '正在提交…' : '确认执行以上可用事项'}</button>
    </>}
    {error && <p role="alert">{error}</p>}
  </section>;
}

export function Tasks({ thread, openThread }: {thread: string; openThread: (id: string) => void}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [visible, setVisible] = useState(false);
  const [data, setData] = useState<Data>({tasks: [], runs: []});
  const [input, setInput] = useState('');
  const [edit, setEdit] = useState<Data>();
  const [preview, setPreview] = useState<Data>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const version = useRef(0);
  async function refresh() {
    const id = ++version.current;
    try {
      const page = await api('v1/tasks');
      if (id === version.current) setData(page);
    } catch (e) {
      if (dialog.current?.open) setError((e as Error).message);
    }
  }
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => {
      if (!document.hidden) void refresh();
    }, visible ? 5000 : 60000);
    return () => clearInterval(timer);
  }, [visible]);
  async function act(path: string, body?: Data) {
    setBusy(true);
    setError('');
    try {
      await api('v1/' + path, body ? 'PATCH' : 'POST', body);
      await refresh();
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  function clear() {
    setEdit(undefined);
    setPreview(undefined);
    setInput('');
    void refresh();
  }
  async function plan() {
    setBusy(true);
    setError('');
    try {
      setPreview(await api('v1/tasks/preview', 'POST', {
        instruction: input, thread_id: edit ? edit.plan.thread_id : thread || null,
      }));
    } catch (e) { setError((e as Error).message); }
    finally { setBusy(false); }
  }
  const unread = data.runs.some((r: Data) => r.finished_at && !r.read_at && r.status !== 'cancelled');
  return <>
    <button type="button" className="rail-btn" title="任务" aria-label="任务" onClick={() => {
      setVisible(true);
      dialog.current?.showModal();
    }}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7">
        <circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>
        {unread && <circle cx="20" cy="4" r="3" fill="#d77036" stroke="white"/>}
      </svg>
      <span className="sidebar-label">任务</span>
    </button>
    <dialog ref={dialog} aria-label="任务" className={styles.panel} onClose={() => setVisible(false)}>
      <header><h2>任务</h2><button onClick={() => dialog.current?.close()}>关闭</button></header>
      <textarea aria-label="任务要求" maxLength={1800} disabled={busy} value={input}
        placeholder="例如，每周五下午四点，找一篇适合高中生的时评并设计两个讨论题"
        onChange={e => {setInput(e.target.value); setPreview(undefined);}}/>
      <button disabled={busy || !input.trim()} onClick={plan}>{edit ? '预览修改' : '预览任务'}</button>
      {(edit || preview) && <button onClick={clear}>取消</button>}
      {error && <p role="alert">{error}</p>}
      {preview && <><p>{preview.content}</p><TaskProposal key={preview.command_id} preview={preview} edit={edit} onDone={clear}/></>}
      <h3>定时安排</h3>
      {!data.tasks.length && <p>还没有定时任务</p>}
      {data.tasks.map((task: Data) => <article key={task.id}>
        <small>{labels[task.status]} · {timing(task.plan)}</small>
        <p>{task.plan.instruction}</p>
        {task.next_run_at && <p>下次执行 {new Date(task.next_run_at).toLocaleString()}</p>}
        <button disabled={busy} onClick={() => act('tasks/'+task.id+'/run-now?command_id='+crypto.randomUUID())}>试跑</button>
        {task.status !== 'completed' && <>
          <button disabled={busy} onClick={() => act('tasks/'+task.id, {action:task.status==='active'?'pause':'resume',revision:task.revision})}>{task.status==='active'?'暂停':'恢复'}</button>
          <button disabled={busy} onClick={() => {setEdit(task); setInput(task.plan.instruction); setPreview(undefined); dialog.current?.scrollTo(0,0);}}>修改</button>
        </>}
        <button disabled={busy} onClick={() => act('tasks/'+task.id,{action:'archive',revision:task.revision})}>归档</button>
      </article>)}
      <h3>最近执行</h3>
      {!data.runs.length && <p>还没有执行记录</p>}
      {data.runs.map((run: Data) => <article key={run.id}>
        <small>{run.trigger==='trial'?'试跑 · ':''}{labels[run.status]} · {new Date(run.created_at).toLocaleString()}</small>
        <p>{run.plan.instruction}</p>
        {run.result.content && <p>{run.result.content.slice(0,200)} · 待复核</p>}
        {run.result.missing?.map((item: string,i: number)=><p key={i}>{item}</p>)}
        {run.result.error && <p>{run.result.error==='auth_revoked'?'请检查学生授权':'执行未完成，可稍后再试'}</p>}
        {run.result.thread_id && <button onClick={() => {
          void act('task-runs/'+run.id+'/read');
          dialog.current?.close();
          openThread(run.result.thread_id);
        }}>打开结果并继续对话</button>}
        {run.finished_at && !run.read_at && <button onClick={() => act('task-runs/'+run.id+'/read')}>标为已读</button>}
        {!run.finished_at && <button disabled={busy} onClick={() => act('task-runs/'+run.id+'/cancel')}>取消执行</button>}
      </article>)}
    </dialog>
  </>;
}
