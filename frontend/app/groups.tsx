import { useQuery, useQueryClient } from "@tanstack/react-query";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ApiError, Dish, localTime, money, Order, Profile, Restaurant, send } from "@/services/api";
import { DishList } from "./discover";
import { OrderTimeline, terminal } from "./orders";

type GroupSummary = { id: string; restaurant: string; order_id: string | null };
type Address = { address: string; city: string };
type Totals = {
  subtotal: number; service_fee: number; delivery_fee: number; tax: number; total: number;
  estimated_delivery_minutes: number | null;
};
type GroupItem = { dish_id: string; owner_id: string; name: string; quantity: number; line_total: number };
type Group = GroupSummary & {
  version: number; organizer: boolean; organizer_id: string; viewer_id: string; address: Address | null;
  budget: number; max_eta_minutes: number; exclusions: string[];
  members: { id: string; name: string }[];
  items: GroupItem[];
  removals: { id: string; actor_id: string; owner_id: string; actor_name: string | null; owner_name: string | null; dish_name: string; at: string }[];
  totals: Totals; warnings: string[];
};
type Quote = {
  version: number; confirmation_id: string; expires_at: string; address: Address; totals: Totals;
  items: { name: string; quantity: number; owner: string; line_total: number }[];
  additional_confirmation_required: boolean;
};
const uuid = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;

export function hasGroupInvite() {
  return new URLSearchParams(window.location.hash.slice(1)).has("group");
}

function SettingsFields({ address, group }: { address?: Address | null; group?: Group }) {
  return <>
    <label>Group delivery address<input name="address" required minLength={5} maxLength={500} defaultValue={address?.address} /></label>
    <label>Delivery city<input name="city" required maxLength={80} defaultValue={address?.city} /></label>
    <label>Group budget with fees and tax (₹)<input name="budget" required type="number" min="1" max="100000" defaultValue={group?.budget} /></label>
    <label>Maximum delivery time (minutes)<input name="max_eta_minutes" required type="number" min="1" max="300" defaultValue={group?.max_eta_minutes} /></label>
    <label>Group allergen exclusions (comma-separated)<input name="exclusions" defaultValue={group?.exclusions.join(", ")} /></label>
  </>;
}

function settings(form: FormData) {
  return {
    address: String(form.get("address") ?? "").trim(), city: String(form.get("city") ?? "").trim(),
    budget: Number(form.get("budget")), max_eta_minutes: Number(form.get("max_eta_minutes")),
    exclusions: String(form.get("exclusions") ?? "").split(",").map(value => value.trim()).filter(Boolean),
  };
}

function GroupTotals({ totals }: { totals: Totals }) {
  const amounts = [
    ["Subtotal", totals.subtotal], ["Service fee", totals.service_fee], ["Delivery fee", totals.delivery_fee],
    ["Tax", totals.tax], ["Total", totals.total],
  ] as const;
  return <dl className="totals">
    {amounts.map(([label, value]) => <div className="price-row" key={label}><dt>{label}</dt><dd>{money(value)}</dd></div>)}
    {totals.estimated_delivery_minutes != null && <div className="price-row"><dt>Estimated delivery</dt><dd>{totals.estimated_delivery_minutes} min</dd></div>}
  </dl>;
}

export function Groups({ token, profile }: { token: string; profile?: Profile }) {
  const cache = useQueryClient();
  const [selection, setSelection] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [invite, setInvite] = useState(() => new URLSearchParams(window.location.hash.slice(1)));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const creation = useRef<{ input: string; id: string } | null>(null);
  useEffect(() => {
    const readInvite = () => setInvite(new URLSearchParams(window.location.hash.slice(1)));
    window.addEventListener("hashchange", readInvite);
    return () => window.removeEventListener("hashchange", readInvite);
  }, []);
  const list = useQuery({ queryKey: ["groups", token], queryFn: () => api<GroupSummary[]>("/api/groups") });
  const restaurants = useQuery({
    queryKey: ["group-restaurants", token], enabled: showCreate,
    queryFn: () => api<Restaurant[]>("/api/restaurants?limit=50"),
  });

  function open(group: Group) {
    cache.setQueryData(["group", token, group.id], group);
    void cache.invalidateQueries({ queryKey: ["groups", token] });
    setSelection(group.id);
    setShowCreate(false);
  }

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (error) { setError(error instanceof Error ? error.message : String(error)); }
    finally { setBusy(false); }
  }

  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = { ...settings(form), restaurant_id: form.get("restaurant_id") };
    const input = JSON.stringify(payload);
    if (creation.current?.input !== input) creation.current = { input, id: crypto.randomUUID() };
    const id = creation.current.id;
    void run(async () => {
      open(await send<Group>("/api/groups", "POST", { ...payload, id }));
      creation.current = null;
    });
  }

  function join() {
    const group = invite.get("group") ?? "";
    if (!uuid.test(group)) {
      setError("This group invitation is invalid.");
      return;
    }
    void run(async () => {
      open(await send<Group>(`/api/groups/${group}/join`, "POST", { token: invite.get("invite") }));
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
      setInvite(new URLSearchParams());
    });
  }

  return <section className="content">
    <h1>Group orders</h1>
    {invite.has("group") && <button className="primary" disabled={busy} onClick={join}>Join invited group</button>}
    <div className="controls">
      <label>Your groups <select value={selection} onChange={event => { setSelection(event.target.value); setShowCreate(false); }}>
        <option value="">Choose a group</option>
        {list.data?.map(group => <option key={group.id} value={group.id}>{group.restaurant} · {group.id.slice(0, 8)}{group.order_id ? " · Ordered" : ""}</option>)}
      </select></label>
      <button className="secondary" disabled={busy} onClick={() => { setShowCreate(!showCreate); setSelection(""); }}>New group</button>
    </div>
    {(error || list.error) && <p className="error" role="alert">{error || list.error?.message}</p>}
    {showCreate && <form className="form" onSubmit={create}>
      <label>Restaurant<select name="restaurant_id" required defaultValue="">
        <option value="" disabled>Choose an open restaurant</option>
        {restaurants.data?.map(item => <option key={item.id} value={item.id}>{item.name} · {item.city}</option>)}
      </select></label>
      {restaurants.error && <p role="alert">{restaurants.error.message}</p>}
      {restaurants.data?.length === 0 && <p>No open restaurants match your city and preferences.</p>}
      <SettingsFields address={profile?.address ?? (profile ? { address: "", city: profile.city } : null)} />
      <button className="primary" disabled={busy || !restaurants.data?.length}>Create group</button>
    </form>}
    {selection && <GroupDetail key={selection} id={selection} token={token} onLeave={() => {
      setSelection("");
      void cache.invalidateQueries({ queryKey: ["groups", token] });
    }} />}
  </section>;
}

function GroupDetail({ id, token, onLeave }: { id: string; token: string; onLeave: () => void }) {
  const cache = useQueryClient();
  const path = `/api/groups/${id}`;
  const key = ["group", token, id];
  const group = useQuery({
    queryKey: key, queryFn: () => api<Group>(path), refetchInterval: 4000, retry: false,
  });
  const data = group.data;
  const menu = useQuery({
    queryKey: [...key, "menu", data?.version], enabled: !!data && !group.error && !data.order_id,
    queryFn: () => api<Dish[]>(`${path}/menu`), refetchOnWindowFocus: true,
  });
  const order = useQuery({
    queryKey: [...key, "order"], enabled: !!data?.order_id && !group.error,
    queryFn: () => api<Order>(`${path}/order`), refetchInterval: query => terminal(query.state.data?.status) ? false : 3000,
  });
  const [preview, setPreview] = useState<Quote | null>(null);
  const [additional, setAdditional] = useState("");
  const checkoutKey = useRef("");
  const itemRetry = useRef<{ input: string; requestId: string; version: number } | null>(null);
  const [link, setLink] = useState("");
  const [expiry, setExpiry] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); }
    catch (error) {
      setError(error instanceof Error ? error.message : String(error));
      if (error instanceof ApiError && error.status === 409) {
        setPreview(null);
        itemRetry.current = null;
      }
      void group.refetch();
    } finally { setBusy(false); }
  }

  if (group.error) return <p role="alert" className="error">{group.error.message}</p>;
  if (!data) return <p>Loading group…</p>;
  const current = data;
  const quote = preview?.version === current.version && !current.order_id ? preview : null;
  const member = (id: string, previousName?: string | null) => {
    const name = current.members.find(person => person.id === id)?.name ?? previousName ?? "Former member";
    if (id === current.viewer_id) return `${name} (you)`;
    return current.members.filter(person => person.name === name).length > 1 ? `${name} (${id.slice(0, 8)})` : name;
  };

  function change(dish: string, quantity: number, owner = current.viewer_id) {
    if (quantity < 0 || quantity > 50) return;
    const input = JSON.stringify([dish, quantity, owner]);
    if (itemRetry.current?.input !== input) itemRetry.current = { input, requestId: crypto.randomUUID(), version: current.version };
    const { requestId, version } = itemRetry.current;
    void run(async () => {
      const next = await send<Group>(`${path}/items/${dish}`, "PATCH", { owner_id: owner, quantity, version, request_id: requestId });
      cache.setQueryData(key, next);
      itemRetry.current = null;
    });
  }

  function review() {
    void run(async () => {
      const next = await send<Quote>(`${path}/preview`, "POST", { version: current.version });
      checkoutKey.current = crypto.randomUUID();
      setAdditional("");
      setPreview(next);
    });
  }

  return <>
    <h2>{current.restaurant}</h2>
    <p>Budget {money(current.budget)} · Delivery limit {current.max_eta_minutes} min</p>
    {!!current.exclusions.length && <p>Group exclusions · {current.exclusions.join(", ")}</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {current.order_id ? <>
      {order.data ? <OrderTimeline order={order.data} /> : <p>{order.error?.message ?? "Loading order status…"}</p>}
    </> : <>
      <h3>Members</h3>
      <ul>{current.members.map(person => <li key={person.id}>{member(person.id)}{person.id === current.organizer_id ? " (organizer)" : ""}
        {current.organizer && person.id !== current.organizer_id && <button className="secondary" disabled={busy} onClick={() => void run(async () => {
          await send(`${path}/members/${person.id}`, "DELETE");
          await group.refetch();
        })}>Remove member · {person.name}</button>}
      </li>)}</ul>
      {!current.organizer && <button className="secondary" disabled={busy} onClick={() => void run(async () => {
        await send(`${path}/members/${current.viewer_id}`, "DELETE");
        onLeave();
      })}>Leave group</button>}
      {current.organizer && <details>
        <summary>Manage group</summary>
        <form className="form" key={JSON.stringify([current.address, current.budget, current.max_eta_minutes, current.exclusions])} onSubmit={event => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          void run(async () => {
            const next = await send<Group>(path, "PATCH", { ...settings(form), version: current.version });
            cache.setQueryData(key, next);
          });
        }}>
          <SettingsFields address={current.address} group={current} />
          <button className="secondary" disabled={busy}>Save group settings</button>
        </form>
        <div className="controls">
          <button className="secondary" disabled={busy} onClick={() => void run(async () => {
            const invite = await send<{ token: string; expires_at: string }>(`${path}/invites`, "POST", { minutes: 60 });
            const url = new URL(window.location.pathname, window.location.origin);
            url.hash = new URLSearchParams({ group: id, invite: invite.token }).toString();
            setLink(url.toString());
            setExpiry(invite.expires_at);
          })}>Create invite link</button>
          <button className="secondary" disabled={busy} onClick={() => void run(async () => {
            await send(`${path}/invites`, "DELETE");
            setLink("");
          })}>Revoke invite links</button>
        </div>
        {link && <div><label>Invite link<input readOnly value={link} onFocus={event => event.currentTarget.select()} /></label>
          <small>Expires {localTime(expiry)}</small></div>}
      </details>}
      <h3>Shared cart</h3>
      {current.items.length === 0 && <p>The group cart is empty.</p>}
      <ul className="dish-list">{current.items.map(item => <li className="dish" key={`${item.owner_id}-${item.dish_id}`}>
        <span>{item.quantity} × {item.name} · {member(item.owner_id)} · {money(item.line_total)}</span>
        <div className="controls">
          {item.owner_id === current.viewer_id && <>
            <button className="secondary" disabled={busy || item.quantity <= 1} onClick={() => change(item.dish_id, item.quantity - 1)}>Decrease {item.name}</button>
            <button className="secondary" disabled={busy || item.quantity >= 50} onClick={() => change(item.dish_id, item.quantity + 1)}>Increase {item.name}</button>
          </>}
          {(item.owner_id === current.viewer_id || current.organizer) && <button className="secondary" disabled={busy} onClick={() => change(item.dish_id, 0, item.owner_id)}>Remove {item.name} · {member(item.owner_id)}</button>}
        </div>
      </li>)}</ul>
      {!!current.removals.length && <details><summary>Item removals</summary><ul>
        {current.removals.map(entry => <li key={`${entry.actor_id}-${entry.id}`}>{member(entry.actor_id, entry.actor_name)} removed {member(entry.owner_id, entry.owner_name)}’s {entry.dish_name} · {localTime(entry.at)}</li>)}
      </ul></details>}
      <GroupTotals totals={current.totals} />
      {current.warnings.map(warning => <p className="error" key={warning}>{warning}</p>)}
      {current.organizer && <button className="primary" disabled={busy || !current.items.length || !!current.warnings.length} onClick={review}>Review group order</button>}
      {quote && <section className="suggestion" aria-label="Group order preview">
        <h3>Group order preview</h3>
        <p>{quote.address.address}, {quote.address.city}</p>
        <p>Expires {localTime(quote.expires_at)}</p>
        <ul>{quote.items.map((item, index) => <li key={index}>{item.quantity} × {item.name} · {item.owner} · {money(item.line_total)}</li>)}</ul>
        <GroupTotals totals={quote.totals} />
        {quote.additional_confirmation_required && !additional ? <button className="primary" disabled={busy} onClick={() => void run(async () => {
          const approval = await send<{ confirmation_id: string }>(`${path}/approve-high-value`, "POST", { confirmation_id: quote.confirmation_id });
          setAdditional(approval.confirmation_id);
        })}>Approve group total above ₹2,000</button> : <button className="primary" disabled={busy} onClick={() => void run(async () => {
          await send<Order>(`${path}/confirm`, "POST", {
            confirmation_id: quote.confirmation_id, idempotency_key: checkoutKey.current,
            high_value_confirmation_id: additional || undefined,
          });
          setPreview(null);
          await group.refetch();
          void cache.invalidateQueries({ queryKey: ["groups", token] });
          void cache.invalidateQueries({ queryKey: ["orders", token] });
        })}>Confirm simulated group order</button>}
      </section>}
      {preview && !quote && <p role="status">The group changed. Review a new preview before confirming.</p>}
      <h3>Group menu</h3>
      {menu.error && <p role="alert" className="error">{menu.error.message}</p>}
      {menu.data?.length === 0 && <p>No dishes match your restrictions and the group limits.</p>}
      {menu.data && <DishList dishes={menu.data} busy={busy} addLabel="Add to group" add={dish => {
        const own = current.items.find(item => item.dish_id === dish && item.owner_id === current.viewer_id);
        change(dish, (own?.quantity ?? 0) + 1);
      }} />}
    </>}
  </>;
}
