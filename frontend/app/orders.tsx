import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, localTime, money, Order, send, streamOrder } from "@/services/api";

export const terminal = (status?: string) => status === "DELIVERED" || status === "CANCELLED";
const label = (status: string) => status.replaceAll("_", " ").toLowerCase();

export function OrderTimeline({ order, children }: { order: Order; children?: React.ReactNode }) {
  return <article className="suggestion order-detail">
    <h2>Order {order.id.slice(0, 8)}</h2>
    <p role="status"><strong className="order-status">{label(order.status)}</strong> · {money(order.total)}</p>
    {!terminal(order.status) && <p>Estimated delivery · {localTime(order.estimated_delivery_at)}</p>}
    <h3>Status timeline</h3>
    <ol>{order.history.map((entry, index) => <li key={index}><span className="order-status">{label(entry.status)}</span> · {localTime(entry.changed_at)}</li>)}</ol>
    {children}
  </article>;
}

export function Orders({ token, selected, select }: { token: string; selected: string; select: (id: string) => void }) {
  const cache = useQueryClient();
  const [error, setError] = useState("");
  const [cancelling, setCancelling] = useState(false);
  const list = useQuery({ queryKey: ["orders", token], queryFn: () => api<Order[]>("/api/orders") });
  const id = selected || list.data?.[0]?.id || "";
  const details = useQuery({
    queryKey: ["order", token, id], queryFn: () => api<Order>(`/api/orders/${id}`), enabled: !!id,
    refetchInterval: query => terminal(query.state.data?.status) ? false : 5000,
  });
  const order = details.data;

  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    let finished = false;
    async function connect() {
      try {
        await streamOrder(id, controller.signal, current => {
          cache.setQueryData(["order", token, id], current);
          cache.setQueryData<Order[]>(["orders", token], previous => previous?.map(item => item.id === id ? current : item));
          finished = terminal(current.status);
        });
      } catch {
        if (controller.signal.aborted) return;
      }
      if (!finished && !controller.signal.aborted) timer = setTimeout(connect, 3000);
    }
    void connect();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [id, token, cache]);

  async function cancel() {
    setCancelling(true);
    setError("");
    try {
      cache.setQueryData(["order", token, id], await send<Order>(`/api/orders/${id}/cancel`, "POST"));
      await cache.invalidateQueries({ queryKey: ["orders", token] });
    } catch (error) { setError(error instanceof Error ? error.message : String(error)); }
    finally { setCancelling(false); }
  }

  return <section className="content">
    <h1>Orders</h1>
    {list.isPending && <p>Loading orders…</p>}
    {list.error && <p role="alert" className="error">{list.error.message}</p>}
    {list.data?.length === 0 && <p>You haven’t placed any orders yet.</p>}
    {!!list.data?.length && <label className="order-select">Order history<select value={id} onChange={event => { select(event.target.value); setError(""); }}>
      {list.data.map(item => <option key={item.id} value={item.id}>{localTime(item.created_at)} · {money(item.total)} · {item.id.slice(0, 8)}</option>)}
    </select></label>}
    {details.error && <p role="alert" className="error">{details.error.message}</p>}
    {order && <OrderTimeline order={order}>
      {["PLACED", "ACCEPTED"].includes(order.status) && <button className="secondary" disabled={cancelling} onClick={() => void cancel()}>Cancel order</button>}
      {error && <p role="alert" className="error">{error}</p>}
    </OrderTimeline>}
  </section>;
}
