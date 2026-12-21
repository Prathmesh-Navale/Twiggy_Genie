"use client";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, Cart, ChatResult, createDemoSession } from "@/services/api";

const prompts = ["Spicy veg food under ₹300", "Jain lunch near me", "High protein dinner", "Track my latest order"];

export default function Home() {
  const [message,setMessage]=useState("");
  const [ready,setReady]=useState(false);
  const [answer,setAnswer]=useState<ChatResult|null>(null);
  const [busy,setBusy]=useState(false);
  useEffect(()=>{(async()=>{if(!localStorage.getItem("twiggy_token")) await createDemoSession();setReady(true)})().catch(()=>setReady(true))},[]);
  const cart=useQuery({queryKey:["cart",ready],queryFn:()=>api<Cart>("/api/cart"),enabled:ready,retry:false});
  async function submit(text=message){ if(!text.trim()||busy)return; setMessage(""); setBusy(true); try{setAnswer(await api<ChatResult>("/api/genie/chat",{method:"POST",body:JSON.stringify({message:text})}))}finally{setBusy(false)} }
  return <main className="shell">
    <aside className="sidebar"><div className="brand"><div className="brand-mark">✦</div><span>Twiggy Genie</span></div><nav className="nav">
      <button className="active">✦ <span>Ask Genie</span></button><button>⌕ <span>Discover</span></button><button>▣ <span>Orders</span></button><button>♡ <span>Preferences</span></button>
    </nav></aside>
    <section className="main"><header className="topbar"><strong>Good evening — what are you craving?</strong></header><div className="chat">
      <article className="hero"><span className="pill">Safety checked recommendations</span><h1>Your wish. Your meal.<br/>Handled safely.</h1><p>Tell Genie what you want in plain English or Hinglish. Dietary rules, allergens, budget and delivery time are validated by the commerce engine—not guessed by AI.</p>
      <div className="suggestions">{prompts.map(p=><button className="suggestion" key={p} onClick={()=>submit(p)}>{p} <span aria-hidden>→</span></button>)}</div></article>
      {answer&&<section className="trace" aria-live="polite"><strong>{answer.message}</strong>{answer.tool_trace.map(x=><div className="trace-row" key={x.name}><span className="trace-dot"/> {x.name}<small>{x.duration_ms} ms · {x.summary}</small></div>)}{answer.recommendations.slice(0,2).map(r=><div className="suggestion" key={r.id}><strong>{r.name}</strong><div>{r.matching_dishes.slice(0,2).map(d=><p key={d.id}>{d.name} · ₹{d.price} · {d.eta_minutes} min</p>)}</div></div>)}</section>}
    </div><form className="composer" onSubmit={e=>{e.preventDefault();submit()}}><input aria-label="Ask Genie" placeholder="Try: Bhai ₹250 ke andar spicy veg, peanuts nahi…" value={message} onChange={e=>setMessage(e.target.value)}/><button className="primary" disabled={busy}>{busy?"Checking…":"Ask Genie"}</button></form></section>
    <aside className="cart"><h2>Your cart</h2>{cart.data?.items.length?<><div>{cart.data.items.map(i=><div className="price-row" key={i.dish_id}><span>{i.quantity}× {i.dish_name}</span><strong>₹{i.line_total}</strong></div>)}</div><hr/><div className="price-row"><span>Total</span><strong>₹{cart.data.total}</strong></div><span className="pill">{cart.data.validation_status}</span></>:<div className="cart-empty"><div className="icon">🛍️</div><h3>Your cart is waiting</h3><p>Ask Genie to find something delicious.</p></div>}</aside>
  </main>
}

