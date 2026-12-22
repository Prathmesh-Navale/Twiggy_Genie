"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, Cart, ChatResult, ChatTurn, Constraints, createDemoSession, money, Order, Preview, Profile, Restaurant, send, streamChat, ToolActivity } from "@/services/api";
import { CartPanel } from "./cart";
import { Account, Preferences } from "./profile";
import { Discover } from "./discover";
import { Orders } from "./orders";
import { VoiceComposer } from "./voice";
import { Groups, hasGroupInvite } from "./groups";
import { Icon } from "./icons";
import { Storefront } from "./storefront";

const screens = ["Home", "Discover", "Group orders", "Orders", "Preferences"] as const;
type Screen = typeof screens[number];
const prompts = ["Spicy veg food under ₹300", "Jain lunch near me", "South Indian under ₹400", "Track my latest order"];
const errorMessage = (error: unknown) => error instanceof Error ? error.message : String(error);

export default function Home() {
  const queryClient = useQueryClient();
  const [screen, setScreen] = useState<Screen>("Home");
  const [token, setToken] = useState("");
  const [initializing, setInitializing] = useState(true);
  const [message, setMessage] = useState("");
  const [catalogSearch, setCatalogSearch] = useState("");
  const [showGenie, setShowGenie] = useState(false);
  const [menu, setMenu] = useState<Restaurant | null>(null);
  const [added, setAdded] = useState("");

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
    setCatalogSearch("");
    setShowGenie(false);
    setMenu(null);
    setAdded("");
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
    setCartOpen(false);
    setScreen(next && hasGroupInvite() ? "Group orders" : "Home");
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
    if (!added) return;
    const timer = setTimeout(() => setAdded(""), 4000);
    return () => clearTimeout(timer);
  }, [added]);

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
      setAdded("");
      const next = await send<Cart>(path, method, body);
      queryClient.setQueryData(["cart", token], next);
      invalidatePreview(preview ? "The cart changed. Review a new preview before confirming." : "");
    });
  }

  function showCart() {
    setCartOpen(true);
  }

  function add(dishId: string, constraints?: Constraints) {
    void action(async () => {
      setAdded("");
      const next = await send<Cart>("/api/cart/items", "POST", { dish_id: dishId, quantity: 1, ...constraints });
      queryClient.setQueryData(["cart", token], next);
      invalidatePreview(preview ? "The cart changed. Review a new preview before confirming." : "");
      const item = next.items.find(line => line.dish_id === dishId);
      if (item) setAdded(`Added ${item.dish_name} · ${item.quantity} in cart`);
    });
  }

  function navigate(next: Screen, restaurant: Restaurant | null = null) {
    setMenu(restaurant);
    setScreen(next);
    setCartOpen(false);
    window.scrollTo(0, 0);
  }

  function browse() {
    setCatalogSearch("");
    setShowGenie(false);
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
    setShowGenie(true);
    setCatalogSearch("");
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

  const quantities = new Map(cart.data?.items.map(item => [item.dish_id, item.quantity]));
  const cartCount = [...quantities.values()].reduce((sum, quantity) => sum + quantity, 0);
  const answer = showGenie ? turns.at(-1)?.answer : undefined;
  const city = profile.data?.address?.city ?? profile.data?.city;

  return <div className={`shell${cartCount ? " has-cart" : ""}`}>
    <header className="topbar">
      <div className="topbar-inner">
        <button className="brand" onClick={() => { browse(); navigate("Home"); }} aria-label="Twiggy Genie home">
          <span className="brand-mark"><Icon name="sparkle" /></span><span>Twiggy <em>Genie</em></span>
        </button>
        <nav className="nav" aria-label="Main navigation">
          {screens.map(label => <button key={label} className={label === screen ? "active" : ""} aria-current={label === screen ? "page" : undefined} onClick={() => navigate(label)}>{label}</button>)}
        </nav>
        <div className="header-actions">
          {city && <button className="location" aria-label="Change delivery location" onClick={() => navigate("Preferences")}>
            <Icon name="pin" /><span>{city}</span>
          </button>}
          <button className="header-cart" aria-controls="cart" aria-expanded={cartOpen} onClick={showCart}>
            <Icon name="bag" /> Cart <span>{cartCount}</span>
          </button>
        </div>
      </div>
    </header>
    <main className="main">
      {cartError && !cartOpen && <p className="storefront-notice error" role="alert">{cartError}</p>}
      {added && !cartOpen && <div className="add-toast"><span role="status">{added}</span><button className="text-action" onClick={showCart}>View cart</button></div>}
      {screen === "Home" && <Storefront key={token} token={token} city={city} search={catalogSearch} answer={answer}
        waiting={!!live} busy={busy} quantities={quantities}
        openMenu={restaurant => navigate("Discover", restaurant)} openDiscover={() => navigate("Discover")}
        browse={browse} add={add}
        activity={<>
          {showGenie && answer && !live && <section className="genie-activity" aria-label="Genie response">
            <span className="genie-mark"><Icon name="sparkle" /></span>
            <div><p>{answer.message}</p>
              {!!answer.tool_trace.length && <details><summary>Tool activity</summary>
                {answer.tool_trace.map((entry, index) => <p className="trace-row" key={index}>{entry.name} · {entry.duration_ms} ms · {entry.summary}</p>)}
              </details>}
            </div>
          </section>}
          {live && <section className="genie-activity" aria-label="Current Genie turn">
            <span className="genie-mark"><Icon name="sparkle" /></span>
            <div role="status"><p>{live.message}</p>
              {live.text && <p><strong>{live.text}</strong></p>}
              {live.tools.map((tool, index) => <p className="trace-row" key={index}>{tool.name} · {tool.summary}</p>)}
            </div>
          </section>}
          {turns.length > 1 && showGenie && <details className="conversation-history"><summary>Earlier messages</summary>
            {turns.slice(0, -1).map((turn, index) => <div key={index}><p><strong>{turn.text}</strong></p><p>{turn.answer.message}</p></div>)}
          </details>}
          {chatError && <p className="error" role="alert">{chatError}</p>}
          {retry && !busy && <button className="secondary" onClick={() => void submit(retry.message, true)}>Retry interrupted turn</button>}
        </>}>
        <form className="market-search" onSubmit={event => { event.preventDefault(); void submit(); }}>
          <label className="sr-only" htmlFor="genie-message">Ask Genie</label>
          <div className="market-search-row">
            <Icon name="search" />
            <input id="genie-message" placeholder="Search dishes or ask Genie" value={message} disabled={busy || !!retry}
              maxLength={2000} onChange={event => setMessage(event.target.value)} />
            <button className="primary" aria-label={busy ? undefined : "Ask Genie to search"} disabled={busy || !!retry}>{busy ? "Working…" : "Ask Genie"}<Icon name="sparkle" /></button>
          </div>
          <div className="market-search-tools">
            <button className="secondary" type="button" disabled={busy || !message.trim() || message.trim().length > 120} onClick={() => {
              setCatalogSearch(message.trim());
              setShowGenie(false);
            }}>Search catalog</button>
            <VoiceComposer disabled={busy || !!retry} onTranscript={text => setMessage(current => [current, text].filter(Boolean).join(" ").slice(0, 2000))} />
          </div>
        </form>
        <div className="market-prompts" aria-label="Suggested requests">
          {prompts.map(prompt => <button key={prompt} disabled={busy || !!retry} onClick={() => void submit(prompt)}>{prompt}</button>)}
        </div>
      </Storefront>}
      {screen === "Discover" && <Discover token={token} busy={busy} add={add} initialRestaurant={menu} />}
      {screen === "Group orders" && <Groups token={token} profile={profile.data} />}
      {screen === "Orders" && <Orders token={token} selected={selectedOrder} select={setSelectedOrder} />}
      {screen === "Preferences" && <section className="content preferences-content">
        <h1>Preferences</h1>
        {profile.data ? <Preferences profile={profile.data} busy={busy} onSaved={next => {
          queryClient.setQueryData(["profile", token], next);
          void queryClient.invalidateQueries({ queryKey: ["catalog", token] });
          void cart.refetch();
          invalidatePreview(preview ? "Preferences changed. Review a new preview before confirming." : "");
        }} /> : <p>{profile.error ? errorMessage(profile.error) : "Loading preferences…"}</p>}
        <button className="secondary" disabled={busy} onClick={() => session("")}>Sign out</button>
        <Account disabled={busy} onSession={session} />
      </section>}
    </main>
    {!!cartCount && !cartOpen && <div className="mobile-cart-bar">
      <button type="button" onClick={showCart} aria-controls="cart">
        <span><Icon name="bag" /> {cartCount} {cartCount === 1 ? "item" : "items"} · {money(cart.data?.total ?? 0)}</span>
        View cart <Icon name="arrow" />
      </button>
    </div>}
    <CartPanel open={cartOpen} close={() => setCartOpen(false)} cart={cart.data} budget={profile.data?.budget} error={cartError || (cart.error ? errorMessage(cart.error) : "")} notice={notice} busy={busy} preview={preview} second={second}
      change={(dish, quantity) => edit(`/api/cart/items/${dish}`, quantity ? "PATCH" : "DELETE", quantity ? { quantity } : undefined)}
      clear={() => edit("/api/cart", "DELETE")}
      review={() => void action(async () => acceptPreview(await send<Preview>("/api/orders/preview", "POST")))}
      confirm={() => void confirm()} />
  </div>;
}
