import { Cart, money, Preview } from "@/services/api";

export function Totals({ cart }: { cart: Cart }) {
  return <dl className="totals">
    <div className="price-row"><dt>Subtotal</dt><dd>{money(cart.subtotal)}</dd></div>
    <div className="price-row"><dt>Service fee</dt><dd>{money(cart.service_fee)}</dd></div>
    <div className="price-row"><dt>Delivery fee</dt><dd>{money(cart.delivery_fee)}</dd></div>
    <div className="price-row"><dt>Tax</dt><dd>{money(cart.tax)}</dd></div>
    <div className="price-row"><dt><strong>Total</strong></dt><dd><strong>{money(cart.total)}</strong></dd></div>
  </dl>;
}

type Props = {
  cart?: Cart; budget?: number | null; error: string; notice: string; busy: boolean; preview: Preview | null; second: boolean;
  change: (dish: string, quantity: number) => void; clear: () => void; review: () => void; confirm: () => void;
};

export function CartPanel({ cart, budget, error, notice, busy, preview, second, change, clear, review, confirm }: Props) {
  return <aside className="cart" id="cart" aria-label="Your cart">
    <h2>Your cart</h2>
    {error && <p role="alert" className="error">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {cart?.items.length ? <>
      {cart.items.map(item => <div className="cart-line" key={item.dish_id}>
        <div className="price-row"><strong>{item.dish_name}</strong><span>{money(item.line_total)}</span></div>
        <div className="controls">
          <button disabled={busy || item.quantity <= 1} aria-label={`Decrease ${item.dish_name} quantity`} onClick={() => change(item.dish_id, item.quantity - 1)}>−</button>
          <span aria-label="Quantity">{item.quantity}</span>
          <button disabled={busy || item.quantity >= 50} aria-label={`Increase ${item.dish_name} quantity`} onClick={() => change(item.dish_id, item.quantity + 1)}>+</button>
          <button disabled={busy} onClick={() => change(item.dish_id, 0)}>Remove <span className="sr-only">{item.dish_name}</span></button>
        </div>
      </div>)}
      <Totals cart={cart} />
      {cart.estimated_delivery_minutes != null && <p>Estimated delivery · {cart.estimated_delivery_minutes} min</p>}
      {cart.hard_budget != null && <p>Order budget {money(cart.hard_budget)}</p>}
      {budget != null && cart.total > budget && <p className="warning">Above your default budget of {money(budget)}.</p>}
      {cart.warnings.map(warning => <p role="alert" className="error" key={warning}>{warning}</p>)}
      <div className="controls">
        <button className="secondary" disabled={busy} onClick={clear}>Clear cart</button>
        <button className="primary" disabled={busy || cart.validation_status !== "valid"} onClick={review}>Review order</button>
      </div>
    </> : <p>Your cart is empty.</p>}
    {preview && <section className="checkout" aria-label="Order preview">
      <h3>Order preview</h3>
      <ul>{preview.cart.items.map(item => <li key={item.dish_id}>{item.quantity} × {item.dish_name} · {money(item.line_total)}</li>)}</ul>
      <p><strong>Deliver to</strong><br />{preview.delivery_address.address}<br />{preview.delivery_address.city}</p>
      <Totals cart={preview.cart} />
      {preview.cart.estimated_delivery_minutes != null && <p>Estimated delivery · {preview.cart.estimated_delivery_minutes} min</p>}
      {second && <p className="warning">Orders above ₹2,000 require a second confirmation.</p>}
      <button className="primary" disabled={busy} onClick={confirm}>
        {second ? "Confirm high-value order" : preview.additional_confirmation_required ? "Approve preview and continue" : "Confirm simulated order"}
      </button>
    </section>}
  </aside>;
}
