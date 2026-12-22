import { useQuery } from "@tanstack/react-query";
import { FormEvent, useState } from "react";
import { api, Dish, money, Restaurant } from "@/services/api";
import { Icon } from "./icons";
import dosaPhoto from "./images/dosa.webp";
import biryaniPhoto from "./images/biryani.webp";
import chaatPhoto from "./images/chaat.webp";
import paneerPhoto from "./images/paneer.webp";
import storefrontPhoto from "./images/storefront.webp";
import idliPhoto from "./images/idli.webp";
import rasmalaiPhoto from "./images/rasmalai.webp";
import meduVadaPhoto from "./images/medu-vada.webp";
import dabeliPhoto from "./images/dabeli.webp";
import friedRicePhoto from "./images/fried-rice.webp";
import pavBhajiPhoto from "./images/pav-bhaji.webp";

const illustrations = [
  [/\bdosa\b/i, dosaPhoto],
  [/\bbiryani\b/i, biryaniPhoto],
  [/\b(?:chaat|bhel puri)\b/i, chaatPhoto],
  [/\bpaneer\s+(?:masala|makhani|butter)\b|\b(?:kadai|shahi|butter) paneer\b/i, paneerPhoto],
  [/\bidli\b/i, idliPhoto],
  [/\bras\s?malai\b/i, rasmalaiPhoto],
  [/\bmedu vada\b/i, meduVadaPhoto],
  [/\bdabeli\b/i, dabeliPhoto],
  [/\b(?:schezwan|szechuan) fried rice\b/i, friedRicePhoto],
  [/\bpav bhaji\b/i, pavBhajiPhoto],
] as const;

export const categories = [
  { label: "South Indian", value: "South Indian", photo: dosaPhoto },
  { label: "Biryani", value: "Biryani", photo: biryaniPhoto },
  { label: "Street food", value: "Street Food", photo: chaatPhoto },
  { label: "North Indian", value: "North Indian", photo: paneerPhoto },
] as const;

function DishCard({ dish, restaurant, quantity, busy, add, addLabel, illustrated }: {
  dish: Dish; restaurant?: Restaurant; quantity?: number; busy: boolean;
  add: (id: string) => void; addLabel: string; illustrated: boolean;
}) {
  const photo = illustrated ? illustrations.find(([name]) => name.test(dish.name))?.[1] : undefined;
  return <li className="dish">
    {illustrated && <div className="dish-photo">
      {photo ? <img src={photo.src} alt="" loading="lazy" /> : <Icon name="bowl" />}
    </div>}
    <div className={illustrated ? "dish-card-body" : undefined}>
      {restaurant && <div className="dish-restaurant"><span>{restaurant.name}</span><span aria-label={`Restaurant rated ${restaurant.rating} out of 5`}>★ {restaurant.rating.toFixed(1)}</span></div>}
      <strong className="dish-name">{dish.name}</strong>
      <div className="dish-price"><strong>{money(dish.price)}</strong><span><Icon name="clock" />{dish.eta_minutes ?? dish.prep_minutes} min {dish.eta_minutes == null ? "prep" : "ETA"}</span></div>
      <small><span className={`diet-dot ${dish.veg_type}`} />{dish.veg_type === "veg" ? "Veg" : dish.veg_type === "egg" ? "Contains egg" : "Non-veg"}{dish.jain_friendly ? " · Jain-friendly" : ""} · Spice {dish.spice_level}/5</small>
      <small>Listed allergens: {dish.allergens.join(", ") || "none listed"}</small>
    </div>
    <div className="dish-actions">
      <button className={illustrated ? "secondary add-dish" : "secondary"} disabled={busy} onClick={() => add(dish.id)}>
        {illustrated ? <><span aria-hidden="true">Add +</span><span className="sr-only">{addLabel}</span></> : addLabel}<span className="sr-only"> · {dish.name}</span>
      </button>
      {!!quantity && <small>{quantity} in cart</small>}
    </div>
  </li>;
}

export function DishList({ dishes, busy, add, addLabel = "Add to Cart", illustrated = false }: { dishes: Dish[]; busy: boolean; add: (id: string) => void; addLabel?: string; illustrated?: boolean }) {
  return <ul className={`dish-list${illustrated ? " illustrated" : ""}`}>{dishes.map(dish => <DishCard key={dish.id} {...{ dish, busy, add, addLabel, illustrated }} />)}</ul>;
}

export function MarketplaceDishes({ restaurants, quantities, busy, add }: {
  restaurants: Restaurant[]; quantities: ReadonlyMap<string, number>; busy: boolean; add: (id: string) => void;
}) {
  // Give each restaurant a first spot before showing multiple dishes from one menu.
  const depth = Math.max(0, ...restaurants.map(restaurant => restaurant.matching_dishes.length));
  const dishes = Array.from({ length: depth }, (_, index) => restaurants.flatMap(restaurant => {
    const dish = restaurant.matching_dishes[index];
    return dish ? [{ dish, restaurant }] : [];
  })).flat();
  return <ul className="dish-list illustrated marketplace-grid">{dishes.slice(0, 12).map(({ dish, restaurant }) =>
    <DishCard key={dish.id} dish={dish} restaurant={restaurant} quantity={quantities.get(dish.id)}
      busy={busy} add={add} addLabel="Add to Cart" illustrated />
  )}</ul>;
}

export function RestaurantCards({ restaurants, open }: { restaurants: Restaurant[]; open: (restaurant: Restaurant) => void }) {
  return <div className="restaurant-list">{restaurants.map(restaurant => {
    const photo = categories.find(category => category.value === restaurant.cuisine)?.photo ?? storefrontPhoto;
    return <article className="restaurant-card" key={restaurant.id}>
      <img src={photo.src} alt="" loading="lazy" />
      <div className="restaurant-card-body">
        <div className="restaurant-title"><h3>{restaurant.name}</h3><span aria-label={`Rated ${restaurant.rating} out of 5`}>★ {restaurant.rating.toFixed(1)}</span></div>
        <p>{restaurant.cuisine} · {restaurant.city}</p>
        <button className="secondary" onClick={() => open(restaurant)}>Open menu<span className="sr-only"> · {restaurant.name}</span><Icon name="arrow" /></button>
      </div>
    </article>;
  })}</div>;
}

const pageSize = 12;

export function Discover({ token, busy, add, initialRestaurant }: { token: string; busy: boolean; add: (id: string) => void; initialRestaurant: Restaurant | null }) {
  const [filter, setFilter] = useState("");
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState(initialRestaurant);
  const { data, error, isPending } = useQuery({
    queryKey: ["catalog", token, filter, offset],
    queryFn: () => api<Restaurant[]>(`/api/restaurants?limit=${pageSize}&offset=${offset}&${filter}`),
    enabled: !selected,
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
      {menu.data && <DishList dishes={menu.data} busy={busy} add={add} illustrated />}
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
      {data && <RestaurantCards restaurants={data} open={setSelected} />}
      <div className="controls">
        {offset > 0 && <button className="secondary" onClick={() => setOffset(offset - pageSize)}>Previous page</button>}
        {data?.length === pageSize && <button className="secondary" onClick={() => setOffset(offset + pageSize)}>Next page</button>}
      </div>
    </>}
  </section>;
}
