import { useState } from "react";

// Stands in for Amazon Cognito's managed login page in mock mode (VITE_MOCK=1). It sends the browser back with a
// fake ?code= carrying the user name and groups, the way Cognito sends back a real one.
export default function MockLogin() {
  const q = new URLSearchParams(location.search);
  const [user, setUser] = useState("gazeek-role-switcher-test");
  const [groups, setGroups] = useState("developers");
  const go = (e: React.FormEvent) => {
    e.preventDefault();
    const back = new URLSearchParams({ code: `mock-${encodeURIComponent(`${user}|${groups}`)}`, state: q.get("state") || "" });
    location.assign(`${q.get("redirect_uri") || "/"}?${back}`);
  };
  return (
    <div className="wrap">
      <form className="card hero mock-login" onSubmit={go}>
        <span className="badge" style={{ background: "var(--staging)" }}>Mock sign-in</span>
        <h2>Amazon Cognito managed login (pretend)</h2>
        <p className="meta">The real page is hosted by Cognito. This one only exists in mock mode.</p>
        <label>
          User name
          <input value={user} onChange={(e) => setUser(e.target.value)} name="username" autoComplete="off" />
        </label>
        <label>
          Groups
          <select value={groups} onChange={(e) => setGroups(e.target.value)} name="groups">
            <option value="developers">developers</option>
            <option value="readonly">readonly</option>
          </select>
        </label>
        <button className="btn primary big" type="submit" data-testid="mock-submit">Sign in</button>
      </form>
    </div>
  );
}
