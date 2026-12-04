import { useEffect, useState } from 'react';
import { api } from './api';
import type { Data } from './api/resources';
export default function Family({ changed }: { changed: () => Promise<void> }) {
  const [house, setHouse] = useState<Data>({ wards: [], incoming: [] }),
    [id, setId] = useState(''),
    [date, setDate] = useState(new Date().toLocaleDateString('en-CA')),
    [report, setReport] = useState<Data>(),
    [devices, setDevices] = useState<Data[]>([]),
    [name, setName] = useState(''),
    [grade, setGrade] = useState('middle'),
    [email, setEmail] = useState(''),
    [notice, setNotice] = useState(''),
    [busy, setBusy] = useState(false);
  async function load() {
    const h = await api('guardian-members');
    setHouse(h);
    setId((old) =>
      h.wards.some((w: Data) => w.id === old) ? old : h.wards[0]?.id || '',
    );
  }
  useEffect(() => {
    load().catch((e) => setNotice(e.message));
  }, []);
  useEffect(() => {
    let live = true;
    setReport(undefined);
    setDevices([]);
    setNotice('');
    if (id && date)
      Promise.all([
        api('evaluation/evening-reports?ward_id=' + id + '&date=' + date),
        api('wards/' + id + '/devices'),
      ])
        .then(([r, d]) => {
          if (live) {
            setReport(r);
            setDevices(d);
          }
        })
        .catch((e) => {
          if (live) setNotice(e.message);
        });
    return () => {
      live = false;
    };
  }, [id, date]);
  async function action(path: string, body?: object, method = 'POST') {
    setBusy(true);
    try {
      const r = await api(path, method, body);
      setNotice(
        r?.invite_code
          ? '绑定码 ' + r.invite_code + '（10 分钟有效）'
          : '已完成',
      );
      await load();
      await changed();
      if (body && 'display_name' in body) {
        setId(r.id);
        setName('');
      }
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const names: Record<string, string> = {
    writing: '书写',
    reading_material: '阅读材料',
    handling_material: '整理材料',
    still_with_material: '面对材料静止',
    other_visible_activity: '其他可见活动',
    away: '离座',
    unknown: '无法判断',
    missing: '缺少图片',
  };
  const remove = (path: string, question: string) => {
    if (window.confirm(question)) action(path, undefined, 'DELETE');
  };
  const child = house.wards.find((w: Data) => w.id === id);
  return (
    <>
      <h1>孩子与家庭</h1>
      {house.incoming.map((v: Data) => (
        <article key={v.id}>
          {v.inviter} 邀请你共管 {v.ward_name}{' '}
          <button
            disabled={busy}
            onClick={() => action('guardian-invites/' + v.id + '/accept')}
          >
            接受邀请
          </button>
        </article>
      ))}
      {child && (
        <section className="paper">
          <div className="tools">
            <select
              aria-label="孩子"
              value={id}
              onChange={(e) => setId(e.target.value)}
            >
              {house.wards.map((w: Data) => (
                <option key={w.id} value={w.id}>
                  {w.name}
                </option>
              ))}
            </select>
            <input
              type="date"
              value={date}
              onChange={(e) => setDate(e.target.value)}
            />
          </div>
          <h2>晚间学习报告</h2>
          <p>
            {report?.summary ||
              (report?.status === 'pending'
                ? '当日晚报尚未生成。'
                : '正在读取…')}
          </p>
          {report?.version && (
            <small>
              第 {report.version} 版 · 截止{' '}
              {new Date(report.cutoff_at).toLocaleString()}
            </small>
          )}
          {report?.status === 'partial' && (
            <p>部分证据缺失，缺失时段不计为不专注。</p>
          )}
          {typeof report?.observation?.coverage?.ratio === 'number' && (
            <p>
              采集覆盖率 {Math.round(report.observation.coverage.ratio * 100)}%
            </p>
          )}
          {Object.entries(report?.observation?.totals || {}).map(
            ([key, value]) => (
              <p key={key}>
                {names[key] || '其他活动'} · 约 {Math.floor(Number(value) / 60)}{' '}
                分钟
              </p>
            ),
          )}
          {report?.tutoring && (
            <p>
              当日可核验答疑 {report.tutoring.verified_count ?? '待确认'} 项
            </p>
          )}
          {report?.creation_footprints?.map((f: Data, i: number) => (
            <p key={i}>{f.title}</p>
          ))}
          <h3>设备与绑定</h3>
          {devices.map((d) => (
            <p key={d.id}>
              {d.device_type} · {d.status === 'online' ? '在线' : '离线'}
            </p>
          ))}
          <div className="tools">
            <button
              disabled={busy}
              onClick={() => action('wards/' + id + '/devices/invite')}
            >
              生成设备绑定码
            </button>
            <button
              disabled={busy}
              onClick={() => action('wards/' + id + '/login-invite')}
            >
              生成学生登录码
            </button>
          </div>
          <h3>家庭共管</h3>
          {child.members?.map((m: Data) => (
            <p key={m.id}>
              {m.name} · {(m.email || m.phone)}{' '}
              <button
                disabled={busy}
                onClick={() =>
                  remove(
                    'wards/' + id + '/guardian-members/' + m.id,
                    '确认移除这位共管成员？',
                  )
                }
              >
                移除成员
              </button>
            </p>
          ))}
          {child.pending?.map((m: Data) => (
            <p key={m.id}>
              {(m.email || m.phone)} · 待接受{' '}
              <button
                disabled={busy}
                onClick={() =>
                  remove(
                    'wards/' + id + '/guardian-invites/' + m.id,
                    '确认撤回这份邀请？',
                  )
                }
              >
                撤回邀请
              </button>
            </p>
          ))}
          {child.can_leave && (
            <button
              disabled={busy}
              onClick={() =>
                remove(
                  'wards/' + id + '/guardian-members/me',
                  '确认退出共管？退出后将失去此学生的访问权。',
                )
              }
            >
              退出共管
            </button>
          )}
          {child.can_manage && (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                action('wards/' + id + '/guardian-invites', email.includes('@') ? { email } : { phone: email });
              }}
            >
              <label>
                邀请家庭成员
                <input
                  type="text" placeholder="邮箱或手机号"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                />
              </label>
              <button disabled={busy}>发起共管邀请</button>
            </form>
          )}
        </section>
      )}
      <section className="paper">
        <h2>添加孩子</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            action('wards', { display_name: name, grade_stage: grade });
          }}
        >
          <label>
            孩子姓名
            <input
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <select
            aria-label="学段"
            value={grade}
            onChange={(e) => setGrade(e.target.value)}
          >
            <option value="primary">小学</option>
            <option value="middle">初中</option>
            <option value="high">高中</option>
          </select>{' '}
          <button disabled={busy}>创建档案</button>
        </form>
      </section>
      <p role="status">{notice}</p>
    </>
  );
}
