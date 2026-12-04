import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import api, { errorMessage } from '../api.js';
import Icon from '../components/Icon.jsx';
import { useToast } from '../components/Toast.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { currentMonth } from '../format.js';
import usePageTitle from '../hooks/usePageTitle.js';

// How each kind of suggestion looks (reuses the notification styles)
const LOOK = {
  warning: { tone: 'warn', icon: 'alert', label: 'Needs attention' },
  tip: { tone: 'info', icon: 'star', label: 'Tip' },
  positive: { tone: 'ok', icon: 'check', label: 'Going well' },
  goal: { tone: 'violet', icon: 'goals', label: 'Goal' },
};

function SuggestionList({ items }) {
  return items.map((s) => {
    const look = LOOK[s.type] || LOOK.tip;
    return (
      <div className="notif" key={s.key}>
        <div className={`notif-icon ${look.tone}`}><Icon name={look.icon} /></div>
        <div className="notif-main">
          <div className="notif-message">{s.title}</div>
          <p className="sugg-detail">{s.detail}</p>
          <div className="notif-meta"><span>{look.label}</span></div>
        </div>
      </div>
    );
  });
}

export default function Suggestions() {
  usePageTitle('Suggestions');
  const toast = useToast();
  const { isPremium } = useAuth();

  const [month, setMonth] = useState(currentMonth());
  const [data, setData] = useState(null);
  const [ai, setAi] = useState(null);             // { suggestions, remaining } from the AI coach
  const [asking, setAsking] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await api.get('/finance/suggestions/', { params: { month } });
      setData(res.data);
    } catch (err) {
      toast(errorMessage(err), 'error');
    }
  }, [month, toast]);

  useEffect(() => {
    setAi(null);                                  // advice belongs to one month
    if (month) load();
  }, [month, load]);

  async function askAi() {
    setAsking(true);
    try {
      const res = await api.post('/finance/suggestions/ai/', { month });
      setAi(res.data);
    } catch (err) {
      toast(errorMessage(err), 'error');
    } finally {
      setAsking(false);
    }
  }

  const info = data ? data.ai : null;

  return (
    <>
      <header className="page-head with-actions">
        <div>
          <h1>Smart suggestions</h1>
          <p>Ideas for spending and saving, based on your own numbers.</p>
        </div>
        <div className="head-actions">
          <div className="field" style={{ margin: 0 }}>
            <label className="sr-only" htmlFor="month">Month</label>
            <input id="month" type="month" value={month} onChange={(e) => setMonth(e.target.value)} />
          </div>
        </div>
      </header>

      <section className="panel wide">
        <div className="panel-head"><h2>Suggestions for you</h2></div>
        <p className="panel-note">Worked out instantly from your budgets, spending, savings and goals.</p>
        {data && <SuggestionList items={data.suggestions} />}
      </section>

      <section className="panel wide ai-panel">
        <div className="panel-head">
          <h2>AI coach <span className="ai-badge">Premium</span></h2>
        </div>
        <p className="panel-note">
          An AI model (Llama, run by Groq) reads a summary of your month and writes personalised advice.
          Only totals, budgets and goal progress are sent. Your name, email and expense notes never leave BudgetBuddy.
        </p>

        {!isPremium && (
          <div className="empty">
            <strong>The AI coach is a Premium feature</strong>
            Upgrade to get personalised advice written for your month.
            <Link className="button" to="/premium" style={{ marginTop: 14 }}><Icon name="lock" />See Premium</Link>
          </div>
        )}

        {isPremium && info && !info.configured && (
          <div className="notice" role="status">The AI coach is not set up on this server yet.</div>
        )}

        {isPremium && info && info.configured && (
          <>
            <button type="button" className="button" onClick={askAi} disabled={asking}>
              {asking ? 'Thinking...' : ai ? 'Ask again' : 'Get AI advice'}
            </button>
            {ai && <span className="panel-note" style={{ marginLeft: 12 }}>{ai.remaining} request{ai.remaining === 1 ? '' : 's'} left today</span>}
            {ai && (
              <div style={{ marginTop: 16 }}>
                <SuggestionList items={ai.suggestions} />
                <p className="panel-note">AI-generated guidance for ideas only. It is not financial advice.</p>
              </div>
            )}
          </>
        )}
      </section>
    </>
  );
}