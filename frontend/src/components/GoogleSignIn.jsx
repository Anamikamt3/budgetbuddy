import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { errorMessage } from '../api.js';
import { useAuth } from '../context/AuthContext.jsx';
import { useToast } from './Toast.jsx';

const CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID;
const SCRIPT_URL = 'https://accounts.google.com/gsi/client';

// Loads Google's sign-in library once
function loadGoogleScript() {
  return new Promise((resolve, reject) => {
    if (window.google && window.google.accounts) {
      resolve();
      return;
    }
    const existing = document.querySelector(`script[src="${SCRIPT_URL}"]`);
    if (existing) {
      existing.addEventListener('load', resolve);
      existing.addEventListener('error', reject);
      return;
    }
    const script = document.createElement('script');
    script.src = SCRIPT_URL;
    script.async = true;
    script.defer = true;
    script.onload = resolve;
    script.onerror = reject;
    document.head.appendChild(script);
  });
}

// "or" divider and the Continue with Google button. It shows nothing if
// VITE_GOOGLE_CLIENT_ID is not set, so the app still works without Google.
export default function GoogleSignIn() {
  const { loginWithGoogle } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const box = useRef(null);
  const [loadFailed, setLoadFailed] = useState(false);

  // Always holds the newest functions, so the Google button is drawn only once
  const latest = useRef({});
  latest.current = { loginWithGoogle, toast, navigate };

  async function handleCredential(response) {
    const { loginWithGoogle: signIn, toast: notify, navigate: go } = latest.current;
    try {
      const created = await signIn(response.credential);
      notify(created ? 'Welcome to BudgetBuddy! Your account is ready.' : 'Signed in with Google');
      go('/', { replace: true });
    } catch (err) {
      notify(errorMessage(err), 'error');
    }
  }

  useEffect(() => {
    if (!CLIENT_ID) return undefined;
    let cancelled = false;
    loadGoogleScript()
      .then(() => {
        if (cancelled || !box.current) return;
        window.google.accounts.id.initialize({ client_id: CLIENT_ID, callback: handleCredential });
        window.google.accounts.id.renderButton(box.current, {
          theme: 'outline',
          size: 'large',
          shape: 'pill',
          text: 'continue_with',
          width: Math.min(400, Math.max(200, box.current.offsetWidth)),
        });
      })
      .catch(() => setLoadFailed(true));
    return () => { cancelled = true; };
  }, []);

  if (!CLIENT_ID) return null;

  return (
    <div className="google-signin">
      <div className="or-divider"><span>or</span></div>
      <div ref={box} className="google-button" />
      {loadFailed && <p className="panel-note">Google sign-in could not load. Check your internet connection.</p>}
    </div>
  );
}