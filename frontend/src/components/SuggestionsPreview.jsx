import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import api from '../api.js';
import Icon from './Icon.jsx';

const ICON = { warning: 'alert', tip: 'star', positive: 'check', goal: 'goals' };
const TONE = { warning: 'warn', tip: 'info', positive: 'ok', goal: 'violet' };

// A small "Suggestions" card for the Dashboard: the top three ideas, with a link to all of them
export default function SuggestionsPreview() {
  const [items, setItems] = useState(null);

  useEffect(() => {
    api.get('/finance/suggestions/')
      .then((res) => setItems(res.data.suggestions.slice(0, 3)))
      .catch(() => setItems([]));
  }, []);

  if (!items || items.length === 0) return null;

  return (
    <section className="panel wide">
      <div className="panel-head">
        <h2>Smart suggestions</h2>
        <Link to="/suggestions">See all</Link>
      </div>
      {items.map((s) => (
        <div className="notif" key={s.key}>
          <div className={`notif-icon ${TONE[s.type] || 'info'}`}><Icon name={ICON[s.type] || 'star'} /></div>
          <div className="notif-main">
            <div className="notif-message">{s.title}</div>
            <p className="sugg-detail">{s.detail}</p>
          </div>
        </div>
      ))}
    </section>
  );
}