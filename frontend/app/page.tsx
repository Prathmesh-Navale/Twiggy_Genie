"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, Cart, ChatResult, ChatTurn, Constraints, createDemoSession, Order, Preview, Profile, send, streamChat, ToolActivity } from "@/services/api";
import { CartPanel } from "./cart";
import { Account, Preferences } from "./profile";
import { Discover, DishList } from "./discover";
import { Orders } from "./orders";
import { VoiceComposer } from "./voice";
import { Groups, hasGroupInvite } from "./groups";

const screens = ["Ask Genie", "Discover", "Group orders", "Orders", "Preferences"] as const;
type Screen = typeof screens[number];
const prompts = ["Spicy veg food under ₹300", "Jain lunch near me", "South Indian under ₹400", "Track my latest order"];
const errorMessage = (error: unknown) => error instanceof Error ? error.message : String(error);

export default function Home() {
  const queryClient = useQueryClient();
  const [screen, setScreen] = useState<Screen>("Ask Genie");
  const [token, setToken] = useState("");
  const [initializing, setInitializing] = useState(true);
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState<{ text: string; answer: ChatResult }[]>([]);
  const [chatError, setChatError] = useState("");
  const [retry, setRetry] = useState<ChatTurn | null>(null);
  const [live, setLive] = useState<{ message: string; text: string; tools: ToolActivity[] } | null>(null);
  const conversation = useRef<string>(undefined);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const [cartError, setCartError] = useState("");
  const [notice, setNotice] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [second, setSecond] = useState(false);
  const checkoutKey = useRef("");
  const highValueKey = useRef<string | undefined>(undefined);
  const [selectedOrder, setSelectedOrder] = useState("");
  const [cartOpen, setCartOpen] = useState(false);
  const started = useRef(false);

  function session(next: string) {
    if (next) localStorage.setItem("twiggy_token", next);
    else localStorage.removeItem("twiggy_token");
    queryClient.clear();
    setToken(next);
    setTurns([]);
    setMessage("");
    setChatError("");
    setRetry(null);
    setLive(null);
    conversation.current = undefined;
    sessionStorage.removeItem("twiggy_chat_turn");
    sessionStorage.removeItem("twiggy_conversation");
    setSelectedOrder("");
    setCartError("");
    setNotice("");
    setPreview(null);
    setSecond(false);
    setScreen(next && hasGroupInvite() ? "Group orders" : "Ask Genie");
  }

  const [startError, setStartError] = useState("");
  useEffect(() => {
    const openInvite = () => {
      if (hasGroupInvite()) setScreen("Group orders");
    };
    window.addEventListener("hashchange", openInvite);
    return () => window.removeEventListener("hashchange", openInvite);
  }, []);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (hasGroupInvite()) setScreen("Group orders");
    const existing = localStorage.getItem("twiggy_token");
    if (existing) {
      setToken(existing);
      conversation.current = sessionStorage.getItem("twiggy_conversation") ?? undefined;
      const saved = sessionStorage.getItem("twiggy_chat_turn");
      if (saved) setRetry(JSON.parse(saved));
      setInitializing(false);
    } else {
      createDemoSession().then(({ token }) => {
        localStorage.setItem("twiggy_token", token);
        setToken(token);
      }).catch(error => setStartError(errorMessage(error))).finally(() => setInitializing(false));
    }
  }, []);

  const cart = useQuery({ queryKey: ["cart", token], queryFn: () => api<Cart>("/api/cart"), enabled: !!token, retry: false });
  const profile = useQuery({ queryKey: ["profile", token], queryFn: () => api<Profile>("/api/auth/me"), enabled: !!token, retry: false });
  const expired = profile.error instanceof ApiError && profile.error.status === 401;
  const invalidatePreview = (reason: string) => {
    setPreview(null);
    setSecond(false);
    setNotice(reason);
  };

  useEffect(() => {
    if (!preview) return;
    const deadline = new Date(preview.expires_at).getTime();
    const timer = setTimeout(() => {
      setPreview(null);
      setSecond(false);
      setNotice("The preview expired. Review a new preview before confirming.");
    }, Math.max(0, deadline - Date.now()));
    return () => clearTimeout(timer);
  }, [preview]);

  useEffect(() => {
    if (preview && cart.data && (preview.cart.id !== cart.data.id || preview.cart.version !== cart.data.version)) {
      setPreview(null);
      setSecond(false);
      setNotice("The cart changed. Review a new preview before confirming.");
    }
  }, [preview, cart.data]);

  async function action(run: () => Promise<void>, report = setCartError) {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    report("");
    try { await run(); }
    catch (error) { report(errorMessage(error)); }
    finally { pending.current = false; setBusy(false); }
  }

  function edit(path: string, method: string, body?: object) {
    void action(async () => {
      const next = await send<Cart>(path, method, body);
      queryClient.setQueryData(["cart", token], next);
      invalidatePreview(preview ? "The cart changed. Review a new preview before confirming." : "");
    });
  }

  function showCart() {
    setCartOpen(true);
    if (window.matchMedia("(max-width: 760px)").matches) {
      requestAnimationFrame(() => document.getElementById("cart")?.scrollIntoView());
    }
  }

  function add(dish_id: string, constraints?: Constraints) {
    showCart();
    edit("/api/cart/items", "POST", { dish_id, quantity: 1, ...constraints });
  }

  function openOrder(id = "") {
    setSelectedOrder(id);
    setCartOpen(false);
    setScreen("Orders");
  }

  function acceptPreview(next: Preview) {
    setNotice("");
    setSecond(false);
    checkoutKey.current = crypto.randomUUID();
    highValueKey.current = undefined;
    queryClient.setQueryData(["cart", token], next.cart);
    setPreview(next);
    showCart();
  }

  async function confirm() {
    if (!preview) return;
    await action(async () => {
      if (preview.additional_confirmation_required && !second) {
        setSecond(true);
        return;
      }
      try {
        if (second && !highValueKey.current) {
          const extra = await send<{ confirmation_id: string }>(
            `/api/orders/confirm-high-value?confirmation_id=${encodeURIComponent(preview.confirmation_id)}`, "POST",
          );
          highValueKey.current = extra.confirmation_id;
        }
        const order = await send<Order>("/api/orders", "POST", {
          confirmation_id: preview.confirmation_id, idempotency_key: checkoutKey.current,
          high_value_confirmation_id: highValueKey.current,
        });
        invalidatePreview("Simulated order placed.");
        void queryClient.invalidateQueries({ queryKey: ["cart", token] });
        void queryClient.invalidateQueries({ queryKey: ["orders", token] });
        openOrder(order.id);
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          invalidatePreview("Review a new preview before confirming.");
          void cart.refetch();
        }
        throw error;
      }
    });
  }

  async function submit(text = message, retrying = false) {
    if (busy || pending.current || (!retrying && (!text.trim() || retry))) return;
    const turn = retrying ? retry : {
      message: text.trim(), conversation_id: conversation.current, request_id: crypto.randomUUID(),
    };
    if (!turn) return;
    await action(async () => {
      sessionStorage.setItem("twiggy_chat_turn", JSON.stringify(turn));
      setLive({ message: turn.message, text: "", tools: [] });
      try {
        const answer = await streamChat(turn, tool => setLive(current => {
          if (!current) return current;
          const tools = [...current.tools];
          const i = tools.findLastIndex(entry => entry.name === tool.name && entry.status === "started");
          if (tool.status !== "started" && i >= 0) tools[i] = tool;
          else tools.push(tool);
          return { ...current, tools };
        }), text => setLive(current => current && { ...current, text }));
        conversation.current = answer.conversation_id;
        sessionStorage.setItem("twiggy_conversation", answer.conversation_id);
        sessionStorage.removeItem("twiggy_chat_turn");
        setRetry(null);
        setMessage("");
        setTurns(current => [...current, { text: turn.message, answer }]);
        void queryClient.invalidateQueries({ queryKey: ["profile", token] });
        if (answer.preview) acceptPreview(answer.preview);
        else if (answer.cart) queryClient.setQueryData(["cart", token], answer.cart);
        else await cart.refetch();
        if (answer.show_orders) openOrder(answer.order_id);
      } catch (error) {
        setRetry(turn);
        invalidatePreview("");
        await cart.refetch();
        throw error;
      } finally {
        setLive(null);
      }
    }, setChatError);
  }

  if (initializing) return <main className="content">Starting Twiggy Genie…</main>;
  if (!token || expired) return <main className="content account-page">
    <h1>Twiggy Genie</h1>
    {(expired || startError) && <p role="status">{expired ? "Your session expired. Sign in or start a new demo." : startError}</p>}
    <Account onSession={session} />
  </main>;

  return <main className={`shell ${cartOpen ? "cart-open" : ""}`}>
    <aside className="sidebar">
      <div className="sidebar-head">
        <div className="brand"><div className="brand-mark" aria-hidden>✦</div><span>Twiggy Genie</span></div>
        <button className="secondary mobile-cart" aria-controls="cart" aria-expanded={cartOpen} onClick={() => {
          if (cartOpen) setCartOpen(false);
          else showCart();
        }}>Cart ({cart.data?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0})</button>
      </div>
      <nav className="nav" aria-label="Main navigation">
        {screens.map(label => <button key={label} className={label === screen ? "active" : ""} aria-current={label === screen ? "page" : undefined} onClick={() => { setScreen(label); setCartOpen(false); window.scrollTo(0, 0); }}>{label}</button>)}
      </nav>
    </aside>
    <section className="main">
      <header className="topbar"><strong>{screen}</strong></header>
      {screen === "Ask Genie" && <>
        <div className="chat">
          <article className="hero">
            <h1>What are you craving?</h1>
            <div className="suggestions">{prompts.map(prompt => <button className="suggestion" key={prompt} disabled={busy || !!retry} onClick={() => submit(prompt)}>{prompt}</button>)}</div>
          </article>
          {turns.map(({ text, answer }, index) => <section className="trace" key={index}>
            <p className="chat-user">{text}</p><p><strong>{answer.message}</strong></p>
            {answer.recommendations.map(restaurant => <article className="suggestion" key={restaurant.id}>
              <h3>{restaurant.name}</h3>
              <DishList dishes={restaurant.matching_dishes} busy={busy || index !== turns.length - 1} add={id => add(id, answer.constraints)} />
            </article>)}
            {!!answer.tool_trace.length && <details><summary>Tool activity</summary>
              {answer.tool_trace.map((entry, i) => <p className="trace-row" key={i}>{entry.name} · {entry.duration_ms} ms · {entry.summary}</p>)}
            </details>}
          </section>)}
          {live && <section className="trace" aria-label="Current Genie turn">
            <p className="chat-user">{live.message}</p>
            <div role="status">
              {live.text && <p><strong>{live.text}</strong></p>}
              {live.tools.map((tool, i) => <p className="trace-row" key={i}>{tool.name} · {tool.summary}</p>)}
            </div>
          </section>}
          {chatError && <p className="error" role="alert">{chatError}</p>}
          {retry && !busy && <button className="secondary" onClick={() => void submit(retry.message, true)}>Retry interrupted turn</button>}
        </div>
        <VoiceComposer disabled={busy || !!retry} onTranscript={text => setMessage(current => [current, text].filter(Boolean).join(" ").slice(0, 2000))} />
        <form className="composer" onSubmit={event => { event.preventDefault(); void submit(); }}>
          <input aria-label="Ask Genie" placeholder="Try spicy veg under ₹300" value={message} disabled={busy || !!retry} maxLength={2000} onChange={event => setMessage(event.target.value)} />
          <button className="primary" disabled={busy || !!retry}>{busy ? "Working…" : "Send"}</button>
        </form>
      </>}
      {screen === "Discover" && <Discover token={token} busy={busy} add={add} />}
      {screen === "Group orders" && <Groups token={token} profile={profile.data} />}
      {screen === "Orders" && <Orders token={token} selected={selectedOrder} select={setSelectedOrder} />}
      {screen === "Preferences" && <section className="content">
        {profile.data ? <Preferences profile={profile.data} busy={busy} onSaved={next => {
          queryClient.setQueryData(["profile", token], next);
          void queryClient.invalidateQueries({ queryKey: ["catalog", token] });
          void cart.refetch();
          invalidatePreview(preview ? "Preferences changed. Review a new preview before confirming." : "");
        }} /> : <p>{profile.error ? errorMessage(profile.error) : "Loading preferences…"}</p>}
        <button className="secondary" disabled={busy} onClick={() => session("")}>Sign out</button>
        <Account disabled={busy} onSession={session} />
      </section>}
    </section>
    <CartPanel cart={cart.data} budget={profile.data?.budget} error={cartError || (cart.error ? errorMessage(cart.error) : "")} notice={notice} busy={busy} preview={preview} second={second}
      change={(dish, quantity) => edit(`/api/cart/items/${dish}`, quantity ? "PATCH" : "DELETE", quantity ? { quantity } : undefined)}
      clear={() => edit("/api/cart", "DELETE")}
      review={() => void action(async () => acceptPreview(await send<Preview>("/api/orders/preview", "POST")))}
      confirm={() => void confirm()} />
  </main>;
}
