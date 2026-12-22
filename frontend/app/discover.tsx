import { useQuery } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { api, Dish, money, Restaurant } from "@/services/api";

export function DishList({ dishes, busy, add, addLabel = "Add to Cart" }: { dishes: Dish[]; busy: boolean; add: (id: string) => void; addLabel?: string }) {
  return <ul className="dish-list">{dishes.map(dish => <li className="dish" key={dish.id}>
    <div><strong>{dish.name}</strong><div>{money(dish.price)} · {dish.eta_minutes ?? dish.prep_minutes} min {dish.eta_minutes == null ? "prep" : "ETA"}</div>
      <small>{dish.veg_type}{dish.jain_friendly ? " · Jain-friendly" : ""} · Spice {dish.spice_level}/5</small>
      <small>Listed allergens: {dish.allergens.join(", ") || "none listed"}</small>
    </div>
    <button className="secondary" disabled={busy} onClick={() => add(dish.id)}>{addLabel}<span className="sr-only"> · {dish.name}</span></button>
  </li>)}</ul>;
}

const pageSize = 12;

export function Discover({ token, busy, add }: { token: string; busy: boolean; add: (id: string) => void }) {
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<Restaurant | null>(null);
  const { data, error, isPending } = useQuery({
    queryKey: ["catalog", token, filter, offset],
    queryFn: () => api<Restaurant[]>(`/api/restaurants?limit=${pageSize}&offset=${offset}&${filter}`),
  });
  const menu = useQuery({
    queryKey: ["catalog", token, "menu", selected?.id],
    queryFn: () => api<Dish[]>(`/api/restaurants/${selected?.id}/menu`),
    enabled: !!selected,
  });
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const params = new URLSearchParams();
    new FormData(event.currentTarget).forEach((value, name) => {
      if (String(value).trim()) params.set(name, String(value).trim());
    });
    setOffset(0);
    setFilter(params.toString());
  }

  return <section className="content">
    {selected ? <>
      <button className="secondary" onClick={() => setSelected(null)}>Back to restaurants</button>
      <h1>{selected.name}</h1><p>{selected.cuisine} · {selected.city}</p>
      {menu.isPending && <p>Loading menu…</p>}
      {menu.error && <p role="alert" className="error">{menu.error.message}</p>}
      {menu.data?.length === 0 && <p>No dishes match your profile at this restaurant right now.</p>}
      {menu.data && <DishList dishes={menu.data} busy={busy} add={add} />}
    </> : <>
      <h1>Discover restaurants</h1>
      <form className="form filters" onSubmit={search} key={filter}>
        <label>Search<input name="text" placeholder="Restaurant or dish" maxLength={120} defaultValue={new URLSearchParams(filter).get("text") ?? ""} /></label>
        <label>Cuisine<input name="cuisine" maxLength={80} defaultValue={new URLSearchParams(filter).get("cuisine") ?? ""} /></label>
        <label>Max dish price (₹)<input name="max_price" type="number" min="0" defaultValue={new URLSearchParams(filter).get("max_price") ?? ""} /></label>
        <label>Max ETA (minutes)<input name="max_eta_minutes" type="number" min="1" max="300" defaultValue={new URLSearchParams(filter).get("max_eta_minutes") ?? ""} /></label>
        <button className="primary">Search</button>
        {filter && <button className="secondary" type="button" onClick={() => { setOffset(0); setFilter(""); }}>Reset filters</button>}
      </form>
      {isPending && <p>Loading restaurants…</p>}
      {error && <p role="alert" className="error">{error.message}</p>}
      {data?.length === 0 && <p>No restaurants match these filters and your profile right now.</p>}
      <div className="restaurant-list">{data?.map(restaurant => <article className="suggestion" key={restaurant.id}>
        <h3>{restaurant.name}</h3><p>{restaurant.cuisine} · {restaurant.city} · ★ {restaurant.rating}</p>
        <button className="secondary" onClick={() => setSelected(restaurant)}>Open menu<span className="sr-only"> · {restaurant.name}</span></button>
      </article>)}</div>
      <div className="controls">
        {offset > 0 && <button className="secondary" onClick={() => setOffset(offset - pageSize)}>Previous page</button>}
        {data?.length === pageSize && <button className="secondary" onClick={() => setOffset(offset + pageSize)}>Next page</button>}
      </div>
    </>}
  </section>;
}
