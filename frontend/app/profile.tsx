import { useState, FormEvent } from "react";
import { createDemoSession, Diet, Profile, send } from "@/services/api";

function Fields({ profile }: { profile?: Profile }) {
  return <>
    <label>Name<input name="name" defaultValue={profile?.name} required maxLength={120} /></label>
    <label>City<input name="city" defaultValue={profile?.city ?? "Bengaluru"} required minLength={2} maxLength={80} /></label>
    <label>Diet<select name="diet" defaultValue={profile?.diet ?? "veg"}>
      <option value="veg">Vegetarian</option><option value="nonveg">No dietary restriction</option>
      <option value="jain">Jain</option><option value="eggetarian">Eggetarian</option>
    </select></label>
    <label>Allergens to avoid (comma-separated)<input name="allergens" defaultValue={profile?.allergens.join(", ")} /></label>
    <label>Delivery address<textarea name="address" defaultValue={profile?.address?.address} required minLength={5} maxLength={500} /></label>
    <label>Default budget (₹)<input name="budget" type="number" min="0" max="100000" defaultValue={profile?.budget ?? ""} /></label>
  </>;
}

function values(form: FormData) {
  const read = (name: string) => String(form.get(name) ?? "").trim();
  return {
    name: read("name"), city: read("city"), diet: read("diet") as Diet,
    allergens: read("allergens").split(",").map(value => value.trim()).filter(Boolean),
    address: read("address"), budget: read("budget") ? Number(read("budget")) : null,
  };
}

export function Preferences({ profile, busy, onSaved }: { profile: Profile; busy: boolean; onSaved: (profile: Profile) => void }) {
  const [saving, setSaving] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  async function save(changes: object, message: string) {
    setSaving(true);
    setStatus("");
    setError("");
    try {
      onSaved(await send<Profile>("/api/auth/me", "PATCH", changes));
      setStatus(message);
    } catch (error) { setError(String(error instanceof Error ? error.message : error)); }
    finally { setSaving(false); }
  }
  return <form className="form" key={JSON.stringify(profile)} onSubmit={event => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const taste = form.get("taste");
    void save({ ...values(form), prefer_spicy: taste === "" ? null : taste === "spicy" }, "Preferences saved.");
  }}>
    <h2>Delivery and dietary preferences</h2>
    <Fields profile={profile} />
    <label>Spice preference<select name="taste" defaultValue={profile.prefer_spicy == null ? "" : profile.prefer_spicy ? "spicy" : "mild"}>
      <option value="">No preference</option><option value="spicy">Spicy</option><option value="mild">Mild</option>
    </select></label>
    <button className="primary" disabled={busy || saving}>Save preferences</button>
    <button type="button" className="secondary" disabled={busy || saving} onClick={() => void save(
      { diet: null, allergens: [], budget: null, prefer_spicy: null }, "Saved food preferences cleared.",
    )}>Clear saved food preferences</button>
    {status && <p role="status">{status}</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </form>;
}

export function Account({ onSession, disabled }: { onSession: (token: string) => void; disabled?: boolean }) {
  const [signup, setSignup] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function authenticate(run: () => Promise<{ token: string }>) {
    setBusy(true);
    setError("");
    try { onSession((await run()).token); }
    catch (error) { setError(String(error instanceof Error ? error.message : error)); }
    finally { setBusy(false); }
  }
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    void authenticate(() => send(`/api/auth/${signup ? "signup" : "login"}`, "POST", {
      email: form.get("email"), password: form.get("password"), ...(signup ? values(form) : {}),
    }));
  }
  return <section className="account">
    <div className="controls">
      <button className="secondary" disabled={disabled || busy} aria-pressed={!signup} onClick={() => { setSignup(false); setError(""); }}>Sign in</button>
      <button className="secondary" disabled={disabled || busy} aria-pressed={signup} onClick={() => { setSignup(true); setError(""); }}>Create account</button>
      <button className="secondary" disabled={disabled || busy} onClick={() => void authenticate(createDemoSession)}>Start new demo</button>
    </div>
    <form className="form" onSubmit={submit}>
      <label>Email<input name="email" type="email" autoComplete="email" required /></label>
      <label>Password<input name="password" type="password" autoComplete={signup ? "new-password" : "current-password"} minLength={signup ? 10 : undefined} required /></label>
      {signup && <Fields />}
      <button className="primary" disabled={disabled || busy}>{signup ? "Register" : "Log in"}</button>
      {error && <p role="alert" className="error">{error}</p>}
    </form>
  </section>;
}
